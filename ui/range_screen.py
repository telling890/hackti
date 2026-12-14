# -*- coding: utf-8 -*-
"""红蓝靶场浮层：一个可以「像黑客一样打一遍」的终端。

界面只负责输入、回显和滚动；世界、命令、传感器全部在 sim/ 下。
"""

from __future__ import annotations

import pygame

import settings
from sim.engine import RangeEngine
from systems.console import Line
from ui import draw_utils

STYLE_COLORS = {
    "cmd": settings.ACCENT,
    "out": settings.TEXT,
    "dim": settings.TEXT_DIM,
    "ok": settings.GREEN,
    "warn": settings.ORANGE,
    "err": settings.RED,
    "hint": settings.YELLOW,
    "head": settings.ACCENT,
}

BRIEFING = [
    Line("红蓝靶场 · 夜间上传点", "head"),
    Line("这是一个会被你的命令真实改变的小世界：扫描、爆破、上传、命令执行、查库都会留下证据。", "dim"),
    Line("目标：10 个回合内拿到 DB-01 里的 flag。所有目标、账号、漏洞均为虚构，不连接真实网络。", "dim"),
    Line("先试：nmap -sV 203.0.113.10", "hint"),
    Line("打进去之后输入 persona blue，用同一套传感器看自己留下了什么，再试着拦住自己。", "hint"),
    Line("", "out"),
]


class RangeScreen:
    def __init__(self) -> None:
        self.visible = False
        self.engine: RangeEngine | None = None
        self.lines: list[Line] = []
        self.input = ""
        self.history_index = -1
        self.scroll = 0
        self.rect = pygame.Rect(24, 16, 1232, 688)
        self._rows: list[tuple[str, str]] = []
        self._rows_key: tuple[int, int, int] | None = None
        self._max_scroll = 0

    # ------------------------------------------------------------------
    def reset(self) -> None:
        self.engine = RangeEngine.load()
        world = self.engine.world
        self.lines = [
            Line(f"任务 {world.code} · {world.name}  [{world.difficulty}]", "head"),
        ]
        for row in world.briefing.splitlines():
            self.lines.append(Line(row, "dim" if row else "out"))
        self.lines.append(Line("missions 看全部任务；mission <id> 切换；help 看命令。", "hint"))
        self.lines.append(Line("", "out"))
        self.input = ""
        self.history_index = -1
        self.scroll = 0
        self._rows_key = None

    def open(self, game: "object") -> None:
        self.reset()
        self.visible = True
        try:
            pygame.key.start_text_input()
            pygame.key.set_text_input_rect(
                pygame.Rect(self.rect.x + 24, self.rect.bottom - 60, self.rect.width - 48, 32)
            )
        except pygame.error:
            pass

    def close(self) -> None:
        self.visible = False
        try:
            pygame.key.stop_text_input()
        except pygame.error:
            pass

    # ------------------------------------------------------------------
    def _submit(self, game: "object") -> None:
        text = self.input.strip()
        self.input = ""
        self.history_index = -1
        if not text or self.engine is None:
            return
        self.lines.append(Line(f"{self.engine.prompt} {text}", "cmd"))
        for line in self.engine.run(text):
            if line.style == "clear":
                self.lines = []
                continue
            if line.style == "exit":
                self.close()
                return
            self.lines.append(line)
        if len(self.lines) > 900:
            self.lines = self.lines[-900:]
        self.scroll = 0
        self._rows_key = None

    def _completion(self) -> None:
        if self.engine is None:
            return
        value = self.input
        words = value.split(" ")
        if len(words) <= 1:
            options = sorted(self.engine.handlers) + sorted(self.engine.aliases)
            matches = [item for item in options if item.startswith(value)]
        else:
            matches = []
        if matches:
            self.input = matches[0] + (" " if len(words) == 1 else "")
            if len(matches) > 1:
                self.lines.append(Line("  ".join(matches), "dim"))
                self._rows_key = None

    def handle_event(self, event: pygame.event.Event, game: "object") -> bool:
        if not self.visible:
            return False
        if event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                self.close()
                return True
            if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                self._submit(game)
                return True
            if event.key == pygame.K_BACKSPACE:
                self.input = self.input[:-1]
                return True
            if event.key == pygame.K_TAB:
                self._completion()
                return True
            if event.key == pygame.K_UP:
                self._history(-1)
                return True
            if event.key == pygame.K_DOWN:
                self._history(1)
                return True
            if event.key == pygame.K_PAGEUP:
                self.scroll += 8
                return True
            if event.key == pygame.K_PAGEDOWN:
                self.scroll = max(0, self.scroll - 8)
                return True
            if event.key == pygame.K_l and (event.mod & pygame.KMOD_CTRL):
                self.lines = []
                self._rows_key = None
                return True
        if event.type == pygame.TEXTINPUT:
            if event.text and event.text.isprintable():
                self.input += event.text
            return True
        if event.type == pygame.MOUSEWHEEL:
            self.scroll = max(0, min(self._max_scroll, self.scroll + int(event.y) * 3))
            return True
        return event.type in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP, pygame.MOUSEMOTION)

    def _history(self, direction: int) -> None:
        if self.engine is None or not self.engine.history:
            return
        if self.history_index == -1:
            self.history_index = len(self.engine.history)
        self.history_index = max(0, min(len(self.engine.history) - 1, self.history_index + direction))
        self.input = self.engine.history[self.history_index]

    # ------------------------------------------------------------------
    def _wrap(self, width: int) -> list[tuple[str, str]]:
        key = (len(self.lines), width, id(self.lines))
        if self._rows_key == key:
            return self._rows
        font = draw_utils.get_font(13)
        rows: list[tuple[str, str]] = []
        for line in self.lines:
            for piece in draw_utils.wrap_text(line.text, font, width):
                rows.append((piece, line.style))
        self._rows = rows
        self._rows_key = key
        return rows

    def draw(self, surface: pygame.Surface, game: "object") -> None:
        if not self.visible or self.engine is None:
            return
        world = self.engine.world
        overlay = draw_utils.dim_surface(surface.get_size(), 220)
        surface.blit(overlay, (0, 0))
        pygame.draw.rect(surface, (8, 13, 21), self.rect, border_radius=10)
        pygame.draw.rect(surface, settings.ACCENT_DARK, self.rect, 1, border_radius=10)

        title_font = draw_utils.get_font(15, True)
        surface.blit(
            title_font.render(
                f"红蓝靶场 · {world.code} {world.name}  [{world.difficulty}]",
                True,
                settings.ACCENT,
            ),
            (self.rect.x + 24, self.rect.y + 12),
        )
        info_font = draw_utils.get_font(11)
        if world.flag_read:
            status = "FLAG 已拿到"
            color = settings.GREEN
        elif world.tick > world.max_ticks:
            status = "回合用尽"
            color = settings.ORANGE
        else:
            status = f"回合 {world.tick}/{world.max_ticks} · {world.clock} · 告警 {len(world.alerts)}"
            color = settings.TEXT_DIM
        info = f"{status} · 身份 {world.persona} · shell {world.shell_host}"
        image = info_font.render(info, True, color)
        surface.blit(image, (self.rect.right - 24 - image.get_width(), self.rect.y + 15))
        surface.blit(
            info_font.render(
                "同一个世界：红队的动作写进世界，蓝队从传感器里看见；控制点改的是世界，不是文案。",
                True,
                settings.TEXT_FAINT,
            ),
            (self.rect.x + 24, self.rect.y + 38),
        )
        pygame.draw.line(
            surface,
            settings.PANEL_BORDER,
            (self.rect.x + 18, self.rect.y + 58),
            (self.rect.right - 18, self.rect.y + 58),
        )

        body = pygame.Rect(self.rect.x + 24, self.rect.y + 66, self.rect.width - 48, self.rect.height - 150)
        font = draw_utils.get_font(13)
        line_h = 19
        rows = self._wrap(body.width - 8)
        visible = max(1, body.height // line_h)
        total = len(rows)
        self._max_scroll = max(0, total - visible)
        self.scroll = max(0, min(self._max_scroll, self.scroll))
        start = max(0, total - visible - self.scroll)
        surface.set_clip(body)
        y = body.y
        for text, style in rows[start : start + visible]:
            surface.blit(font.render(text, True, STYLE_COLORS.get(style, settings.TEXT)), (body.x, y))
            y += line_h
        surface.set_clip(None)

        if self._max_scroll > 0:
            track = pygame.Rect(self.rect.right - 14, body.y, 3, body.height)
            pygame.draw.rect(surface, (28, 40, 56), track, border_radius=2)
            ratio = visible / max(1, total)
            thumb_h = max(18, int(body.height * ratio))
            pos = 1.0 - (self.scroll / max(1, self._max_scroll))
            thumb_y = body.y + int((body.height - thumb_h) * pos)
            pygame.draw.rect(surface, settings.ACCENT_DARK, (track.x, thumb_y, 3, thumb_h), border_radius=2)

        input_rect = pygame.Rect(self.rect.x + 20, self.rect.bottom - 66, self.rect.width - 40, 34)
        pygame.draw.rect(surface, (12, 19, 29), input_rect, border_radius=6)
        pygame.draw.rect(
            surface,
            settings.ACCENT if self.input else settings.PANEL_BORDER,
            input_rect,
            1,
            border_radius=6,
        )
        prompt_font = draw_utils.get_font(13, True)
        prompt = self.engine.prompt
        prompt_color = settings.PURPLE if world.persona == "blue" else settings.GREEN
        surface.blit(prompt_font.render(prompt, True, prompt_color), (input_rect.x + 10, input_rect.y + 9))
        prompt_width = prompt_font.size(prompt)[0]
        value_font = draw_utils.get_font(13)
        value = draw_utils.ellipsize(self.input, value_font, input_rect.width - prompt_width - 40)
        surface.blit(value_font.render(value, True, settings.TEXT), (input_rect.x + 18 + prompt_width, input_rect.y + 9))
        if (pygame.time.get_ticks() // 500) % 2 == 0:
            caret_x = input_rect.x + 18 + prompt_width + value_font.size(value)[0]
            pygame.draw.line(
                surface,
                settings.ACCENT,
                (caret_x, input_rect.y + 8),
                (caret_x, input_rect.bottom - 8),
            )
        hint = "help · nmap/gobuster/hydra/ssh/curl/mysql · persona blue · trace · debrief · Esc 退出"
        surface.blit(info_font.render(hint, True, settings.TEXT_FAINT), (input_rect.x + 4, input_rect.bottom + 6))

    def update(self, dt: float) -> None:
        return None
