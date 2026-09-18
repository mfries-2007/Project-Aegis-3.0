"""
Demo trade recorder — closes positions from real testnet fills and
appends to the same completed_trades.jsonl feed the GUI ledger and
learning DB already read.

Why fills, not local math: the user trades the demo account by hand
too. Manual and automated trades both must land in the learning feed.
The recorder derives each close from the exchange's own fill records
(entry price from the position, exits from fill prices), then runs
the shared corrected money math (storage.size_math.compute_correction
via TradeLogger's write-time path) so no record ever needs healing.

Lot sizes are the symbol constants (BTC 0.001, ETH 0.01) the rest of
AEGIS uses; the account's product-level size stays canonical for
matching only.

Read-only until the execution safety layer is armed; then one
GET /v2/fills + /v2/positions poll per pass. Never raises into the
caller.
"""

import json
import os
import threading
from datetime import datetime, timezone

from app.services.execution_safety_service import execution_safety_service
from core.paths import DATA_DIR

COMPLETED_TRADES_PATH = DATA_DIR / "trades" / "completed_trades.jsonl"
PRODUCT_SYMBOLS = {84: "BTCUSD", 1699: "ETHUSD"}  # testnet universe


def _now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class DemoTradeRecorder:
    """
    Detects position closes on the demo account and records them as
    completed trades with corrected money math.

    State: {product_id: {lots, entry_price, side, strategy, opened_at}}
    matched against each pass's position rows. A tracked product whose
    size drops is a close (full or partial) of the difference. Manual
    trades on tracked symbols are adopted automatically, so both
    hand-placed and AEGIS-placed demo trades reach the learning feed.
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
        self, product_id, symbol, side, lots, entry_price=None, strategy=None
    ):
        """Track a position AEGIS itself opened (demo automation)."""
        with self._lock:
            self._tracked[int(product_id)] = {
                "lots": float(lots),
                "entry_price": entry_price,
                "side": str(side).upper(),
                "strategy": strategy,
                "opened_at": _now_iso(),
            }

    def tracked_products(self):
        with self._lock:
            return dict(self._tracked)

    # -------------------------------------------------
    # Core pass
    # -------------------------------------------------

    def _poll_locked(self):
        client = self._client()
        fills = self._load_fills(client)
        recorded = []

        # Adopt untracked positions on known symbols — the user's
        # manual demo trades ride the same recorder.
        for product_id, symbol in PRODUCT_SYMBOLS.items():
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
                    "opened_at": None,
                    # Fills existing at adoption time belong to the
                    # opening; only newer fills can be exits.
                    "entry_watermark": self._last_fill_id.get(
                        product_id, 0
                    ),
                }
                recorded.append(
                    {
                        "event": "adopted",
                        "symbol": symbol,
                        "lots": size,
                    }
                )

        for product_id in list(self._tracked.keys()):
            state = self._tracked[product_id]
            symbol = PRODUCT_SYMBOLS.get(int(product_id), "BTCUSD")
            try:
                position = self._read_position(client, product_id)
            except Exception as error:  # noqa: BLE001
                print(f"[DEMO RECORDER] position read {symbol}: {error}")
                continue
            size = float(position.get("size") or 0) if position else 0.0

            if size >= state["lots"]:
                # Flat or grew (manual additions ride along): update
                # and keep waiting for the close.
                if size > state["lots"]:
                    state["lots"] = size
                    state["entry_price"] = (
                        position.get("entry_price") or state["entry_price"]
                    )
                continue

            # Size dropped: a close happened.
            closed = state["lots"] - size
            exit_fills = self._exit_fills(fills, product_id, state, closed)
            record = self._record_close(
                product_id, symbol, state, closed, position, exit_fills
            )
            if record:
                recorded.append(record)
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
        for row in rows:
            product_id = int(row.get("product_id") or 0)
            if product_id in PRODUCT_SYMBOLS:
                self._last_fill_id[product_id] = max(
                    self._last_fill_id.get(product_id, 0),
                    int(row.get("id") or 0),
                )
        return sorted(rows, key=lambda r: int(r.get("id") or 0))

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
        watermark = int(state.get("entry_watermark") or 0)
        rows = []
        for row in fills:
            fill_id = int(row.get("id") or 0)
            if fill_id in self._consumed_ids or fill_id <= watermark:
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
                    "price": float(row.get("price") or 0),
                    "size": float(row.get("size") or 0),
                }
            )
        rows.sort(key=lambda r: r["id"], reverse=exit_side is None)
        taken, out = 0.0, []
        for row in rows:
            if taken >= closed_lots:
                break
            out.append(row)
            taken += row["size"]
            self._consumed_ids.add(row["id"])
        return out

    # -------------------------------------------------
    # Record
    # -------------------------------------------------

    def _record_close(
        self, product_id, symbol, state, closed_lots, position, exit_fills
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

        from storage.size_math import compute_correction

        # The closed lot count is the actual quantity: min-lot units
        # x lot size (BTC 0.001 / ETH 0.01), net of fees.
        lot_size = {
            "BTCUSD": 0.001,
            "ETHUSD": 0.01,
        }.get(symbol, 0.001)
        correction = compute_correction(
            side,
            entry_price,
            exit_price,
            symbol=symbol,
            quantity=closed_lots * lot_size,
        )
        record = {
            "signal_id": f"DEMO-{product_id}-{_now_iso()}",
            "time": _now_iso(),
            "symbol": symbol,
            "side": side,
            "entry": entry_price,
            "exit": exit_price,
            "result": correction["result"],
            "pnl": correction["pnl"],
            "quantity": correction["quantity"],
            "leverage": correction["leverage"],
            "fees": correction["fees"],
            "pnl_per_unit": correction["pnl_per_unit"],
            "duration": None,
            "reason": "DEMO FILL",
            "strategy": state.get("strategy") or "MANUAL",
            "regime": None,
            "confidence": None,
            "timeframe": "1m",
            "mode": "SCALP",
            "lots_closed": closed_lots,
            "source": "DEMO",
        }
        try:
            COMPLETED_TRADES_PATH.parent.mkdir(parents=True, exist_ok=True)
            with open(
                COMPLETED_TRADES_PATH, "a", encoding="utf-8"
            ) as handle:
                handle.write(json.dumps(record, sort_keys=True) + "\n")
        except OSError as error:
            print("[DEMO RECORDER] write failed:", error)
            return None
        # The SQLite trades table is the feed the learning DB and the
        # Excel export read (ingest_all -> TradeDatabase().all()); a
        # demo close must land there too or it never trains anything.
        try:
            from storage.database.trade_database import TradeDatabase

            TradeDatabase().save(record)
        except Exception as error:  # noqa: BLE001
            print("[DEMO RECORDER] sqlite write failed:", error)
        self._notify(
            f"DEMO CLOSE {symbol}: {side} {closed_lots} lots "
            f"entry {entry_price} -> exit {round(exit_price, 1)} "
            f"({record['result']}, net {record['pnl']})"
        )
        return record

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
