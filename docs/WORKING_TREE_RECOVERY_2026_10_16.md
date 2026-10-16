# Working-tree recovery — 2026-10-16

**What happened.** This time the loss was not one file — it was the *whole uncommitted
working state*. This checkout (`E:/Project-Aegis 3.0 - Copy`, branch `main`) carried a
large pile of uncommitted modifications — the same pile `docs/UNTRACKED_TRIAGE_2026_10_15.md`
describes, where load-bearing gates and their tests exist only in the working tree.
During a failed agent turn:

| time (local) | what |
|---|---|
| 17:41:30 | commit `a30eccc` — feed-collector wiring + `tools/test_feed_live_allowlist.py` |
| 17:44:00 | `git stash` (the turn's own doing) — **removes the whole pile from the working tree** |
| ~18:00:16 | a bulk revert writes HEAD content back over ~250 tracked files |
| 18:02:23 | `git checkout -- data/backtests/*.json` reverts the artifact set |
| later | `git stash pop` / `git stash drop` both fail (concurrent `index.lock`) |

The result was a working tree that was *byte-identical to HEAD* for every tracked code
path — and therefore **failed its own committed test suite**:

```
$ python -X utf8 -m pytest tests/test_live_symbol_allowlist.py -x -q
ImportError: cannot import name 'LIVE_SYMBOL_ALLOWLIST' from 'config.exec_policy'
```

`tests/test_live_symbol_allowlist.py` is committed; `config/exec_policy.LIVE_SYMBOL_ALLOWLIST`
(`= ("XRPUSD", "DOGEUSD")`, plus `live_symbol_allowed`) existed only in the pile. So did
`tools/test_feed_live_allowlist.py`'s own `live_allowlisted_non_focus_symbols()`, i.e. the
regression test committed three minutes earlier by `a30eccc` could not even be imported.

**The only copy was `stash@{0}`** (`120e999`, base `a30eccc`, created 17:44:00, 267 tracked
files, no untracked parent).

## What was restored

```
git restore --source='stash@{0}' --worktree -- <216 non-data paths from the stash>
git restore --source='stash@{0}' --worktree -- data/backtests/*_latest.json \
                                                data/backtests/frontend_validation.json
```

* **Restored (216 paths):** every `app/`, `tools/`, `tests/`, `core/`, `config/`,
  `decision/`, `execution/`, `market_data/`, `strategy/`, `learning/`, `backtesting/`,
  `paper_trading/`, `docs/`, `diagnostics/`, `.github/` path the stash held, plus
  `AGENTS.md`, `.gitignore` and `requirements.txt`.
* **Deliberately NOT restored (the live `data/` paths):** candle archives
  (`data/candles/*`), signal and journal appends (`data/signals/*`, `data/journal/*`),
  `data/execution/*.jsonl`, `data/paper_trading/*`, `data/trades/*`, `data/research/*`,
  `data/aegis.db-*`, `data/watchdog/*`. The stashed copies of these are *older snapshots*
  of files the running system writes continuously; writing them back would regress live
  data for no benefit. They were left as they are.
* **The restored paths had no newer local work to clobber:** at the time of the restore,
  `git diff --name-only HEAD` named only the ten live `data/` files, i.e. nothing else had
  been written since 18:00:16.
* **Verified after the restore:** `python -m core.syntax_verify` → 334 sources parse clean;
  `tests/test_live_symbol_allowlist.py`, `tests/test_always_on_scanner.py`,
  `tests/test_feed_collection.py`, `tools/test_feed_live_allowlist.py` → 67 passed;
  `tests/test_validation_pipeline.py`, `tests/test_dataset_identity.py`,
  `tests/test_round_export_gate.py`, `tests/test_feed_backtests_to_validation.py`,
  `tests/test_strategy_validator.py` → 84 passed.

## `stash@{0}` is still on disk — do NOT pop it

The stash was left in place as the recovery point for the record above. Its content is now
**already in the working tree**: `git diff --name-only stash@{0} | grep -v '^data/'` names
only the files changed *after* the restore (the scanner wiring fix, its two test files,
this document, and the `.freebuff` worktree pointer) — every other path it holds is on
disk. A `git stash pop` now would re-apply 267
files onto themselves and produce a conflict mess for no gain; `git stash drop` would throw
away the only copy of anything the restore deliberately skipped.

If you want it gone, look at what it holds first: `git stash show -p stash@{0} -- <path>`.

## Still true after this

* `data/backtests/frontend_validation.json` and `data/backtests/output/.round_state.json`
  are modified in the working tree and **not** committed. The first is a point-in-time
  liveness record (regenerated 2026-10-16T12:09:04Z); the second is run state.
* The six `data/backtests/*_latest.json` artifacts **were** committed (`c9987ba`) — all six
  working copies are re-runs of a newer code state than the committed copies, so none was a
  stale leftover.
* `app/services/always_on_scanner.py` still restates the guard's budget as
  `_FEED_GUARD_BUDGET_SECONDS = 300.0` with a comment saying it "must not import it". That
  was written for the *market_data* layering rule; the scanner sits above `execution` and
  could read `DEFAULT_MAX_STALE_SECONDS` from it (as `tools/demo_autopilot.py` does with
  `FeedHealth.max_stale_seconds`), which would remove the last restated copy of that number.
  Left alone here because the wiring task's constraint named the import explicitly.
* The lesson of `docs/UNTRACKED_TRIAGE_2026_10_15.md` repeats: with this much load-bearing
  work uncommitted, a single `git stash` in a shared checkout is a data-loss event. Commit
  the gates, or keep them on a branch, before running recovery commands on a dirty tree.
