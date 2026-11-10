# Leverage deviation — 100x cap, operator instruction 2026-10-18

**Status: SIGNED by operator instruction (this session, stated in
writing: "take trades on leverage that is 100x ... till the initial
funding goal in real money is not completed we will strictly take
trades on 100x leverage").** This is the deviation record the signature
requires, with every number measured against the live venue and the
live candle archive on 2026-10-18.

## What changed

`risk/risk_engine.py` `RiskLimits.max_leverage`: **1.0 → 100.0**,
edited under write lock, with the operator instruction recorded in the
code comment. One test that relied on the shipped default was fixed to
pin the cap explicitly (`tests/test_risk_engine.py`, leverage section:
refusal at 5.0 under an explicit 1.0 limit, plus a new assertion that
the shipped default is exactly 100.0 and 100.1 is refused). Full
verification: 152 tests green across `test_risk_engine`,
`test_risk_gate`, `test_adaptive_trailing`, `test_risk_gate_audit_tool`,
`test_leverage_ceiling_clamp`, `test_sandbox_leverage`,
`test_execution_safety`, `test_execution_safety_service`,
`test_risk_gate_aggregate`.

## Why the old cap had to move (measured)

The 1.0x cap made **margin == notional**, and the venue's lot grid
floors every order at one lot. Measured on 2026-10-18:

| Fact | Value | Source |
|---|---|---|
| Live account equity | **$0.849** | signed `GET /v2/wallet` read, `meta.net_equity` |
| XRPUSD 1 lot | 1 unit × $1.2743 = **$1.27 notional** | `config/instruments.py` + live archive close |
| Margin needed at 1.0x | $1.27 **> $0.849** | arithmetic |
| Consequence | **every trade refused "not affordable"** — 90/90 FVG-valid ticks | `data/execution/fvg_drop_point.py` diagnostic |

At the old cap the account could not open any position on any symbol.
That is the wall the operator is instructing around.

## The truth about "100x" — read this before signing more later

**The cap is a ceiling the gate refuses above, not a target.** Sizing
sets effective leverage per trade:

    lots = risk% × balance ÷ stop_distance
         = 2% × $0.849 ÷ (0.30% × $1.2743) ≈ 4.4 → 4 lots
    notional ≈ $5.09   →   effective leverage ≈ **6.0x**
    margin at 100x cap = $0.051 (6% of the wallet, locked)

A winning trade gains the same dollars at 1x or 100x because the SIZE
is set by risk, not by margin. What the 100x cap changes is the margin
lockup: $0.05 instead of $5.09 — which is exactly what makes a $0.85
account tradeable at all.

## Measured risks at the 100x worst case

| Risk | Number | Bound |
|---|---|---|
| Normal stop-out | −2% of wallet ($0.017) | by sizing — the intended loss |
| Liquidation distance (100x) | ≈ **0.5% adverse** (maintenance margin 0.5%, venue row `XRPUSD.maintenance_margin`) | stop floor is 0.30% → stop fires first in normal conditions |
| Gap/wick through stop → liquidation | ≈ **−6% of wallet** (position margin $0.051 lost) | daily 5% drawdown halt fires after such an event, by design |
| Stops wider than ~0.5% | **vetoed by the liquidation guard** before the venue can liquidate (single liquidation predicate, P2.2) | safety layer doing its job; some 2×ATR stops on high-ATR ticks (ATR p90 → 0.31%×2 = 0.62%) will be refused |
| Fee drag per round trip | taker both legs: $0.006 = **0.71% of wallet**; with scalper offer (free close): $0.003 = **0.36%** | against 2% intended risk: fees are 18–36% of the risk budget per trade — the fee wall, restated in wallet terms |

## Venue caveat

Delta assigns leverage tiers by account balance. A $0.85 account may
be tiered below 100x at the venue; if so, the venue refuses the margin
at order time. **That refusal is not a code bug** — the code cap is our
ceiling, the venue's tier is theirs, and the tighter one binds. The
first manual-confirm order of the pilot answers this empirically.

## Bounds of this deviation

- **Duration:** standing until the initial funding goal is completed
  (operator's words), then the cap returns to review at the next
  Go/No-Go. The revert is an explicit review item, not automatic.
- **Universe unchanged:** XRPUSD SWING Order Block first; momentum,
  SCALP, DOGE still excluded by the §J deviation.
- **All other caps unchanged:** 2% per trade, 5% daily drawdown, 3
  consecutive losses, 1 open position, $250 notional ceiling,
  manual-confirm per order.
- **No new automation:** this deviation moves one number. It does not
  authorise the autopilot, new symbols, or larger risk percentages.

## Signature

Operator instruction given in writing 2026-10-18 (this session),
recorded by Buffy under write lock the same day. Reviewed at the next
Go/No-Go.
