"""
Demo trade recorder — detects position closes on the Delta demo
(testnet) account from the exchange's own fill records.

TWO SEPARATE OUTPUTS, deliberately never mixed:

- AUTOMATED (AEGIS strategy decisions -> risk-gated orders): recorded
  into the learning feeds (completed_trades.jsonl + SQLite trades
  table, source=DEMO) so the AI trains on system-generated demo
  trades.
- MANUAL (trades the user places by hand on the demo account):
  recorded ONLY into data/execution/demo_manual_trades.jsonl for the
  user's own review. They are NEVER written to any learning feed —
  they are not strategy-driven, so mixing them would poison strategy
  evidence.

Money math is the shared corrected math (storage.size_math with the
config lot sizes: BTC 0.001 / ETH 0.01), so no record needs healing.
Product IDs resolve from the same environment-aware map the order
manager uses. Read-only until armed; never raises into the caller.
"""

import json
import os
import threading
from datetime import datetime, timezone

from app.services.execution_safety_service import execution_safety_service
from core.paths import DATA_DIR

# Learning feeds (AUTOMATED demo closes only).
COMPLETED_TRADES_PATH = DATA_DIR / "trades" / "completed_trades.jsonl"
# User-review trail (MANUAL demo closes; never ingested for learning).
MANUAL_TRADES_PATH = DATA_DIR / "execution" / "demo_manual_trades.jsonl"


def _now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _fill_sort_key(row):
    """Chronological key for a Delta fill row.

    Delta fill ids are opaque 32-char hex strings (verified 2026-09-20 —
    int() on them crashes every poll pass), so ordering uses created_at,
    a UTC ISO timestamp that sorts lexicographically.
    """
    return (str(row.get("created_at") or ""), str(row.get("id") or ""))


def _predates_open(created_at, opened_at_epoch_ms):
    """True if a fill row is older than the trade it was matched to.

    A fill cannot exist before the entry was placed, so this is a hard
    impossibility rather than a heuristic. An unparseable or missing
    stamp returns False (keep the candidate) because discarding a real
    fill loses the measurement, while keeping a stale one only risks a
    value the sign guard downstream will catch anyway.
    """
    if opened_at_epoch_ms is None or not created_at:
        return False
    from execution.latency import _parse_epoch_ms

    fill_ms = _parse_epoch_ms(created_at)
    if fill_ms is None:
        return False
    return fill_ms < float(opened_at_epoch_ms) - 1000.0


def _testnet_product_symbols():
    """product_id -> symbol for the testnet, from the same dynamic
    resolution the order manager uses (static verified fallback)."""
    from execution.order_manager import (
        TESTNET_PRODUCT_IDS,
        resolve_product_ids,
    )

    resolved = resolve_product_ids("testnet") or TESTNET_PRODUCT_IDS
    return {int(pid): symbol for symbol, pid in resolved.items()}


def _lot_size(symbol):
    from config.instruments import lot_size as instrument_lot_size

    size = instrument_lot_size(symbol)
    return float(size) if size else 0.001


class DemoTradeRecorder:
    """
    Detects position closes on the demo account and records them,
    separated by origin: strategy-automated closes go to the learning
    feeds, user-manual closes go to the review-only trail.

    State: {product_id: {lots, entry_price, side, strategy, origin,
    opened_at}} matched against each pass's position rows. A tracked
    product whose size drops is a close (full or partial) of the
    difference. Untracked open positions on known symbols are adopted
    as MANUAL (the user placed them by hand).
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._tracked = {}
        # Fill ids already attributed to a recorded close; a fill is
        # consumed exactly once across passes.
        self._consumed_ids = set()
        self._last_fill_id = {}  # product_id -> newest fill id seen

    # -------------------------------------------------
    # Client
    # -------------------------------------------------

    def _client(self):
        from execution.config import TESTNET_BASE_URL
        from exchange.client import ExchangeClient

        client = ExchangeClient()
        client.base_url = TESTNET_BASE_URL
        client.api_key = os.environ.get("DELTA_TESTNET_API_KEY", "")
        client.api_secret = os.environ.get("DELTA_TESTNET_API_SECRET", "")
        return client

    # -------------------------------------------------
    # Public API
    # -------------------------------------------------

    def poll(self):
        """
        One detection pass. Returns a list of recorded-trade dicts.
        Requires the execution layer armed (this is the execution
        layer's ledger) — otherwise a no-op.
        """
        if not execution_safety_service.is_armed():
            return []
        with self._lock:
            try:
                return self._poll_locked()
            except Exception as error:  # noqa: BLE001
                print("[DEMO RECORDER]", error)
                return []

    def register_entry(
        self, product_id, symbol, side, lots, entry_price=None, strategy=None,
        pending_latency=None,
    ):
        """Track a position AEGIS itself opened (demo automation).

        entry_price is the decision's intended entry level; it is kept
        immutable in intended_entry_price so the close can measure
        execution quality (entry slippage) even though entry_price may
        later be refreshed from exchange position rows.

        `pending_latency` is the LatencyTrace the demo service started
        before submitting. The recorder is the only component that sees
        the FILL (on a later poll), so it completes that trace — which
        is what turns ack_to_fill_ms from null into a number."""
        with self._lock:
            self._tracked[int(product_id)] = {
                "lots": float(lots),
                "entry_price": entry_price,
                "intended_entry_price": entry_price,
                "side": str(side).upper(),
                "strategy": strategy,
                "origin": "AUTOMATED",
                "opened_at": _now_iso(),
                # In-flight latency trace awaiting its fill observation.
                "pending_latency": pending_latency,
                "latency_completed": False,
            }

    def _complete_entry_latency(self, state, symbol, fills):
        """Record the entry fill's latency once, then drop the trace.

        Uses the exchange's own created_at on the fill row where one is
        available, so the number is the exchange's clock rather than our
        poll interval. Falls back to the observation time and says so
        via fill_time_source — a poll-interval number passed off as
        exchange latency would be worse than no number."""
        trace = state.get("pending_latency")
        if trace is None or state.get("latency_completed"):
            return
        created_at = None
        try:
            side = state.get("side")
            order_id = state.get("order_id")
            opened_at = state.get("opened_at_epoch_ms")
            # Matching by side ALONE is the root cause of every
            # impossible ack_to_fill_ms in the journal: _load_fills
            # returns every fill on the account oldest-first, so the
            # match resolved to a stale order from days earlier and
            # re-used it for 200 records across three days. Prefer the
            # exact order_id; fall back to side + a time bound that
            # excludes anything older than this trade was opened.
            fallback = None
            for row in fills or []:
                if str(row.get("side") or "").upper() != side:
                    continue
                stamp = row.get("created_at")
                if not stamp:
                    continue
                row_order_id = row.get("order_id")
                if order_id is not None and row_order_id == order_id:
                    created_at = stamp
                    break
                if fallback is None and not _predates_open(
                    stamp, opened_at
                ):
                    fallback = stamp
            if created_at is None:
                created_at = fallback
        except Exception:  # noqa: BLE001 - never break the close path
            created_at = None
        try:
            from execution.latency import save as save_latency

            trace.mark_fill(exchange_created_at=created_at)
            save_latency(trace)
            state["latency_completed"] = True
            state["pending_latency"] = None
        except Exception as error:  # noqa: BLE001
            print("[DEMO RECORDER] latency completion failed:", error)
            state["latency_completed"] = True
            state["pending_latency"] = None

    def tracked_products(self):
        with self._lock:
            return {
                pid: dict(state) for pid, state in self._tracked.items()
            }

    # -------------------------------------------------
    # Core pass
    # -------------------------------------------------

    def _poll_locked(self):
        product_symbols = _testnet_product_symbols()
        client = self._client()
        fills = self._load_fills(client)
        recorded = []

        # Adopt untracked positions on known symbols — the user's
        # manual demo trades, kept apart from strategy trades.
        for product_id, symbol in product_symbols.items():
            if product_id in self._tracked:
                continue
            try:
                position = self._read_position(client, product_id)
            except Exception:  # noqa: BLE001
                continue
            size = float(position.get("size") or 0) if position else 0.0
            if size > 0:
                self._tracked[product_id] = {
                    "lots": size,
                    "entry_price": position.get("entry_price"),
                    "side": str(position.get("side") or "").upper(),
                    "strategy": "MANUAL",
                    "origin": "MANUAL",
                    "opened_at": None,
                    # Fills existing at adoption time belong to the
                    # opening; only newer fills can be exits.
                    "entry_watermark": self._last_fill_id.get(
                        product_id, ""
                    ),
                }
                recorded.append(
                    {
                        "event": "adopted",
                        "symbol": symbol,
                        "lots": size,
                        "origin": "MANUAL",
                    }
                )

        for product_id in list(self._tracked.keys()):
            state = self._tracked[product_id]
            symbol = product_symbols.get(int(product_id), "BTCUSD")
            try:
                position = self._read_position(client, product_id)
            except Exception as error:  # noqa: BLE001
                print(f"[DEMO RECORDER] position read {symbol}: {error}")
                continue
            size = float(position.get("size") or 0) if position else 0.0

            if size >= state["lots"]:
                # Flat or grew (manual additions ride along): update
                # and keep waiting for the close.
                self._complete_entry_latency(state, symbol, fills)
                if size > state["lots"]:
                    state["lots"] = size
                    state["entry_price"] = (
                        position.get("entry_price") or state["entry_price"]
                    )
                    # Hand additions mean the position is no longer
                    # purely strategy-driven: demote to MANUAL so the
                    # close never reaches the learning feeds.
                    state["origin"] = "MANUAL"
                    state["strategy"] = "MANUAL"
                continue

            # Size dropped: a close happened.
            closed = state["lots"] - size
            exit_fills = self._exit_fills(fills, product_id, state, closed)
            record = self._record_close(
                product_id,
                symbol,
                state,
                closed,
                position,
                exit_fills,
                fills,
            )
            if record:
                recorded.append(record)
                if size <= 0:
                    self._tracked.pop(product_id, None)
                else:
                    state["lots"] = size
                continue
            # Record skipped (observed 2026-09-20: /v2/fills lags the
            # position update, so the exit fill is briefly invisible).
            # Keep the tracked state and retry on the next pass; give
            # up loudly after 10 failed passes (~1 minute at 5s polls).
            state["record_attempts"] = state.get("record_attempts", 0) + 1
            if state["record_attempts"] >= 10:
                print(
                    f"[DEMO RECORDER] {symbol}: close unrecorded after "
                    f"{state['record_attempts']} passes (no exit fill "
                    "prices); dropping tracked state"
                )
                if size <= 0:
                    self._tracked.pop(product_id, None)
                else:
                    state["lots"] = size

        return recorded

    # -------------------------------------------------
    # Exchange reads (both verified against live testnet shapes)
    # -------------------------------------------------

    def _read_position(self, client, product_id):
        """GET /v2/positions?product_id=<id> — result: dict or list
        (param name verified live on testnet; singular required)."""
        payload = client.get(
            "/v2/positions", params={"product_id": product_id}
        )
        raw = (payload or {}).get("result")
        if isinstance(raw, dict):
            raw = [raw]
        for row in raw or []:
            if abs(float(row.get("size") or 0)) > 0:
                return {
                    "size": abs(float(row["size"])),
                    "entry_price": row.get("entry_price"),
                    "side": str(row.get("side") or "").lower(),
                }
        return {"size": 0, "entry_price": None, "side": ""}

    def _load_fills(self, client):
        """GET /v2/fills — rows for known products, oldest first.
        Watermark note: only observed here, never advanced (exit
        matching advances via consumed ids in _exit_fills)."""
        try:
            payload = client.get("/v2/fills", params={"page_size": 100})
        except Exception as error:  # noqa: BLE001
            print("[DEMO RECORDER] fills read:", error)
            return []
        rows = (payload or {}).get("result") or []
        known = set(_testnet_product_symbols()) | set(self._tracked)
        for row in rows:
            product_id = int(row.get("product_id") or 0)
            if product_id in known:
                # Fill ids are opaque hex strings; watermark on the
                # created_at stamp (lexicographically sortable UTC ISO).
                self._last_fill_id[product_id] = max(
                    self._last_fill_id.get(product_id, ""),
                    str(row.get("created_at") or ""),
                )
        return sorted(rows, key=_fill_sort_key)

    def _exit_fills(self, fills, product_id, state, closed_lots):
        """
        Exit fills for this close: rows for the product not yet
        consumed and not pre-dating the position (entry watermark).
        With a known tracked side, match the opposite side oldest
        first. Without one (manual adoption), match newest first —
        exits are chronologically last.
        """
        tracked_side = (state.get("side") or "").upper()
        if tracked_side in ("BUY", "LONG"):
            exit_side = "sell"
        elif tracked_side in ("SELL", "SHORT"):
            exit_side = "buy"
        else:
            exit_side = None
        # Cutoff: fills that predate the position cannot be exits.
        # Adopted positions watermark on the newest fill seen at
        # adoption; registered (automated) entries watermark on the
        # registration timestamp — anything earlier belongs to the
        # entry or to older, unrelated trades.
        cutoff = str(
            state.get("entry_watermark") or state.get("opened_at") or ""
        )
        # Consumption priority: automated closes take the OLDEST
        # opposite-side exits first (fills arrive oldest-first);
        # adopted manual positions have no trusted side, so match
        # NEWEST first — exits are chronologically last.
        candidates = fills if exit_side else list(reversed(fills))
        rows = []
        for row in candidates:
            fill_id = str(row.get("id") or "")
            stamp = str(row.get("created_at") or "")
            if (
                not fill_id
                or fill_id in self._consumed_ids
                or (cutoff and stamp and stamp <= cutoff)
            ):
                continue
            if int(row.get("product_id") or 0) != int(product_id):
                continue
            if (
                exit_side
                and str(row.get("side", "")).lower() != exit_side
            ):
                continue
            rows.append(
                {
                    "id": fill_id,
                    "stamp": stamp,
                    "price": float(row.get("price") or 0),
                    "size": float(row.get("size") or 0),
                    # The exchange's own fee data. Kept whole rather
                    # than narrowed to two fields so a future Delta
                    # field is available without another edit. Read by
                    # execution.realised_fees to derive the ACTUAL
                    # charged rate instead of the configured one.
                    "raw": row,
                }
            )
        taken, out = 0.0, []
        for row in rows:
            if taken >= closed_lots:
                break
            out.append(row)
            taken += row["size"]
            self._consumed_ids.add(row["id"])
        return out

    # -------------------------------------------------
    # Entry-fill quality (Phase 10 slippage)
    # -------------------------------------------------

    def _entry_fills(self, fills, product_id, state, wanted_lots):
        """
        Entry fills for an AUTOMATED registration: same-side fills after
        the registration cutoff, oldest first, up to the registered lots.
        Never consumes ids — a close matches the opposite side, so entry
        fills are never exit candidates and re-polls stay correct.
        Adopted MANUAL positions have no trusted intended price, so their
        entry fills are irrelevant (cutoff = adoption watermark anyway).
        """
        tracked_side = (state.get("side") or "").upper()
        if tracked_side not in ("BUY", "SELL") or wanted_lots <= 0:
            return []
        fill_side = "buy" if tracked_side == "BUY" else "sell"
        cutoff = str(
            state.get("entry_watermark") or state.get("opened_at") or ""
        )
        rows, taken = [], 0.0
        for row in fills or []:
            stamp = str(row.get("created_at") or "")
            if cutoff and stamp and stamp <= cutoff:
                continue
            if int(row.get("product_id") or 0) != int(product_id):
                continue
            if str(row.get("side", "")).lower() != fill_side:
                continue
            rows.append(row)
            taken += float(row.get("size") or 0)
            if taken >= wanted_lots:
                break
        return rows

    def _realized_entry_price(self, fills, product_id, state, position):
        """Realized average entry price: size-weighted entry fills
        first, then the exchange's own position average (available while
        the position still has size); None when neither is known."""
        try:
            lots = float(state.get("lots") or 0)
        except (TypeError, ValueError):
            lots = 0.0
        rows = self._entry_fills(fills, product_id, state, lots)
        if rows:
            total = sum(float(row.get("size") or 0) for row in rows)
            if total > 0:
                return round(
                    sum(
                        float(row.get("price") or 0)
                        * float(row.get("size") or 0)
                        for row in rows
                    )
                    / total,
                    8,
                )
        if (position or {}).get("size", 0) and (position or {}).get(
            "entry_price"
        ):
            try:
                return float(position["entry_price"])
            except (TypeError, ValueError):
                return None
        return None

    # -------------------------------------------------
    # Record
    # -------------------------------------------------

    def _record_close(
        self, product_id, symbol, state, closed_lots, position, exit_fills,
        fills=None,
    ):
        entry_price = float(
            state.get("entry_price")
            or (position or {}).get("entry_price")
            or 0
        )
        if exit_fills:
            size = sum(f["size"] for f in exit_fills) or 1.0
            exit_price = (
                sum(f["price"] * f["size"] for f in exit_fills) / size
            )
        else:
            exit_price = 0.0
        if entry_price <= 0 or exit_price <= 0:
            print(
                f"[DEMO RECORDER] {symbol}: close detected but "
                "fill prices unavailable; skipped"
            )
            return None

        # Direction: the tracked side is authoritative (a manual
        # short's fill side differs); the exchange's position side is
        # the next best; entry-vs-exit sign is the last resort.
        side = (state.get("side") or "").upper()
        if side not in ("BUY", "SELL"):
            position_side = str((position or {}).get("side") or "").upper()
            side = {
                "BUY": "BUY",
                "LONG": "BUY",
                "SELL": "SELL",
                "SHORT": "SELL",
            }.get(position_side)
        if side not in ("BUY", "SELL"):
            side = "SELL" if exit_price < entry_price else "BUY"

        # Execution quality: intended entry level vs realized entry fill.
        # Positive slippage bps = adverse (paid more to buy, received
        # less to sell). MANUAL adoptions have no intended price, so
        # their slippage stays None — honest absence, not a zero.
        intended_entry = state.get("intended_entry_price")
        entry_fill_price = self._realized_entry_price(
            fills, product_id, state, position
        )
        entry_slippage_bps = None
        try:
            if (
                intended_entry is not None
                and entry_fill_price is not None
                and float(intended_entry) > 0
            ):
                direction = 1.0 if side == "BUY" else -1.0
                entry_slippage_bps = round(
                    (float(entry_fill_price) - float(intended_entry))
                    / float(intended_entry)
                    * 10000.0
                    * direction,
                    2,
                )
        except (TypeError, ValueError):
            entry_slippage_bps = None

        origin = state.get("origin") or "MANUAL"
        from storage.size_math import compute_correction

        # The hold span is the ONE thing this writer has and nobody else
        # does: funding accrues per settlement crossed, so without these
        # two stamps every automated close prices as unmeasurable.
        closed_at = _now_iso()
        correction = compute_correction(
            side,
            entry_price,
            exit_price,
            symbol=symbol,
            quantity=closed_lots * _lot_size(symbol),
            opened_at=state.get("opened_at"),
            closed_at=closed_at,
        )

        # ---- Realised fees: what the exchange ACTUALLY charged -----
        # Purely additive. `fees` above stays the modelled figure so
        # the learning corpus is unchanged; this is the measurement
        # that can finally confirm or refute the configured tier.
        from execution.realised_fees import leg_line, line_for, summarise

        lot = _lot_size(symbol)
        entry_rows = self._entry_fills(
            fills, product_id, state, state.get("lots") or closed_lots
        )
        realised = {
            "entry": summarise(entry_rows, symbol, lot, "entry"),
            "exit": summarise(
                [f.get("raw") for f in exit_fills], symbol, lot, "exit"
            ),
        }
        for _leg in ("entry", "exit"):
            _sum = realised[_leg]
            for _fill in _sum["fills"]:
                print("[DEMO RECORDER]", line_for(_fill))
            print("[DEMO RECORDER]", leg_line(_sum))
        record = {
            "signal_id": f"DEMO-{product_id}-{_now_iso()}",
            "time": _now_iso(),
            "symbol": symbol,
            "side": side,
            "entry": entry_price,
            "intended_entry": (
                round(float(intended_entry), 8)
                if intended_entry is not None else None
            ),
            "entry_fill_price": entry_fill_price,
            "entry_slippage_bps": entry_slippage_bps,
            "exit": exit_price,
            "result": correction["result"],
            "pnl": correction["pnl"],
            # ---- Funding: additive, never folded into `pnl` ----
            # `pnl` above stays exactly what it always was so the
            # learning corpus stays comparable row-for-row. These three
            # carry the third cost; None means it could not be priced
            # and `pnl_after_funding` is then None too, rather than a
            # zero that would read as "funding was free".
            "funding_paid": correction["funding_paid"],
            "funding_reason": correction["funding_reason"],
            "pnl_after_funding": correction["pnl_after_funding"],
            "opened_at": correction["opened_at"],
            "closed_at": correction["closed_at"],
            "duration_seconds": correction["duration_seconds"],
            # The holding period under the NAME the learning pipeline
            # reads. Without it, `model_trainer._holding_minutes` reports
            # have_holding=False, every label interval collapses to a
            # point, and the walk-forward's overlap check returns
            # UNKNOWN instead of an answer -- so the leak it exists to
            # find cannot be found. The data was already on this record
            # as opened_at/closed_at; only the vocabulary was missing.
            #
            # None, never 0.0: a genuinely instant hold and a hold whose
            # span we could not read are opposite facts, and rendering
            # the second as the first is how an unknown becomes a
            # measurement.
            "holding_minutes": (
                None
                if correction["duration_seconds"] is None
                else round(correction["duration_seconds"] / 60.0, 4)
            ),
            "quantity": correction["quantity"],
            "leverage": correction["leverage"],
            "fees": correction["fees"],
            "fees_realised": realised,
            "pnl_per_unit": correction["pnl_per_unit"],
            "duration": None,
            "reason": "DEMO FILL",
            "strategy": state.get("strategy") or "MANUAL",
            "regime": None,
            "confidence": None,
            "timeframe": "1m",
            "mode": "SCALP",
            "lots_closed": closed_lots,
            "origin": origin,
            "source": "DEMO" if origin == "AUTOMATED" else "DEMO_MANUAL",
        }

        if origin == "AUTOMATED":
            self._write_learning_feeds(record)
        else:
            self._write_manual_trail(record)
        message = (
            f"DEMO CLOSE ({origin.lower()}) {symbol}: {side} "
            f"{closed_lots} lots entry {entry_price} -> exit "
            f"{round(exit_price, 1)} ({record['result']}, net "
            f"{record['pnl']})"
        )
        if entry_slippage_bps is not None:
            message += f" | entry slippage {entry_slippage_bps}bps"
        self._notify(message)
        return record

    def _write_learning_feeds(self, record):
        """AUTOMATED closes: both learning feeds (JSONL + SQLite)."""
        try:
            COMPLETED_TRADES_PATH.parent.mkdir(parents=True, exist_ok=True)
            with open(
                COMPLETED_TRADES_PATH, "a", encoding="utf-8"
            ) as handle:
                handle.write(json.dumps(record, sort_keys=True) + "\n")
        except OSError as error:
            print("[DEMO RECORDER] write failed:", error)
            return
        try:
            from storage.database.trade_database import TradeDatabase

            TradeDatabase().save(record)
        except Exception as error:  # noqa: BLE001
            print("[DEMO RECORDER] sqlite write failed:", error)

    def _write_manual_trail(self, record):
        """MANUAL closes: review-only trail. NEVER a learning feed —
        manual trades are not strategy-driven and would poison the
        strategy evidence if mixed in."""
        try:
            from core.jsonl_append import append_jsonl

            append_jsonl(record, MANUAL_TRADES_PATH)
        except OSError as error:
            print("[DEMO RECORDER] manual trail write failed:", error)

    def _notify(self, message, level="info"):
        print("[DEMO]", message)
        try:
            from app.services.notification_service import (
                notification_service,
            )

            notification_service.automation_event(message, level)
        except Exception:  # noqa: BLE001
            pass


demo_recorder = DemoTradeRecorder()
