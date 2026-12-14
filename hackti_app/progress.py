# -*- coding: utf-8 -*-
"""HACKTI 进度：完成的合同、最佳得分、解锁。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import settings


class Progress:
    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path else settings.SAVE_DIR / "hackti_progress.json"
        self.completed: dict[str, int] = {}
        self.attempts: dict[str, int] = {}
        self.load()

    # ------------------------------------------------------------------
    def load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        completed = data.get("completed", {})
        if isinstance(completed, dict):
            for key, value in completed.items():
                try:
                    self.completed[str(key)] = int(value)
                except (TypeError, ValueError):
                    continue
        attempts = data.get("attempts", {})
        if isinstance(attempts, dict):
            for key, value in attempts.items():
                try:
                    self.attempts[str(key)] = int(value)
                except (TypeError, ValueError):
                    continue

    def save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(
                json.dumps(
                    {"version": 1, "completed": self.completed, "attempts": self.attempts},
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
        except OSError:
            pass

    # ------------------------------------------------------------------
    def is_completed(self, mission_id: str) -> bool:
        return mission_id in self.completed

    def best(self, mission_id: str) -> int:
        return int(self.completed.get(mission_id, 0))

    def is_unlocked(self, mission: dict[str, Any]) -> bool:
        required = mission.get("requires_any") or []
        if not required:
            return True
        return any(str(item) in self.completed for item in required)

    def record_attempt(self, mission_id: str) -> None:
        self.attempts[mission_id] = self.attempts.get(mission_id, 0) + 1
        self.save()

    def record_complete(self, mission_id: str, score: int) -> bool:
        old = self.completed.get(mission_id, 0)
        self.completed[mission_id] = max(int(score), int(old))
        self.attempts[mission_id] = self.attempts.get(mission_id, 0) + 1
        self.save()
        return int(score) > int(old)

    # ------------------------------------------------------------------
    def status_text(self, mission: dict[str, Any], missions: list[dict[str, Any]]) -> str:
        mission_id = str(mission.get("id", ""))
        if self.is_completed(mission_id):
            return f"CLEARED · best {self.best(mission_id)}"
        if self.is_unlocked(mission):
            return "OPEN"
        required = [str(item) for item in (mission.get("requires_any") or [])]
        names = [str(item.get("code", "?")) for item in missions if str(item.get("id")) in required]
        return f"LOCKED · clear {' / '.join(names)}"

    def sort_missions(self, missions: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return sorted(missions, key=lambda item: str(item.get("code", "")))
