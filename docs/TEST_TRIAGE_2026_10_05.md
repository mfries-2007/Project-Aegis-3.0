# Test triage — the 49 failures outside my change set

> **Status as of 2026-10-05, later the same day.** This document classified
> the 49. Since then the 43 unimplemented contracts were put under
> `xfail(strict=True)` in `tests/unimplemented_contracts.py`, and four of them
> were built. Current state of these 10 files: **5 failed / 183 passed / 37
> xfailed** (was 49 failed / 176 passed).
>
> Built and removed from the quarantine: `paper_provenance` (1) and
> `maker_recost_single_source` (3).
>
> **`phase16_fx_rate` was built, then reverted** — see below. It depends on
> `config/fx.py`, which is untracked, and a tracked module importing it makes
> a clean CI checkout die with ModuleNotFoundError before any assertion runs.
> The same blocked the FX de-duplication in `execution/realised_fees.py`, so
> that is a real defect still red and unfixed, not a completed fix. Commit
> `config/fx.py` and both land in minutes.
>
> Still red, deliberately, because they are real defects and not unfinished
> features — see the manifest docstring for the node ids:
> `test_learning_advisor` x2 (the dead advisory feed path), and one each in
> `test_maker_aware_fee_wall`, `test_maker_floor_ab`, `test_model_trainer`.
>
> Still quarantined: `funding_journal` (20), `collection_admission` (14),
> `fvg_min_stop` (3). `funding_journal` is the one that matters — funding is
> priced per position and then dropped from the close record.

Measured baseline: **49 failed / 2,534 passed / 3 skipped / 1 xfailed** across
2,545 tests in 10 files. None of the 10 files is touched by any commit on this
branch (`67b105d`, `b504904`, `955be77`, or any earlier commit in this session).

Every classification below was established by grepping the product for the symbol
the test names, and where the distinction was not decidable by reading, by
executing the product code directly. Nothing is classified from the failure
message alone.

## Verdict at a glance

| Bucket | Files | Tests | What to do |
|---|---:|---:|---|
| **A. Real product defect** | 3 | 4 | Fix the product. The test is right. |
| **B. Unimplemented feature, test written first** | 6 | 43 | Finish the feature or quarantine the test. |
| **C. Stale expectation** | 1 | 1 | Retire the assertion. |
| **Unclassifiable here** | 1 | 1 | Pre-existing; see the note at the end. |
| | **11** | **49** | |

43 of the 49 failures are one feature per test file: a capability another agent
specified in a test and has not implemented yet. That is a healthier state than
stale tests, because the assertion is a written-down contract — but it means
**CI is red for reasons that are not regressions**, which is its own risk.

---

## A. Real product defects (4 tests, 3 files)

### A1 — `tools/maker_floor_ab.py::share_columns` cannot produce a maker bracket
`tests/test_maker_floor_ab.py::TestShareColumns::test_columns_bracket_the_schedule` (1)

```
assert 0.2949999999999958 > 0.2949999999999958
```

Measured directly:

```
share_maker 0.2949999999999958   share_taker 0.2949999999999958
```

They are **equal to the last bit**. `share_columns` asks
`fee_share_of_risk(..., entry_leg="maker")` without a `maker_fill_probability`
(tools/maker_floor_ab.py:151). Under the take-if-crossed semantics added to
`decision/risk/fee_wall.py` on 2026-10-04, `p` defaults to `0.0`, so
`entry_rate = 0.0*maker + 1.0*taker` — the "maker" column is the taker column.
The docstring's promise that the two "bracket what the trade can pay" is
currently false; the bracket has collapsed to a point.

Severity is bounded: this is a read-only measurement tool, not the order path.
It matters because the tool's whole deliverable is a comparison between the two
arms, and right now it reports a degenerate one.

### A2 — `min_stop_fraction(entry_leg="maker")` silently returns the taker floor
`tests/test_maker_aware_fee_wall.py::TestMakerFloorArithmetic::test_maker_entry_floor_is_the_requested_value` (1)

```
assert 0.00472 == 0.003304 ± 1.0e-12
```

This is the same root cause as A1, viewed from the API. `ENTRY_MAKER` is a
documented member of `VALID_ENTRY_LEGS`, and calling `min_stop_fraction` with it
and no `p` returns exactly the taker floor (`0.00472` = the legacy value). A
caller that reads the signature sees a three-leg enum and reasonably concludes
the floor moved. It did not.

I classify this one as a **defect, not a stale test**, despite the test having
been written against the older semantics. The product is the newer artifact, its
inline comment states the `p`-defaulted form is deliberate, and the new
behaviour fails in the conservative direction — an unfilled rest is charged
taker. So there is no money bug here. But the API is a trap: a leg argument
that is accepted, validated, documented, and then has no effect is worse than one
that raises. The fix is to reject `entry_leg="maker"` without an explicit
`maker_fill_probability`, or to drop `"maker"` from `VALID_ENTRY_LEGS` and leave
`"rest"` as the only maker-aware leg.

Note the sibling test for `ENTRY_REST` in the same file **passes**, which is
what confirms the `p`-parameterised path itself is correct.

### A3 — `learning/advisor.py::record_advice` has no production caller
`tests/test_learning_advisor.py` (2)

```
AssertionError: StrategyEngine.evaluate() produced no advisory row -- the
  candidate never reached the model
AssertionError: the ML candidate no longer carries a symbol
```

The journal file is empty because nothing writes to it. `record_advice` is
defined at learning/advisor.py:413 and referenced **only from tests**:

```
./learning/advisor.py:413:def record_advice(analysis=None, path=None):
./tests/test_learning_advisor.py:251,254,290,304,313   (tests only)
```

The only production consumer of `learning/advisor` is `tools/ask_model.py`,
which calls `advise()` and discards the result. `strategy/strategy_engine.py`
contains no `ml_candidate` and no advisor reference at all — yet
`tools/source_tracking_audit.py:18` still documents
`strategy/strategy_engine.py -> learning.advisor` as an intended dependency.

This is the one high-severity finding in the triage. The per-decision advisory
loop is inert: nothing calls the model on a live candidate, nothing writes
`data/learning/advisories.jsonl`, and the database-signature analogue lookup
never gets new material. Whatever `learning/advisor.py` computes in production
today, it is not feeding itself.

The second assertion is the same fact seen from the source-inspection side —
`inspect.getsource` finds no `ml_candidate = ` anchor at all, so `find()` returns
-1 and the "hook" it checks is the last character of the file.

---

## B. Unimplemented features, tests written first (43 tests, 6 files)

Each is a capability specified by a test whose supporting product code does not
exist. Verified by grepping the product for the symbol the test requires.

### B1 — `funding_paid` is priced but never written (20 tests)
`tests/test_funding_wiring.py`

```
KeyError: 'funding_paid'                     (x11)
KeyError: 'funding_interval_hours'           (x1)
TypeError: compute_correction() got an unexpected keyword argument 'opened_at'  (x7)
AssertionError: "funding_paid" missing from the demo close record; funding
  priced but never written is not wired      (x1)
```

`funding_paid` appears nowhere outside tests. `opened_at` appears nowhere in
`storage/size_math.py`. Funding is computed and then dropped on the floor, so the
demo close record under-reports the cost of every position held across a
settlement window. There is a spec for this in
[docs/FUNDING_COST_WIRING.md](FUNDING_COST_WIRING.md).

`AEGIS_FUNDING_INTERVAL_HOURS` does have a reader —
`config/funding_rates.py:96` `INTERVAL_ENV` — so the env var is wired; only the
journal field and the `opened_at`-aware correction are not. The interval's
**value** remains operator-supplied: Delta publishes it, and inventing a default
would silently corrupt every backtest.

### B2 — collection admission does not exist (14 tests)
`tests/test_collection_admission.py`

Three distinct unimplemented surfaces:

- `compute_correction` / `TradeFilter.evaluate` / `VerdictEngine.calculate` /
  `TradeCandidateEngine.evaluate` all reject a `backtest=` kwarg (5 tests).
- `demo_autopilot` has no `ORDER_PLACING_MODES` / `ARMED_MODES`, and rejects the
  `'demo-collect'` mode (3 tests).
- The labelability gate (`gate_label_undefined`) is absent from
  `decision/decision_engine.py`, and `strategy_engine.py` still rejects on
  `"no barrier geometry -- label undefined"` where `stop_loss`/`take_profit` are
  always `None` — so the check rejects every collection candidate
  unconditionally (6 tests, including the `'NO TRADE' == 'COLLECT'` and
  RR-is-not-labelability assertions).

The last one is a real design bug already visible in the product, not just a
missing feature: a gate placed before the barriers are resolved cannot do its
job. The tests say so in their own assertion messages.

### B3 — `PAPER_PROVENANCE` does not exist (1 test)
`tests/test_fee_tier_wiring.py`

```
ImportError: cannot import name 'PAPER_PROVENANCE' from
  'app.services.execution_safety_service'
```

Present only in the test. The intent is that paper-engine fills are stamped as
such so they can never be mistaken for venue fills.

### B4 — `AEGIS_FVG_MIN_STOP` filter does not exist (3 tests)
`tests/test_fvg_min_stop_filter.py`

`AEGIS_FVG_MIN_STOP` appears in exactly one place outside the test docstring:
nowhere. The string is defined nowhere in the product. `strategy/fvg.py:352`
`_structural_levels` builds geometry with no width cutoff, so a 0.02% stop is
formed and offered even under a configured 0.30% floor.

### B5 — `build_phase_report` never populates `fx_rate` (2 tests)
`tests/test_realised_fee_fx_gate.py`

The **consumer** is built and the **producer** is not. `app/widgets/terminal/
analytics_panel.py:610` reads `report.get("fx_rate")` and already renders the
correct "NOT SET / cannot measure tier / AEGIS_INR_PER_USD" row, and
`execution/realised_fees.py:80 inr_per_usd()` exists and works. But
`build_phase_report` (app/services/phase_analytics_service.py:741) never emits
`fx_rate` or `fx_env`, so the panel always takes the unset branch. Half-wired is
worse than unwired here, because the panel looks like it is reporting a
measurement.

### B6 — `tools/maker_recost.py` duplicates the fee-wall constants (3 tests)
`tests/test_fee_wall_maker_floor.py`

```
AttributeError: module 'tools.maker_recost' has no attribute 'min_stop_fraction'
assert 'from decision.risk.fee_wall import' in <maker_recost source>
```

`decision/risk/fee_wall.py:239 min_stop_fraction()` exists and works.
`tools/maker_recost.py:52` re-declares `FEE_TO_RISK_MAX = 0.25` as a local
literal with a comment pointing at the real one, and hardcodes `maker_floor` /
`taker_floor` instead of importing them. The test is asking for the single
source of truth. Cheap to fix, and the duplication is a live drift hazard: move
`FEE_TO_RISK_MAX` and this tool silently measures the wrong thing.

---

## C. Stale expectations (1 test, 1 file)

### C1 — FX primitive re-export asserted by object identity
`tests/test_fee_tier_wiring.py::TestFxIsNeutral::test_execution_still_reexports_them` (1)

```
assert <function inr_per_usd at 0x...E8510> is <function inr_per_usd at 0x...E81A0>
```

The test's stated contract — "the FX primitives moved so a display panel need
not import the execution layer; both old and new import paths must work" — **is
satisfied**: `execution/realised_fees.py:80` and `config/fx.py:57` both define
`inr_per_usd`, both read `AEGIS_INR_PER_USD` on every call, and both return the
same value. Identity fails because the code *duplicates* the function instead of
re-exporting it.

My recommendation is to fix the **product**, not the test. Two independent FX
readers can drift, and one of them is in the execution layer where a silent
divergence would mis-price realised fees in INR. Replace the definition in
`execution/realised_fees.py` with `from config.fx import FX_ENV, inr_per_usd`.
The test then passes and the duplication is gone.

I count this under stale only because the observable behaviour is already right;
the duplication is real and I would not merge it knowingly.

---

## The one I could not classify

`tests/test_model_trainer.py` (1 failure) — baseline-proven pre-existing: it
fails on a clean checkout of this branch with none of my commits applied. The
rest of that file passes, and `matrix()` was removed from `model_trainer.py` in
`92d7179`, so the most likely cause is a test that still expects the deleted
vectorisation path. I did not chase it further because it is unrelated to the
risk-gate work and was red before I started.

---

## Recommended order

1. **A3** — the advisory loop is dead. Nothing else in this list matters if the
   model is never consulted on a live decision.
2. **B1** — funding is priced and dropped, so every multi-window position
   under-reports its cost. One field plus one kwarg.
3. **A1 + A2** together — one root cause, one decision about what
   `entry_leg="maker"` should mean.
4. **B6** — delete a duplicated constant, import it instead.
5. **B5** — one line in `build_phase_report`.
6. Everything in B2, B3, B4 is unfinished work, not breakage. Either schedule it
   or mark those files `xfail(strict=True)` so CI stops reporting planned work
   as regressions.

## A note on method

Two claims I made earlier in this investigation were wrong and are corrected in
the classifications above:

- I reported the kill switch missing. It exists at `execution/safety.py:23` and
  is enforced on six order paths; the audit in b504904 now proves that
  behaviourally rather than by assertion.
- I reported `AEGIS_FUNDING_INTERVAL_HOURS` unread. It has a reader at
  `config/funding_rates.py:96`.

Both were greps I did not run. Every absence claim in this document is backed by
a grep or a direct execution, and where I could not establish something I have
said so rather than guessed.