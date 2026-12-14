# -*- coding: utf-8 -*-
"""HACKTI 教学关：一步一步教红队 / 蓝队怎么用终端。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from sim.engine import RangeEngine
from sim.line import Line, out
from sim.world import World


@dataclass
class Step:
    title: str
    instruction: str
    hint: str
    check: Callable[[World, str], bool]


class Tutorial:
    def __init__(self, side: str) -> None:
        self.side = "blue" if str(side).lower().startswith("b") else "red"
        self.engine = RangeEngine.load("upload")
        self.world = self.engine.world
        self.world.tutorial = True
        self.world.max_ticks = 999
        self.world.persona = self.side
        self.hint_used = False
        self.completed = False
        self.step_index = 0
        self.steps = self._blue_steps() if self.side == "blue" else self._red_steps()
        if self.side == "blue":
            self._seed_blue()
        self.engine.world.persona = self.side

    # ------------------------------------------------------------------
    def _red_steps(self) -> list[Step]:
        return [
            Step(
                "确认身份",
                "先确认你在哪台机器。输入：whoami",
                "红队默认是 kali；登录目标后 whoami 会变成 admin。",
                lambda _world, cmd: cmd.strip().lower().startswith("whoami"),
            ),
            Step(
                "侦察",
                "先看目标开放了什么。输入：nmap -sV 203.0.113.10",
                "nmap 会列出 22/SSH 和 80/HTTP；这是后面两条路。",
                lambda world, _cmd: any(
                    item["dst_host"] == "WEB-01" for item in world.flows
                ),
            ),
            Step(
                "找弱口令",
                "22 端口开着。输入：hydra -l admin -P rockyou.txt ssh://203.0.113.10",
                "hydra 只打弱口令字典；强口令会返回 0 valid passwords。",
                lambda world, _cmd: world.has_cred("WEB-01", "admin"),
            ),
            Step(
                "登录",
                "现在用刚拿到的凭据登录。输入：ssh admin@203.0.113.10",
                "登录后提示符会变成 admin@WEB-01。",
                lambda world, _cmd: world.shell_host == "WEB-01",
            ),
            Step(
                "拿第一个 flag",
                "在 WEB 上找 flag。输入：cat /var/www/html/flag.txt",
                "flag 就在 Web 根目录，读完会显示 1/2。",
                lambda world, _cmd: "web" in world.captured_flags,
            ),
            Step(
                "找数据库凭据",
                "Web 配置里通常有数据库账号。输入：cat /var/www/html/config.php",
                "输出里的 db_user / db_pass 就是下一步要用的。",
                lambda world, _cmd: world.known_db_creds is not None,
            ),
            Step(
                "拿第二个 flag",
                '在 WEB 上查库。输入：mysql -h 10.0.1.30 -u dbadmin -p S3cretDb! -e "select * from secrets"',
                "数据库不在公网，必须已经站在 WEB-01 上。",
                lambda world, _cmd: "db" in world.captured_flags,
            ),
            Step(
                "外带数据",
                "两个 flag 都拿到了，还要把数据带出去。输入：exfil",
                "exfil 需要目标 shell；蓝队可能封出站，拖住你。",
                lambda world, _cmd: world.exfiltrated,
            ),
        ]

    def _blue_steps(self) -> list[Step]:
        return [
            Step(
                "确认身份",
                "先确认你的防守身份。输入：whoami",
                "蓝队默认在控制台；whoami 让你养成先看环境的习惯。",
                lambda _world, cmd: cmd.strip().lower().startswith("whoami"),
            ),
            Step(
                "看告警",
                "红队刚扫过、爆破过、还传了 shell。输入：alerts",
                "alerts 会列出扫描 / 爆破 / 上传 / webshell 四类告警。",
                lambda _world, cmd: cmd.strip().lower().startswith("alerts"),
            ),
            Step(
                "封来源",
                "先把攻击来源挡在门外。输入：iptables -A INPUT -s 203.0.113.77 -j DROP",
                "封 IP 只能挡住这个出口；红队换 IP 后还会回来。",
                lambda world, _cmd: world.firewall_blocks(world.attacker_ip),
            ),
            Step(
                "换口令",
                "爆破成功了，旧口令已经泄露。输入：reset ssh",
                "reset ssh 会把 admin 的口令换成强口令，旧 hydra 结果失效。",
                lambda world, _cmd: str(
                    world.hosts["WEB-01"].users["admin"].get("password", "")
                ).startswith("N7!"),
            ),
            Step(
                "修上传点",
                "上传点还能被利用。输入：patch upload",
                "补丁会做扩展名白名单 + 禁止 PHP 执行。",
                lambda world, _cmd: world.patched_upload,
            ),
            Step(
                "杀 shell",
                "已经落地的 webshell 不会因为补丁消失。输入：edr kill shell",
                "EDR 杀的是 Web 进程派生的 shell，不是封 IP。",
                lambda world, _cmd: world.shell_dead,
            ),
            Step(
                "看证据",
                "最后看一遍传感器留下了什么。输入：trace",
                "trace 显示的是防守方能看到的投影，不是全知视角。",
                lambda _world, cmd: cmd.strip().lower().startswith("trace"),
            ),
        ]

    def _seed_blue(self) -> None:
        """预置一条已经发生的攻击链，让蓝队有东西可查。"""
        world = self.world
        world.persona = "red"
        self.engine.run("nmap -sV 203.0.113.10")
        self.engine.run("hydra -l admin -P rockyou.txt ssh://203.0.113.10")
        self.engine.run("ssh admin@203.0.113.10")
        self.engine.run("curl -F file=@shell.php http://203.0.113.10/upload.php")
        self.engine.run('curl "http://203.0.113.10/uploads/shell.php?cmd=id"')
        world.persona = "blue"

    # ------------------------------------------------------------------
    def intro(self) -> list[Line]:
        lines = [
            out(f"TUTORIAL // {'BLUE' if self.side == 'blue' else 'RED'}", "head"),
            out("教学关没有 AI 反击，按步骤输入命令即可；输入 hint 看提示，skip 跳过。", "dim"),
            out("", "out"),
        ]
        if self.side == "blue":
            lines.append(out("场景里已经发生了一次攻击：扫描、爆破、上传、webshell。", "warn"))
            lines.append(out("", "out"))
        lines.append(self._step_line())
        return lines

    def _step_line(self) -> Line:
        step = self.steps[self.step_index]
        return out(f"STEP {self.step_index + 1}/{len(self.steps)} · {step.title}\n{step.instruction}", "warn")

    def prompt(self) -> str:
        return "tutorial>"

    def command(self, raw: str) -> list[Line]:
        text = str(raw or "").strip()
        if not text:
            return []
        if text.lower() == "hint":
            step = self.steps[self.step_index] if not self.completed else None
            return [out(f"提示：{step.hint}" if step else "教程已完成。", "hint")]
        if text.lower() == "skip":
            return self._advance(skipped=True)
        self.world.persona = self.side
        lines = self.engine.run(text)
        step = self.steps[self.step_index] if not self.completed else None
        if step is not None and step.check(self.world, text):
            lines += self._advance()
        elif step is not None:
            lines.append(out("这一步还没完成。继续试，或输入 hint 看提示。", "dim"))
        return lines

    def _advance(self, skipped: bool = False) -> list[Line]:
        step = self.steps[self.step_index]
        self.step_index += 1
        lines = [out(("已跳过：" if skipped else "[OK] 完成：") + step.title, "ok" if not skipped else "dim")]
        if self.step_index >= len(self.steps):
            self.completed = True
            lines += [
                out("", "out"),
                out("教程完成。输入 red 开始正式红队对局，或 blue 换蓝队。", "head"),
                out("正式局有蓝队 AI 反击，怀疑度到 100% 会输。", "hint"),
            ]
            return lines
        lines += [out("", "out"), self._step_line()]
        return lines

    def status(self) -> dict[str, object]:
        return {
            "side": self.side,
            "step": min(self.step_index + 1, len(self.steps)),
            "total": len(self.steps),
            "completed": self.completed,
        }
