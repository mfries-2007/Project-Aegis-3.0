"""
Risk engine — Step 5 of docs/REAL_MONEY_READINESS.md.

Pure gate + sizing math. Owns nothing (no account state, no trades,
no persistence): every input comes from the caller, so the same engine
serves backtest rehearsal, paper trading, and the (still-disconnected)
execution layer. No I/O except the audit line when enforcement logs.

Correlation check: BTC and ETH move together far more than either moves
against the other, so AEGIS treats the crypto majors as one correlated
cluster — a new position in a symbol already exposed in the cluster is
rejected. The `correlation_matrix` parameter exists because the doc's
signature includes it, but default behavior (None → full cluster
overlap) is deliberately the conservative one.

Lot math: sizing output is whole lots from config/instruments.py —
never fractional — mirroring the size-math rule already fixed in the
trade feeds. Rejected candidates return a machine-readable reason and
are audited.
"""

import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone

from config.instruments import get_spec

EXECUTION_DIR_DEFAULT = "data/execution"
AUDIT_FILE = "audit.jsonl"

# Where those audit lines go. Empty means "resolve at call time", which
# is the production behaviour (AEGIS_BASE_DIR override, else
# core.paths.DATA_DIR/execution).
#
# The indirection exists because this module kept its OWN _audit, separate
# from execution.safety._audit, and it recomputed the directory from
# DATA_DIR on every call. Nothing could redirect it, so every pytest run
# appended risk-gate decisions to the LIVE data/execution/audit.jsonl —
# mixed in among the real entries were fixture rows like a 1000-lot
# BTCUSD order at 77,900 with balance 10000, which read as a production
# sizing catastrophe. tests/conftest.py now redirects this constant
# into a session sandbox; see tests/test_execution_journal_quarantine.py.
AUDIT_DIR = ""


@dataclass(frozen=True)
class RiskLimits:
    """Hard caps the pilot must respect (readiness-doc constraints)."""

    max_risk_per_trade: float = 0.02  # 2% of account balance
    max_daily_drawdown: float = 0.05  # 5% of daily starting equity
    max_consecutive_losses: int = 5  # matches ValidationThresholds
    max_open_positions: int = 1
    # OPERATOR INSTRUCTION 2026-10-18 (standing until the funding goal
    # completes): cap raised 1.0 -> 100.0. At the old 1.0x cap, margin
    # (== notional) was the binding wall that refused every trade on a
    # ~$0.85 account — measured: 1 XRPUSD lot = $1.27 notional, so the
    # gate refused "not affordable" on 90/90 FVG-valid ticks. The cap
    # is a CEILING the gate refuses above, not a target: sizing still
    # sets effective leverage per trade (lots = risk% / stop distance;
    # ~6x at current XRP numbers). Recorded in
    # docs/LEVERAGE_DEVIATION_100X_2026_10_18.md with the measured
    # liquidation and fee math. Venue-side leverage tiers may bind
    # lower than this cap — a venue refusal is not a code bug.
    max_leverage: float = 100.0
    max_notional: float = 250.0  # $ cap per position (micro-live scale)
    max_correlated_positions: int = 1
    correlation_cluster: frozenset = frozenset({"BTCUSD", "ETHUSD"})


@dataclass
class AccountState:
    """Everything the engine needs to know about the account, now."""

    balance: float
    peak_equity: float
    daily_start_equity: float
    current_equity: float
    consecutive_losses: int
    open_positions: list = field(default_factory=list)
    # open_positions items: {"symbol": "BTCUSD", "side": "BUY",
    # "quantity": 0.001, "notional": 77.9, "leverage": 1.0}


class RiskViolation(RuntimeError):
    """A candidate trade failed a hard risk gate."""


def calculate_position_size(
    account_balance: float,
    risk_per_trade_pct: float,
    entry: float,
    stop_loss: float,
    symbol: str = "BTCUSD",
) -> dict:
    """
    Risk-based position size in whole lots.

    Balance × risk% is the max loss tolerated; the per-stop distance
    (entry − stop) converts that into quantity; quantity ÷ lot size
    floors to whole lots (0 → reject). Returns dict with quantity,
    lots, risk_amount, and the notional at entry.
    """
    if account_balance <= 0:
        raise RiskViolation("account_balance must be positive")
    if risk_per_trade_pct <= 0 or risk_per_trade_pct > 0.05:
        raise RiskViolation(
            "risk_per_trade_pct must be in (0, 0.05]; above 5% is not "
            "a defensible per-trade risk for this system"
        )
    entry = float(entry)
    stop = float(stop_loss)
    if entry <= 0 or stop <= 0:
        raise RiskViolation("entry and stop_loss must be positive")
    stop_distance = abs(entry - stop)
    if stop_distance <= 0:
        raise RiskViolation("entry and stop_loss must differ")

    spec = get_spec(symbol)
    lot = float(spec.lot_size)
    risk_amount = account_balance * risk_per_trade_pct
    quantity = risk_amount / stop_distance
    # Epsilon-tolerant floor: 1.0 // 0.001 must be 1000 lots, not 999
    # (binary float makes the ratio land just under the boundary).
    lots = int((quantity / lot) + 1e-9)
    if lots < 1:
        raise RiskViolation(
            f"risk budget {risk_amount:.2f} cannot fund one lot "
            f"({lot} {symbol}) at stop distance {stop_distance:.2f}"
        )
    sized_quantity = lots * lot
    return {
        "symbol": symbol,
        "lots": lots,
        "quantity": sized_quantity,
        "risk_amount": risk_amount,
        "stop_distance": stop_distance,
        "notional": sized_quantity * entry,
        "lot_size": lot,
    }


def check_daily_drawdown_limit(
    current_equity: float,
    peak_equity: float,
    max_drawdown_pct: float,
) -> bool:
    """
    True while equity is within the drawdown limit of the day's peak.

    peak_equity <= 0 means "no peak yet" → allowed (nothing drawn down
    from).
    """
    if peak_equity <= 0:
        return True
    if current_equity > peak_equity:
        return True
    drawdown = (peak_equity - current_equity) / peak_equity
    return drawdown <= max_drawdown_pct


def check_consecutive_loss_limit(
    consecutive_losses: int,
    max_consecutive: int,
) -> bool:
    """True while the streak is under the halt threshold."""
    return consecutive_losses < max_consecutive


def check_correlation_exposure(
    open_positions: list,
    new_symbol: str,
    correlation_matrix=None,
    cluster=None,
) -> bool:
    """
    True if adding new_symbol keeps correlated exposure within limits.

    The crypto majors form one cluster: any existing position in the
    cluster blocks a new cluster position. `correlation_matrix` is
    accepted for the doc's signature but unused — default behavior is
    the conservative cluster rule, which needs no matrix.
    """
    del correlation_matrix  # see docstring
    cluster = cluster or {"BTCUSD", "ETHUSD"}
    new_symbol = str(new_symbol).upper()
    if new_symbol not in cluster:
        return True  # outside the majors: no correlated exposure created
    # Inside the cluster: any existing cluster position (including the
    # same symbol — no scaling into an exposed cluster) blocks the add.
    exposed = any(
        str(pos.get("symbol", "")).upper() in cluster
        for pos in open_positions
    )
    return not exposed


def check_max_notional(
    open_positions: list,
    new_notional: float,
    limits: RiskLimits,
) -> bool:
    """True while the total notional across positions stays under cap."""
    total = sum(float(pos.get("notional", 0.0)) for pos in open_positions)
    return (total + float(new_notional)) <= limits.max_notional


def _resolve_audit_dir() -> str:
    """Audit directory: the explicit AUDIT_DIR override, else production."""
    if AUDIT_DIR:
        return str(AUDIT_DIR)
    base = os.environ.get("AEGIS_BASE_DIR")
    if base:
        return os.path.join(base, "data", "execution")
    from core.paths import DATA_DIR

    return str(DATA_DIR / "execution")


def _audit(event: dict) -> None:
    """Append one audit line; audit failure never blocks the gate."""
    try:
        directory = _resolve_audit_dir()
        os.makedirs(directory, exist_ok=True)
        entry = {
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            **event,
        }
        with open(
            os.path.join(directory, AUDIT_FILE), "a", encoding="utf-8"
        ) as handle:
            handle.write(json.dumps(entry, sort_keys=True) + "\n")
    except (OSError, ImportError, TypeError, ValueError):
        pass


# The checks in `enforce_risk_limits` that measure EXPOSURE GROWTH
# against the current book. A reduce-only close fails none of them by
# construction: it shrinks exposure or leaves it alone. See the
# `reduce_only` argument.
EXPOSURE_GROWTH_CHECKS = frozenset(
    {"correlation_exposure", "max_open_positions", "max_notional"}
)


def enforce_risk_limits(
    candidate: dict,
    account_state: AccountState,
    risk_limits: RiskLimits | None = None,
    reduce_only: bool = False,
) -> bool:
    """
    Full gate for one candidate trade. Returns True only if every
    check passes; otherwise raises RiskViolation with the first failed
    gate named (machine-readable via str(exc)).

    `reduce_only=True` is a CLOSE. It cannot grow exposure, so the three
    growth checks (EXPOSURE_GROWTH_CHECKS) are skipped and the skip is
    audited by name. Keeping them on refuses the one order that fixes an
    over-cap book: measured 2026-10-16 on the demo account, three stale
    legs against max_open_positions=1 and max_notional=250 refused EVERY
    close -- "risk gate failed: max_open_positions" for XRPUSD and
    PAXGUSD, "correlation_exposure" for ETHUSD. The halt guards (daily
    drawdown, consecutive losses) and the leverage cap are NOT exempt: a
    close is still an order, and a halted account is halted.
    """
    limits = risk_limits or RiskLimits()
    symbol = str(candidate.get("symbol", "")).upper()
    checks = [
        (
            "max_risk_per_trade",
            float(candidate.get("risk_per_trade_pct", 0.0))
            <= limits.max_risk_per_trade,
        ),
        (
            "daily_drawdown",
            check_daily_drawdown_limit(
                account_state.current_equity,
                account_state.peak_equity,
                limits.max_daily_drawdown,
            ),
        ),
        (
            "consecutive_losses",
            check_consecutive_loss_limit(
                account_state.consecutive_losses,
                limits.max_consecutive_losses,
            ),
        ),
        (
            "correlation_exposure",
            check_correlation_exposure(
                account_state.open_positions, symbol
            ),
        ),
        (
            "max_open_positions",
            len(account_state.open_positions) < limits.max_open_positions,
        ),
        (
            "max_leverage",
            float(candidate.get("leverage", 1.0)) <= limits.max_leverage,
        ),
        (
            "max_notional",
            check_max_notional(
                account_state.open_positions,
                float(candidate.get("notional", 0.0)),
                limits,
            ),
        ),
    ]
    if reduce_only:
        skipped = sorted(
            name for name, _ in checks if name in EXPOSURE_GROWTH_CHECKS
        )
        checks = [
            (name, allowed)
            for name, allowed in checks
            if name not in EXPOSURE_GROWTH_CHECKS
        ]
        _audit(
            {
                "event": "RISK_EXEMPT_REDUCE_ONLY",
                "symbol": symbol,
                "checks": skipped,
            }
        )
    for name, allowed in checks:
        if not allowed:
            _audit(
                {
                    "event": "RISK_REJECTED",
                    "gate": name,
                    "symbol": symbol,
                    "candidate_notional": candidate.get("notional"),
                    "balance": account_state.balance,
                    "equity": account_state.current_equity,
                    "consecutive_losses": account_state.consecutive_losses,
                }
            )
            raise RiskViolation(f"risk gate failed: {name}")
    _audit(
        {
            "event": "RISK_APPROVED",
            "gate": "all",
            "symbol": symbol,
            "candidate_notional": candidate.get("notional"),
        }
    )
    return True
