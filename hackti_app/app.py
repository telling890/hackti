# -*- coding: utf-8 -*-
"""HACKTI · 红蓝对抗：终端优先的攻防对决。

红队：14 回合内拿齐 WEB / DB 两个 flag。
蓝队：14 回合内守住，或用溯源把红队打到 100%。

没有合同列表、没有 SOC 仪表盘：启动就选边，然后进终端。
所有目标、账号、漏洞均为虚构；不连接任何真实网络。
"""

from __future__ import annotations

import sys
from typing import Any

import pygame

import settings
from hackti_app import text
from hackti_app import manual
from hackti_app.duel import Duel
from hackti_app.tutorial import Tutorial
from hackti_app.career import Career
from sim.line import Line

W, H = settings.SCREEN_WIDTH, settings.SCREEN_HEIGHT
BG = (5, 8, 6)
PANEL = (8, 17, 13)
BORDER = (27, 58, 42)
BORDER_LIGHT = (43, 90, 64)
TEXT = (217, 255, 231)
DIM = (143, 185, 161)
FAINT = (91, 125, 104)
ACCENT = (61, 255, 139)
RED = (255, 93, 108)
AMBER = (255, 209, 102)
BLUE = (92, 200, 255)

STYLE = {
    "cmd": ACCENT,
    "out": TEXT,
    "dim": DIM,
    "ok": ACCENT,
    "warn": AMBER,
    "err": RED,
    "hint": FAINT,
    "head": ACCENT,
}

APP_HELP = {
    "tutorial": "红队 / 蓝队教学",
    "guide": "详细手册：终端 / 红队 / 蓝队 / FAQ",
    "difficulty": "easy / normal / hard",
    "profile": "段位、积分、战绩",
    "red": "选红队：14 回合内拿两个 flag",
    "blue": "选蓝队：守住 14 回合",
    "status": "看对局状态",
    "map": "看目标网络",
    "help": "看命令",
    "rematch": "重开同一阵营",
    "switch": "回选边",
    "abort": "结束对局",
    "clear": "清屏",
    "quit": "退出",
}


class App:
    def __init__(self, screen: pygame.Surface) -> None:
        self.screen = screen
        self.clock = pygame.time.Clock()
        self.running = True
        self.state = "boot"  # boot / duel / end
        self.duel: Duel | None = None
        self.lesson: Tutorial | None = None
        self.guide_page = 0
        self.career = Career()
        self.difficulty = "normal"
        self.last_delta = 0
        self._recorded = False
        self._pending_text = ""
        self._pending_time = 0
        self._last_textinput_time = -1000
        self.lines: list[Line] = []
        self.input = ""
        self.history: list[str] = []
        self.history_index = 0
        self.scroll = 0
        self._boot()

    # ------------------------------------------------------------------
    # 对局
    # ------------------------------------------------------------------
    def _boot(self) -> None:
        self.state = "boot"
        self.duel = None
        self.lesson = None
        self.guide_page = 0
        self.lines = [
            Line("HACKTI // DUEL", "head"),
            Line("红蓝对抗 · 同一张网络 · 你 vs AI", "dim"),
            Line("本地模拟 · 不连接真实主机 · 目标与账号均为虚构", "hint"),
            Line(f"OPERATOR：{self.career.summary()}", "dim"),
            Line(f"当前难度：{self.difficulty}（输入 difficulty easy|normal|hard 切换）", "hint"),
            Line("", "out"),
            Line("RED   14 回合内拿齐 WEB-01 / DB-01 两个 flag", "out"),
            Line("BLUE  守住 14 回合，别让红队拿齐两个 flag", "out"),
            Line("", "out"),
            Line("第一次玩：输入 tutorial，跟着步骤走。", "hint"),
            Line("想看完整说明：输入 guide，翻页看红队/蓝队/FAQ。", "hint"),
            Line("直接开始：red 或 blue；help 看命令；quit 退出。", "hint"),
            Line("如果打字没反应：先点一下这个窗口再输入。", "hint"),
        ]
        self.scroll = 0
        self.input = ""

    def _start_duel(self, side: str, difficulty: str | None = None) -> None:
        if difficulty in ("easy", "normal", "hard"):
            self.difficulty = difficulty
        self.duel = Duel(side, self.difficulty)
        self._recorded = False
        self.state = "duel"
        world = self.duel.world
        self.lines = [
            Line(
                f"SIDE {side.upper()} // {'RED TEAM' if side == 'red' else 'BLUE TEAM'} · {self.difficulty.upper()}",
                "head",
            ),
            Line("", "out"),
        ]
        if side == "red":
            self.lines += [
                Line("目标：14 回合内拿到两个 flag。", "out"),
                Line("  · WEB-01 /var/www/html/flag.txt", "dim"),
                Line("  · DB-01 / prod.secrets", "dim"),
                Line("", "out"),
                Line("蓝队 AI 会封 IP、打上传补丁、重置口令、杀 shell、回收数据库账号。", "warn"),
                Line("被封锁时用 proxy rotate 换出口；nmap 起步。", "hint"),
            ]
        else:
            self.lines += [
                Line("目标：守住 14 回合，别让红队拿齐两个 flag。", "out"),
                Line("  · alerts 看告警；trace 看证据并推进溯源", "dim"),
                Line("  · iptables 封 IP；reset ssh / reset db 换口令", "dim"),
                Line("  · patch upload 修上传；edr kill 杀 shell；waf block 拦路径", "dim"),
                Line("", "out"),
                Line("红队 AI 会侦察、爆破、SSH、读 flag、查库。", "warn"),
                Line("注意：封 IP 之后红队会换出口，别只靠一招。", "hint"),
            ]
        self.lines += [
            Line("", "out"),
            Line(f"对局 {self.duel.max_rounds} 回合，help 看命令；abort 退出。", "hint"),
        ]
        self.scroll = 0
        self.input = ""

    def _start_lesson(self, side: str) -> None:
        self.lesson = Tutorial(side)
        self.state = "tutorial"
        self.lines = self.lesson.intro()
        self.scroll = 0
        self.input = ""

    def _start_guide(self, page: int = 0) -> None:
        self.state = "guide"
        self.guide_page = max(0, min(len(manual.PAGES) - 1, int(page)))
        self.lines = manual.lines(self.guide_page)
        self.scroll = 0
        self.input = ""

    def _finish(self) -> None:
        if self.duel is None:
            return
        self.state = "end"
        label = "红队胜" if self.duel.winner == "red" else "蓝队胜"
        if not self._recorded:
            self.last_delta = self.career.record(
                self.duel.winner == self.duel.side, self.duel.difficulty
            )
            self._recorded = True
        self.lines += [
            Line("", "out"),
            Line(f"MATCH OVER · {label} · {self.duel.status_note}", "ok" if self.duel.winner == self.duel.side else "warn"),
            Line(
                f"生涯：{self.career.summary()}  （本局 {self.last_delta:+d} 分）",
                "ok" if self.last_delta >= 0 else "warn",
            ),
            Line("rematch 重开 / switch 换边 / quit 退出", "hint"),
        ]

    # ------------------------------------------------------------------
    # 命令
    # ------------------------------------------------------------------
    def submit(self, raw: str) -> None:
        command = str(raw or "").strip()
        if not command:
            return
        self.history.append(command)
        self.history_index = len(self.history)
        self.input = ""
        self.scroll = 0
        if self.state == "boot":
            self._submit_boot(command)
        elif self.state == "tutorial":
            self._submit_tutorial(command)
        elif self.state == "tutorial_end":
            self._submit_tutorial_end(command)
        elif self.state == "guide":
            self._submit_guide(command)
        elif self.state == "end":
            self._submit_end(command)
        else:
            self._submit_duel(command)

    def _echo(self, prompt: str, command: str) -> None:
        self.lines.append(Line(f"{prompt} {command}", "cmd"))

    def _submit_boot(self, command: str) -> None:
        self._echo(command, "hackti>")
        parts = command.split()
        name = parts[0].lower()
        args = parts[1:]
        if name in ("red", "blue"):
            self._start_duel(name, args[0].lower() if args else None)
            return
        if name == "difficulty" and args:
            if args[0].lower() in ("easy", "normal", "hard"):
                self.difficulty = args[0].lower()
                self.lines.append(Line(f"难度已设为 {self.difficulty}。", "ok"))
            else:
                self.lines.append(Line("用法：difficulty easy|normal|hard", "hint"))
            return
        if name in ("profile", "record"):
            self._profile()
            return
        if name == "tutorial":
            args = command.split()[1:]
            if args and args[0].lower() in ("red", "blue"):
                self._start_lesson(args[0].lower())
            else:
                self.lines.append(Line("教程有两种：tutorial red（红队）/ tutorial blue（蓝队）", "hint"))
            return
        if name in ("guide", "manual"):
            args = command.split()[1:]
            self._start_guide(int(args[0]) - 1 if args and args[0].isdigit() else 0)
            return
        if name in ("quit", "exit"):
            self.running = False
            return
        if name in ("help", "?"):
            for key, desc in APP_HELP.items():
                self.lines.append(Line(f"  {key:<10} {desc}", "dim"))
            return
        if name == "clear":
            self.lines = []
            return
        self.lines.append(Line(f"hackti: command not found: {name}", "err"))
        self.lines.append(Line("可用：tutorial / guide / red / blue / difficulty / profile / help / quit", "hint"))

    def _profile(self) -> None:
        career = self.career
        self.lines.append(Line("OPERATOR PROFILE", "head"))
        self.lines.append(Line(f"  段位：{career.rank}  ·  {career.points} pts", "ok"))
        self.lines.append(Line(f"  战绩：{career.wins}W / {career.losses}L  ·  连胜 {career.streak}（最佳 {career.best_streak}）", "dim"))
        nxt = career.next_rank
        if nxt:
            self.lines.append(Line(f"  下一段位：{nxt[0]}（还差 {nxt[1]} 分）", "hint"))

    def _submit_guide(self, command: str) -> None:
        self._echo("guide>", command)
        parts = command.split()
        name = parts[0].lower() if parts else ""
        args = parts[1:]
        if name in ("abort", "quit", "exit"):
            self._boot()
            return
        if name in ("next", "n"):
            self._start_guide(min(len(manual.PAGES) - 1, self.guide_page + 1))
            return
        if name in ("prev", "p", "back"):
            self._start_guide(max(0, self.guide_page - 1))
            return
        if name in ("guide", "manual"):
            self._start_guide(int(args[0]) - 1 if args and args[0].isdigit() else self.guide_page)
            return
        if name in ("red", "blue"):
            self._start_duel(name)
            return
        if name == "clear":
            self.lines = []
            return
        self.lines.append(Line("手册里用 next / prev 翻页，guide <n> 跳页，abort 退出。", "hint"))

    def _submit_tutorial(self, command: str) -> None:
        if self.lesson is None:
            self._boot()
            return
        self._echo("tutorial>", command)
        name = command.split()[0].lower()
        if name in ("abort", "quit", "exit"):
            self._boot()
            return
        if name == "clear":
            self.lines = []
            return
        if name == "tutorial" and len(command.split()) > 1:
            self._start_lesson(command.split()[1])
            return
        for line in self.lesson.command(command):
            self.lines.append(line)
        if self.lesson.completed:
            self.state = "tutorial_end"

    def _submit_tutorial_end(self, command: str) -> None:
        self._echo("tutorial>", command)
        name = command.split()[0].lower()
        if name in ("quit", "exit"):
            self.running = False
            return
        if name in ("red", "blue"):
            self._start_duel(name)
            return
        if name in ("tutorial", "menu", "boot", "switch"):
            self._boot()
            return
        self.lines.append(Line("教程已完成：red / blue 开始正式对局，或 tutorial 回教程。", "hint"))

    def _submit_duel(self, command: str) -> None:
        if self.duel is None:
            self._boot()
            return
        self._echo(self._prompt(), command)
        name = command.split()[0].lower()
        if name in ("abort", "quit", "exit"):
            self._boot()
            return
        if name == "help":
            self._duel_help()
            return
        if name == "status":
            self.lines.append(self.duel.status_line())
            self.lines.append(Line(
                f"side={self.duel.side} round={self.duel.round}/{self.duel.max_rounds} "
                f"flags={self.duel.world.flags_count}/{self.duel.world.flags_total} "
                f"detection={self.duel.world.detection}%",
                "dim",
            ))
            return
        if name == "map":
            self._print_map()
            return
        if name == "clear":
            self.lines = []
            return
        if name == "rematch":
            self._start_duel(self.duel.side)
            return
        if name == "switch":
            self._boot()
            return
        for line in self.duel.command(command):
            self.lines.append(line)
        if self.duel.winner:
            self._finish()

    def _submit_end(self, command: str) -> None:
        self._echo(command, "hackti>")
        name = command.split()[0].lower()
        if name in ("quit", "exit"):
            self.running = False
            return
        if name == "rematch" and self.duel is not None:
            self._start_duel(self.duel.side)
            return
        if name in ("switch", "boot", "menu"):
            self._boot()
            return
        if name in ("profile", "record"):
            self._profile()
            return
        if name in ("help", "?"):
            self.lines.append(Line("rematch / switch / quit", "hint"))
            return
        self.lines.append(Line("对局已结束：rematch / switch / quit", "hint"))

    def _duel_help(self) -> None:
        self.lines.append(Line("COMMANDS", "head"))
        if self.duel is not None and self.duel.side == "red":
            self.lines.append(Line("  侦察：nmap / gobuster / whoami / ls / cat / ps / netstat", "dim"))
            self.lines.append(Line("  进攻：hydra / ssh / curl / mysql / sudo", "dim"))
            self.lines.append(Line("  换出口：proxy rotate（清防火墙，怀疑度 +12）", "dim"))
        else:
            self.lines.append(Line("  取证：alerts / sensors / netflow / http-log / auth-log / edr / trace", "dim"))
            self.lines.append(Line("  控制：iptables -A INPUT -s <ip> -j DROP / waf block <path>", "dim"))
            self.lines.append(Line("  根治：patch upload / reset ssh / reset db / edr kill shell", "dim"))
        self.lines.append(Line("  流程：status / map / abort / rematch", "dim"))

    def _print_map(self) -> None:
        if self.duel is None:
            return
        world = self.duel.world
        self.lines.append(Line("NETWORK", "head"))
        self.lines.append(Line(f"  ATK  {world.attacker_ip}", "out"))
        for host in world.hosts.values():
            ports = ",".join(str(port) for port in sorted(host.services))
            if host.exposed:
                self.lines.append(Line(f"   └─ {host.host_id:<7} {host.ip:<15} [{ports}]", "ok"))
            else:
                via = ",".join(host.reachable_from) or "—"
                self.lines.append(Line(f"   └─ {host.host_id:<7} {host.ip:<15} [{ports}]  ← {via}", "warn"))

    # ------------------------------------------------------------------
    # 事件
    # ------------------------------------------------------------------
    def handle_event(self, event: pygame.event.Event) -> None:
        if event.type == pygame.QUIT:
            self.running = False
            return
        if event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                if self.state == "duel":
                    self._boot()
                else:
                    self.running = False
                return
            if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                self._flush_pending_text(force=True)
                self.submit(self.input)
                return
            if event.key == pygame.K_BACKSPACE:
                self.input = self.input[:-1]
                return
            if event.key == pygame.K_UP:
                self._history(-1)
                return
            if event.key == pygame.K_DOWN:
                self._history(1)
                return
            if event.key == pygame.K_PAGEUP:
                self.scroll += 8
                return
            if event.key == pygame.K_PAGEDOWN:
                self.scroll = max(0, self.scroll - 8)
                return
            if event.key == pygame.K_TAB:
                self._complete()
                return
            if event.key == pygame.K_l and (event.mod & pygame.KMOD_CTRL):
                self.lines = []
                return
            # 有些 Windows / IME 组合下只发 KEYDOWN 不发 TEXTINPUT；
            # 命令都是 ASCII，用 unicode 兜底，避免“看得见窗口但打不了字”。
            key_text = event.unicode if event.unicode and event.unicode.isprintable() else self._key_text(event)
            if key_text and not (event.mod & (pygame.KMOD_CTRL | pygame.KMOD_ALT | pygame.KMOD_META)):
                now = pygame.time.get_ticks()
                # 有的环境只发 KEYDOWN，有的只发 TEXTINPUT；先缓存，等 TEXTINPUT 或超时兜底。
                if now - self._last_textinput_time > 30:
                    self._pending_text += key_text
                    self._pending_time = now
                return
        if event.type == pygame.TEXTINPUT:
            if event.text and event.text.isprintable():
                self.input += event.text
                self._last_textinput_time = pygame.time.get_ticks()
                self._pending_text = ""
            return
        if event.type == pygame.MOUSEWHEEL:
            self.scroll = max(0, self.scroll + int(event.y) * 3)

    def _history(self, direction: int) -> None:
        if not self.history:
            return
        if self.history_index == -1:
            self.history_index = len(self.history)
        self.history_index = max(0, min(len(self.history) - 1, self.history_index + direction))
        self.input = self.history[self.history_index]

    @staticmethod
    def _key_text(event: pygame.event.Event) -> str:
        """unicode 为空时的按键兜底（命令只需要 ASCII）。"""
        key = event.key
        shift = bool(event.mod & pygame.KMOD_SHIFT)
        if pygame.K_a <= key <= pygame.K_z:
            char = chr(key)
            return char.upper() if shift else char
        if pygame.K_0 <= key <= pygame.K_9:
            if shift and key == pygame.K_2:
                return "@"
            return chr(key)
        if key == pygame.K_SPACE:
            return " "
        if key == pygame.K_MINUS:
            return "_" if shift else "-"
        if key == pygame.K_PERIOD:
            return ">" if shift else "."
        if key == pygame.K_SLASH:
            return "?" if shift else "/"
        if key == pygame.K_SEMICOLON:
            return ":" if shift else ";"
        if key == pygame.K_QUOTE:
            return '"' if shift else "'"
        if key == pygame.K_EQUALS:
            return "+" if shift else "="
        if key == pygame.K_COMMA:
            return "<" if shift else ","
        return ""

    def _flush_pending_text(self, force: bool = False) -> None:
        if not self._pending_text:
            return
        if force or pygame.time.get_ticks() - self._pending_time >= 60:
            self.input += self._pending_text
            self._pending_text = ""

    def _complete(self) -> None:
        value = self.input
        if " " in value:
            return
        pool = list(APP_HELP)
        if self.state == "guide":
            pool += ["next", "prev", "abort", "red", "blue"]
        if self.lesson is not None and self.state == "tutorial":
            pool += ["hint", "skip", "abort"]
            pool += list(self.lesson.engine.handlers)
        if self.duel is not None and self.state == "duel":
            pool += list(self.duel.engine.handlers)
        matches = sorted({item for item in pool if item.startswith(value)})
        if matches:
            self.input = matches[0] + " "

    def _prompt(self) -> str:
        if self.state == "guide":
            return "guide>"
        if self.state in ("tutorial", "tutorial_end"):
            return "tutorial>"
        if self.duel is None:
            return "hackti>"
        if self.duel.side == "blue":
            return "analyst@soc:~$"
        return "kali@atk:~$"

    # ------------------------------------------------------------------
    # 绘制
    # ------------------------------------------------------------------
    def draw(self) -> None:
        self.screen.fill(BG)
        self._grid()
        self._topbar()
        self._terminal()
        self._hud()
        pygame.display.flip()

    def _grid(self) -> None:
        for x in range(0, W, 32):
            pygame.draw.line(self.screen, (10, 18, 14), (x, 0), (x, H))
        for y in range(0, H, 32):
            pygame.draw.line(self.screen, (10, 18, 14), (0, y), (W, y))

    def _topbar(self) -> None:
        pygame.draw.rect(self.screen, (6, 11, 8), (0, 0, W, 64))
        pygame.draw.line(self.screen, BORDER, (0, 64), (W, 64))
        self.screen.blit(text.font(22, True).render("HACKTI", True, ACCENT), (24, 14))
        self.screen.blit(text.font(10).render("RED / BLUE DUEL", True, FAINT), (26, 42))
        if self.state == "guide":
            right = f"GUIDE · {self.guide_page + 1}/{len(manual.PAGES)}"
        elif self.state in ("tutorial", "tutorial_end") and self.lesson is not None:
            lesson = self.lesson
            right = (
                f"TUTORIAL · {lesson.side.upper()} · "
                f"STEP {min(lesson.step_index + 1, len(lesson.steps))}/{len(lesson.steps)}"
            )
        elif self.duel is not None:
            d = self.duel
            right = (
                f"{d.side.upper()} · R{d.round}/{d.max_rounds} · "
                f"FLAGS {d.world.flags_count}/{d.world.flags_total} · DET {d.world.detection}%"
            )
        else:
            right = "SELECT SIDE"
        image = text.font(12, True).render(right, True, DIM)
        self.screen.blit(image, (W - 24 - image.get_width(), 24))

    def _terminal(self) -> None:
        rect = pygame.Rect(20, 78, 914, 600)
        pygame.draw.rect(self.screen, PANEL, rect, border_radius=4)
        pygame.draw.rect(self.screen, BORDER, rect, 1, border_radius=4)
        view = pygame.Rect(rect.x + 16, rect.y + 14, rect.width - 32, rect.height - 62)
        f = text.font(13)
        line_h = 19
        rows: list[tuple[str, str]] = []
        for line in self.lines:
            for piece in text.wrap(line.text, f, view.width):
                rows.append((piece, line.style))
        visible = max(1, view.height // line_h)
        max_scroll = max(0, len(rows) - visible)
        self.scroll = max(0, min(max_scroll, self.scroll))
        start = max(0, len(rows) - visible - self.scroll)
        self.screen.set_clip(view)
        y = view.y
        for content, style in rows[start : start + visible]:
            self.screen.blit(f.render(content, True, STYLE.get(style, TEXT)), (view.x, y))
            y += line_h
        self.screen.set_clip(None)
        if max_scroll:
            track = pygame.Rect(rect.right - 8, view.y, 3, view.height)
            pygame.draw.rect(self.screen, (18, 36, 26), track)
            ratio = visible / max(1, len(rows))
            thumb = max(16, int(view.height * ratio))
            pos = 1 - self.scroll / max(1, max_scroll)
            pygame.draw.rect(self.screen, ACCENT, (track.x, view.y + int((view.height - thumb) * pos), 3, thumb))

        input_rect = pygame.Rect(rect.x + 16, rect.bottom - 42, rect.width - 32, 28)
        pygame.draw.rect(self.screen, (5, 10, 7), input_rect, border_radius=3)
        pygame.draw.rect(self.screen, BORDER_LIGHT if self.input else BORDER, input_rect, 1, border_radius=3)
        prompt = self._prompt()
        pf = text.font(13, True)
        color = BLUE if self.duel is not None and self.duel.side == "blue" else ACCENT
        self.screen.blit(pf.render(prompt, True, color), (input_rect.x + 8, input_rect.y + 6))
        pw = pf.size(prompt)[0]
        value = text.ellipsize(self.input, f, input_rect.width - pw - 30)
        self.screen.blit(f.render(value, True, TEXT), (input_rect.x + 16 + pw, input_rect.y + 6))
        if (pygame.time.get_ticks() // 520) % 2 == 0:
            cx = input_rect.x + 16 + pw + f.size(value)[0]
            pygame.draw.line(self.screen, color, (cx, input_rect.y + 5), (cx, input_rect.bottom - 5))

    def _hud(self) -> None:
        rect = pygame.Rect(950, 78, 310, 600)
        pygame.draw.rect(self.screen, PANEL, rect, border_radius=4)
        pygame.draw.rect(self.screen, BORDER, rect, 1, border_radius=4)
        x = rect.x + 16
        y = rect.y + 14
        width = rect.width - 32
        label = text.font(10, True)
        body = text.font(12)
        small = text.font(10)

        self.screen.blit(label.render("MATCH", True, FAINT), (x, y))
        y += 18
        if self.state == "guide":
            page = manual.PAGES[self.guide_page]
            self.screen.blit(body.render("GUIDE", True, ACCENT), (x, y))
            y += 18
            self.screen.blit(small.render(f"PAGE {self.guide_page + 1}/{len(manual.PAGES)}", True, FAINT), (x, y))
            y += 22
            self.screen.blit(label.render("TITLE", True, FAINT), (x, y))
            y += 16
            for row in text.wrap(page.title, body, width):
                self.screen.blit(body.render(row, True, TEXT), (x, y))
                y += 16
            y += 10
            self.screen.blit(label.render("NAV", True, FAINT), (x, y))
            y += 16
            for row in ("next 下一页", "prev 上一页", "guide <n> 跳页", "abort 退出"):
                self.screen.blit(small.render(f"· {row}", True, DIM), (x, y))
                y += 14
            return
        if self.state in ("tutorial", "tutorial_end") and self.lesson is not None:
            lesson = self.lesson
            color = BLUE if lesson.side == "blue" else RED
            self.screen.blit(body.render(f"TUTORIAL / {lesson.side.upper()}", True, color), (x, y))
            y += 18
            index = min(lesson.step_index, len(lesson.steps) - 1)
            step = lesson.steps[index]
            self.screen.blit(small.render(f"STEP {index + 1}/{len(lesson.steps)}", True, FAINT), (x, y))
            y += 22
            self.screen.blit(label.render("NOW", True, FAINT), (x, y))
            y += 16
            for row in text.wrap(step.title, body, width):
                self.screen.blit(body.render(row, True, TEXT), (x, y))
                y += 16
            for row in text.wrap(step.instruction, small, width):
                self.screen.blit(small.render(row, True, DIM), (x, y))
                y += 14
            y += 8
            self.screen.blit(label.render("TIPS", True, FAINT), (x, y))
            y += 16
            for row in ("hint 看提示", "skip 跳过这一步", "abort 退出教程"):
                self.screen.blit(small.render(f"· {row}", True, DIM), (x, y))
                y += 14
            y += 10
            bar = pygame.Rect(x, y, width, 6)
            pygame.draw.rect(self.screen, (18, 36, 26), bar)
            ratio = (index + 1) / max(1, len(lesson.steps))
            pygame.draw.rect(self.screen, ACCENT, (bar.x, bar.y, int(bar.width * ratio), 6))
            y += 14
            self.screen.blit(small.render("PROGRESS", True, FAINT), (x, y))
            return
        if self.duel is None:
            self.screen.blit(body.render("未选边", True, DIM), (x, y))
            y += 26
            self.screen.blit(label.render("RED", True, RED), (x, y))
            y += 17
            for row in ("14 回合内拿两个 flag", "蓝队 AI 会主动防守"):
                self.screen.blit(small.render(row, True, DIM), (x, y))
                y += 15
            y += 8
            self.screen.blit(label.render("BLUE", True, BLUE), (x, y))
            y += 17
            for row in ("守住 14 回合", "溯源 / 封 IP / 重置 / 打补丁"):
                self.screen.blit(small.render(row, True, DIM), (x, y))
                y += 15
            return

        duel = self.duel
        world = duel.world
        color = RED if duel.side == "red" else BLUE
        self.screen.blit(body.render(f"{duel.side.upper()} / {world.name}", True, color), (x, y))
        y += 18
        self.screen.blit(
            small.render(
                f"ROUND {min(duel.round, duel.max_rounds)}/{duel.max_rounds} · {duel.difficulty.upper()}",
                True,
                FAINT,
            ),
            (x, y),
        )
        y += 22

        self.screen.blit(label.render("GOAL", True, FAINT), (x, y))
        y += 17
        goals = (
            ("拿齐 WEB / DB 两个 flag", "别让怀疑度到 100%")
            if duel.side == "red"
            else ("守住 14 回合", "别让红队拿齐两个 flag")
        )
        for row in goals:
            self.screen.blit(small.render(f"· {row}", True, DIM), (x, y))
            y += 15
        y += 6

        self.screen.blit(label.render("FLAGS", True, FAINT), (x, y))
        y += 17
        for flag in world.duel_flags:
            got = flag["id"] in world.captured_flags
            mark = "[x]" if got else "[ ]"
            self.screen.blit(small.render(f"{mark} {flag['id']}  {flag.get('host', '')}", True, ACCENT if got else DIM), (x, y))
            y += 15
        self.screen.blit(
            small.render(
                "EXFIL " + ("DONE" if world.exfiltrated else ("READY" if world.flags_count >= world.flags_total else "PENDING")),
                True,
                ACCENT if world.exfiltrated else (AMBER if world.flags_count >= world.flags_total else DIM),
            ),
            (x, y),
        )
        y += 15
        if duel.side == "red":
            tools = f"proxy {world.proxy_charges}/2  wipe {world.wipe_charges}/1"
        else:
            tools = f"egress {world.egress_charges}/1  honeypot {world.honeypot_charges}/1"
        self.screen.blit(small.render(tools, True, FAINT), (x, y))
        y += 18

        self.screen.blit(label.render("DETECTION", True, FAINT), (x, y))
        y += 16
        bar = pygame.Rect(x, y, width, 6)
        pygame.draw.rect(self.screen, (18, 36, 26), bar)
        ratio = world.detection / 100
        bar_color = ACCENT if ratio < 0.6 else (AMBER if ratio < 0.85 else RED)
        pygame.draw.rect(self.screen, bar_color, (bar.x, bar.y, int(bar.width * ratio), 6))
        y += 11
        self.screen.blit(small.render(f"{world.detection}%", True, bar_color), (x, y))
        y += 20

        self.screen.blit(label.render("BLUE TRACE", True, FAINT), (x, y))
        y += 16
        bar = pygame.Rect(x, y, width, 6)
        pygame.draw.rect(self.screen, (18, 36, 26), bar)
        pygame.draw.rect(self.screen, BLUE, (bar.x, bar.y, int(bar.width * world.blue_trace / 100), 6))
        y += 11
        self.screen.blit(small.render(f"{world.blue_trace}%", True, BLUE), (x, y))
        y += 20

        self.screen.blit(label.render("TARGETS", True, FAINT), (x, y))
        y += 16
        for host in world.hosts.values():
            tag = "EXT" if host.exposed else "INT"
            self.screen.blit(small.render(f"{host.host_id:<7} {host.ip:<15} {tag}", True, TEXT), (x, y))
            y += 15
        y += 6

        self.screen.blit(label.render("AI LAST ACTION", True, FAINT), (x, y))
        y += 16
        note = duel.last_ai or "等待红队动作"
        if duel.side == "blue":
            note = "红队 AI 活动：用 alerts / trace 取证"
        for row in text.wrap(note, small, width):
            self.screen.blit(small.render(row, True, AMBER), (x, y))
            y += 14

    def run(self) -> None:
        try:
            pygame.key.start_text_input()
        except pygame.error:
            pass
        focus_until = pygame.time.get_ticks() + 8000
        next_focus = 0
        while self.running:
            self.clock.tick(60)
            for event in pygame.event.get():
                self.handle_event(event)
            self._flush_pending_text()
            self.draw()
            now = pygame.time.get_ticks()
            if now < focus_until and now >= next_focus:
                _focus_window()
                next_focus = now + 250
        pygame.quit()


def _focus_window() -> None:
    """把 SDL 窗口拉回主屏并抢到前台（Windows 的前台锁需要 AttachThreadInput）。"""
    try:
        import ctypes
        from ctypes import wintypes

        handle = pygame.display.get_wm_info().get("window")
        if not handle:
            return
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32

        class RECT(ctypes.Structure):
            _fields_ = [
                ("left", wintypes.LONG),
                ("top", wintypes.LONG),
                ("right", wintypes.LONG),
                ("bottom", wintypes.LONG),
            ]

        rect = RECT()
        user32.GetWindowRect(handle, ctypes.byref(rect))
        width = max(1296, int(rect.right - rect.left))
        height = max(759, int(rect.bottom - rect.top))
        # 不要用 GetSystemMetrics 做居中：多显示器 / DPI 缩放下经常算到主屏外。
        # 固定拉回主屏左上角，窗口一定能看见。
        x, y = 40, 40
        user32.SetWindowPos(handle, 0, x, y, width, height, 0x0040)  # SWP_SHOWWINDOW
        # 临时置顶，避免窗口被控制台/编辑器盖住；抢到焦点后再取消置顶。
        user32.SetWindowPos(handle, -1, 0, 0, 0, 0, 0x0002 | 0x0001)  # TOPMOST, NOMOVE|NOSIZE
        user32.ShowWindow(handle, 9)  # SW_RESTORE
        user32.BringWindowToTop(handle)

        foreground = user32.GetForegroundWindow()
        if foreground != handle:
            # Windows 的前台锁：模拟一次 ALT 键，SetForegroundWindow 才会成功。
            user32.keybd_event(0x12, 0, 0, 0)
            user32.SetForegroundWindow(handle)
            user32.SetFocus(handle)
            user32.keybd_event(0x12, 0, 2, 0)
        user32.SwitchToThisWindow(handle, True)
        user32.SetWindowPos(handle, -2, 0, 0, 0, 0, 0x0002 | 0x0001)  # NOTOPMOST
    except Exception:
        pass


def main() -> int:
    import os

    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass
    os.environ.setdefault("SDL_VIDEO_CENTERED", "1")
    pygame.init()
    screen = pygame.display.set_mode((W, H))
    pygame.display.set_caption(f"{settings.GAME_TITLE} · 红蓝对抗 {settings.GAME_VERSION}")
    pygame.event.pump()
    for _ in range(3):
        _focus_window()
        pygame.time.delay(120)
    text.set_font_path(settings.find_chinese_font())
    App(screen).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
