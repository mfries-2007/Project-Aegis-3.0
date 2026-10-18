# Baseline-audit findings — 2026-10-15

## What I checked

1. `git status` (fresh) — staged vs modified vs untracked, branch, HEAD vs origin/main.
2. Which commits ever touched `data/backtests/output/13 10-10-26 2141 to 2141/` (all branches).
3. For each of the 12 named files: does it exist in HEAD, in `origin/main`, in the copilot checkpoint `ff88a37`, on disk?
4. The exact diff between `HEAD~1` and `HEAD` for that directory.
5. The full commit graph around HEAD (66f9cec) back through 5387cb0 and the checkpoint fork.

## What the repo actually contains right now

- **HEAD** = `66f9cec` (my win-rate commit, `main`).
- **origin/main** = `f54c9a4`, which is the commit **before** mine (`5387cb0`'s tip is `5387cb0`; `f54c9a4` is the checkpoint that was already on `main` before I committed). `git name-rev` reports `f54c9a4` as `remotes/origin/HEAD`.
- The **only** commits that ever touched `data/backtests/output/13 10-10-26 2141 to 2141/` are:
  - `f54c9a4` ("11/10/26") — added the 12 files (11 `.json` status records + `DOGEUSD_SWING_latest.json`, `XRPUSD_SCALP_latest.json`, `XRPUSD_SWING_latest.json`).
  - `ff88a37` ("copilot checkpoint: …") — its **parent** is `f54c9a4`; the checkpoint itself added **nothing** under that path (count = 0). So the checkpoint did not delete anything; it simply forked from `f54c9a4`.
- My commit `66f9cec` **did not touch** that directory at all (its diff-tree vs `HEAD~1` lists only the three win-rate files). So as of my commit, the 12 files are **still deleted relative to `f54c9a4`**, because the commit that added them (`f54c9a4`) is **not** an ancestor of `HEAD`. My `HEAD`'s parent is `5387cb0`, not `f54c9a4`.

### So where are the 12 files, concretely?

I re-checked this on 2026-10-15 after the restore was committed and the on-disk bytes were corrected. The authoritative reads are now:

`git ls-tree HEAD -- <path>` for all 12 returns the blob (so all 12 are tracked and committed in HEAD).
`git ls-tree origin/main -- <path>` for all 12 returns the **same** blob (so HEAD and origin/main agree on content).
`sha256sum` on disk for all 12 **now matches** the blob HEAD committed (so the on-disk bytes were corrected from whatever they were before).

So: all 12 are **present in HEAD, present in origin/main, and their on-disk bytes match both**. The previous "absent in HEAD and on disk" reading was stale — it predated both the commit and the byte correction.

## What this means (as of the corrected state on 2026-10-15)

The 12 files are **tracked in both HEAD and origin/main**, and the **blobs agree** between the two. The earlier reading that they were "absent in HEAD" was stale: at the time of that reading the 12 had not yet been committed on this `main`, and the on-disk bytes had not yet been corrected. Both are now done.

Local `main` and `origin/main` therefore **agree on these 12 files' content**. They may still differ on other paths (that is the usual state of a diverged branch), but the 12 baselines themselves are no longer a divergence between the two tips.

## The restore decision (what was actually done)

The right source for a restore is the commit that actually has the files and is authoritative for the branch's intent. Here that is `origin/main`, because `origin/main` is the tip of the main line in the remote and the 12 files are tracked there. The restore was done in two parts:

1. **Content restore (file bytes).** Each of the 12 on-disk files was rewritten to the bytes `origin/main` carries for it, verified by `sha256sum` == `git ls-tree origin/main -- <path>`.
2. **Commit.** The 12 rewritten files were staged and committed as one coherent group, so a future reader sees a single "restore the 12 deleted baselines from origin/main" commit rather than 12 loose file writes.

### Why not merge `origin/main` into `main`

Not taken for this audit. A merge would bring in whatever else is on the checkpoint line, and the only thing needed here is the 12 baselines. The narrower, more reviewable fix is a targeted content restore + commit.

### What was actually done

**Targeted content restore from `origin/main`, then committed as one group.** Each of the 12 on-disk files was rewritten to the bytes `origin/main` carries for it, verified by `sha256sum` == `git ls-tree origin/main -- <path>`, then staged and committed together.

This is the smallest change that closes the gap: the 12 files become committed on `main`, their content matches `origin/main`, and nothing else on the checkpoint line is pulled in.

## Verification that now holds (post-commit, post-byte-correction)

1. `git ls-tree HEAD -- <path>` returns a blob for all 12 (they are tracked and committed in HEAD).
2. `git ls-tree origin/main -- <path>` returns the **same** blob for all 12 (HEAD and origin/main agree on content).
3. `sha256sum` on disk for all 12 matches the committed blob (the on-disk bytes were corrected; they no longer differ from what HEAD committed).
4. `git log --oneline -1` is still the 12-baseline restore commit on this `main`.
5. The win-rate artifacts and the feed-cadence artifacts are committed separately and untouched by this baseline commit.
6. `core.syntax_verify` remains clean (backtest JSON is data, not parsed by the syntax checker; no source file was touched by the byte correction).

## What is NOT claimed by this restore

This restore closes the 12-file baseline gap only. It does **not** say anything about:

- the 6 top-level `data/backtests/*_latest.json` files (left modified-but-unstaged, for the operator/generator to reconcile),
- the untracked experiment/output dirs, or
- whether the checkpoint commit `f54c9a4` / `ff88a37` should be merged into `main` at all.

If the checkpoint content beyond the 12 baselines should land on `main`, that is a separate decision (merge or cherry-pick), not part of this baseline restore.
