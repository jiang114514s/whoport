# whoport

> `EADDRINUSE: address already in use :::3000` — and now?

一条命令，告诉你**谁**占着那个端口，全平台，零依赖。

```bash
whoport 3000
```

## 为什么需要它

这个错误每个写后端 / 前端的人都见过，然后你开始查记忆里的咒语：

| 平台 | 你想干的事 | 你实际要敲的 |
| --- | --- | --- |
| Windows | 谁占了 3000 | `netstat -ano \| findstr :3000`，拿到一个 PID，再 `tasklist /FI "PID eq 1234"`，然后你不知道它是什么时候启动的 |
| macOS | 谁占了 3000 | `lsof -nP -iTCP:3000 -sTCP:LISTEN` —— 参数顺序错一个就报错 |
| Linux | 谁占了 3000 | `ss -ltnp \| grep 3000`，输出挤在一行里，得用眼睛对齐列 |
| 杀不掉 | 用哪个信号 | `kill -9`？`taskkill /F`？`-T`要不要加？ |

三个平台三套命令，两套输出格式，都不告诉你**这个进程的完整命令行和可执行文件路径** —— 而这恰恰是你判断"能不能杀"的唯一依据。

whoport 把这一整套压成一个词：**端口号**。

## 用法

```bash
whoport              # 列出本机所有监听中的 socket（TCP + UDP），带进程名
whoport 3000         # 只看 3000，给出进程的完整信息
whoport 3000 --kill  # 停掉它（会先问你）
whoport 3000 --kill -y --force   # 不问，直接强杀
whoport --json       # 机器可读，方便塞进脚本
```

## 真实输出

列表（Windows，节选）：

```
PORT   PROTO  ADDRESS                 PID      PROCESS
------------------------------------------------------
135    tcp    0.0.0.0                 568      svchost.exe
139    tcp    192.168.0.196           4        System
4001   tcp    127.0.0.1               12516    QQ.exe
5011   tcp    127.0.0.1               22280    clink_agent_data.exe
8765   tcp    127.0.0.1               22864    python.exe
```

指定端口：

```
$ whoport 8765
port 8765  (tcp, listening on 127.0.0.1)

  pid      22864
  process  python.exe
  user     Administrator
  started  2026-12-03 22:01
  path     C:\Users\Administrator\...\python.exe
  command  "...\python.exe" -m http.server 8765 --bind 127.0.0.1
```

杀掉：

```
$ whoport 8765 --kill -y
stopped pid 22864 (forced)

$ whoport 8765
whoport: nothing is listening on port 8765
```

## 它怎么做到的

| 平台 | 数据来源 |
| --- | --- |
| Windows | `Get-NetTCPConnection -State Listen` + `Get-NetUDPEndpoint` 拿 socket，`Get-CimInstance Win32_Process` 一次性拿全部进程的命令行 / 父进程 / 启动时间，然后 join |
| Linux | `ss -ltunp`（没有就用 lsof fallback），进程详情走 `ps` |
| macOS | `lsof -nP -iTCP -sTCP:LISTEN`，进程详情走 `ps` |

Python 侧只做解析、join 和渲染，不依赖任何第三方包。

Windows 上有个坑值得说：控制台程序（node、python 起的服务）收不到 `WM_CLOSE`，所以 `taskkill` 不带 `/F` 一定失败。whoport 会先礼后兵 —— 优雅失败就自动补 `/F` 重试，并在输出里标明 `(forced)`，你能看见它到底做了什么。

## 不做什么

- 不扫描端口（那是 nmap 的事），只看本机**已经在监听**的 socket
- 不跨主机、不查远端
- 不做端口转发 / 反向代理
- 没有配置文件：默认输出就是最常看的那张表

## 安装

```bash
curl -fsSL https://raw.githubusercontent.com/jiang114514s/whoport/main/whoport.py -o ~/.local/bin/whoport
chmod +x ~/.local/bin/whoport
```

Windows：

```powershell
curl.exe -fsSL https://raw.githubusercontent.com/jiang114514s/whoport/main/whoport.py -o "$env:USERPROFILE\bin\whoport.py"
# 然后加一个 whoport.cmd 或在 PATH 里放别名
```

要求：Python 3.8+。Windows 上需要 PowerShell 5.1+（系统自带）。

## License

MIT
