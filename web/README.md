# HACKTI · 网页版

无构建步骤的静态网页版，和桌面版共用同一份 `data/*.json`。

## 本地运行

```powershell
cd web
py -3.10 -m http.server 8123
# 打开 http://127.0.0.1:8123/
```

> 直接双击 `index.html` 也能玩（经典脚本，不依赖模块加载），但 `file://` 下浏览器会限制部分能力，建议用本地服务器。

## 两个入口

- **红蓝靶场**：顶栏「靶场」或终端输入 `range`；
  - 红队：`nmap` / `gobuster` / `hydra` / `ssh` / `curl` / `mysql`；
  - 蓝队：`persona blue` → `alerts` / `netflow` / `trace` / `iptables` / `waf` / `edr` / `patch`。
- **防御值班**：主菜单「防御值班」；`` ` `` 打开实战终端：
  - 取证：`sensors` / `grep` / `tcpdump` / `dig` / `osqueryi` …
  - 控制点：`iptables` / `waf` / `edr` / `ad` / `dns` / `patch`；
  - 复盘：`red` / `why` / `findings` / `mitre`。

## 开发

```powershell
node tools/build-data.mjs      # data/*.json → js/data/game-data.js
node tools/sync-docs-play.mjs  # web/ → ../docs/play/
node tests/range.test.mjs
node tests/console.test.mjs
```

## 边界

所有命令都在本地模拟世界上执行，不发起真实网络请求；目标、账号、漏洞均为虚构。
