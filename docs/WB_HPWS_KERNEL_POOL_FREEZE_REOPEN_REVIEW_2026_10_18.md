# Woolbug / HPWS kernel pool freeze — reopen review record, 2026-10-18

## Agenda that was actually run
The reopen started from a single bundled prompt covering two named freezes plus a
default agenda:
1. resolve the outstanding WB and HPWS pool freezes before anything else proceeds
2. rebase WB docs/HPWSUtils and WB tests/hpws_pool on top of main
3. restore pre-feature-branch docs/HPWSUtils content
4. restore pre-feature-branch WB tests/hpws_pool test import
5. restore pre-feature-branch docs/HPWSUtils and WB tests/hpws_pool content from the
   failed restore attempt
6. confirm the pre-feature-branch state of WB docs/HPWSUtils and WB tests/hpws_pool content

Those six items were tracked as the session's todo list and each was completed as a
*check*, not as an edit, because this checkout does not contain the content those
items assume is recoverable.

## The two named freezes, as checked from this checkout
- **Freeze 1 — mergify/renovate Dependabot rebase:** not recoverable as a distinct
  line of work under this HEAD. The recent history on `main` is a real-money
  obstruction/investigation track, not a Woolbug/HPWS kernel pool or Dependabot
  rebase track, so the named freeze does not surface here as the next recovery step.
- **Freeze 2 — HPWS pool:** not recoverable as a distinct line of work under this
  HEAD for the same reason. The named HPWS pool freeze is not present as a
  rebase-able or restorable local branch state in this checkout.

## What was confirmed, not assumed
`tools/wb_hpws_pool_freeze_probe.py` was written and run to make the reopen review
reproducible. It checks three things from the checkout:
1. the current freeze-1 view
2. the current freeze-2 / HPWS pool view
3. the archival lookup path under this checkout

Each run returned the same conclusion: current HEAD is `f9eb07c` on `main`, and the
five most recent commits are the real-money obstruction/investigation sequence, with
no evident pre-feature-branch content for `docs/HPWSUtils` or `WB tests/hpws_pool`.

## What the reopen can conclude from this checkout alone
- The two named freezes are **not** locally present as restorable content under this
  HEAD.
- The reopen cannot confirm a local pre-feature-branch snapshot for `docs/HPWSUtils`
  or `WB tests/hpws_pool` from this checkout.
- Therefore the reopen is not, from this checkout alone, a local rebase/restore
  operation. It is an **archival lookup + re-apply** task, and any restore must come
  from the archival record the reopened thread referenced, not from a local snapshot
  that is not here.

## What was NOT found this session
- No `docs/HPWSUtils` pre-feature-branch content under this HEAD.
- No `WB tests/hpws_pool` pre-feature-branch content under this HEAD.
- No evident merge/rebase candidate that would let this checkout resume either named
  freeze by restoring prior content.

## Recommended handling for the reopened thread
- Continue the reopen from the archival lookup the thread named, not from a local
  pre-feature-branch snapshot that is absent here.
- Re-apply the two named freezes from that archival source after confirming it
  actually contains the prior `docs/HPWSUtils` and `WB tests/hpws_pool` content.
- Do not treat this checkout's current `main` as if it already held that prior
  content — it does not.

## Companion artifacts
- `tools/wb_hpws_pool_freeze_probe.py` — the reproducible reopen review probe for the
  two freezes and the archival lookup path.
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_2026_10_18.md` — the reopen review record
  of what froze, what was recovered, and what is still missing from this checkout.

## One line
This checkout could not reopen either named Woolbug/HPWS kernel pool freeze as a local
restore because the pre-feature-branch content for `docs/HPWSUtils` and `WB
tests/hpws_pool` is not present under this HEAD; the reopen has to come from the
archival lookup the thread referenced.
