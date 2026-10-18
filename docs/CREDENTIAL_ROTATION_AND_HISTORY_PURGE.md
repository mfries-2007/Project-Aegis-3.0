# Credential Rotation + History Purge Runbook

**Status:** ACTION REQUIRED (operator only — destructive, cannot be run by an agent).
**Severity:** HIGH — a live Delta Exchange API key/secret was committed and pushed.
**Created:** 2026-10-12/13, by the failure-inspection pass.
**Audience:** the operator (mfries-2007). Read the whole thing before step 1.

---

## 0. TL;DR — do these in THIS order

1. **Rotate the key pair at Delta** (this alone closes the hole — do it first).
2. Confirm the new key/secret are in `.env` as `DELTA_API_KEY` / `DELTA_API_SECRET`.
3. **Purge the old secret from git history** (all branches), then force-push.
4. **Verify** the string is gone from every reachable blob.
5. Add a **pre-commit secret scan** so this cannot recur.

Skipping step 1 is the one mistake that matters: purging history does **not**
un-leak a credential that was already pushed and may have been read.

---

## 1. What happened (verified facts)

- `diagnostics/raw_delta_test.py` hardcoded a live key/secret:

  ```python
  API_KEY    = "7mrhb1LReG4expEx2BCJUV7SEgf208"
  API_SECRET = "ISiJdi6EkTtYcUccZkwjpbv7aUiD825gFolbRgnBnn5PqeAlHSgWDYII3qyF"
  ```

- Introduced in commit **`f06c438`** ("Initial Phase 5 stable build", 2026-07-08).
  That is the **only** commit in `raw_delta_test.py`'s path history.
- `f06c438` is reachable from **both** pushed branches:
  `origin/main` and `origin/mfries-2007-crypto-trading-app`.
- Remote: `https://github.com/mfries-2007/Project-Aegis-3.0.git`.
  **The repo probes as PRIVATE** (anonymous `raw.githubusercontent` → 404, GitHub
  API → 404), so the secret is **not world-readable** — but it is in pushed
  history and must be treated as **compromised**. Anyone with repo access, any
  fork, any local clone, and any CI log could contain it.

### What the inspection pass already fixed (in the working tree, NOT yet committed)

- `diagnostics/raw_delta_test.py` now reads `settings.delta_api_key` /
  `settings.delta_api_secret` instead of literals. The app reads those from
  `.env` (`DELTA_API_KEY` / `DELTA_API_SECRET`, via `config/settings.py`).
- `.env` **is** git-ignored (good). `diagnostics/` is **NOT** git-ignored — that
  is how the literal got committed.

> **Uncommitted by design.** Per `AGENTS.md`, the agent did not commit or push.
> The working-tree fix removes the secret from `HEAD` **going forward** but does
> **not** remove it from history `f06c438`. History purge is below.

---

## 2. STEP 1 — Rotate the key pair at Delta (do this FIRST)

The purge is cosmetic until this is done.

1. Log in to Delta Exchange (the **India** demo endpoint: `api.india.delta.exchange`
   — `BASE_URL` in `exchange/endpoints.py`; confirm which account the old literal
   belongs to before revoking).
2. **Revoke / delete the old API key** `7mrhb1LReG4expEx2BCJUV7SEgf208`.
3. **Create a new key/secret pair.**
4. **IP whitelisting: turn it OFF** for the new demo key (do **not** "add the IP").
   The machine's egress IP rotates daily; `docs/REMAINING_WORK_2026_10_03.txt` B-1
   records that a whitelisted key rejects signed reads with
   `ip_not_whitelisted_for_api_key`, and that whitelisting OFF is what worked on
   2026-09-20.
5. Paste the new values into `.env` (this file is git-ignored, so this is safe):

   ```env
   DELTA_API_KEY=<new key>
   DELTA_API_SECRET=<new secret>
   ```

6. Smoke-test the new key with the existing tooling (no code changes needed):

   ```bash
   python tools/demo_smoke_test.py
   ```

   Expect a clean preflight -> arm -> order -> close. If you see
   `ip_not_whitelisted_for_api_key`, whitelisting is still ON — go back to step 4.

**After this step the leak is dead regardless of what history says.** Steps 3-5
harden the repo itself.

---

## 3. STEP 2 — Purge the secret from history

`git-filter-repo` is **not installed** (checked: no `git-filter-repo` command, no
`git_filter_repo` python module). Install it first:

```bash
python -m pip install git-filter-repo
# or: https://github.com/newren/git-filter-repo (single file, put on PATH)
```

`git-filter-repo` requires a **fresh clone/mirror** (it rewrites every commit).
The safe pattern:

```bash
git clone --mirror https://github.com/mfries-2007/Project-Aegis-3.0.git aegis-mirror.git
cd aegis-mirror.git

cat > /tmp/replacements.txt <<'EOF'
literal:ISiJdi6EkTtYcUccZkwjpbv7aUiD825gFolbRgnBnn5PqeAlHSgWDYII3qyF==>REDACTED_DELTA_SECRET
literal:7mrhb1LReG4expEx2BCJUV7SEgf208==>REDACTED_DELTA_KEY
EOF

git filter-repo --replace-text /tmp/replacements.txt --force
```

`--replace-text` scrubs the string from **every** commit/branch/blob in the
mirror — which a single-file `path` filter would miss if the string ever leaked
elsewhere. (To excise the whole file instead:
`git filter-repo --path diagnostics/raw_delta_test.py --invert-paths`. For a
secret, `--replace-text` is the safer general choice.)

```bash
git remote add origin https://github.com/mfries-2007/Project-Aegis-3.0.git
git log --oneline -5   # sanity check before pushing
```

---

## 4. STEP 3 — Force-push the rewritten history

> WARNING **THIS IS DESTRUCTIVE — COORDINATE IT.** Per `AGENTS.md` this is a
> **shared multi-agent tree**. A history rewrite changes every commit SHA after
> `f06c438`. Before pushing: tell every other agent in this checkout to **stop
> and re-clone** (their work is against the old SHAs); stage your own paths only;
> never `git add -A`.

```bash
git push --force --all origin
git push --force --tags origin
```

Then, in the working checkout, after the push succeeds and others are re-cloning:

```bash
git fetch --all
git reset --hard origin/main
```

---

## 5. STEP 4 — Verify the purge actually worked

Verification is the step people skip. Two independent checks; **both must come back
empty** before you call this done.

### 5a. In the rewritten mirror (fast — do this first)

```bash
cd aegis-mirror.git
# Should print NOTHING. Any line = the secret still lives in that commit.
git log --all -S 'ISiJdi6EkTtYcUccZkwjpbv7aUiD825gFolbRgnBnn5PqeAlHSgWDYII3qyF' --oneline
git log --all -S '7mrhb1LReG4expEx2BCJUV7SEgf208' --oneline
# Belt-and-braces: grep the literal across every blob in every reachable commit.
git grep -I 'ISiJdi6EkTtYcUccZkwjpbv7aUiD825gFolbRgnBnn5PqeAlHSgWDYII3qyF' $(git rev-list --all) || echo "CLEAN"
```

### 5b. After the force-push lands (the one that proves it)

```bash
# Fresh anonymous clone of what is now on the server — no local state to mislead you.
git clone https://github.com/mfries-2007/Project-Aegis-3.0.git /tmp/aegis-verify
cd /tmp/aegis-verify
git log --all -S 'ISiJdi6EkTtYcUccZkwjpbv7aUiD825gFolbRgnBnn5PqeAlHSgWDYII3qyF' --oneline
# If GitHub still serves the OLD objects over the web UI/API (they cache aggressively),
# ask GitHub Support to run a GC / clear cached blobs, or wait — objects become
# unreachable after their GC.
```

> **Remember:** even a CLEAN verify here does **not** undo step 1. If you skipped
> rotating the key, a clean history is worthless — the old key still works until
> you revoke it. Rotation first, always.

---

## 6. STEP 5 — Prevent recurrence (nothing is installed yet — verified)

Checked in this environment: **no** `.pre-commit-config.yaml`, and `gitleaks`,
`detect-secrets`, and `trufflehog` are all **absent** from PATH. So today nothing
stops a literal secret from being committed again. Pick one:

### Option A — gitleaks via pre-commit (recommended)

```bash
python -m pip install pre-commit gitleaks   # or install gitleaks binary
```

Create `.pre-commit-config.yaml` at the repo root:

```yaml
repos:
  - repo: https://github.com/gitleaks/gitleaks
    rev: v8.18.4   # pin to a current release
    hooks:
      - id: gitleaks
```

```bash
pre-commit install         # wires the git hook
pre-commit run --all-files # run it once over the tree now
```

### Option B — repo-native guard (no new dependency)

The inspection pass already proved a tracked-tree scan is cheap (~2,000 `.py`
files, seconds). Wire that as a pytest so it runs in CI alongside
`core.syntax_verify`. Flag any **tracked** `.py`/`.env.example` file containing a
long high-entropy assignment (`KEY`/`SECRET`/`TOKEN`/`PASSWORD` = 20+ chars).
`.env` is already git-ignored, so scanning only **tracked** files avoids false
positives on the real secret store.

### Either way — two house rules that follow

- `diagnostics/` is **not** git-ignored (only `.env`/`.env.*` are). The literal got
  in precisely because a script in a non-ignored folder hardcoded creds. The
  working-tree fix makes `raw_delta_test.py` read `settings.*`; keep it that way
  and never re-inline a credential.
- Never `git add -A` in this shared tree (`AGENTS.md`). A secret slipped into an
  unrelated file would get staged silently. Stage your own paths.


---

## 7. Coordination + rollback (this is a shared multi-agent tree)

`AGENTS.md` is explicit that several agents edit this checkout at once. A history
rewrite is the one operation that breaks **all** of them simultaneously, because it
re-points every SHA after `f06c438`.

**Before the force-push (section 4):**

1. Tell every agent in this checkout to **stop, commit or stash, and stand down.**
2. Wait for in-flight edits to land so nothing is mid-write.
3. Take a safety mirror you can restore from if the rewrite misbehaves:

   ```bash
   cp -r aegis-mirror.git aegis-mirror.bak.git
   ```

**Rollback (if the rewrite went wrong and you have NOT yet pushed):**

```bash
cd aegis-mirror.git
# Re-fetch the true origin state into the backup and re-push from it, or simply:
git push --force 'https://github.com/mfries-2007/Project-Aegis-3.0.git' \
   'refs/remotes/origin/*:refs/heads/*'
```

**After the push succeeds:** every working clone must re-sync against the new SHAs:

```bash
git fetch --all --prune
git reset --hard origin/main        # local branches rebuilt on the new base
```

If an agent had **uncommitted** work when the SHAs changed, `git stash` before
`reset --hard`, then `git stash pop` and resolve. Do not `rebase` old commits onto
the new base — they still contain the old secret.

---

## 8. Final checklist (tick every line)

- [ ] **1.** Old key `7mrhb1LReG4expEx2BCJUV7SEgf208` **revoked** at Delta.
- [ ] **2.** New key/secret in `.env` as `DELTA_API_KEY` / `DELTA_API_SECRET`.
- [ ] **3.** IP whitelisting **OFF** on the new demo key (not "add the IP").
- [ ] **4.** `python tools/demo_smoke_test.py` passes end-to-end with the new key.
- [ ] **5.** `git-filter-repo` installed; mirror cloned; `--replace-text` run.
- [ ] **6.** Mirror verify (5a) comes back **empty**.
- [ ] **7.** All agents stood down; safety backup mirror taken.
- [ ] **8.** Force-push `--all` + `--tags` to origin.
- [ ] **9.** Fresh-clone verify (5b) comes back **empty**.
- [ ] **10.** A secret scan (section 6, Option A or B) is wired into pre-commit/CI.

> When 1, 4, and 10 are done, the hole is closed and future-proofed even if you
> defer the history purge. The purge is the tidy-up; **rotation is the fix.**

