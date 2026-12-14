# -*- coding: utf-8 -*-
"""HACKTI 教学关测试。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hackti_app.tutorial import Tutorial  # noqa: E402


class TutorialTest(unittest.TestCase):
    def test_red_tutorial_complete(self) -> None:
        tutorial = Tutorial("red")
        for command in (
            "whoami",
            "nmap -sV 203.0.113.10",
            "hydra -l admin -P rockyou.txt ssh://203.0.113.10",
            "ssh admin@203.0.113.10",
            "cat /var/www/html/flag.txt",
            "cat /var/www/html/config.php",
            'mysql -h 10.0.1.30 -u dbadmin -p S3cretDb! -e "select * from secrets"',
            "exfil",
        ):
            tutorial.command(command)
        self.assertTrue(tutorial.completed)
        self.assertEqual(tutorial.world.captured_flags, {"web", "db"})

    def test_blue_tutorial_complete(self) -> None:
        tutorial = Tutorial("blue")
        self.assertGreater(len(tutorial.world.alerts), 0)
        self.assertTrue(tutorial.world.shell_uploaded)
        for command in (
            "whoami",
            "alerts",
            "iptables -A INPUT -s 203.0.113.77 -j DROP",
            "reset ssh",
            "patch upload",
            "edr kill shell",
            "trace",
        ):
            tutorial.command(command)
        self.assertTrue(tutorial.completed)

    def test_wrong_command_does_not_advance(self) -> None:
        tutorial = Tutorial("red")
        tutorial.command("ls")
        self.assertEqual(tutorial.step_index, 0)

    def test_hint_and_skip(self) -> None:
        tutorial = Tutorial("red")
        lines = tutorial.command("hint")
        self.assertTrue(any("提示" in line.text for line in lines))
        tutorial.command("skip")
        self.assertEqual(tutorial.step_index, 1)
        self.assertFalse(tutorial.completed)


if __name__ == "__main__":
    unittest.main()
