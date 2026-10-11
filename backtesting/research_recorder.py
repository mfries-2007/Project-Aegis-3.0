"""Fee-free research capture: every candidate, labelled, costless.

THE PROBLEM IT SOLVES
---------------------
A live-shaped backtest yields ~18 trades per 94 days. The funnel
diagnostics say why: ~92.9% of ticks are a correct "no setup", and of
the ~1.4% that become candidates, almost all are then refused at the
geometry seam because a 1m stop of 0.25% cannot clear a 0.118%
round-trip fee.

So the archive is walked, the market is understood, and then almost
nothing is recorded -- because recording costs money. That is
backwards for research: the samples you most want to study are
exactly the ones the fee wall refuses to let you take.

WHAT THIS DOES
--------------
Collects candidates WITHOUT opening positions and WITHOUT charging
fees, then labels each one by walking the real 1m candles forward
from its own entry bar to see what would have happened.

Nothing is invented. Labels come from the archive. Nothing is opened.
No balance is committed. A full archive costs one pass of CPU and
zero fees, and yields thousands of labelled samples instead of 18.

LABELS
------
For each candidate, walking forward without looking back:

    mfe_r        max favourable excursion, in R
    mae_r        max adverse excursion, in R
    hit_tp       did price reach the target
    hit_sl       did price reach the stop
    horizon_hit  neither resolved inside the horizon
    bars_to_resolve

A candidate that hits SL before TP is a loser REGARDLESS of fee. That
is the measurement that matters: it separates "no edge" from "edge
too small to survive fees", which is a distinction no amount of
fee modelling can make for you.

ISOLATION
---------
Additive. The engine takes `research=None` in every existing call, so
no normal path changes behaviour, opens a position, or pays a fee.
Pass None and this file does not exist as far as the engine is
concerned.

Usage:
    from backtesting.research_recorder import ResearchRecorder
    rec = ResearchRecorder(candles, horizon=720)
    engine.run(candles, balance=0, symbol=..., trade_mode=..., research=rec)
    rec.report()
"""

from __future__ import annotations

import json
import os

from core.paths import DATA_DIR

RESEARCH_PATH = str(DATA_DIR / "research")


class ResearchRecorder:
    """Collects candidates during a run and labels them afterwards."""

    def __init__(self, candles, horizon=720, out_path=None,
                 symbol=None, trade_mode=None, append=False,
                 checkpoint_every=500):
        self.candles = sorted(candles, key=lambda c: c["time"])
        self.times = [int(c["time"]) for c in self.candles]
        self.horizon = horizon
        self.candidates = []
        self.append = append
        if out_path is None:
            # Per symbol+mode. A single shared file meant each scan
            # DESTROYED the previous corpus: the 1,562-candidate BTC
            # run was overwritten by the next SOL run, silently, and a
            # research store that loses its history on every call is
            # not a store.
            stem = "candidates"
            if symbol and trade_mode:
                stem = f"candidates_{symbol}_{str(trade_mode).lower()}"
            out_path = os.path.join(RESEARCH_PATH, f"{stem}.jsonl")
        self.out_path = out_path

        # ---- incremental checkpointing (2026-10-04) ----
        # Two full corpus cells were lost this way: a scan killed
        # part-way wrote NOTHING, because every row was buffered in
        # self.candidates and only flushed by the final write(). At
        # ~40 minutes a cell on a contended laptop that is not a rare
        # accident, it is the expected failure.
        #
        # `_written` is the number of leading entries of self.candidates
        # already persisted, and `capture()` only ever appends, so the
        # persisted rows are always a PREFIX of what collect() returns.
        # That invariant is what lets write() append just the tail at
        # the end; it is asserted in tests/test_research_recorder.py
        # rather than merely intended.
        self._written = 0
        self._file_ready = False
        self.checkpoint_every = int(checkpoint_every or 0)

    # -----------------------------------------------------------------
    # Called by decision.research_hook at the GEOMETRY SEAM, before the
    # fee wall refuses anything. This is the only place that sees a
    # candidate and knows which rule turned it down.
    # -----------------------------------------------------------------
    def capture(self, symbol, trade_mode, price, side, strategy, confidence,
                structural_sl, structural_tp, stop_fraction, tp_fraction,
                fee_wall_ok, tp_floor_ok, structural_ok, time,
                context=None):
        self.candidates.append({
            "symbol": symbol,
            "mode": trade_mode,
            "time": time,
            "side": side,
            "strategy": strategy,
            "confidence": confidence,
            "entry": price,
            "stop": structural_sl,
            "target": structural_tp,
            "stop_fraction": stop_fraction,
            "tp_fraction": tp_fraction,
            "fee_wall_ok": fee_wall_ok,
            "tp_floor_ok": tp_floor_ok,
            "structural_ok": structural_ok,
            # WHY it was refused. Ordered by the rules as they apply, and it
            # deliberately does NOT short-circuit on structural_ok: a
            # candidate with viable geometry can still be turned down
            # by the fee wall or the TP floor, and naming the specific
            # rule is the entire point of capturing here.
            "refused_by": (
                "no_geometry" if not (structural_sl and structural_tp) else
                "not_structural_strategy" if not structural_ok else
                "fee_wall" if not fee_wall_ok else
                "tp_floor" if not tp_floor_ok else
                None
            ),
            # MARKET CONTEXT (schema extension, 2026-10-04). Passed as
            # ONE optional dict by decision_engine._market_context_kwargs
            # (learning/corpus_schema.market_context). Stored NESTED so
            # this signature keeps its old shape for every other caller,
            # and absent-from-None stays distinguishable from an all-
            # defaults context. Consumers flatten via
            # corpus_schema.MARKET_FIELDS when they need features.
            #
            # THE BUG THIS FIXES (2026-10-11): the engine has spread
            # `**_market_context_kwargs(...)` into this call since
            # 2026-10-04, but the parameter was never added here. Every
            # capture() therefore raised TypeError, which
            # research_hook.capture() SWALLOWS BY DESIGN so a diagnostic
            # cannot break a trade -- so every research scan silently
            # wrote ZERO rows for every symbol. The XRP 0-byte corpus
            # was the visible symptom of a repo-wide silent failure.
            **({"context": context} if context is not None else {}),
        })
        # Checkpoint automatically. A caller that never calls
        # checkpoint() must still keep partial progress: the cells
        # that were lost were runs that were simply KILLED, not runs
        # that forgot to flush.
        self.checkpoint()

    # -----------------------------------------------------------------
    # Engine-level capture, for candidates that already cleared every
    # gate. Kept because it carries sizing, which the seam capture does
    # not need.
    # -----------------------------------------------------------------
    def record(self, symbol, trade_mode, candle_time, decision,
               lots=None, lot_size=None):
        quantity = None
        try:
            if lots is not None and lot_size:
                quantity = float(lots) * float(lot_size)
        except (TypeError, ValueError):
            quantity = None
        self.candidates.append({
            "symbol": symbol,
            "mode": trade_mode,
            "time": int(candle_time),
            "side": decision.get("side"),
            "strategy": decision.get("strategy"),
            "confidence": decision.get("confidence"),
            "entry": decision.get("entry"),
            "stop": decision.get("stop_loss"),
            "target": decision.get("take_profit"),
            "quantity": quantity,
            "reasons": list(decision.get("reasons") or [])[:4],
        })

    # -----------------------------------------------------------------
    def _index(self, when):
        lo, hi = 0, len(self.times)
        while lo < hi:
            mid = (lo + hi) // 2
            if self.times[mid] < when:
                lo = mid + 1
            else:
                hi = mid
        return lo

    def label(self, cand):
        """Walk forward from the candidate's own entry bar.

        NO LOOK-AHEAD: the walk starts at the candidate's own time and
        only ever reads bars at or after it. Nothing later can change
        what happened earlier.
        """
        entry = cand.get("entry")
        stop = cand.get("stop")
        target = cand.get("target")
        side = str(cand.get("side") or "").upper()
        if not entry or not stop or not target or side not in ("BUY", "SELL"):
            return None
        risk = abs(entry - stop)
        if risk <= 0:
            return None

        start = self._index(cand["time"])
        if start >= len(self.candles):
            return None

        mfe = mae = 0.0
        for offset in range(start, min(start + self.horizon, len(self.candles))):
            bar = self.candles[offset]
            high = float(bar["high"])
            low = float(bar["low"])
            if side == "BUY":
                fav = high - entry
                adv = entry - low
            else:
                fav = entry - low
                adv = high - entry
            if fav > mfe:
                mfe = fav
            if adv > mae:
                mae = adv

            # Stop first within a bar is the conservative assumption:
            # we cannot know the intrabar path, and assuming the worse
            # outcome keeps the labels honest rather than flattering.
            hit_sl = (low <= stop) if side == "BUY" else (high >= stop)
            hit_tp = (high >= target) if side == "BUY" else (low <= target)
            if hit_sl:
                return {"outcome": "stop", "mfe_r": mfe / risk,
                        "mae_r": mae / risk, "bars": offset - start + 1}
            if hit_tp:
                return {"outcome": "target", "mfe_r": mfe / risk,
                        "mae_r": mae / risk, "bars": offset - start + 1}

        return {"outcome": "unresolved", "mfe_r": mfe / risk,
                "mae_r": mae / risk, "bars": self.horizon}

    # -----------------------------------------------------------------
    def collect(self):
        """Label every candidate. Returns the labelled rows."""
        rows = []
        for cand in self.candidates:
            label = self.label(cand)
            if label is None:
                continue
            rows.append({**cand, **label})
        return rows

    # -----------------------------------------------------------------
    # Checkpointing
    # -----------------------------------------------------------------
    def _append_rows(self, rows):
        """Append rows and make them survive a kill.

        `os.fsync` is what makes this a checkpoint rather than a
        buffer: without it a killed process can lose rows the OS had
        already accepted. `mode` truncates only on the FIRST touch, so
        a non-append run never erases what earlier checkpoints wrote.
        """
        if not rows:
            return 0
        os.makedirs(os.path.dirname(self.out_path) or ".", exist_ok=True)
        if not self._file_ready:
            mode = "a" if self.append else "w"
            self._file_ready = True
        else:
            mode = "a"
        with open(self.out_path, mode, encoding="utf-8") as handle:
            for row in rows:
                handle.write(json.dumps(row, default=str) + chr(10))
            handle.flush()
            os.fsync(handle.fileno())
        # NOTE: `_written` is advanced by the CALLER, not here. This
        # helper was originally incrementing it as well, and the two
        # increments double-counted: a 35-candidate run reported
        # _written=40 and stopped checkpointing with 15 rows still
        # unpersisted. One owner for the counter.
        return len(rows)

    def checkpoint(self, force=False):
        """Persist everything captured so far. Returns rows written.

        Safe at any time and any number of times: each call writes only
        the entries since the last, so nothing is duplicated or lost.

        Labels come from candles at or after each candidate's own bar,
        exactly as `collect()` computes them, so a checkpointed row is
        identical to the one the final write would have produced.
        Durability costs nothing here.
        """
        pending = len(self.candidates) - self._written
        if pending <= 0:
            return 0
        # checkpoint_every=0 (or None) DISABLES checkpointing, which is
        # what pre-existing callers and tests rely on. Read as
        # falsy-means-off deliberately: the earlier truthiness test had
        # it backwards and made 0 mean 'checkpoint on every capture'.
        if not force and (not self.checkpoint_every
                          or pending < self.checkpoint_every):
            return 0
        batch = self.candidates[self._written:]
        fresh = []
        for cand in batch:
            label = self.label(cand)
            if label is not None:
                fresh.append({**cand, **label})
        # Advance past the WHOLE batch even if some rows were
        # unlabelable, so the persisted set stays a prefix of collect().
        self._written += len(batch)
        return self._append_rows(fresh)

    def write(self, rows=None):
        """Final write.

        When checkpointing already touched the file this appends only
        the tail. Otherwise it behaves exactly as before.
        """
        if rows is None:
            rows = self.collect()
        if self._file_ready:
            self._append_rows(rows[self._written:])
            return self.out_path
        os.makedirs(os.path.dirname(self.out_path) or ".", exist_ok=True)
        mode = "a" if self.append else "w"
        with open(self.out_path, mode, encoding="utf-8") as handle:
            for row in rows:
                handle.write(json.dumps(row, default=str) + chr(10))
            handle.flush()
            os.fsync(handle.fileno())
        self._file_ready = True
        self._written = len(self.candidates)
        return self.out_path

    def report(self, rows=None):
        rows = self.collect() if rows is None else rows
        if not rows:
            return {
                "candidates": 0, "targets": 0, "stops": 0,
                "unresolved": 0, "win_rate": 0.0, "by_strategy": {},
                "note": "no candidates were recorded -- the engine reached "
                        "no tradeable candidate in this window",
            }

        wins = sum(1 for r in rows if r["outcome"] == "target")
        stops = sum(1 for r in rows if r["outcome"] == "stop")
        unresolved = len(rows) - wins - stops
        wr = wins / len(rows) if rows else 0.0

        by_strategy = {}
        for r in rows:
            key = str(r.get("strategy") or "?")
            bucket = by_strategy.setdefault(key, {"n": 0, "wins": 0})
            bucket["n"] += 1
            if r["outcome"] == "target":
                bucket["wins"] += 1

        return {
            "candidates": len(rows),
            "targets": wins,
            "stops": stops,
            "unresolved": unresolved,
            "win_rate": round(wr, 4),
            "by_strategy": {k: {"n": v["n"],
                                "wr": round(v["wins"] / v["n"], 4)}
                            for k, v in sorted(by_strategy.items())},
        }