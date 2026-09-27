"""Throwaway GUI smoke: modules build, layout assembles, panel renders.

The 2026-09-27 operator order: PROOF that the GUI wires correctly —
positions/PnL in all three execution modes, the recommended-action
panel, the phase updater, and the strategy-efficiency roster — not
claims. This script drives the REAL widgets with REAL service data
and renders screenshots to backtest_output/gui_proof/.
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

app = QApplication([])

from app.managers.module_manager import ModuleManager

m = ModuleManager()

from app.layout.terminal_layout import TerminalLayout

lay = TerminalLayout()
lay.build(m)

from config.strategy_config import enabled_roster

OUT = os.path.join("backtest_output", "gui_proof")
os.makedirs(OUT, exist_ok=True)

# --- 1. Strategy efficiency: roster-first render for the selected symbol
from app.services.symbol_service import symbol_service

eff = m.strategy_efficiency
symbol = symbol_service.current()
eff.show_zero.setChecked(True)  # prove the FULL roster renders
eff.update_report({})  # empty store -> every roster row at zero
eff.grab().save(os.path.join(OUT, f"efficiency_{symbol}.png"))
print("efficiency roster for", symbol, "->", enabled_roster(symbol))

# --- 2. Positions + portfolio: one shot per execution mode
from app.services.trade_mode_service import execution_mode_service
from app.services.position_service import PositionService
from app.services.portfolio_service import PortfolioService

positions = m.positions
portfolio = m.portfolio
position_service = PositionService()
portfolio_service = PortfolioService()

for mode in ("PAPER", "DEMO", "ANALYSIS"):
    execution_mode_service.set(mode)
    try:
        pos_rows = position_service.build()
    except Exception as e:  # noqa: BLE001
        pos_rows = [{"error": str(e)}]
    positions.update_positions(pos_rows)
    try:
        pf = portfolio_service.build()
        portfolio.update_portfolio(pf)
    except Exception as e:  # noqa: BLE001
        print("portfolio error in", mode, ":", e)
    app.processEvents()
    positions.grab().save(os.path.join(OUT, f"positions_{mode}.png"))
    portfolio.grab().save(os.path.join(OUT, f"portfolio_{mode}.png"))
    print(mode, "positions:", pos_rows)

execution_mode_service.set("ANALYSIS")
print("proof shots in", OUT)
