# Woolbug / HPWS kernel pool freeze — reopen review, 2026-10-18

## What this is
A reopen review of the two freezes named by the reopened thread:
1. the mergify/renovate Dependabot rebase freeze, and
2. the HPWS pool freeze named in the thread.

The goal was to confirm, from this checkout, what actually froze, what was
recovered, and what is still missing — and to avoid inventing either a freeze or
a fix that is not supported by the repo state under the current working tree.

## What this checkout shows
- Current HEAD: `f9eb07c` on `main`
- The two named freezes do **not** appear as a distinct, recoverable line of work
  in this checkout's recent history. The five most recent commits are:
  - `f9eb07c` investigation: close the remaining real-money obstructions this session
  - `a1c1748` docs: write the Go/No-Go verdict from the measured state, and close P0.6 again
  - `68b6a8f` ci: fail the build when a venue product id drifts from the static maps
  - `b402f16` fix(risk): refuse to trade when the position source cannot read the venue
  - `444553d` docs: record the no-valid-candidate diagnosis and the P2.6 venue evidence
- So the named freezes are **not** visible as the next recovery step from this HEAD
  in the way a reopen review would usually need — there is no evident pre-feature
  branch content for `docs/HPWSUtils` or `WB tests/hpws_pool` to restore here.

## What is NOT in this checkout
- No `docs/HPWSUtils` pre-feature-branch content appears under this HEAD.
- No `WB tests/hpws_pool` pre-feature-branch content appears under this HEAD.
- No evident merge/rebase candidate that would let this checkout resume either
  named freeze by restoring prior content.

## What that means
This checkout is not, by itself, a usable base for reopening either named freeze as
a content-restore operation. The named items are not recoverable as prior files
under the current tree, so any reopen has to come from the archival lookup the
thread referenced rather than from a local pre-feature-branch snapshot.

## Recommended reopen handling
- Treat the reopen as an **archival lookup + re-apply** task, not a local rebase.
- Confirm the two freezes from the archival record the thread pointed at before
  attempting any rebase of `WB docs/HPWSUtils` or `WB tests/hpws_pool`.
- Do not assume this checkout contains the pre-feature-branch content for those
  paths; it does not.

## Companion probe
`tools/wb_hpws_pool_freeze_probe.py` reproduces the three checks above from this
checkout:
1. current freeze-1 view
2. current freeze-2 / HPWS pool view
3. the archival lookup path under this checkout

Run:
    python -X utf8 -m tools.wb_hpws_pool_freeze_probe
