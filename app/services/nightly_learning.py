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
import os
import sys
from datetime import datetime, timezone

from core.paths import DATA_DIR, LOG_DIR

LOG_FILE = LOG_DIR / "learning_nightly.log"


def run_nightly_learning(
    database=None, log_path=LOG_FILE, train=True, artifacts_dir=None
):
    """
    Run ingest + stats + (optional train) + evidence save.

    artifacts_dir: when set, EVERY artefact — evidence, memory, drift,
    decay, both bayesian reports and both model trainers' outputs —
    lands under this directory instead of data/learning/. Production
    (None) is unchanged. Added 2026-10-02 after pytest polluted the real
    evidence.json (35-row FakeDB fixture), model metadata and drift
    reference from test_learning_memory's nightly-chain tests.

    Returns a summary dict; never raises — callers (the shutdown hook)
    must not break app exit, and a failed run is logged instead.
    """
    from pathlib import Path

    artifacts = Path(artifacts_dir) if artifacts_dir else None
    if artifacts is not None:
        artifacts.mkdir(parents=True, exist_ok=True)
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

        # Redirect both model trainers' output paths when artifacts_dir
        # is set; restored right after the train block (module globals).
        _redirect_before = None
        if artifacts is not None:
            import learning.model_trainer as _mt
            import learning.training as _tr

            _redirect_before = (
                _mt.MODEL_DIR,
                _mt.MODEL_PATH,
                _mt.METADATA_PATH,
                _tr.MODELS_DIR,
            )
            _mt.MODEL_DIR = artifacts / "model"
            _mt.MODEL_PATH = _mt.MODEL_DIR / "gbm_latest.pkl"
            _mt.METADATA_PATH = _mt.MODEL_DIR / "metadata.json"
            _tr.MODELS_DIR = artifacts / "models"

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

        if _redirect_before is not None:
            import learning.model_trainer as _mt
            import learning.training as _tr

            (
                _mt.MODEL_DIR,
                _mt.MODEL_PATH,
                _mt.METADATA_PATH,
                _tr.MODELS_DIR,
            ) = _redirect_before

        try:
            from learning.evidence import build_evidence, save_evidence

            evidence = build_evidence(db.load_all())
            result["evidence_path"] = str(
                save_evidence(
                    evidence,
                    destination=(artifacts / "evidence.json")
                    if artifacts
                    else None,
                )
            )
        except Exception as error:  # noqa: BLE001 - evidence is best-effort
            result["evidence_error"] = str(error)

        try:
            from learning.memory import build_memory, save_memory

            memory_dest = (
                (artifacts / "memory.json") if artifacts else None
            )
            snapshot = build_memory(db.load_all(), memory_dest)
            result["memory_path"] = str(save_memory(snapshot, memory_dest))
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

            drift_dest = (
                (artifacts / "drift_report.json") if artifacts else None
            )
            previous = load_latest(drift_dest) or {}
            frame, _bad = build_frame(db.load_all())
            report = check_frame(
                frame, reference_stats=previous.get("reference_stats")
            )
            save_drift_report(report, path=drift_dest)
            result["drift_path"] = str(drift_dest or "")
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
            save_decay_report(
                decay,
                path=(artifacts / "decay_report.json")
                if artifacts
                else None,
            )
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
            save_bayesian_report(
                posteriors,
                destination=(artifacts / "bayesian_expectancy.json")
                if artifacts
                else None,
            )
            result["bayesian_cells"] = len(posteriors)
            result["bayesian_credible_edge"] = sorted(
                key
                for key, cell in posteriors.items()
                if cell.get("credible_edge")
            )
        except Exception as error:  # noqa: BLE001 - posteriors are best-effort
            result["bayesian_error"] = str(error)

        # Bayesian win-rate tracking + Kelly recommendations (the
        # parallel-session module: Jeffreys-prior posteriors with a
        # quarter-Kelly sizing suggestion per strategy|regime).
        # Distinct from bayesian_expectancy's cell report: this one
        # carries the SIZE recommendation. Persists to
        # data/learning/bayes.json for the risk layer's review.
        # Best-effort, never fatal.
        try:
            from learning.bayesian_tracker import (
                group_recommendations,
                save_recommendations,
            )

            recommendations = group_recommendations(db.load_all())
            if recommendations:
                save_recommendations(
                    recommendations,
                    destination=(artifacts / "bayes.json")
                    if artifacts
                    else None,
                )
            result["bayes_kelly_cells"] = len(recommendations)
            result["bayes_kelly_sized"] = sorted(
                key
                for key, cell in recommendations.items()
                if (cell.get("kelly") or {}).get("fraction", 0) > 0
            )
        except Exception as error:  # noqa: BLE001 - best-effort
            result["bayes_kelly_error"] = str(error)

        # Intraday volume periodicity profile (Chen/Kalman applied):
        # 24 UTC-hour buckets of typical volume per symbol from stored
        # candles. Consumed as a decision-context feature
        # (volume_bucket_ratio) and for session research. Best-effort.
        try:
            from config.constants import DEFAULT_SYMBOLS
            from learning.periodicity import (
                build_volume_profile,
                save_volume_profile,
            )
            from market_data.candle_service import CandleService

            candle_service = CandleService()
            profiles = {}
            for symbol in DEFAULT_SYMBOLS:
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

        # Barrier-touch probability profile (first-passage applied):
        # for each symbol's recent candle window, P(TP before SL) for a
        # representative 1R:2R geometry — the decision layer's quality
        # prior for how tradeable the current regime is. Persisted to
        # data/learning/touch_profile.json. Best-effort, never fatal.
        try:
            from config.constants import DEFAULT_SYMBOLS
            from decision.risk.touch_probability import (
                touch_probability_from_window,
            )

            touch_profile = {}
            for symbol in DEFAULT_SYMBOLS:
                candles = profiles.get(symbol) or []
                window = candles[-240:]  # last 4h of 1m candles
                if len(window) < 12:
                    continue
                close = float(window[-1]["close"])
                atr = max(
                    (
                        float(c["high"]) - float(c["low"])
                        for c in window[-14:]
                    ),
                    default=0.0,
                )
                if close <= 0 or atr <= 0:
                    continue
                target, stop = close + atr, close - atr
                touch_profile[symbol] = {
                    "p_tp_first_long": round(
                        touch_probability_from_window(
                            "BUY", close, target, stop, window
                        ),
                        4,
                    ),
                    "sampled_at": datetime.now(
                        timezone.utc
                    ).isoformat(timespec="seconds"),
                }
            if touch_profile:
                path = DATA_DIR / "learning" / "touch_profile.json"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(
                    json.dumps(touch_profile, indent=2, sort_keys=True),
                    encoding="utf-8",
                )
                result["touch_profile"] = touch_profile
        except Exception as error:  # noqa: BLE001 - best-effort
            result["touch_profile_error"] = str(error)

        result["ok"] = True
    except Exception as error:  # noqa: BLE001 - see above
        result["error"] = str(error)

    try:
        _append_log(result, log_path)
    except Exception:  # noqa: BLE001 - logging must never break shutdown
        pass

    try:
        from config.constants import DEFAULT_SYMBOLS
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

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    entry = {
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        **result,
    }
    from core.jsonl_append import append_jsonl

    append_jsonl(entry, log_path)
    return log_path


if __name__ == "__main__":
    summary = run_nightly_learning()
    print(json.dumps(summary, indent=2, sort_keys=True))
    # Launched by app/services/autostart_service.py as a subprocess, so the
    # trading loop keeps its GIL; the completion marker is written here, after
    # the pass succeeds, exactly as the in-process thread used to do it.
    marker = os.environ.get("AEGIS_MAINTENANCE_MARKER")
    if marker and summary.get("ok"):
        try:
            from app.services.autostart_service import MAINTENANCE_STATE

            MAINTENANCE_STATE.parent.mkdir(parents=True, exist_ok=True)
            MAINTENANCE_STATE.write_text(marker, encoding="utf-8")
        except Exception as error:  # noqa: BLE001 - the pass itself succeeded
            print("[MAINTENANCE] marker write failed:", error)
    sys.exit(0 if summary["ok"] else 1)
