# -*- coding: utf-8 -*-
"""HACKTI 全局配置。

本项目只做本地模拟：所有目标、账号、漏洞均为虚构，不连接真实网络。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


class DataError(Exception):
    """任务 / 场景数据损坏。"""


# ---------------------------------------------------------------------------
# 路径
# ---------------------------------------------------------------------------
def _is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def _bundle_dir() -> Path:
    if _is_frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    return Path(__file__).resolve().parent


def _app_dir() -> Path:
    if _is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


BASE_DIR = _bundle_dir()
APP_DIR = _app_dir()
DATA_DIR = BASE_DIR / "data"
SAVE_DIR = APP_DIR / "saves"
ASSET_DIR = BASE_DIR / "assets"
RANGE_FILE = DATA_DIR / "range_missions.json"

# ---------------------------------------------------------------------------
# 基本信息
# ---------------------------------------------------------------------------
GAME_TITLE = "HACKTI"
GAME_VERSION = "v1.0.0"

SCREEN_WIDTH = 1280
SCREEN_HEIGHT = 720
SCREEN_SIZE = (SCREEN_WIDTH, SCREEN_HEIGHT)
FPS = 60

# ---------------------------------------------------------------------------
# 配色：黑底荧光绿实验室
# ---------------------------------------------------------------------------
BG = (5, 8, 6)
BG_GRID = (11, 21, 16)
PANEL_BG = (8, 17, 13)
PANEL_BG_ALT = (11, 24, 18)
PANEL_HEADER = (14, 31, 23)
PANEL_BORDER = (27, 58, 42)
PANEL_BORDER_LIGHT = (43, 90, 64)
TEXT = (217, 255, 231)
TEXT_DIM = (143, 185, 161)
TEXT_FAINT = (91, 125, 104)
ACCENT = (61, 255, 139)
ACCENT_DARK = (15, 122, 67)
GREEN = (81, 224, 143)
YELLOW = (255, 209, 102)
ORANGE = (255, 154, 77)
RED = (255, 93, 108)
PURPLE = (177, 140, 255)
BLUE = (92, 200, 255)
WHITE = (255, 255, 255)
BLACK = (0, 0, 0)

# ---------------------------------------------------------------------------
# 字体
# ---------------------------------------------------------------------------
FONT_FILE_CANDIDATES = (
    "msyh.ttc",
    "msyh.ttf",
    "simhei.ttf",
    "simsun.ttc",
    "Deng.ttf",
    "NotoSansCJK-Regular.ttc",
    "SourceHanSansSC-Regular.otf",
)
FONT_KEYWORDS = ("msyh", "simhei", "simsun", "deng", "noto", "sourcehan", "wqy", "yahei")
FONT_FAMILY_CANDIDATES = (
    "microsoftyahei",
    "simhei",
    "notosanscjksc",
    "sourcehansanssc",
    "wenquanyimicrohei",
)


def _font_dirs() -> list[Path]:
    dirs: list[Path] = []
    windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot")
    if windir:
        dirs.append(Path(windir) / "Fonts")
    local_appdata = os.environ.get("LOCALAPPDATA")
    if local_appdata:
        dirs.append(Path(local_appdata) / "Microsoft" / "Windows" / "Fonts")
    dirs.append(Path("C:/Windows/Fonts"))
    result: list[Path] = []
    seen: set[str] = set()
    for directory in dirs:
        key = str(directory).lower()
        if key in seen:
            continue
        seen.add(key)
        try:
            if directory.is_dir():
                result.append(directory)
        except OSError:
            continue
    return result


def find_chinese_font() -> Path | None:
    """在 Windows 常见字体中寻找可用中文字体，找不到返回 None。"""
    dirs = _font_dirs()
    for directory in dirs:
        for filename in FONT_FILE_CANDIDATES:
            candidate = directory / filename
            try:
                if candidate.is_file():
                    return candidate
            except OSError:
                continue
    for directory in dirs:
        try:
            files = sorted(directory.glob("*.tt*"))
        except OSError:
            continue
        for candidate in files:
            if any(keyword in candidate.name.lower() for keyword in FONT_KEYWORDS):
                return candidate
    try:
        import pygame

        if not pygame.font.get_init():
            pygame.font.init()
        for family in FONT_FAMILY_CANDIDATES:
            path = pygame.font.match_font(family)
            if path:
                return Path(path)
    except Exception:
        pass
    return None
