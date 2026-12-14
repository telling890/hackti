# -*- coding: utf-8 -*-
"""实战终端浮层：按 `~`（或 F2）打开的真实命令控制台。

界面只负责输入、回显和滚动；命令解析、证据、控制点全部在 systems/console.py。
"""

from __future__ import annotations

import pygame

import settings
from systems.console import Line
from systems.telemetry import FILE_SPECS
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

BANNER = [
    Line("实战终端 · Real Ops　（这不是装饰：每条命令都对应真实的取证或控制点）", "head"),
    Line("先输入 sensors 看可见性边界，再用 grep / tcpdump / dig / osqueryi 取证。", "dim"),
    Line("处置命令会花 AP：iptables / waf / edr / ad / dns / patch。", "dim"),
    Line("输入 help 看全部命令；man <命令> 看真实参数。", "hint"),
]


class ConsoleScreen:
    def __init__(self) -> None:
        self.visible = False
        self.lines: list[Line] = []
        self.input = ""
        self.history_index = -1
        self.scroll = 0
        self.rect = pygame.Rect(28, 20, 1224, 680)
        self._rows: list[tuple[str, str]] = []
        self._rows_key: tuple[int, int, int] | None = None
        self._max_scroll = 0

    # ------------------------------------------------------------------
    def reset(self) -> None:
        self.lines = list(BANNER)
        self.input = ""
        self.history_index = -1
        self.scroll = 0
        self._rows_key = None
        self._max_scroll = 0

    def open(self, game: "object") -> None:
        if not self.lines:
            self.reset()
        self.visible = True
        self.scroll = 0
        try:
            pygame.key.start_text_input()
            pygame.key.set_text_input_rect(
                pygame.Rect(self.rect.x + 24, self.rect.bottom - 58, self.rect.width - 48, 32)
            )
        except pygame.error:
            pass
        refresh = getattr(game.telemetry, "refresh", None)
        if callable(refresh):
            refresh()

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
        if not text:
            return
        self.lines.append(Line(f"hackti@lab:~$ {text}", "cmd"))
        try:
            output = game.console.run(text)
        except Exception as exc:  # 终端里出错也不能让整局崩
            output = [Line(f"终端异常：{type(exc).__name__}: {exc}", "err")]
        for line in output:
            if line.style == "clear":
                self.lines = []
                continue
            if line.style == "exit":
                self.close()
                return
            self.lines.append(line)
        if len(self.lines) > 800:
            self.lines = self.lines[-800:]
        self.scroll = 0
        self._rows_key = None
        # 让主界面上的指标/日志同步刷新
        try:
            game.action_panel.sync(game)
            game.log_panel._cache_key = None
        except Exception:
            pass

    # ------------------------------------------------------------------
    def _completion(self, game: "object") -> None:
        text = self.input
        if " " not in text:
            options = sorted(set(game.console.handlers) | set(game.console.aliases))
            matches = [item for item in options if item.startswith(text)]
        else:
            head, _, tail = text.rpartition(" ")
            options = list(FILE_SPECS) + [device_id for device_id in game.devices]
            matches = [item for item in options if item.startswith(tail)]
            if matches:
                self.input = head + " " + matches[0]
            return
        if matches:
            self.input = matches[0] if len(matches) == 1 else matches[0]
            if len(matches) > 1:
                self.lines.append(Line("  ".join(matches), "dim"))
                self._rows_key = None

    def handle_event(self, event: pygame.event.Event, game: "object") -> bool:
        if not self.visible:
            return False
        if event.type == pygame.KEYDOWN:
            if event.key in (pygame.K_ESCAPE, pygame.K_BACKQUOTE, pygame.K_F2):
                self.close()
                return True
            if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                self._submit(game)
                return True
            if event.key == pygame.K_BACKSPACE:
                self.input = self.input[:-1]
                return True
            if event.key == pygame.K_TAB:
                self._completion(game)
                return True
            if event.key == pygame.K_UP:
                self._history(-1, game)
                return True
            if event.key == pygame.K_DOWN:
                self._history(1, game)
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

    def _history(self, direction: int, game: "object") -> None:
        history = game.console.history
        if not history:
            return
        if self.history_index == -1:
            self.history_index = len(history)
        self.history_index = max(0, min(len(history) - 1, self.history_index + direction))
        self.input = history[self.history_index]

    # ------------------------------------------------------------------
    def _wrap(self, width: int) -> list[tuple[str, str]]:
        key = (len(self.lines), width, id(self.lines))
        if self._rows_key == key:
            return self._rows
        font = draw_utils.get_font(13)
        rows: list[tuple[str, str]] = []
        for line in self.lines:
            pieces = draw_utils.wrap_text(line.text, font, width)
            for piece in pieces:
                rows.append((piece, line.style))
        self._rows = rows
        self._rows_key = key
        return rows

    def draw(self, surface: pygame.Surface, game: "object") -> None:
        if not self.visible:
            return
        overlay = draw_utils.dim_surface(surface.get_size(), 210)
        surface.blit(overlay, (0, 0))
        pygame.draw.rect(surface, (9, 14, 22), self.rect, border_radius=10)
        pygame.draw.rect(surface, settings.ACCENT_DARK, self.rect, 1, border_radius=10)
        # 顶部标题
        title_font = draw_utils.get_font(15, True)
        surface.blit(title_font.render("实战终端 · Real Ops", True, settings.ACCENT), (self.rect.x + 24, self.rect.y + 14))
        info = (
            f"第 {game.turn} 回合 · AP {game.player.action_points} · 资金 ¥{game.player.funds} · "
            f"规则 {len(game.console.rules)} 条"
        )
        info_font = draw_utils.get_font(11)
        image = info_font.render(info, True, settings.TEXT_DIM)
        surface.blit(image, (self.rect.right - 24 - image.get_width(), self.rect.y + 17))
        surface.blit(
            info_font.render("传感器决定你能看到什么 · 工具决定你怎么看 · 控制点决定你能拦住什么", True, settings.TEXT_FAINT),
            (self.rect.x + 24, self.rect.y + 38),
        )
        pygame.draw.line(
            surface,
            settings.PANEL_BORDER,
            (self.rect.x + 18, self.rect.y + 60),
            (self.rect.right - 18, self.rect.y + 60),
        )

        body = pygame.Rect(self.rect.x + 24, self.rect.y + 68, self.rect.width - 48, self.rect.height - 150)
        font = draw_utils.get_font(13)
        line_h = 19
        rows = self._wrap(body.width - 8)
        visible_rows = max(1, body.height // line_h)
        total = len(rows)
        self._max_scroll = max(0, total - visible_rows)
        self.scroll = max(0, min(self._max_scroll, self.scroll))
        start = max(0, total - visible_rows - self.scroll)
        surface.set_clip(body)
        y = body.y
        for text, style in rows[start : start + visible_rows]:
            color = STYLE_COLORS.get(style, settings.TEXT)
            image = font.render(text, True, color)
            surface.blit(image, (body.x, y))
            y += line_h
        surface.set_clip(None)

        # 滚动条
        if self._max_scroll > 0:
            track = pygame.Rect(self.rect.right - 14, body.y, 3, body.height)
            pygame.draw.rect(surface, (28, 40, 56), track, border_radius=2)
            ratio = visible_rows / max(1, total)
            thumb_h = max(18, int(body.height * ratio))
            pos = 1.0 - (self.scroll / max(1, self._max_scroll))
            thumb_y = body.y + int((body.height - thumb_h) * pos)
            pygame.draw.rect(surface, settings.ACCENT_DARK, (track.x, thumb_y, 3, thumb_h), border_radius=2)

        # 输入行
        input_rect = pygame.Rect(self.rect.x + 20, self.rect.bottom - 64, self.rect.width - 40, 34)
        pygame.draw.rect(surface, (12, 19, 29), input_rect, border_radius=6)
        pygame.draw.rect(surface, settings.ACCENT if self.input else settings.PANEL_BORDER, input_rect, 1, border_radius=6)
        prompt_font = draw_utils.get_font(13, True)
        prompt = "hackti@lab:~$"
        surface.blit(prompt_font.render(prompt, True, settings.GREEN), (input_rect.x + 10, input_rect.y + 9))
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
        hint = "回车执行 · Tab 补全 · ↑↓ 历史 · PgUp/PgDn 滚动 · Esc 关闭"
        hint_image = info_font.render(hint, True, settings.TEXT_FAINT)
        surface.blit(hint_image, (input_rect.x + 4, input_rect.bottom + 6))

    def update(self, dt: float) -> None:
        return None
