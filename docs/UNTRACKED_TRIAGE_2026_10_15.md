# Untracked-file triage — 2026-10-15

**Why this happened.** `docs/VERIFIED_REMAINING_WORK_2026_10_15.md` §0 recorded
that the repository was not reproducible: safety gates and their tests existed
only in the working tree, so a fresh checkout could not run them. This is the
record of what was brought under version control, what was classified as scratch
and ignored, and what was deliberately left alone.

**Nothing here is committed.** Everything below is *staged* or ignored in the
working tree only. No `git push`, no commit, no branch change. Files another
agent had already staged were left exactly as they were.

Baseline before this work: **108 untracked**, of which the CI-referenced
scripts were missing from version control. After: **50 untracked**, none of them
a module that tracked code imports.

---

## 1. Staged — load-bearing (35 files)

Every one was syntax-checked first (`py_compile`, 22 checked, **0 failures**) so
a half-written file could not be staged as if it were finished.

**CI-critical — these were the real hole.** `.github/workflows/tests.yml` runs
both as *blocking* steps, and a fresh clone could not open either:

| File | Why it is load-bearing |
|---|---|
| `tools/secret_scan.py` | the credential-leak gate; exits 1 on a credential-shaped literal |
| `tools/requirements_pinned.py` | fails on any line that stops being an exact pin |

**Verification, after staging — both now run and pass:**

```
$ python -X utf8 tools/secret_scan.py
secret scan: 963 file(s) ... no credential-shaped literal found     EXIT=0
$ python -X utf8 tools/requirements_pinned.py
dependency pins: requirements.txt ... every pin is exact and matches the environment   EXIT=0
```

So the CI gate that "cannot fail" is now a gate that actually runs. This matters
directly for real money: it is the control meant to stop a credential reaching a
commit, and there is a known historical key exposure still unrotated.

**Evidence machinery:**

| File | Why |
|---|---|
| `tools/verify_run_export.py` | the export self-consistency check the docs say the daily round requires |
| `tools/run_xrp_doge_offer_round.py` | the round runner that calls it — staging the test exposed this one via the reachability guard, which is the guard working correctly |
| `tools/dedupe_trade_ledger.py` | the ledger dedupe tool the checklist names |
| `tools/accrual_dashboard.py`, `tools/target_geometry_sweep.py` | imported by `tests/test_win_rate_policy.py`; these two were the *original* failing reachability case |
| `tools/offer_recost.py`, `tools/xrp_scalp_trade_diagnosis.py` | research/evidence tools |
| `backtesting/backtest_launcher/launch_doge_swing_1m_30d.py` | a launcher whose tracked peers the roster launchers expect |

**Tests (10):** `test_requirements_pinned.py`, `test_secret_scan.py`,
`test_dataset_identity.py`, `test_dedupe_trade_ledger.py`,
`test_paper_close_dedup.py`, `test_phase_registry_currency.py`,
`test_trade_logger_dedupe.py`, `test_trades_store_dedupe.py`,
`test_accrual_target_tools.py`, `test_round_export_gate.py` — every one is
named by a governing document as the proof for a claim, which made tracking
them a prerequisite for those claims being checkable.

**Docs (14):** `PRE_LIVE_REQUIREMENTS_2026_10_13.md`,
`XRP_DOGE_REAL_MONEY_IMPLEMENTATION_PLAN_2026_10_13.md`,
`OUTSTANDING_STATUS_2026_10_13.md`, `XRP_DOGE_FUNDING_LOG.md`,
`CREDENTIAL_ROTATION_AND_HISTORY_PURGE.md`, `ACCRUAL_TARGET_100_WEEK.md`,
`DOGE_SWING_30D_EXPORT_PROOF_2026_10_13.md`, plus the records written today,
plus the two governing documents this pass corrected (§ the three-key
reconciliation: `GO_LIVE_2026_10_31.md`, `REAL_MONEY_READINESS_CHECKLIST.md`). The two *governing* documents were themselves untracked, which is worth
sitting with: the plan could not have been read from a clean checkout.

**Also staged:** `.gitignore` (see §2 — my change).

## 2. Ignored — scratch and backups (58 paths)

`*.db` does **not** match `aegis.db.bak_20261012_223614`, because the name ends
in a stamp rather than in `.db`. So two **70–80 MB** database copies
(`data/aegis.db.bak_*` 77 MB, `data/aegis.db.prerestore_*` 73 MB) were sitting
one `git add` away from the repository. Added, with the reason in the file:

- `data/aegis.db.bak_*`, `data/aegis.db.prerestore_*` — restore points
- `data/trades/*.pre_dedupe` — pre-repair ledger copy
- root scratch: `/_diag.*` (a **5.1 MB** `_diag.out`), `/_fullsuite.*`,
  `/_g[0-9]_*.txt`, `/_run*.bat`, `/_run_batch.py`, `/_stale_evidence.py`,
  `/_spec_*.json`, `/captured_test.jsonl`, `/%TEMP%*`

Effect: untracked fell **108 → 50**. Verified with `git check-ignore` on each.

## 3. Deliberately NOT staged

**Evidence and run artifacts (44 paths) — an owner decision, not mine.**
`data/backtests/*.json` (7 exports), `data/backtests/experiments/*.json` (20
registry entries), `data/backtests/xrp_sweep/*.json` (4), five timestamped
`data/backtests/output/…` directories, `.round_done_*` markers (4),
`data/trades/` reports (4), `backtest_archive/`.

These are generated evidence, and the repo already ignores comparable
directories (`/data/exports/`, `/data/learning/`). But the docs also say
"never overwrite the only baseline", and **12 tracked baseline exports are still
deleted from the working tree** under
`data/backtests/output/13 10-10-26 2141 to 2141/`. Whether to track new
baselines, restore the deleted ones, or leave the whole tree generated is a
call about how evidence is versioned — not something to decide as a side effect
of a staging pass.

**Two tools, classified as local scratch — confirmed, not assumed:**

| File | Evidence |
|---|---|
| `tools/run_selected_backtests.py` | referenced by **no** tracked file, and by no other file in the tree; a one-off driver |
| `tools/_phase_report_snapshot.py` | unreferenced anywhere; the `_` prefix follows the repo's private-helper convention |

Both were checked against tracked *and* untracked files, because the reachability
guard follows **import** edges only and would not see a script that something
merely *invokes* — the blind spot recorded in
`docs/VERIFIED_REMAINING_WORK_2026_10_15.md` §6.

## 4. Verification after staging

```
$ python -X utf8 -m pytest tests/test_untracked_reachability.py -q
12 passed                                                              EXIT=0
```

The suite's single failure — `test_classify_finds_nothing_reachable_right_now` —
is **resolved**. The guard first flagged `tools/accrual_dashboard.py` and
`tools/target_geometry_sweep.py`, then, once their importer was tracked,
`tools/run_xrp_doge_offer_round.py`. That cascade is the guard behaving exactly
as designed, and it is why the fix is staged files rather than a weakened
assertion.

## 5. What is still true

- **Not committed.** Someone must review and commit; `git status` shows the
  staged set.
- Files another agent had staged before this work were untouched, and 264
  tracked files carry other agents' uncommitted modifications — this staging
  pass does not resolve or judge those.
- The historical key exposure (`f06c438`) still needs rotation; the secret scan
  can now *run*, which is a prerequisite, not the repair.
- The 12 deleted tracked baselines remain deleted.
