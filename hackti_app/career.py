# -*- coding: utf-8 -*-
"""HACKTI 生涯记录：积分、段位、连胜。只存在本地。"""

from __future__ import annotations

import json
from pathlib import Path

import settings

RANKS = (
    (0, "SCRIPT KIDDIE"),
    (250, "OPERATOR"),
    (600, "SPECIALIST"),
    (1000, "RED TEAM LEAD"),
    (1600, "GHOST"),
)


class Career:
    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path else settings.SAVE_DIR / "hackti_career.json"
        self.points = 0
        self.wins = 0
        self.losses = 0
        self.streak = 0
        self.best_streak = 0
        self.matches = 0
        self.load()

    def load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        for key in ("points", "wins", "losses", "streak", "best_streak", "matches"):
            try:
                setattr(self, key, int(data.get(key, 0)))
            except (TypeError, ValueError):
                setattr(self, key, 0)

    def save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "points": self.points,
                        "wins": self.wins,
                        "losses": self.losses,
                        "streak": self.streak,
                        "best_streak": self.best_streak,
                        "matches": self.matches,
                    },
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
        except OSError:
            pass

    # ------------------------------------------------------------------
    @property
    def rank(self) -> str:
        current = RANKS[0][1]
        for threshold, name in RANKS:
            if self.points >= threshold:
                current = name
        return current

    @property
    def next_rank(self) -> tuple[str, int] | None:
        for threshold, name in RANKS:
            if self.points < threshold:
                return name, threshold - self.points
        return None

    def record(self, win: bool, difficulty: str = "normal") -> int:
        self.matches += 1
        if win:
            self.wins += 1
            self.streak += 1
            self.best_streak = max(self.best_streak, self.streak)
            delta = 30
            if difficulty == "hard":
                delta += 10
            elif difficulty == "easy":
                delta -= 5
        else:
            self.losses += 1
            self.streak = 0
            delta = -15
        self.points = max(0, self.points + delta)
        self.save()
        return delta

    def summary(self) -> str:
        return (
            f"{self.rank} · {self.points} pts · "
            f"{self.wins}W/{self.losses}L · streak {self.streak}"
        )
