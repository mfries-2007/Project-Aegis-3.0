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
