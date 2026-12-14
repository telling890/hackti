# -*- coding: utf-8 -*-
"""HACKTI 生涯记录测试。"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hackti_app.career import Career  # noqa: E402


class CareerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "career.json"
        self.career = Career(self.path)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_win_loss_and_streak(self) -> None:
        self.assertEqual(self.career.record(True), 30)
        self.assertEqual(self.career.record(True), 30)
        self.assertEqual(self.career.streak, 2)
        self.assertEqual(self.career.record(False), -15)
        self.assertEqual(self.career.streak, 0)
        self.assertEqual(self.career.wins, 2)
        self.assertEqual(self.career.losses, 1)

    def test_hard_bonus(self) -> None:
        self.assertEqual(self.career.record(True, "hard"), 40)
        self.assertEqual(self.career.record(True, "easy"), 25)

    def test_rank_and_reload(self) -> None:
        for _ in range(9):
            self.career.record(True)
        self.assertIn("OPERATOR", self.career.rank)
        other = Career(self.path)
        self.assertEqual(other.points, self.career.points)
        self.assertEqual(other.wins, 9)

    def test_floor_at_zero(self) -> None:
        self.career.record(False)
        self.assertEqual(self.career.points, 0)


if __name__ == "__main__":
    unittest.main()
