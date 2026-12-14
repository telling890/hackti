# HACKTI · 网页版

终端优先的红蓝对抗游戏，和桌面版共用 `data/range_missions.json`、`sim/` 规则与同一套 AI 逻辑。

## 运行

```powershell
cd web
py -3.10 -m http.server 8123
# http://127.0.0.1:8123/
```

也可以直接双击 `index.html`（经典脚本，无构建步骤）。

## 对抗

```text
red
nmap -sV 203.0.113.10
proxy rotate
hydra -l admin -P rockyou.txt ssh://203.0.113.10
ssh admin@203.0.113.10
cat /var/www/html/flag.txt
```

```text
blue
alerts
reset ssh
iptables -A INPUT -s 203.0.113.77 -j DROP
trace
```

- 红队：14 回合内拿 WEB / DB 两个 flag；怀疑度 100% 判负。
- 蓝队：守住 14 回合；红队拿齐两个 flag 判负。
- 命令：`status` / `map` / `help` / `rematch` / `switch` / `abort`

## 开发

```powershell
node tools/build-data.mjs      # data/range_missions.json → js/data/game-data.js
node tools/sync-docs-play.mjs  # web/ → ../docs/play/
node tests/range.test.mjs
node tools/browser-app.mjs     # 需要本机 Chrome/Edge
```

## 边界

所有命令都在本地状态机上执行，不发起真实网络请求；目标、账号、漏洞均为虚构。
