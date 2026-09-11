"""Optional funding-goal persistence and progress calculations."""

import json
from pathlib import Path


class FundingGoalService:
    def __init__(self, path=None):
        self.path = Path(path or "data/funding_goal.json")
        self._goal = self._load()

    def _load(self):
        if not self.path.exists():
            return None
        with self.path.open("r", encoding="utf-8") as handle:
            value = json.load(handle)
        return value if value.get("target", 0) > 0 else None

    def set_goal(self, target, label="Funding goal"):
        target = float(target)
        if target <= 0:
            raise ValueError("Funding goal must be greater than zero")
        self._goal = {"target": target, "label": label.strip() or "Funding goal"}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("w", encoding="utf-8") as handle:
            json.dump(self._goal, handle, indent=2)
        return self._goal

    def clear_goal(self):
        self._goal = None
        if self.path.exists():
            self.path.unlink()

    def goal(self):
        return self._goal

    def progress(self, pnl):
        if self._goal is None:
            return None
        target = self._goal["target"]
        collected = float(pnl)
        return {
            **self._goal,
            "collected": collected,
            "remaining": max(0.0, target - collected),
            "percentage": max(0.0, min(100.0, collected / target * 100)),
        }


funding_goal_service = FundingGoalService()
