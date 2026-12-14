# -*- coding: utf-8 -*-
"""实战终端（Real Ops Console）单元测试。

覆盖：命令冒烟、管道、取证工具、控制点命中/未命中/重复、推进阻断、存档。
用最小假对象驱动，不启动 pygame。
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from systems.console import Console, Line  # noqa: E402
from systems.telemetry import Telemetry  # noqa: E402
from test_telemetry import OPS, FakeEvent  # noqa: E402


class FakePlayer:
    def __init__(self) -> None:
        self.action_points = 6
        self.funds = 1000


class FakeLogs:
    def __init__(self) -> None:
        self.entries: list[dict[str, object]] = []

    def add(self, turn: int, clock: str, category: str, message: str, **kwargs: object) -> None:
        self.entries.append(
            {"turn": turn, "clock": clock, "category": category, "message": message, **kwargs}
        )


class FakeDevice:
    def __init__(self, device_id: str, ip: str, patched: bool = False) -> None:
        self.device_id = device_id
        self.ip = ip
        self.name = device_id
        self.patched = patched
        self.isolated = False
        self.backup_protected = False

    def isolate(self) -> None:
        self.isolated = True

    def restore(self) -> None:
        self.isolated = False

    def apply_patch(self) -> None:
        self.patched = True

    def protect_backup(self) -> None:
        self.backup_protected = True


class FakeEvents:
    def __init__(self, events: list[FakeEvent]) -> None:
        self.events = events


class FakeGame:
    state = "playing"

    def __init__(self, event: FakeEvent | None = None) -> None:
        self.turn = 1
        self.event = event or FakeEvent()
        self.events = FakeEvents([self.event])
        self.devices = {
            "PC-01": FakeDevice("PC-01", "192.0.2.101"),
            "WEB-01": FakeDevice("WEB-01", "203.0.113.10"),
            "GW-01": FakeDevice("GW-01", "192.0.2.1"),
        }
        self.player = FakePlayer()
        self.logs = FakeLogs()
        self.contained: list[tuple[str, str]] = []
        self.eradicated: list[tuple[str, str]] = []
        self.metrics: list[tuple[str, int, str]] = []
        self.telemetry = Telemetry(self, ops=OPS)
        self.console = Console(self)

    # -- 游戏接口 -----------------------------------------------------
    def spend_resources(self, ap: int, money: int, reason: str) -> bool:
        if self.player.action_points < ap or self.player.funds < money:
            return False
        self.player.action_points -= ap
        self.player.funds -= money
        return True

    def contain_event(self, event: object, method: str, device_id: str = "", **kwargs: object) -> None:
        if getattr(event, "eradicated", False) or getattr(event, "contained", False):
            return
        event.contained = True
        event.containment_method = method
        self.contained.append((getattr(event, "event_id", ""), method))

    def eradicate_event(self, event: object, method: str, device_id: str = "", **kwargs: object) -> None:
        event.eradicated = True
        event.contained = True
        self.eradicated.append((getattr(event, "event_id", ""), method))

    def events_for_device(self, device_id: str) -> list[object]:
        return [item for item in self.events.events if item.target_id == device_id]

    def adjust_metric(self, key: str, value: int, reason: str) -> None:
        self.metrics.append((key, value, reason))

    def recompute_availability(self, reason: str) -> None:
        return None

    def push_message(self, text: str, color: object = None) -> None:
        return None

    def record_timeline(self, *args: object, **kwargs: object) -> None:
        return None


def texts(lines: list[Line]) -> str:
    return "\n".join(line.text for line in lines)


class ConsoleTest(unittest.TestCase):
    def setUp(self) -> None:
        self.event = FakeEvent()
        self.game = FakeGame(self.event)
        self.console = self.game.console
        self.game.telemetry.refresh()

    # -- 基础 ---------------------------------------------------------
    def test_unknown_command(self) -> None:
        output = self.console.run("definitely-not-a-command")
        self.assertIn("command not found", texts(output))

    def test_help_and_man(self) -> None:
        self.assertIn("传感器", texts(self.console.run("help")))
        self.assertIn("tcpdump", texts(self.console.run("man tcpdump")))

    def test_sensors_and_files(self) -> None:
        self.assertIn("pcap", texts(self.console.run("sensors")))
        output = texts(self.console.run("files"))
        self.assertIn("/var/log/auth.log", output)

    # -- 取证 ---------------------------------------------------------
    def test_grep_records_evidence(self) -> None:
        output = self.console.run("grep -i invoice /var/log/mail.log")
        self.assertIn("invoice.docm", texts(output))
        self.assertTrue(self.game.telemetry.collected)

    def test_pipeline_tail(self) -> None:
        output = self.console.run("grep -i invoice /var/log/mail.log | tail -n 1")
        self.assertEqual(len([line for line in output if line.style == "out"]), 1)

    def test_grep_missing_file(self) -> None:
        output = self.console.run("grep x /var/log/nope.log")
        self.assertIn("No such file", texts(output))

    def test_grep_no_match(self) -> None:
        output = self.console.run("grep zzzz /var/log/mail.log")
        self.assertIn("没有匹配", texts(output))

    def test_tcpdump_and_payload(self) -> None:
        output = texts(self.console.run("tcpdump -nn port 443"))
        self.assertIn("198.51.100.23", output)
        payload = texts(self.console.run("tcpdump -A port 443"))
        self.assertIn("TLS", payload)

    def test_tshark_filter(self) -> None:
        output = texts(self.console.run("tshark -r capture.pcap -Y 'ip.addr == 198.51.100.23'"))
        self.assertIn("TCP", output)

    def test_dig(self) -> None:
        output = texts(self.console.run("dig paypa1-secure.example.com"))
        self.assertIn("198.51.100.23", output)
        unknown = texts(self.console.run("dig never.example.com"))
        self.assertIn("NXDOMAIN", unknown)

    def test_nmap(self) -> None:
        output = texts(self.console.run("nmap -sV -p 22,80,443 WEB-01"))
        self.assertIn("nginx", output)
        self.assertIn("443", output)

    def test_ps_and_osqueryi(self) -> None:
        self.assertIn("值班机", texts(self.console.run("ps aux")))
        self.assertIn("EDR", texts(self.console.run("osqueryi \"select * from processes where host='PC-01'\"")).upper())

    def test_red_and_why(self) -> None:
        red = texts(self.console.run("red"))
        self.assertIn("swaks", red)
        why = texts(self.console.run("why"))
        self.assertIn("为什么成功", why)
        self.assertIn("边界", why)

    def test_findings_after_mark(self) -> None:
        self.console.run("grep -i invoice /var/log/mail.log")
        output = texts(self.console.run("findings"))
        self.assertIn("能证明", output)
        self.assertIn("不能证明", output)

    # -- 控制点 -------------------------------------------------------
    def test_iptables_contains_event(self) -> None:
        start_ap = self.game.player.action_points
        output = texts(self.console.run("iptables -A INPUT -s 198.51.100.23 -j DROP"))
        self.assertIn("命中当前阶段", output)
        self.assertTrue(self.event.contained)
        self.assertEqual(self.game.player.action_points, start_ap - 1)

    def test_iptables_duplicate_is_free(self) -> None:
        self.console.run("iptables -A INPUT -s 198.51.100.23 -j DROP")
        ap = self.game.player.action_points
        output = texts(self.console.run("iptables -A INPUT -s 198.51.100.23 -j DROP"))
        self.assertIn("规则已存在", output)
        self.assertEqual(self.game.player.action_points, ap)

    def test_iptables_miss_explains_boundary(self) -> None:
        output = texts(self.console.run("iptables -A INPUT -s 203.0.113.99 -j DROP"))
        self.assertIn("没有命中", output)
        self.assertFalse(self.event.contained)
        self.assertIn("边界", output)

    def test_waf_only_hits_http(self) -> None:
        output = texts(self.console.run("waf block /upload.php"))
        self.assertIn("没有命中", output)
        self.assertFalse(self.event.contained)

    def test_edr_kill_requires_control(self) -> None:
        output = texts(self.console.run("edr kill PC-01"))
        self.assertIn("先隔离", output)
        self.assertFalse(self.event.eradicated)

    def test_edr_kill_after_contain(self) -> None:
        self.game.contain_event(self.event, "隔离设备", device_id="PC-01")
        output = texts(self.console.run("edr kill PC-01"))
        self.assertTrue(self.event.eradicated)
        self.assertIn("根因移除", output)

    def test_ad_revoke_matches_auth(self) -> None:
        self.event.stage_index = 1
        self.event.stage_turns = [1, 1]
        self.game.telemetry.refresh()
        output = texts(self.console.run("ad revoke li.na"))
        self.assertIn("命中当前阶段", output)
        self.assertTrue(self.event.contained)
        self.assertTrue(self.event.credentials_reset)

    def test_dns_sinkhole(self) -> None:
        output = texts(self.console.run("dns sinkhole paypa1-secure.example.com"))
        self.assertIn("命中当前阶段", output)
        self.assertTrue(self.event.contained)

    def test_advance_block_uses_next_stage(self) -> None:
        self.console.run("iptables -A INPUT -s 198.51.100.23 -j DROP")
        reason = self.console.advance_block(self.event)
        self.assertTrue(reason)
        self.assertIn("命中预演流量", reason)

    def test_advance_block_empty_without_rules(self) -> None:
        self.assertEqual(self.console.advance_block(self.event), "")

    def test_ap_insufficient(self) -> None:
        self.game.player.action_points = 0
        output = texts(self.console.run("iptables -A INPUT -s 198.51.100.23 -j DROP"))
        self.assertIn("AP 不足", output)
        self.assertFalse(self.event.contained)

    # -- 存档 ---------------------------------------------------------
    def test_state_roundtrip(self) -> None:
        self.console.run("iptables -A INPUT -s 198.51.100.23 -j DROP")
        state = self.console.to_state()
        other = Console(self.game)
        other.apply_state(state)
        self.assertEqual(len(other.rules), 1)
        self.assertEqual(other.rules[0].match["ip"], "198.51.100.23")


if __name__ == "__main__":
    unittest.main()
