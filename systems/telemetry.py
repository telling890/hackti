# -*- coding: utf-8 -*-
"""证据与传感器（Real Ops）：这个游戏里「看得见」是怎么来的。

设计口径（见 design/新玩法-真实攻防.md）：

1. 攻击者每一步都会在世界上留下痕迹，但**只有被传感器采集到的那部分**才成为证据；
2. 每种传感器有自己的「看得到 / 看不到 / 保留几回合」——这是可见性边界，不是 bug；
3. 证据是只读事实，不带结论；结论由玩家用工具查、用控制点动手。

本模块只负责「证据从哪来、长什么样、还能不能查到」，不碰命令解析与界面。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

import settings

# ---------------------------------------------------------------------------
# 传感器
# ---------------------------------------------------------------------------
ALLOWED_KINDS = frozenset({"flow", "dns", "http", "auth", "process", "file", "mail"})

KIND_LABELS = {
    "flow": "网络流",
    "dns": "DNS",
    "http": "HTTP",
    "auth": "认证",
    "process": "进程",
    "file": "文件",
    "mail": "邮件",
}


@dataclass(frozen=True)
class Sensor:
    """一种遥测来源。retention 单位：回合。"""

    sensor_id: str
    name: str
    sees: str
    blind: str
    retention: int
    coverage: str
    cost_hint: str = ""


SENSORS: dict[str, Sensor] = {
    "netflow": Sensor(
        "netflow",
        "NetFlow / 连接日志",
        "五元组、字节数、起止时间",
        "报文内容（只知道连了谁，不知道传了什么）",
        6,
        "核心交换机 / 出口",
    ),
    "pcap": Sensor(
        "pcap",
        "全流量抓包",
        "明文载荷、TLS 握手与 SNI",
        "TLS 之后的密文",
        2,
        "网关镜像口（只留 2 回合）",
    ),
    "dns": Sensor(
        "dns",
        "DNS 查询日志",
        "查询名、应答 IP、客户端",
        "域名之后被用来做什么",
        6,
        "内网 DNS",
    ),
    "proxy": Sensor(
        "proxy",
        "HTTP 代理日志",
        "URL、Host、User-Agent、状态码",
        "加密流量的内容",
        4,
        "办公网出口代理",
    ),
    "waf": Sensor(
        "waf",
        "WAF 访问日志",
        "请求行、URI、Body 长度、拦截动作",
        "非 HTTP 流量",
        4,
        "WEB-01 前置 WAF",
    ),
    "edr": Sensor(
        "edr",
        "EDR 进程遥测",
        "进程树、命令行、落盘文件、哈希",
        "网络设备（GW-01 无代理）与内存里的无文件攻击",
        6,
        "端点代理",
    ),
    "auth": Sensor(
        "auth",
        "身份认证日志",
        "登录结果、账号、来源 IP、MFA 状态",
        "拿到票据之后做了什么",
        6,
        "域控 / 网关 / 主机",
    ),
    "mail": Sensor(
        "mail",
        "邮件网关日志",
        "发件人、收件人、附件、SPF/DKIM 结果",
        "附件里的实际代码行为",
        6,
        "邮件网关",
    ),
    "yara": Sensor(
        "yara",
        "YARA 文件扫描",
        "主动扫描命中规则的样本",
        "没扫过的主机、已删除的文件",
        1,
        "按需扫描",
    ),
}

SENSOR_ORDER = tuple(SENSORS)

# 虚拟文件系统：工具能直接读的日志文件
FILE_SPECS: dict[str, dict[str, Any]] = {
    "/var/log/auth.log": {
        "title": "SSH / 域认证日志",
        "kinds": ("auth",),
        "sensors": ("auth",),
    },
    "/var/log/nginx/access.log": {
        "title": "Nginx 访问日志",
        "kinds": ("http",),
        "sensors": ("waf", "proxy", "pcap"),
    },
    "/var/log/mail.log": {
        "title": "邮件网关日志",
        "kinds": ("mail",),
        "sensors": ("mail", "pcap"),
    },
    "/var/log/dns.log": {
        "title": "DNS 查询日志",
        "kinds": ("dns",),
        "sensors": ("dns", "pcap"),
    },
    "/var/log/netflow.log": {
        "title": "NetFlow 连接日志",
        "kinds": ("flow",),
        "sensors": ("netflow",),
    },
    "/var/log/edr.json": {
        "title": "EDR 进程与文件遥测（JSON Lines）",
        "kinds": ("process", "file"),
        "sensors": ("edr", "yara"),
    },
    "/rules/malware.yar": {
        "title": "YARA 规则集（只读）",
        "kinds": (),
        "sensors": (),
        "static": [
            "rule Mimikatz_Credential_Dump",
            "{",
            "    strings:",
            "        $a = \"sekurlsa::logonpasswords\" ascii nocase",
            "        $b = \"lsass.exe\" ascii nocase",
            "    condition:",
            "        any of them",
            "}",
            "",
            "rule CobaltStrike_Beacon",
            "{",
            "    strings:",
            "        $a = { 4D 5A 90 00 }",
            "        $b = \"beacon.dll\" ascii",
            "    condition:",
            "        $a at 0 and $b",
            "}",
            "",
            "rule Ransomware_Note",
            "{",
            "    strings:",
            "        $a = \"Your files have been encrypted\" ascii nocase",
            "        $b = \"bitcoin\" ascii nocase",
            "    condition:",
            "        all of them",
            "}",
        ],
    },
}

PLACEHOLDER_RE = re.compile(r"\$\{([a-z_]+)\}")
ALLOWED_PLACEHOLDERS = frozenset(
    {"src_ip", "account", "user", "target", "device", "event", "severity", "stage_name"}
)

PROVE_TEXT = {
    "flow": "两台主机之间在某个端口建立了连接，持续多久、传了多少字节",
    "dns": "谁在什么时候把哪个域名解析到了哪个 IP",
    "http": "发起了哪个请求、命中了哪个 URI、返回了什么状态码",
    "auth": "哪个账号从哪个 IP 登录、成功还是失败、有没有走 MFA",
    "process": "进程树、完整命令行、父进程与落盘路径",
    "file": "文件落在哪台机器、什么路径、哈希是多少",
    "mail": "谁发给谁、主题、附件名、SPF/DKIM 结果",
}

BLIND_TEXT = {
    "flow": "连接里到底传了什么（加密流量只剩元数据）",
    "dns": "域名解析之后被用来做什么",
    "http": "登录之后的会话内容与非 HTTP 流量",
    "auth": "拿到会话票据之后的横向移动",
    "process": "内存里加载了什么模块、有没有无文件执行",
    "file": "文件是否被执行过",
    "mail": "附件里的代码实际会做什么",
}


# ---------------------------------------------------------------------------
# 数据装载
# ---------------------------------------------------------------------------
_OPS_CACHE: dict[str, Any] = {"path": None, "mtime": None, "data": None}


def load_ops(path: Path | str | None = None) -> dict[str, Any]:
    """读取 data/ops.json，带 mtime 缓存；数据缺失时返回空表（不阻塞游戏启动）。"""
    target = Path(path) if path else settings.OPS_FILE
    try:
        mtime = target.stat().st_mtime
    except OSError:
        return {"types": {}}
    if _OPS_CACHE["path"] == str(target) and _OPS_CACHE["mtime"] == mtime:
        return _OPS_CACHE["data"]
    try:
        with open(target, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {"types": {}}
    if not isinstance(data, dict):
        data = {"types": {}}
    data.setdefault("types", {})
    _OPS_CACHE.update({"path": str(target), "mtime": mtime, "data": data})
    return data


def op_for(event_type: str, ops: dict[str, Any] | None = None) -> dict[str, Any]:
    table = (ops or load_ops()).get("types", {})
    entry = table.get(str(event_type))
    return entry if isinstance(entry, dict) else {}


# ---------------------------------------------------------------------------
# 证据
# ---------------------------------------------------------------------------
@dataclass
class Artifact:
    """一条被某个传感器记录下来的事实。"""

    artifact_id: str
    fact_id: str
    event_id: str
    event_name: str
    event_type: str
    stage_index: int
    stage_name: str
    kind: str
    sensor: str
    turn: int
    fields: dict[str, Any]
    label: str = ""

    @property
    def sensor_name(self) -> str:
        sensor = SENSORS.get(self.sensor)
        return sensor.name if sensor else self.sensor

    @property
    def kind_label(self) -> str:
        return KIND_LABELS.get(self.kind, self.kind)

    def get(self, key: str, default: Any = "") -> Any:
        value = self.fields.get(key, default)
        return default if value is None else value

    @property
    def src(self) -> str:
        return str(self.get("src_ip", self.get("client_ip", "")))

    @property
    def dst(self) -> str:
        return str(self.get("dst_ip", self.get("host", "")))

    @property
    def port(self) -> int:
        try:
            return int(self.get("dport", 0) or 0)
        except (TypeError, ValueError):
            return 0

    def summary(self) -> str:
        """一句话事实描述（证据板/作用链用）。"""
        fields = self.fields
        if self.kind == "flow":
            extra = f"（TLS，SNI {fields.get('sni')}）" if fields.get("tls") else ""
            return (
                f"{fields.get('src_ip', '?')}:{fields.get('sport', '?')} → "
                f"{fields.get('dst_ip', '?')}:{fields.get('dport', '?')}/{fields.get('proto', 'tcp')} "
                f"{fields.get('bytes', 0)} 字节{extra}"
            )
        if self.kind == "dns":
            return f"{fields.get('client_ip', '?')} 查询 {fields.get('qname', '?')} {fields.get('qtype', 'A')} → {fields.get('answer', '?')}"
        if self.kind == "http":
            return (
                f"{fields.get('client_ip', '?')} {fields.get('method', 'GET')} "
                f"{fields.get('host', '')}{fields.get('uri', '/')} → {fields.get('status', '?')}"
            )
        if self.kind == "auth":
            return (
                f"{fields.get('user', '?')} 从 {fields.get('src_ip', '?')} 登录："
                f"{fields.get('action', '?')}"
            )
        if self.kind == "process":
            return (
                f"{fields.get('host', '?')} 上 {fields.get('parent', '?')} 启动 "
                f"{fields.get('process', '?')}（pid {fields.get('pid', '?')}）"
            )
        if self.kind == "file":
            return f"{fields.get('host', '?')} {fields.get('path', '?')}（{fields.get('event', 'created')}）"
        if self.kind == "mail":
            attachment = f"，附件 {fields.get('attachment')}" if fields.get("attachment") else ""
            return (
                f"{fields.get('from', '?')} → {fields.get('to', '?')}："
                f"《{fields.get('subject', '无主题')}》{attachment}"
            )
        return self.fact_id

    def proves(self) -> str:
        return PROVE_TEXT.get(self.kind, "这条证据能证明的事实")

    def cannot_prove(self) -> str:
        extra = BLIND_TEXT.get(self.kind, "")
        sensor = SENSORS.get(self.sensor)
        if sensor and sensor.blind and sensor.blind not in extra:
            return f"{extra}；另外这个传感器本身也看不到：{sensor.blind}"
        return extra


# ---------------------------------------------------------------------------
# 证据库
# ---------------------------------------------------------------------------
class Telemetry:
    """把事件阶段翻译成证据，并按传感器保留期裁剪。"""

    def __init__(self, game: "object", ops: dict[str, Any] | None = None) -> None:
        self.game = game
        self.ops = ops if ops is not None else load_ops()
        self.artifacts: list[Artifact] = []
        self.collected: set[str] = set()
        self._labels: dict[str, str] = {}
        self._label_seq = 0

    # -- 构建 ---------------------------------------------------------
    def _stage_turn(self, event: Any, index: int) -> int:
        turns = getattr(event, "stage_turns", None)
        if isinstance(turns, (list, tuple)) and index < len(turns):
            try:
                return int(turns[index])
            except (TypeError, ValueError):
                pass
        return max(int(getattr(event, "start_turn", 1)), int(getattr(self.game, "turn", 1)))

    def _substitute(self, value: Any, event: Any) -> Any:
        account = str(getattr(event, "account", "") or "")
        mapping = {
            "src_ip": str(getattr(event, "source_ip", "") or ""),
            "account": account,
            "user": account.split("@")[0] if account else "",
            "target": str(getattr(event, "target_id", "") or ""),
            "device": str(getattr(event, "active_device_id", "") or ""),
            "event": str(getattr(event, "name", "") or ""),
            "severity": str(getattr(event, "severity", 0)),
            "stage_name": str(getattr(event, "stage_name", "") or ""),
        }
        if isinstance(value, str):
            return PLACEHOLDER_RE.sub(lambda m: mapping.get(m.group(1), m.group(0)), value)
        if isinstance(value, list):
            return [self._substitute(item, event) for item in value]
        if isinstance(value, dict):
            return {key: self._substitute(item, event) for key, item in value.items()}
        return value

    def substitute(self, value: Any, event: Any) -> Any:
        """把 ${account} 这类占位符换成事件自己的字段（控制台复盘命令用）。"""
        return self._substitute(value, event)

    def _build_stage(self, event: Any, index: int, *, assign_labels: bool = True) -> list[Artifact]:
        entry = op_for(getattr(event, "event_type", ""), self.ops)
        stages = entry.get("stages", [])
        if not isinstance(stages, list) or index < 0 or index >= len(stages):
            return []
        spec = stages[index]
        if not isinstance(spec, dict):
            return []
        current_turn = max(1, int(getattr(self.game, "turn", 1)))
        turn = min(current_turn, self._stage_turn(event, index))
        rows: list[Artifact] = []
        for fact_index, fact in enumerate(spec.get("artifacts", [])):
            if not isinstance(fact, dict):
                continue
            kind = str(fact.get("kind", ""))
            if kind not in ALLOWED_KINDS:
                continue
            fields = self._substitute(dict(fact.get("fields", {})), event)
            sensors = fact.get("sensors") or [fact.get("sensor", "")]
            for sensor in sensors:
                sensor = str(sensor)
                if sensor not in SENSORS:
                    continue
                fact_id = f"{event.event_id}.{index}.{fact_index}"
                artifact_id = f"{fact_id}.{sensor}"
                label = ""
                if assign_labels:
                    label = self._labels.get(artifact_id, "")
                    if not label:
                        self._label_seq += 1
                        label = f"E-{self._label_seq:04d}"
                        self._labels[artifact_id] = label
                stage_name = ""
                if index < len(getattr(event, "stages", [])):
                    stage_name = str((event.stages[index] or {}).get("name", ""))
                rows.append(
                    Artifact(
                        artifact_id=artifact_id,
                        fact_id=fact_id,
                        event_id=str(getattr(event, "event_id", "")),
                        event_name=str(getattr(event, "name", "")),
                        event_type=str(getattr(event, "event_type", "")),
                        stage_index=index,
                        stage_name=stage_name,
                        kind=kind,
                        sensor=sensor,
                        turn=turn,
                        fields=fields,
                        label=label,
                    )
                )
        return rows

    def preview_stage(self, event: Any, index: int) -> list[Artifact]:
        """预演某一阶段会留下什么证据（给「规则能否挡住下一跳」用，不分配编号）。"""
        return self._build_stage(event, index, assign_labels=False)

    def refresh(self) -> None:
        """按当前回合重建证据；标签只增不改，保证同一证据编号稳定。"""
        artifacts: list[Artifact] = []
        for event in getattr(self.game.events, "events", []):
            entry = op_for(getattr(event, "event_type", ""), self.ops)
            stages = entry.get("stages", [])
            if not isinstance(stages, list) or not stages:
                continue
            last = min(int(getattr(event, "stage_index", 0)), len(stages) - 1)
            for index in range(0, last + 1):
                artifacts.extend(self._build_stage(event, index, assign_labels=True))
        artifacts.sort(key=lambda item: (item.turn, item.event_id, item.stage_index, item.artifact_id))
        self.artifacts = artifacts

    # -- 查询 ---------------------------------------------------------
    def visible(self) -> list[Artifact]:
        """当前还能查到的证据：受各传感器保留期限制。"""
        current_turn = max(1, int(getattr(self.game, "turn", 1)))
        result = []
        for artifact in self.artifacts:
            sensor = SENSORS.get(artifact.sensor)
            retention = sensor.retention if sensor else 1
            if current_turn - artifact.turn < retention:
                result.append(artifact)
        return result

    def expired(self) -> list[Artifact]:
        current_turn = max(1, int(getattr(self.game, "turn", 1)))
        result = []
        for artifact in self.artifacts:
            sensor = SENSORS.get(artifact.sensor)
            retention = sensor.retention if sensor else 1
            if current_turn - artifact.turn >= retention:
                result.append(artifact)
        return result

    def query(
        self,
        *,
        kind: str | None = None,
        sensor: str | None = None,
        event_id: str | None = None,
        stage_index: int | None = None,
    ) -> list[Artifact]:
        rows = self.visible()
        if kind:
            rows = [item for item in rows if item.kind == kind]
        if sensor:
            rows = [item for item in rows if item.sensor == sensor]
        if event_id:
            rows = [item for item in rows if item.event_id == event_id]
        if stage_index is not None:
            rows = [item for item in rows if item.stage_index == stage_index]
        return rows

    def for_file(self, path: str) -> list[Artifact]:
        spec = FILE_SPECS.get(path)
        if not spec:
            return []
        kinds = set(spec["kinds"])
        sensors = set(spec["sensors"])
        return [
            item
            for item in self.visible()
            if item.kind in kinds and item.sensor in sensors
        ]

    def facts(self) -> dict[str, list[Artifact]]:
        grouped: dict[str, list[Artifact]] = {}
        for artifact in self.visible():
            grouped.setdefault(artifact.fact_id, []).append(artifact)
        return grouped

    def for_event(self, event_id: str) -> list[Artifact]:
        return [item for item in self.visible() if item.event_id == event_id]

    def latest_for_event(self, event_id: str) -> list[Artifact]:
        rows = self.for_event(event_id)
        return [item for item in rows if item.stage_index == max((row.stage_index for row in rows), default=-1)]

    # -- 证据板 -------------------------------------------------------
    def mark(self, artifact_ids: Iterable[str]) -> int:
        visible_ids = {item.artifact_id for item in self.visible()}
        added = 0
        for artifact_id in artifact_ids:
            if artifact_id in visible_ids and artifact_id not in self.collected:
                self.collected.add(artifact_id)
                added += 1
        return added

    def findings(self) -> list[dict[str, Any]]:
        """已采集的证据，按事实合并多个传感器视角。"""
        by_fact: dict[str, list[Artifact]] = {}
        for artifact in self.artifacts:
            if artifact.artifact_id in self.collected:
                by_fact.setdefault(artifact.fact_id, []).append(artifact)
        rows: list[dict[str, Any]] = []
        for fact_id, group in by_fact.items():
            group.sort(key=lambda item: item.sensor)
            first = group[0]
            rows.append(
                {
                    "fact_id": fact_id,
                    "label": first.label,
                    "event_id": first.event_id,
                    "event_name": first.event_name,
                    "stage": first.stage_index + 1,
                    "turn": first.turn,
                    "kind": first.kind,
                    "kind_label": first.kind_label,
                    "summary": first.summary(),
                    "sensors": [item.sensor for item in group],
                    "labels": [item.label for item in group],
                    "proves": first.proves(),
                    "cannot_prove": first.cannot_prove(),
                }
            )
        rows.sort(key=lambda item: item["label"])
        return rows

    # -- 传感器清单 ---------------------------------------------------
    def sensor_rows(self) -> list[dict[str, Any]]:
        return [
            {
                "id": sensor.sensor_id,
                "name": sensor.name,
                "sees": sensor.sees,
                "blind": sensor.blind,
                "retention": sensor.retention,
                "coverage": sensor.coverage,
            }
            for sensor in SENSORS.values()
        ]

    # -- 存档 ---------------------------------------------------------
    def to_state(self) -> dict[str, Any]:
        return {
            "collected": sorted(self.collected),
            "labels": dict(self._labels),
            "label_seq": self._label_seq,
        }

    def apply_state(self, state: dict[str, Any]) -> None:
        collected = state.get("collected", [])
        if isinstance(collected, list):
            self.collected = {str(item) for item in collected}
        labels = state.get("labels", {})
        if isinstance(labels, dict):
            self._labels = {str(key): str(value) for key, value in labels.items()}
        try:
            self._label_seq = int(state.get("label_seq", len(self._labels)))
        except (TypeError, ValueError):
            self._label_seq = len(self._labels)
        self.refresh()
        # 重建时可能给旧证据补了编号，保证计数器不回退
        self._label_seq = max(self._label_seq, len(self._labels))


# ---------------------------------------------------------------------------
# 渲染（工具输出 / 证据板共用）
# ---------------------------------------------------------------------------
def _stamp(turn: int, seed: int = 0) -> tuple[str, str]:
    """返回 (syslog 时间, nginx 时间)。虚构日期 2026-12-13。"""
    hour = (settings.START_HOUR + max(0, int(turn) - 1)) % 24
    minute = (int(seed) * 7 + 11) % 60
    second = (int(seed) * 13 + 3) % 60
    syslog = f"Dec 13 {hour:02d}:{minute:02d}:{second:02d}"
    nginx = f"13/Dec/2026:{hour:02d}:{minute:02d}:{second:02d} +0800"
    return syslog, nginx


def _seed(artifact: Artifact) -> int:
    try:
        return int(artifact.fact_id.rsplit(".", 1)[-1]) + artifact.stage_index * 3
    except (ValueError, IndexError):
        return 0


def render_lines(artifact: Artifact) -> list[str]:
    """把一条证据渲染成它在日志文件里真实的样子。"""
    seed = _seed(artifact)
    syslog, nginx = _stamp(artifact.turn, seed)
    fields = artifact.fields
    if artifact.kind == "flow":
        line = (
            f"{syslog} {fields.get('src_ip', '?')}:{fields.get('sport', '?')} -> "
            f"{fields.get('dst_ip', '?')}:{fields.get('dport', '?')} {fields.get('proto', 'tcp')} "
            f"{fields.get('bytes', 0)} bytes / {fields.get('packets', 1)} pkts"
        )
        if fields.get("tls"):
            line += f" tls sni={fields.get('sni', '-')}"
        return [line]
    if artifact.kind == "dns":
        return [
            f"{syslog} client {fields.get('client_ip', '?')}#{fields.get('sport', 53124)}: "
            f"query: {fields.get('qname', '?')} {fields.get('qtype', 'A')} -> {fields.get('answer', '?')}"
        ]
    if artifact.kind == "http":
        return [
            f"{fields.get('client_ip', '?')} - - [{nginx}] "
            f"\"{fields.get('method', 'GET')} {fields.get('uri', '/')} HTTP/1.1\" "
            f"{fields.get('status', 200)} {fields.get('size', 0)} \"-\" "
            f"\"{fields.get('user_agent', 'curl/8.5.0')}\" host={fields.get('host', '-')}"
        ]
    if artifact.kind == "auth":
        return [
            f"{syslog} {fields.get('host', 'gw01')} sshd[{2200 + seed}]: "
            f"{fields.get('action', 'Failed password')} for {fields.get('user', '?')} from "
            f"{fields.get('src_ip', '?')} port {fields.get('sport', 51234)} ssh2"
        ]
    if artifact.kind in ("process", "file"):
        payload = {"ts": syslog, **{key: value for key, value in fields.items()}}
        return [json.dumps(payload, ensure_ascii=False, sort_keys=False)]
    if artifact.kind == "mail":
        msgid = f"{fields.get('src_ip', 'unknown')}-{seed:04d}"
        lines = [
            f"{syslog} mailgw postfix/smtpd[{8000 + seed}]: connect from unknown[{fields.get('src_ip', '?')}]",
            f"{syslog} mailgw amavis[{9000 + seed}]: {msgid} From: {fields.get('from', '?')} "
            f"To: {fields.get('to', '?')} Subject: {fields.get('subject', '-')}",
        ]
        if fields.get("attachment"):
            lines.append(
                f"{syslog} mailgw amavis[{9000 + seed}]: {msgid} Attachment: "
                f"{fields.get('attachment')} (application/octet-stream)"
            )
        if fields.get("spf"):
            lines.append(
                f"{syslog} mailgw postfix/policy[{7000 + seed}]: {msgid} SPF={fields.get('spf')} "
                f"dkim={fields.get('dkim', 'none')}"
            )
        return lines
    return [artifact.summary()]


def describe_file(path: str) -> str:
    spec = FILE_SPECS.get(path)
    return str(spec.get("title", path)) if spec else ""


# ---------------------------------------------------------------------------
# 校验（工具脚本与测试共用）
# ---------------------------------------------------------------------------
def validate_ops(ops: dict[str, Any], event_types: dict[str, int]) -> list[str]:
    """检查 ops.json 是否覆盖所有事件类型与阶段；返回问题列表（空 = 通过）。"""
    problems: list[str] = []
    table = ops.get("types", {})
    if not isinstance(table, dict):
        return ["types 必须是对象"]
    for event_type, stage_count in event_types.items():
        entry = table.get(event_type)
        if not isinstance(entry, dict):
            problems.append(f"缺少事件类型：{event_type}")
            continue
        stages = entry.get("stages")
        if not isinstance(stages, list):
            problems.append(f"{event_type}: stages 必须是列表")
            continue
        if len(stages) < stage_count:
            problems.append(f"{event_type}: 只有 {len(stages)} 个阶段，事件需要 {stage_count} 个")
        for index, stage in enumerate(stages[:stage_count]):
            if not isinstance(stage, dict):
                problems.append(f"{event_type}[{index}]: 阶段必须是对象")
                continue
            red = stage.get("red")
            if not isinstance(red, dict) or not red.get("command") or not red.get("why"):
                problems.append(f"{event_type}[{index}]: red.command / red.why 缺失")
            artifacts = stage.get("artifacts")
            if not isinstance(artifacts, list) or len(artifacts) < 2:
                problems.append(f"{event_type}[{index}]: 证据少于 2 条")
                continue
            for fact_index, fact in enumerate(artifacts):
                if not isinstance(fact, dict):
                    problems.append(f"{event_type}[{index}][{fact_index}]: 证据必须是对象")
                    continue
                if fact.get("kind") not in ALLOWED_KINDS:
                    problems.append(f"{event_type}[{index}][{fact_index}]: 未知 kind {fact.get('kind')!r}")
                sensors = fact.get("sensors")
                if not isinstance(sensors, list) or not sensors:
                    problems.append(f"{event_type}[{index}][{fact_index}]: sensors 必须是非空列表")
                    continue
                for sensor in sensors:
                    if sensor not in SENSORS:
                        problems.append(f"{event_type}[{index}][{fact_index}]: 未知传感器 {sensor!r}")
                serialized = json.dumps(fact.get("fields", {}), ensure_ascii=False)
                for name in PLACEHOLDER_RE.findall(serialized):
                    if name not in ALLOWED_PLACEHOLDERS:
                        problems.append(f"{event_type}[{index}][{fact_index}]: 未知占位符 ${{{name}}}")
    return problems
