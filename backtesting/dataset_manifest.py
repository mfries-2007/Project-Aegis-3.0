"""Reproducible identity for a backtest input dataset."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path


def _json_hash(value) -> str:
    payload = json.dumps(
        value,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _git_revision() -> str | None:
    # CREATE_NO_WINDOW (0x08000000): without it, each `git` call from the
    # windowed (pythonw) app allocates a VISIBLE console — a source of the
    # operator's 2026-09-27 CMD-pop-up complaint during export writes.
    CREATE_NO_WINDOW = 0x08000000
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
            creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
        ).stdout.strip() or None
    except (OSError, subprocess.CalledProcessError):
        return None


def build_dataset_manifest(
    candles,
    symbol,
    resolution=None,
    source_path=None,
    exchange="Delta Exchange",
    timezone="UTC",
):
    """Build a compact, deterministic manifest for candle inputs.

    ``candles`` are hashed rather than embedded in the registry. A source file
    hash is included when a file path is available, while the normalized
    candle hash protects callers that load data from another source.
    """
    source = Path(source_path) if source_path else None
    manifest = {
        "symbol": str(symbol).upper() if symbol else None,
        "resolution": resolution,
        "exchange": exchange,
        "timezone": timezone,
        "candle_count": len(candles or []),
        "candle_hash": _json_hash(candles or []),
        "source_path": str(source.resolve()) if source and source.exists() else None,
        "source_hash": (
            hashlib.sha256(source.read_bytes()).hexdigest()
            if source and source.is_file()
            else None
        ),
        "code_revision": _git_revision(),
    }
    manifest["manifest_hash"] = _json_hash(manifest)
    return manifest


def dataset_identity(data) -> dict | None:
    """The candle set recorded in an export, or None when it was not recorded.

    `code_fingerprint` answers "which code produced this number?". This is
    the other half of the same question -- WHICH INPUT -- and it is the half
    that moves money silently: the 2026-10-13 XRP 30d re-run moved every
    figure (+12.6% expectancy) with the candle file while the code stood
    still, so a comparison that pins only the source hash blames the wrong
    cause.

    Returns None -- not an empty identity -- for an export that carries no
    `dataset_manifest`, because "no input recorded" and "an input whose hash
    is unknown" are the same failure and neither may read as comparable.
    """
    if not isinstance(data, dict):
        return None
    manifest = data.get("dataset_manifest")
    if not isinstance(manifest, dict):
        return None
    candle_hash = manifest.get("candle_hash")
    if not candle_hash:
        return None
    return {
        "candle_hash": candle_hash,
        "source_hash": manifest.get("source_hash"),
        "source_path": manifest.get("source_path"),
        "candle_count": manifest.get("candle_count"),
        "manifest_hash": manifest.get("manifest_hash"),
    }


def compare_datasets(reference, other) -> str:
    """Compare two dataset identities, the way compare_fingerprints does code.

    Returns one of:
      same-data          both read the same candles, so any difference
                         between the exports belongs to the code
      different-data     the candle hashes differ -- a different experiment,
                         not a code change, and not comparable
      unattributed-data  at least one side has no recorded input, so the
                         comparison is UNKNOWN rather than equal

    A differing `source_hash` with an equal `candle_hash` stays `same-data`:
    the parsed candles are identical, which is what the numbers were
    computed from, so the re-exported file bytes are not a different
    experiment.
    """
    if not reference or not other:
        return "unattributed-data"
    if reference.get("candle_hash") != other.get("candle_hash"):
        return "different-data"
    return "same-data"
