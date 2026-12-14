# HACKTI · 网页版

终端优先的红队行动游戏，和桌面版共用 `data/range_missions.json` 与同一套规则。

## 运行

```powershell
cd web
py -3.10 -m http.server 8123
# http://127.0.0.1:8123/
```

也可以直接双击 `index.html`（经典脚本，无构建步骤）。

## 玩法

```text
select 02
nmap -sV 203.0.113.10
hydra -l admin -P rockyou.txt ssh://203.0.113.10
ssh admin@203.0.113.10
cat /home/admin/flag.txt
```

- `contracts` / `records` / `select <id>`
- 任务内：`nmap` / `gobuster` / `hydra` / `ssh` / `curl` / `mysql` / `cat` / `ps`
- 蓝队：`persona blue` → `alerts` / `netflow` / `http-log` / `trace` / `iptables` / `waf` / `edr` / `patch`
- `hint` 花 10 分换提示；`debrief` 复盘；`abort` 放弃

## 开发

```powershell
node tools/build-data.mjs      # data/range_missions.json → js/data/game-data.js
node tools/sync-docs-play.mjs  # web/ → ../docs/play/
node tests/range.test.mjs
node tools/browser-app.mjs     # 需要本机 Chrome/Edge
```

## 边界

所有命令都在本地状态机上执行，不发起真实网络请求；目标、账号、漏洞均为虚构。
