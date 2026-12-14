# -*- coding: utf-8 -*-
"""真实攻防（Real Ops）整局集成测试：用真实 data/ops.json 驱动。

覆盖：真实事件证据、命令复原、防火墙命中、预判下一跳、存档、全阶段数据完整性。
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pygame  # noqa: E402

import settings  # noqa: E402
from game import Game  # noqa: E402
from models.security_event import SecurityEvent  # noqa: E402
from systems.telemetry import Telemetry, load_ops, validate_ops  # noqa: E402
from ui import draw_utils  # noqa: E402

SCREEN: pygame.Surface | None = None


def setUpModule() -> None:  # noqa: D103
    global SCREEN
    pygame.init()
    draw_utils.set_font_path(settings.find_chinese_font())
    SCREEN = pygame.display.set_mode(settings.SCREEN_SIZE)


def tearDownModule() -> None:  # noqa: D103
    pygame.quit()


class RealOpsBase(unittest.TestCase):
    def setUp(self) -> None:
        assert SCREEN is not None
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.game = Game(
            SCREEN,
            seed=2024,
            save_path=root / "savegame.json",
            history_path=root / "history.json",
        )
        self.game.new_game()
        self.game.telemetry.refresh()
        self.event = next(
            item for item in self.game.events.events if item.event_id == "EVT-PHISH-01"
        )

    def tearDown(self) -> None:
        self.temp.cleanup()

    def texts(self, lines: list[object]) -> str:
        return "\n".join(getattr(line, "text", str(line)) for line in lines)


class RealDataTest(RealOpsBase):
    def test_ops_covers_every_event_stage(self) -> None:
        ops = load_ops()
        counts: dict[str, int] = {}
        for item in self.game._event_payload["events"]:
            counts[str(item["type"])] = max(int(counts.get(str(item["type"]), 0)), len(item["stages"]))
        self.assertEqual(validate_ops(ops, counts), [])

    def test_every_stage_has_artifacts(self) -> None:
        for item in self.game._event_payload["events"]:
            event = SecurityEvent(item, spawn_turn=1)
            event.stage_index = len(item["stages"]) - 1
            for index in range(len(item["stages"])):
                rows = self.game.telemetry.preview_stage(event, index)
                self.assertTrue(rows, f"{event.event_id} 第 {index + 1} 阶段没有证据")

    def test_phishing_has_mail_dns_flow(self) -> None:
        kinds = {
            item.kind
            for item in self.game.telemetry.visible()
            if item.event_id == self.event.event_id
        }
        self.assertTrue({"mail", "dns", "flow"}.issubset(kinds))

    def test_sensors_explain_blind_spots(self) -> None:
        output = self.texts(self.game.console.run("sensors"))
        self.assertIn("TLS", output)
        self.assertIn("保留", output)


class RealCommandTest(RealOpsBase):
    def test_console_button_opens_terminal(self) -> None:
        button = self.game.console_button
        for kind in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP):
            self.game.handle_event(
                pygame.event.Event(kind, button=1, pos=button.rect.center)
            )
        self.assertTrue(self.game.console_screen.visible)

    def test_grep_real_dns_log(self) -> None:
        output = self.texts(self.game.console.run("grep paypa1 /var/log/dns.log"))
        self.assertIn("paypa1-secure.example.com", output)

    def test_dig_txt_record(self) -> None:
        output = self.texts(self.game.console.run("dig -t TXT paypa1-secure.example.com"))
        self.assertIn("v=spf1", output)
        missing = self.texts(self.game.console.run("dig paypa1-secure.example.com"))
        self.assertIn("只有 TXT 记录", missing)

    def test_tcpdump_stage0_smtp(self) -> None:
        output = self.texts(self.game.console.run("tcpdump -nn port 25"))
        self.assertIn("198.51.100.23", output)
        payload = self.texts(self.game.console.run("tcpdump -A port 25"))
        self.assertIn("MAIL FROM", payload)

    def test_red_command_is_substituted(self) -> None:
        output = self.texts(self.game.console.run("red"))
        self.assertIn("swaks", output)
        self.assertIn("li.na@example-corp.test", output)
        self.assertNotIn("${account}", output)

    def test_why_shows_evidence_and_boundary(self) -> None:
        output = self.texts(self.game.console.run("why"))
        self.assertIn("为什么成功", output)
        self.assertIn("结论边界", output)

    def test_firewall_contains_real_event(self) -> None:
        self.game.console.run("iptables -A INPUT -s 198.51.100.23 -j DROP")
        self.assertTrue(self.event.contained)
        self.assertIn("防火墙", self.event.containment_method)

    def test_port_rule_blocks_next_stage(self) -> None:
        before_ap = self.game.player.action_points
        self.game.console.run("iptables -A INPUT -s 198.51.100.23 -p tcp --dport 443 -j DROP")
        self.assertEqual(self.game.player.action_points, before_ap - 1)
        self.assertFalse(self.event.contained)
        reason = self.game.console.advance_block(self.event)
        self.assertIn("命中预演流量", reason)

    def test_waf_on_phishing_explains_boundary(self) -> None:
        output = self.texts(self.game.console.run("waf block /upload.php"))
        self.assertIn("没有命中", output)
        self.assertFalse(self.event.contained)

    def test_save_load_preserves_rules(self) -> None:
        self.game.console.run("iptables -A INPUT -s 198.51.100.23 -j DROP")
        self.assertTrue(self.game.save_game())
        self.game.console.rules.clear()
        self.assertTrue(self.game.load_game())
        self.assertEqual(len(self.game.console.rules), 1)
        self.assertEqual(self.game.console.rules[0].match["ip"], "198.51.100.23")


if __name__ == "__main__":
    unittest.main()
