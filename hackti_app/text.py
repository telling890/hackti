# -*- coding: utf-8 -*-
"""HACKTI 终端文字工具：字体、换行、截断。"""

from __future__ import annotations

import pygame

import settings

_FONT_PATH: str | None = None
_CACHE: dict[tuple[int, bool], pygame.font.Font] = {}


def set_font_path(path: object | None) -> None:
    global _FONT_PATH
    _FONT_PATH = str(path) if path else None
    _CACHE.clear()


def font(size: int, bold: bool = False) -> pygame.font.Font:
    key = (int(size), bool(bold))
    cached = _CACHE.get(key)
    if cached is not None:
        return cached
    if _FONT_PATH:
        try:
            item = pygame.font.Font(_FONT_PATH, int(size))
        except (OSError, pygame.error):
            item = pygame.font.Font(None, int(size))
    else:
        item = pygame.font.Font(None, int(size))
    try:
        item.set_bold(bool(bold))
    except pygame.error:
        pass
    _CACHE[key] = item
    return item


def wrap(text: str, f: pygame.font.Font, width: int) -> list[str]:
    lines: list[str] = []
    for paragraph in str(text).split("\n"):
        if not paragraph:
            lines.append("")
            continue
        current = ""
        for char in paragraph:
            trial = current + char
            if f.size(trial)[0] <= max(12, width) or not current:
                current = trial
            else:
                lines.append(current)
                current = char
        if current:
            lines.append(current)
    return lines or [""]


def ellipsize(text: str, f: pygame.font.Font, width: int) -> str:
    if f.size(text)[0] <= width:
        return text
    suffix = "…"
    while text and f.size(text + suffix)[0] > width:
        text = text[:-1]
    return text + suffix
