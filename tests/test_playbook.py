# -*- coding: utf-8 -*-
"""真实防御手段（Defense Playbook）回归测试。

覆盖三层：
    1. 客观前置：没调查 / AP 不够 / 没来源 IP / 没账号 / 没控制过 —— 应当直接拒绝；
    2. 判断类前置：类型或层次不匹配 —— 允许执行，但“没有效果”，资源照扣（真实运维成本）；
    3. 成功路径：威胁狩猎、沙箱、EDR 终止、WAF、IOC 封禁、MFA 吊销的状态变化。

运行方式（在 hackti 目录下）：
    py -3.10 -m pytest tests -q
"""

from __future__ import annotations

import copy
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
from systems.playbook import TECHNIQUES  # noqa: E402
from ui import draw_utils  # noqa: E402

SCREEN: pygame.Surface | None = None


def setUpModule() -> None:  # noqa: D103
    global SCREEN
    pygame.init()
    draw_utils.set_font_path(settings.find_chinese_font())
    SCREEN = pygame.display.set_mode(settings.SCREEN_SIZE)


def tearDownModule() -> None:  # noqa: D103
    pygame.quit()


class PlaybookTestBase(unittest.TestCase):
    """建一局标准难度、固定种子的游戏，供两条测试类复用。"""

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

    def tearDown(self) -> None:
        self.temp.cleanup()

    # ------------------------------------------------------------------
    def raw_event(self, event_id: str) -> dict:
        for item in self.game._event_payload["events"]:
            if item.get("id") == event_id:
                return copy.deepcopy(item)
        raise AssertionError(f"data/events.json 里找不到 {event_id}")

    def make_event(self, event_id: str, **overrides) -> SecurityEvent:
        config = self.raw_event(event_id)
        for key, value in overrides.items():
            if value is None:
                config.pop(key, None)
            else:
                config[key] = value
        event = SecurityEvent(config, spawn_turn=1)
        event.campaign_id = str(config.get("campaign_id", ""))
        self.game.events.events.append(event)
        return event

    def real_alert(self):
        """当前局里第一条“真实威胁”告警。"""
        for alert in self.game.events.alerts:
            if not getattr(alert, "false_positive", False) and self.game.event_for_alert(alert):
                return alert
        raise AssertionError("开局没有可用的真实告警")

    def ready_event(self, event_id: str = "EVT-PHISH-01") -> SecurityEvent:
        """取出一个已经“调查过”的事件，并把它挂到当前选中的告警上。"""
        alert = self.real_alert()
        event = self.game.event_for_alert(alert)
        assert event is not None
        if event.event_id != event_id:
            event = self.make_event(event_id)
            alert.event_id = event.event_id
        event.investigations = max(1, event.investigations)
        alert.mark_investigated("真实威胁")
        self.game.select_alert(alert)
        return event


class ObjectiveGateTest(PlaybookTestBase):
    """客观前置：没资格动手时，直接拒绝且不扣资源。"""

    def test_requires_investigation(self) -> None:
        alert = self.real_alert()
        event = self.game.event_for_alert(alert)
        assert event is not None
        self.game.select_alert(alert)
        ok, reason = self.game.use_technique("siem_hunt")
        self.assertFalse(ok)
        self.assertIn("先调查", reason)
        self.assertEqual(self.game.player.action_points, settings.ACTION_POINTS_PER_TURN)

    def test_requires_action_points(self) -> None:
        event = self.ready_event()
        self.game.player.action_points = 0
        enabled, reason = self.game.playbook.check(self.game, event, self.game.playbook.get("siem_hunt"))
        self.assertFalse(enabled)
        self.assertIn("AP 不足", reason)

    def test_requires_funds(self) -> None:
        event = self.ready_event()
        self.game.player.funds = 5
        enabled, reason = self.game.playbook.check(self.game, event, self.game.playbook.get("waf_rule"))
        self.assertFalse(enabled)
        self.assertIn("资金不足", reason)

    def test_block_ioc_needs_source_ip(self) -> None:
        event = self.make_event("EVT-PHISH-01", source_ip=None)
        event.investigations = 1
        enabled, reason = self.game.playbook.check(self.game, event, self.game.playbook.get("block_ioc"))
        self.assertFalse(enabled)
        self.assertIn("来源 IP", reason)

    def test_mfa_needs_account(self) -> None:
        event = self.make_event("EVT-LOGIN-02", account=None)
        event.investigations = 1
        enabled, reason = self.game.playbook.check(self.game, event, self.game.playbook.get("mfa_lock"))
        self.assertFalse(enabled)
        self.assertIn("账号", reason)

    def test_edr_needs_containment(self) -> None:
        event = self.ready_event()
        enabled, reason = self.game.playbook.check(self.game, event, self.game.playbook.get("edr_kill"))
        self.assertFalse(enabled)
        self.assertIn("先隔离", reason)

    def test_eradicated_event_rejected(self) -> None:
        event = self.ready_event()
        event.eradicated = True
        enabled, reason = self.game.playbook.check(self.game, event, self.game.playbook.get("siem_hunt"))
        self.assertFalse(enabled)
        self.assertIn("已经清除", reason)


class TechniqueEffectTest(PlaybookTestBase):
    """判断类前置与成功路径：效果是否真的落到事件上。"""

    def test_siem_hunt_reveals_clue_without_campaign(self) -> None:
        event = self.make_event("EVT-PHISH-01", campaign_id="")
        event.investigations = 1
        tech = self.game.playbook.get("siem_hunt")
        ok, message = self.game.playbook.execute(self.game, event, tech)
        self.assertTrue(ok)
        self.assertGreaterEqual(event.revealed_clues, 1)
        self.assertIn("痕迹", message)

    def test_siem_hunt_finds_same_campaign_peers(self) -> None:
        event = self.make_event("EVT-PHISH-01", campaign_id="CAM-NIGHTJACK")
        peer = self.make_event("EVT-LOGIN-02", campaign_id="CAM-NIGHTJACK")
        event.investigations = 1
        tech = self.game.playbook.get("siem_hunt")
        ok, message = self.game.playbook.execute(self.game, event, tech)
        self.assertTrue(ok)
        self.assertGreaterEqual(peer.revealed_clues, 1)
        self.assertIn("同源", message)

    def test_sandbox_wrong_type_costs_but_noops(self) -> None:
        event = self.ready_event("EVT-RANSOM-03")
        before = event.revealed_clues
        ap_before = self.game.player.action_points
        funds_before = self.game.player.funds
        ok, message = self.game.use_technique("sandbox")
        self.assertFalse(ok)
        self.assertIn("沙箱", message)
        self.assertEqual(event.revealed_clues, before)
        self.assertEqual(self.game.player.action_points, ap_before - 1)
        self.assertEqual(self.game.player.funds, funds_before - 30)

    def test_waf_wrong_type_costs_but_noops(self) -> None:
        event = self.ready_event("EVT-PHISH-01")
        ap_before = self.game.player.action_points
        ok, message = self.game.use_technique("waf_rule")
        self.assertFalse(ok)
        self.assertIn("WAF", message)
        self.assertFalse(event.contained)
        self.assertEqual(self.game.player.action_points, ap_before - 1)

    def test_edr_kills_after_containment(self) -> None:
        event = self.ready_event("EVT-PHISH-01")
        device_id = event.active_device_id
        self.game.contain_event(event, "隔离设备", device_id=device_id)
        ok, message = self.game.use_technique("edr_kill")
        self.assertTrue(ok, message)
        self.assertTrue(event.eradicated)
        self.assertIn("根因", message)

    def test_edr_rejects_network_appliance(self) -> None:
        event = self.ready_event("EVT-LOGIN-02")
        self.assertEqual(event.active_device_id, "GW-01")
        self.game.contain_event(event, "封禁来源", device_id="GW-01")
        ok, message = self.game.use_technique("edr_kill")
        self.assertFalse(ok)
        self.assertIn("EDR", message)
        self.assertFalse(event.eradicated)

    def test_waf_contains_and_delays_advance(self) -> None:
        event = self.ready_event("EVT-WEB-04")
        self.game.turn = 5
        ok, message = self.game.use_technique("waf_rule")
        self.assertTrue(ok, message)
        self.assertTrue(event.contained)
        self.assertEqual(event.last_advance_turn, 5)
        self.assertIn("推迟", message)

    def test_block_ioc_sets_source_blocked(self) -> None:
        event = self.ready_event("EVT-PHISH-01")
        ok, message = self.game.use_technique("block_ioc")
        self.assertTrue(ok, message)
        self.assertTrue(event.source_blocked)
        self.assertTrue(event.contained)

    def test_mfa_sets_credentials_reset(self) -> None:
        event = self.ready_event("EVT-LOGIN-02")
        event.active_device_id  # 触发属性访问，确保阶段数据完整
        ok, message = self.game.use_technique("mfa_lock")
        self.assertTrue(ok, message)
        self.assertTrue(event.credentials_reset)
        self.assertTrue(event.contained)
        self.assertIn("会话", message)


class TechniqueViewTest(PlaybookTestBase):
    """技术台列表：界面需要的数据结构。"""

    def test_list_has_six_controls(self) -> None:
        rows = self.game.available_techniques()
        self.assertEqual(len(rows), 6)
        self.assertEqual([row["id"] for row in rows], [tech.id for tech in TECHNIQUES])
        for row in rows:
            self.assertIn("enabled", row)
            self.assertIn("reason", row)
            self.assertIn("requirement", row)

    def test_uninvestigated_event_disables_all(self) -> None:
        alert = self.real_alert()
        self.game.select_alert(alert)
        rows = self.game.available_techniques()
        self.assertTrue(all(not row["enabled"] for row in rows))
        self.assertTrue(all("先调查" in row["reason"] for row in rows))

    def test_enabled_after_investigation(self) -> None:
        self.ready_event("EVT-PHISH-01")
        rows = {row["id"]: row for row in self.game.available_techniques()}
        self.assertTrue(rows["siem_hunt"]["enabled"])
        self.assertTrue(rows["block_ioc"]["enabled"])
        self.assertFalse(rows["edr_kill"]["enabled"])  # 还没控制


class PlaybookScreenSmokeTest(PlaybookTestBase):
    """技术台浮层：能开、能画、数字键能执行、T / Esc 能关。"""

    @staticmethod
    def _key(code: int) -> pygame.event.Event:
        return pygame.event.Event(pygame.KEYDOWN, key=code, mod=0, unicode="")

    def test_open_draw_execute_and_close(self) -> None:
        self.ready_event("EVT-PHISH-01")
        screen = self.game.playbook_screen
        screen.open()
        self.game.draw()  # 整屏绘制，覆盖浮层布局
        ap_before = self.game.player.action_points
        screen.handle_event(self._key(pygame.K_1), self.game)  # 1 = 威胁狩猎
        self.assertEqual(self.game.player.action_points, ap_before - 1)
        self.assertIsNotNone(screen.active_feedback())
        self.game.draw()
        screen.handle_event(self._key(pygame.K_t), self.game)
        self.assertFalse(screen.visible)

    def test_escape_closes(self) -> None:
        screen = self.game.playbook_screen
        screen.open()
        screen.handle_event(self._key(pygame.K_ESCAPE), self.game)
        self.assertFalse(screen.visible)


if __name__ == "__main__":
    unittest.main()


