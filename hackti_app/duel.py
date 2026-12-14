# -*- coding: utf-8 -*-
"""HACKTI 对抗模式：红队 vs 蓝队 AI，同一张网络，直接分胜负。

红队：14 回合内拿到 WEB 与 DB 两个 flag。
蓝队：14 回合内守住，不让红队拿齐两个 flag；把对方怀疑度打到 100 也算赢。
"""

from __future__ import annotations

from typing import Any

from sim.engine import RangeEngine
from sim.line import Line, out


def _run_as(engine: RangeEngine, persona: str, command: str) -> list[Line]:
    engine.world.persona = persona
    return engine.run(command)


class BlueAI:
    """蓝队 AI：只根据告警行动，不做全知全能。"""

    def __init__(self, difficulty: str = "normal") -> None:
        self.difficulty = difficulty
        self.last_block = -10
        self.block_cooldown = 3 if difficulty == "hard" else 4
        self.ssh_reset = False
        self.db_revoked = False
        self._alerts: list[Any] = []

    def _has(self, kind: str, window: int = 3) -> bool:
        return any(item.kind == kind for item in self._alerts[-window:])

    def act(self, duel: "Duel") -> list[Line]:
        world = duel.world
        self._alerts = list(world.alerts)
        if not self._alerts:
            return []
        if self.difficulty == "easy" and duel.round % 3 == 0:
            return []

        # 1) 扫描：封一次来源，但有冷却，避免把红队直接锁死
        if (
            self._has("scan", 4)
            and duel.round - self.last_block >= self.block_cooldown
            and not world.firewall_blocks(world.attacker_ip)
        ):
            world.firewall.append({"ip": world.attacker_ip, "tick": world.tick})
            self.last_block = duel.round
            return [out("[蓝队 AI] 封禁了攻击来源 IP，红队需要换出口。", "warn")]

        # 2) 上传 / webshell：补上传点，杀 shell
        if self._has("upload", 3) and not world.patched_upload:
            world.patched_upload = True
            return [out("[蓝队 AI] 给上传点打了扩展名白名单补丁。", "warn")]
        if world.shell_uploaded and not world.shell_dead and self._has("webshell", 3):
            world.shell_dead = True
            return [out("[蓝队 AI] EDR 终止了 Web 进程派生的 shell。", "warn")]

        # 3) 登录失败：重置一次 SSH 口令（不会无限重置）
        if self._has("brute", 4) and not self.ssh_reset and duel.round >= 5:
            web = world.hosts.get("WEB-01")
            if web is not None:
                web.users["admin"] = {"password": "N7!vQ2xL#2026", "sudo": True}
            self.ssh_reset = True
            world.known_creds.discard(("WEB-01", "admin"))
            world.known_db_creds = None
            return [out("[蓝队 AI] 重置了 SSH 口令，之前的弱口令失效。", "warn")]

        # 4) 数据库被查：回收账号
        if self._has("db", 4) and not self.db_revoked:
            db = world.hosts.get("DB-01")
            if db is not None:
                db.users["dbadmin"] = {"password": "R8#kPz!2026", "sudo": False}
            self.db_revoked = True
            world.known_db_creds = None
            return [out("[蓝队 AI] 回收并轮换了数据库账号。", "warn")]

        # 5) 红队拿齐 flag：封出站，拖住 exfil
        if (
            world.flags_total
            and world.flags_count >= world.flags_total
            and not world.egress_blocked
            and world.egress_charges > 0
        ):
            _run_as(duel.engine, "blue", "egress block")
            return [out("[蓝队 AI] 封禁出站流量，红队暂时无法 exfil。", "warn")]

        if self.difficulty != "easy" and duel.round % 3 == 0:
            world.detection_bonus = min(60, world.detection_bonus + 4)
            return [out("[蓝队 AI] 提高了日志留存与溯源权重。", "dim")]
        return []


class RedAI:
    """红队 AI：按真实攻击链推进；被拦住会换代理 / 重试。"""

    def __init__(self, difficulty: str = "normal") -> None:
        self.difficulty = difficulty
        self.ssh_tries = 0
        self.last_action = ""

    def act(self, duel: "Duel") -> list[Line]:
        world = duel.world
        if world.firewall_blocks(world.attacker_ip):
            _run_as(duel.engine, "red", "proxy rotate")
            self.last_action = "切换出口 IP"
            return []

        if self.difficulty == "easy" and duel.round % 4 == 0:
            return []

        # 还没进 shell：先拿凭据，再 SSH
        if world.shell_host == "ATK":
            if not world.has_cred("WEB-01", "admin") and self.ssh_tries == 0:
                _run_as(duel.engine, "red", "hydra -l admin -P rockyou.txt ssh://203.0.113.10")
                self.ssh_tries += 1
                self.last_action = "SSH 爆破"
                return []
            if world.has_cred("WEB-01", "admin") or self.ssh_tries > 0:
                _run_as(duel.engine, "red", "ssh admin@203.0.113.10")
                self.ssh_tries += 1
                self.last_action = "尝试 SSH 登录"
                if world.shell_host == "ATK" and self.ssh_tries >= 3:
                    # 口令被重置：重新爆破
                    _run_as(duel.engine, "red", "hydra -l admin -P rockyou.txt ssh://203.0.113.10")
                    self.ssh_tries = 0
                return []

        # 已在 WEB 上：先拿 Web flag，再读配置 / 查库
        if "web" not in world.captured_flags:
            _run_as(duel.engine, "red", "cat /var/www/html/flag.txt")
            self.last_action = "读取 Web flag"
            return []
        if world.known_db_creds is None:
            _run_as(duel.engine, "red", "cat /var/www/html/config.php")
            self.last_action = "读取数据库配置"
            return []
        if "db" not in world.captured_flags:
            _run_as(
                duel.engine,
                "red",
                'mysql -h 10.0.1.30 -u dbadmin -p S3cretDb! -e "select * from secrets"',
            )
            self.last_action = "查询数据库 secrets"
            return []
        if not world.exfiltrated:
            _run_as(duel.engine, "red", "exfil")
            self.last_action = "外带数据"
            return []
        self.last_action = "维持访问"
        return []


class Duel:
    def __init__(self, side: str, difficulty: str = "normal") -> None:
        self.side = "blue" if str(side).lower().startswith("b") else "red"
        self.difficulty = difficulty if difficulty in ("easy", "normal", "hard") else "normal"
        self.engine = RangeEngine.load("upload")
        self.world = self.engine.world
        self.world.persona = self.side
        self.round = 1
        if self.difficulty == "easy":
            self.max_rounds = 16
            self.world.proxy_charges = 3
            self.world.egress_charges = 0
            self.world.honeypot_charges = 2
        elif self.difficulty == "hard":
            self.max_rounds = 12
            self.world.proxy_charges = 1
            self.world.egress_charges = 2
            self.world.honeypot_charges = 1
        else:
            self.max_rounds = 14
            self.world.proxy_charges = 2
            self.world.egress_charges = 1
            self.world.honeypot_charges = 1
        self.winner = ""
        self.ai: BlueAI | RedAI = (
            BlueAI(self.difficulty) if self.side == "red" else RedAI(self.difficulty)
        )
        self.last_ai = ""
        self.status_note = ""

    # ------------------------------------------------------------------
    def command(self, text: str) -> list[Line]:
        command = str(text or "").strip()
        if not command:
            return []
        if self.winner:
            return [out(f"对局已结束：{self._winner_label()}。输入 rematch 再来一局。", "warn")]
        lines: list[Line] = []
        if self.side == "red":
            self.world.persona = "red"
            lines += self.engine.run(command)
        else:
            if command.lower() == "trace":
                lines += self.engine.run("trace")
                self.world.blue_trace = min(100, self.world.blue_trace + 8)
                lines.append(out(f"蓝队溯源进度 +8：{self.world.blue_trace}%", "ok" if self.world.blue_trace >= 100 else "dim"))
            else:
                self.world.persona = "blue"
                lines += self.engine.run(command)

        self._check()
        if not self.winner:
            before = len(self.world.alerts)
            ai_lines = self.ai.act(self)
            if self.side == "blue":
                gained = len(self.world.alerts) - before
                if gained:
                    lines.append(out(f"[传感器] 红队活动新增 {gained} 条告警，输入 alerts 查看。", "warn"))
                self.last_ai = str(getattr(self.ai, "last_action", ""))
            else:
                lines += ai_lines
                self.last_ai = ai_lines[0].text if ai_lines else self.last_ai
            self._check()

        self.round += 1
        if not self.winner and self.round > self.max_rounds:
            self.winner = "blue"
            self.status_note = "回合耗尽，蓝队守住"
        lines.append(self.status_line())
        return lines

    # ------------------------------------------------------------------
    def _check(self) -> None:
        world = self.world
        if world.exfiltrated:
            self.winner = "red"
            self.status_note = "红队拿齐 flag 并 exfil"
            return
        if world.detection >= 100:
            self.winner = "blue"
            self.status_note = "蓝队溯源到 100%"

    def _winner_label(self) -> str:
        return "红队胜" if self.winner == "red" else "蓝队胜" if self.winner == "blue" else "进行中"

    def status_line(self) -> Line:
        world = self.world
        if self.winner:
            return out(f"对局结束 · {self._winner_label()} · {self.status_note}", "ok" if self.winner == self.side else "warn")
        return out(
            f"回合 {self.round}/{self.max_rounds} · flags {world.flags_count}/{world.flags_total} · "
            f"怀疑度 {world.detection}% · 蓝队溯源 {world.blue_trace}%",
            "dim",
        )

    def status(self) -> dict[str, Any]:
        return {
            "side": self.side,
            "round": self.round,
            "max_rounds": self.max_rounds,
            "flags": self.world.flags_count,
            "flags_total": self.world.flags_total,
            "detection": self.world.detection,
            "trace": self.world.blue_trace,
            "winner": self.winner,
            "last_ai": self.last_ai,
            "difficulty": self.difficulty,
        }
