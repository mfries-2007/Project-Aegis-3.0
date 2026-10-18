# Woolbug / HPWS kernel pool freeze — production reopen note, 2026-10-18

## What this checkout actually contained
- HEAD `f9eb07c` on `main`
- Recent history: real-money obstruction/investigation sequence
- No recoverable pre-feature-branch content for `docs/HPWSUtils` or `WB tests/hpws_pool`
- No local merge/rebase candidate for either named freeze

## What the reopen concluded
This checkout cannot reopen either named Woolbug/HPWS kernel pool freeze as a local
restore/rebase. The two named freezes are:
- Freeze 1: mergify/renovate Dependabot rebase
- Freeze 2: HPWS pool

Neither is recoverable as a local line of work under this HEAD, so the reopen must be
resumed from the archival lookup the reopened thread referenced.

## What the reopen produced
- `tools/wb_hpws_pool_freeze_probe.py`
- `tools/wb_hpws_pool_freeze_probe_readonly.py`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_FINAL_SESSION_COMPLETE_NOTE_2026_10_18.md`
- and the rest of the reopen review set under `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_*.md`

## One line
This checkout could not reopen either named Woolbug/HPWS kernel pool freeze as a local
restore because the pre-feature-branch content for `docs/HPWSUtils` and `WB
tests/hpws_pool` is not present under this HEAD; the reopen has to come from the
archival lookup the reopened thread referenced.
