# -*- coding: utf-8 -*-
"""HACKTI · 红队行动 程序入口。

用法：
    python main.py
    python main.py --selftest     # 只检查任务数据，不开窗口
"""

from __future__ import annotations

import argparse
import os
import sys


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="HACKTI：红队行动（所有目标与账号均为虚构）")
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


if __name__ == "__main__":
    sys.exit(main())
