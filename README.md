# HACKTI

**终端优先的网络攻防游戏。** 选合同 → 侦察 → 打进去 → 拿 flag → 复盘。
没有 SOC 仪表盘、没有告警列表、没有行动点、没有生活线——启动就是终端。

> 所有目标、账号、漏洞均为虚构；不连接任何真实网络，不包含真实恶意代码。

---

## 玩法

```
hackti> select 02
MISSION 02 // 弱口令  [入门]
...
kali@atk:~$ nmap -sV 203.0.113.10
kali@atk:~$ hydra -l admin -P rockyou.txt ssh://203.0.113.10
kali@atk:~$ ssh admin@203.0.113.10
admin@WEB-01:~$ cat /home/admin/flag.txt
FLAG{weak-ssh-9d21}
```

- **合同**：三个任务，逐级解锁；完成后记录最佳得分。
- **红队**：nmap / gobuster / hydra / ssh / curl / mysql / cat / ps / sudo…
- **蓝队**：`persona blue` → `alerts` / `netflow` / `http-log` / `trace` / `iptables` / `waf` / `edr` / `patch`
- **怀疑度**：扫描、爆破、上传越多，蓝队越容易封你；到 100% 行动失败。
- **时间**：每条动作消耗回合，超时失败。
- **复盘**：`debrief` 给 ATT&CK 链、告警和「哪一步能被拦住」。

### 三个合同

| id | 任务 | 难度 | 目标 |
|---|---|---|---|
| `upload` | 01 上传点 | 入门 | Web 上传 → webshell → 读配置 → 查数据库 |
| `weak-ssh` | 02 弱口令 | 入门 | 只靠 SSH 弱口令，拿 admin 家目录的 flag |
| `pivot` | 03 三跳横向 | 进阶 | 暴露终端 → 内网 Web → 数据库，逐级跳 |

合同解锁：01 / 02 默认开放；03 需要先完成任意一个。

---

## 界面

左边是终端，右边是任务 HUD：目标、主机、端口、判断度、网络关系。
没有按钮面板——所有操作都靠命令。

![启动终端](design/realops/截图-HACKTI终端游戏.png)

![任务终端](design/realops/截图-HACKTI任务.png)

---

## 快速开始

### 桌面（Pygame）

```powershell
py -3.10 -m pip install -r requirements.txt
py -3.10 main.py
```

### 网页

```powershell
cd web
py -3.10 -m http.server 8123
# http://127.0.0.1:8123/
```

网页版和桌面版共用 `data/range_missions.json` 与同一套规则引擎。

---

## 怎么工作

```text
World（主机 / 服务 / 用户 / 文件 / DB / 防火墙 / WAF）
  ├─ 红队命令 → 写事件：flow / http / auth / process / file / db
  ├─ 蓝队命令 → 改状态：firewall / waf / edr / patch
  └─ 传感器   → 有损投影：netflow / http / auth / edr / file / db
                     └─ 告警 → 怀疑度 → 蓝队封禁
```

- 规则引擎：`sim/world.py` + `sim/engine.py`；网页镜像 `web/js/core/range.js`
- 应用壳：`hackti_app/`（Pygame）与 `web/js/app.js`（浏览器）
- 任务数据：`data/range_missions.json`
- 进度：桌面 `saves/hackti_progress.json`；网页 `localStorage`

---

## 测试

```powershell
py -3.10 -m pytest tests -q        # 31 passed
cd web
node tests/range.test.mjs          # 24/24
node tools/browser-app.mjs         # 15/15（需要本机 Chrome/Edge）
```

---

## 项目结构

```text
hackti/
├─ main.py                 入口
├─ settings.py             配置与配色
├─ sim/                    世界模型、命令引擎、任务装载
├─ hackti_app/             Pygame 终端应用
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
- 不收集个人信息；网页进度只写入浏览器 `localStorage`。

## License

Apache-2.0
