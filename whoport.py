#!/usr/bin/env python3
"""whoport - who is holding that port? One command, every OS.

    whoport              # every listening socket, with the process behind it
    whoport 3000         # details for one port
    whoport 3000 --kill  # stop whatever holds it
    whoport --json       # machine readable

Single file, Python 3.8+, standard library only.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys

IS_WIN = os.name == "nt"
IS_MAC = sys.platform == "darwin"


def fail(msg):
    print("whoport: " + msg, file=sys.stderr)
    raise SystemExit(1)


def run(cmd, timeout=30):
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout)
    except FileNotFoundError:
        return 127, "", "not found"
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"
    out = r.stdout.decode("utf-8", "replace")
    err = r.stderr.decode("utf-8", "replace")
    return r.returncode, out, err


# ---------------------------------------------------------------- windows

PS_DUMP = r"""
$OutputEncoding = [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$list = New-Object System.Collections.ArrayList
foreach ($c in @(Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue)) {
  [void]$list.Add([pscustomobject]@{ proto='tcp'; addr=("" + $c.LocalAddress); port=[int]$c.LocalPort; pid=[int]$c.OwningProcess })
}
foreach ($u in @(Get-NetUDPEndpoint -ErrorAction SilentlyContinue)) {
  [void]$list.Add([pscustomobject]@{ proto='udp'; addr=("" + $u.LocalAddress); port=[int]$u.LocalPort; pid=[int]$u.OwningProcess })
}
$procs = @{}
foreach ($p in @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue)) {
  $started = ''
  if ($p.CreationDate) { $started = $p.CreationDate.ToString('yyyy-MM-dd HH:mm') }
  $procs[[string]$p.ProcessId] = [pscustomobject]@{
    name = $p.Name; cmd = $p.CommandLine; ppid = $p.ParentProcessId;
    path = $p.ExecutablePath; started = $started
  }
}
[pscustomobject]@{ listeners = $list; procs = $procs } | ConvertTo-Json -Depth 6 -Compress
"""


def _as_list(x):
    if x is None:
        return []
    return x if isinstance(x, list) else [x]


def windows_sockets():
    rc, out, err = run(["powershell", "-NoProfile", "-NonInteractive",
                        "-ExecutionPolicy", "Bypass", "-Command", PS_DUMP], timeout=60)
    if rc != 0 or not out.strip():
        fail("could not query sockets: " + (err.strip() or "empty output"))
    data = json.loads(out)
    procs = data.get("procs") or {}
    rows = []
    for it in _as_list(data.get("listeners")):
        pid = int(it.get("pid") or 0)
        p = procs.get(str(pid)) or {}
        rows.append({
            "proto": it.get("proto") or "tcp",
            "addr": it.get("addr") or "*",
            "port": int(it.get("port") or 0),
            "pid": pid,
            "name": p.get("name") or ("(pid %d)" % pid if pid else "-"),
            "cmd": p.get("cmd") or "",
            "path": p.get("path") or "",
            "ppid": p.get("ppid"),
            "started": p.get("started") or "",
            "user": os.environ.get("USERNAME", ""),
        })
    return rows


# ------------------------------------------------------------------- unix

def unix_sockets():
    rows = []
    if shutil.which("ss"):
        rc, out, _ = run(["ss", "-H", "-l", "-t", "-u", "-n", "-p"])
        for line in out.splitlines():
            parts = line.split()
            if len(parts) < 5:
                continue
            proto, local = parts[0], parts[4]
            addr, _, port = local.rpartition(":")
            if not port.isdigit():
                continue
            m = re.search(r"pid=(\d+)", line)
            pid = int(m.group(1)) if m else 0
            i = line.find("users:((")
            nm = line[i + 9:].split(chr(34), 1)[0] if i >= 0 else ""
            rows.append({"proto": proto, "addr": addr or "*", "port": int(port),
                         "pid": pid, "name": nm.group(1) if nm else ("(pid %d)" % pid if pid else "-"),
                         "cmd": "", "path": "", "ppid": None, "started": "", "user": ""})
    elif shutil.which("lsof"):
        rc, out, _ = run(["lsof", "-nP", "-iTCP", "-sTCP:LISTEN"])
        for line in out.splitlines()[1:]:
            parts = line.split()
            if len(parts) < 9:
                continue
            name = parts[-2] if parts[-1].startswith("(") else parts[-1]
            addr, _, port = name.rpartition(":")
            if not port.isdigit():
                continue
            try:
                pid = int(parts[1])
            except ValueError:
                continue
            rows.append({"proto": "tcp", "addr": addr or "*", "port": int(port),
                         "pid": pid, "name": parts[0], "cmd": "", "path": "",
                         "ppid": None, "started": "", "user": parts[2]})
    else:
        fail("need 'ss' (iproute2) or 'lsof' to list sockets")

    for r in rows:
        if not r["pid"]:
            continue
        rc, out, _ = run(["ps", "-p", str(r["pid"]), "-o", "user=,lstart=,args="])
        line = out.strip()
        if line:
            parts = line.split(None, 1)
            r["user"] = parts[0]
            rest = parts[1] if len(parts) > 1 else ""
            r["started"] = " ".join(rest.split()[:5])
            r["cmd"] = " ".join(rest.split()[5:])
    return rows


def sockets():
    return windows_sockets() if IS_WIN else unix_sockets()


# ----------------------------------------------------------------- output

class C:
    on = sys.stdout.isatty() and not os.environ.get("NO_COLOR")
    def _w(code, s):
        return ("\033[" + code + "m" + s + "\033[0m") if C.on else s
    @staticmethod
    def port(s):  return C._w("36", s)
    @staticmethod
    def pid(s):   return C._w("33", s)
    @staticmethod
    def name(s):  return C._w("32", s)
    @staticmethod
    def dim(s):   return C._w("2", s)


def short(s, n):
    s = (s or "").replace("\n", " ")
    return s if len(s) <= n else s[: n - 1] + "~"


def cmd_list(rows, filt):
    rows = sorted({(r["port"], r["proto"], r["addr"], r["pid"]): r for r in rows}.values(),
                  key=lambda r: (r["port"], r["proto"], r["addr"]))
    if filt is not None:
        rows = [r for r in rows if r["port"] == filt]
        if not rows:
            fail("nothing is listening on port %d" % filt)

    wport = max([len("PORT")] + [len(str(r["port"])) for r in rows])
    wproc = min(30, max([len("PROCESS")] + [len(r["name"]) for r in rows]))
    head = "%-*s  %-5s  %-22s  %-7s  %s" % (wport, "PORT", "PROTO", "ADDRESS", "PID", "PROCESS")
    print(C.dim(head))
    print(C.dim("-" * len(head)))
    for r in rows:
        print("%-*s  %-5s  %-22s  %-7s  %s" % (
            wport, C.port(str(r["port"])), r["proto"], short(r["addr"], 22),
            C.pid(str(r["pid"])), C.name(short(r["name"], wproc))))


def describe(r):
    print("port %s  (%s, listening on %s)" % (C.port(str(r["port"])), r["proto"], r["addr"]))
    print()
    fields = [
        ("pid", str(r["pid"])),
        ("process", r["name"]),
        ("user", r["user"]),
        ("started", r["started"]),
        ("path", r["path"]),
        ("command", r["cmd"]),
    ]
    width = max(len(k) for k, _ in fields)
    for k, v in fields:
        if v:
            print("  %-*s  %s" % (width, k, v))
    if not r["pid"]:
        print("  (no owning process - the socket may be in a container or another namespace)")


# ------------------------------------------------------------------- kill

def kill(pid, force):
    if not pid:
        fail("no owning process to stop")
    if IS_WIN:
        cmd = ["taskkill", "/PID", str(pid), "/T"] + (["/F"] if force else [])
        rc, out, err = run(cmd)
        if rc != 0 and not force:
            # console processes ignore WM_CLOSE; Windows then wants an explicit /F
            rc2, out2, err2 = run(cmd + ["/F"])
            if rc2 == 0:
                print("stopped pid %d (forced)" % pid)
                return
            fail((err2 or out2).strip() or "taskkill failed")
        if rc != 0:
            fail((err or out).strip() or "taskkill failed")
    else:
        sig = signal.SIGKILL if force else signal.SIGTERM
        try:
            os.kill(pid, sig)
        except ProcessLookupError:
            fail("pid %d already gone" % pid)
        except PermissionError:
            fail("not allowed to signal pid %d (try sudo)" % pid)
    print("stopped pid %d" % pid)


def main(argv=None):
    p = argparse.ArgumentParser(
        prog="whoport",
        description="Show who is holding a TCP/UDP port, on Windows, macOS and Linux.")
    p.add_argument("port", nargs="?", type=int, help="port to inspect (omit to list all)")
    p.add_argument("--json", action="store_true", help="machine readable output")
    p.add_argument("--kill", action="store_true", help="stop the process holding the port")
    p.add_argument("--force", action="store_true", help="with --kill: SIGKILL / taskkill /F")
    p.add_argument("-y", "--yes", action="store_true", help="with --kill: do not ask")
    args = p.parse_args(argv)

    rows = sockets()

    if args.json:
        sel = rows if args.port is None else [r for r in rows if r["port"] == args.port]
        print(json.dumps(sel, indent=2, ensure_ascii=False))
        return 0

    if args.kill:
        if args.port is None:
            fail("--kill needs a port")
        sel = [r for r in rows if r["port"] == args.port]
        if not sel:
            fail("nothing is listening on port %d" % args.port)
        if not args.yes:
            print("about to stop %s (pid %s), holder of port %d" % (sel[0]["name"], sel[0]["pid"], args.port))
            ask = input("continue? [y/N] ").strip().lower()
            if ask not in ("y", "yes"):
                print("cancelled")
                return 1
        kill(sel[0]["pid"], args.force)
        return 0

    if args.port is not None:
        sel = [r for r in rows if r["port"] == args.port]
        if not sel:
            fail("nothing is listening on port %d" % args.port)
        for i, r in enumerate(sel):
            if i:
                print()
            describe(r)
        return 0

    cmd_list(rows, None)
    return 0


if __name__ == "__main__":
    sys.exit(main())
