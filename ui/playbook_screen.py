# -*- coding: utf-8 -*-
"""技术台浮层：六种真实安全控制（SIEM 狩猎 / 沙箱 / EDR / WAF / IOC / MFA）。

界面只负责把 systems/playbook.py 里的定义画出来并转发点击；
能不能点、点了会发生什么，全部由 Game.use_technique 判定。
"""

from __future__ import annotations

import pygame

import settings
from ui import draw_utils
from ui.button import Button

ROW_H = 76
ROW_GAP = 6
PAD_X = 26
LIST_TOP = 104

LAYER_COLORS = {
    "情报": settings.PURPLE,
    "网络": settings.ACCENT,
    "主机": settings.YELLOW,
    "身份": settings.GREEN,
}


class PlaybookScreen:
    """按 T 打开的技术台。"""

    def __init__(self) -> None:
        self.visible = False
        self.rect = pygame.Rect(180, 56, 920, 636)
        self.close_button = Button(
            (self.rect.right - 164, self.rect.bottom - 52, 138, 36),
            "关闭（T）",
            style="primary",
        )
        self.buttons: list[tuple[Button, str]] = []
        self._signature: tuple[object, ...] | None = None
        self._rows: list[dict[str, object]] = []
        self.feedback: tuple[str, tuple[int, int, int], int] | None = None

    # ------------------------------------------------------------------
    def open(self) -> None:
        self.visible = True
        self._signature = None
        self.feedback = None

    def close(self) -> None:
        self.visible = False

    def show_feedback(self, text: str, color: tuple[int, int, int], duration_ms: int = 3200) -> None:
        self.feedback = (str(text), color, pygame.time.get_ticks() + duration_ms)

    def active_feedback(self) -> tuple[str, tuple[int, int, int]] | None:
        if self.feedback is None:
            return None
        text, color, deadline = self.feedback
        if pygame.time.get_ticks() >= deadline:
            self.feedback = None
            return None
        return text, color

    # ------------------------------------------------------------------
    def _sync(self, game: "object") -> None:
        rows = game.available_techniques()
        signature = (
            tuple((row["id"], row["enabled"], row["reason"]) for row in rows),
            int(game.player.action_points),
            int(game.player.funds),
        )
        if signature == self._signature:
            return
        self._signature = signature
        self._rows = rows
        self.buttons = []
        for index, row in enumerate(rows):
            rect = self._row_rect(index)
            button = Button(
                (rect.right - 108, rect.y + (ROW_H - 30) // 2, 92, 30),
                "执行",
                style="default",
                font_size=12,
                enabled=bool(row["enabled"]),
                tooltip_reason=str(row["reason"] or ""),
            )
            self.buttons.append((button, str(row["id"])))

    def _row_rect(self, index: int) -> pygame.Rect:
        return pygame.Rect(
            self.rect.x + PAD_X,
            self.rect.y + LIST_TOP + index * (ROW_H + ROW_GAP),
            self.rect.width - PAD_X * 2,
            ROW_H,
        )

    # ------------------------------------------------------------------
    def draw(self, surface: pygame.Surface, game: "object") -> None:
        if not self.visible:
            return
        self._sync(game)
        overlay = draw_utils.dim_surface(surface.get_size(), 205)
        surface.blit(overlay, (0, 0))
        pygame.draw.rect(surface, settings.PANEL_BG, self.rect, border_radius=12)
        pygame.draw.rect(surface, settings.ACCENT_DARK, self.rect, 1, border_radius=12)

        title = draw_utils.get_font(24, True)
        surface.blit(title.render("技术台 · 真实安全控制", True, settings.ACCENT), (self.rect.x + PAD_X, self.rect.y + 18))
        tiny = draw_utils.get_font(11)
        surface.blit(
            tiny.render(
                "先调查拿到证据，再选对那一层。选错层不报错、也不扣血——只是白花 AP 和资金，攻击照常推进。",
                True,
                settings.TEXT_DIM,
            ),
            (self.rect.x + PAD_X, self.rect.y + 52),
        )
        surface.blit(
            tiny.render(
                f"当前 AP {game.player.action_points} · 资金 ¥{game.player.funds} · 数字键 1–6 也能直接执行",
                True,
                settings.TEXT_FAINT,
            ),
            (self.rect.x + PAD_X, self.rect.y + 72),
        )
        pygame.draw.line(
            surface,
            settings.PANEL_BORDER,
            (self.rect.x + PAD_X, self.rect.y + LIST_TOP - 12),
            (self.rect.right - PAD_X, self.rect.y + LIST_TOP - 12),
        )

        name_font = draw_utils.get_font(15, True)
        meta_font = draw_utils.get_font(11)
        body_font = draw_utils.get_font(12)
        for index, row in enumerate(self._rows):
            rect = self._row_rect(index)
            enabled = bool(row["enabled"])
            if index % 2 == 0:
                pygame.draw.rect(surface, (20, 30, 44), rect, border_radius=6)
            pygame.draw.rect(surface, settings.PANEL_BORDER, rect, 1, border_radius=6)

            layer = str(row["layer"])
            layer_color = LAYER_COLORS.get(layer, settings.TEXT_DIM)
            pygame.draw.rect(surface, (26, 38, 56), (rect.x + 10, rect.y + 10, 44, 22), border_radius=4)
            chip = meta_font.render(layer, True, layer_color)
            surface.blit(chip, (rect.x + 10 + (44 - chip.get_width()) // 2, rect.y + 14))

            color = settings.TEXT if enabled else settings.TEXT_FAINT
            surface.blit(name_font.render(f"{index + 1}. {row['name']}", True, color), (rect.x + 66, rect.y + 10))
            meta = f"AP {row['ap']} · ¥{row['money']}"
            surface.blit(meta_font.render(meta, True, settings.YELLOW if enabled else settings.TEXT_FAINT), (rect.right - 220, rect.y + 13))
            surface.blit(body_font.render(str(row["summary"]), True, settings.TEXT_DIM), (rect.x + 66, rect.y + 34))
            hint = str(row["reason"]) if not enabled and row["reason"] else f"前置：{row['requirement']}"
            surface.blit(
                meta_font.render(
                    draw_utils.ellipsize(hint, meta_font, rect.width - 200),
                    True,
                    settings.ORANGE if not enabled else settings.TEXT_FAINT,
                ),
                (rect.x + 66, rect.y + 52),
            )

        for button, _tech_id in self.buttons:
            button.draw(surface, pygame.mouse.get_pos())

        feedback = self.active_feedback()
        if feedback is not None:
            text, color = feedback
            font = draw_utils.get_font(12, True)
            surface.blit(
                font.render(draw_utils.ellipsize(text, font, self.rect.width - 260), True, color),
                (self.rect.x + PAD_X, self.rect.bottom - 92),
            )

        self.close_button.draw(surface, pygame.mouse.get_pos())

    # ------------------------------------------------------------------
    def handle_event(self, event: pygame.event.Event, game: "object") -> bool:
        if not self.visible:
            return False
        if event.type == pygame.KEYDOWN:
            if event.key in (pygame.K_ESCAPE, pygame.K_t):
                self.close()
                return True
            digit_keys = {
                pygame.K_1: 0,
                pygame.K_2: 1,
                pygame.K_3: 2,
                pygame.K_4: 3,
                pygame.K_5: 4,
                pygame.K_6: 5,
            }
            if event.key in digit_keys:
                index = digit_keys[event.key]
                if index < len(self._rows):
                    self._execute(game, str(self._rows[index]["id"]))
                return True
        if self.close_button.handle_event(event):
            self.close()
            return True
        for button, tech_id in self.buttons:
            if button.handle_event(event):
                self._execute(game, tech_id)
                return True
        return event.type in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP, pygame.MOUSEWHEEL)

    def _execute(self, game: "object", tech_id: str) -> None:
        ok, message = game.use_technique(tech_id)
        self.show_feedback(message, settings.GREEN if ok else settings.ORANGE)
        self._signature = None

    def update(self, dt: float) -> None:
        self.close_button.update(dt)
        for button, _tech_id in self.buttons:
            button.update(dt)
