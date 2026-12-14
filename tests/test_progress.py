# -*- coding: utf-8 -*-
"""HACKTI 进度与解锁测试。"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hackti_app.progress import Progress  # noqa: E402
from sim.world import load_missions  # noqa: E402


class ProgressTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "progress.json"
        self.progress = Progress(self.path)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_first_missions_unlocked(self) -> None:
        missions = {item["id"]: item for item in load_missions()}
        self.assertTrue(self.progress.is_unlocked(missions["upload"]))
        self.assertTrue(self.progress.is_unlocked(missions["weak-ssh"]))
        self.assertFalse(self.progress.is_unlocked(missions["pivot"]))

    def test_complete_unlocks_pivot(self) -> None:
        missions = {item["id"]: item for item in load_missions()}
        self.progress.record_complete("upload", 80)
        self.assertTrue(self.progress.is_completed("weak-ssh") is False)
        self.assertTrue(self.progress.is_unlocked(missions["pivot"]))

    def test_best_score_and_reload(self) -> None:
        self.progress.record_complete("upload", 70)
        self.progress.record_complete("upload", 60)
        self.assertEqual(self.progress.best("upload"), 70)
        other = Progress(self.path)
        self.assertEqual(other.best("upload"), 70)
        self.assertEqual(other.attempts["upload"], 2)

    def test_status_text(self) -> None:
        missions = load_missions()
        status = self.progress.status_text(missions[2], missions)
        self.assertIn("LOCKED", status)
        self.progress.record_complete("weak-ssh", 90)
        self.assertIn("OPEN", self.progress.status_text(missions[2], missions))


if __name__ == "__main__":
    unittest.main()
