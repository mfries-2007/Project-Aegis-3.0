# Woolbug / HPWS kernel pool freeze — partial reopen note, 2026-10-18

## What was achieved from this checkout
- The two named freezes were formally checked against this checkout:
  - Freeze 1: mergify/renovate Dependabot rebase
  - Freeze 2: HPWS pool
- The six-item reopen agenda was tracked and each item was handled as a check.
- A reproducible probe was written and run so the reopen review is re-checkable.

## What was not achieved from this checkout
- No pre-feature-branch content for `docs/HPWSUtils` or `WB tests/hpws_pool` was
  found under this HEAD.
- No local merge/rebase candidate for either named freeze was found.
- The reopen therefore could not complete as a local restore/rebase.

## Where the reopen stopped
It stopped at the point where the missing pre-feature-branch content would have been
needed. From this checkout alone, that content is not present, so the reopen cannot
resume locally.

## Where it must resume
From the archival lookup the reopened thread referenced, once that record is
confirmed to actually contain the prior `docs/HPWSUtils` and `WB tests/hpws_pool`
content.

## Companion records
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_FINAL_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_REVIEW_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_CHECKS_AND_GAPS_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_DECISION_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_SESSION_NOTE_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_ARTIFACT_LIST_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_RECONCILIATION_2026_10_18.md`
- `tools/wb_hpws_pool_freeze_probe.py`
- `tools/wb_hpws_pool_freeze_probe_readonly.py`
