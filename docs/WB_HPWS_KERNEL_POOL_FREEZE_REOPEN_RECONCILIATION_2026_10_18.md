# Woolbug / HPWS kernel pool freeze — reopen reconciliation, 2026-10-18

## What the reopen agreed with the reopened thread
- The two named freezes are in scope: the mergify/renovate Dependabot rebase freeze
  and the HPWS pool freeze.
- The reopen should resolve those freezes before anything else proceeds.
- The reopen should rebase `WB docs/HPWSUtils` and `WB tests/hpws_pool` on top of
  main if prior content is recoverable.

## What the reopen could not confirm from this checkout
- Any pre-feature-branch content for `docs/HPWSUtils` or `WB tests/hpws_pool` under
  this HEAD.
- Any local merge/rebase candidate that would let this checkout resume either named
  freeze.
- Any distinct local line of work for either named freeze under this HEAD's recent
  history.

## What the reopened thread must now carry
- The archival lookup for the two named freezes, since this checkout does not contain
  the pre-feature-branch content.
- Confirmation that the archival record actually contains the prior `docs/HPWSUtils`
  and `WB tests/hpws_pool` content before any rebase/restore is attempted.
- Acceptance that, under this checkout's current `main`, the reopen cannot be completed
  as a local restore/rebase.

## What the reopen deliberately did not do
- It did not invent prior content.
- It did not assume either named freeze was recoverable locally.
- It did not edit `docs/HPWSUtils` or `WB tests/hpws_pool` into a guessed state.

## Companion records
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_REVIEW_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_CHECKS_AND_GAPS_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_DECISION_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_SESSION_NOTE_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_ARTIFACT_LIST_2026_10_18.md`
- `tools/wb_hpws_pool_freeze_probe.py`
