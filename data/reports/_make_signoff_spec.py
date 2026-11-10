"""Build data/reports/signoff_scope_spec_2026_10_27.json.

Hand-writing that JSON broke twice on escaping (a stray ``\\|`` and a
double-escaped newline), so the spec is generated here from real Python
strings and dumped. Run: python data/reports/_make_signoff_spec.py
"""

import json
from pathlib import Path

OLD_DOCSTRING = '''"""The sanctioned scope for opening a REAL position.

The operator-approved live scope permits DOGEUSD and ETHUSD in both
SCALP and SWING, with Order Block as the only live opening strategy.
XRPUSD openings are suspended pending evidence-gate approval. Every
permitted order still requires its own typed confirmation.

WHY THIS EXISTS
---------------
`OrderManager._require_live_opening_disabled()` refuses every live
opening order. This module preserves the operator-approved \u00a7J scope for
DOGEUSD and ETHUSD in SCALP and SWING. XRPUSD openings are excluded until
a strategy cell passes the project's evidence gate. Every permitted
order still requires its own **per-order** human confirmation.

This module is the narrow door, not a removal of the wall:

  * the symbol is the INTERSECTION of the live allowlist and \u00a7J, so it
    can never widen either one;
  * SCALP and SWING are permitted, but momentum and FVG remain outside
    the live strategy scope;
  * the confirmation is a phrase derived from THIS order's own numbers
    (symbol, side, lots, entry, stop, target). A phrase copied from a
    previous ticket does not match a different one, which is what makes
    it per-order rather than per-process.

A wrong symbol, mode, strategy, or phrase raises. There is no flag that
turns it off.
"""'''

NEW_DOCSTRING = '''"""The sanctioned scope for opening a REAL position.

AMENDED 2026-10-27 on the operator's Go/No-Go sign-off
(docs/GO_LIVE_2026_10_31.md criterion 5, answer 5d): the micro-pilot
scope is the THREE FROZEN SWING cells, each exactly as it was frozen and
validated -- DOGEUSD|SWING "Order Block", ETHUSD|SWING "ADX Pullback",
XRPUSD|SWING "Order Block". The earlier \u00a7J scope (DOGEUSD and ETHUSD in
both SCALP and SWING, Order Block) is unchanged beneath it. Every
permitted order still requires its own typed confirmation.

WHY THIS EXISTS
---------------
`OrderManager._require_live_opening_disabled()` refuses every live
opening order. This module preserves the operator-approved scope: the
\u00a7J pair, plus -- since 2026-10-27 -- the three frozen SWING cells. A
frozen cell is matched EXACTLY (symbol, mode, and the strategy name its
own holdout ran under), so widening one cell can never widen another.
Every permitted order still requires its own **per-order** human
confirmation.

This module is the narrow door, not a removal of the wall:

  * every symbol here is still INTERSECTED with the live allowlist, so
    neither list alone can widen the other;
  * only the listed cells are permitted -- momentum, FVG, Donchian and
    every other strategy stay outside the live strategy scope;
  * XRPUSD is permitted in SWING ONLY, and only through its frozen cell;
  * the confirmation is a phrase derived from THIS order's own numbers
    (symbol, side, lots, entry, stop, target). A phrase copied from a
    previous ticket does not match a different one, which is what makes
    it per-order rather than per-process.

A wrong symbol, mode, strategy, or phrase raises. There is no flag that
turns it off.
"""'''

OLD_CONSTANTS = '''# 2026-10-20 policy update: suspend XRP live openings pending a passing evidence gate.
# Kept here as an explicit intersection with the live allowlist rather
# than as a second copy of the universe: editing LIVE_SYMBOL_ALLOWLIST
# alone must not open a live cell, and editing this alone must not
# either.
# WIDENED 2026-10-19 on the operator's instruction, after the wallet
# ($0.85), the per-symbol lot sizes and the fee math were shown in
# docs/REAL_MONEY_ROADMAP_2026_10_19.md section 1.8. The intersection
# with LIVE_SYMBOL_ALLOWLIST still applies, so this list alone can
# never authorise a symbol the allowlist refuses.
LIVE_OPENING_SYMBOLS = ("DOGEUSD", "ETHUSD")
LIVE_OPENING_MODES = ("SCALP", "SWING")
# Matched case-insensitively as a substring of the strategy's own name
# ("Order Block", "XRP Order Block").
LIVE_OPENING_STRATEGY_MARKERS = ("order block",)'''

NEW_CONSTANTS = '''# THE \u00a7J PAIR -- unchanged since 2026-10-19/20. Kept here as an explicit
# intersection with the live allowlist rather than as a second copy of the
# universe: editing LIVE_SYMBOL_ALLOWLIST alone must not open a live cell,
# and editing this alone must not either. The intersection with
# LIVE_SYMBOL_ALLOWLIST still applies, so this list alone can never
# authorise a symbol the allowlist refuses.
LIVE_OPENING_SYMBOLS = ("DOGEUSD", "ETHUSD")
LIVE_OPENING_MODES = ("SCALP", "SWING")
# Matched case-insensitively as a substring of the strategy's own name
# ("Order Block", "XRP Order Block").
LIVE_OPENING_STRATEGY_MARKERS = ("order block",)

# THE THREE FROZEN SWING CELLS -- operator sign-off 5d, 2026-10-27
# (docs/GO_LIVE_2026_10_31.md). Each entry is one cell EXACTLY as it was
# frozen and holdout-tested: (symbol, trade mode, strategy marker). The
# marker matches case-insensitively as a substring of the strategy name
# the cell's own holdout ran under, so "XRP Order Block" satisfies
# "order block" while "ETH ADX Pullback" needs its own marker and cannot
# be reached through the \u00a7J pair. XRP is SWING-only: its SCALP cell was
# never frozen and stays refused. Still intersected with the allowlist.
FROZEN_SWING_CELLS = (
    ("DOGEUSD", "SWING", "order block"),
    ("ETHUSD", "SWING", "adx pullback"),
    ("XRPUSD", "SWING", "order block"),
)'''

OLD_FUNCS = '''def _symbols() -> tuple[str, ...]:
    """The cells that are both allowlisted and in the amended scope."""
    allowed = {str(s).strip().upper() for s in LIVE_SYMBOL_ALLOWLIST}
    return tuple(
        s for s in LIVE_OPENING_SYMBOLS if s.upper() in allowed
    )


def scope_permits(symbol, trade_mode, strategy) -> tuple[bool, str]:
    """Whether (symbol, mode, strategy) is inside the sanctioned cell."""
    sym = str(symbol or "").strip().upper()
    if sym not in _symbols():
        return False, (
            f"{sym or '<empty>'} is not in the approved live-opening scope "
            f"{_symbols()}"
        )
    mode = str(trade_mode or "").strip().upper()
    if mode not in LIVE_OPENING_MODES:
        return False, (
            f"trade mode {mode or '<empty>'!r} outside approved modes "
            f"{LIVE_OPENING_MODES}"
        )
    name = str(strategy or "").strip().lower()
    if not any(marker in name for marker in LIVE_OPENING_STRATEGY_MARKERS):
        return False, (
            f"strategy {strategy or '<empty>'!r} outside approved strategies "
            f"{LIVE_OPENING_STRATEGY_MARKERS}"
        )
    return True, ""'''

NEW_FUNCS = '''def _symbols() -> tuple[str, ...]:
    """The \u00a7J symbols that are both allowlisted and in the amended scope."""
    allowed = {str(s).strip().upper() for s in LIVE_SYMBOL_ALLOWLIST}
    return tuple(
        s for s in LIVE_OPENING_SYMBOLS if s.upper() in allowed
    )


def _frozen_cells() -> tuple[tuple[str, str, str], ...]:
    """The frozen micro-pilot cells whose symbol is still allowlisted."""
    allowed = {str(s).strip().upper() for s in LIVE_SYMBOL_ALLOWLIST}
    return tuple(
        cell for cell in FROZEN_SWING_CELLS if cell[0] in allowed
    )


def _permitted() -> tuple[str, ...]:
    """Every cell this scope can authorise -- named in every refusal."""
    cells = [
        f"{s}|{mode}|{marker}"
        for s in _symbols()
        for mode in LIVE_OPENING_MODES
        for marker in LIVE_OPENING_STRATEGY_MARKERS
    ]
    cells += [
        f"{s}|{mode}|{marker}" for s, mode, marker in _frozen_cells()
    ]
    return tuple(cells)


def scope_permits(symbol, trade_mode, strategy) -> tuple[bool, str]:
    """Whether (symbol, mode, strategy) is inside the sanctioned cell."""
    sym = str(symbol or "").strip().upper()
    mode = str(trade_mode or "").strip().upper()
    name = str(strategy or "").strip().lower()

    # 1. the \u00a7J pair: DOGE/ETH, both modes, Order Block (2026-10-19/20).
    if (
        sym in _symbols()
        and mode in LIVE_OPENING_MODES
        and any(marker in name for marker in LIVE_OPENING_STRATEGY_MARKERS)
    ):
        return True, ""

    # 2. a frozen micro-pilot cell (2026-10-27), matched EXACTLY:
    #    symbol, mode and strategy marker all have to line up, so
    #    admitting one cell can never admit a neighbour.
    for cell_symbol, cell_mode, cell_marker in _frozen_cells():
        if sym == cell_symbol and mode == cell_mode and cell_marker in name:
            return True, ""

    # Refused. One message shape that always names the scope it fell
    # outside of, so a caller can never mistake a refusal for a transient
    # condition: it lists the cells that ARE permitted, not a hint.
    return False, (
        f"{sym or '<empty>'}|{mode or '<empty>'}|"
        f"{strategy or '<empty>'!r} is outside the approved live-opening "
        f"scope; permitted cells are {_permitted()}"
    )'''

OLD_ALLLIST = '''    "LIVE_OPENING_MODES",
    "LIVE_OPENING_STRATEGY_MARKERS",
    "LIVE_OPENING_SYMBOLS",'''

NEW_ALLLIST = '''    "FROZEN_SWING_CELLS",
    "LIVE_OPENING_MODES",
    "LIVE_OPENING_STRATEGY_MARKERS",
    "LIVE_OPENING_SYMBOLS",'''

OLD_XRP_TEST = '''def test_xrp_live_openings_are_suspended_in_both_modes():
    for mode in ("SCALP", "SWING"):
        ok, why = scope_permits("XRPUSD", mode, "XRP Order Block")
        assert not ok, mode
        assert "scope" in why

    phrase = ticket_phrase("XRPUSD", "BUY", 1, 1.3006, 1.2967, 1.3119)
    with pytest.raises(LiveScopeRefused, match="scope"):
        LiveOpeningAuthorization.from_ticket(
            symbol="XRPUSD", side="BUY", lots=1, entry=1.3006,
            stop_loss=1.2967, take_profit=1.3119, trade_mode="SWING",
            strategy="XRP Order Block", confirmation=phrase,
        )'''

NEW_XRP_TEST = '''def test_xrp_is_open_in_its_frozen_swing_cell_only():
    """Sign-off 5d (2026-10-27): XRP's frozen SWING cell is in.

    Its SCALP cell was never frozen, so SCALP stays refused -- the
    widening is cell-exact, not a symbol-wide one.
    """
    ok, why = scope_permits("XRPUSD", "SWING", "XRP Order Block")
    assert ok, why

    ok, why = scope_permits("XRPUSD", "SCALP", "XRP Order Block")
    assert not ok
    assert "scope" in why

    # A different strategy on the same symbol and mode is still out.
    ok, _ = scope_permits("XRPUSD", "SWING", "XRP Momentum")
    assert not ok


def test_the_three_frozen_swing_cells_are_each_permitted():
    """The exact cells the operator opened at the Go/No-Go."""
    cells = (
        ("DOGEUSD", "Order Block"),
        ("ETHUSD", "ETH ADX Pullback"),
        ("XRPUSD", "XRP Order Block"),
    )
    for symbol, strategy in cells:
        ok, why = scope_permits(symbol, "SWING", strategy)
        assert ok, (symbol, strategy, why)


def test_a_frozen_cell_cannot_be_reached_through_a_different_mode():
    """ETH's frozen cell is ADX Pullback, not the \u00a7J Order Block pair."""
    # Admitted only in SWING, with the cell's own strategy marker...
    assert scope_permits("ETHUSD", "SWING", "ETH ADX Pullback")[0]
    # ...and that marker grants nothing on another symbol or in SCALP.
    assert not scope_permits("XRPUSD", "SWING", "XRP ADX Pullback")[0]
    assert not scope_permits("ETHUSD", "SCALP", "ETH ADX Pullback")[0]'''

OLD_REST_TEST = '''def test_remaining_pilot_symbols_are_permitted_in_both_modes():
    """DOGE and ETH retain their operator-approved live scope."""
    for symbol in ("DOGEUSD", "ETHUSD"):
        for mode in ("SCALP", "SWING"):
            ok, why = scope_permits(symbol, mode, "Order Block")
            assert ok, (symbol, mode, why)


def test_the_rest_are_still_outside_the_scope():
    for symbol in ("BTCUSD", "SOLUSD", "PAXGUSD", "XRPUSD"):
        ok, why = scope_permits(symbol, "SWING", "Order Block")
        assert not ok, symbol
        assert "scope" in why'''

NEW_REST_TEST = '''def test_remaining_pilot_symbols_are_permitted_in_both_modes():
    """DOGE and ETH retain their operator-approved \u00a7J live scope."""
    for symbol in ("DOGEUSD", "ETHUSD"):
        for mode in ("SCALP", "SWING"):
            ok, why = scope_permits(symbol, mode, "Order Block")
            assert ok, (symbol, mode, why)


def test_the_rest_are_still_outside_the_scope():
    for symbol in ("BTCUSD", "SOLUSD", "PAXGUSD"):
        ok, why = scope_permits(symbol, "SWING", "Order Block")
        assert not ok, symbol
        assert "scope" in why


def test_a_refusal_names_the_scope_it_missed():
    ok, why = scope_permits("SOLUSD", "SWING", "SOL Order Block")
    assert not ok
    assert "scope" in why
    assert "DOGEUSD" in why  # the refusal lists what IS permitted'''

OLD_TAIL = '''Lowering the 80% WR threshold \u00b7 skipping OOS validation \u00b7 deploying
full capital \u00b7 live orders without enforced risk gates \u00b7 GUI bypasses
of safety checks \u00b7 unattended live automation without written
approval.
'''

NEW_TAIL = OLD_TAIL + '''
---

## Go/No-Go result \u2014 2026-10-27 (operator sign-offs, criterion 5)

Criteria 1\u20134 and 6 are evidenced; the per-criterion reading lives in
`docs/CAMPAIGN_STATUS_2026_10_25.md`. Criterion 5 was answered by the
operator in session on 2026-10-27. The answers are recorded here because
this document IS the durable record: there is deliberately no enable
file (its fail-safe polarity would be wrong \u2014 see the Week 2 note), so
this signed record plus `data/execution/audit.jsonl` is what a future
reader has.

| # | Question | Operator answer | Effect |
|---|---|---|---|
| 5a | Approve going live BEFORE the 80% OOS win-rate gate? | **Approve plan-B micro-pilot** | GO under Step D hard limits. The 80% gate is untouched \u2014 it still bars half-scale and beyond, and every advancement past micro-live stays gated on evidence. |
| 5b | Live orders placed how? | **Manual confirm per order** | No live autopilot. Each order needs its own typed `CONFIRM ...` phrase; arm + kill switch + caps unchanged. |
| 5c | Seed USD? | **$20** | `data/active_wallet.json` amount set to 20. Required: at the $0.80 approved balance every frozen config rounds below one lot, so **zero** positions could open. `effective_balance` still clamps to the real balance, so sizing can never exceed deposited funds. |
| 5d | Live-opening scope? | **All three frozen SWING cells** | `execution/live_scope.py` now permits exactly DOGEUSD\|SWING Order Block, ETHUSD\|SWING ADX Pullback, XRPUSD\|SWING Order Block. The earlier DOGE/ETH \u00a7J pair is unchanged beneath it; XRP stays SWING-only. |

### Evidence honesty, recorded with the sign-off

Plan B is explicitly a go-before-proof path, and the three cells do NOT
carry equal evidence \u2014 recording both numbers is part of signing:

| Cell | Holdout | Standing |
|---|---|---|
| XRP SWING (D8) | **PASSED** 2026-10-26 \u2014 4/4 scored bars, netR +0.8055, P 0.0047, PF 2.5932, share 6.1%, DD 1.8% | the only cell with a passing holdout; step-8 paper-trade still gates any discussion of size |
| DOGE SWING (D8) | **MISSED** \u2014 netR \u22120.0366, PF 0.949, WR 29.3%; only DD passed | tail spent; frozen repair accruing fresh forward evidence (Phase H) |
| ETH SWING (D15) | **MISSED** \u2014 in-sample PF 1.057 vs OOS 0.499, WR 14.6% (n=48) | tail spent; frozen repair accruing fresh forward evidence (Phase H) |

Opening a cell under 5a does not convert a MISS into evidence: DOGE and
ETH stay **NOT READY** for anything beyond the micro-pilot until Phase
H's fresh window says otherwise, and XRP's pass is one 39.7-day regime
sample. Manual-confirm (5b) is the compensating control.

### Still required before the first November order

1. Deposit the $20 seed \u2014 without it every size rounds to 0 lots.
2. Keep the app armed with the kill switch reachable (three-key gate
   unchanged: `LIVE_ALLOWED` + `AEGIS_LIVE_CONFIRM` +
   `AEGIS_EXEC_ARMED` + in-process `arm()`).
3. One manual ticket at a time, phrase typed per order.
'''

spec = {
    "execution/live_scope.py": [
        [OLD_DOCSTRING, NEW_DOCSTRING],
        [OLD_CONSTANTS, NEW_CONSTANTS],
        [OLD_FUNCS, NEW_FUNCS],
        [OLD_ALLLIST, NEW_ALLLIST],
    ],
    "tests/test_live_scope.py": [
        [OLD_XRP_TEST, NEW_XRP_TEST],
        [OLD_REST_TEST, NEW_REST_TEST],
    ],
    "data/active_wallet.json": [
        ['  "amount": 0.8,', '  "amount": 20,']
    ],
    "docs/GO_LIVE_2026_10_31.md": [
        [OLD_TAIL, NEW_TAIL],
    ],
}

out = Path("data/reports/signoff_scope_spec_2026_10_27.json")
out.write_text(json.dumps(spec, indent=2, ensure_ascii=False), encoding="utf-8")
print(f"wrote {out} ({len(spec)} files)")