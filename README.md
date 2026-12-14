# HACKTI · 网络攻防实验室

**先当红队打进去，再切蓝队拦住自己。**

HACKTI 是一个可操作的网络攻防沙盒：命令会改变一个本地小世界的状态，证据由传感器从世界里投影出来——不是预先写好的台词。

> 所有目标、账号、漏洞均为虚构；不连接任何真实网络，不包含真实恶意代码。

---

## 两个模式

### 1. 红蓝靶场（推荐先玩）

```
红队：nmap → gobuster → hydra → ssh → 上传 webshell → 执行 → 读配置 → 查库
蓝队：persona blue → alerts / netflow / http-log / trace
       → iptables / waf block / edr kill / patch
```

- 红队动作真的改变世界：上传会落文件、执行会起进程、查库会写审计；
- 蓝队动作真的改变结果：WAF 让下一次上传 403，防火墙让扫描 `filtered`，EDR 让 shell 404；
- `trace` 打出上一回合的传感器投影；`debrief` 给 ATT&CK 链和「哪一步能被拦住」；
- 每回合 1 tick（hydra 2），10 回合内拿不到 flag 就超时。

场景：`WEB-01`（公网 Web + SSH + 上传点）→ `DB-01`（仅 WEB 可达，flag 在 `prod.secrets`）。

| 任务 | 难度 | 目标 |
| --- | --- | --- |
| `01 上传点` | 入门 | Web 上传点 → webshell → 读配置 → 查库 |
| `02 弱口令` | 入门 | 只靠 SSH 弱口令，拿 admin 家目录的 flag 文件 |
| `03 三跳横向` | 进阶 | 暴露的办公终端 → 内网 Web → 数据库，逐级跳 |

靶场里输入 `missions` 看全部，`mission <id>` 切换。

### 2. 防御值班（10 回合）

夜班 SOC：6 条攻击链、有限的行动点与预算、告警误报、业务 SLA、剧情决策。
在「实战终端」里用真实工具取证、用控制点处置，再用 `why` 看每一步的作用来源。

### 实战终端

防御值班里按 `~`（网页按 `` ` ``）打开：

- **取证**：`sensors` `files` `grep` `tcpdump` `tshark` `dig` `nmap` `ps` `osqueryi` `netstat` `yara` `whois`
- **控制点**：`iptables` / `nft` / `ufw`、`waf`、`edr`、`ad`、`dns sinkhole`、`patch`
- **复盘**：`findings`、`trace`、`debrief`

---

## 快速开始

### Pygame

```powershell
py -3.10 -m pip install -r requirements.txt
py -3.10 main.py
```

主菜单 →「进入红蓝靶场」；或「防御值班」→ 按 `~` 打开实战终端。

### 网页

```powershell
cd web
py -3.10 -m http.server 8123
# 打开 http://127.0.0.1:8123/
```

顶栏「靶场」进入红蓝靶场；`` ` `` 打开终端。

### 试一遍靶场

```text
nmap -sV 203.0.113.10
gobuster dir -u http://203.0.113.10 -w common.txt
hydra -l admin -P rockyou.txt ssh://203.0.113.10
ssh admin@203.0.113.10
curl -F "file=@shell.php" http://203.0.113.10/upload.php
curl "http://203.0.113.10/uploads/shell.php?cmd=id"
cat /var/www/html/config.php
mysql -h 10.0.1.30 -u dbadmin -p S3cretDb! -e "select * from secrets"
```

再切蓝队：

```text
persona blue
alerts
netflow
http-log
trace
iptables -A INPUT -s 203.0.113.77 -j DROP
waf block /upload.php
edr kill shell
patch upload
persona red
```

---

## 它是怎么工作的

```text
World（主机/服务/用户/文件/DB/防火墙/WAF/回合）
  ├─ 红队命令 → 写事件：flow / http / auth / process / file / db
  ├─ 蓝队命令 → 改状态：firewall / waf / edr / patch
  └─ 传感器   → 有损投影：netflow / http / auth / edr / file / db
                     └─ 告警：端口扫描 / 爆破 / 上传 / webshell / 查库
```

- 规则引擎：`sim/world.py` + `sim/engine.py`（网页镜像 `web/js/core/range.js`）；
- 场景数据：`data/range_lab.json`；
- 防御值班：`systems/telemetry.py` + `systems/console.py`（证据、工具、控制点）；
- 攻击链内容：`data/ops.json`。

**关键边界**：命令只在本地模型上执行；代码中没有 `socket` / `fetch` / `XMLHttpRequest`。

---

## 截图

![主菜单](design/realops/截图-HACKTI菜单.png)

![红蓝靶场](design/realops/截图-HACKTI靶场.png)

![实战终端](design/realops/截图-HACKTI终端.png)

---

## 测试

```powershell
# Python
py -3.10 -m pytest tests -q            # 231 passed
py -3.10 main.py --selftest

# 网页逻辑
cd web
node tests/logic.test.mjs              # 35/35
node tests/zscript.test.mjs            # 20/20
node tests/defense.test.mjs            # 19/19
node tests/console.test.mjs            # 25/25
node tests/range.test.mjs              # 24/24

# 浏览器（需要本机 Chrome/Edge）
node tools/browser-terminal.mjs        # 37/37
node tools/browser-smoke.mjs           # 41/41
```

---

## 项目结构

```text
hackti/
├─ main.py / game.py / settings.py     Pygame 入口、主循环、常量
├─ sim/                                红蓝靶场世界模型与命令引擎
├─ systems/                            传感器、证据、工具、控制点
├─ ui/                                 Pygame 界面（含实战终端 / 靶场）
├─ data/                               events / devices / ops / range_lab …
├─ tests/                              Python 单元与回归测试
├─ web/                                网页版（无构建步骤）
│  ├─ js/core/  js/ui/  css/           规则、渲染、样式
│  └─ tools/  tests/                   数据构建、浏览器测试、逻辑测试
├─ docs/                               GitHub Pages（play/ 是同步产物）
└─ .github/workflows/                  tests / pages
```

---

## 安全与边界

- 全部为虚构数据：IP 使用 RFC 5737 文档保留段，域名使用 example 域；
- 不扫描、不连接、不攻击任何真实主机；靶场命令由本地状态机实现；
- 不包含可运行的恶意代码；webshell 只是教学字符串，不会被执行；
- 游戏不收集个人信息，网页版进度只写入浏览器 `localStorage`。

## License

MIT
