"""
Position Service — one owner of "what is an open position" for the GUI.

The operator's execution mode selects the SOURCE (2026-09-26 spec):

- PAPER   : the PAPER_SYSTEM virtual account's positions.
- DEMO    : the Delta TESTNET demo account (where demo orders land;
            DeltaService routes the client).
- ANALYSIS: the real-money Delta account, read-only — the operator
            watches actual exposure while the app only analyses.

Every source reports ALL symbols in one call (the exchange endpoint
returns every USDT product at once; paper positions are a dict keyed
by symbol) — the old GUI-symbol filter is why positions on symbols
other than the selected one were invisible. Each row carries a
"source" tag (PAPER / DEMO / LIVE) so the panel shows where it came
from.
"""

from app.services.delta_service import DeltaService


class PositionService:

    def __init__(self):
        self.delta = DeltaService()

    def build(self):
        mode = self._execution_mode()
        if mode == "PAPER":
            return self._paper_rows()
        return self._exchange_rows(mode)

    @staticmethod
    def for_symbol(rows, symbol):
        """Rows for ONE symbol — the decision pipeline's contract
        (position = the operator's position on the analyzed symbol,
        not a cross-symbol list)."""
        want = str(symbol or "").upper()
        if not want:
            return []
        return [
            row
            for row in (rows or [])
            if str(row.get("symbol", "")).upper() == want
        ]

    # -------------------------------------------------
    # PAPER_SYSTEM positions (virtual account)
    # -------------------------------------------------

    def _paper_rows(self):
        try:
            from app.services.paper_trading_service import (
                paper_trading_service,
            )

            engine = paper_trading_service.engine
            rows = []
            for symbol, pos in engine.positions.items():
                price = engine.prices.get(symbol, pos.entry_price)
                rows.append({
                    "symbol": symbol,
                    "side": str(getattr(pos.side, "value", pos.side)),
                    "qty": pos.remaining_quantity,
                    "entry": pos.entry_price,
                    "pnl": pos.unrealized_pnl(price),
                    "source": "PAPER",
                    "strategy": pos.strategy,
                })
            return rows
        except Exception as e:  # noqa: BLE001 - panel must never die
            print("PositionService(paper):", e)
            return []

    # -------------------------------------------------
    # Exchange positions (demo testnet or real money, per mode)
    # -------------------------------------------------

    def _exchange_rows(self, mode):
        try:
            positions = self.delta.get_all_positions()
            if not positions:
                return []
            if isinstance(positions, dict):
                positions = [positions]
            source = "DEMO" if mode == "DEMO" else "LIVE"
            rows = []
            for pos in positions:
                if not isinstance(pos, dict):
                    continue
                size = float(pos.get("size", 0) or 0)
                if size == 0:
                    # The broker keeps zero-size rows for closed
                    # positions; only real exposure renders.
                    continue
                rows.append({
                    "symbol": pos.get("product_symbol")
                    or pos.get("symbol")
                    or "?",
                    "side": ("LONG" if size > 0 else "SHORT"),
                    "qty": abs(size),
                    "entry": float(pos.get("entry_price", 0) or 0),
                    "pnl": float(
                        pos.get("unrealized_pnl", 0) or 0
                    ),
                    "realized_pnl": float(
                        pos.get("realized_pnl", 0) or 0
                    ),
                    "source": source,
                    "strategy": "",
                })
            return rows
        except Exception as e:  # noqa: BLE001 - panel must never die
            print("PositionService(exchange):", e)
            return []

    @staticmethod
    def _execution_mode():
        try:
            from app.services.trade_mode_service import (
                execution_mode_service,
            )

            return str(execution_mode_service.current()).upper()
        except Exception:  # noqa: BLE001 - fail open to paper rows only
            return "ANALYSIS"
