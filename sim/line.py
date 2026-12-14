# -*- coding: utf-8 -*-
"""终端输出行：引擎、Pygame 与测试共用。"""

from __future__ import annotations

from dataclasses import dataclass

STYLES = ("cmd", "out", "dim", "ok", "warn", "err", "hint", "head", "clear", "exit")


@dataclass
class Line:
    text: str = ""
    style: str = "out"
    artifact: str = ""


def out(text: str = "", style: str = "out", artifact: str = "") -> Line:
    return Line(str(text), style if style in STYLES else "out", artifact)
