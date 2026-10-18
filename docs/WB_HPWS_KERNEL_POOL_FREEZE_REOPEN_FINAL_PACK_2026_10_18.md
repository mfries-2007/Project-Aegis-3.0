# Woolbug / HPWS kernel pool freeze — reopen final pack, 2026-10-18

## What was requested
The reopened thread named two freezes and a default reopen agenda:

1. resolve the outstanding WB and HPWS pool freezes before anything else proceeds
2. rebase WB docs/HPWSUtils and WB tests/hpws_pool on top of main
3. restore pre-feature-branch docs/HPWSUtils content
4. restore pre-feature-branch WB tests/hpws_pool test import
5. restore pre-feature-branch docs/HPWSUtils and WB tests/hpws_pool content from the
   failed restore attempt
6. confirm the pre-feature-branch state of WB docs/HPWSUtils and WB tests/hpws_pool content

The two named freezes are:
- Freeze 1: mergify/renovate Dependabot rebase
- Freeze 2: HPWS pool

## What this checkout actually contained
- HEAD `f9eb07c` on `main`
- Recent history: the real-money obstruction/investigation sequence
- No recoverable pre-feature-branch content for `docs/HPWSUtils` or `WB tests/hpws_pool`
- No local merge/rebase candidate for either named freeze

## What the reopen concluded
- The reopen cannot proceed as a local restore/rebase from this checkout.
- The two named freezes are not recoverable as a local line of work under this HEAD.
- The reopen must be resumed from the archival lookup the reopened thread referenced.

## What was produced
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

## One line
This checkout could not reopen either named Woolbug/HPWS kernel pool freeze as a local
restore because the pre-feature-branch content for `docs/HPWSUtils` and `WB
tests/hpws_pool` is not present under this HEAD; the reopen has to come from the
archival lookup the reopened thread referenced.
