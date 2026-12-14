# -*- coding: utf-8 -*-
"""证据与传感器（Real Ops）单元测试。

不依赖 pygame / 存档：用最小假对象驱动 Telemetry，覆盖
证据生成、占位符替换、传感器保留期、文件渲染、证据板与数据校验。
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from systems.telemetry import (  # noqa: E402
    Telemetry,
    load_ops,
    op_for,
    render_lines,
    validate_ops,
)


class FakeDevice:
    def __init__(self, device_id: str, ip: str) -> None:
        self.device_id = device_id
        self.ip = ip
        self.name = device_id


class FakeEvent:
    def __init__(self, event_type: str = "钓鱼邮件") -> None:
        self.event_id = "EVT-TEST"
        self.event_type = event_type
        self.name = "测试钓鱼事件"
        self.source_ip = "198.51.100.23"
        self.account = "li.na@example-corp.test"
        self.target_id = "PC-01"
        self.stage_index = 0
        self.start_turn = 1
        self.stage_turns = [1]
        self.stages = [{"name": "邮件投递"}, {"name": "附件被打开"}]
        self.contained = False
        self.eradicated = False

    @property
    def stage_name(self) -> str:
        return str(self.stages[self.stage_index]["name"])

    @property
    def active_device_id(self) -> str:
        return self.target_id

    @property
    def is_active(self) -> bool:
        return not self.contained and not self.eradicated


class FakeEvents:
    def __init__(self, events: list[FakeEvent]) -> None:
        self.events = events


class FakeGame:
    def __init__(self, event: FakeEvent | None = None) -> None:
        self.turn = 1
        self.events = FakeEvents([event or FakeEvent()])
        self.devices = {"PC-01": FakeDevice("PC-01", "192.0.2.101")}


OPS = {
    "types": {
        "钓鱼邮件": {
            "mitre": ["T1566.001", "T1204.002"],
            "stages": [
                {
                    "tactic": "初始访问",
                    "technique": "T1566.001 鱼叉式附件",
                    "red": {
                        "tool": "swaks",
                        "command": "swaks --to li.na@example-corp.test --attach invoice.docm",
                        "why": "邮件网关只查 SPF，仿冒域名差一个字符。",
                    },
                    "artifacts": [
                        {
                            "kind": "mail",
                            "sensors": ["mail"],
                            "fields": {
                                "from": "billing@paypa1-secure.example.com",
                                "to": "${account}",
                                "subject": "紧急：付款凭证确认",
                                "attachment": "invoice.docm",
                                "spf": "pass",
                                "src_ip": "${src_ip}",
                            },
                        },
                        {
                            "kind": "flow",
                            "sensors": ["netflow", "pcap"],
                            "fields": {
                                "src_ip": "192.0.2.101",
                                "sport": 49812,
                                "dst_ip": "${src_ip}",
                                "dport": 443,
                                "proto": "tcp",
                                "bytes": 12433,
                                "packets": 14,
                                "tls": True,
                                "sni": "cdn-sync.example",
                            },
                        },
                        {
                            "kind": "dns",
                            "sensors": ["dns"],
                            "fields": {
                                "client_ip": "192.0.2.101",
                                "qname": "paypa1-secure.example.com",
                                "qtype": "A",
                                "answer": "198.51.100.23",
                            },
                        },
                    ],
                },
                {
                    "tactic": "执行",
                    "technique": "T1204.002 恶意文件",
                    "red": {
                        "tool": "powershell",
                        "command": "powershell -nop -w hidden -enc SQBFAFgA",
                        "why": "宏安全策略是「启用内容」，终端没有脚本块日志。",
                    },
                    "artifacts": [
                        {
                            "kind": "process",
                            "sensors": ["edr"],
                            "fields": {
                                "host": "${device}",
                                "user": "${user}",
                                "process": "powershell.exe",
                                "pid": 4412,
                                "ppid": 3312,
                                "parent": "winword.exe",
                                "cmdline": "powershell -nop -w hidden -enc SQBFAFgA",
                                "path": "C:/Users/li.na/AppData/Local/Temp/a.ps1",
                            },
                        },
                        {
                            "kind": "auth",
                            "sensors": ["auth"],
                            "fields": {
                                "host": "gw01",
                                "user": "li.na",
                                "action": "Failed password",
                                "src_ip": "${src_ip}",
                                "sport": 51234,
                            },
                        },
                        {
                            "kind": "flow",
                            "sensors": ["netflow"],
                            "fields": {
                                "src_ip": "192.0.2.101",
                                "sport": 50123,
                                "dst_ip": "${src_ip}",
                                "dport": 8443,
                                "proto": "tcp",
                                "bytes": 9000,
                                "packets": 9,
                            },
                        },
                    ],
                },
            ],
        }
    }
}


class TelemetryTest(unittest.TestCase):
    def setUp(self) -> None:
        self.event = FakeEvent()
        self.game = FakeGame(self.event)
        self.telemetry = Telemetry(self.game, ops=OPS)
        self.telemetry.refresh()

    def test_artifacts_generated_with_labels(self) -> None:
        rows = self.telemetry.visible()
        self.assertEqual(len(rows), 4)  # mail + flow(netflow) + flow(pcap) + dns
        labels = [row.label for row in rows]
        self.assertTrue(all(label.startswith("E-") for label in labels))
        self.assertEqual(len(set(labels)), len(labels))

    def test_placeholders_are_substituted(self) -> None:
        mail = next(row for row in self.telemetry.visible() if row.kind == "mail")
        self.assertEqual(mail.fields["to"], "li.na@example-corp.test")
        self.assertEqual(mail.fields["src_ip"], "198.51.100.23")
        flow = next(row for row in self.telemetry.visible() if row.kind == "flow")
        self.assertEqual(flow.fields["dst_ip"], "198.51.100.23")

    def test_pcap_retention_expires(self) -> None:
        self.game.turn = 3
        self.telemetry.refresh()
        sensors = {row.sensor for row in self.telemetry.visible()}
        self.assertNotIn("pcap", sensors)
        self.assertIn("netflow", sensors)

    def test_stage_advance_adds_artifacts(self) -> None:
        self.event.stage_index = 1
        self.event.stage_turns = [1, 2]
        self.game.turn = 2
        self.telemetry.refresh()
        kinds = {row.kind for row in self.telemetry.visible()}
        self.assertIn("process", kinds)
        self.assertIn("auth", kinds)

    def test_file_render_and_query(self) -> None:
        rows = self.telemetry.for_file("/var/log/dns.log")
        self.assertEqual(len(rows), 1)
        lines = render_lines(rows[0])
        self.assertIn("paypa1-secure.example.com", lines[0])
        self.assertEqual(self.telemetry.for_file("/var/log/nope.log"), [])

    def test_mark_and_findings(self) -> None:
        rows = self.telemetry.for_file("/var/log/mail.log")
        self.assertEqual(self.telemetry.mark([rows[0].artifact_id]), 1)
        self.assertEqual(self.telemetry.mark([rows[0].artifact_id]), 0)
        findings = self.telemetry.findings()
        self.assertEqual(len(findings), 1)
        self.assertTrue(findings[0]["proves"])
        self.assertTrue(findings[0]["cannot_prove"])
        self.assertTrue(findings[0]["sensors"])

    def test_validate_ops_detects_missing_stage(self) -> None:
        self.assertEqual(validate_ops(OPS, {"钓鱼邮件": 2}), [])
        problems = validate_ops(OPS, {"钓鱼邮件": 30})
        self.assertTrue(problems)

    def test_load_ops_real_file_shape(self) -> None:
        data = load_ops()
        self.assertIsInstance(data, dict)
        self.assertIn("types", data)
        if data.get("types"):
            event_types = {"钓鱼邮件": 4, "异常登录": 3, "模拟勒索软件": 3, "Web 流量异常": 3, "内部账号异常访问": 3, "零日漏洞": 3}
            problems = validate_ops(data, event_types)
            self.assertEqual(problems, [], "\n".join(problems))


if __name__ == "__main__":
    unittest.main()
