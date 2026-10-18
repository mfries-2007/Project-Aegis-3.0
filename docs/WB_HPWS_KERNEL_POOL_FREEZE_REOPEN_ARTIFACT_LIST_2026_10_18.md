# Woolbug / HPWS kernel pool freeze — reopen artifact list, 2026-10-18

## Probe
- `tools/wb_hpws_pool_freeze_probe.py`

## Reopen review records
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_REVIEW_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_CHECKS_AND_GAPS_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_DECISION_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_SESSION_NOTE_2026_10_18.md`

## What these cover
- What the two named freezes are, as checked from this checkout
- What is and is not recoverable as a local restore/rebase under this HEAD
- What the reopen checked versus what it still cannot settle
- The reopen decision and what the reopened thread must now do
- A session note summarizing what ran and what it left for the archival path

## One-line index
This checkout could not reopen either named Woolbug/HPWS kernel pool freeze as a local
restore because the pre-feature-branch content for `docs/HPWSUtils` and `WB
tests/hpws_pool` is not present under this HEAD; the reopen has to come from the
archival lookup the reopened thread referenced.
