"""
Phase analytics — the report registry behind the terminal analytics panel.

One service owns every phase report so the GUI, the worker, and future
phases share a single extension point:

    phase 8 : paper-trading validation (paper_trading.validation)
    phase 9 : learning evidence + chronological model walk-forward
    phase 10: statistical validation (min-sample + Wilson + OOS gates)
    phase 11: live decision support (execution env, arming, kill
              switch, order-event journal integrity)
    phase 12: controlled pilot (planned — approval required)
    phase 13: nightly strategy memory (verdicts, trends, pause list)
    phase 14: model health (ship gate + drift)
    phase 15: real-money readiness scorecard
    phase 16: realised fee tier (charged vs configured)
    phase 17: sandbox autopilot status (loop liveness + safety)
    phase 71: demo account status
    phase 17: sandbox autopilot status (loop liveness + safety envelope)

Later phases add reports by implementing `build()` and registering
themselves in PHASE_REPORTS — no widget changes required. All builders
are read-only over stored data; none touch live decision thresholds.
"""

from dataclasses import dataclass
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
        save_validation,
    )

    database = LearningDatabase()
    database.ingest_all()
    report = build_statistical_validation(database.load_all())
    # The report used to be computed on every refresh and thrown
    # away with the panel render. Persist it, so the validation
    # evidence survives the process that produced it. A write
    # failure must not take the panel down with it -- the report
    # is still returned.
    try:
        save_validation(report)
    except Exception:  # noqa: BLE001 - rendering survives a bad disk
        pass
    return report


def _model_health_report():
    """Model health at a glance: ship gate, drift, learning layers,
    and the data-accrual projection (read-only; never raises)."""
    import json as _json

    from core.paths import DATA_DIR

    lines = []
    report = {"text": "", "sections": []}

    # --- Ship gate (metadata.json) -------------------------------
    ship = None
    metadata = {}
    try:
        metadata = _json.loads(
            (
                DATA_DIR / "learning" / "model" / "metadata.json"
            ).read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        metadata = {}
    if metadata:
        auc = metadata.get("oos_auc")
        ship = bool(metadata.get("ship"))
        rows = metadata.get("eligible_rows")
        lines.append("MODEL SHIP GATE")
        lines.append(
            "  status: {} | eligible rows: {} | OOS AUC: {}".format(
                "SHIPPED" if ship else "KEPT (gates not met)",
                rows if rows is not None else "?",
                round(auc, 3) if isinstance(auc, (int, float)) else "?",
            )
        )
        trained = metadata.get("trained_through")
        if trained:
            lines.append(f"  trained through: {trained}")
        reasons = metadata.get("ship_reasons") or []
        for reason in reasons[:3]:
            lines.append(f"  gate: {reason}")
    else:
        lines.append("MODEL SHIP GATE")
        lines.append("  no metadata yet (trainer has not run)")
    report["ship"] = ship
    report["eligible_rows"] = metadata.get("eligible_rows")

    # --- ML decision-layer state ---------------------------------
    try:
        from decision import confidence_ai

        confidence_ai._reset_cache()
        active = confidence_ai._shipped_model() is not None
    except Exception:  # noqa: BLE001 - display only
        active = False
    lines.append("")
    lines.append("ML DECISION LAYER (dampen-only)")
    lines.append(
        "  {}".format(
            "ACTIVE - bearish model dampens candidates"
            if active
            else "INERT - no shipped model; candidates untouched"
        )
    )
    report["ml_layer_active"] = active

    # --- Drift -----------------------------------------------------
    try:
        drift = _json.loads(
            (DATA_DIR / "learning" / "drift_report.json").read_text(
                encoding="utf-8"
            )
        ).get("latest") or {}
    except (OSError, ValueError):
        drift = {}
    lines.append("")
    lines.append("FEATURE DRIFT (nightly)")
    if drift:
        drifted = drift.get("drifted") or []
        lines.append(
            "  verdict: {} | multiplier: {} | drifted features: {}".format(
                drift.get("verdict"),
                drift.get("confidence_multiplier"),
                len(drifted),
            )
        )
        generated = drift.get("generated_at")
        if generated:
            lines.append(f"  evaluated: {generated}")
    else:
        lines.append("  no drift report yet (nightly has not run)")
    report["drift_verdict"] = drift.get("verdict")

    # --- Regime evidence layer -------------------------------------
    cells_dampening = 0
    cells_sized = 0
    try:
        evidence = _json.loads(
            (DATA_DIR / "learning" / "evidence.json").read_text(
                encoding="utf-8"
            )
        )
        groups = evidence.get("groups") or {}
        for group in groups.values():
            if int(group.get("trades") or 0) >= 30:
                cells_sized += 1
                if float(group.get("expectancy") or 0.0) <= 0:
                    cells_dampening += 1
    except (OSError, ValueError, TypeError):
        groups = {}
    lines.append("")
    lines.append("REGIME EVIDENCE LAYER (dampen-only)")
    lines.append(
        "  cells: {} total | {} with n>=30 | {} currently dampening".format(
            len(groups), cells_sized, cells_dampening
        )
    )
    report["evidence_cells"] = len(groups)
    report["evidence_dampening"] = cells_dampening

    # --- Strategy decay (rolling per-cell edge health) --------------
    fading = []
    watch = []
    decay_cells = 0
    try:
        decay = _json.loads(
            (DATA_DIR / "learning" / "decay_report.json").read_text(
                encoding="utf-8"
            )
        ).get("latest") or {}
        decay_cells = int((decay.get("summary") or {}).get("cells") or 0)
        fading = decay.get("fading") or []
        watch = decay.get("watch") or []
        lines.append("")
        lines.append("STRATEGY DECAY (rolling per-cell)")
        if decay_cells:
            lines.append(
                "  cells: {} | FADING: {} | WATCH: {}".format(
                    decay_cells, len(fading), len(watch)
                )
            )
            for cell in fading[:4]:
                lines.append(f"    FADING: {cell}")
            for cell in watch[:4]:
                lines.append(f"    WATCH:  {cell}")
            if not fading and not watch:
                lines.append("  no fading edges detected")
        else:
            lines.append("  no decay report yet (nightly has not run)")
    except (OSError, ValueError, TypeError):
        decay_cells = 0
    report["decay_fading"] = fading
    report["decay_watch"] = watch

    # --- Data accrual projection -----------------------------------
    lines.append("")
    lines.append("DATA ACCRUAL (labeled learning rows)")
    try:
        from learning.database import LearningDatabase

        records = LearningDatabase().load_all()
        timestamps = sorted(
            str(r.get("closed_at") or r.get("opened_at") or "")
            for r in records
            if r.get("closed_at") or r.get("opened_at")
        )
        count = len(records)
        lines.append(f"  labeled rows now: {count}")
        if count >= 2 and timestamps[0] and timestamps[-1]:
            from datetime import datetime

            def _parse(value):
                return datetime.fromisoformat(
                    str(value).replace("Z", "+00:00")
                )

            span_days = max(
                (_parse(timestamps[-1]) - _parse(timestamps[0])).total_seconds()
                / 86400.0,
                1e-9,
            )
            per_week = count / span_days * 7.0
            lines.append(
                f"  accrual rate: {per_week:.1f} rows/week "
                f"(over {span_days:.1f} days)"
            )
            from datetime import timedelta, timezone

            now = datetime.now(timezone.utc)
            for target in (100, 300, 1000):
                remaining = max(target - count, 0)
                if per_week > 0.01:
                    weeks = remaining / per_week
                    eta = now + timedelta(weeks=weeks)
                    lines.append(
                        f"  {target} rows: ~{weeks:.0f} weeks "
                        f"(~{eta.date().isoformat()})"
                    )
        gate_first = "min sample 30 (per cell/ship gate)"
        lines.append(f"  first gate on the path: {gate_first}")
        report["labeled_rows"] = count
    except Exception as error:  # noqa: BLE001 - display only
        lines.append(f"  accrual unavailable: {error}")

    report["text"] = "\n".join(lines)
    return report


def _realised_fee_report():
    """Realised vs modelled fee drift, and the tier it implies.

    Read-only over the journal (learning/realised_fee_tier.py) and the
    configured rate (config.instruments.fee_discount_source()).

    This panel exists because the fee model was wrong and nothing in
    the UI said so. Every fee number the system prints is now derived
    from config, so when the account's real tier differs, the drift
    appears NOWHERE unless something surfaces it — which is how a
    0.059%/side assumption can survive a year of profitable-looking
    backtests. Both halves are shown: the measured drift per fill, and
    which tier the configured rate is actually using.
    """
    try:
        from config.fx import FX_ENV, inr_per_usd
        from config.instruments import (
            fee_discount,
            fee_discount_source,
            fee_rate,
        )
        from learning.realised_fee_tier import (
            drift_rows,
            effective_fee_tier,
            maker_share,
        )

        tier = effective_fee_tier()
        return {
            "phase": 16,
            "tier": tier,
            "maker": maker_share(),
            "drift": drift_rows(),
            "configured_source": fee_discount_source(),
            "configured_discount": fee_discount(),
            "configured_rate": fee_rate(None, "taker"),
            "reversion_ports_threshold": 0.788,
            # Delta settles in INR while every price here quotes USD, so
            # with the rate unset NO fill can produce an INR fee and the
            # sample is empty for a reason that has nothing to do with
            # fills. The panel already renders this row (analytics_panel
            # reads report["fx_rate"]); it was reading a key this builder
            # never wrote, so the row always showed NOT SET regardless
            # of the environment. Read per build, never at import, so an
            # operator can set the rate without restarting the app.
            "fx_rate": inr_per_usd(),
            "fx_env": FX_ENV,
        }
    except Exception as error:  # noqa: BLE001 - display only
        return {
            "error": str(error),
            "phase": 16,
            "note": "realised fee report build failed; see logs",
        }


def _readiness_report():
    """Real-money readiness scorecard (tools/readiness_scorecard.py's
    own functions — one owner of the gate math): rows, accrual rate,
    cell progress, trainer ship gate, uptime, and the computed ETA to
    micro-live. Read-only; re-computed on every panel refresh."""
    try:
        from tools.readiness_scorecard import build_scorecard

        return build_scorecard()
    except Exception as error:  # noqa: BLE001 - display only
        return {
            "error": str(error),
            "phase": 15,
            "note": "scorecard build failed; see logs",
        }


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


def _demo_report():
    """Live demo-account status: switches, tracked positions, fills
    trail, and completed trades recorded into the learning feed.

    Read-only. A failed exchange read (keys/IP/keys-off) degrades the
    exchange rows to an error note instead of failing the panel.
    """
    # Demo state flows through the sanctioned demo service (the one
    # execution-layer bridge in app/), never a direct execution import.
    from app.services.demo_trading_service import (
        demo_trading_service,
    )
    from app.services.execution_safety_service import (
        execution_safety_service,
    )
    from core.paths import DATA_DIR

    import json as _json

    # Testnet product->symbol map, mirrored locally so this read-only
    # panel never imports the execution package directly.
    _SYMBOL_BY_PRODUCT = {84: "BTCUSD", 1699: "ETHUSD"}

    lines = [
        "Safety layer armed: %s"
        % execution_safety_service.is_armed(),
        "Kill switch engaged: %s"
        % execution_safety_service.is_engaged(),
    ]

    try:
        from app.services.demo_trading_service import (
            demo_trading_service,
        )

        enabled = demo_trading_service.is_enabled()
    except Exception:  # noqa: BLE001
        enabled = False
    lines.append(f"DEMO automation: {'ON' if enabled else 'OFF'}")

    tracked = demo_trading_service.recorder_state()
    if tracked:
        lines.append("Tracked demo positions:")
        for product_id, state in sorted(tracked.items()):
            symbol = _SYMBOL_BY_PRODUCT.get(int(product_id), "?")
            lines.append(
                "  {sym}: {lots} lots ({who}) entry={entry}".format(
                    sym=symbol,
                    lots=state.get("lots"),
                    who=state.get("strategy") or "manual",
                    entry=state.get("entry_price") or "--",
                )
            )
    else:
        lines.append("Tracked demo positions: none")

    path = DATA_DIR / "execution" / "demo_trades.jsonl"
    if path.exists():
        try:
            rows = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            rows = []
        lines.append(f"Automation trail (last 5 of {len(rows)}):")
        for row in rows[-5:]:
            lines.append(f"  {row[:160]}")
    else:
        lines.append("Automation trail: no demo_trades.jsonl yet")

    def _load_rows(path, source_filter):
        rows = []
        if not path.exists():
            return rows
        try:
            for line in path.read_text(
                encoding="utf-8", errors="replace"
            ).splitlines():
                try:
                    row = _json.loads(line)
                except _json.JSONDecodeError:
                    continue
                if str(row.get("source", "")).upper() == source_filter:
                    rows.append(row)
        except OSError:
            pass
        return rows

    def _trade_line(row):
        return "  {t} {s} {side} entry={e} exit={x} {r} pnl={p}".format(
            t=row.get("time"),
            s=row.get("symbol"),
            side=row.get("side"),
            e=row.get("entry"),
            x=row.get("exit"),
            r=row.get("result"),
            p=row.get("pnl"),
        )

    # --- Section 1: SYSTEM (automated strategy) demo trades ---
    # These are the closes the AI learns from (source=DEMO).
    system_rows = _load_rows(
        DATA_DIR / "trades" / "completed_trades.jsonl", "DEMO"
    )
    lines.append(
        "--- SYSTEM demo trades (strategy-driven; AI learning feed): "
        "%d ---" % len(system_rows)
    )
    for row in system_rows[-5:]:
        lines.append(_trade_line(row))

    # --- Section 2: YOUR (manual) demo trades ---
    # Review-only trail; deliberately NEVER used for learning.
    manual_path = DATA_DIR / "execution" / "demo_manual_trades.jsonl"
    manual_rows = _load_rows(manual_path, "DEMO_MANUAL")
    lines.append(
        "--- YOUR demo trades (manual; review only, never trained on): "
        "%d ---" % len(manual_rows)
    )
    for row in manual_rows[-5:]:
        lines.append(_trade_line(row))
    return {
        "text": "\n".join(lines),
        "demo_trades": len(system_rows),
        "manual_trades": len(manual_rows),
    }


def _pid_alive(pid: int) -> bool:
    """Liveness probe with NO console allocation.

    Windows: OpenProcess via ctypes (tasklist/schtasks spawn a visible
    cmd.exe window when the app runs windowed — the 2026-09-27 flood).
    POSIX: kill(pid, 0).
    """
    import ctypes
    import os

    if os.name == "nt":
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(
            PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid)
        )
        if handle:
            kernel32.CloseHandle(handle)
            return True
        return False
    try:
        os.kill(int(pid), 0)
        return True
    except OSError:
        return False


def _round_status_report():
    """Live status of the scheduled 4-launcher backtest round.

    Read-only: parses the round log, checks the runner pid, and stamps
    export ages. Never raises into the panel. Spawns NO console
    processes (see _pid_alive — the 2026-09-27 CMD flood).
    """

    from core.paths import PROJECT_ROOT

    lines = []

    # -------------------------------------------------
    # Live progress from the engine's heartbeats (the
    # percent/ETA/candles view), then the round log tail.
    # -------------------------------------------------

    try:
        from backtesting.progress import load_progress_files

        entries = load_progress_files()
    except Exception:
        entries = []
    if entries:
        lines.append("Live progress:")
        for entry in entries:
            label = str(entry.get("status", "?")).upper()
            if entry.get("stale"):
                label = "DEAD (stale heartbeat)"
            percent = entry.get("percent")
            percent_text = (
                f"{percent:.1f}%" if percent is not None else "--"
            )
            eta = entry.get("eta_seconds")
            if eta is None:
                eta_text = "--"
            elif eta >= 3600:
                eta_text = f"{int(eta // 3600)}h {int(eta % 3600 // 60):02d}m"
            else:
                eta_text = f"{int(eta // 60)}m {int(eta % 60):02d}s"
            lines.append(
                "  {} {} {}: {} / {} candles ({}), trades={}, "
                "ETA={}, updated {}s ago".format(
                    label,
                    entry.get("symbol", "?"),
                    entry.get("mode", "?"),
                    f"{entry.get('analyzed', 0):,}",
                    f"{entry.get('total', 0):,}",
                    percent_text,
                    entry.get("trades", 0),
                    eta_text,
                    int(entry.get("age_seconds", 0)),
                )
            )
        lines.append("")
    else:
        lines.append(
            "No live run heartbeat found "
            "(data/backtests/progress has no recent files)."
        )
        lines.append("")

    log = PROJECT_ROOT / "backtest_output" / "round_log.txt"
    if log.exists():
        try:
            log_lines = log.read_text(encoding="utf-8").splitlines()
        except OSError:
            log_lines = []
        lines.append("Round log (tail):")
        lines.extend(f"  {entry}" for entry in log_lines[-10:])
    else:
        lines.append("No round log yet (backtest_output/round_log.txt).")

    # Round liveness WITHOUT spawning console processes. The 2026-09-27
    # CMD flood: this report used to run `schtasks` + `tasklist` on
    # every refresh; from the windowed (pythonw) app each subprocess
    # allocates a VISIBLE console, and after the 60s auto-refresh was
    # wired that meant ~2 console windows per minute, all day. File
    # evidence only now: the round lock's pid (written by run_round.sh)
    # says whether a round runner is alive.
    task_status = "idle"
    lock = PROJECT_ROOT / "backtest_output" / "round.lock"
    try:
        lock_pid = int(lock.read_text(encoding="utf-8").strip() or 0)
    except (OSError, ValueError):
        lock_pid = 0
    if lock_pid > 0 and _pid_alive(lock_pid):
        task_status = f"running (pid {lock_pid})"
    lines.append(f"Round runner: {task_status}")

    progress_dir = PROJECT_ROOT / "data" / "backtests" / "progress"
    heartbeat_count = (
        sum(1 for _ in progress_dir.rglob("*.json"))
        if progress_dir.exists()
        else 0
    )
    lines.append(f"launcher heartbeats on disk: {heartbeat_count}")

    backtest_dir = PROJECT_ROOT / "data" / "backtests"
    if backtest_dir.exists():
        import time as _time

        for path in sorted(backtest_dir.glob("*_latest.json")):
            age_h = (_time.time() - path.stat().st_mtime) / 3600
            lines.append(
                f"  export {path.name}: {age_h:.1f} h old"
            )
    return {
        "text": "\n".join(lines),
        "task_status": task_status,
    }


def _phase11_report():
    """Live decision support: what Phase 11 actually holds, right now.

    History: Phase 11 was registered with no builder, so the panel
    showed a placeholder reading "Report opens once this phase's work
    begins" — for a phase whose exit items ALL closed on 2026-09-20
    (docs/Phases.md). A started phase reading as "planned" is exactly
    the "the GUI is out of date" complaint, so the placeholder is
    replaced by the phase's own evidence.

    Read-only over config, the environment and the two execution
    ledgers. It reports arming state and never arms anything, spawns no
    subprocess (the 2026-09-27 console-window flood), touches no
    decision threshold, and never raises — a broken file degrades to a
    line in the report, not a panel crash.
    """
    import json as _json
    import os
    import time as _time

    from core.paths import DATA_DIR

    lines = []

    def show(label, value, colour=None):
        suffix = f"  [{colour}]" if colour else ""
        lines.append(f"  {label:24s} {value}{suffix}")

    def count_newlines(path):
        total = 0
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                total += chunk.count(b'\n')
        return total

    def tail_line(path, window=8192):
        with path.open("rb") as handle:
            handle.seek(0, 2)
            size = handle.tell()
            handle.seek(max(0, size - window))
            chunk = handle.read().decode("utf-8", "replace")
        found = [row for row in chunk.splitlines() if row.strip()]
        if size > window:
            found = found[1:]  # first row may be truncated
        return found[-1] if found else None

    # ---------------------------------------------- goal + standing
    lines.append(
        "Goal: validated real-time recommendations, risk limits and an"
    )
    lines.append(
        "audit trail supporting a MANUAL user decision. The execution"
    )
    lines.append(
        "layer stays disconnected from strategy/decision/paper until the"
    )
    lines.append("operator's explicit go.")
    lines.append("")
    lines.append(
        "STANDING: in progress. Phase 11 exit items ALL closed 2026-09-20"
    )
    lines.append(
        "  event journal bridge ... closed (hash-chained, verified below)"
    )
    lines.append(
        "  risk gate hook point ... closed (fail-closed until attach)"
    )
    lines.append(
        "  testnet rehearsal ...... closed (rehearse_testnet.py 6/6)"
    )
    lines.append("")

    # ---------------------------------------------- safety envelope
    lines.append("Safety envelope")
    try:
        from config.exec_policy import LIVE_ALLOWED, requested_env

        env = requested_env()
        standing = LIVE_ALLOWED
    except Exception as error:  # noqa: BLE001 - display only
        standing, env = None, f"unreadable: {error}"
    show(
        "LIVE_ALLOWED",
        f"{standing} — "
        + (
            "live hard-blocked in code"
            if standing is False
            else "LIVE PATH OPEN — operator gate cleared"
        ),
    )
    show(
        "requested env",
        env if env else "(unset -> testnet default)",
    )

    try:
        from app.services.execution_safety_service import execution_safety_service as _safety_svc

        kill_switch_present = _safety_svc.is_engaged
        KILL_SWITCH_PATH = _safety_svc.kill_switch_path()

        if kill_switch_present():
            show(
                "kill switch",
                f"PRESENT at {KILL_SWITCH_PATH} — orders blocked",
                colour="loss",
            )
        else:
            show("kill switch", f"clear ({KILL_SWITCH_PATH.name} absent)")
    except Exception as error:  # noqa: BLE001
        show("kill switch", f"unreadable: {error}")

    for name, unset_note in (
        ("AEGIS_ARM_EXECUTION", "(unset)"),
        ("AEGIS_EXEC_ARMED", "(unset)"),
        ("AEGIS_EXEC_ENV", "(unset -> testnet default)"),
    ):
        value = os.environ.get(name)
        show(name, value if value is not None else unset_note)
    lines.append("")

    # ---------------------------------------------- event journal
    lines.append("Execution event journal (data/execution/events.jsonl)")
    try:
        from app.services.execution_safety_service import execution_safety_service as _safety_svc

        verify_chain = _safety_svc.event_journal_status

        chain = verify_chain()
        count = chain.get("events", 0)
        if not chain.get("error") and chain.get("ok"):
            show("events", f"{count:,}")
            show("hash chain", "OK — every link verifies intact")
        else:
            show(
                "hash chain",
                "BROKEN at index %s (events read: %s)"
                % (chain.get("first_break"), count),
                colour="loss",
            )
    except Exception as error:  # noqa: BLE001
        show("hash chain", f"unreadable: {error}", colour="loss")
    lines.append("")

    # ---------------------------------------------- order audit trail
    lines.append("Order audit trail (data/execution/audit.jsonl)")
    audit = DATA_DIR / "execution" / "audit.jsonl"
    try:
        if not audit.exists():
            show("file", "absent — no order event has ever been written")
        else:
            show("audit lines", f"{count_newlines(audit):,}")
            age_days = (_time.time() - audit.stat().st_mtime) / 86400
            show("last write", f"{age_days:.1f} day(s) ago")
            raw = tail_line(audit)
            if raw:
                try:
                    event = _json.loads(raw)
                    show(
                        "last event",
                        f"{event.get('event', '?')} "
                        f"({event.get('component', '?')})",
                    )
                except (ValueError, TypeError):
                    show("last event", "(unparseable tail line)")
            else:
                show("last event", "(empty file)")
    except Exception as error:  # noqa: BLE001
        show("audit trail", f"unreadable: {error}", colour="loss")
    lines.append("")

    # ---------------------------------------------- what is NOT started
    lines.append("NEXT")
    lines.append("  Phase 12 (optional sandbox automation) — NOT STARTED.")
    lines.append("  It requires explicit operator approval; engineering")
    lines.append("  readiness alone never starts it (docs/Phases.md rollout).")
    lines.append("")
    lines.append("This report is read-only: it never arms, never opens an")
    lines.append("order, and never changes a threshold.")

    return {
        "phase": 11,
        "text": "\n".join(lines),
        "live_allowed": bool(standing) if standing is not None else None,
    }


def _autopilot_status_report():
    """Sandbox autopilot status: loop liveness, today's decision funnel,
    entries opened, and the safety envelope.

    Read-only over the runner's own ledgers and the safety files — no
    subprocess spawns (the panel must never open a console window from
    the windowed GUI) and no in-process state (the loop runs in its own
    process, so file freshness IS the heartbeat). Never raises: a
    missing ledger degrades to OFFLINE, not a panel crash.
    """
    import json as _json
    import time as _time
    from datetime import datetime as _datetime

    from core.paths import DATA_DIR

    now = _time.time()
    today = _datetime.now().replace(
        hour=0, minute=0, second=0, microsecond=0
    ).timestamp()
    lines = []
    report = {}

    # --- Loop liveness: freshness of the runner's own ledger --------
    rows = []
    ledger = DATA_DIR / "execution" / "autopilot_runs.jsonl"
    try:
        with open(ledger, "rb") as handle:
            handle.seek(0, 2)
            size = handle.tell()
            handle.seek(max(0, size - 262_144))
            tail = handle.read().decode("utf-8", "replace").splitlines()
        for chunk in tail:
            try:
                row = _json.loads(chunk)
            except ValueError:
                continue
            if isinstance(row, dict) and row.get("ts"):
                rows.append(row)
    except OSError:
        rows = []

    if rows:
        latest = rows[-1]
        age = now - float(latest.get("ts") or 0)
        if age <= 180:
            state = "RUNNING"
        elif age <= 900:
            state = "STALE"
        else:
            state = "OFFLINE"
        report.update(
            {
                "state": state,
                "age_seconds": age,
                "mode": latest.get("mode"),
                "roster": latest.get("symbols") or [],
            }
        )
        lines.append(
            "AUTOPILOT LOOP: {} (last cycle {:.0f}s ago, mode={})".format(
                state, age, latest.get("mode")
            )
        )
        lines.append(
            "  roster: " + (", ".join(latest.get("symbols") or []) or "--")
        )
    else:
        report.update(
            {"state": "OFFLINE", "age_seconds": None, "mode": None,
             "roster": []}
        )
        lines.append(
            "AUTOPILOT LOOP: OFFLINE (no ledger rows -- never started)"
        )

    # --- Today's funnel ---------------------------------------------
    cycles = scans = ready = skipped = errors = entered = 0
    modes = set()
    for row in rows:
        if float(row.get("ts") or 0) < today:
            continue
        cycles += 1
        modes.add(str(row.get("mode") or "?"))
        for result in row.get("results") or []:
            if not isinstance(result, dict):
                continue
            scans += 1
            if result.get("ready"):
                ready += 1
            if result.get("skipped"):
                skipped += 1
            if result.get("error"):
                errors += 1
            note = result.get("demo_note")
            if isinstance(note, dict) and note.get("status") == "entered":
                entered += 1
    report.update(
        {
            "cycles_today": cycles,
            "scans_today": scans,
            "ready_today": ready,
            "skipped_today": skipped,
            "errors_today": errors,
            "entries_today": entered,
            "modes_today": sorted(modes),
        }
    )
    lines.append("")
    lines.append("TODAY (local midnight onward)")
    lines.append(
        f"  cycles: {cycles}   scans: {scans}   ready: {ready}   "
        f"skipped: {skipped}   errors: {errors}"
    )
    lines.append(
        f"  entries opened: {entered}   "
        f"modes: {', '.join(sorted(modes)) or '--'}"
    )
    # --- Safety envelope --------------------------------------------
    lines.append("")
    lines.append("SAFETY ENVELOPE")
    try:
        # Policy read via config.exec_policy (see config/exec_policy.py):
        # this report only *displays* whether live is blocked, so it must
        # not import the order layer. One definition of the gate.
        from config.exec_policy import LIVE_ALLOWED, requested_env
    except Exception:  # noqa: BLE001 - report survives a broken import
        LIVE_ALLOWED, env = None, None
    else:
        try:
            env = requested_env()
        except Exception:  # noqa: BLE001 - missing creds must not crash
            env = None
    report["live_allowed"] = LIVE_ALLOWED
    report["execution_env"] = env
    lines.append(
        f"  LIVE_ALLOWED: {LIVE_ALLOWED} (False = live hard-blocked in code)"
    )
    lines.append(
        "  requested env: "
        + (str(env) if env else "non-live (sandbox default)")
    )

    # Kill-switch state through the sanctioned facade
    # (app/services/execution_safety_service.py) -- the one allowlisted
    # owner of the operator's control plane. is_engaged() is the same
    # kill_switch_present() read application.py uses for its startup
    # warning, so the report and the banner can never disagree.
    try:
        from app.services.execution_safety_service import (
            execution_safety_service,
        )

        kill = execution_safety_service.is_engaged()
    except Exception:  # noqa: BLE001 - report survives a broken import
        kill = None

    # The audit FILE location is not an order path -- it is where this
    # report reads the last event from. Resolved from core.paths rather
    # than the execution safety layer to keep the guard's rule intact.
    audit = None
    try:
        from core.paths import DATA_DIR

        audit = DATA_DIR / "execution" / "audit.jsonl"
    except Exception:  # noqa: BLE001 - report survives a broken import
        audit = None
    report["kill_switch"] = kill
    lines.append(
        "  kill switch: "
        + ("PRESENT -- every order blocked" if kill else "absent")
    )

    # Last audit event (byte-tail; the file grows forever).
    last_event = None
    if audit is not None:
        try:
            with open(audit, "rb") as handle:
                handle.seek(0, 2)
                size = handle.tell()
                handle.seek(max(0, size - 65_536))
                chunk = handle.read().decode("utf-8", "replace").splitlines()
            for piece in reversed(chunk):
                try:
                    entry = _json.loads(piece)
                except ValueError:
                    continue
                if isinstance(entry, dict) and entry.get("event"):
                    last_event = entry
                    break
        except OSError:
            last_event = None
    if last_event:
        report["last_event"] = last_event.get("event")
        report["last_event_at"] = last_event.get("at")
        lines.append(
            "  last audit event: {} at {}".format(
                last_event.get("event"), last_event.get("at")
            )
        )
    else:
        lines.append("  last audit event: none found")

    report["text"] = "\n".join(lines)
    return report


PHASE_REPORTS: Dict[int, PhaseReport] = {
    report.phase: report
    for report in [
        PhaseReport(
            phase=7,
            title="Backtest Round Status",
            description=(
                "Live view of the scheduled 4-launcher backtest round: "
                "progress log, task status, export ages"
            ),
            builder=_round_status_report,
        ),
        PhaseReport(
            phase=71,
            title="Demo Account Status",
            description=(
                "Live testnet demo view: automation state, tracked "
                "positions, fills trail, recorded demo trades"
            ),
            builder=_demo_report,
        ),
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
            description=(
                "Execution env + arming + kill switch + hash-chained "
                "order-event journal: the phase's own exit evidence"
            ),
            builder=_phase11_report,
            status="ACTIVE",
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
        PhaseReport(
            phase=14,
            title="Model Health",
            description=(
                "ML ship gate, drift verdict, learning-layer state, "
                "and the labeled-data accrual projection"
            ),
            builder=_model_health_report,
        ),
        PhaseReport(
            phase=15,
            title="Real-Money Readiness",
            description=(
                "Every gate between here and micro-live: rows, accrual "
                "rate, evidence cells, trainer ship gate, uptime, and "
                "the computed ETA"
            ),
            builder=_readiness_report,
        ),
        PhaseReport(
            phase=16,
            title="Realised Fee Tier",
            description=(
                "What the exchange ACTUALLY charged per fill vs what the "
                "model charged: measured drift, the implied discount "
                "tier, and which tier is configured"
            ),
            builder=_realised_fee_report,
        ),
        PhaseReport(
            phase=17,
            title="Sandbox Autopilot Status",
            description=(
                "Live autopilot state: loop liveness from the runner's "
                "ledger, today's decision funnel, entries opened, and "
                "the safety envelope (LIVE_ALLOWED, env, kill switch, "
                "last audit event)"
            ),
            builder=_autopilot_status_report,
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
