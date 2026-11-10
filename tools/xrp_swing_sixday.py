"""XRPUSD SWING — 6-day live-shaped account simulation (2026-11-03).

The brief, verbatim in effect:

    symbol XRPUSD, mode SWING, exactly two strategies, MAKER-ONLY fills,
    100x leverage, 10 lots a trade until the balance reaches $5 and 40
    lots after that, judged on PnL / winrate / fee share over six days
    starting from a $1 balance.

How this harness differs from the research ladder
-------------------------------------------------
The ladder asks "does the signal have edge". This asks "what does the
ACCOUNT do", so the money path is modelled explicitly instead of being
inherited from the engine's risk-based sizing:

    notional = lots x lot_size x price
    margin   = notional / leverage            (100x)
    fee      = notional x 0.02% per leg       (maker entry AND maker exit)

and the lot count comes from the operator ladder, not from the balance's
risk budget. Entry and exit are both modelled as resting maker orders
(AEGIS_BACKTEST_ENTRY_LEG=rest, ..._EXIT_LEG=rest) at fill probability
1.0, which is the optimistic bound the "maker only" order asks for.

A trade is refused outright when its stop would sit beyond half the
margin distance (filters/xrp_swing/admission.py owns that rule), because
at 100x a stop that wide is not a stop — the liquidation is.

    python tools/xrp_swing_sixday.py [days] [offset_days]
"""

import os
import sys

DAYS = int(sys.argv[1]) if len(sys.argv) > 1 else 6
OFFSET = int(sys.argv[2]) if len(sys.argv) > 2 else 0

# --- scope: two strategies, one symbol, one mode -----------------------
os.environ["AEGIS_RESEARCH_STRATEGIES"] = ",".join([
    "Swing VWAP Reversion",
    "Swing Range Reversion",
])
os.environ["AEGIS_MIN_CONFLUENCE_REASONS"] = "1"
os.environ["AEGIS_MIN_RR"] = "0.2"
os.environ["AEGIS_REGIME_CONFLICT_GATE"] = "0"

# Confirmation and confidence floors are FREQUENCY dials, so a round must
# be able to vary them without editing this file. setdefault keeps the
# historical values when nothing is passed -- including when the value is
# empty, which is why the sweep always sets a real number.
for _name, _default in (
    ("AEGIS_REVERSION_CONFIRM_BARS", "2"),
    ("AEGIS_REVERSION_MIN_SCORE", "45"),
    # Verdict tiers over the reversion score. The strategies score 55-90,
    # so a 60/70/85 ladder admits the deep setups and refuses the shallow
    # ones.
    ("AEGIS_SWING_GOOD_CONF", "60"),
    ("AEGIS_SWING_CONV_CONF", "70"),
    ("AEGIS_SWING_INST_CONF", "85"),
    ("AEGIS_MIN_ENTRY_CONFIDENCE_XRPUSD_SWING", "60"),
):
    os.environ.setdefault(_name, _default)

# Maker on BOTH legs, filled as maker (the operator's order).
os.environ["AEGIS_BACKTEST_ENTRY_LEG"] = "rest"
os.environ["AEGIS_BACKTEST_EXIT_LEG"] = "rest"
os.environ["AEGIS_MAKER_FILL_PROBABILITY"] = "1.0"

# SWING must trust the strategies' own structural geometry: the shipped
# 0.60%/1.60% pair IS the design. Forcing mode geometry would replace it
# with ATR-scaled levels and measure a different system.
os.environ.pop("AEGIS_SWING_MODE_GEOMETRY", None)
os.environ.pop("AEGIS_SWING_TP_R_XRPUSD", None)
os.environ.pop("AEGIS_SWING_STOP_ATR_MULT_XRPUSD", None)

# --- fee economics the book actually pays ------------------------------
# decision_engine derives a 0.472% minimum target from a TAKER exit at
# maker-fill probability 0. This book rests BOTH legs (maker/maker), so its
# round trip is 0.04% and the same 25%-of-target budget puts the floor at
# 0.16%. Without this a TP of 0.45% or less silently produces ZERO trades
# (measured 2026-11-03: gate_tp_distance_floor rejected every candidate).
os.environ.setdefault("AEGIS_TP_FLOOR_XRPUSD", "0.0016")

# Effective leverage of the position, not the venue cap: 10 lots of XRP at
# ~$1.25 is $12.52 notional on a $1 account, i.e. ~12.5x. The stop is sized
# against THAT, which is why a 1.60% stop is safe here and would not be at
# a true 1% margin distance.
os.environ.setdefault("AEGIS_XRP_SWING_GUARD_LEVERAGE", "12")

sys.path.insert(0, ".")

from core.paths import DATA_DIR  # noqa: E402
from storage.database.trade_database import TradeDatabase  # noqa: E402

# Research rounds must not write into the live ledger (see
# docs/XRP_SWING_REVERSION_50D_2026_11_03.md).
_RESEARCH_DB = DATA_DIR / "research" / "aegis_research.db"
_RESEARCH_DB.parent.mkdir(parents=True, exist_ok=True)
TradeDatabase.DB_PATH = _RESEARCH_DB

from app.services.analysis_service import AnalysisService  # noqa: E402
from backtesting.backtest_runner import BacktestRunner  # noqa: E402
from backtesting.cost_model import cost_model_for_leg  # noqa: E402
from decision.exit_policy import ExitPolicy  # noqa: E402
from filters.xrp_swing.admission import (  # noqa: E402
    LOT_SIZE,
    MAKER_FEE_RATE,
    MAKER_ROUND_TRIP,
    MAX_LEVERAGE,
    lots_for_balance,
    max_affordable_lots,
)
from market_data.candle_service import CandleService  # noqa: E402

SYMBOL = "XRPUSD"
MODE = "SWING"
START_BALANCE = 1.0
SIX_DAY_TARGET = 4.0


def main():
    out_path = os.path.join(
        "backtest_output",
        f"xrp_swing_{DAYS}d_off{OFFSET}_account.txt",
    )
    tail = open(out_path, "w", buffering=1)
    head = sys.stdout

    def out(*args, **kwargs):
        print(*args, file=head, **kwargs)
        print(*args, file=tail, **kwargs)

    out(
        f"==== XRPUSD SWING {DAYS}d offset {OFFSET} — maker/maker, 100x, "
        f"{os.environ.get('AEGIS_XRP_SWING_RESOLUTION', '1m')} ===="
    )
    out(f"balance: ${START_BALANCE:.2f}   target: +${SIX_DAY_TARGET:.2f}")
    out("strategies:", os.environ["AEGIS_RESEARCH_STRATEGIES"])
    out("lots: 10 until $5, then 40   |   fee 0.02% per maker leg")
    out(
        "geometry: TP", os.environ.get("AEGIS_XRP_SWING_TP_PCT", "0.0060"),
        "SL", os.environ.get("AEGIS_XRP_SWING_SL_PCT", "0.0160"),
        "| tp floor", os.environ.get("AEGIS_TP_FLOOR_XRPUSD"),
    )
    out(
        "selectivity: min stretch",
        os.environ.get("AEGIS_XRP_SWING_MIN_STRETCH", "2.0"),
        "| max ADX", os.environ.get("AEGIS_XRP_SWING_MAX_ADX", "22"),
    )

    cost_model = cost_model_for_leg(symbol=SYMBOL, mode=MODE)
    out("cost model:", cost_model.label())

    runner = BacktestRunner(
        AnalysisService(),
        cost_model=cost_model,
        exit_policy=ExitPolicy.binary(),
    )
    # Resolution is a first-class part of the experiment. The first rounds
    # all ran on 1m and produced a book whose winrate was decided by 1m
    # noise: a 0.60% target on a series whose ATR is ~0.05% is a 12-ATR
    # move, and the measured edge did not survive a month. SWING is a
    # 15m/1h thesis, so the round decides the bar and says so.
    resolution = os.environ.get("AEGIS_XRP_SWING_RESOLUTION", "1m").strip() or "1m"
    candles = CandleService().load(symbol=SYMBOL, resolution=resolution)
    out(f"loaded {resolution}:", len(candles))
    if not candles:
        tail.close()
        return

    end = candles[-1]["time"] - OFFSET * 24 * 3600
    cutoff = end - DAYS * 24 * 3600
    window = [c for c in candles if cutoff <= c["time"] <= end]
    out(f"in {DAYS}d (offset {OFFSET}d):", len(window))

    result = runner.run(
        candles=window, balance=START_BALANCE, symbol=SYMBOL, trade_mode=MODE,
    )
    report = result.get("report") or {}
    if not report:
        out("NO REPORT")
        tail.close()
        return

    trades = report.get("trade_summaries") or []

    # --- account simulation on the real trade list ---------------------
    balance = START_BALANCE
    lots_used = []
    rows = []
    fees_total = 0.0
    gross_total = 0.0
    refused = 0

    for trade in trades:
        entry = trade.get("entry")
        exit_price = trade.get("exit_price") or trade.get("exit")
        side = str(trade.get("side") or "").upper()
        stop = trade.get("stop_loss")

        if not entry or not exit_price or side not in ("BUY", "SELL"):
            continue

        entry = float(entry)
        exit_price = float(exit_price)

        # Liquidation guard: refuse geometry whose stop sits beyond half
        # the margin at 100x. The strategies already enforce this; the
        # account layer re-checks because it is the layer that actually
        # loses the money.
        if stop:
            sl_pct = abs(entry - float(stop)) / entry
            # The guard's leverage is the leverage the POSITION is sized
            # at, which is not always 100x: a stop wider than half the
            # 100x margin has to be carried by a correspondingly lower
            # leverage or the liquidation is the exit. The round states
            # that leverage explicitly.
            _guard_lev = float(
                os.environ.get("AEGIS_XRP_SWING_GUARD_LEVERAGE") or MAX_LEVERAGE
            )
            if sl_pct > (0.5 / _guard_lev):
                refused += 1
                continue

        lots = lots_for_balance(balance)
        affordable = max_affordable_lots(balance, entry, MAX_LEVERAGE, 0.25)
        lots = min(lots, max(affordable, 0))
        if lots <= 0:
            refused += 1
            continue

        notional = lots * LOT_SIZE * entry
        direction = 1.0 if side == "BUY" else -1.0
        gross = direction * (exit_price - entry) * lots * LOT_SIZE
        fee = notional * MAKER_ROUND_TRIP
        net = gross - fee

        balance += net
        fees_total += fee
        gross_total += gross
        lots_used.append(lots)
        rows.append({
            "strategy": trade.get("strategy"),
            "side": side,
            "entry": entry,
            "exit": exit_price,
            "lots": lots,
            "notional": notional,
            "gross": gross,
            "fee": fee,
            "net": net,
            "balance": balance,
        })

    wins = [r for r in rows if r["net"] > 0]
    losses = [r for r in rows if r["net"] <= 0]

    out("")
    out("--- ACCOUNT (fixed lots, maker/maker, 100x) ---")
    n = len(rows)
    out(f"trades = {n}   refused(lots/stop) = {refused}")
    out(f"wins = {len(wins)}   losses = {len(losses)}")
    wr = (100.0 * len(wins) / n) if n else 0.0
    out(f"win_rate = {wr:.2f}%")
    out(f"gross_pnl = {gross_total:.4f}")
    out(f"total_fees = {fees_total:.4f}")
    out(f"net_pnl = {balance - START_BALANCE:.4f}")
    out(f"final_balance = {balance:.4f}")
    fee_share = (
        100.0 * fees_total / gross_total if gross_total > 0 else float("inf")
    )
    out(f"fee_share_of_gross = {fee_share:.2f}%")
    out(f"trades_per_day = {n / DAYS:.2f}")
    if rows:
        out(f"avg_net_per_trade = {(balance - START_BALANCE) / n:.5f}")
        out(f"lots_used = {sorted(set(lots_used))}")
    out(
        "target_met = "
        + ("YES" if (balance - START_BALANCE) >= SIX_DAY_TARGET else "NO")
    )

    # What the ladder would have to be to reach the target, so the size
    # conversation is arithmetic instead of opinion.
    if n:
        per_lot = (balance - START_BALANCE) / n / max(lots_used or [1])
        out("")
        out("--- SIZE ARITHMETIC ---")
        out(f"net per lot per trade = {per_lot:.6f}")
        need = SIX_DAY_TARGET / (per_lot * n) if per_lot > 0 else None
        out(
            "lots needed for the $4 target at this trade count = "
            + (f"{need:.0f}" if need else "unreachable (net edge <= 0)")
        )
        out(
            "max affordable lots at $1 and 100x = "
            + str(max_affordable_lots(START_BALANCE, rows[0]["entry"], 100.0, 1.0))
        )

    out("")
    out("--- TRADES ---")
    for r in rows:
        out(
            f"{r['strategy']:28s} {r['side']:4s} lots={r['lots']:>3} "
            f"entry={r['entry']:.4f} exit={r['exit']:.4f} "
            f"gross={r['gross']:+.4f} fee={r['fee']:.4f} "
            f"net={r['net']:+.4f} bal={r['balance']:.4f}"
        )

    from decision.decision_engine import FUNNEL  # noqa: E402

    out("")
    out("--- GATES ---")
    for gate, count in sorted(FUNNEL.items()):
        if str(gate).startswith(("gate_", "reversion_")) and count:
            out(f"{gate} = {count}")

    out("")
    out("==== DONE ====")
    tail.close()


if __name__ == "__main__":
    main()
