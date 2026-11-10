from dataclasses import dataclass


@dataclass
class TerminalState:

    market: object

    portfolio: object

    positions: object

    orderbook: object

    ai: object

    history: list

    execution_mode: str = "ANALYSIS"
    trade_mode: str = "SCALP"
    paper_account: object | None = None
    paper_report: dict | None = None
    strategy_research: dict | None = None
    strategy_efficiency: dict | None = None

    maker_trial: list | None = None

    uptime: dict | None = None

    funding_goal: dict | None = None

    # The operator-approved slice of the balance the autopilot may size
    # against (app/services/active_wallet_service.py). snapshot() shape:
    # configured/fraction/amount/label plus total_balance/active_balance.
    active_wallet: dict | None = None

    # Cumulative decision-funnel counters (decision/decision_engine.py
    # funnel_snapshot) so the GUI can show why the scanner is or isn't
    # taking trades. None keeps the panel in its "--" placeholder state
    # rather than implying zeroes are real.
    funnel: dict | None = None

    # Closed trades, newest first (2026-10-02: the positions
    # table moved left, this took its slot). Each row carries
    # symbol/side/quantity/realized_pnl/closed_at.
    #
    # SCOPED (2026-10-03): these are the trades of ONE execution mode,
    # named in `closed_trades_mode`. This used to be the paper ledger
    # unconditionally, so a DEMO session showed paper PnL under a
    # heading that said nothing about which book it was — the exact
    # confusion that made demo and paper numbers impossible to compare.
    # Empty is a correct answer for a mode with no closed-trade ledger;
    # showing the OTHER mode's trades is not.
    recently_closed: list | None = None

    # Which execution mode `recently_closed` and `strategy_efficiency`
    # belong to: "PAPER", "DEMO", or None when nothing is shown. The
    # panels render it so a number on screen always names its own book.
    closed_trades_mode: str | None = None
