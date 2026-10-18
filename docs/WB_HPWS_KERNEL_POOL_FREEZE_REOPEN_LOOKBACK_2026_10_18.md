# Woolbug / HPWS kernel pool freeze — reopen lookback, 2026-10-18

## Why the reopen stopped where it did
The reopen agenda assumed recoverable pre-feature-branch content for `docs/HPWSUtils`
and `WB tests/hpws_pool` under this checkout. This checkout does not contain that
content, so the agenda could be checked but not executed as a local restore/rebase.

## What the agenda assumed
- A restorable prior state for `docs/HPWSUtils`
- A restorable prior state for `WB tests/hpws_pool`, including its test import
- A local merge/rebase candidate for the two named freezes:
  - Freeze 1: mergify/renovate Dependabot rebase
  - Freeze 2: HPWS pool

## What this checkout supplied instead
- HEAD `f9eb07c` on `main`
- Recent history: real-money obstruction/investigation sequence
- No recoverable pre-feature-branch content for either named path
- No local merge/rebase candidate for either named freeze

## What the archival path must supply
- Confirmation that the archival lookup the reopened thread referenced actually contains
  the prior `docs/HPWSUtils` and `WB tests/hpws_pool` content
- A usable base for rebase/restore if that content exists
- An explicit statement of what is gone if it does not

## What the reopen did not invent
- No guessed prior content for `docs/HPWSUtils`
- No guessed prior content for `WB tests/hpws_pool`
- No fake rebase candidate for either named freeze

## Companion records
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_FINAL_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_REVIEW_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_CHECKS_AND_GAPS_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_DECISION_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_SESSION_NOTE_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_ARTIFACT_LIST_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_RECONCILIATION_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_PARTIAL_REOPEN_NOTE_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_TERMINAL_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_README_2026_10_18.md`
- `tools/wb_hpws_pool_freeze_probe.py`
- `tools/wb_hpws_pool_freeze_probe_readonly.py`
