# HACKTI

**红蓝对抗的黑客游戏。** 选边，进终端，直接和 AI 打一局：
红队 14 回合内拿齐两个 flag 并 exfil；蓝队守住，或者把红队打到 100% 暴露。
没有 SOC 仪表盘、没有合同列表、没有生活线——启动就是选边和终端。

> 所有目标、账号、漏洞均为虚构；不连接任何真实网络，不包含真实恶意代码。

**详细图文教程：** [docs/guide.html](docs/guide.html)

---

## 一局怎么打

第一次玩，先输入 `tutorial`：

```text
hackti> tutorial
教程有两种：tutorial red（红队）/ tutorial blue（蓝队）
hackti> tutorial red
STEP 1/6 · 侦察
先看目标开放了什么。输入：nmap -sV 203.0.113.10
```

红队教程 8 步：确认身份 → 侦察 → 弱口令 → 登录 → 拿 Web flag → 读配置 → 查库 → exfil。
蓝队教程 7 步：确认身份 → 看告警 → 封 IP → 重置口令 → 修上传 → 杀 shell → 看证据。
输入 `hint` 看提示，`skip` 跳过，`abort` 退出。

```text
hackti> red
SIDE RED // RED TEAM
kali@atk:~$ nmap -sV 203.0.113.10
[蓝队 AI] 封禁了攻击来源 IP，红队需要换出口。
kali@atk:~$ proxy rotate
kali@atk:~$ hydra -l admin -P rockyou.txt ssh://203.0.113.10
kali@atk:~$ ssh admin@203.0.113.10
admin@WEB-01:~$ cat /var/www/html/flag.txt
```
```text
hackti> blue
SIDE BLUE // BLUE TEAM
analyst@soc:~$ alerts
analyst@soc:~$ reset ssh
analyst@soc:~$ iptables -A INPUT -s 203.0.113.77 -j DROP
analyst@soc:~$ trace
```

### 红队

- 目标：14 回合内拿到 **WEB-01 `flag.txt`** 和 **DB-01 `prod.secrets`** 两个 flag，并 `exfil` 外带。
- 工具：`nmap` / `gobuster` / `hydra` / `ssh` / `curl` / `mysql` / `cat` / `sudo`
- 蓝队 AI 会封 IP、打上传补丁、重置口令、杀 shell、轮换数据库账号。
- 被封时用 `proxy rotate` 换出口，代价是怀疑度 +12；本局只有 **2 次**。
- 高级操作：`nmap -sS` 静默扫描（不触发扫描告警，但不抓版本）；`wipe` 清日志（1 次，怀疑度 -25）。
- 拿齐 flag 后还要 `exfil`；蓝队可能封出站，拖你 1 回合。
- 怀疑度到 100% 就输。

### 蓝队

- 目标：守住 14 回合，别让红队拿齐两个 flag。
- 取证：`alerts` / `sensors` / `netflow` / `http-log` / `auth-log` / `edr` / `trace`
- 控制：`iptables -A INPUT -s <ip> -j DROP` / `waf block <path>`
- 根治：`patch upload` / `reset ssh` / `reset db` / `edr kill shell`
- 高级操作：`egress block` 封出站（1 次，拖住 exfil）；`honeypot` 部署蜜罐（1 次，红队扫描时溯源 +15%）。
- 红队 AI 会换出口、重试爆破；只靠封 IP 不够。

### 难度与段位

```text
difficulty easy | normal | hard
red hard
blue easy
profile
```

- easy：16 回合，红队 3 次 proxy，蓝队没有 egress block。
- normal：14 回合，红队 2 次 proxy，蓝队 1 次 egress。
- hard：12 回合，红队 1 次 proxy，蓝队 2 次 egress，AI 更激进。
- 生涯积分/段位/连胜只写本地：桌面 `saves/hackti_career.json`，网页 `localStorage`。

---

## 界面

左边终端，右边对局 HUD：双方目标、两个 flag、怀疑度、蓝队溯源、AI 最近动作。
没有任何按钮面板——全部命令操作。

![选边](design/realops/截图-HACKTI选边.png)

![教程](design/realops/截图-HACKTI教程.png)

![内置手册](design/realops/截图-HACKTI手册.png)

![红队对抗](design/realops/截图-HACKTI新玩法.png)

![蓝队对抗](design/realops/截图-HACKTI蓝队对抗.png)

---

## 快速开始

### 桌面（Pygame）

```powershell
py -3.10 -m pip install -r requirements.txt
py -3.10 main.py
```

或者双击桌面 **HACKTI** 快捷方式。

### 网页

```powershell
cd web
py -3.10 -m http.server 8123
# http://127.0.0.1:8123/
```

网页和桌面共用 `data/range_missions.json`、`sim/` 规则与同一套 AI 逻辑。

---

## 对抗 AI 怎么工作

蓝队 AI 只看告警，不偷看红队终端：

- 看到扫描 → 封 IP（有冷却）
- 看到上传 → 打补丁；看到 webshell → EDR 杀 shell
- 看到爆破 → 重置 SSH 口令
- 看到数据库查询 → 轮换数据库账号

红队 AI 按真实攻击链推进：

- 侦察 → 爆破 → SSH → 读 Web flag → 读配置 → 查库
- 被防火墙拦住 → 换出口；口令被重置 → 重新爆破

---

## 测试

```powershell
py -3.10 -m pytest tests -q        # 49 passed
cd web
node tests/range.test.mjs          # 27/27
node tests/career.test.mjs         # 生涯积分
node tools/browser-app.mjs         # 25/25（需要本机 Chrome/Edge）
```

---

## 项目结构

```text
hackti/
├─ main.py                 入口
├─ settings.py             配置与配色
├─ sim/                    世界模型、命令引擎、双 flag
├─ hackti_app/             Pygame 终端 + 对抗 AI
│  ├─ app.py               选边 / 对局 / 结算
│  └─ duel.py              蓝队 AI / 红队 AI / 胜负
├─ data/range_missions.json
├─ web/                    终端优先的网页版
├─ tests/                  Python 测试
├─ docs/                   GitHub Pages（play/ 是同步产物）
└─ .github/workflows/      tests / pages
```

## 安全边界

- 所有目标使用 RFC 5737 文档保留段；域名使用 example 域；
- 不扫描、不连接、不攻击真实主机；命令由本地状态机实现；
- 不包含可运行恶意代码；webshell 只是教学字符串；
- 不收集个人信息；网页不写入任何账号数据。

## License

Apache-2.0
