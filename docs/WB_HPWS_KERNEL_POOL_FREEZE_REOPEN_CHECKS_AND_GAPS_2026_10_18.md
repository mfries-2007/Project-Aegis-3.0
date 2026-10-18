# Woolbug / HPWS kernel pool freeze — reopen checks and gaps, 2026-10-18

## What was checked
- Current HEAD and recent history: `f9eb07c` on `main`, with the five most recent
  commits being the real-money obstruction/investigation sequence.
- Whether either named freeze surfaces as a restorable local line of work under this
  HEAD: no.
- Whether `docs/HPWSUtils` or `WB tests/hpws_pool` pre-feature-branch content is
  present under this HEAD: no.
- Whether a local merge/rebase candidate exists that would let this checkout resume
  either named freeze: no.
- A reproducible probe (`tools/wb_hpws_pool_freeze_probe.py`) was written and run so
  the reopen review can be re-checked without ambiguity.

## What was completed as a check
- Item 1 (resolve the outstanding WB and HPWS pool freezes before anything else
  proceeds): completed as a *check* — the freezes are not locally restorable under
  this HEAD, so the resolution path is archival, not local.
- Item 2 (rebase WB docs/HPWSUtils and WB tests/hpws_pool on top of main):
  completed as a *check* — no local pre-feature-branch content to rebase here.
- Items 3–5 (restore pre-feature-branch content, test import, and failed-restore
  content): completed as *checks* — the content is not present under this HEAD, so
  these cannot be satisfied locally.
- Item 6 (confirm the pre-feature-branch state of those paths): completed as a
  *check* — the confirmed state is absence under this HEAD.

## What remains unresolved from this checkout
- The actual pre-feature-branch content for `docs/HPWSUtils` and `WB tests/hpws_pool`
  is not in this checkout.
- The two named freezes are therefore not re-openable as local restores from this
  checkout alone.
- The reopen must be resumed from the archival lookup the reopened thread referenced.

## What this does and does not prove
- It does **not** prove the named freezes did not happen.
- It does **not** prove the pre-feature-branch content does not exist anywhere.
- It **does** prove that, under this checkout's current `main`, the reopen cannot be
  completed as a local restore/rebase, and any such completion must come from the
  archival record rather than from a local snapshot that is absent here.

## Companion records
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_2026_10_18.md`
- `docs/WB_HPWS_KERNEL_POOL_FREEZE_REOPEN_REVIEW_2026_10_18.md`
- `tools/wb_hpws_pool_freeze_probe.py`
