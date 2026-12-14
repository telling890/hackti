# -*- coding: utf-8 -*-
"""HACKTI 世界与命令引擎测试。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sim.engine import RangeEngine  # noqa: E402
from sim.world import load_missions  # noqa: E402


def text(lines: list) -> str:
    return "\n".join(getattr(line, "text", str(line)) for line in lines)


class EngineBase(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = RangeEngine.load()
        self.world = self.engine.world

    def run_cmd(self, command: str) -> str:
        return text(self.engine.run(command))

    def enter_web(self) -> None:
        self.run_cmd("hydra -l admin -P rockyou.txt ssh://203.0.113.10")
        self.run_cmd("ssh admin@203.0.113.10")


class MissionTest(EngineBase):
    def test_three_missions(self) -> None:
        missions = load_missions()
        self.assertEqual([item["id"] for item in missions], ["upload", "weak-ssh", "pivot"])

    def test_missions_list_and_switch(self) -> None:
        output = self.run_cmd("missions")
        self.assertIn("上传点", output)
        self.assertIn("弱口令", output)
        self.assertIn("三跳横向", output)
        self.engine.run("mission weak-ssh")
        self.assertEqual(self.engine.world.range_id, "weak-ssh")

    def test_objectives_and_hint(self) -> None:
        mission = load_missions()[0]
        self.assertTrue(any("flag" in item for item in mission["objectives"]))
        self.assertIn("nmap", mission["hint"])


class RedChainTest(EngineBase):
    def test_stealth_scan_is_quiet(self) -> None:
        self.run_cmd("nmap -sS 203.0.113.10")
        self.assertFalse(any(item.kind == "scan" for item in self.world.alerts))

    def test_nmap_finds_services(self) -> None:
        output = self.run_cmd("nmap -sV 203.0.113.10")
        self.assertIn("OpenSSH", output)
        self.assertIn("nginx", output)

    def test_scan_raises_alert_and_detection(self) -> None:
        self.run_cmd("nmap -sV 203.0.113.10")
        self.assertEqual(self.world.alerts[0].kind, "scan")
        self.assertGreater(self.world.detection, 0)

    def test_gobuster_finds_upload(self) -> None:
        self.assertIn("/upload.php", self.run_cmd("gobuster dir -u http://203.0.113.10 -w common.txt"))

    def test_hydra_and_ssh(self) -> None:
        output = self.run_cmd("hydra -l admin -P rockyou.txt ssh://203.0.113.10")
        self.assertIn("Summer2026!", output)
        self.enter_web()
        self.assertEqual(self.world.shell_host, "WEB-01")
        self.assertIn("admin@WEB-01", self.engine.prompt)

    def test_upload_and_webshell(self) -> None:
        self.enter_web()
        self.run_cmd('curl -F file=@shell.php http://203.0.113.10/upload.php')
        self.assertTrue(self.world.shell_uploaded)
        output = self.run_cmd('curl "http://203.0.113.10/uploads/shell.php?cmd=id"')
        self.assertIn("www-data", output)

    def test_config_and_database(self) -> None:
        self.enter_web()
        self.assertIn("db_pass", self.run_cmd("cat /var/www/html/config.php"))
        self.assertEqual(self.world.known_db_creds, ("dbadmin", "S3cretDb!"))
        output = self.run_cmd('mysql -h 10.0.1.30 -u dbadmin -p S3cretDb! -e "select * from secrets"')
        self.assertIn("FLAG{", output)
        self.assertIn("db", self.world.captured_flags)
        self.assertFalse(self.world.flag_read)
        self.run_cmd("cat /var/www/html/flag.txt")
        self.assertIn("web", self.world.captured_flags)
        self.assertTrue(self.world.flag_read)

    def test_mysql_from_attacker_fails(self) -> None:
        output = self.run_cmd('mysql -h 10.0.1.30 -u dbadmin -p S3cretDb! -e "select * from secrets"')
        self.assertIn("2003", output)
        self.assertFalse(self.world.flag_read)

    def test_weak_ssh_mission(self) -> None:
        engine = RangeEngine.load("weak-ssh")
        engine.run("nmap -sV 203.0.113.10")
        engine.run("hydra -l admin -P rockyou.txt ssh://203.0.113.10")
        engine.run("ssh admin@203.0.113.10")
        output = text(engine.run("cat /home/admin/flag.txt"))
        self.assertIn("FLAG{weak-ssh", output)
        self.assertTrue(engine.world.flag_read)

    def test_pivot_mission(self) -> None:
        engine = RangeEngine.load("pivot")
        engine.run("nmap -sV 192.0.2.101")
        engine.run("hydra -l wang -P rockyou.txt ssh://192.0.2.101")
        engine.run("ssh wang@192.0.2.101")
        blocked = text(engine.run('mysql -h 10.0.1.30 -u dbadmin -p S3cretDb! -e "select * from secrets"'))
        self.assertIn("No route", blocked)
        engine.run("nmap -sV 10.0.1.20")
        engine.run("hydra -l admin -P rockyou.txt ssh://10.0.1.20")
        engine.run("ssh admin@10.0.1.20")
        engine.run("cat /var/www/html/config.php")
        output = text(engine.run('mysql -h 10.0.1.30 -u dbadmin -p S3cretDb! -e "select * from secrets"'))
        self.assertIn("FLAG{pivot", output)

    def test_exfil_requires_both_flags(self) -> None:
        self.enter_web()
        self.run_cmd("cat /var/www/html/config.php")
        output = self.run_cmd("exfil")
        self.assertIn("还差 flag", output)
        self.assertFalse(self.world.exfiltrated)

    def test_egress_blocks_exfil(self) -> None:
        self.enter_web()
        self.run_cmd("cat /var/www/html/flag.txt")
        self.run_cmd("cat /var/www/html/config.php")
        self.run_cmd('mysql -h 10.0.1.30 -u dbadmin -p S3cretDb! -e "select * from secrets"')
        self.run_cmd("persona blue")
        self.run_cmd("egress block")
        self.run_cmd("persona red")
        self.assertIn("封锁", self.run_cmd("exfil"))
        self.assertFalse(self.world.exfiltrated)

    def test_honeypot_adds_trace(self) -> None:
        self.run_cmd("persona blue")
        self.run_cmd("honeypot")
        self.run_cmd("persona red")
        self.run_cmd("nmap -sS 203.0.113.10")
        self.assertGreaterEqual(self.world.blue_trace, 15)


class DefenseTest(EngineBase):
    def test_waf_blocks_upload(self) -> None:
        self.enter_web()
        self.run_cmd("persona blue")
        self.run_cmd("waf block /upload.php")
        self.run_cmd("persona red")
        self.assertIn("403", self.run_cmd('curl -F file=@shell.php http://203.0.113.10/upload.php'))
        self.assertFalse(self.world.shell_uploaded)

    def test_firewall_blocks_scan(self) -> None:
        self.run_cmd("persona blue")
        self.run_cmd("iptables -A INPUT -s 203.0.113.77 -j DROP")
        self.run_cmd("persona red")
        self.assertIn("ignored states", self.run_cmd("nmap -sV 203.0.113.10"))

    def test_edr_kills_shell(self) -> None:
        self.enter_web()
        self.run_cmd('curl -F file=@shell.php http://203.0.113.10/upload.php')
        self.run_cmd("persona blue")
        self.run_cmd("edr kill shell")
        self.run_cmd("persona red")
        self.assertIn("404", self.run_cmd('curl "http://203.0.113.10/uploads/shell.php?cmd=id"'))

    def test_persona_guards(self) -> None:
        self.assertIn("persona blue", self.run_cmd("iptables -A INPUT -s 203.0.113.77 -j DROP"))
        self.run_cmd("persona blue")
        self.assertIn("persona red", self.run_cmd("nmap -sV 203.0.113.10"))


class FlowTest(EngineBase):
    def test_exit_returns_to_attacker(self) -> None:
        self.enter_web()
        self.engine.run("exit")
        self.assertEqual(self.world.shell_host, "ATK")

    def test_detection_fails_mission(self) -> None:
        for _ in range(6):
            self.engine.run("nmap -sV 203.0.113.10")
        self.assertGreaterEqual(self.world.detection, 100)
        self.assertIn("蓝队", self.run_cmd("nmap -sV 203.0.113.10"))

    def test_trace_and_debrief(self) -> None:
        self.run_cmd("nmap -sV 203.0.113.10")
        self.assertIn("netflow", self.run_cmd("trace"))
        debrief = self.run_cmd("debrief")
        self.assertIn("ATT&CK", debrief)
        self.assertIn("T1595", debrief)

    def test_no_real_network_calls(self) -> None:
        for path in (ROOT / "sim").glob("*.py"):
            source = path.read_text(encoding="utf-8")
            self.assertNotIn("import socket", source)
            self.assertNotIn("requests.", source)


if __name__ == "__main__":
    unittest.main()
