# -*- coding: utf-8 -*-
"""红蓝靶场世界模型（Cyber Range）。

和「真实攻防」那一层不同：这里不是预先写好的证据，而是一个会被攻击/防守动作
**真实改变**的世界。证据是世界的传感器投影：

    世界事件（flow / http / auth / process / file / db）
        └─ 传感器（netflow / http / auth / edr / file / db）
              └─ 玩家命令输出 / 告警

所有目标、账号、漏洞都是虚构数据；本模块不发起任何网络连接。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import settings


@dataclass
class Host:
    host_id: str
    name: str
    ip: str
    role: str
    os: str
    exposed: bool
    reachable_from: tuple[str, ...]
    services: dict[int, dict[str, str]]
    users: dict[str, dict[str, Any]]
    files: dict[str, str]
    databases: dict[str, Any] = field(default_factory=dict)


@dataclass
class Alert:
    tick: int
    kind: str
    title: str
    severity: str
    sensor: str
    detail: str


class World:
    """一个可被动作修改的小型网络世界。"""

    def __init__(self, scenario: dict[str, Any]) -> None:
        self.scenario = scenario
        self.range_id = str(scenario.get("id", "range"))
        self.code = str(scenario.get("code", "01"))
        self.name = str(scenario.get("name", "红蓝靶场"))
        self.difficulty = str(scenario.get("difficulty", "入门"))
        self.briefing = str(scenario.get("briefing", ""))
        self.max_ticks = int(scenario.get("max_ticks", 10))
        self.objective = dict(scenario.get("objective", {}))
        self.duel_flags = [dict(item) for item in ((scenario.get("duel") or {}).get("flags") or [])]
        self.captured_flags: set[str] = set()
        self.blue_trace = 0
        self.detection_bonus = 0
        self.tutorial = False
        self.exfiltrated = False
        self.egress_block_until = 0
        self.proxy_charges = 2
        self.wipe_charges = 1
        self.egress_charges = 1
        self.honeypot_charges = 1
        self.honeypot_active = False
        self.attacker = dict(scenario.get("attacker", {}))
        self.attacker_ip = str(self.attacker.get("ip", "203.0.113.77"))
        self.attacker_user = str(self.attacker.get("user", "kali"))

        self.hosts: dict[str, Host] = {}
        for item in scenario.get("hosts", []):
            host = Host(
                host_id=str(item["id"]),
                name=str(item.get("name", item["id"])),
                ip=str(item["ip"]),
                role=str(item.get("role", "")),
                os=str(item.get("os", "")),
                exposed=bool(item.get("exposed", False)),
                reachable_from=tuple(str(value) for value in item.get("reachable_from", [])),
                services={
                    int(port): dict(info)
                    for port, info in (item.get("services") or {}).items()
                },
                users={str(name): dict(info) for name, info in (item.get("users") or {}).items()},
                files={str(path): str(text) for path, text in (item.get("files") or {}).items()},
                databases=dict(item.get("databases") or {}),
            )
            self.hosts[host.host_id] = host
        self.detection_rules = {
            str(item.get("id")): dict(item) for item in scenario.get("detections", [])
        }

        # 世界状态
        self.tick = 1
        self.persona = "red"
        self.shell_host = "ATK"
        self.shell_user = self.attacker_user
        self.cwd = str(self.attacker.get("cwd", "/home/kali"))
        self.known_creds: set[tuple[str, str]] = set()
        self.firewall: list[dict[str, Any]] = []
        self.waf_rules: list[str] = []
        self.patched_upload = False
        self.shell_uploaded = False
        self.shell_dead = False
        self.known_db_creds: tuple[str, str] | None = None
        self.flag_read = False
        self.flag_value = str(self.objective.get("value", ""))
        self.failed = 0
        self.actions = 0

        # 传感器原始日志（世界的投影源）
        self.flows: list[dict[str, Any]] = []
        self.http: list[dict[str, Any]] = []
        self.auth: list[dict[str, Any]] = []
        self.processes: list[dict[str, Any]] = []
        self.files: list[dict[str, Any]] = []
        self.db_queries: list[dict[str, Any]] = []
        self.firewall_log: list[dict[str, Any]] = []
        self.alerts: list[Alert] = []
        self.notes: list[str] = []

        # 供界面显示的最近一次「玩家动作」
        self.last_command = ""
        self.last_tick = 1
        self._pid = 2200

    # ------------------------------------------------------------------
    # 查询
    # ------------------------------------------------------------------
    def host(self, token: str) -> Host | None:
        text = str(token or "").strip()
        if text in self.hosts:
            return self.hosts[text]
        for item in self.hosts.values():
            if item.ip == text or item.name == text:
                return item
        return None

    def current_host(self) -> Host | None:
        return self.hosts.get(self.shell_host)

    def attacker_host(self) -> Host | None:
        return self.hosts.get("ATK")

    def can_reach(self, src_host_id: str, dst_host_id: str) -> bool:
        """ATK 只能到暴露面；内网主机只能由允许的来源访问。"""
        dst = self.hosts.get(dst_host_id)
        if dst is None:
            return False
        if dst.exposed:
            return True
        return src_host_id in dst.reachable_from

    def firewall_blocks(self, ip: str) -> bool:
        return any(str(rule.get("ip", "")) == str(ip) for rule in self.firewall)

    def waf_blocks(self, path: str) -> bool:
        text = str(path or "").lower()
        return any(rule and rule.lower() in text for rule in self.waf_rules)

    def add_firewall(self, ip: str) -> bool:
        if any(str(rule.get("ip")) == ip for rule in self.firewall):
            return False
        self.firewall.append({"ip": ip, "tick": self.tick})
        return True

    def add_waf(self, path: str) -> bool:
        path = str(path or "").strip()
        if not path:
            return False
        if path in self.waf_rules:
            return False
        self.waf_rules.append(path)
        return True

    def add_cred(self, host_id: str, user: str) -> None:
        self.known_creds.add((host_id, user))

    def has_cred(self, host_id: str, user: str) -> bool:
        return (host_id, user) in self.known_creds

    # ------------------------------------------------------------------
    # 日志：动作改变世界后写这里
    # ------------------------------------------------------------------
    def _next_pid(self) -> int:
        self._pid += 7
        return self._pid

    def add_flow(
        self,
        src_host: str,
        dst_host: str,
        dport: int,
        *,
        payload: str = "",
        proto: str = "tcp",
        bytes_: int = 0,
        stealth: bool = False,
    ) -> dict[str, Any]:
        src = self.hosts.get(src_host)
        dst = self.hosts.get(dst_host)
        src_ip = src.ip if src else (self.attacker_ip if src_host == "ATK" else src_host)
        dst_ip = dst.ip if dst else dst_host
        flow = {
            "tick": self.tick,
            "src_host": src_host,
            "src_ip": src_ip,
            "src_port": 40000 + (self.tick * 137) % 20000,
            "dst_host": dst_host,
            "dst_ip": dst_ip,
            "dst_port": int(dport),
            "proto": proto,
            "bytes": int(bytes_ or (120 + (self.tick * 53 + dport) % 900)),
            "payload": payload,
            "stealth": bool(stealth),
        }
        self.flows.append(flow)
        return flow

    def add_http(self, src_host: str, dst_host: str, method: str, path: str, status: int, *, body: str = "", ua: str = "curl/8.5.0") -> dict[str, Any]:
        src = self.hosts.get(src_host)
        dst = self.hosts.get(dst_host)
        event = {
            "tick": self.tick,
            "src_host": src_host,
            "src_ip": src.ip if src else self.attacker_ip,
            "dst_host": dst_host,
            "dst_ip": dst.ip if dst else dst_host,
            "method": method.upper(),
            "path": path,
            "status": int(status),
            "body": body,
            "ua": ua,
            "bytes": 180 + len(body),
        }
        self.http.append(event)
        return event

    def add_auth(self, host_id: str, user: str, src_ip: str, success: bool, *, method: str = "password") -> dict[str, Any]:
        event = {
            "tick": self.tick,
            "host": host_id,
            "user": user,
            "src_ip": src_ip,
            "success": bool(success),
            "method": method,
        }
        self.auth.append(event)
        return event

    def add_process(self, host_id: str, user: str, process: str, cmdline: str, *, parent: str = "bash", parent_pid: int | None = None) -> dict[str, Any]:
        pid = self._next_pid()
        event = {
            "tick": self.tick,
            "host": host_id,
            "user": user,
            "pid": pid,
            "ppid": parent_pid or (pid - 7),
            "process": process,
            "parent": parent,
            "cmdline": cmdline,
        }
        self.processes.append(event)
        return event

    def add_file(self, host_id: str, path: str, action: str, *, owner: str = "www-data", size: int = 0) -> dict[str, Any]:
        event = {
            "tick": self.tick,
            "host": host_id,
            "path": path,
            "action": action,
            "owner": owner,
            "size": int(size or len(path) * 11),
        }
        self.files.append(event)
        return event

    def add_db(self, host_id: str, user: str, query: str, rows: int = 0) -> dict[str, Any]:
        event = {
            "tick": self.tick,
            "host": host_id,
            "user": user,
            "query": query,
            "rows": int(rows),
            "src_host": self.shell_host,
        }
        self.db_queries.append(event)
        return event

    def note(self, text: str) -> None:
        self.notes.append(str(text))

    # ------------------------------------------------------------------
    # 检测：告警是传感器在世界上看到的东西
    # ------------------------------------------------------------------
    def refresh_alerts(self) -> None:
        tick_flows = [item for item in self.flows if item["tick"] == self.tick]
        by_source: dict[str, set[int]] = {}
        for item in tick_flows:
            if item.get("stealth"):
                continue
            if item["dst_host"] == "ATK":
                continue
            by_source.setdefault(str(item["src_host"]), set()).add(int(item["dst_port"]))
        for source, ports in by_source.items():
            if len(ports) >= 5:
                source_ip = next(
                    (item["src_ip"] for item in tick_flows if item["src_host"] == source),
                    source,
                )
                self._raise("scan", f"来源 {source_ip} 在短时间内探测了 {len(ports)} 个端口")
                break

    @property
    def egress_blocked(self) -> bool:
        return self.tick <= int(self.egress_block_until)

        failures = [
            item for item in self.auth if item["tick"] == self.tick and not item["success"]
        ]
        if len(failures) >= 3:
            user = failures[0]["user"]
            self._raise("brute", f"账号 {user} 连续登录失败 {len(failures)} 次")

        for item in self.http:
            if item["tick"] != self.tick:
                continue
            if item["method"] == "POST" and item["path"].startswith("/upload.php") and item["status"] == 200:
                self._raise("upload", "POST /upload.php 返回 200，uploads 目录新增文件")

        for item in self.processes:
            if item["tick"] != self.tick:
                continue
            if "php-fpm" in str(item.get("parent", "")) and "sh -c" in str(item.get("cmdline", "")):
                self._raise("webshell", f"php-fpm 派生子进程：{item.get('cmdline')}")

        for item in self.db_queries:
            if item["tick"] == self.tick:
                self._raise("db", f"{item['user']} 执行：{item['query'][:80]}")
                break

    def _raise(self, kind: str, detail: str) -> None:
        rule = self.detection_rules.get(kind, {})
        if any(alert.kind == kind and alert.tick == self.tick for alert in self.alerts):
            return
        self.alerts.append(
            Alert(
                tick=self.tick,
                kind=kind,
                title=str(rule.get("title", kind)),
                severity=str(rule.get("severity", "中危")),
                sensor=str(rule.get("sensor", "")),
                detail=detail,
            )
        )

    # ------------------------------------------------------------------
    # 传感器视图
    # ------------------------------------------------------------------
    def sensor_netflow(self, tick: int | None = None) -> list[dict[str, Any]]:
        return [item for item in self.flows if tick is None or item["tick"] == tick]

    def sensor_http(self, tick: int | None = None) -> list[dict[str, Any]]:
        return [item for item in self.http if tick is None or item["tick"] == tick]

    def sensor_auth(self, tick: int | None = None) -> list[dict[str, Any]]:
        return [item for item in self.auth if tick is None or item["tick"] == tick]

    def sensor_edr(self, tick: int | None = None) -> list[dict[str, Any]]:
        return [item for item in self.processes if tick is None or item["tick"] == tick]

    def sensor_files(self, tick: int | None = None) -> list[dict[str, Any]]:
        return [item for item in self.files if tick is None or item["tick"] == tick]

    def sensor_db(self, tick: int | None = None) -> list[dict[str, Any]]:
        return [item for item in self.db_queries if tick is None or item["tick"] == tick]

    # ------------------------------------------------------------------
    # 回合与结算
    # ------------------------------------------------------------------
    @property
    def clock(self) -> str:
        minutes = (self.tick - 1) * 9
        hour = (22 + minutes // 60) % 24
        minute = minutes % 60
        return f"{hour:02d}:{minute:02d}"

    @property
    def is_over(self) -> bool:
        return self.flag_read or self.tick > self.max_ticks or self.detection >= 100

    @property
    def detection(self) -> int:
        """蓝队怀疑度：告警越多、动作越多，越容易被封。"""
        value = len(self.alerts) * 18 + max(0, self.actions - 2) * 3 + int(self.detection_bonus)
        return max(0, min(100, value))

    @property
    def flags_total(self) -> int:
        return len(self.duel_flags)

    @property
    def flags_count(self) -> int:
        return len(self.captured_flags)

    def capture_flag(self, flag_id: str) -> None:
        self.captured_flags.add(str(flag_id))
        for flag in self.duel_flags:
            if str(flag.get("id")) == str(flag_id):
                self.flag_value = str(flag.get("value", ""))
                break
        if self.duel_flags and len(self.captured_flags) >= len(self.duel_flags):
            self.flag_read = True

    def advance(self, cost: int = 1) -> None:
        self.last_tick = self.tick
        self.tick += max(1, int(cost))

    def fail(self) -> None:
        self.failed += 1

    def score(self) -> int:
        value = 100
        value -= 8 * len(self.alerts)
        value -= 3 * self.failed
        value -= 2 * max(0, self.tick - 1)
        if self.flag_read:
            value += 30
        return max(0, min(100, value))

    def grade(self) -> str:
        value = self.score()
        if self.flag_read and value >= 80:
            return "S · 干净利落"
        if self.flag_read and value >= 60:
            return "A · 达成但有痕迹"
        if self.flag_read:
            return "B · 打穿了，但防守方全看见了"
        if self.tick > self.max_ticks:
            return "C · 超时"
        return "D · 未达成"

    # ------------------------------------------------------------------
    def to_state(self) -> dict[str, Any]:
        return {
            "tick": self.tick,
            "persona": self.persona,
            "shell_host": self.shell_host,
            "shell_user": self.shell_user,
            "cwd": self.cwd,
            "known_creds": sorted([list(item) for item in self.known_creds]),
            "firewall": list(self.firewall),
            "waf_rules": list(self.waf_rules),
            "patched_upload": self.patched_upload,
            "shell_uploaded": self.shell_uploaded,
            "shell_dead": self.shell_dead,
            "known_db_creds": list(self.known_db_creds) if self.known_db_creds else None,
            "flag_read": self.flag_read,
            "flag_value": self.flag_value,
            "failed": self.failed,
            "actions": self.actions,
            "flows": list(self.flows[-200:]),
            "http": list(self.http[-100:]),
            "auth": list(self.auth[-100:]),
            "processes": list(self.processes[-100:]),
            "files": list(self.files[-100:]),
            "db_queries": list(self.db_queries[-50:]),
            "alerts": [
                {
                    "tick": item.tick,
                    "kind": item.kind,
                    "title": item.title,
                    "severity": item.severity,
                    "sensor": item.sensor,
                    "detail": item.detail,
                }
                for item in self.alerts
            ],
        }


def load_missions(path: Path | str | None = None) -> list[dict[str, Any]]:
    target = Path(path) if path else settings.RANGE_FILE
    with open(target, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise settings.DataError("range_missions.json 的根节点必须是对象")
    if isinstance(data.get("missions"), list):
        missions = [item for item in data["missions"] if isinstance(item, dict)]
    else:
        missions = [data]
    if not missions:
        raise settings.DataError("range_missions.json 里没有任务")
    return missions


def load_scenario(path: Path | str | None = None, mission_id: str | None = None) -> dict[str, Any]:
    missions = load_missions(path)
    if mission_id:
        for item in missions:
            if str(item.get("id", "")) == str(mission_id):
                return item
    return missions[0]


def build_world(path: Path | str | None = None, mission_id: str | None = None) -> World:
    return World(load_scenario(path, mission_id))
