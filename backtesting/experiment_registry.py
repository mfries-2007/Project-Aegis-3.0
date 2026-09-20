"""Immutable local registry for research experiments."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from core.paths import DATA_DIR


REGISTRY_DIR = DATA_DIR / "backtests" / "experiments"


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def register_experiment(
    *,
    manifest,
    symbol,
    mode,
    parameters=None,
    cost_model=None,
    result_summary=None,
    registry_dir=None,
):
    """Write one immutable experiment record and return its ID and path."""
    payload = {
        "experiment_id": uuid.uuid4().hex,
        "created_at": _timestamp(),
        "status": "COMPLETED",
        "symbol": symbol,
        "mode": mode,
        "dataset_manifest": manifest,
        "parameters": parameters or {},
        "cost_model": cost_model or {},
        "result_summary": result_summary or {},
    }
    target_dir = Path(registry_dir) if registry_dir else REGISTRY_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    path = target_dir / f"{payload['experiment_id']}.json"
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    return payload["experiment_id"], path
