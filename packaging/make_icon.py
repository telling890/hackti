# -*- coding: utf-8 -*-
"""生成 HACKTI 图标：黑底荧光绿 H_。运行：py -3.10 packaging/make_icon.py"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
ASSETS.mkdir(parents=True, exist_ok=True)
SCALE = 1024


def load_font(size: int) -> ImageFont.FreeTypeFont:
    for candidate in (
        "C:/Windows/Fonts/consolab.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/msyhbd.ttc",
    ):
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            continue
    return ImageFont.load_default()


def make() -> Image.Image:
    image = Image.new("RGBA", (SCALE, SCALE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((16, 16, SCALE - 16, SCALE - 16), radius=190, fill=(5, 8, 6, 255))
    draw.rounded_rectangle(
        (16, 16, SCALE - 16, SCALE - 16), radius=190, outline=(27, 58, 42, 255), width=10
    )
    for step in range(0, SCALE, 64):
        draw.line((64, step, SCALE - 64, step), fill=(14, 31, 23, 90), width=2)
        draw.line((step, 64, step, SCALE - 64), fill=(14, 31, 23, 90), width=2)
    font = load_font(520)
    word = "H_"
    box = draw.textbbox((0, 0), word, font=font)
    width = box[2] - box[0]
    height = box[3] - box[1]
    x = (SCALE - width) // 2 - box[0]
    y = (SCALE - height) // 2 - box[1]
    draw.text((x, y), word, font=font, fill=(61, 255, 139, 255))
    draw.line((200, 790, SCALE - 200, 790), fill=(43, 90, 64, 255), width=4)
    small = load_font(42)
    caption = "RED TEAM OPERATIONS"
    cbox = draw.textbbox((0, 0), caption, font=small)
    draw.text(((SCALE - (cbox[2] - cbox[0])) // 2, 820), caption, font=small, fill=(143, 185, 161, 255))
    return image


def main() -> None:
    image = make()
    image.resize((256, 256), Image.LANCZOS).save(ASSETS / "icon.png")
    image.save(
        ASSETS / "icon.ico",
        sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print("已生成 assets/icon.png 与 assets/icon.ico")


if __name__ == "__main__":
    main()
