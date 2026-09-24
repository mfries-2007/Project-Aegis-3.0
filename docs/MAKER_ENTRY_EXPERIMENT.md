# Maker-entry experiment — pre-registered design

**Created 2026-09-24.** Status: DESIGN (the lever itself shipped 2026-09-23,
commit 760914f; the demo rollout and the verdict are open).

The question this experiment answers, in one sentence: **do resting post-only
limit entries at our levels actually keep the ~30% fee discount, or does
adverse selection eat it?**

The fee arithmetic is not in doubt. Delta taker is 0.05% (+18% GST); maker is
0.02% (+GST) — a round trip of 0.118% taker vs ~0.047% maker, a ~60% cut, and
the rounds measure fee drag every time (see the launcher's COST HEADLINE).
What is in doubt is the *fill*: an order that rests at a level fills
preferentially when price is passing through, and at our distances that is
exactly the state in which a continuation was more likely than a reversal.
A 0.07%/side saving that costs 1 tick of entry quality is not a saving.

## What already exists (do not rebuild)

| Piece | Where | What it gives us |
| --- | --- | --- |
| Rest-vs-take verdict per candidate | `decision/risk/maker_entry.py` | MAKER_REST when the level is a genuine pullback target (BUY below price / SELL above, within 1.5 ATR), else TAKER (take-if-crossed). Dampen-only: never blocks. |
| Resting-order trial bed | `paper_trading/engine.py` (`rest_candidate`, `update_resting`) | Parks a post-only limit, fills **at the limit price** with the maker fee when price retraces in, cancels after `MAKER_REST_TIMEOUT_BARS` (12) unfilled, never chased. |
| Maker/taker fee split proven | `tests/test_maker_entry.py` | Identical trade through both paths: maker net PnL strictly beats taker. |
| `entry_order_type` on the position | paper engine + `Schema.md` | Survives restart, so post-hoc analysis can split maker vs taker fills. |
| Exchange support | `order_manager.place_limit_order(post_only=True)` | Demo rollout needs the rest/replace loop only. |

## Measurement definitions (the experiment's dependent variables)

Recorded per maker attempt, then aggregated per strategy × mode:

1. **Fill rate** = rests filled / rests placed. Timeout cancels count as
   misses. Gate: ≥ 50%.
2. **Adverse selection (the money question)** = mean signed move *against* the
   position over the 5 candles after the fill, in ATR units, measured from the
   fill price. Compare against the same statistic for taker entries of the
   same strategy: maker fills must not be systematically worse by more than
   the fee saved.
3. **Fee saving realized** = Σ(taker fee that would have been paid − maker fee
   actually paid) across filled rests, in account currency, per round.
4. **Missed-opportunity cost** = PnL of the trades whose rest timed out (the
   signal fired, the limit never filled) ÷ count. This is the price of the
   discount; it is why fill rate and adverse selection must be read together.

## Sequential design (three stages, each with a stop rule)

**Stage 0 — paper (now).** All rests happen in the paper engine. Read `fill
rate` and `adverse selection` per strategy. Stop rule: a strategy whose
paper fill rate is < 25% is dropped from the trial (its levels are too far
from price to rest — the geometry check's 1.5 ATR cap is not tight enough).

**Stage 1 — demo (SHIPPED 2026-09-24, awaiting fills).**
`app/services/maker_rest_service.py` runs the rest/replace loop off the demo
tick behind `AEGIS_MAKER_ENTRY=1`: one rest per symbol, post-only at the
verdict's level through the risk-gated manager, fill detection via the demo
recorder's position poll, take-if-crossed at 0.25R beyond the level (cancel +
taker fallback, never chase), and a 12-tick timeout cancel. Every transition
lands in `data/execution/maker_events.jsonl` (REST_PLACED / REST_FILLED /
REST_CANCELLED_CROSSED / REST_CANCELLED_TIMEOUT / TAKER_FALLBACK /
MISSED_OPPORTUNITY), with `intended_entry_price` on fills (also the A5
slippage seam). Read the evidence with
`python -m tools.maker_trial_report` (`--with-candles` adds the adverse
selection section). Per strategy, require
**≥ 30 filled rests** before any verdict — that is the same MINIMUM_SAMPLE
discipline the rest of the system uses, and at the measured ~9 rows/week the
honest expectation is two-three months unless demo uptime improves.

**Stage 2 — cost model.** With a measured fill rate `p_f` per strategy,
encode it in the backtest as `maker_probability`: expected entry fee =
`p_f · maker_fee + (1 − p_f) · taker_fee`, with the missed-opportunity cost
subtracted from expectancy. Only then do backtest verdicts include the lever.

## Pre-registered decision rules

| Outcome after ≥ 30 filled rests | Verdict |
| --- | --- |
| Fill rate ≥ 50% AND adverse selection not worse than taker by > 20% of the fee saving | **PROMOTE** — maker entries become the default at qualifying levels (FVG/Pullback/Order Block), taker everywhere else. |
| Fill rate ≥ 50% AND adverse selection eats the saving | **REVERT** — take-if-crossed stays; the lever is a research note, not a cost-model change. |
| Fill rate < 25% | **DROP** the level families that never fill; keep the verdict module only as a diagnostic. |
| Mixed by strategy | Promote per strategy, never globally — the roster is not one system. |

Kill criteria, in the standing form: *if demonstrated net expectancy of maker
entries falls below the taker path's for 30 consecutive fills, the lever is
retired for that cell and the reason is written into `Decisions.md`.*

## Honest caveats

- Testnet fills are not real-book fills. Stage 1 can prove mechanics and
  measure an upper bound on fill rate; the adverse-selection part is only
  meaningful on a real book, so Stage 2 keeps a taker fallback until the
  live sample says otherwise.
- The 1.5 ATR geometry cap came from the module's own reasoning, not from
  data. Stage 0 is what tests it.
- The fee saving is per side and small in absolute terms (~0.07% of notional).
  It matters because the rounds' fee drag is the dominant cost term at 20-30
  trades per 100k candles — not because 0.07% is large on its own.
