"""
Position Service — one owner of "what is an open position" for the GUI.

Two sources, selected by the operator's execution mode:

- PAPER positions (the PAPER_SYSTEM virtual account): shown in EVERY
  mode. They are the background accrual layer's output; hiding them
  behind the mode dropdown is what made "open trades invisible"
  (2026-09-26). Paper money is virtual — there is nothing to protect.
- EXCHANGE positions (live or Delta testnet demo, per DeltaService's
  mode routing): shown when the mode is DEMO — the mode the operator
  selects to place and watch real testnet demo orders. In ANALYSIS and
  PAPER modes the exchange view stays out of the way, and the demo
  broker zeroes closed positions (size=0 rows), so the size filter is
  load-bearing.

Every row is tagged with a "source" field so the GUI can show where it
comes from.
"""

from app.services.delta_service import DeltaService
from app.services.symbol_service import symbol_service


class PositionService:

    def __init__(self):
        self.delta = DeltaService()
        self.symbol = symbol_service

    def build(self):
        rows = self._paper_rows()
        if self._execution_mode() == "DEMO":
            rows.extend(self._exchange_rows())
        return rows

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
    # Exchange positions (live or demo, per DeltaService routing)
    # -------------------------------------------------

    def _exchange_rows(self):
        try:
            positions = self.delta.get_positions()
            current = self.symbol.current()
            if not positions:
                return []
            if isinstance(positions, dict):
                positions = [positions]
            rows = []
            for pos in positions:
                product = (
                    pos.get("product_symbol")
                    or pos.get("symbol")
                    or ""
                )
                if product != current:
                    continue
                size = float(pos.get("size", 0) or 0)
                if size == 0:
                    continue
                rows.append({
                    "symbol": product,
                    "side": pos.get("side", "-"),
                    "qty": size,
                    "entry": pos.get("entry_price", 0),
                    "pnl": pos.get("unrealized_pnl", 0),
                    "source": "DEMO",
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
