# -*- coding: utf-8 -*-
"""实战终端（Real Ops Console）：真实命令、真实控制点、可解释的作用链。

设计口径（见 design/新玩法-真实攻防.md）：

1. 查询类命令**不花 AP**：真实 SOC 里查日志是免费的，动手才花预算；
2. 处置类命令是真实控制点（防火墙 / WAF / EDR / AD / DNS / 补丁），有真实语法与真实边界；
3. 每条命令执行完都写「作用链 + 边界 + 证据」——这是本玩法要教的东西；
4. 命令失败时给真实工具的报错风格，不是「参数错误」。

本模块不 import pygame，也不执行任何真实系统命令；所有数据来自游戏状态与 data/ops.json。
"""

from __future__ import annotations

import json
import re
import shlex
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

import settings
from systems.telemetry import (
    FILE_SPECS,
    SENSORS,
    Artifact,
    KIND_LABELS,
    describe_file,
    render_lines,
)

# ---------------------------------------------------------------------------
# 输出行
# ---------------------------------------------------------------------------
STYLES = ("cmd", "out", "dim", "ok", "warn", "err", "hint", "head")


@dataclass
class Line:
    text: str = ""
    style: str = "out"
    artifact: str = ""


def out(text: str = "", style: str = "out", artifact: str = "") -> Line:
    return Line(str(text), style if style in STYLES else "out", artifact)


class Usage(Exception):
    """命令用法错误：会被格式化成真实工具风格的报错。"""


# ---------------------------------------------------------------------------
# 控制点
# ---------------------------------------------------------------------------
CONTROL_COSTS: dict[str, tuple[int, int]] = {
    "firewall": (1, 0),
    "waf": (1, 20),
    "edr_isolate": (1, 0),
    "edr_kill": (2, 0),
    "ad": (1, 10),
    "dns": (1, 0),
    "patch": (2, 30),
    "isolate": (1, 0),
    "release": (1, 0),
    "protect": (1, 0),
}

CONTROL_NAMES = {
    "firewall": "防火墙",
    "waf": "WAF",
    "edr_isolate": "EDR 隔离",
    "edr_kill": "EDR 查杀",
    "ad": "身份管控",
    "dns": "DNS 黑洞",
    "patch": "补丁",
    "isolate": "网络隔离",
    "release": "解除隔离",
    "protect": "备份保护",
}


@dataclass
class ControlRule:
    """已下发的一条控制规则；会在事件推进时再判一次。"""

    rule_id: str
    kind: str
    match: dict[str, Any]
    turn: int
    command: str
    note: str = ""

    @property
    def display(self) -> str:
        kind = CONTROL_NAMES.get(self.kind, self.kind)
        if self.kind == "firewall":
            port = f" port {self.match['port']}" if self.match.get("port") else ""
            return f"{kind} 封禁 {self.match.get('ip', '?')}{port}"
        if self.kind == "waf":
            return f"{kind} 拦截 URI {self.match.get('path', '?')}"
        if self.kind == "ad":
            return f"{kind} 禁用 {self.match.get('user', '?')}"
        if self.kind == "dns":
            return f"{kind} 黑洞 {self.match.get('domain', '?')}"
        return f"{kind} {self.match}"

    def to_state(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "kind": self.kind,
            "match": dict(self.match),
            "turn": self.turn,
            "command": self.command,
            "note": self.note,
        }

    @classmethod
    def from_state(cls, state: dict[str, Any]) -> "ControlRule":
        match = state.get("match", {})
        return cls(
            rule_id=str(state.get("rule_id", "")),
            kind=str(state.get("kind", "")),
            match=dict(match) if isinstance(match, dict) else {},
            turn=int(state.get("turn", 1) or 1),
            command=str(state.get("command", "")),
            note=str(state.get("note", "")),
        )


# ---------------------------------------------------------------------------
# 虚构但真实的清单数据
# ---------------------------------------------------------------------------
SERVICE_PORTS: dict[str, list[tuple[int, str, str]]] = {
    "GW-01": [(22, "ssh", "OpenSSH 8.2p1"), (443, "https", "nginx 1.18.0")],
    "MAIL-01": [
        (25, "smtp", "Postfix smtpd"),
        (110, "pop3", "Dovecot pop3d"),
        (143, "imap", "Dovecot imapd"),
        (587, "submission", "Postfix smtpd"),
        (993, "imaps", "Dovecot imapd"),
    ],
    "WEB-01": [
        (22, "ssh", "OpenSSH 8.2p1"),
        (80, "http", "nginx 1.18.0"),
        (443, "https", "nginx 1.18.0"),
        (8080, "http-proxy", "nginx 1.18.0"),
    ],
    "DB-01": [(22, "ssh", "OpenSSH 8.2p1"), (3306, "mysql", "MySQL 8.0.32")],
    "PC-01": [
        (135, "msrpc", "Microsoft Windows RPC"),
        (139, "netbios-ssn", "Microsoft Windows netbios-ssn"),
        (445, "microsoft-ds", "Microsoft Windows SMB"),
        (3389, "ms-wbt-server", "Microsoft Terminal Services"),
    ],
    "PC-02": [
        (135, "msrpc", "Microsoft Windows RPC"),
        (139, "netbios-ssn", "Microsoft Windows netbios-ssn"),
        (445, "microsoft-ds", "Microsoft Windows SMB"),
        (3389, "ms-wbt-server", "Microsoft Terminal Services"),
    ],
    "FIN-01": [
        (135, "msrpc", "Microsoft Windows RPC"),
        (139, "netbios-ssn", "Microsoft Windows netbios-ssn"),
        (445, "microsoft-ds", "Microsoft Windows SMB"),
        (3389, "ms-wbt-server", "Microsoft Terminal Services"),
    ],
    "BAK-01": [(22, "ssh", "OpenSSH 8.2p1"), (873, "rsync", "rsync 3.2.7")],
}

PATCHED_VERSIONS = {
    "OpenSSH 8.2p1": "OpenSSH 9.3p1",
    "nginx 1.18.0": "nginx 1.24.0",
    "MySQL 8.0.32": "MySQL 8.0.36",
}

LOCAL_PROCESSES = [
    ("analyst", 2210, 1, "python3 -m soc.dashboard"),
    ("analyst", 2211, 2210, "python3 -m soc.telemetry --follow"),
    ("root", 1, 0, "/sbin/init"),
    ("root", 812, 1, "/usr/sbin/sshd -D"),
    ("analyst", 3301, 1, "vim /home/analyst/notes/shift.md"),
    ("analyst", 3302, 1, "tail -f /var/log/auth.log"),
]

WHOIS_DATA = {
    "198.51.100.0/24": ("AS64500", "EXAMPLE-NET", "TEST-NET-2, RFC 5737（本游戏虚构）"),
    "203.0.113.0/24": ("AS64501", "EXAMPLE-CORP", "TEST-NET-3, RFC 5737（本游戏虚构）"),
    "192.0.2.0/24": ("AS64502", "EXAMPLE-EDGE", "TEST-NET-1, RFC 5737（本游戏虚构）"),
}

MANUALS: dict[str, list[str]] = {
    "sensors": [
        "sensors —— 看传感器清单：每个传感器看得到 / 看不到什么、保留几回合。",
        "用法：sensors",
        "先看这个再查日志：没有采集，就没有证据。",
    ],
    "files": ["files —— 列出可查的日志文件与文件内容概览。", "用法：files"],
    "findings": ["findings —— 证据板：你查过并记录下来的事实，按传感器标注来源。", "用法：findings"],
    "grep": [
        "grep [-i] [-v] [-n] [-c] 模式 文件...",
        "  -i 忽略大小写；-v 反向匹配；-n 显示行号；-c 只数条数。",
        "模式是正则：grep -iE 'failed|invalid' /var/log/auth.log",
        "真实教训：关键字猜错，日志就在你眼前你也看不见。",
    ],
    "tail": ["tail [-n N] 文件", "看文件末尾 N 行（默认 10）。常配合管道用。"],
    "head": ["head [-n N] 文件", "看文件开头 N 行。"],
    "cat": ["cat 文件...", "把一个或多个文件原样打出来。"],
    "tcpdump": [
        "tcpdump [-nn] [-A] [过滤表达式]",
        "  过滤：host 1.2.3.4；src/dst host；port 443；src/dst port；tcp；udp；用 and 连接。",
        "  -A 打印明文载荷；没有 -A 只能看到五元组和长度。",
        "  注意：只有 netflow / pcap 两类传感器有数据；TLS 流量看不到内容。",
    ],
    "tshark": [
        "tshark -r capture.pcap [-Y '显示过滤']",
        "  显示过滤示例：ip.addr == 198.51.100.23；tcp.port == 443；",
        "  dns.qry.name contains \"example\"；http.request.uri contains \"/upload\"。",
        "  tshark 的过滤语法和 tcpdump 不一样：BPF 是抓包过滤，显示过滤是解析后过滤。",
    ],
    "dig": ["dig 域名 [+short] ｜ dig -x IP", "查 DNS 记录。DNS 是攻击链里最便宜、最常被忽略的证据。"],
    "nmap": [
        "nmap -sV -p 端口 目标",
        "  例：nmap -sV -p 22,80,443 203.0.113.10；端口写 - 表示全量。",
        "  你看到的版本指纹，就是攻击者眼里的入口清单。",
    ],
    "ps": ["ps aux", "看**你自己这台值班机**的进程；被入侵主机的进程要用 EDR / osqueryi 查。"],
    "osqueryi": [
        "osqueryi \"select pid, parent, cmdline from processes where host='PC-01'\"",
        "  端点 SQL：支持 from processes，可加 where host='X' / pid=数字。",
    ],
    "netstat": ["netstat -antp", "看当前连接与监听端口（Proto / Local / Foreign / State）。"],
    "yara": ["yara -r /rules/malware.yar 目标", "用规则扫样本；目标可以是主机 ID 或文件路径。"],
    "whois": ["whois IP", "查归属；本游戏用文档保留段，归属信息是虚构的。"],
    "iptables": [
        "iptables -A INPUT -s IP [-p tcp --dport 端口] -j DROP",
        "  真实语义：在 L3/L4 按源 IP（和端口）丢包。",
        "  挡不住：换 IP、域名前置、已经建立的其它通道。",
    ],
    "nft": ["nft add rule ip filter input ip saddr IP [tcp dport N] drop", "nftables 版本的防火墙规则。"],
    "ufw": ["ufw deny from IP [to any port N]", "ufw 是 iptables 的前端，语义一样。"],
    "waf": [
        "waf rule request-uri contains /路径 deny ｜ waf block /路径",
        "  真实语义：在 HTTP L7 检查请求行/URI，命中就返回 403。",
        "  挡不住：加密隧道、非 HTTP 流量、换路径或编码。",
    ],
    "edr": [
        "edr isolate 主机 —— 终端网络隔离（保留 EDR 管理通道）",
        "edr kill 主机 [pid] —— 终止恶意进程并清持久化（要求先控制）",
        "  真实语义：EDR 看的是进程树与命令行；GW-01 没有代理，用不了。",
    ],
    "ad": [
        "ad disable 账号 ｜ ad revoke 账号",
        "  真实语义：禁用账号 / 吊销全部会话；挡不住本地账号与已签发的票据。",
    ],
    "dns": ["dns sinkhole 域名", "把域名解析到黑洞地址；只对走域名解析的 C2 有效，直接连 IP 的无效。"],
    "patch": ["patch 主机 [包名]", "打补丁修漏洞面；补丁不清马——已落地的后门要另外清。"],
    "isolate": ["isolate 主机", "网络隔离：整台主机断网，业务会受影响。"],
    "release": ["release 主机", "解除隔离，恢复业务。"],
    "protect": ["protect backup", "把备份服务器切到离线保护，降低勒索损失。"],
    "red": [
        "red [序号] —— 攻击者视角复盘：用了什么工具、什么命令、为什么成功。",
        "red next —— 只看下一阶段的预兆（不给答案，练预判）。",
    ],
    "mitre": ["mitre —— 当前攻击链的 ATT&CK 战术/技术映射。", "用法：mitre"],
    "why": ["why —— 这条攻击链的「作用来源」：每一步留下了什么、证明了什么、攻击为什么成功。", "用法：why"],
    "findings": ["findings —— 证据板。", "用法：findings"],
    "status": ["status —— 回合、行动点、资金与活动事件。", "用法：status"],
    "help": ["help [命令] —— 命令列表；help grep 等价于 man grep。", "用法：help [命令]"],
}

USAGE = {
    "grep": "grep [-i] [-v] [-n] [-c] 模式 文件...",
    "tail": "tail [-n N] [文件]",
    "head": "head [-n N] [文件]",
    "tcpdump": "tcpdump [-nn] [-A] [host IP | port N | tcp | udp] ...",
    "tshark": "tshark -r capture.pcap [-Y '显示过滤']",
    "dig": "dig 域名 | dig -x IP",
    "nmap": "nmap -sV -p 22,80,443 目标",
    "yara": "yara -r /rules/malware.yar 主机|路径",
    "iptables": "iptables -A INPUT -s IP [-p tcp --dport N] -j DROP",
    "waf": "waf rule request-uri contains /路径 deny ｜ waf block /路径",
    "edr": "edr isolate 主机 ｜ edr kill 主机 [pid] ｜ edr scan 主机",
    "ad": "ad disable 账号 ｜ ad revoke 账号",
    "dns": "dns sinkhole 域名",
    "patch": "patch 主机 [包名]",
    "osqueryi": "osqueryi \"select * from processes where host='PC-01'\"",
}


# ---------------------------------------------------------------------------
# 终端
# ---------------------------------------------------------------------------
class Console:
    def __init__(self, game: "object") -> None:
        self.game = game
        self.telemetry = game.telemetry
        self.history: list[str] = []
        self.rules: list[ControlRule] = []
        self._rule_seq = 0
        self.last_error: Exception | None = None
        self.handlers: dict[str, Callable[[list[str], list[Line]], list[Line]]] = {
            "help": self.cmd_help,
            "man": self.cmd_man,
            "sensors": self.cmd_sensors,
            "files": self.cmd_files,
            "findings": self.cmd_findings,
            "status": self.cmd_status,
            "date": self.cmd_date,
            "red": self.cmd_red,
            "mitre": self.cmd_mitre,
            "why": self.cmd_why,
            "clear": self.cmd_clear,
            "exit": self.cmd_exit,
            "grep": self.cmd_grep,
            "tail": self.cmd_tail,
            "head": self.cmd_head,
            "cat": self.cmd_cat,
            "wc": self.cmd_wc,
            "sort": self.cmd_sort,
            "uniq": self.cmd_uniq,
            "cut": self.cmd_cut,
            "tcpdump": self.cmd_tcpdump,
            "tshark": self.cmd_tshark,
            "dig": self.cmd_dig,
            "nmap": self.cmd_nmap,
            "ps": self.cmd_ps,
            "osqueryi": self.cmd_osqueryi,
            "netstat": self.cmd_netstat,
            "yara": self.cmd_yara,
            "whois": self.cmd_whois,
            "iptables": self.cmd_iptables,
            "nft": self.cmd_nft,
            "ufw": self.cmd_ufw,
            "waf": self.cmd_waf,
            "edr": self.cmd_edr,
            "ad": self.cmd_ad,
            "dns": self.cmd_dns,
            "patch": self.cmd_patch,
            "isolate": self.cmd_isolate,
            "release": self.cmd_release,
            "protect": self.cmd_protect,
        }
        self.aliases = {
            "?": "help",
            "cls": "clear",
            "quit": "exit",
            "/help": "help",
            "dir": "files",
            "ls": "files",
            "日志": "files",
            "传感器": "sensors",
            "证据": "findings",
            "红队": "red",
            "状态": "status",
            "说明": "man",
        }

    # ------------------------------------------------------------------
    # 入口
    # ------------------------------------------------------------------
    def run(self, text: str) -> list[Line]:
        text = str(text or "").strip()
        if not text:
            return []
        self.history.append(text)
        if len(self.history) > 200:
            self.history = self.history[-200:]
        self.telemetry.refresh()
        try:
            segments = self._split_pipeline(text)
        except ValueError as exc:
            return [out(f"bash: {exc}", "err")]
        stdin: list[Line] = []
        result: list[Line] = []
        for segment in segments:
            try:
                argv = shlex.split(segment, posix=True)
            except ValueError as exc:
                self.last_error = exc
                return [out(f"bash: 引号不配对：{exc}", "err")]
            if not argv:
                continue
            result = self._dispatch(argv, stdin)
            stdin = [item for item in result if item.style in ("out", "dim", "warn", "ok", "hint")]
        self._collect(result)
        return result

    def _collect(self, lines: Iterable[Line]) -> None:
        ids = [line.artifact for line in lines if line.artifact]
        if ids:
            self.telemetry.mark(ids)

    @staticmethod
    def _split_pipeline(text: str) -> list[str]:
        parts: list[str] = []
        current: list[str] = []
        quote = ""
        for char in text:
            if char in ("'", '"'):
                quote = "" if quote == char else (char if not quote else quote)
                current.append(char)
            elif char == "|" and not quote:
                parts.append("".join(current).strip())
                current = []
            else:
                current.append(char)
        parts.append("".join(current).strip())
        if any(not part for part in parts):
            raise ValueError("syntax error near unexpected token `|'")
        return parts

    def _dispatch(self, argv: list[str], stdin: list[Line]) -> list[Line]:
        name = argv[0].lower()
        name = self.aliases.get(name, name)
        handler = self.handlers.get(name)
        if handler is None:
            return [out(f"bash: {argv[0]}: command not found", "err"), out("输入 help 看可用命令。", "hint")]
        try:
            return handler(argv[1:], stdin) or []
        except Usage as exc:
            lines = [out(f"{name}: {exc}", "err")]
            usage = USAGE.get(name)
            if usage:
                lines.append(out(f"用法：{usage}", "hint"))
            return lines
        except Exception as exc:  # 不让一个命令把整局游戏打崩
            self.last_error = exc
            return [out(f"{name}: 执行失败（{type(exc).__name__}）", "err")]

    # ------------------------------------------------------------------
    # 基础信息
    # ------------------------------------------------------------------
    def _turn(self) -> int:
        return int(getattr(self.game, "turn", 1))

    def cmd_clear(self, args: list[str], stdin: list[Line]) -> list[Line]:
        return [out("", "clear")]

    def cmd_exit(self, args: list[str], stdin: list[Line]) -> list[Line]:
        return [out("", "exit")]

    def cmd_help(self, args: list[str], stdin: list[Line]) -> list[Line]:
        if args:
            return self.cmd_man(args, stdin)
        lines = [out("实战终端：传感器 → 证据 → 工具 → 控制点", "head")]
        lines.append(out("查询：sensors files findings status date red mitre why", "out"))
        lines.append(out("取证：grep tail head cat wc sort uniq cut tcpdump tshark dig nmap ps osqueryi netstat yara whois", "out"))
        lines.append(out("处置：iptables nft ufw waf edr ad dns patch isolate release protect", "out"))
        lines.append(out("其他：help man clear exit", "out"))
        lines.append(out("管道：grep -i failed /var/log/auth.log | tail -n 5 | cut -d' ' -f1-4", "hint"))
        lines.append(out("先输入 sensors 看「你能看到什么」，再决定查哪里。", "hint"))
        return lines

    def cmd_man(self, args: list[str], stdin: list[Line]) -> list[Line]:
        if not args:
            return [out("man 后面跟命令名，例如：man tcpdump", "hint")]
        name = args[0].lower()
        text = MANUALS.get(name)
        if not text:
            return [out(f"man: 没有 {name} 的手册页", "err")]
        return [out(line, "dim" if index else "head") for index, line in enumerate(text)]

    def cmd_sensors(self, args: list[str], stdin: list[Line]) -> list[Line]:
        lines = [out(f"传感器清单（当前第 {self._turn()} 回合）", "head")]
        for sensor in SENSORS.values():
            lines.append(out(f"{sensor.sensor_id:<8} {sensor.name}（保留 {sensor.retention} 回合）", "ok"))
            lines.append(out(f"  覆盖：{sensor.coverage}", "dim"))
            lines.append(out(f"  看得到：{sensor.sees}", "out"))
            lines.append(out(f"  看不到：{sensor.blind}", "warn"))
        lines.append(out("保留期是硬约束：pcap 只留 2 回合，错过就永远看不到载荷。", "hint"))
        return lines

    def cmd_files(self, args: list[str], stdin: list[Line]) -> list[Line]:
        lines = [out("可查的日志文件（数量 = 当前还能查到的证据行）", "head")]
        for path, spec in FILE_SPECS.items():
            count = len(self.telemetry.for_file(path))
            static = spec.get("static")
            suffix = f"{len(static)} 行（静态规则）" if static else f"{count} 条证据"
            lines.append(out(f"  {path:<28} {spec.get('title', '')}  ·  {suffix}", "out"))
        expired = self.telemetry.expired()
        if expired:
            sensors = sorted({item.sensor for item in expired})
            lines.append(out(f"另有 {len(expired)} 条证据已超出保留期（{', '.join(sensors)}），查不到了。", "warn"))
        return lines

    def cmd_findings(self, args: list[str], stdin: list[Line]) -> list[Line]:
        rows = self.telemetry.findings()
        if not rows:
            return [
                out("证据板还是空的。", "warn"),
                out("用 grep / tcpdump / dig / osqueryi 查到的行会自动进入证据板。", "hint"),
            ]
        lines = [out(f"证据板（{len(rows)} 条事实）", "head")]
        for row in rows:
            sensors = "、".join(row["sensors"])
            lines.append(out(f"{row['label']}  [{row['kind_label']}]  {row['event_name']} · 阶段{row['stage']} · 第{row['turn']}回合 · {sensors}", "ok"))
            lines.append(out(f"  事实：{row['summary']}", "out"))
            lines.append(out(f"  能证明：{row['proves']}", "dim"))
            lines.append(out(f"  不能证明：{row['cannot_prove']}", "warn"))
        return lines

    def cmd_status(self, args: list[str], stdin: list[Line]) -> list[Line]:
        player = self.game.player
        active = [event for event in self.game.events.events if event.is_active]
        lines = [
            out(f"回合 {self._turn()}/{settings.TOTAL_TURNS}（{settings.clock_text(self._turn())}）  AP {player.action_points}  资金 ¥{player.funds}", "head"),
            out(f"活动事件 {len(active)} 条，已下发控制规则 {len(self.rules)} 条", "out"),
        ]
        for event in active:
            lines.append(
                out(
                    f"  {event.event_id}  {event.name}  {event.progress_text}  {event.status_text}",
                    "out",
                )
            )
        return lines

    def cmd_date(self, args: list[str], stdin: list[Line]) -> list[Line]:
        left = max(0, settings.TOTAL_TURNS - self._turn())
        return [out(f"值班时间 {settings.clock_text(self._turn())}，还剩 {left} 个回合。", "out")]

    # ------------------------------------------------------------------
    # 红队视角 / ATT&CK / 作用来源
    # ------------------------------------------------------------------
    def _ops_entry(self, event: Any) -> dict[str, Any]:
        from systems.telemetry import op_for

        return op_for(getattr(event, "event_type", ""), self.telemetry.ops)

    def cmd_red(self, args: list[str], stdin: list[Line]) -> list[Line]:
        events = [event for event in self.game.events.events if int(getattr(event, "stage_index", 0)) >= 0]
        if not events:
            return [out("现在没有可以复盘的事件。", "warn")]
        if args and args[0] in ("next", "next-stage"):
            return self._red_next(events[0] if len(events) == 1 else events)
        lines: list[Line] = [out("红队视角（只读复盘：攻击者做了什么、为什么能成）", "head")]
        for event in events:
            entry = self._ops_entry(event)
            stages = entry.get("stages", [])
            if not stages:
                continue
            last = min(int(getattr(event, "stage_index", 0)), len(stages) - 1)
            lines.append(out(f"[{event.event_id}] {event.name} · 阶段 {last + 1}/{len(stages)}", "ok"))
            for index in range(0, last + 1):
                stage = stages[index]
                red = stage.get("red", {}) if isinstance(stage, dict) else {}
                tactic = stage.get("tactic", "")
                technique = stage.get("technique", "")
                lines.append(out(f"  [{index + 1}] {tactic} · {technique}", "head"))
                command = self.telemetry.substitute(red.get("command", "（未记录命令）"), event)
                lines.append(out(f"      $ {command}", "cmd"))
                lines.append(out(f"      为什么成功：{red.get('why', '')}", "dim"))
                arts = [
                    item
                    for item in self.telemetry.visible()
                    if item.event_id == event.event_id and item.stage_index == index
                ] or self.telemetry.preview_stage(event, index)
                if arts:
                    labels = "；".join(f"{item.kind_label} {item.label or '（未编号）'}" for item in arts[:3])
                    lines.append(out(f"      留下：{labels}", "dim"))
        lines.append(out("红队只读：它不改变战局，只让你看见「攻击为什么能成」。", "hint"))
        return lines

    def _red_next(self, events: Any) -> list[Line]:
        if not isinstance(events, list):
            events = [events]
        lines = [out("下一阶段的预兆（只给迹象，不给答案）", "head")]
        for event in events:
            entry = self._ops_entry(event)
            stages = entry.get("stages", [])
            index = int(getattr(event, "stage_index", 0)) + 1
            if index >= len(stages):
                lines.append(out(f"[{event.event_id}] 已经到最终阶段。", "warn"))
                continue
            stage = stages[index]
            lines.append(out(f"[{event.event_id}] 下一阶段：{stage.get('tactic', '')} · {stage.get('technique', '')}", "ok"))
            for art in self.telemetry.preview_stage(event, index)[:3]:
                lines.append(out(f"  预计出现：{art.summary()}", "dim"))
        return lines

    def cmd_mitre(self, args: list[str], stdin: list[Line]) -> list[Line]:
        lines = [out("ATT&CK 映射（本局攻击链）", "head")]
        for event in self.game.events.events:
            entry = self._ops_entry(event)
            stages = entry.get("stages", [])
            if not stages:
                continue
            last = min(int(getattr(event, "stage_index", 0)), len(stages) - 1)
            chain = []
            for index in range(0, last + 1):
                stage = stages[index]
                chain.append(f"{stage.get('technique', '')}")
            lines.append(out(f"[{event.event_id}] {event.name}", "ok"))
            lines.append(out("  " + " → ".join(chain), "out"))
            mitre = entry.get("mitre")
            if isinstance(mitre, list) and mitre:
                lines.append(out(f"  整链技术：{', '.join(str(item) for item in mitre)}", "dim"))
        return lines

    def cmd_why(self, args: list[str], stdin: list[Line]) -> list[Line]:
        lines = [out("作用来源：每一步留下了什么证据、为什么能成", "head")]
        for event in self.game.events.events:
            if event.eradicated:
                continue
            entry = self._ops_entry(event)
            stages = entry.get("stages", [])
            if not stages:
                continue
            index = min(int(getattr(event, "stage_index", 0)), len(stages) - 1)
            stage = stages[index]
            lines.append(out(f"[{event.event_id}] {event.name} 当前阶段 {index + 1}/{len(stages)}：{event.stage_name}", "ok"))
            red = stage.get("red", {}) if isinstance(stage, dict) else {}
            lines.append(out(f"  攻击工具：{red.get('tool', '?')}", "dim"))
            lines.append(out(f"  为什么成功：{red.get('why', '')}", "warn"))
            arts = [
                item
                for item in self.telemetry.visible()
                if item.event_id == event.event_id and item.stage_index == index
            ]
            if not arts:
                lines.append(out("  当前可见证据：无（传感器没覆盖 / 超出保留期 / 还没查）", "warn"))
            else:
                lines.append(out("  当前可见证据：", "dim"))
                for art in arts[:6]:
                    lines.append(
                        out(f"    {art.label} {art.sensor_name}：{art.summary()}", "out", art.artifact_id)
                    )
            lines.append(out(f"  结论边界：{arts[0].cannot_prove() if arts else '没有证据就没有结论'}", "hint"))
        return lines

    # ------------------------------------------------------------------
    # 文件与文本工具
    # ------------------------------------------------------------------
    def _file_lines(self, path: str) -> list[tuple[str, str]] | None:
        spec = FILE_SPECS.get(path)
        if spec is None:
            return None
        static = spec.get("static")
        if isinstance(static, list):
            return [(str(line), "") for line in static]
        rows: list[tuple[str, str]] = []
        for artifact in self.telemetry.for_file(path):
            for line in render_lines(artifact):
                rows.append((line, artifact.artifact_id))
        return rows

    def _read(
        self, files: list[str], stdin: list[Line]
    ) -> tuple[list[tuple[str, str, str]], list[Line]]:
        rows: list[tuple[str, str, str]] = []
        errors: list[Line] = []
        if not files:
            for line in stdin:
                rows.append((line.text, line.artifact, ""))
            return rows, errors
        for path in files:
            data = self._file_lines(path)
            if data is None:
                errors.append(out(f"grep: {path}: No such file or directory", "err"))
                continue
            for text, artifact in data:
                rows.append((text, artifact, path))
        return rows, errors

    @staticmethod
    def _parse_flags(args: list[str], allowed: str) -> tuple[dict[str, Any], list[str]]:
        """grep 风格的布尔短选项（-i / -v / -n / -c）；不消费参数值。"""
        flags: dict[str, Any] = {}
        rest: list[str] = []
        for token in args:
            if token.startswith("-") and len(token) > 1 and token != "-":
                for char in token[1:]:
                    if char not in allowed:
                        raise Usage(f"invalid option -- '{char}'")
                    flags[char] = True
                continue
            rest.append(token)
        return flags, rest

    def cmd_grep(self, args: list[str], stdin: list[Line]) -> list[Line]:
        flags, rest = self._parse_flags(args, allowed="ivncEH")
        if not rest:
            raise Usage("缺少模式")
        pattern = rest[0]
        files = rest[1:]
        try:
            regex = re.compile(pattern, re.IGNORECASE if flags.get("i") else 0)
        except re.error as exc:
            return [out(f"grep: 非法正则：{exc}", "err")]
        rows, errors = self._read(files, stdin)
        lines: list[Line] = list(errors)
        matched: list[tuple[str, str, str]] = []
        for text, artifact, path in rows:
            hit = bool(regex.search(text))
            if flags.get("v"):
                hit = not hit
            if hit:
                matched.append((text, artifact, path))
        if flags.get("c"):
            if len(files) > 1:
                counts: dict[str, int] = {}
                for _text, _artifact, path in matched:
                    counts[path] = counts.get(path, 0) + 1
                for path in files:
                    if self._file_lines(path) is not None:
                        lines.append(out(f"{path}:{counts.get(path, 0)}", "out"))
            else:
                lines.append(out(str(len(matched)), "out"))
            return lines
        multiple = len(files) > 1
        for number, (text, artifact, path) in enumerate(matched, start=1):
            prefix = f"{path}:" if multiple else ""
            if flags.get("n"):
                prefix += f"{number}:"
            lines.append(out(prefix + text, "out", artifact))
        if not matched and not errors:
            lines.append(out("（没有匹配的行）", "dim"))
        return lines

    def _slice(self, args: list[str], stdin: list[Line], tail: bool) -> list[Line]:
        count = 10
        files: list[str] = []
        index = 0
        while index < len(args):
            token = args[index]
            if token == "-n" and index + 1 < len(args):
                try:
                    count = int(args[index + 1])
                except ValueError:
                    raise Usage("行数必须是整数")
                index += 2
                continue
            if token.startswith("-n") and token[2:].isdigit():
                count = int(token[2:])
                index += 1
                continue
            if token.startswith("-") and token != "-":
                raise Usage(f"invalid option -- '{token}'")
            files.append(token)
            index += 1
        rows, errors = self._read(files, stdin)
        if not rows:
            return errors or [out("", "dim")]
        chunk = rows[-count:] if tail else rows[:count]
        return [out(text, "out", artifact) for text, artifact, _path in chunk]

    def cmd_tail(self, args: list[str], stdin: list[Line]) -> list[Line]:
        return self._slice(args, stdin, True)

    def cmd_head(self, args: list[str], stdin: list[Line]) -> list[Line]:
        return self._slice(args, stdin, False)

    def cmd_cat(self, args: list[str], stdin: list[Line]) -> list[Line]:
        rows, errors = self._read(args, stdin)
        lines = list(errors)
        for text, artifact, path in rows:
            prefix = f"{path}: " if len(args) > 1 else ""
            lines.append(out(prefix + text, "out", artifact))
        return lines

    def cmd_wc(self, args: list[str], stdin: list[Line]) -> list[Line]:
        files = [item for item in args if not item.startswith("-")]
        rows, errors = self._read(files, stdin)
        lines = list(errors)
        if files:
            for path in files:
                data = self._file_lines(path)
                if data is not None:
                    lines.append(out(f"{len(data):>6} {path}", "out"))
        else:
            lines.append(out(f"{len(rows):>6}", "out"))
        return lines

    def cmd_sort(self, args: list[str], stdin: list[Line]) -> list[Line]:
        files = [item for item in args if not item.startswith("-")]
        rows, errors = self._read(files, stdin)
        rows.sort(key=lambda item: item[0])
        return list(errors) + [out(text, "out", artifact) for text, artifact, _path in rows]

    def cmd_uniq(self, args: list[str], stdin: list[Line]) -> list[Line]:
        counting = "-c" in args
        files = [item for item in args if not item.startswith("-")]
        rows, errors = self._read(files, stdin)
        lines = list(errors)
        last = None
        count = 0
        for text, artifact, _path in rows + [("\x00", "", "")]:
            if text == last:
                count += 1
                continue
            if last is not None:
                lines.append(out(f"{count:>7} {last}" if counting else last, "out", artifact))
            last = text
            count = 1
        return lines

    def cmd_cut(self, args: list[str], stdin: list[Line]) -> list[Line]:
        delimiter = " "
        fields = [1]
        files: list[str] = []
        index = 0
        while index < len(args):
            token = args[index]
            if token == "-d" and index + 1 < len(args):
                delimiter = args[index + 1]
                index += 2
                continue
            if token == "-f" and index + 1 < len(args):
                spec = args[index + 1]
                try:
                    fields = [int(part) for part in spec.split(",")]
                except ValueError:
                    raise Usage(f"字段列表无效：{spec}")
                index += 2
                continue
            files.append(token)
            index += 1
        rows, errors = self._read(files, stdin)
        lines = list(errors)
        for text, artifact, _path in rows:
            parts = text.split(delimiter)
            picked = []
            for number in fields:
                if 1 <= number <= len(parts):
                    picked.append(parts[number - 1])
            lines.append(out(delimiter.join(picked), "out", artifact))
        return lines

    # ------------------------------------------------------------------
    # 网络取证
    # ------------------------------------------------------------------
    def _bpf_match(self, artifact: Artifact, tokens: list[str]) -> bool:
        if artifact.kind != "flow":
            return False
        fields = artifact.fields
        src = str(fields.get("src_ip", ""))
        dst = str(fields.get("dst_ip", ""))
        port = artifact.port
        index = 0
        while index < len(tokens):
            token = tokens[index]
            if token == "and":
                index += 1
                continue
            if token in ("src", "dst") and index + 2 < len(tokens) and tokens[index + 1] in ("host", "port"):
                kind = tokens[index + 1]
                value = tokens[index + 2]
                if kind == "host":
                    if token == "src" and src != value:
                        return False
                    if token == "dst" and dst != value:
                        return False
                else:
                    if not value.isdigit() or port != int(value):
                        return False
                index += 3
                continue
            if token in ("host", "port") and index + 1 < len(tokens):
                value = tokens[index + 1]
                if token == "host":
                    if value not in (src, dst):
                        return False
                else:
                    if not value.isdigit() or port != int(value):
                        return False
                index += 2
                continue
            if token in ("tcp", "udp"):
                if str(fields.get("proto", "tcp")).lower() != token:
                    return False
                index += 1
                continue
            raise Usage(f"不支持的过滤表达式：{token}")
        return True

    def cmd_tcpdump(self, args: list[str], stdin: list[Line]) -> list[Line]:
        show_payload = "-A" in args or "-X" in args or "-AA" in args
        tokens = [item for item in args if not item.startswith("-") and item not in ("any",)]
        if "-i" in args:
            try:
                index = args.index("-i")
                tokens = [item for item in args[:index] + args[index + 2 :] if not item.startswith("-")]
            except ValueError:
                pass
        rows = [item for item in self.telemetry.visible() if item.kind == "flow"]
        matched = [item for item in rows if self._bpf_match(item, tokens)]
        lines = [out("tcpdump: verbose output suppressed, use -v or -vv for full protocol decode", "dim")]
        lines.append(out("listening on any, link-type LINUX_SLL (Linux cooked v1), capture size 262144 bytes", "dim"))
        for artifact in matched:
            stamp = self._stamp(artifact)
            fields = artifact.fields
            flags = "[S]" if fields.get("flags") is None else str(fields.get("flags"))
            length = int(fields.get("bytes", 0) or 0)
            lines.append(
                out(
                    f"{stamp} IP {fields.get('src_ip', '?')}.{fields.get('sport', '?')} > "
                    f"{fields.get('dst_ip', '?')}.{fields.get('dport', '?')}: "
                    f"Flags {flags}, seq {100000 + len(matched)}, win 64240, length {length}",
                    "out",
                    artifact.artifact_id,
                )
            )
            if show_payload:
                payload = str(fields.get("payload", "") or "")
                if payload and not fields.get("tls"):
                    lines.append(out(f"        0x0000:  {self._hexdump(payload)[:64]}", "dim", artifact.artifact_id))
                    lines.append(out(f"        {payload[:80]}", "warn", artifact.artifact_id))
                elif fields.get("tls"):
                    lines.append(out("        0x0000:  1603 0102 0001 0000  ...   （TLS 握手，之后是密文）", "dim"))
                else:
                    lines.append(out("        （没有载荷：netflow 只记录元数据，抓包已超出保留期）", "dim"))
        lines.append(out(f"{len(matched)} packets captured", "dim"))
        if not matched:
            lines.append(out("（过滤器没有命中任何当前可见流量）", "hint"))
        return lines

    @staticmethod
    def _stamp(artifact: Artifact) -> str:
        hour = (settings.START_HOUR + max(0, artifact.turn - 1)) % 24
        minute = (artifact.stage_index * 7 + 14) % 60
        second = (artifact.stage_index * 13 + 7) % 60
        return f"{hour:02d}:{minute:02d}:{second:02d}.{(artifact.stage_index * 137) % 900 + 100000}"

    @staticmethod
    def _hexdump(text: str) -> str:
        data = text.encode("utf-8", "replace")[:16]
        hexed = " ".join(f"{byte:02x}" for byte in data)
        return f"{hexed:<48}  {text[:16]}"

    def cmd_tshark(self, args: list[str], stdin: list[Line]) -> list[Line]:
        display = ""
        if "-Y" in args:
            try:
                display = args[args.index("-Y") + 1]
            except IndexError:
                raise Usage("-Y 缺少显示过滤表达式")
        rows = [item for item in self.telemetry.visible() if item.sensor == "pcap"]
        matched = [item for item in rows if self._display_match(item, display)]
        lines = [out(f"Capturing on 'any'", "dim")]
        for frame, artifact in enumerate(matched, start=1):
            fields = artifact.fields
            if artifact.kind == "flow":
                lines.append(
                    out(
                        f"{frame:>5} {frame * 0.001:>9.6f} {fields.get('src_ip')} → {fields.get('dst_ip')} "
                        f"TCP {fields.get('bytes', 0)} {fields.get('sport')} → {fields.get('dport')} "
                        f"[{'TLS' if fields.get('tls') else 'TCP'}] "
                        f"{('SNI=' + str(fields.get('sni'))) if fields.get('sni') else ''}",
                        "out",
                        artifact.artifact_id,
                    )
                )
            elif artifact.kind == "dns":
                lines.append(
                    out(
                        f"{frame:>5} {frame * 0.001:>9.6f} {fields.get('client_ip')} → 10.0.1.2 "
                        f"DNS 74 Standard query 0x{1000 + frame:04x} {fields.get('qname')} {fields.get('qtype', 'A')}",
                        "out",
                        artifact.artifact_id,
                    )
                )
            elif artifact.kind == "http":
                lines.append(
                    out(
                        f"{frame:>5} {frame * 0.001:>9.6f} {fields.get('client_ip')} → {fields.get('host')} "
                        f"HTTP 412 {fields.get('method', 'GET')} {fields.get('uri')} → {fields.get('status')}",
                        "out",
                        artifact.artifact_id,
                    )
                )
            elif artifact.kind == "mail":
                lines.append(
                    out(
                        f"{frame:>5} {frame * 0.001:>9.6f} {fields.get('src_ip')} → 25 "
                        f"SMTP 512 MAIL FROM:<{fields.get('from')}> RCPT TO:<{fields.get('to')}>",
                        "out",
                        artifact.artifact_id,
                    )
                )
        lines.append(out(f"{len(matched)} packets shown", "dim"))
        if display and not matched:
            lines.append(out("（显示过滤没有命中；注意 tshark 是解析后过滤，语法与 tcpdump 不同）", "hint"))
        return lines

    @staticmethod
    def _display_match(artifact: Artifact, expression: str) -> bool:
        if not expression.strip():
            return True
        fields = artifact.fields
        text = expression.strip()
        checks = {
            "ip.addr": lambda value: value in (str(fields.get("src_ip", "")), str(fields.get("dst_ip", "")), str(fields.get("client_ip", ""))),
            "ip.src": lambda value: value == str(fields.get("src_ip", "")) or value == str(fields.get("client_ip", "")),
            "ip.dst": lambda value: value == str(fields.get("dst_ip", "")) or value == str(fields.get("host", "")),
            "tcp.port": lambda value: value == str(fields.get("dport", "")),
            "udp.port": lambda value: value == str(fields.get("dport", "")),
            "dns.qry.name": lambda value: value.lower() in str(fields.get("qname", "")).lower(),
            "http.request.uri": lambda value: value.lower() in str(fields.get("uri", "")).lower(),
            "http.host": lambda value: value.lower() in str(fields.get("host", "")).lower(),
            "tls.handshake.extensions_server_name": lambda value: value.lower() in str(fields.get("sni", "")).lower(),
        }
        for key, test in checks.items():
            if text.startswith(key):
                rest = text[len(key) :].strip()
                operator = ""
                for candidate in ("==", "contains", "matches"):
                    if rest.startswith(candidate):
                        operator = candidate
                        rest = rest[len(candidate) :].strip()
                        break
                value = rest.strip().strip('"').strip("'")
                return bool(value) and test(value)
        return True

    def cmd_dig(self, args: list[str], stdin: list[Line]) -> list[Line]:
        short = "+short" in args
        reverse = "-x" in args
        qtype = "A"
        skip_index = -1
        if "-t" in args:
            try:
                skip_index = args.index("-t") + 1
                qtype = str(args[skip_index]).upper()
            except IndexError:
                raise Usage("-t 缺少记录类型")
        names = [
            item
            for index, item in enumerate(args)
            if index != skip_index and not item.startswith("+") and not item.startswith("-")
        ]
        if not names:
            raise Usage("缺少域名或 IP")
        target = names[0]
        rows = [item for item in self.telemetry.visible() if item.kind == "dns"]
        if reverse:
            matched = [item for item in rows if str(item.fields.get("answer", "")) == target]
            if not matched:
                return [out(";; no PTR record found（反查无结果；也可能是日志已超出保留期）", "warn")]
            lines = [out(f";; QUESTION SECTION:", "dim"), out(f";{target}.in-addr.arpa. IN PTR", "out")]
            for artifact in matched:
                lines.append(out(f"{target}.in-addr.arpa. 300 IN PTR {artifact.fields.get('qname', '')}", "out", artifact.artifact_id))
            return lines
        matched = [
            item
            for item in rows
            if str(item.fields.get("qname", "")).lower() == target.lower()
            and str(item.fields.get("qtype", "A")).upper() == qtype
        ]
        if not matched:
            lines = [
                out(f"; <<>> DiG 9.18.24 <<>> {target}", "dim"),
                out(";; status: NXDOMAIN", "warn"),
                out("（本回合的 DNS 日志里没有这个域名；可能没解析过，或超出保留期）", "hint"),
            ]
            others = [
                item
                for item in rows
                if str(item.fields.get("qname", "")).lower() == target.lower()
            ]
            if others:
                other_type = str(others[0].fields.get("qtype", "A"))
                lines.append(out(f"（这个名字只有 {other_type} 记录，试试 dig -t {other_type}）", "hint"))
            return lines
        if short:
            return [out(str(item.fields.get("answer", "")), "out", item.artifact_id) for item in matched]
        lines = [
            out(f"; <<>> DiG 9.18.24 <<>> {target}", "dim"),
            out(";; QUESTION SECTION:", "dim"),
            out(f";{target}. IN {qtype}", "out"),
            out(";; ANSWER SECTION:", "dim"),
        ]
        for artifact in matched:
            lines.append(out(f"{target}. 300 IN {qtype} {artifact.fields.get('answer', '?')}", "out", artifact.artifact_id))
        lines.append(out(";; Query time: 1 msec", "dim"))
        return lines

    def _resolve_device(self, target: str) -> Any:
        device = self.game.devices.get(target)
        if device is not None:
            return device
        for item in self.game.devices.values():
            if item.ip == target or item.name == target:
                return item
        return None

    def cmd_nmap(self, args: list[str], stdin: list[Line]) -> list[Line]:
        ports_arg = ""
        if "-p" in args:
            try:
                ports_arg = args[args.index("-p") + 1]
            except IndexError:
                raise Usage("-p 缺少端口")
        targets = [
            item
            for item in args
            if not item.startswith("-")
            and item not in ("-sV", "-sS", "-Pn", "-T4")
            and item != ports_arg
        ]
        if not targets:
            raise Usage("缺少目标")
        target = targets[0]
        device = self._resolve_device(target)
        if device is None:
            return [
                out(f"Starting Nmap 7.94 ( https://nmap.org )", "dim"),
                out(f"Failed to resolve \"{target}\".", "err"),
                out("（本局只允许扫描自己的资产；输入设备 ID 或内网 IP）", "hint"),
            ]
        wanted: set[int] | None = None
        if ports_arg:
            wanted = set()
            for part in ports_arg.split(","):
                if "-" in part:
                    try:
                        start, end = part.split("-", 1)
                        wanted.update(range(int(start), int(end) + 1))
                    except ValueError:
                        raise Usage(f"端口范围无效：{part}")
                else:
                    try:
                        wanted.add(int(part))
                    except ValueError:
                        raise Usage(f"端口无效：{part}")
        lines = [
            out("Starting Nmap 7.94 ( https://nmap.org ) at 2026-12-13 22:14 +0800", "dim"),
            out(f"Nmap scan report for {device.device_id} ({device.ip})", "ok"),
            out(f"Host is up (0.00042s latency).", "dim"),
        ]
        rows = SERVICE_PORTS.get(device.device_id, [])
        if wanted is not None:
            rows = [row for row in rows if row[0] in wanted]
        if not rows:
            lines.append(out("All 1000 scanned ports on the host are in ignored states.", "dim"))
        else:
            lines.append(out("PORT     STATE SERVICE  VERSION", "head"))
            for port, service, version in rows:
                if device.patched:
                    version = PATCHED_VERSIONS.get(version, version)
                lines.append(out(f"{port:<8} open  {service:<8} {version}", "out"))
        lines.append(out("Service detection performed. Please report any incorrect results at https://nmap.org/submit/ .", "dim"))
        lines.append(out("Nmap done: 1 IP address (1 host up) scanned in 0.42 seconds", "dim"))
        lines.append(out("提示：版本指纹就是攻击者的入口清单；旧版本对应的是公开 CVE。", "hint"))
        return lines

    def cmd_ps(self, args: list[str], stdin: list[Line]) -> list[Line]:
        lines = [out("USER       PID  PPID  COMMAND", "head")]
        for user, pid, ppid, command in LOCAL_PROCESSES:
            lines.append(out(f"{user:<10} {pid:<5} {ppid:<5} {command}", "out"))
        lines.append(out("这只是你值班机的进程。被入侵主机的进程要用 osqueryi / EDR 遥测查。", "hint"))
        return lines

    def cmd_osqueryi(self, args: list[str], stdin: list[Line]) -> list[Line]:
        query = " ".join(args).strip()
        if not query:
            raise Usage("缺少 SQL 查询")
        if "processes" not in query:
            return [out("osqueryi: 只支持 processes 表（本局虚拟端点）", "err")]
        host_match = re.search(r"host\s*=\s*['\"]([^'\"]+)['\"]", query)
        pid_match = re.search(r"pid\s*=\s*(\d+)", query)
        rows = [item for item in self.telemetry.visible() if item.kind == "process"]
        if host_match:
            rows = [item for item in rows if str(item.fields.get("host", "")) == host_match.group(1)]
        if pid_match:
            rows = [item for item in rows if str(item.fields.get("pid", "")) == pid_match.group(1)]
        lines = [out("pid   ppid  host        process          cmdline", "head")]
        for artifact in rows:
            fields = artifact.fields
            lines.append(
                out(
                    f"{fields.get('pid', '?'):<5} {fields.get('ppid', '?'):<5} {str(fields.get('host', '?')):<11} "
                    f"{str(fields.get('process', '?')):<16} {fields.get('cmdline', '')}",
                    "out",
                    artifact.artifact_id,
                )
            )
        if not rows:
            lines.append(out("（没有行：该主机没有 EDR 代理，或遥测已超出保留期）", "warn"))
        return lines

    def cmd_netstat(self, args: list[str], stdin: list[Line]) -> list[Line]:
        local_ips = {device.ip for device in self.game.devices.values()}
        rows = [item for item in self.telemetry.visible() if item.kind == "flow"]
        lines = [out("Proto Local Address          Foreign Address        State", "head")]
        for artifact in rows:
            fields = artifact.fields
            src = str(fields.get("src_ip", ""))
            dst = str(fields.get("dst_ip", ""))
            if src not in local_ips and dst not in local_ips:
                continue
            lines.append(
                out(
                    f"{str(fields.get('proto', 'tcp')):<5} {src + ':' + str(fields.get('sport', '?')):<24} "
                    f"{dst + ':' + str(fields.get('dport', '?')):<23} ESTABLISHED",
                    "out",
                    artifact.artifact_id,
                )
            )
        if not any(line.style == "out" for line in lines):
            lines.append(out("（当前可见的连接日志为空）", "warn"))
        return lines

    def cmd_yara(self, args: list[str], stdin: list[Line]) -> list[Line]:
        if "-r" in args:
            args = [item for item in args if item != "-r"]
        if len(args) < 2:
            raise Usage("需要规则文件和目标")
        rule_path, target = args[0], args[1]
        if rule_path not in FILE_SPECS or not FILE_SPECS[rule_path].get("static"):
            return [out(f"error: could not open file {rule_path}", "err")]
        device = self._resolve_device(target)
        rows = [item for item in self.telemetry.visible() if item.kind == "file"]
        if device is not None:
            rows = [item for item in rows if str(item.fields.get("host", "")) == device.device_id]
        else:
            rows = [item for item in rows if str(item.fields.get("path", "")).startswith(target)]
        lines: list[Line] = []
        for artifact in rows:
            rule_name = str(artifact.fields.get("rule", "Malware_Generic"))
            path = str(artifact.fields.get("path", "?"))
            lines.append(out(f"{rule_name} {path}", "warn", artifact.artifact_id))
        if not lines:
            lines.append(out("0 matches：规则没命中（也可能主机没有 EDR/文件证据）", "dim"))
        lines.append(out("YARA 只证明「文件像什么」，不证明「它做过什么」——行为要看 EDR 进程链。", "hint"))
        return lines

    def cmd_whois(self, args: list[str], stdin: list[Line]) -> list[Line]:
        if not args:
            raise Usage("缺少 IP")
        ip = args[0]
        for network, (asn, name, note) in WHOIS_DATA.items():
            prefix = network.split("/")[0].rsplit(".", 1)[0]
            if ip.startswith(prefix):
                return [
                    out(f"inetnum:      {network}", "out"),
                    out(f"origin:       {asn}", "out"),
                    out(f"netname:      {name}", "out"),
                    out(f"descr:        {note}", "dim"),
                    out("（本游戏使用 RFC 5737 文档保留段，归属为虚构数据）", "hint"),
                ]
        return [out(f"whois: no match for {ip}", "warn")]

    # ------------------------------------------------------------------
    # 控制点
    # ------------------------------------------------------------------
    def _spend(self, cost_key: str, label: str) -> list[Line] | None:
        ap, money = CONTROL_COSTS.get(cost_key, (0, 0))
        player = self.game.player
        if player.action_points < ap:
            return [out(f"{label}: AP 不足（需要 {ap} 点，现有 {player.action_points} 点）", "err")]
        if player.funds < money:
            return [out(f"{label}: 资金不足（需要 ¥{money}，现有 ¥{player.funds}）", "err")]
        if ap or money:
            self.game.spend_resources(ap, money, f"实战终端：{label}")
        return None

    def _make_rule(self, kind: str, match: dict[str, Any], command: str, note: str = "") -> ControlRule:
        self._rule_seq += 1
        rule = ControlRule(
            rule_id=f"R-{self._rule_seq:03d}",
            kind=kind,
            match=match,
            turn=self._turn(),
            command=command,
            note=note,
        )
        self.rules.append(rule)
        return rule

    def _duplicate(self, kind: str, match: dict[str, Any]) -> ControlRule | None:
        for rule in self.rules:
            if rule.kind == kind and rule.match == match:
                return rule
        return None

    def _match(self, rule: ControlRule, artifact: Artifact) -> bool:
        if rule.kind == "firewall":
            if artifact.kind != "flow":
                return False
            ip = str(rule.match.get("ip", ""))
            port = rule.match.get("port")
            fields = artifact.fields
            in_flow = ip in (str(fields.get("src_ip", "")), str(fields.get("dst_ip", "")))
            if not in_flow:
                return False
            if port and artifact.port != int(port):
                return False
            return True
        if rule.kind == "waf":
            if artifact.kind != "http":
                return False
            path = str(rule.match.get("path", ""))
            return bool(path) and path.lower() in str(artifact.fields.get("uri", "")).lower()
        if rule.kind == "ad":
            if artifact.kind != "auth":
                return False
            user = str(rule.match.get("user", "")).lower()
            artifact_user = str(artifact.fields.get("user", "")).lower()
            if not user:
                return False
            return artifact_user == user or artifact_user.split("@")[0] == user.split("@")[0]
        if rule.kind == "dns":
            if artifact.kind != "dns":
                return False
            domain = str(rule.match.get("domain", "")).lower()
            qname = str(artifact.fields.get("qname", "")).lower()
            return bool(domain) and (qname == domain or qname.endswith("." + domain))
        return False

    def _current_artifacts(self, event: Any) -> list[Artifact]:
        index = int(getattr(event, "stage_index", 0))
        return [
            item
            for item in self.telemetry.visible()
            if item.event_id == getattr(event, "event_id", "") and item.stage_index == index
        ]

    def _apply_rule_effect(self, rule: ControlRule, event: Any, hits: list[Artifact]) -> None:
        if getattr(event, "eradicated", False):
            return
        device_id = str(getattr(event, "active_device_id", ""))
        if rule.kind == "firewall":
            self.game.contain_event(event, rule.display, device_id=device_id)
            return
        if rule.kind == "waf":
            self.game.contain_event(event, rule.display, device_id=device_id)
            event.last_advance_turn = self._turn()
            return
        if rule.kind == "ad":
            self.game.contain_event(event, rule.display, device_id=device_id)
            event.credentials_reset = True
            return
        if rule.kind == "dns":
            self.game.contain_event(event, rule.display, device_id=device_id)
            return

    def _apply_rule_now(self, rule: ControlRule) -> list[Artifact]:
        matched: list[Artifact] = []
        for event in self.game.events.events:
            if not getattr(event, "is_active", False):
                continue
            hits = [item for item in self._current_artifacts(event) if self._match(rule, item)]
            if not hits:
                continue
            matched.extend(hits)
            self._apply_rule_effect(rule, event, hits)
        return matched

    def _rule_report(self, rule: ControlRule, matched: list[Artifact], boundary: str) -> list[Line]:
        lines = [out(f"规则已生效：{rule.display}（{rule.rule_id}）", "ok")]
        if matched:
            labels = "、".join(f"{item.label}" for item in matched[:4])
            lines.append(out(f"命中当前阶段：{matched[0].summary()}（证据 {labels}）", "out", matched[0].artifact_id))
            lines.append(out("结果：事件已控制（攻击停止扩散，但根因还在；清除要另外做）。", "ok"))
        else:
            lines.append(out("没有命中：当前可见证据里没有一条匹配这条规则。", "warn"))
            lines.append(out("可能原因：攻击者换了 IP/路径；传感器没覆盖；证据已超出保留期。", "hint"))
        lines.append(out(f"作用链：{self._chain_text(rule)}", "dim"))
        lines.append(out(f"边界：{boundary}", "warn"))
        return lines

    @staticmethod
    def _chain_text(rule: ControlRule) -> str:
        if rule.kind == "firewall":
            return "防火墙在 L3/L4 按源 IP 丢包 → 该 IP 的会话被切断，攻击者的这条通道失效。"
        if rule.kind == "waf":
            return "WAF 解析 HTTP 请求行 → URI 命中规则 → 返回 403，请求在到达应用前被拒。"
        if rule.kind == "ad":
            return "身份系统吊销会话/禁用账号 → 该账号后续认证被拒，攻击者持有的会话失效。"
        if rule.kind == "dns":
            return "DNS 把域名解析到黑洞地址 → 依赖域名解析的 C2 找不到真实服务端。"
        return "控制点生效。"

    def _record(self, text: str, category: str = "操作") -> None:
        try:
            self.game.logs.add(
                self._turn(),
                settings.clock_text(self._turn()),
                category,
                text,
            )
        except Exception:  # 日志系统不在时（测试/无头）不影响命令
            pass
        try:
            self.game.push_message(text, settings.GREEN)
        except Exception:
            pass

    def cmd_iptables(self, args: list[str], stdin: list[Line]) -> list[Line]:
        ip = ""
        port: int | None = None
        action = "DROP"
        index = 0
        while index < len(args):
            token = args[index]
            if token in ("-s", "--source") and index + 1 < len(args):
                ip = args[index + 1]
                index += 2
                continue
            if token in ("--dport", "--destination-port") and index + 1 < len(args):
                try:
                    port = int(args[index + 1])
                except ValueError:
                    raise Usage("--dport 需要整数端口")
                index += 2
                continue
            if token in ("-j", "--jump") and index + 1 < len(args):
                action = args[index + 1].upper()
                index += 2
                continue
            index += 1
        if not ip:
            raise Usage("缺少 -s 源 IP")
        if action not in ("DROP", "REJECT"):
            raise Usage("只支持 -j DROP / -j REJECT")
        match = {"ip": ip}
        if port:
            match["port"] = port
        command = "iptables " + " ".join(args)
        duplicate = self._duplicate("firewall", match)
        if duplicate is not None:
            return [out(f"规则已存在（{duplicate.rule_id}，第 {duplicate.turn} 回合下发），不重复下发。", "warn")]
        denied = self._spend("firewall", "防火墙规则")
        if denied:
            return denied
        rule = self._make_rule("firewall", match, command)
        matched = self._apply_rule_now(rule)
        lines = self._rule_report(
            rule,
            matched,
            "换 IP、域名前置、已经建立的其它 C2 不受影响；封 IP 通常只是买时间。",
        )
        self._record(f"防火墙规则 {rule.rule_id}：{ip}{(':' + str(port)) if port else ''} DROP")
        return lines

    def cmd_nft(self, args: list[str], stdin: list[Line]) -> list[Line]:
        text = " ".join(args)
        match = re.search(r"saddr\s+([0-9.]+)", text)
        if not match:
            raise Usage("缺少 saddr")
        ip = match.group(1)
        port_match = re.search(r"dport\s+(\d+)", text)
        rule_match = {"ip": ip}
        if port_match:
            rule_match["port"] = int(port_match.group(1))
        duplicate = self._duplicate("firewall", rule_match)
        if duplicate is not None:
            return [out(f"规则已存在（{duplicate.rule_id}），不重复下发。", "warn")]
        denied = self._spend("firewall", "nftables 规则")
        if denied:
            return denied
        rule = self._make_rule("firewall", rule_match, "nft " + text)
        matched = self._apply_rule_now(rule)
        lines = self._rule_report(
            rule,
            matched,
            "nft 与 iptables 同层：换 IP、走域名前置仍然绕过。",
        )
        self._record(f"nftables 规则 {rule.rule_id}：{ip} drop")
        return lines

    def cmd_ufw(self, args: list[str], stdin: list[Line]) -> list[Line]:
        if "from" not in args:
            raise Usage("缺少 from IP")
        try:
            ip = args[args.index("from") + 1]
        except IndexError:
            raise Usage("缺少 from IP")
        match = {"ip": ip}
        if "port" in args:
            try:
                match["port"] = int(args[args.index("port") + 1])
            except (IndexError, ValueError):
                raise Usage("port 需要整数")
        duplicate = self._duplicate("firewall", match)
        if duplicate is not None:
            return [out(f"规则已存在（{duplicate.rule_id}），不重复下发。", "warn")]
        denied = self._spend("firewall", "ufw 规则")
        if denied:
            return denied
        rule = self._make_rule("firewall", match, "ufw " + " ".join(args))
        matched = self._apply_rule_now(rule)
        lines = self._rule_report(rule, matched, "ufw 底层还是 iptables：同样只挡 IP/端口。")
        self._record(f"ufw 规则 {rule.rule_id}：deny from {ip}")
        return lines

    def cmd_waf(self, args: list[str], stdin: list[Line]) -> list[Line]:
        path = ""
        for token in args:
            if token.startswith("/"):
                path = token
                break
        if not path:
            raise Usage("需要 URI 路径，例如 waf block /upload.php")
        match = {"path": path}
        duplicate = self._duplicate("waf", match)
        if duplicate is not None:
            return [out(f"WAF 规则已存在（{duplicate.rule_id}），不重复下发。", "warn")]
        denied = self._spend("waf", "WAF 虚拟补丁")
        if denied:
            return denied
        rule = self._make_rule("waf", match, "waf " + " ".join(args))
        matched = self._apply_rule_now(rule)
        lines = self._rule_report(
            rule,
            matched,
            "只挡匹配到的 HTTP 请求；加密隧道、非 HTTP 流量、换路径或编码都能绕过。",
        )
        self._record(f"WAF 规则 {rule.rule_id}：request-uri contains {path} → deny")
        return lines

    def cmd_edr(self, args: list[str], stdin: list[Line]) -> list[Line]:
        if not args:
            raise Usage("需要 isolate / kill / scan")
        sub = args[0].lower()
        if sub not in ("isolate", "kill", "scan"):
            raise Usage(f"未知子命令 {sub}")
        if len(args) < 2:
            raise Usage(f"{sub} 需要主机")
        device = self._resolve_device(args[1])
        if device is None:
            return [out(f"edr: 找不到主机 {args[1]}", "err")]
        if device.device_id == "GW-01":
            return [out("edr: GW-01 是网络设备，没有 EDR 代理；请用 WAF / 防火墙 / IOC 封禁。", "err")]
        if sub == "isolate":
            denied = self._spend("edr_isolate", "EDR 隔离")
            if denied:
                return denied
            device.isolate()
            try:
                self.game.recompute_availability(f"EDR 隔离 {device.name}，相关业务中断")
            except Exception:
                pass
            events = [item for item in self.game.events_for_device(device.device_id) if item.is_active]
            for event in events:
                self.game.contain_event(event, "EDR 隔离", device_id=device.device_id)
            lines = [out(f"{device.name} 已由 EDR 隔离：只保留管理通道，业务流量全部断开。", "ok")]
            if events:
                lines.append(out("已控制事件：" + "、".join(item.name for item in events), "out"))
            else:
                try:
                    self.game.adjust_metric("reputation", -3, f"误隔离 {device.name}，业务受影响")
                except Exception:
                    pass
                lines.append(out("该主机当前没有活动事件——隔离会影响业务，可能属于误操作。", "warn"))
            lines.append(out("作用链：EDR 在主机侧切断网络（不是关进程）→ C2、SMB、横向全部断。", "dim"))
            lines.append(out("边界：隔离≠清除；恶意进程还在，重启或解除隔离后可能复活。", "warn"))
            self._record(f"EDR 隔离 {device.device_id}")
            return lines
        if sub == "kill":
            controlled = getattr(self.game, "controlled_events_for_device", None)
            if callable(controlled):
                events = list(controlled(device.device_id))
            else:
                events = [
                    item
                    for item in getattr(self.game.events, "events", [])
                    if not getattr(item, "eradicated", False)
                    and getattr(item, "active_device_id", "") == device.device_id
                ]
            target_event = next((item for item in events if item.contained), None)
            if target_event is None:
                return [
                    out("edr: 该主机上没有「已控制」的事件。先隔离/关断，否则杀掉后攻击者会立刻重跑。", "err"),
                    out("（真实 EDR 能直接 kill，但游戏要求先控制——这是处置顺序的教学点。）", "hint"),
                ]
            denied = self._spend("edr_kill", "EDR 查杀")
            if denied:
                return denied
            processes = [
                item
                for item in self.telemetry.visible()
                if item.kind == "process" and str(item.fields.get("host", "")) == device.device_id
            ]
            self.game.eradicate_event(target_event, "EDR 终止恶意进程", device_id=device.device_id)
            lines = [out(f"已在 {device.name} 上终止恶意进程并删除持久化。", "ok")]
            if processes:
                fields = processes[-1].fields
                lines.append(
                    out(
                        f"证据：pid {fields.get('pid', '?')} {fields.get('process', '?')} ← {fields.get('parent', '?')}，"
                        f"命令行 {fields.get('cmdline', '')}",
                        "dim",
                        processes[-1].artifact_id,
                    )
                )
            lines.append(out("作用链：EDR 看进程树 → 杀进程 + 删启动项/计划任务 → 根因移除。", "dim"))
            lines.append(out("边界：网络设备没有代理；已被窃取的凭据要另外吊销。", "warn"))
            self._record(f"EDR 查杀 {device.device_id}：{target_event.name}")
            return lines
        denied = self._spend("edr_isolate", "EDR 扫描")
        if denied:
            return denied
        rows = [
            item
            for item in self.telemetry.visible()
            if item.kind == "file" and str(item.fields.get("host", "")) == device.device_id
        ]
        lines = [out(f"在 {device.name} 上执行 YARA 扫描：命中 {len(rows)} 个文件", "ok" if rows else "dim")]
        for artifact in rows:
            lines.append(out(f"  {artifact.fields.get('rule', 'Malware_Generic')}  {artifact.fields.get('path', '?')}", "warn", artifact.artifact_id))
        if not rows:
            lines.append(out("0 命中：可能这台上没有落盘样本，或 EDR 遥测没有文件证据。", "hint"))
        return lines

    def cmd_ad(self, args: list[str], stdin: list[Line]) -> list[Line]:
        if len(args) < 2:
            raise Usage("需要 disable / revoke 和账号")
        sub = args[0].lower()
        if sub not in ("disable", "revoke"):
            raise Usage(f"未知子命令 {sub}")
        user = args[1]
        match = {"user": user}
        duplicate = self._duplicate("ad", match)
        if duplicate is not None:
            return [out(f"身份规则已存在（{duplicate.rule_id}），不重复下发。", "warn")]
        denied = self._spend("ad", "身份管控")
        if denied:
            return denied
        rule = self._make_rule("ad", match, f"ad {sub} {user}")
        matched = self._apply_rule_now(rule)
        lines = self._rule_report(
            rule,
            matched,
            "只影响这个账号的认证；本地账号、已签发的 Kerberos 票据、服务账号都不受控。",
        )
        self._record(f"身份管控 {rule.rule_id}：{sub} {user}")
        return lines

    def cmd_dns(self, args: list[str], stdin: list[Line]) -> list[Line]:
        if len(args) < 2:
            raise Usage("需要 sinkhole 和域名")
        domain = args[-1]
        match = {"domain": domain}
        duplicate = self._duplicate("dns", match)
        if duplicate is not None:
            return [out(f"DNS 规则已存在（{duplicate.rule_id}），不重复下发。", "warn")]
        denied = self._spend("dns", "DNS 黑洞")
        if denied:
            return denied
        rule = self._make_rule("dns", match, "dns " + " ".join(args))
        matched = self._apply_rule_now(rule)
        lines = self._rule_report(
            rule,
            matched,
            "只影响域名解析；直接连 IP、或用 IP 字面量的 C2 不受影响。",
        )
        self._record(f"DNS 黑洞 {rule.rule_id}：{domain}")
        return lines

    def cmd_patch(self, args: list[str], stdin: list[Line]) -> list[Line]:
        if not args:
            raise Usage("需要主机")
        device = self._resolve_device(args[0])
        if device is None:
            return [out(f"patch: 找不到主机 {args[0]}", "err")]
        denied = self._spend("patch", "安装补丁")
        if denied:
            return denied
        device.apply_patch()
        try:
            self.game.recompute_availability(f"{device.name} 安装补丁，进入短暂维护")
        except Exception:
            pass
        eradicated: list[str] = []
        for event in self.game.events_for_device(device.device_id):
            if event.eradicated:
                continue
            if event.event_type in ("Web 流量异常", "零日漏洞"):
                self.game.eradicate_event(event, "安装安全补丁", device_id=device.device_id)
                eradicated.append(event.name)
        lines = [out(f"{device.name} 补丁安装完成（{args[1] if len(args) > 1 else '安全更新'}）。", "ok")]
        if eradicated:
            lines.append(out("漏洞利用链被切断：" + "、".join(eradicated), "ok"))
        else:
            lines.append(out("补丁只修漏洞面；已经落地的后门不会因此消失，清理要用 EDR。", "warn"))
        lines.append(out("作用链：补丁消除「可被利用的版本/配置」→ 未来同类利用失败。", "dim"))
        self._record(f"安装补丁 {device.device_id}")
        return lines

    def cmd_isolate(self, args: list[str], stdin: list[Line]) -> list[Line]:
        if not args:
            raise Usage("需要主机")
        device = self._resolve_device(args[0])
        if device is None:
            return [out(f"isolate: 找不到主机 {args[0]}", "err")]
        denied = self._spend("isolate", "网络隔离")
        if denied:
            return denied
        device.isolate()
        try:
            self.game.recompute_availability(f"隔离 {device.name}，相关业务中断")
        except Exception:
            pass
        events = [item for item in self.game.events_for_device(device.device_id) if item.is_active]
        for event in events:
            self.game.contain_event(event, "隔离设备", device_id=device.device_id)
        lines = [out(f"{device.name} 已隔离。", "ok" if events else "warn")]
        lines.append(out("作用链：整台主机断网 → 攻击链的横向路径被切断。", "dim"))
        lines.append(out("边界：不断根因；隔离期间业务受影响。", "warn"))
        self._record(f"隔离 {device.device_id}")
        return lines

    def cmd_release(self, args: list[str], stdin: list[Line]) -> list[Line]:
        if not args:
            raise Usage("需要主机")
        device = self._resolve_device(args[0])
        if device is None:
            return [out(f"release: 找不到主机 {args[0]}", "err")]
        denied = self._spend("release", "解除隔离")
        if denied:
            return denied
        device.restore()
        try:
            self.game.recompute_availability(f"解除隔离 {device.name}，业务恢复")
            self.game.resume_events_on(device.device_id)
        except Exception:
            pass
        self._record(f"解除隔离 {device.device_id}")
        return [out(f"{device.name} 已解除隔离，业务恢复。", "ok")]

    def cmd_protect(self, args: list[str], stdin: list[Line]) -> list[Line]:
        if not args or args[0] not in ("backup", "bak", "BAK-01"):
            raise Usage("protect backup")
        device = self.game.devices.get("BAK-01")
        if device is None:
            return [out("protect: 找不到备份服务器", "err")]
        if device.backup_protected:
            return [out("备份服务器已经处于保护状态。", "warn")]
        denied = self._spend("protect", "备份保护")
        if denied:
            return denied
        device.protect_backup()
        self._record("备份服务器进入离线保护")
        return [out("BAK-01 已进入离线保护：勒索软件无法加密备份。", "ok")]

    # ------------------------------------------------------------------
    # 事件推进时的二次判定
    # ------------------------------------------------------------------
    def advance_block(self, event: Any) -> str:
        """下一阶段是否会被已下发的规则挡住；返回原因（空字符串 = 不挡）。"""
        if not self.rules:
            return ""
        index = int(getattr(event, "stage_index", 0)) + 1
        rows = self.telemetry.preview_stage(event, index)
        for rule in self.rules:
            for artifact in rows:
                if self._match(rule, artifact):
                    return f"{rule.display} 命中预演流量（{artifact.summary()}）"
        return ""

    # ------------------------------------------------------------------
    # 存档
    # ------------------------------------------------------------------
    def to_state(self) -> dict[str, Any]:
        return {
            "rules": [rule.to_state() for rule in self.rules],
            "rule_seq": self._rule_seq,
        }

    def apply_state(self, state: dict[str, Any]) -> None:
        rules = state.get("rules", [])
        self.rules = [ControlRule.from_state(item) for item in rules if isinstance(item, dict)]
        try:
            self._rule_seq = int(state.get("rule_seq", len(self.rules)))
        except (TypeError, ValueError):
            self._rule_seq = len(self.rules)
