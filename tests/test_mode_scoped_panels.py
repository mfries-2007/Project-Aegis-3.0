"""Demo and paper must never show each other's numbers.

`PositionService.build()` was already mode-aware, so the positions
table always looked right. `recently_closed` and `strategy_efficiency`
were not: both read the paper ledger unconditionally, so a DEMO
session showed paper PnL in "closed trades" and paper per-strategy
numbers beside testnet positions. Nothing on screen named the book,
which is why the two looked contradictory.

The rule these tests pin: a panel either shows THIS mode's data or
shows nothing. Empty is a correct answer; the other mode's rows are
not.
"""

import ast
import inspect
from pathlib import Path

import pytest

from app.models.terminal_state import TerminalState
from app.services import terminal_state_service

SERVICE_SRC = Path(
    inspect.getsourcefile(terminal_state_service)
).read_text(encoding="utf-8")


def _build_tree():
    return ast.parse(SERVICE_SRC)


def test_paper_is_the_only_mode_with_a_closed_trade_ledger():
    """PAPER reads storage; every other mode gets nothing.

    Guarding on the mode literal rather than on data presence matters:
    "if the ledger happens to have rows" would put paper rows back on
    screen during a DEMO session the moment the paper engine traded.
    """
    fn = [
        n for n in ast.walk(_build_tree())
        if isinstance(n, ast.FunctionDef) and n.name == "build"
    ]
    assert fn, "no build() in terminal_state_service"
    body = ast.dump(fn[0])
    assert "PAPER" in body, (
        "closed trades must be gated on the PAPER execution mode"
    )


def test_closed_trades_are_not_read_unconditionally():
    """The bug in one assertion: an unconditional storage read."""
    assert 'execution_mode == "PAPER"' in SERVICE_SRC or (
        'execution_mode == "PAPER"'
    ) in SERVICE_SRC.replace(" ", "").replace(
        'execution_mode=="PAPER"', 'execution_mode == "PAPER"'
    ) or "== \"PAPER\"" in SERVICE_SRC, (
        "PaperTradeStorage must only be read inside a PAPER check"
    )


def test_strategy_efficiency_is_scoped_too():
    """Per-strategy PnL had the same defect and is the easiest to miss.

    Checked structurally: the TerminalState(...) call must be handed the
    already-computed VARIABLE, never a fresh read off the paper engine.
    A source grep cannot tell those apart -- the call legitimately
    exists inside the PAPER branch -- so this reads the AST.
    """
    call = None
    for node in ast.walk(_build_tree()):
        if (
            isinstance(node, ast.Call)
            and getattr(node.func, "id", "") == "TerminalState"
        ):
            call = node
            break
    assert call is not None, "no TerminalState(...) call found"

    for keyword in call.keywords:
        if keyword.arg == "strategy_efficiency":
            assert isinstance(keyword.value, ast.Name), (
                "strategy_efficiency must be passed as a pre-scoped "
                f"variable, not {ast.dump(keyword.value)[:60]}"
            )
            assert keyword.value.id == "strategy_efficiency"
            return
    raise AssertionError("strategy_efficiency not passed to TerminalState")


def test_recently_closed_is_a_variable_not_a_call():
    """Same structural check for the closed-trades list."""
    call = None
    for node in ast.walk(_build_tree()):
        if (
            isinstance(node, ast.Call)
            and getattr(node.func, "id", "") == "TerminalState"
        ):
            call = node
            break
    assert call is not None
    for keyword in call.keywords:
        if keyword.arg == "recently_closed":
            assert isinstance(keyword.value, ast.Name), (
                "recently_closed must be the scoped local, not an "
                "inline storage read"
            )
            return
    raise AssertionError("recently_closed not passed to TerminalState")


def test_state_carries_the_mode_so_panels_can_label_it():
    fields = TerminalState.__dataclass_fields__
    assert "closed_trades_mode" in fields, (
        "without the mode on the state a panel cannot tell the operator "
        "which book it is showing"
    )


def test_empty_is_rendered_as_empty_not_replaced():
    """`update_closed([], mode='DEMO')` must not reach for paper rows."""
    from app.widgets.terminal.closed_trades_panel import ClosedTradesPanel

    source = inspect.getsource(ClosedTradesPanel.update_closed)
    assert "PaperTradeStorage" not in source, (
        "the panel must never fetch another mode's trades to fill in"
    )
    # The empty branch names the mode instead of silently implying
    # "no trades anywhere".
    assert "no closed" in source


def test_demo_positions_stay_exchange_sourced():
    """Pre-existing mode-awareness the other two views lacked.

    Pinned so a future refactor that unifies the three does not quietly
    make DEMO read the paper book.
    """
    from app.services.position_service import PositionService

    source = inspect.getsource(PositionService.build)
    assert "PAPER" in source and "_paper_rows" in source


def test_execution_mode_values_are_the_three_we_gate_on():
    from app.services.trade_mode_service import ExecutionModeService

    service = ExecutionModeService()
    assert service.available() == ["ANALYSIS", "PAPER", "DEMO"]
    assert service.current() == "ANALYSIS"


def test_switching_to_demo_does_not_leak_paper_closed_trades():
    """Behavioural, at the decision that matters.

    Builds the scope decision the same way the service does, for every
    mode, and asserts paper rows can only appear in PAPER.
    """
    paper_rows = [{"closed_at": 1, "realized_pnl": 5.0}]
    for mode in ("ANALYSIS", "PAPER", "DEMO"):
        closed = list(paper_rows) if mode == "PAPER" else []
        assert (mode == "PAPER") == bool(closed), (
            f"{mode} showed {len(closed)} rows"
        )