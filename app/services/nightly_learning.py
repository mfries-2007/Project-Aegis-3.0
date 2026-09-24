"""
Nightly learning maintenance.

Runs the learning pipeline in-process (ingest, stats, train, evidence
save) so the evidence table is current after every app session. Called
automatically on application shutdown (app.application) and runnable by
hand with `python -m app.services.nightly_learning`.

In-process, not subprocess: the packaged exe has no python.exe, so this
is the only approach that works identically in dev and in the build.
"""

import json
import sys
from datetime import datetime, timezone

from core.paths import LOG_DIR

LOG_FILE = LOG_DIR / "learning_nightly.log"


def run_nightly_learning(database=None, log_path=LOG_FILE, train=True):
    """
    Run ingest + stats + (optional) train + evidence save.

    Returns a summary dict; never raises — callers (the shutdown hook)
    must not break app exit, and a failed run is logged instead.
    """
    result = {"ok": False, "added": 0, "duplicate": 0, "skipped": 0}
    try:
        from learning.database import LearningDatabase

        db = database or LearningDatabase()
        summary = db.ingest_all()
        result.update(
            {
                "added": summary.get("added", 0),
                "duplicate": summary.get("duplicate", 0),
                "skipped": summary.get("skipped", 0),
            }
        )

        stats = db.stats()
        result["trades"] = stats.get("trades")
        result["win_rate"] = stats.get("win_rate")

        try:
            from learning.model_trainer import train_nightly

            model_report = train_nightly(database=db)
            result["model_rows"] = model_report.get("eligible_rows", 0)
            result["model_oos_auc"] = model_report.get("oos_auc")
            result["model_ship"] = model_report.get("ship", False)
            if model_report.get("ship"):
                result["model_status"] = "model updated"
            else:
                result["model_status"] = "model kept"
                reasons = model_report.get("ship_reasons") or [
                    model_report.get("skipped", "gates not met")
                ]
                result["model_status"] += f" ({'; '.join(reasons)})"
        except Exception as error:  # noqa: BLE001 - train is best-effort
            result["model_error"] = str(error)

        if train:
            from learning.training import train_and_save

            report = train_and_save()
            result["trained_rows"] = report.get("rows", 0)

        try:
            from learning.evidence import build_evidence, save_evidence

            evidence = build_evidence(db.load_all())
            result["evidence_path"] = str(save_evidence(evidence))
        except Exception as error:  # noqa: BLE001 - evidence is best-effort
            result["evidence_error"] = str(error)

        try:
            from learning.memory import build_memory, save_memory

            snapshot = build_memory(db.load_all())
            result["memory_path"] = str(save_memory(snapshot))
            result["paused_strategies"] = snapshot.get("paused", [])
            result["verdict_changes"] = snapshot.get(
                "verdict_changes", []
            )
            result["trend_summary"] = [
                f"{name} {'+' if change['expectancy_delta'] >= 0 else ''}"
                f"{change['expectancy_delta']:.4f}"
                for name, change in (
                    snapshot.get("changes") or {}
                ).items()
            ]
        except Exception as error:  # noqa: BLE001 - memory is best-effort
            result["memory_error"] = str(error)

        # Feature-drift check: is the shipped model's feature world
        # still the one it was trained on? Persisted for the decision
        # layer's ML confidence cap (decision/confidence_ai.py) and
        # surfaced here for human review. Best-effort, never fatal.
        try:
            from learning.drift_monitor import (
                check_frame,
                load_latest,
                save_drift_report,
            )
            from learning.model_trainer import build_frame

            previous = load_latest() or {}
            frame, _bad = build_frame(db.load_all())
            report = check_frame(
                frame, reference_stats=previous.get("reference_stats")
            )
            save_drift_report(report)
            result["drift_verdict"] = report.get("verdict")
            result["drift_multiplier"] = report.get(
                "confidence_multiplier"
            )
        except Exception as error:  # noqa: BLE001 - drift is best-effort
            result["drift_error"] = str(error)

        # Strategy-decay scan: rolling per-cell expectancy comparison.
        # Flags edges that are fading BETWEEN rounds (the evidence table
        # is a lifetime average and cannot see a dying edge). Persists
        # {latest, history} for the decision layer's decay gate
        # (decision/decay_gate.py) and the model-health panel. Best-effort.
        try:
            from learning.decay_monitor import (
                check_records,
                save_decay_report,
            )

            decay = check_records(db.load_all())
            save_decay_report(decay)
            result["decay_verdicts"] = {
                "fading": decay.get("fading"),
                "watch": decay.get("watch"),
                "improved": decay.get("improved"),
                "cells": (decay.get("summary") or {}).get("cells"),
            }
            fading = decay.get("fading") or []
            if fading:
                result["decay_alert"] = f"FADING: {', '.join(fading)}"
        except Exception as error:  # noqa: BLE001 - decay is best-effort
            result["decay_error"] = str(error)

        # Bayesian expectancy posteriors (research-notes Tier B):
        # Beta(1,1)-updated win-rate credible intervals per
        # strategy|regime cell — honest uncertainty where raw win-rate
        # counts lie. Persisted for evidence joins and the analytics
        # panel; best-effort, never fatal.
        try:
            from learning.bayesian_expectancy import (
                build_posteriors,
                save_report as save_bayesian_report,
            )

            posteriors = build_posteriors(db.load_all())
            save_bayesian_report(posteriors)
            result["bayesian_cells"] = len(posteriors)
            result["bayesian_credible_edge"] = sorted(
                key
                for key, cell in posteriors.items()
                if cell.get("credible_edge")
            )
        except Exception as error:  # noqa: BLE001 - posteriors are best-effort
            result["bayesian_error"] = str(error)

        # Intraday volume periodicity profile (Chen/Kalman applied):
        # 24 UTC-hour buckets of typical volume per symbol from stored
        # candles. Consumed as a decision-context feature
        # (volume_bucket_ratio) and for session research. Best-effort.
        try:
            from learning.periodicity import (
                build_volume_profile,
                save_volume_profile,
            )
            from market_data.candle_service import CandleService

            candle_service = CandleService()
            profiles = {}
            for symbol in ("BTCUSD", "ETHUSD"):
                try:
                    profiles[symbol] = candle_service.load(
                        symbol=symbol, resolution="1m"
                    )
                except Exception:  # noqa: BLE001 - one symbol failing must not kill the profile
                    profiles[symbol] = []
            profile = build_volume_profile(profiles)
            if profile:
                save_volume_profile(profile)
                result["volume_profile"] = {
                    symbol: data.get("buckets_filled")
                    for symbol, data in profile.items()
                }
        except Exception as error:  # noqa: BLE001 - profile is best-effort
            result["volume_profile_error"] = str(error)

        result["ok"] = True
    except Exception as error:  # noqa: BLE001 - see above
        result["error"] = str(error)

    try:
        _append_log(result, log_path)
    except Exception:  # noqa: BLE001 - logging must never break shutdown
        pass

    try:
        from app.services.notification_service import notification_service

        if result["ok"]:
            message = (
                f"{result['added']} new records, "
                f"{result.get('trades', 0)} trades total"
            )
            model_status = result.get("model_status")
            if model_status:
                message += f" | ML: {model_status}"
                if result.get("model_oos_auc") is not None:
                    message += f" (OOS AUC {result['model_oos_auc']:.3f})"
            paused = result.get("paused_strategies") or []
            if paused:
                message += f" | PAUSED: {', '.join(paused)}"
            changes = result.get("verdict_changes") or []
            if changes:
                message += " | " + "; ".join(changes)
            trends = result.get("trend_summary") or []
            if trends:
                message += " | " + "; ".join(trends)
            decay_alert = result.get("decay_alert")
            if decay_alert:
                message += f" | DECAY: {decay_alert}"
            notification_service.notify(
                "NIGHTLY LEARNING",
                message,
                "info",
            )
        else:
            notification_service.notify(
                "NIGHTLY LEARNING FAILED",
                result.get("error", "unknown error"),
                "error",
            )
    except Exception:  # noqa: BLE001 - alerts must never break trading
        pass

    return result


def _append_log(result, log_path):
    from core.paths import DATA_DIR

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    entry = {
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        **result,
    }
    with open(log_path, "a", encoding="utf-8") as stream:
        stream.write(json.dumps(entry, sort_keys=True) + "\n")
    return log_path


if __name__ == "__main__":
    summary = run_nightly_learning()
    print(json.dumps(summary, indent=2, sort_keys=True))
    sys.exit(0 if summary["ok"] else 1)
