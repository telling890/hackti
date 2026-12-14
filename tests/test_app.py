# -*- coding: utf-8 -*-
"""HACKTI 应用壳测试：合同、任务、结算。"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pygame  # noqa: E402

import settings  # noqa: E402
from hackti_app import text  # noqa: E402
from hackti_app.app import App  # noqa: E402
from hackti_app.progress import Progress  # noqa: E402

SCREEN: pygame.Surface | None = None


def setUpModule() -> None:  # noqa: D103
    global SCREEN
    pygame.init()
    text.set_font_path(settings.find_chinese_font())
    SCREEN = pygame.display.set_mode((1280, 720))


def tearDownModule() -> None:  # noqa: D103
    pygame.quit()


class AppTest(unittest.TestCase):
    def setUp(self) -> None:
        assert SCREEN is not None
        self.temp = tempfile.TemporaryDirectory()
        self.app = App(SCREEN)
        self.app.progress = Progress(Path(self.temp.name) / "progress.json")
        self.app._boot()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_boot_lists_contracts(self) -> None:
        joined = "\n".join(line.text for line in self.app.lines)
        self.assertIn("HACKTI", joined)
        self.assertIn("上传点", joined)
        self.assertIn("三跳横向", joined)
        self.assertEqual(self.app.state, "boot")

    def test_locked_mission_is_refused(self) -> None:
        self.app.submit("select 03")
        self.assertEqual(self.app.state, "boot")
        self.assertIn("还没解锁", "\n".join(line.text for line in self.app.lines))

    def test_select_mission_and_run(self) -> None:
        self.app.submit("select 02")
        self.assertEqual(self.app.state, "mission")
        self.assertIsNotNone(self.app.engine)
        self.app.submit("nmap -sV 203.0.113.10")
        joined = "\n".join(line.text for line in self.app.lines)
        self.assertIn("OpenSSH", joined)
        self.assertGreater(self.app.engine.world.detection, 0)

    def test_complete_mission_moves_to_debrief(self) -> None:
        self.app.submit("select 02")
        for command in (
            "nmap -sV 203.0.113.10",
            "hydra -l admin -P rockyou.txt ssh://203.0.113.10",
            "ssh admin@203.0.113.10",
            "cat /home/admin/flag.txt",
        ):
            self.app.submit(command)
        self.assertEqual(self.app.state, "debrief")
        self.assertEqual(self.app.last_outcome, "成功")
        self.assertIn(self.app.last_rank, ("S", "A", "B", "C"))
        self.assertEqual(self.app.progress.best("weak-ssh"), self.app.last_score)

    def test_detection_failure(self) -> None:
        self.app.submit("select 01")
        for _ in range(8):
            self.app.submit("nmap -sV 203.0.113.10")
        self.assertEqual(self.app.state, "debrief")
        self.assertEqual(self.app.last_outcome, "被蓝队封禁")

    def test_retry_from_debrief(self) -> None:
        self.app.submit("select 02")
        self.app.submit("cat /home/admin/flag.txt")  # 失败/未完成也没关系
        self.app._finish_mission()
        self.app.submit("retry")
        self.assertEqual(self.app.state, "mission")

    def test_draw_does_not_crash(self) -> None:
        self.app.draw()
        self.app.submit("select 01")
        self.app.submit("nmap -sV 203.0.113.10")
        self.app.draw()


if __name__ == "__main__":
    unittest.main()
