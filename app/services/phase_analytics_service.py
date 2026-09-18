"""
Phase analytics — the report registry behind the terminal analytics panel.

One service owns every phase report so the GUI, the worker, and future
phases share a single extension point:

    phase 8 : paper-trading validation (paper_trading.validation)
    phase 9 : learning evidence + chronological model walk-forward
    phase 10: statistical validation (min-sample + Wilson + OOS gates)
    phase 11: automation reliability (planned — placeholder)
    phase 12: live-readiness review (planned — placeholder)
    phase 13: pilot telemetry (planned — placeholder)

Later phases add reports by implementing `build()` and registering
themselves in PHASE_REPORTS — no widget changes required. All builders
are read-only over stored data; none touch live decision thresholds.
"""

from dataclasses import dataclass, field
from typing import Dict, List


@dataclass
class PhaseReport:
    phase: int
    title: str
    description: str
    builder: object                  # callable -> report dict, or None
    status: str = "ACTIVE"           # PLANNED when no builder exists yet

    def build(self):
        if self.builder is None:
            return {
                "planned": True,
                "phase": self.phase,
                "title": self.title,
                "note": (
                    "Report opens once this phase's work begins; the panel "
                    "slot is already wired."
                ),
            }
        return self.builder()


# -------------------------------------------------
# Phase report builders
# -------------------------------------------------

def _phase8_report():
    from paper_trading.engine import PaperTradingEngine

    engine = PaperTradingEngine()
    return engine.validation_report()


def _phase9_report():
    from learning.database import LearningDatabase
    from learning.evidence import build_evidence

    database = LearningDatabase()
    database.ingest_all()
    return build_evidence(database.load_all())


def _phase10_report():
    from learning.database import LearningDatabase
    from learning.statistical_validation import (
        build_statistical_validation,
    )

    database = LearningDatabase()
    database.ingest_all()
    return build_statistical_validation(database.load_all())


def _phase_memory_report():
    """Nightly strategy memory: verdicts, trends, paused list.

    Read-only: builds the current snapshot in memory (comparing against
    the last STORED nightly snapshot for trends) without appending to
    the memory file — only the nightly chain appends, one per night.
    """

    from learning.database import LearningDatabase
    from learning.memory import build_memory, load_memory

    database = LearningDatabase()
    snapshot = build_memory(database.load_all())
    snapshots = load_memory()
    snapshot["snapshot_count"] = len(snapshots)
    if snapshots:
        snapshot["first_snapshot_at"] = snapshots[0].get(
            "generated_at"
        )
    return snapshot


PHASE_REPORTS: Dict[int, PhaseReport] = {
    report.phase: report
    for report in [
        PhaseReport(
            phase=8,
            title="Paper Trading Validation",
            description=(
                "Exit criteria: source separation, win-rate target, "
                "expectancy, risk gates"
            ),
            builder=_phase8_report,
        ),
        PhaseReport(
            phase=9,
            title="AI Learning Evidence",
            description=(
                "Strategy|regime evidence with validation gates and "
                "chronological model walk-forward (OOS)"
            ),
            builder=_phase9_report,
        ),
        PhaseReport(
            phase=10,
            title="Statistical Validation",
            description=(
                "Min-sample + 95% Wilson lower-bound + out-of-sample "
                "stability gates over strategy evidence"
            ),
            builder=_phase10_report,
        ),
        PhaseReport(
            phase=11,
            title="Live Decision Support",
            description="Planned: human-in-the-loop decision review",
            builder=None,
            status="PLANNED",
        ),
        PhaseReport(
            phase=12,
            title="Controlled Pilot",
            description="Planned: small-size live telemetry",
            builder=None,
            status="PLANNED",
        ),
        PhaseReport(
            phase=13,
            title="Nightly Strategy Memory",
            description=(
                "Per-strategy trends, nightly verdicts "
                "(keep/pause/accumulate), and the live pause list"
            ),
            builder=_phase_memory_report,
        ),
    ]
}


def available_phases() -> List[int]:
    return sorted(PHASE_REPORTS)


def build_phase_report(phase: int) -> Dict:
    """Build one phase report; unknown phases raise KeyError."""
    return PHASE_REPORTS[phase].build()


def phase_metadata() -> List[Dict]:
    """Panel metadata for every registered phase."""
    return [
        {
            "phase": report.phase,
            "title": report.title,
            "description": report.description,
            "status": report.status,
        }
        for report in (PHASE_REPORTS[phase] for phase in available_phases())
    ]


class PhaseAnalyticsService:
    """Facade the GUI and worker call; builds reports on demand."""

    def __init__(self):
        self._last_error = None

    def metadata(self) -> List[Dict]:
        return phase_metadata()

    def report(self, phase: int) -> Dict:
        try:
            report = build_phase_report(phase)
            self._last_error = None
            return report
        except Exception as error:  # panel must survive builder failures
            self._last_error = str(error)
            return {
                "error": str(error),
                "phase": phase,
                "note": "report build failed; see logs",
            }

    def last_error(self):
        return self._last_error


phase_analytics_service = PhaseAnalyticsService()
