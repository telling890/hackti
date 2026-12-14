# -*- coding: utf-8 -*-
"""HACKTI 对抗核心测试。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hackti_app.duel import Duel  # noqa: E402
from sim.engine import WEAK_PASSWORDS  # noqa: E402


class DuelTest(unittest.TestCase):
    def test_two_flags(self) -> None:
        duel = Duel("red")
        self.assertEqual(duel.world.flags_total, 2)
        self.assertEqual(duel.world.flags_count, 0)

    def test_difficulty_resources(self) -> None:
        easy = Duel("red", "easy")
        self.assertEqual(easy.max_rounds, 16)
        self.assertEqual(easy.world.proxy_charges, 3)
        self.assertEqual(easy.world.egress_charges, 0)
        hard = Duel("blue", "hard")
        self.assertEqual(hard.max_rounds, 12)
        self.assertEqual(hard.world.egress_charges, 2)

    def test_red_win(self) -> None:
        duel = Duel("red")
        for command in (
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
            if duel.winner:
                break
            duel.command(command)
        self.assertEqual(duel.winner, "red")
        self.assertEqual(duel.world.flags_count, 2)

    def test_blue_can_survive(self) -> None:
        duel = Duel("blue")
        duel.command("alerts")
        duel.command("reset ssh")
        duel.command("patch upload")
        duel.command("iptables -A INPUT -s 203.0.113.77 -j DROP")
        for _ in range(20):
            if duel.winner:
                break
            duel.command("trace")
        self.assertEqual(duel.winner, "blue")
        self.assertEqual(duel.world.flags_count, 0)

    def test_proxy_clears_firewall(self) -> None:
        duel = Duel("red")
        duel.world.firewall.append({"ip": duel.world.attacker_ip, "tick": 1})
        duel.command("proxy rotate")
        self.assertFalse(duel.world.firewall_blocks(duel.world.attacker_ip))

    def test_password_reset_blocks_hydra(self) -> None:
        duel = Duel("blue")
        duel.command("reset ssh")
        password = duel.world.hosts["WEB-01"].users["admin"]["password"]
        self.assertNotIn(password, WEAK_PASSWORDS)

    def test_detection_can_end_match(self) -> None:
        duel = Duel("red")
        duel.world.alerts = [object()] * 6
        duel.world.detection_bonus = 0
        duel._check()
        self.assertEqual(duel.winner, "blue")


if __name__ == "__main__":
    unittest.main()
