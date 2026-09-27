"""Offscreen GUI proof (2026-09-27): PnL + positions visible in PAPER and DEMO.

Renders the REAL ModuleManager widgets with REAL service data:
1. PAPER mode  - paper engine position (just written to the store)
                 -> positions panel row + unrealized PnL tile
2. DEMO mode   - real testnet position (BTCUSD size 100, uPnL from
                 the exchange's own mark) -> positions row + PnL tiles
Saves a combined screenshot per mode to backtest_output/gui_proof/.
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication

app = QApplication.instance() or QApplication([])

from app.managers.module_manager import ModuleManager
from app.services.position_service import PositionService
from app.services.portfolio_service import PortfolioService
from app.services.trade_mode_service import execution_mode_service

m = ModuleManager()
positions_service = PositionService()
portfolio_service = PortfolioService()

out_dir = os.path.join("backtest_output", "gui_proof")
os.makedirs(out_dir, exist_ok=True)


def _shoot(mode: str, name: str) -> None:
    rows = positions_service.build()
    if mode == "PAPER":
        # PortfolioService.build() short-circuits on the paper toggle
        # (the live app's own path); enable the toggle exactly as the
        # app's always-on boot does, take the snapshot, then restore.
        from app.services.paper_trading_service import (
            paper_trading_service,
        )

        paper_trading_service.set_enabled(True)
        state = portfolio_service.build()
        paper_trading_service.set_enabled(False)
    else:
        state = portfolio_service.build()
    m.positions.update_positions(rows)
    m.portfolio.update_portfolio(state)
    pix = m.portfolio.grab()
    pix2 = m.positions.grab()
    width = max(pix.width(), pix2.width())
    canvas = QImage(width, pix.height() + pix2.height() + 8,
                    QImage.Format_ARGB32)
    canvas.fill(0xFF101018)
    painter = QPainter(canvas)
    painter.drawPixmap(0, 0, pix)
    painter.drawPixmap(0, pix.height() + 8, pix2)
    painter.end()
    path = os.path.join(out_dir, name)
    canvas.save(path)
    print(f"[{mode}] positions rows: {len(rows)}")
    for row in rows:
        print("   ", {
            k: row.get(k)
            for k in ("symbol", "side", "qty", "entry", "pnl", "source")
        })
    print(
        f"    portfolio: balance={state.balance:,.2f} "
        f"unrealized={state.unrealized_pnl:,.2f} "
        f"realized={state.realized_pnl:,.2f} equity={state.equity:,.2f}"
    )
    print(f"    saved -> {path}")


execution_mode_service.set("PAPER")
_shoot("PAPER", "proof_paper.png")

execution_mode_service.set("DEMO")
_shoot("DEMO", "proof_demo.png")

print("PROOF COMPLETE")
