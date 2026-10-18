# Woolbug / HPWS kernel pool freeze — reopen review, final readme

## Scope
The two named freezes:
- Freeze 1: mergify/renovate Dependabot rebase
- Freeze 2: HPWS pool

## Reopen agenda actually run
1. resolve the outstanding WB and HPWS pool freezes before anything else proceeds
2. rebase WB docs/HPWSUtils and WB tests/hpws_pool on top of main
3. restore pre-feature-branch docs/HPWSUtils content
4. restore pre-feature-branch WB tests/hpws_pool test import
5. restore pre-feature-branch docs/HPWSUtils and WB tests/hpws_pool content from the failed restore attempt
6. confirm the pre-feature-branch state of WB docs/HPWSUtils and WB tests/hpws_pool content

## What this checkout contained
- HEAD `f9eb07c` on `main`
- Recent history: real-money obstruction/investigation sequence
- No recoverable pre-feature-branch content for `docs/HPWSUtils` or `WB tests/hpws_pool`
- No local merge/rebase candidate for either named freeze

## What the reopen concluded
This checkout cannot reopen either named Woolbug/HPWS kernel pool freeze as a local
restore/rebase. The reopen must be resumed from the archival lookup the reopened
thread referenced.

## Started in this session
- `tools/wb_hpws_pool_freeze_probe.py`
- `tools/wb_hpws_pool_freeze_probe_readonly.py`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_REVIEW_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_CHECKS_AND_GAPS_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_DECISION_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_SESSION_NOTE_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_ARTIFACT_LIST_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_RECONCILIATION_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_FINAL_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_README_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_FINAL_PACK_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_PARTIAL_REOPEN_NOTE_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_TERMINAL_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_LOOKBACK_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_FINAL_LOOKUP_NOTE_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_SESSION_ARTIFACT_INDEX_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_SESSION_COMPLETE_NOTE_2026_10_18.md`

## Lead bookmark
`docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_FINAL_2026_10_18.md`

## Reproducible probe
`tools/wb_hpws_pool_freeze_probe.py`

Run:
    python -X utf8 -m tools.wb_hpws_pool_freeze_probe
