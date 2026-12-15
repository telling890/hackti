# -*- coding: utf-8 -*-
"""HACKTI 对抗应用壳测试：选边、终端、结算。"""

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
from hackti_app.career import Career  # noqa: E402

pygame.init()
text.set_font_path(settings.find_chinese_font())
SCREEN = pygame.display.set_mode((1280, 720))


class AppTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.app = App(SCREEN)
        self.app.career = Career(Path(self.temp.name) / "career.json")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_boot_shows_duel(self) -> None:
        joined = "\n".join(line.text for line in self.app.lines)
        self.assertIn("HACKTI // DUEL", joined)
        self.assertIn("RED", joined)
        self.assertIn("BLUE", joined)
        self.assertEqual(self.app.state, "boot")

    def test_keyboard_input_events(self) -> None:
        self.app.handle_event(
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_r, mod=0, unicode="")
        )
        self.app._flush_pending_text(force=True)
        self.app.handle_event(pygame.event.Event(pygame.TEXTINPUT, text="ed"))
        self.app.handle_event(
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN, mod=0, unicode="\r")
        )
        self.assertEqual(self.app.state, "duel")

    def test_choose_red_and_scan(self) -> None:
        self.app.submit("red")
        self.assertEqual(self.app.state, "duel")
        self.assertEqual(self.app.duel.side, "red")
        self.app.submit("nmap -sV 203.0.113.10")
        joined = "\n".join(line.text for line in self.app.lines)
        self.assertIn("OpenSSH", joined)
        self.assertGreater(self.app.duel.world.detection, 0)

    def test_red_can_win_match(self) -> None:
        self.app.submit("red")
        for command in (
            "whoami",
            "nmap -sV 203.0.113.10",
            "proxy rotate",
            "hydra -l admin -P rockyou.txt ssh://203.0.113.10",
            "ssh admin@203.0.113.10",
            "cat /var/www/html/flag.txt",
            "cat /var/www/html/config.php",
            'mysql -h 10.0.1.30 -u dbadmin -p S3cretDb! -e "select * from secrets"',
            "nmap -sS 203.0.113.10",
            "nmap -sS 203.0.113.10",
            "exfil",
        ):
            if self.app.state != "duel":
                break
            self.app.submit(command)
        self.assertEqual(self.app.state, "end")
        self.assertEqual(self.app.duel.winner, "red")

    def test_blue_can_reset_ssh(self) -> None:
        self.app.submit("blue")
        self.app.submit("reset ssh")
        self.assertEqual(self.app.state, "duel")
        self.assertIn("口令已强制重置", "\n".join(line.text for line in self.app.lines))

    def test_red_tutorial(self) -> None:
        self.app.submit("tutorial red")
        self.assertEqual(self.app.state, "tutorial")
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
            self.app.submit(command)
        self.assertEqual(self.app.state, "tutorial_end")
        self.assertTrue(self.app.lesson.completed)

    def test_blue_tutorial(self) -> None:
        self.app.submit("tutorial blue")
        self.assertEqual(self.app.state, "tutorial")
        for command in (
            "whoami",
            "alerts",
            "iptables -A INPUT -s 203.0.113.77 -j DROP",
            "reset ssh",
            "patch upload",
            "edr kill shell",
            "trace",
        ):
            self.app.submit(command)
        self.assertEqual(self.app.state, "tutorial_end")

    def test_guide_pages(self) -> None:
        self.app.submit("guide")
        self.assertEqual(self.app.state, "guide")
        self.assertIn("先读我", "\n".join(line.text for line in self.app.lines))
        self.app.submit("next")
        self.assertEqual(self.app.guide_page, 1)
        self.app.submit("guide 4")
        self.assertEqual(self.app.guide_page, 3)
        self.app.submit("abort")
        self.assertEqual(self.app.state, "boot")

    def test_abort_back_to_boot(self) -> None:
        self.app.submit("red")
        self.app.submit("abort")
        self.assertEqual(self.app.state, "boot")

    def test_rematch_from_end(self) -> None:
        self.app.submit("red")
        self.app.duel.winner = "red"
        self.app._finish()
        self.app.submit("rematch")
        self.assertEqual(self.app.state, "duel")
        self.assertEqual(self.app.duel.winner, "")

    def test_draw_does_not_crash(self) -> None:
        self.app.draw()
        self.app.submit("blue")
        self.app.submit("alerts")
        self.app.draw()


if __name__ == "__main__":
    unittest.main()
