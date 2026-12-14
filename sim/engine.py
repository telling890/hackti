# -*- coding: utf-8 -*-
"""红蓝靶场命令引擎：把真实工具语义落到 World 上。

红队命令：nmap / gobuster / hydra / ssh / curl / mysql / cat / ls / ps / netstat …
蓝队命令：alerts / sensors / netflow / http-log / auth-log / iptables / waf / edr / patch
切换：persona red|blue；复盘：trace / debrief。

所有命令都在本地 World 上执行，不发起任何真实网络请求。
"""

from __future__ import annotations

import re
import shlex
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

from sim.world import World, build_world, load_missions
from sim.line import Line, out

WEAK_PASSWORDS = {"Summer2026!", "Wang2026!", "admin", "123456", "Password1", "admin123"}


class RangeEngine:
    def __init__(self, world: World) -> None:
        self.world = world
        self.missions: list[dict[str, Any]] = []
        self.mission_id = world.range_id
        self.history: list[str] = []
        self.commands_run: list[str] = []
        self.handlers: dict[str, Callable[[list[str]], list[Line]]] = {
            "help": self.cmd_help,
            "missions": self.cmd_missions,
            "mission": self.cmd_mission,
            "status": self.cmd_status,
            "clear": self.cmd_clear,
            "exit": self.cmd_exit,
            "persona": self.cmd_persona,
            "trace": self.cmd_trace,
            "debrief": self.cmd_debrief,
            "nmap": self.cmd_nmap,
            "gobuster": self.cmd_gobuster,
            "hydra": self.cmd_hydra,
            "ssh": self.cmd_ssh,
            "curl": self.cmd_curl,
            "mysql": self.cmd_mysql,
            "proxy": self.cmd_proxy,
            "wipe": self.cmd_wipe,
            "exfil": self.cmd_exfil,
            "egress": self.cmd_egress,
            "honeypot": self.cmd_honeypot,
            "cat": self.cmd_cat,
            "ls": self.cmd_ls,
            "pwd": self.cmd_pwd,
            "whoami": self.cmd_whoami,
            "id": self.cmd_id,
            "ps": self.cmd_ps,
            "netstat": self.cmd_netstat,
            "sudo": self.cmd_sudo,
            "uname": self.cmd_uname,
            "find": self.cmd_find,
            "grep": self.cmd_grep,
            "alerts": self.cmd_alerts,
            "sensors": self.cmd_sensors,
            "netflow": self.cmd_netflow,
            "http-log": self.cmd_http_log,
            "auth-log": self.cmd_auth_log,
            "iptables": self.cmd_iptables,
            "waf": self.cmd_waf,
            "edr": self.cmd_edr,
            "patch": self.cmd_patch,
            "reset": self.cmd_reset,
        }
        self.aliases = {"?": "help", "h": "help", "quit": "exit", "q": "exit", "ll": "ls", "dir": "ls"}

    # ------------------------------------------------------------------
    @classmethod
    def load(cls, mission_id: str | None = None, path: Path | str | None = None) -> "RangeEngine":
        missions = load_missions(path)
        chosen = missions[0]
        if mission_id:
            for item in missions:
                if str(item.get("id", "")) == str(mission_id):
                    chosen = item
                    break
        engine = cls(World(chosen))
        engine.missions = missions
        engine.mission_id = str(chosen.get("id", ""))
        return engine

    @property
    def prompt(self) -> str:
        if self.world.persona == "blue":
            return "blue@hackti:~$"
        if self.world.shell_host == "ATK":
            return "kali@atk:~$"
        host = self.world.shell_host
        return f"{self.world.shell_user}@{host}:{self.world.cwd}$"

    def run(self, text: str) -> list[Line]:
        raw = str(text or "").strip()
        if not raw:
            return []
        self.history.append(raw)
        self.commands_run.append(raw)
        if len(self.history) > 200:
            self.history = self.history[-200:]
        try:
            argv = shlex.split(raw)
        except ValueError as exc:
            return [out(f"bash: {exc}", "err")]
        if not argv:
            return []
        name = argv[0].lower()
        name = self.aliases.get(name, name)
        handler = self.handlers.get(name)
        if handler is None:
            return [out(f"bash: {argv[0]}: command not found", "err"), out("输入 help 看可用命令。", "hint")]
        start_tick = self.world.tick
        start_actions = self.world.actions
        try:
            result = handler(argv[1:]) or []
        except Exception as exc:  # 不让一个命令把靶场打崩
            return [out(f"{name}: 执行失败（{type(exc).__name__}: {exc}）", "err")]
        if self.world.actions != start_actions:
            self.world.last_tick = start_tick
            self.world.last_command = raw
        return result

    # ------------------------------------------------------------------
    # 公共
    # ------------------------------------------------------------------
    def _tick(self, cost: int = 1) -> None:
        self.world.refresh_alerts()
        self.world.actions += 1
        self.world.advance(cost)

    def _ended(self) -> list[Line] | None:
        if self.world.flag_read and not self.world.duel_flags:
            return [out("flag 已经拿到。输入 debrief 复盘，或 persona blue 切到防守方。", "ok")]
        if self.world.detection >= 100 and not self.world.tutorial:
            return [
                out("蓝队已经封禁了你的来源 IP，行动暴露。输入 debrief 复盘。", "err"),
                out("提示：扫描、爆破、上传都会让怀疑度上升；quiet 一点。", "hint"),
            ]
        if self.world.tick > self.world.max_ticks:
            return [out("回合用完了。输入 debrief 复盘。", "warn")]
        return None

    def _is_blue(self) -> bool:
        return self.world.persona == "blue"

    def _source_host(self) -> str:
        """命令从哪台主机发出：攻击机，或当前已登录的跳板机。"""
        host = str(self.world.shell_host)
        return "ATK" if host == "ATK" else host

    def _source_ip(self) -> str:
        host = self.world.hosts.get(self._source_host())
        return host.ip if host is not None else self.world.attacker_ip

    def _red_only(self) -> list[Line] | None:
        if self._is_blue():
            return [out("蓝队视角不能替攻击者操作。输入 persona red 切回红队。", "err")]
        return None

    def _blue_only(self) -> list[Line] | None:
        if not self._is_blue():
            return [out("这是蓝队控制点。先输入 persona blue 切到防守方。", "err")]
        return None

    def _shell_only(self) -> list[Line] | None:
        if self._is_blue():
            return [out("蓝队视角不直接操作目标 shell。输入 persona red 切回红队。", "err")]
        return None

    def _host_from_url(self, url: str) -> tuple[Any, Any]:
        parsed = urlparse(url if "://" in url else f"http://{url}")
        host = self.world.host(parsed.hostname or "")
        return host, parsed

    # ------------------------------------------------------------------
    # 信息
    # ------------------------------------------------------------------
    def cmd_help(self, args: list[str]) -> list[Line]:
        return [
            out("红蓝靶场 · 命令", "head"),
            out("任务：missions 看全部；mission <id> 重开某个任务"),
            out("红队：nmap gobuster hydra ssh curl mysql cat ls ps netstat sudo proxy rotate wipe exfil"),
            out("蓝队：alerts sensors netflow http-log auth-log iptables waf edr patch reset ssh|db egress honeypot"),
            out("通用：persona red|blue status trace debrief exit clear"),
            out("示例：nmap -sV 203.0.113.10 → gobuster dir -u http://203.0.113.10 -w common.txt", "dim"),
            out("      curl -F \"file=@shell.php\" http://203.0.113.10/upload.php", "dim"),
            out("      persona blue → iptables -A INPUT -s 203.0.113.77 -j DROP", "dim"),
        ]

    def cmd_missions(self, args: list[str]) -> list[Line]:
        if not self.missions:
            return [out("没有可用任务。", "warn")]
        lines = [out("红蓝靶场 · 任务列表", "head")]
        for item in self.missions:
            mark = "▶" if str(item.get("id")) == self.mission_id else " "
            lines.append(
                out(
                    f" {mark} {item.get('code', '—')}  {item.get('name', '?')}  [{item.get('difficulty', '')}]  "
                    f"id={item.get('id', '')}",
                    "ok" if mark == "▶" else "out",
                )
            )
            lines.append(out(f"      {str(item.get('briefing', '')).splitlines()[0] if item.get('briefing') else ''}", "dim"))
        lines.append(out("切换：mission <id>，例如 mission weak-ssh", "hint"))
        return lines

    def cmd_mission(self, args: list[str]) -> list[Line]:
        if not args:
            return self.cmd_missions(args)
        target = str(args[0])
        chosen = next((item for item in self.missions if str(item.get("id")) == target), None)
        if chosen is None:
            return [out(f"没有这个任务：{target}（输入 missions 查看）", "err")]
        self.world = World(chosen)
        self.mission_id = target
        lines = [out(f"已载入任务 {chosen.get('code', '')} · {chosen.get('name', '')}（{chosen.get('difficulty', '')}）", "ok")]
        for row in str(chosen.get("briefing", "")).splitlines():
            lines.append(out(row, "dim" if row else "out"))
        lines.append(out("先 nmap -sV <目标>；输入 missions 可切换任务。", "hint"))
        return lines

    def cmd_status(self, args: list[str]) -> list[Line]:
        w = self.world
        host = w.shell_host
        shell = "无" if not w.shell_uploaded else ("已失效" if w.shell_dead else "存活")
        lines = [
            out(f"任务 {w.code} · {w.name}（{w.difficulty}）", "head"),
            out(f"回合 {min(w.tick, w.max_ticks)}/{w.max_ticks}  ·  {w.clock}  ·  身份 {w.persona}"),
            out(f"蓝队怀疑度 {w.detection}%  ·  告警 {len(w.alerts)} 条"),
            out(f"flags {w.flags_count}/{w.flags_total}  ·  蓝队溯源 {w.blue_trace}%"),
            out(f"exfil {'已完成' if w.exfiltrated else '未完成'}  ·  proxy {w.proxy_charges}/2  ·  wipe {w.wipe_charges}/1"),
            out(f"蓝队：egress {w.egress_charges}/1  ·  honeypot {w.honeypot_charges}/1"),
            out(f"当前 shell：{host}（{w.shell_user}）  目录 {w.cwd}"),
            out(f"告警 {len(w.alerts)} 条 · 失败 {w.failed} 次 · webshell {shell}"),
            out(f"防火墙规则 {len(w.firewall)} 条 · WAF 规则 {len(w.waf_rules)} 条 · 上传点补丁 {'已装' if w.patched_upload else '未装'}"),
        ]
        if w.flag_read:
            lines.append(out(f"flag：{w.flag_value}", "ok"))
        return lines

    def cmd_clear(self, args: list[str]) -> list[Line]:
        return [out("", "clear")]

    def cmd_exit(self, args: list[str]) -> list[Line]:
        if self.world.shell_host != "ATK":
            self.world.shell_host = "ATK"
            self.world.shell_user = self.world.attacker_user
            self.world.cwd = str(self.world.attacker.get("cwd", "/home/kali"))
            return [out("已退出目标 shell，回到攻击机。", "ok")]
        return [out("", "exit")]

    def cmd_persona(self, args: list[str]) -> list[Line]:
        if not args or args[0] not in ("red", "blue"):
            return [out("用法：persona red|blue", "hint")]
        self.world.persona = args[0]
        if args[0] == "blue":
            return [
                out("已切到蓝队视角。你仍然在同一个世界上——刚才红队的每一步都留下了证据。", "ok"),
                out("试试：alerts / netflow / http-log / auth-log / trace", "dim"),
                out("然后：iptables -A INPUT -s 203.0.113.77 -j DROP / waf block /upload.php / edr kill shell", "dim"),
            ]
        return [out("已切回红队视角。", "ok")]

    def cmd_trace(self, args: list[str]) -> list[Line]:
        tick = self.world.last_tick
        w = self.world
        lines = [out(f"防守方在第 {tick} 回合能看到什么（传感器投影）", "head")]
        flows = w.sensor_netflow(tick)
        https = w.sensor_http(tick)
        auths = w.sensor_auth(tick)
        procs = w.sensor_edr(tick)
        files = w.sensor_files(tick)
        dbs = w.sensor_db(tick)
        alerts = [item for item in w.alerts if item.tick == tick]
        if flows:
            lines.append(out(f"[netflow] {len(flows)} 条连接", "dim"))
            for item in flows[:6]:
                lines.append(
                    out(
                        f"  {w.clock} {item['src_ip']}:{item['src_port']} → {item['dst_ip']}:{item['dst_port']}/{item['proto']} "
                        f"{item['bytes']} 字节"
                    )
                )
        if https:
            lines.append(out(f"[http] {len(https)} 条请求", "dim"))
            for item in https[:6]:
                lines.append(
                    out(
                        f"  {item['src_ip']} {item['method']} {item['path']} → {item['status']} ({item['bytes']} B)"
                    )
                )
        if auths:
            lines.append(out(f"[auth] {len(auths)} 条认证", "dim"))
            for item in auths[:6]:
                lines.append(
                    out(
                        f"  {item['host']} user={item['user']} from {item['src_ip']} "
                        f"{'成功' if item['success'] else '失败'}"
                    )
                )
        if procs:
            lines.append(out(f"[edr] {len(procs)} 条进程", "dim"))
            for item in procs[:6]:
                lines.append(
                    out(
                        f"  {item['host']} {item['parent']} → {item['process']}: {item['cmdline']}"
                    )
                )
        if files:
            lines.append(out(f"[file] {len(files)} 条文件事件", "dim"))
            for item in files[:6]:
                lines.append(out(f"  {item['host']} {item['action']} {item['path']}"))
        if dbs:
            lines.append(out(f"[db] {len(dbs)} 条查询", "dim"))
            for item in dbs[:6]:
                lines.append(out(f"  {item['host']} {item['user']}: {item['query'][:100]}"))
        if alerts:
            lines.append(out("[告警]", "head"))
            for item in alerts:
                lines.append(out(f"  {item.severity} · {item.title}（{item.sensor}）：{item.detail}", "warn"))
        if not (flows or https or auths or procs or files or dbs or alerts):
            lines.append(out("这一回合没有留下任何传感器证据。", "warn"))
        lines.append(out("注意：证据取决于传感器——pcap 看得到明文 HTTP，SSH 只剩加密流量。", "hint"))
        return lines

    def cmd_debrief(self, args: list[str]) -> list[Line]:
        w = self.world
        if w.flag_read:
            outcome = "拿到 flag"
        elif w.detection >= 100:
            outcome = "被蓝队封禁"
        elif w.tick > w.max_ticks:
            outcome = "超时"
        else:
            outcome = "未拿到"
        lines = [
            out("复盘 · 红蓝靶场", "head"),
            out(f"结果：{outcome} · {w.grade()} · 得分 {w.score()}", "ok" if w.flag_read else "warn"),
            out(f"用了 {min(w.tick - 1, w.max_ticks)}/{w.max_ticks} 回合 · 告警 {len(w.alerts)} 条 · 失败 {w.failed} 次"),
        ]
        if w.flag_value:
            lines.append(out(f"flag：{w.flag_value}", "ok"))
        lines.append(out("攻击链（ATT&CK）：", "head"))
        chain = list(w.scenario.get("kill_chain") or [
            ("侦察", "T1595 主动扫描", "nmap / gobuster"),
            ("初始访问", "T1190 利用公开应用", "上传点 / webshell"),
            ("执行", "T1059 命令执行", "curl cmd=…"),
            ("凭据访问", "T1552 配置文件中的凭据", "cat config.php"),
            ("收集", "T1005 从数据库收集", "mysql -e 'select …'"),
        ])
        for tactic, technique, tool in chain:
            lines.append(out(f"  {tactic:<6} {technique:<24} {tool}"))
        if w.alerts:
            lines.append(out("防守方看到了什么：", "head"))
            for item in w.alerts:
                lines.append(
                    out(f"  第{item.tick}回合 · {item.severity} · {item.title}（{item.sensor}）：{item.detail}", "warn")
                )
        lines.append(out("如果重来，哪一步能被拦住：", "head"))
        for lesson in (w.scenario.get("lessons") or []):
            lines.append(out(f"  · {lesson}", "dim"))
        return lines

    # ------------------------------------------------------------------
    # 红队：侦察
    # ------------------------------------------------------------------
    def cmd_nmap(self, args: list[str]) -> list[Line]:
        blocked = self._red_only()
        if blocked:
            return blocked
        ended = self._ended()
        if ended:
            return ended
        ports_spec = ""
        stealth = "-sS" in args or "--stealth" in args
        if "-p" in args:
            try:
                ports_spec = args[args.index("-p") + 1]
            except IndexError:
                return [out("nmap: -p 缺少端口", "err")]
        targets = [item for item in args if not item.startswith("-") and item != ports_spec]
        if not targets:
            return [out("nmap: 缺少目标", "err")]
        host = self.world.host(targets[0])
        if host is None:
            self.world.fail()
            self._tick()
            return [out(f"Failed to resolve \"{targets[0]}\".", "err")]
        w = self.world
        if w.firewall_blocks(self._source_ip()):
            w.firewall_log.append({"tick": w.tick, "src": w.attacker_ip, "action": "drop"})
            self._tick()
            return [
                out("Starting Nmap 7.94 ( https://nmap.org )", "dim"),
                out("Note: Host seems down. If it is really up, but blocking our ping probes, try -Pn", "warn"),
                out("All 1000 scanned ports on the host are in ignored states.", "warn"),
                out("（防火墙把来自 203.0.113.77 的包丢了）", "hint"),
            ]
        if not w.can_reach(self._source_host(), host.host_id):
            self.world.fail()
            self._tick()
            return [
                out("Starting Nmap 7.94 ( https://nmap.org )", "dim"),
                out(f"Note: Host seems down. ({host.ip} 不在可达网段)", "warn"),
            ]
        if ports_spec:
            ports: list[int] = []
            for part in ports_spec.split(","):
                if "-" in part:
                    start, end = part.split("-", 1)
                    ports.extend(range(int(start), int(end) + 1))
                else:
                    ports.append(int(part))
        else:
            ports = [21, 22, 80, 443, 3306, 8080]
        for port in ports:
            w.add_flow(self._source_host(), host.host_id, port, stealth=stealth)
        open_ports = sorted(port for port in ports if port in host.services)
        self._tick()
        lines = [
            out("Starting Nmap 7.94 ( https://nmap.org ) at " + w.clock, "dim"),
            out(f"Nmap scan report for {host.name} ({host.ip})", "ok"),
            out("Host is up (0.00042s latency).", "dim"),
            out("PORT     STATE SERVICE" + ("" if stealth else "  VERSION"), "head"),
        ]
        for port in ports:
            if port in host.services:
                info = host.services[port]
                if stealth:
                    lines.append(out(f"{port:<8} open  {info.get('name', '?')}"))
                else:
                    lines.append(out(f"{port:<8} open  {info.get('name', '?'):<8} {info.get('version', '')}"))
            else:
                lines.append(out(f"{port:<8} closed"))
        lines.append(out("Nmap done: 1 IP address (1 host up) scanned in 0.42 seconds", "dim"))
        if stealth:
            lines.append(out("（-sS 半开扫描：只确认端口，不抓版本，也不触发扫描告警）", "hint"))
        if w.honeypot_active:
            w.honeypot_active = False
            w.blue_trace = min(100, w.blue_trace + 15)
            lines.append(out("[蓝队蜜罐] 扫描命中了诱饵服务：蓝队溯源 +15%。", "warn"))
        return lines

    def cmd_gobuster(self, args: list[str]) -> list[Line]:
        blocked = self._red_only()
        if blocked:
            return blocked
        ended = self._ended()
        if ended:
            return ended
        url = ""
        for index, item in enumerate(args):
            if item.startswith("http://") or item.startswith("https://"):
                url = item
            elif item == "-u" and index + 1 < len(args):
                url = args[index + 1]
        if not url:
            return [out("gobuster: 缺少 -u URL", "err")]
        host, parsed = self._host_from_url(url)
        if host is None or 80 not in host.services:
            self.world.fail()
            self._tick()
            return [out("Error: unable to connect to the target.", "err")]
        w = self.world
        if w.firewall_blocks(self._source_ip()):
            self._tick()
            return [out("Error: dial tcp: i/o timeout（防火墙）", "err")]
        paths = {
            "/": (200, 612),
            "/index.php": (200, 612),
            "/admin": (301, 0),
            "/upload.php": (200, 142),
            "/config.php": (403, 162),
            "/uploads/": (200, 0),
            "/backup.zip": (404, 0),
        }
        for path, (status, size) in paths.items():
            w.add_http(self._source_host(), host.host_id, "GET", path, status, body="")
        self._tick()
        lines = [
            out("===============================================================", "dim"),
            out("Gobuster v3.6", "dim"),
            out("===============================================================", "dim"),
            out(f"[+] Url: {url}"),
            out("[+] Wordlist: /usr/share/wordlists/dirb/common.txt"),
            out("===============================================================", "dim"),
        ]
        for path, (status, size) in paths.items():
            if status in (200, 301):
                lines.append(out(f"{path:<20} (Status: {status}) [Size: {size}]"))
        lines.append(out("===============================================================", "dim"))
        lines.append(out("发现了 /upload.php 和 /uploads/：上传点通常就是入口。", "hint"))
        return lines

    def cmd_hydra(self, args: list[str]) -> list[Line]:
        blocked = self._red_only()
        if blocked:
            return blocked
        ended = self._ended()
        if ended:
            return ended
        user = ""
        if "-l" in args and args.index("-l") + 1 < len(args):
            user = args[args.index("-l") + 1]
        target = ""
        for item in args:
            if item.startswith("ssh://"):
                target = item.split("://", 1)[1]
        if not target:
            target = next((item for item in args if item and not item.startswith("-") and item != user), "")
        host = self.world.host(target)
        if host is None or 22 not in host.services:
            self.world.fail()
            self._tick()
            return [out("Hydra: target does not have SSH open.", "err")]
        w = self.world
        if w.firewall_blocks(self._source_ip()):
            self._tick()
            return [out("Hydra: connect timeout（防火墙）", "err")]
        if not w.can_reach(self._source_host(), host.host_id):
            self._tick()
            return [out("Hydra: connect: No route to host", "err")]
        account = user or "admin"
        for password in ("123456", "Password1", "admin123"):
            w.add_auth(host.host_id, account, self._source_ip(), False)
        real = host.users.get(account, {}).get("password")
        if not real or str(real) not in WEAK_PASSWORDS:
            self._tick(2)
            return [
                out("Hydra: 0 valid passwords found", "warn"),
                out("（这个口令不在弱口令字典里；换强口令确实能挡住 hydra）", "hint"),
            ]
        w.add_auth(host.host_id, account, self._source_ip(), True)
        w.add_cred(host.host_id, account)
        self._tick(2)
        return [
            out("Hydra v9.5 (c) 2023 by van Hauser/THC", "dim"),
            out("[22][ssh] host: " + host.ip + "   login: " + account + "   password: " + real, "ok"),
            out("1 valid password found", "ok"),
            out("（弱口令是真实攻击里最常见的入口之一）", "hint"),
        ]

    # ------------------------------------------------------------------
    # 红队：进入与执行
    # ------------------------------------------------------------------
    def cmd_ssh(self, args: list[str]) -> list[Line]:
        blocked = self._red_only()
        if blocked:
            return blocked
        ended = self._ended()
        if ended:
            return ended
        target = next((item for item in args if not item.startswith("-")), "")
        user = ""
        if "@" in target:
            user, target = target.split("@", 1)
        host = self.world.host(target)
        if host is None or 22 not in host.services:
            self.world.fail()
            self._tick()
            return [out("ssh: connect to host: Connection refused", "err")]
        w = self.world
        if w.firewall_blocks(self._source_ip()):
            self._tick()
            return [out("ssh: connect to host: Connection timed out", "err")]
        if not w.can_reach(self._source_host(), host.host_id):
            self._tick()
            return [out("ssh: connect to host: No route to host", "err")]
        account = user or ("admin" if "admin" in host.users else next(iter(host.users), "root"))
        if not w.has_cred(host.host_id, account):
            w.add_auth(host.host_id, account, self._source_ip(), False)
            self._tick()
            return [out(f"{account}@{host.ip}: Permission denied (publickey,password).", "err")]
        w.add_auth(host.host_id, account, self._source_ip(), True)
        w.shell_host = host.host_id
        w.shell_user = account
        w.cwd = f"/home/{account}" if account != "www-data" else "/var/www/html"
        self._tick()
        return [
            out(f"Welcome to {host.os}", "dim"),
            out(f"{account}@{host.host_id}:{w.cwd}$", "ok"),
            out("你已经在目标主机上了。试试 whoami / id / cat /var/www/html/config.php", "hint"),
        ]

    def cmd_curl(self, args: list[str]) -> list[Line]:
        blocked = self._red_only()
        if blocked:
            return blocked
        ended = self._ended()
        if ended:
            return ended
        url = next((item for item in args if item.startswith("http://") or item.startswith("https://")), "")
        if not url:
            return [out("curl: 缺少 URL", "err")]
        host, parsed = self._host_from_url(url)
        if host is None or 80 not in host.services:
            self.world.fail()
            self._tick()
            return [out("curl: (7) Failed to connect", "err")]
        w = self.world
        if w.firewall_blocks(self._source_ip()):
            self._tick()
            return [out("curl: (28) Failed to connect to host: Connection timed out", "err")]
        if not w.can_reach(self._source_host(), host.host_id):
            self._tick()
            return [out("curl: (7) Failed to connect to host: No route to host", "err")]
        path = parsed.path or "/"
        upload = any(item == "-F" for item in args) or any(item.startswith("file=@") for item in args)
        method = "POST" if upload else "GET"
        query = parse_qs(parsed.query)
        if upload and path.startswith("/upload.php"):
            if w.waf_blocks(path) or w.patched_upload:
                w.add_http(self._source_host(), host.host_id, "POST", path, 403, body="403 Forbidden")
                self._tick()
                return [
                    out('<html><head><title>403 Forbidden</title></head><body>', "dim"),
                    out("<center><h1>403 Forbidden</h1></center><hr><center>nginx</center>", "warn"),
                    out("（上传被拦：WAF 规则或上传点补丁生效了）", "hint"),
                ]
            w.shell_uploaded = True
            w.shell_dead = False
            w.files.append({"tick": w.tick, "host": host.host_id, "path": "/var/www/html/uploads/shell.php", "action": "created", "owner": "www-data", "size": 91})
            w.add_http(self._source_host(), host.host_id, "POST", path, 200, body="uploaded")
            w.add_file(host.host_id, "/var/www/html/uploads/shell.php", "created", owner="www-data", size=91)
            self._tick()
            return [
                out("HTTP/1.1 200 OK", "dim"),
                out("uploaded", "ok"),
                out("shell.php 已落到 /var/www/html/uploads/ —— 下一步用 cmd= 执行命令。", "hint"),
            ]
        if path.startswith("/uploads/shell.php"):
            if not w.shell_uploaded or w.shell_dead:
                w.add_http(self._source_host(), host.host_id, "GET", path, 404, body="404")
                self._tick()
                return [out("<html><title>404 Not Found</title></html>", "warn"), out("（webshell 不存在或已被 EDR 杀掉）", "hint")]
            command = str((query.get("cmd") or ["id"])[0])
            w.add_http(self._source_host(), host.host_id, "GET", path, 200, body=command)
            w.add_process(host.host_id, "www-data", "sh", f"sh -c {command}", parent="php-fpm", parent_pid=812)
            result = self._web_exec(host, command)
            self._tick()
            return [out(f"$ {command}", "cmd"), out(result or "(无输出)")]
        w.add_http(self._source_host(), host.host_id, "GET", path, 200, body="Night Shift Shop")
        self._tick()
        return [out("HTTP/1.1 200 OK"), out("Night Shift Shop")]

    def _web_exec(self, host: Any, command: str) -> str:
        w = self.world
        text = command.strip()
        if text in ("id", "whoami"):
            return "uid=33(www-data) gid=33(www-data) groups=33(www-data)"
        if text == "uname -a":
            return f"Linux {host.host_id.lower()} 5.4.0-152-generic #169-Ubuntu SMP x86_64 GNU/Linux"
        if text == "ls" or text.startswith("ls "):
            return "index.php  upload.php  config.php  uploads"
        if text.startswith("cat "):
            path = text[4:].strip()
            if path in host.files:
                content = host.files[path]
                if "db_pass" in content:
                    w.known_db_creds = ("dbadmin", "S3cretDb!")
                return content
            return f"cat: {path}: No such file or directory"
        if text.startswith("find"):
            return "/var/www/html/config.php\n/var/www/html/upload.php"
        return "sh: command not found"

    def cmd_mysql(self, args: list[str]) -> list[Line]:
        blocked = self._red_only()
        if blocked:
            return blocked
        ended = self._ended()
        if ended:
            return ended
        w = self.world
        host_token = ""
        if "-h" in args and args.index("-h") + 1 < len(args):
            host_token = args[args.index("-h") + 1]
        user = ""
        if "-u" in args and args.index("-u") + 1 < len(args):
            user = args[args.index("-u") + 1]
        password = ""
        if "-p" in args and args.index("-p") + 1 < len(args):
            password = args[args.index("-p") + 1]
        query = ""
        if "-e" in args and args.index("-e") + 1 < len(args):
            query = args[args.index("-e") + 1]
        host = w.host(host_token) if host_token else None
        if host is None or 3306 not in host.services:
            self.world.fail()
            self._tick()
            return [out("ERROR 2003 (HY000): Can't connect to MySQL server (110)", "err")]
        if w.shell_host == "ATK":
            self.world.fail()
            self._tick()
            return [
                out("ERROR 2003 (HY000): Can't connect to MySQL server on '10.0.1.30:3306' (110)", "err"),
                out("（数据库不在公网暴露面上：需要先拿到一台内网主机做跳板）", "hint"),
            ]
        if not w.can_reach(w.shell_host, host.host_id):
            self.world.fail()
            self._tick()
            return [out("ERROR 2003 (HY000): No route to host", "err")]
        creds = w.known_db_creds or ((user, password) if user and password else None)
        valid = False
        if creds:
            account = host.users.get(creds[0])
            valid = bool(account and str(account.get("password", "")) == str(creds[1]))
        if not valid:
            self.world.fail()
            self._tick()
            return [out("ERROR 1045 (28000): Access denied for user 'dbadmin'@'10.0.1.20' (using password: YES)", "err")]
        w.add_db(host.host_id, creds[0], query or "select 1", rows=1)
        self._tick()
        objective = w.objective or {}
        table = str(objective.get("table", "secrets"))
        if objective.get("type") == "db" and table.lower() in query.lower():
            database = str(objective.get("database", "prod"))
            rows = host.databases.get(database, {}).get(table, [])
            if rows:
                if w.duel_flags:
                    for flag in w.duel_flags:
                        if flag.get("type") == "db" and str(flag.get("table", "")) == table:
                            w.capture_flag(str(flag.get("id")))
                else:
                    w.flag_read = True
                    w.flag_value = str(objective.get("value") or rows[0].get("flag", ""))
            lines = [out("+----+-------------+---------------------------+", "dim")]
            lines.append(out("| id | name        | flag                      |", "head"))
            lines.append(out("+----+-------------+---------------------------+", "dim"))
            for row in rows:
                lines.append(out(f"| {row.get('id', '')}  | {row.get('name', ''):<11} | {row.get('flag', ''):<25} |", "ok"))
            lines.append(out("+----+-------------+---------------------------+", "dim"))
            lines.append(out("flag 已拿到。输入 debrief 看整条链。", "ok"))
            return lines
        return [out("Query OK, 1 row affected", "dim")]

    def cmd_proxy(self, args: list[str]) -> list[Line]:
        blocked = self._red_only()
        if blocked:
            return blocked
        if not args or args[0].lower() != "rotate":
            return [out("用法：proxy rotate（换一个出口 IP，清掉防火墙封禁）", "hint")]
        w = self.world
        if w.proxy_charges <= 0:
            return [out("代理节点已经用完（本局 2 次）。", "err")]
        before = len(w.firewall)
        w.proxy_charges -= 1
        w.firewall.clear()
        w.shell_host = "ATK"
        w.shell_user = w.attacker_user
        w.cwd = str(w.attacker.get("cwd", "/home/kali"))
        w.detection_bonus += 12
        self._tick()
        return [
            out(f"已切换出口 IP，清掉 {before} 条封禁规则。", "ok"),
            out("代价：蓝队多了一条代理节点线索，怀疑度 +12。", "warn"),
        ]

    def cmd_wipe(self, args: list[str]) -> list[Line]:
        blocked = self._red_only()
        if blocked:
            return blocked
        ended = self._ended()
        if ended:
            return ended
        w = self.world
        if w.wipe_charges <= 0:
            return [out("清日志工具已经用完（本局 1 次）。", "err")]
        w.wipe_charges -= 1
        w.detection_bonus = max(-100, w.detection_bonus - 25)
        self._tick()
        return [
            out("已清理部分入口日志与命令历史，怀疑度 -25。", "ok"),
            out("注意：传感器原始流还在，蓝队仍可能从别处拼出证据。", "warn"),
        ]

    def cmd_exfil(self, args: list[str]) -> list[Line]:
        blocked = self._red_only()
        if blocked:
            return blocked
        ended = self._ended()
        if ended:
            return ended
        w = self.world
        if w.flags_count < w.flags_total:
            return [out(f"还差 flag：当前 {w.flags_count}/{w.flags_total}。", "err")]
        if w.shell_host == "ATK":
            return [out("exfil: 需要先在目标主机上建立 shell。", "err")]
        if w.egress_blocked:
            return [out("exfil: 出站被蓝队临时封锁，等封锁结束再试。", "err")]
        w.exfiltrated = True
        self._tick()
        return [
            out("数据已通过 HTTPS 外带（模拟），任务完成。", "ok"),
            out("红队拿齐两个 flag 并成功 exfil。", "ok"),
        ]

    def cmd_egress(self, args: list[str]) -> list[Line]:
        blocked = self._blue_only()
        if blocked:
            return blocked
        ended = self._ended()
        if ended:
            return ended
        if not args or args[0].lower() != "block":
            return [out("用法：egress block（临时封禁目标出站，阻止 exfil）", "hint")]
        w = self.world
        if w.egress_charges <= 0:
            return [out("出站封锁已经用完（本局 1 次）。", "err")]
        w.egress_charges -= 1
        w.egress_block_until = w.tick + 1
        self._tick()
        return [
            out("已临时封禁出站流量 2 回合，红队无法 exfil。", "ok"),
            out("边界：只能拖时间，不能收回已经读到的 flag。", "warn"),
        ]

    def cmd_honeypot(self, args: list[str]) -> list[Line]:
        blocked = self._blue_only()
        if blocked:
            return blocked
        ended = self._ended()
        if ended:
            return ended
        w = self.world
        if w.honeypot_charges <= 0:
            return [out("蜜罐已经用完（本局 1 次）。", "err")]
        w.honeypot_charges -= 1
        w.honeypot_active = True
        self._tick()
        return [
            out("已部署一个假服务作为蜜罐。", "ok"),
            out("红队下一次扫描会命中它：蓝队溯源 +15%。", "dim"),
        ]

    # ------------------------------------------------------------------
    # 本地 shell
    # ------------------------------------------------------------------
    def cmd_cat(self, args: list[str]) -> list[Line]:
        blocked = self._shell_only()
        if blocked:
            return blocked
        if not args:
            return [out("cat: 缺少文件", "err")]
        w = self.world
        if w.shell_host == "ATK":
            return [out(f"cat: {args[0]}: No such file or directory", "err")]
        host = w.current_host()
        if host is None:
            return [out("cat: No such host", "err")]
        path = args[0]
        if path not in host.files:
            return [out(f"cat: {path}: No such file or directory", "err")]
        content = host.files[path]
        lines = [out(line) for line in content.splitlines()]
        objective = w.objective or {}
        if (
            objective.get("type") == "file"
            and str(objective.get("host", "")) == host.host_id
            and str(objective.get("path", "")) == path
        ):
            w.flag_read = True
            w.flag_value = str(objective.get("value", ""))
            lines.append(out("flag 已拿到。输入 debrief 看整条链。", "ok"))
        for flag in w.duel_flags:
            if (
                flag.get("type") == "file"
                and str(flag.get("host", "")) == host.host_id
                and str(flag.get("path", "")) == path
            ):
                w.capture_flag(str(flag.get("id")))
                lines.append(out(f"flag 已拿到（{w.flags_count}/{w.flags_total}）。", "ok"))
        if "db_pass" in content:
            w.known_db_creds = ("dbadmin", "S3cretDb!")
            lines.append(out("（配置文件里有数据库账号：dbadmin / S3cretDb!）", "warn"))
        return lines

    def cmd_ls(self, args: list[str]) -> list[Line]:
        blocked = self._shell_only()
        if blocked:
            return blocked
        w = self.world
        if w.shell_host == "ATK":
            return [out("common.txt  shell.php  notes.txt", "out")]
        host = w.current_host()
        if host is None:
            return [out("ls: No such host", "err")]
        paths = sorted(host.files)
        return [out("  ".join(path.rsplit("/", 1)[-1] for path in paths))]

    def cmd_pwd(self, args: list[str]) -> list[Line]:
        return [out(self.world.cwd)]

    def cmd_whoami(self, args: list[str]) -> list[Line]:
        return [out(self.world.shell_user)]

    def cmd_id(self, args: list[str]) -> list[Line]:
        w = self.world
        if w.shell_host == "ATK":
            return [out("uid=1000(kali) gid=1000(kali) groups=1000(kali)")]
        if w.shell_user == "admin":
            return [out("uid=1000(admin) gid=1000(admin) groups=1000(admin),27(sudo)")]
        return [out("uid=33(www-data) gid=33(www-data) groups=33(www-data)")]

    def cmd_ps(self, args: list[str]) -> list[Line]:
        blocked = self._shell_only()
        if blocked:
            return blocked
        w = self.world
        lines = [out("USER       PID  COMMAND", "head")]
        if w.shell_host == "ATK":
            lines += [out("kali       2201 nmap -sV 203.0.113.10"), out("kali       2202 bash")]
            return lines
        host = w.current_host()
        if host is None:
            return [out("ps: No such host", "err")]
        lines.append(out("root       812  nginx: master process /usr/sbin/nginx"))
        lines.append(out("www-data   813  nginx: worker process"))
        lines.append(out("root       900  php-fpm: master process (/etc/php/7.4/fpm/php-fpm.conf)"))
        lines.append(out("www-data   901  php-fpm: pool www"))
        for item in [row for row in w.processes if row["host"] == host.host_id]:
            lines.append(out(f"{item['user']:<10} {item['pid']}  {item['cmdline']}"))
        return lines

    def cmd_netstat(self, args: list[str]) -> list[Line]:
        w = self.world
        lines = [out("Proto Local Address          Foreign Address        State", "head")]
        for flow in w.sensor_netflow():
            lines.append(
                out(
                    f"tcp   {flow['src_ip']}:{flow['src_port']:<6} {flow['dst_ip']}:{flow['dst_port']:<6} ESTABLISHED"
                )
            )
        if len(lines) == 1:
            lines.append(out("（没有连接）", "dim"))
        return lines

    def cmd_sudo(self, args: list[str]) -> list[Line]:
        blocked = self._shell_only()
        if blocked:
            return blocked
        w = self.world
        if w.shell_host == "ATK":
            return [out("kali is not in the sudoers file.", "err")]
        if w.shell_user != "admin":
            return [out("sudo: no tty present and no askpass program specified", "err")]
        return [
            out("Matching Defaults entries for admin on WEB-01:", "dim"),
            out("User admin may run the following commands on WEB-01:"),
            out("    (ALL : ALL) ALL", "ok"),
            out("（admin 能 sudo —— 一旦拿到这个账号，整台机器就失守了）", "hint"),
        ]

    def cmd_uname(self, args: list[str]) -> list[Line]:
        w = self.world
        if w.shell_host == "ATK":
            return [out("Linux kali 6.6.9-amd64 #1 SMP Kali 6.6.9-1kali1 x86_64 GNU/Linux")]
        host = w.current_host()
        return [out(f"Linux {host.host_id.lower() if host else 'unknown'} 5.4.0-152-generic #169-Ubuntu SMP x86_64 GNU/Linux")]

    def cmd_find(self, args: list[str]) -> list[Line]:
        blocked = self._shell_only()
        if blocked:
            return blocked
        w = self.world
        if w.shell_host == "ATK":
            return [out("find: '/': Permission denied", "err")]
        host = w.current_host()
        if host is None:
            return [out("find: No such host", "err")]
        return [out("\n".join(sorted(host.files)))]

    def cmd_grep(self, args: list[str]) -> list[Line]:
        blocked = self._shell_only()
        if blocked:
            return blocked
        if len(args) < 2:
            return [out("grep: 用法：grep 模式 文件", "err")]
        w = self.world
        host = w.current_host()
        if host is None:
            return [out("grep: No such host", "err")]
        pattern, path = args[0], args[1]
        if path not in host.files:
            return [out(f"grep: {path}: No such file or directory", "err")]
        rows = [line for line in host.files[path].splitlines() if pattern.lower() in line.lower()]
        return [out(line) for line in rows] or [out("（没有匹配）", "dim")]

    # ------------------------------------------------------------------
    # 蓝队
    # ------------------------------------------------------------------
    def cmd_alerts(self, args: list[str]) -> list[Line]:
        w = self.world
        if not w.alerts:
            return [out("目前没有告警。红队还没触发任何检测规则。", "dim")]
        lines = [out(f"告警 {len(w.alerts)} 条", "head")]
        for item in w.alerts:
            lines.append(
                out(f"第{item.tick}回合 · {item.severity} · {item.title}（{item.sensor}）", "warn")
            )
            lines.append(out(f"  {item.detail}", "dim"))
        return lines

    def cmd_sensors(self, args: list[str]) -> list[Line]:
        return [
            out("传感器（全部从同一个世界投影）", "head"),
            out("  netflow   五元组、字节数；看不到内容"),
            out("  http      Web 请求行、URI、状态码；看不到加密流量"),
            out("  auth      SSH / 登录成功失败、来源 IP"),
            out("  edr       进程树与命令行；GW-01 这类网络设备没有"),
            out("  file      落盘事件；看不到文件内容"),
            out("  db        数据库查询审计；需要数据库侧开启"),
            out("  pcap      明文载荷；SSH 只有密文", "dim"),
            out("命令：netflow / http-log / auth-log / ps / alerts / trace", "hint"),
        ]

    def cmd_netflow(self, args: list[str]) -> list[Line]:
        w = self.world
        rows = w.sensor_netflow()
        if not rows:
            return [out("没有连接记录。", "dim")]
        lines = [out(f"NetFlow 最近 {min(len(rows), 12)} 条", "head")]
        for item in rows[-12:]:
            lines.append(
                out(
                    f"第{item['tick']}回合 {item['src_ip']}:{item['src_port']} → "
                    f"{item['dst_ip']}:{item['dst_port']}/{item['proto']} {item['bytes']} 字节"
                )
            )
        return lines

    def cmd_http_log(self, args: list[str]) -> list[Line]:
        w = self.world
        rows = w.sensor_http()
        if not rows:
            return [out("没有 HTTP 记录。", "dim")]
        lines = [out(f"Web 访问日志最近 {min(len(rows), 12)} 条", "head")]
        for item in rows[-12:]:
            lines.append(
                out(
                    f"第{item['tick']}回合 {item['src_ip']} {item['method']} {item['path']} → {item['status']} "
                    f"({item['bytes']} B) ua={item['ua']}"
                )
            )
        return lines

    def cmd_auth_log(self, args: list[str]) -> list[Line]:
        w = self.world
        rows = w.sensor_auth()
        if not rows:
            return [out("没有认证记录。", "dim")]
        lines = [out(f"认证日志最近 {min(len(rows), 12)} 条", "head")]
        for item in rows[-12:]:
            lines.append(
                out(
                    f"第{item['tick']}回合 {item['host']} user={item['user']} from {item['src_ip']} "
                    f"{'Accepted' if item['success'] else 'Failed'}"
                )
            )
        return lines

    def cmd_iptables(self, args: list[str]) -> list[Line]:
        blocked = self._blue_only()
        if blocked:
            return blocked
        ended = self._ended()
        if ended:
            return ended
        ip = ""
        if "-s" in args and args.index("-s") + 1 < len(args):
            ip = args[args.index("-s") + 1]
        if not ip:
            return [out("iptables: 缺少 -s IP", "err")]
        if not self.world.add_firewall(ip):
            return [out(f"规则已存在：DROP {ip}", "warn")]
        self._tick()
        return [
            out(f"规则已生效：iptables INPUT -s {ip} -j DROP", "ok"),
            out("作用链：L3/L4 丢包 → 来自这个 IP 的扫描、爆破、上传全部超时。", "dim"),
            out("边界：换 IP、走内网跳板、或者已经落地的 webshell 仍然有效。", "warn"),
        ]

    def cmd_waf(self, args: list[str]) -> list[Line]:
        blocked = self._blue_only()
        if blocked:
            return blocked
        ended = self._ended()
        if ended:
            return ended
        if len(args) < 2:
            return [out("用法：waf block /upload.php", "hint")]
        path = args[-1]
        if not path.startswith("/"):
            return [out("waf: 路径要以 / 开头", "err")]
        if not self.world.add_waf(path):
            return [out(f"WAF 规则已存在：{path}", "warn")]
        self._tick()
        return [
            out(f"WAF 规则已生效：request-uri contains {path} → deny", "ok"),
            out("作用链：HTTP 请求行匹配 → 403，上传根本到不了 PHP。", "dim"),
            out("边界：只挡 HTTP；换路径、编码、或者非 HTTP 通道都不受影响。", "warn"),
        ]

    def cmd_edr(self, args: list[str]) -> list[Line]:
        blocked = self._blue_only()
        if blocked:
            return blocked
        ended = self._ended()
        if ended:
            return ended
        if len(args) < 2 or args[0] != "kill":
            return [out("用法：edr kill shell", "hint")]
        if not self.world.shell_uploaded or self.world.shell_dead:
            return [out("EDR：没有找到存活的 webshell 进程。", "warn")]
        self.world.shell_dead = True
        self._tick()
        return [
            out("EDR 已终止 php-fpm 子进程并隔离落盘文件。", "ok"),
            out("作用链：进程树 php-fpm → sh -c 被识别 → 杀进程 + 删除 shell.php。", "dim"),
            out("边界：攻击者可能重新上传；要同时堵上传点（WAF / 补丁）。", "warn"),
        ]

    def cmd_patch(self, args: list[str]) -> list[Line]:
        blocked = self._blue_only()
        if blocked:
            return blocked
        ended = self._ended()
        if ended:
            return ended
        if args and args[0] != "upload":
            return [out("用法：patch upload", "hint")]
        self.world.patched_upload = True
        self._tick()
        return [
            out("上传点已修补：扩展名白名单 + 禁止 PHP 执行。", "ok"),
            out("作用链：即使文件落地，也不能被当作 PHP 执行。", "dim"),
            out("边界：已经落地的 shell 不会消失，要另外清（EDR）。", "warn"),
        ]

    def cmd_reset(self, args: list[str]) -> list[Line]:
        blocked = self._blue_only()
        if blocked:
            return blocked
        ended = self._ended()
        if ended:
            return ended
        if not args or args[0] not in ("ssh", "db"):
            return [out("用法：reset ssh（重置 Web 登录口令）或 reset db（轮换数据库账号）", "hint")]
        w = self.world
        if args[0] == "ssh":
            web = w.hosts.get("WEB-01")
            if web is not None:
                web.users["admin"] = {"password": "N7!vQ2xL#2026", "sudo": True}
            w.known_creds.discard(("WEB-01", "admin"))
            self._tick()
            return [
                out("WEB-01 / admin 口令已强制重置，旧凭据失效。", "ok"),
                out("作用链：hydra 的旧结果、已经缓存的密码都不能再登录。", "dim"),
                out("边界：已经建立的 shell 不会被踢下线。", "warn"),
            ]
        db = w.hosts.get("DB-01")
        if db is not None:
            db.users["dbadmin"] = {"password": "R8#kPz!2026", "sudo": False}
        w.known_db_creds = None
        self._tick()
        return [
            out("DB-01 / dbadmin 账号已轮换，旧密码失效。", "ok"),
            out("作用链：已经读到的配置里的密码不能再查库。", "dim"),
            out("边界：已经拿到的数据无法收回，flag 只能靠预防。", "warn"),
        ]
