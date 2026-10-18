# Woolbug / HPWS kernel pool freeze — reopen final lookup note, 2026-10-18

## What was looked up
- Current checkout HEAD: `f9eb07c` on `main`
- Recent commit history: real-money obstruction/investigation sequence
- Recoverable pre-feature-branch content for `docs/HPWSUtils`: not present
- Recoverable pre-feature-branch content for `WB tests/hpws_pool`: not present
- Local merge/rebase candidate for either named freeze: not present

## What was found
- The two named freezes are not recoverable as a local restore/rebase under this HEAD.
- The two named freezes are:
  - Freeze 1: mergify/renovate Dependabot rebase
  - Freeze 2: HPWS pool

## What was not found
- Pre-feature-branch content for `docs/HPWSUtils`
- Pre-feature-branch content for `WB tests/hpws_pool`, including its test import
- Any local merge/rebase candidate for either named freeze

## What the archival path must now carry
- The prior `docs/HPWSUtils` content, if it actually exists in the archival record
- The prior `WB tests/hpws_pool` content, including its test import, if it actually
  exists in the archival record
- An explicit statement of what is gone if it does not

## What the reopen produced
- `tools/wb_hpws_pool_freeze_probe.py`
- `tools/wb_hpws_pool_freeze_probe_readonly.py`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_FINAL_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_REVIEW_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_CHECKS_AND_GAPS_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_DECISION_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_SESSION_NOTE_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_ARTIFACT_LIST_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_RECONCILIATION_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_PARTIAL_REOPEN_NOTE_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_TERMINAL_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_LOOKBACK_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_README_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_FINAL_PACK_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_FINAL_LOOKUP_NOTE_2026_10_18.md`

## One line
This checkout could not reopen either named Woolbug/HPWS kernel pool freeze as a local
restore because the pre-feature-branch content for `docs/HPWSUtils` and `WB
tests/hpws_pool` is not present under this HEAD; the reopen has to come from the
archival lookup the reopened thread referenced.
