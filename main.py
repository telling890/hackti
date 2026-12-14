# -*- coding: utf-8 -*-
"""HACKTI · 红蓝对抗 程序入口。

用法：
    python main.py
    python main.py --selftest     # 只检查任务数据，不开窗口
"""

from __future__ import annotations

import argparse
import os
import sys


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="HACKTI：红蓝对抗（所有目标与账号均为虚构）")
    parser.add_argument("--selftest", action="store_true", help="只检查任务数据后退出")
    args = parser.parse_args(argv)

    if args.selftest:
        from sim.world import load_missions

        missions = load_missions()
        print(f"[自检] 通过：任务 {len(missions)} 个，主机 {sum(len(item.get('hosts', [])) for item in missions)} 台")
        return 0

    os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
    from hackti_app.app import main as run_app

    return run_app()


def _fatal() -> int:
    import traceback

    detail = traceback.format_exc()
    try:
        import settings

        log = settings.SAVE_DIR / "error.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(detail, encoding="utf-8")
    except Exception:
        log = None
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(
            0,
            f"HACKTI 启动失败：\n\n{detail[-1200:]}\n\n日志：{log}",
            "HACKTI",
            0x10,
        )
    except Exception:
        pass
    return 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception:
        sys.exit(_fatal())
