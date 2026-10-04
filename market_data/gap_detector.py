"""Candle continuity gap detector for historical data validation.

Scans candle JSON files in data/candles/<symbol>/<resolution>.json and reports
missing intervals where consecutive candles are not separated by exactly one
resolution period. This addresses the continuity gaps documented in Progress.md.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

logger = logging.getLogger(__name__)

RESOLUTION_SECONDS: dict[str, int] = {
    "1m": 60,
    "5m": 300,
    "15m": 900,
    "1h": 3600,
    "4h": 14400,
    "1d": 86400,
}


@dataclass
class GapRecord:
    """A single detected gap between two consecutive candles."""

    symbol: str
    resolution: str
    gap_start: int
    gap_end: int
    expected_interval: int
    actual_interval: int
    missing_candles: int


@dataclass
class GapReport:
    """Aggregate gap analysis results for one or more candle files."""

    total_files_scanned: int = 0
    total_candles_examined: int = 0
    total_gaps_found: int = 0
    total_missing_candles: int = 0
    gaps: list[GapRecord] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def is_clean(self) -> bool:
        return len(self.gaps) == 0 and len(self.errors) == 0

    def summary(self) -> str:
        lines = [
            f"Files scanned: {self.total_files_scanned}",
            f"Candles examined: {self.total_candles_examined}",
            f"Gaps found: {self.total_gaps_found}",
            f"Total missing candles: {self.total_missing_candles}",
        ]
        if self.errors:
            lines.append(f"Errors: {len(self.errors)}")
            for err in self.errors:
                lines.append(f"  - {err}")
        if self.gaps:
            lines.append("Gap details:")
            for g in self.gaps:
                lines.append(
                    f"  {g.symbol}/{g.resolution}: "
                    f"{g.gap_start} -> {g.gap_end} "
                    f"(missing {g.missing_candles} candles, "
                    f"expected {g.expected_interval}s, got {g.actual_interval}s)"
                )
        return "\n".join(lines)


def _parse_resolution(resolution_str: str) -> int | None:
    """Convert a resolution string like '1m', '5m', '15m' to seconds."""
    clean = resolution_str.replace(".json", "")
    return RESOLUTION_SECONDS.get(clean)


def detect_gaps_in_candles(
    candles: Sequence[dict],
    symbol: str,
    resolution: str,
    tolerance_factor: float = 1.5,
) -> list[GapRecord]:
    """Detect time gaps in a sorted sequence of candle dicts.

    Args:
        candles: List of dicts with at least a 'time' key (epoch seconds).
        symbol: Trading pair identifier (e.g., 'BTCUSD').
        resolution: Timeframe string (e.g., '1m', '5m', '15m').
        tolerance_factor: Multiplier on expected interval before flagging a gap.
            Default 1.5 means any interval > 1.5x expected is flagged.

    Returns:
        List of GapRecord instances for each detected discontinuity.
    """
    expected_seconds = _parse_resolution(resolution)
    if expected_seconds is None:
        logger.warning("Unknown resolution '%s' for %s, skipping", resolution, symbol)
        return []

    if len(candles) < 2:
        return []

    threshold = int(expected_seconds * tolerance_factor)
    gaps: list[GapRecord] = []

    for i in range(1, len(candles)):
        prev_time = candles[i - 1].get("time")
        curr_time = candles[i].get("time")

        if prev_time is None or curr_time is None:
            continue

        actual_interval = curr_time - prev_time

        if actual_interval > threshold:
            missing = max(1, (actual_interval // expected_seconds) - 1)
            gaps.append(
                GapRecord(
                    symbol=symbol,
                    resolution=resolution,
                    gap_start=prev_time,
                    gap_end=curr_time,
                    expected_interval=expected_seconds,
                    actual_interval=actual_interval,
                    missing_candles=missing,
                )
            )
        elif actual_interval <= 0:
            # Duplicate or out-of-order timestamps
            gaps.append(
                GapRecord(
                    symbol=symbol,
                    resolution=resolution,
                    gap_start=prev_time,
                    gap_end=curr_time,
                    expected_interval=expected_seconds,
                    actual_interval=actual_interval,
                    missing_candles=0,
                )
            )

    return gaps


def scan_directory(
    data_dir: Path,
    symbols: Sequence[str] | None = None,
    resolutions: Sequence[str] | None = None,
    database=None,
) -> GapReport:
    """Scan the candle archive and report continuity gaps.

    READS SQLITE, NOT THE JSON FILES.

    Measured 2026-10-04, this machine:

        symbol   res     JSON rows    SQLite rows
        BTCUSD   15m            758           7,077
        BTCUSD   1m            3,138         138,865   <- 44x short
        BTCUSD   5m              689          21,231

    Every other symbol matched exactly, so the JSON archive is not
    uniformly abandoned -- it is stale for exactly one symbol, and that
    symbol is the one this project trades most. A gap report computed
    from the JSON would have declared BTCUSD's 1m series 3,138 bars
    long and reported it as massively discontinuous when the archive is
    in fact the complete record. Every other module already reads
    SQLite (`CandleService.load` -> `CandleDatabase.load`); this was the
    one reader still pointed at the backup copy.

    The JSON files remain a FALLBACK, for the case where SQLite is
    absent or unreadable -- which is the situation the archive exists
    for. A disagreement between the two is reported rather than
    silently resolved, because "which copy is right" is a question a
    human should answer once, not every run.

    Args:
        data_dir: Root data directory containing candles/ subdirectory.
        symbols: Optional filter; if None, scan all symbol directories.
        resolutions: Optional filter; if None, scan all resolution files.

    Returns:
        GapReport with aggregated findings.
    """
    report = GapReport()
    candles_root = data_dir / "candles"

    if not candles_root.is_dir():
        report.errors.append(f"Candles directory not found: {candles_root}")
        return report

    symbol_dirs = [
        d for d in candles_root.iterdir()
        if d.is_dir() and (symbols is None or d.name in symbols)
    ]

    for symbol_dir in sorted(symbol_dirs):
        symbol = symbol_dir.name
        json_files = [
            f for f in symbol_dir.glob("*.json")
            if resolutions is None or f.stem in resolutions
        ]

        for json_file in sorted(json_files):
            resolution = json_file.stem
            report.total_files_scanned += 1

            source = "sqlite"
            candles = None
            if database is not None:
                try:
                    candles = database.load(symbol, resolution)
                except Exception as exc:  # noqa: BLE001 - fall back
                    msg = (f"{symbol}/{resolution}: SQLite read failed "
                           f"({exc}); falling back to the JSON archive")
                    report.errors.append(msg)
                    logger.warning(msg)
                    candles = None

            if candles is None:
                source = "json"
                try:
                    with open(json_file, "r", encoding="utf-8") as fh:
                        candles = json.load(fh)
                except (json.JSONDecodeError, OSError) as exc:
                    msg = f"Failed to read {json_file}: {exc}"
                    report.errors.append(msg)
                    logger.error(msg)
                    continue

            if not isinstance(candles, list):
                report.errors.append(f"{json_file}: expected JSON array, got {type(candles).__name__}")
                continue

            report.total_candles_examined += len(candles)

            # Sort by time to handle out-of-order records
            sorted_candles = sorted(
                (c for c in candles if isinstance(c, dict) and "time" in c),
                key=lambda c: c["time"],
            )

            if source == "sqlite":
                try:
                    with open(json_file, "r", encoding="utf-8") as fh:
                        json_rows = json.load(fh)
                except (json.JSONDecodeError, OSError):
                    json_rows = None
                if isinstance(json_rows, list) and len(json_rows) != len(candles):
                    msg = (f"{symbol}/{resolution}: JSON archive holds "
                           f"{len(json_rows):,} candles but SQLite holds "
                           f"{len(candles):,}. Report is from SQLite; the "
                           f"JSON backup is stale.")
                    report.errors.append(msg)
                    logger.warning(msg)

            gaps = detect_gaps_in_candles(sorted_candles, symbol, resolution)
            report.gaps.extend(gaps)
            report.total_gaps_found += len(gaps)
            report.total_missing_candles += sum(g.missing_candles for g in gaps)

    return report


def run_report(data_dir: str | Path | None = None) -> GapReport:
    """Convenience entry point using default project data directory.

    Args:
        data_dir: Override data directory path. If None, resolves relative
            to this file's location at ../../data.

    Returns:
        GapReport ready for inspection or printing.
    """
    if data_dir is None:
        data_dir = Path(__file__).resolve().parent.parent / "data"
    else:
        data_dir = Path(data_dir)

    # SQLite is the primary archive; the JSON files are a BACKUP and
    # are stale for BTCUSD (measured 2026-10-04: 3,138 vs 138,865 rows
    # at 1m). Handing scan_directory the database is what makes the
    # report describe the candles the engine actually reads.
    database = None
    try:
        from storage.database.candle_database import CandleDatabase

        database = CandleDatabase()
    except Exception as exc:  # noqa: BLE001 - JSON fallback still works
        logger.warning("SQLite unavailable for gap scan (%s); "
                       "falling back to the JSON archive", exc)

    report = scan_directory(data_dir, database=database)
    logger.info("Gap detection complete:\n%s", report.summary())
    return report


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    result = run_report()
    print(result.summary())