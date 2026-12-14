# -*- coding: utf-8 -*-
"""红蓝靶场（Cyber Range）测试：世界模型、攻击链、防守动作与传感器。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sim.engine import RangeEngine  # noqa: E402
from sim.world import build_world  # noqa: E402


def text(lines: list) -> str:
    return "\n".join(getattr(line, "text", str(line)) for line in lines)


class RangeBase(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = RangeEngine.load()
        self.world = self.engine.world

    def run_cmd(self, command: str) -> str:
        return text(self.engine.run(command))

    def enter_web(self) -> None:
        self.run_cmd("hydra -l admin -P rockyou.txt ssh://203.0.113.10")
        self.run_cmd("ssh admin@203.0.113.10")

    def upload(self) -> None:
        self.run_cmd('curl -F file=@shell.php http://203.0.113.10/upload.php')


class WorldTest(RangeBase):
    def test_missions_and_switching(self) -> None:
        output = self.run_cmd("missions")
        self.assertIn("上传点", output)
        self.assertIn("弱口令", output)
        self.assertIn("三跳横向", output)
        switched = self.engine.run("mission weak-ssh")
        self.assertTrue(any("弱口令" in line.text for line in switched))
        self.assertEqual(self.engine.world.range_id, "weak-ssh")

    def test_scenario_has_two_hosts(self) -> None:
        self.assertEqual(len(self.world.hosts), 2)
        self.assertIn("WEB-01", self.world.hosts)
        self.assertIn("DB-01", self.world.hosts)

    def test_db_only_reachable_from_web(self) -> None:
        self.assertTrue(self.world.can_reach("WEB-01", "DB-01"))
        self.assertFalse(self.world.can_reach("ATK", "DB-01"))

    def test_web_is_exposed(self) -> None:
        self.assertTrue(self.world.can_reach("ATK", "WEB-01"))

    def test_no_real_network_calls(self) -> None:
        for path in (ROOT / "sim").glob("*.py"):
            source = path.read_text(encoding="utf-8")
            self.assertNotIn("import socket", source, path.name)
            self.assertNotIn("requests.get(", source, path.name)


class RedChainTest(RangeBase):
    def test_weak_ssh_mission_reads_file_flag(self) -> None:
        engine = RangeEngine.load("weak-ssh")
        engine.run("nmap -sV 203.0.113.10")
        engine.run("hydra -l admin -P rockyou.txt ssh://203.0.113.10")
        engine.run("ssh admin@203.0.113.10")
        output = text(engine.run("cat /home/admin/flag.txt"))
        self.assertIn("FLAG{weak-ssh", output)
        self.assertTrue(engine.world.flag_read)

    def test_pivot_mission_requires_three_hosts(self) -> None:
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

    def test_nmap_finds_ssh_and_http(self) -> None:
        output = self.run_cmd("nmap -sV 203.0.113.10")
        self.assertIn("22", output)
        self.assertIn("OpenSSH", output)
        self.assertIn("80", output)
        self.assertIn("nginx", output)

    def test_nmap_triggers_scan_alert(self) -> None:
        self.run_cmd("nmap -sV 203.0.113.10")
        self.assertEqual(self.world.alerts[0].kind, "scan")

    def test_gobuster_finds_upload(self) -> None:
        output = self.run_cmd("gobuster dir -u http://203.0.113.10 -w common.txt")
        self.assertIn("/upload.php", output)

    def test_hydra_finds_weak_password(self) -> None:
        output = self.run_cmd("hydra -l admin -P rockyou.txt ssh://203.0.113.10")
        self.assertIn("Summer2026!", output)
        self.assertIn(("WEB-01", "admin"), self.world.known_creds)

    def test_ssh_switches_shell(self) -> None:
        self.enter_web()
        self.assertEqual(self.world.shell_host, "WEB-01")
        self.assertEqual(self.world.shell_user, "admin")
        self.assertIn("admin@WEB-01", self.engine.prompt)

    def test_upload_then_webshell_exec(self) -> None:
        self.enter_web()
        self.upload()
        self.assertTrue(self.world.shell_uploaded)
        output = self.run_cmd('curl "http://203.0.113.10/uploads/shell.php?cmd=id"')
        self.assertIn("www-data", output)
        self.assertTrue(any("sh -c id" in item["cmdline"] for item in self.world.processes))

    def test_upload_triggers_alerts(self) -> None:
        self.enter_web()
        self.upload()
        self.run_cmd('curl "http://203.0.113.10/uploads/shell.php?cmd=id"')
        kinds = {item.kind for item in self.world.alerts}
        self.assertIn("upload", kinds)
        self.assertIn("webshell", kinds)

    def test_config_leaks_db_password(self) -> None:
        self.enter_web()
        output = self.run_cmd("cat /var/www/html/config.php")
        self.assertIn("db_pass", output)
        self.assertEqual(self.world.known_db_creds, ("dbadmin", "S3cretDb!"))

    def test_mysql_from_attacker_fails(self) -> None:
        output = self.run_cmd('mysql -h 10.0.1.30 -u dbadmin -p S3cretDb! -e "select * from secrets"')
        self.assertIn("2003", output)
        self.assertFalse(self.world.flag_read)

    def test_full_chain_gets_flag(self) -> None:
        self.enter_web()
        self.upload()
        self.run_cmd("cat /var/www/html/config.php")
        output = self.run_cmd('mysql -h 10.0.1.30 -u dbadmin -p S3cretDb! -e "select * from secrets"')
        self.assertIn("FLAG{", output)
        self.assertTrue(self.world.flag_read)

    def test_shell_context_prompt_changes(self) -> None:
        start = self.engine.prompt
        self.enter_web()
        self.assertNotEqual(start, self.engine.prompt)

    def test_trace_shows_sensor_view(self) -> None:
        self.run_cmd("nmap -sV 203.0.113.10")
        output = self.run_cmd("trace")
        self.assertIn("netflow", output)
        self.assertIn("端口扫描", output)

    def test_debrief_has_mitre_and_lessons(self) -> None:
        self.enter_web()
        self.upload()
        output = self.run_cmd("debrief")
        self.assertIn("ATT&CK", output)
        self.assertIn("T1595", output)
        self.assertIn("WAF", output)


class DefenseTest(RangeBase):
    def test_waf_blocks_upload(self) -> None:
        self.enter_web()
        self.run_cmd("persona blue")
        self.run_cmd("waf block /upload.php")
        self.run_cmd("persona red")
        output = self.run_cmd('curl -F file=@shell.php http://203.0.113.10/upload.php')
        self.assertIn("403", output)
        self.assertFalse(self.world.shell_uploaded)

    def test_patch_blocks_upload(self) -> None:
        self.enter_web()
        self.run_cmd("persona blue")
        self.run_cmd("patch upload")
        self.run_cmd("persona red")
        output = self.run_cmd('curl -F file=@shell.php http://203.0.113.10/upload.php')
        self.assertIn("403", output)

    def test_firewall_blocks_recon_and_brute(self) -> None:
        self.run_cmd("persona blue")
        self.run_cmd("iptables -A INPUT -s 203.0.113.77 -j DROP")
        self.run_cmd("persona red")
        scan = self.run_cmd("nmap -sV 203.0.113.10")
        self.assertIn("ignored states", scan)
        brute = self.run_cmd("hydra -l admin -P rockyou.txt ssh://203.0.113.10")
        self.assertIn("timeout", brute)

    def test_edr_kills_webshell(self) -> None:
        self.enter_web()
        self.upload()
        self.run_cmd("persona blue")
        self.run_cmd("edr kill shell")
        self.run_cmd("persona red")
        output = self.run_cmd('curl "http://203.0.113.10/uploads/shell.php?cmd=id"')
        self.assertIn("404", output)

    def test_blue_control_requires_blue_persona(self) -> None:
        output = self.run_cmd("iptables -A INPUT -s 203.0.113.77 -j DROP")
        self.assertIn("persona blue", output)

    def test_red_action_requires_red_persona(self) -> None:
        self.run_cmd("persona blue")
        output = self.run_cmd("nmap -sV 203.0.113.10")
        self.assertIn("persona red", output)

    def test_alerts_and_logs_available_to_blue(self) -> None:
        self.run_cmd("nmap -sV 203.0.113.10")
        self.run_cmd("gobuster dir -u http://203.0.113.10 -w common.txt")
        self.run_cmd("persona blue")
        self.assertIn("端口扫描", self.run_cmd("alerts"))
        self.assertIn("203.0.113.77", self.run_cmd("netflow"))
        self.assertIn("GET", self.run_cmd("http-log"))


class LimitTest(RangeBase):
    def test_ticks_limit(self) -> None:
        for _ in range(self.world.max_ticks + 1):
            self.run_cmd("nmap -sV 203.0.113.10")
        output = self.run_cmd("nmap -sV 203.0.113.10")
        self.assertIn("回合用完", output)

    def test_status_and_help(self) -> None:
        self.assertIn("回合", self.run_cmd("status"))
        self.assertIn("nmap", self.run_cmd("help"))


if __name__ == "__main__":
    unittest.main()
