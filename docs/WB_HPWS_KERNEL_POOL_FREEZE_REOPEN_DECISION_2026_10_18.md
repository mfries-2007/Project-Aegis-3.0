# Woolbug / HPWS kernel pool freeze — reopen decision, 2026-10-18

## Decision
From this checkout, the reopen cannot proceed as a local restore/rebase of the two
named Woolbug/HPWS kernel pool freezes, because the pre-feature-branch content for
`docs/HPWSUtils` and `WB tests/hpws_pool` is not present under this HEAD. The reopen
is therefore deferred to the archival lookup the reopened thread referenced, and no
local content was invented or assumed.

## What was settled
- The reopen agenda items 1–6 were all handled as checks.
- The current checkout does not contain a usable pre-feature-branch snapshot for the
  two named paths.
- The two named freezes do not surface as a restorable local line of work under this
  HEAD.

## What was not settled
- The actual pre-feature-branch content for `docs/HPWSUtils` and `WB tests/hpws_pool`
  is not in this checkout.
- The two named freezes are not re-openable as local restores from this checkout alone.
- Any rebase or restore must come from the archival record the reopened thread named.

## What the reopened thread must now do
- Confirm the two freezes from the archival lookup the thread referenced.
- Re-apply the pre-feature-branch content for `docs/HPWSUtils` and `WB tests/hpws_pool`
  from that archival source if it actually contains it.
- Do not treat this checkout's current `main` as if it already held that prior content.

## Companion records
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_REVIEW_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_CHECKS_AND_GAPS_2026_10_18.md`
- `tools/wb_hpws_pool_freeze_probe.py`
