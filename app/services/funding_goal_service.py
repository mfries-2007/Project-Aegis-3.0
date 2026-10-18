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
        # Everything except the two edited fields survives. The toolbar's
        # "Funding goal" dialog rewrites the target and label, and the rung
        # ladder lives in the same file: rebuilding the dict from scratch
        # deletes the ladder the first time anyone sets a target.
        kept = {
            key: value
            for key, value in (self._goal or {}).items()
            if key not in ("target", "label")
        }
        self._goal = {
            "target": target,
            "label": label.strip() or "Funding goal",
            **kept,
        }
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

    def rungs(self):
        """The ordered funding rungs from the goal file, or [] if unset.

        Order is the file's order; the file is written cheapest-first, and
        each rung's `cumulative` is the total needed to have bought it and
        everything before it. Entries missing that figure are skipped
        rather than raising, because this feeds a GUI panel.
        """
        if self._goal is None:
            return []
        rungs = self._goal.get("rungs") or []
        return [
            rung
            for rung in rungs
            if isinstance(rung, dict) and rung.get("cumulative") is not None
        ]

    def next_rung(self, collected):
        """The first rung `collected` has not yet covered, with progress.

        Coverage is measured against `cumulative`, not `cost`: rungs are
        funded in order, so the second is paid for from the balance that
        already contains the first. Returns None when there is no ladder or
        every rung is funded.
        """
        try:
            collected = float(collected)
        except (TypeError, ValueError):
            return None
        for rung in self.rungs():
            cumulative = float(rung["cumulative"])
            if collected < cumulative:
                return {
                    **rung,
                    "progress_percentage": max(
                        0.0, min(100.0, collected / cumulative * 100)
                    ),
                }
        return None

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
            # The ladder travels with the goal, so the panel can name the
            # rung being funded instead of showing one distant number.
            "next_rung": self.next_rung(collected),
        }


funding_goal_service = FundingGoalService()
