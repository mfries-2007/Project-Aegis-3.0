# Working in this repository with other agents

Several agents edit this tree **at the same time**, from the same
checkout. This file is the convention they all follow. Read it before
your first edit.

## The rule

**Take the write lock before you edit a file. Release it when you are
done.**

```python
from core.source_lock import edit_lock

with edit_lock("decision/decision_engine.py"):
    ...make the edit...
```

If another agent holds it, `acquire` raises `SourceBusy` naming the
holder, its host and when it took the lock. **Do not edit anyway.** Wait,
or move to a different file and come back. Editing a file another agent
is mid-way through is how the two of you splice each other's fragments
into the same region.

From a shell:

```bash
python -m core.source_lock status    # who holds what (LIVE vs STALE)
python -m core.source_lock verify    # parse-check the sources
```

Holding is deliberately **not** a shell command. A lock only means
something while its holder is alive, so `source_lock take f.py` would
claim the file and go stale the moment the process exited — it would
look like it worked while doing nothing. Claim a file from inside the
process that is doing the editing, which is what `edit_lock` is for.

Reading is never blocked. A file another agent holds is still readable
— deliberately, so one agent thinking does not freeze everyone else.

### Editing without splicing: prefer `tools/atomic_edit.py`

A hand-rolled edit is the other half of the same hazard. On 2026-10-14 a
temp script wrote new text over an old file and had its `truncate()`
refused, so the old tail stayed spliced onto the new content — in a file
that still imported, and that `core.syntax_verify` passed, because the
splice was syntactically valid. A lint pass reading an undefined name is
what caught it.

```bash
python -m tools.atomic_edit spec.json --check   # verify, write nothing
python -m tools.atomic_edit spec.json           # apply
```

The spec is `{"path": [["old", "new"], ...]}`. Every `old` must match
exactly once in its file, and the tool verifies **every** file before it
writes **any** of them, so a bad pattern in the second file leaves the
first untouched. Each write goes to a sibling `.staged` file and is
`os.replace()`d in, so a file is never a join of old and new bytes.

Its limits, for the same reason this file states its own: it is atomic
per FILE, not across the spec — a refused replace on the third file
leaves the first two applied, and it prints which. And it cannot tell a
good edit from a bad one; that is still `core.syntax_verify`'s half.

## Why this exists

`docs/REMAINING_WORK_2026_10_03.txt` I-3, measured on 2026-10-03:

> `decision/decision_engine.py` was corrupted three times by concurrent
> writes during the 2026-10-03 session and repaired.

`indicators/numpy_engine.py` was hit in the same session. All four
corruptions could have shipped: these files are the decision path
itself, and a fragment spliced into a valid position does not raise —
it returns a confidently wrong number.

## Before you commit

```bash
python -m core.syntax_verify
```

299 decision-relevant sources, parses in under a second, needs no
network or credentials. Exit code 0 means clean; 1 means at least one
source will not parse.

The lock prevents interleaving. **This catches whatever got through** —
including a single mis-aimed edit, which no lock can prevent. Run both.

## What this does and does not do

Honest limits, because a convention whose limits are unstated gets
misapplied:

- **Advisory, not a mutex.** It coordinates agents that cooperate. An
  agent that never takes the lock is not stopped by it. That is why
  this file exists.
- **It serialises editing, not reading.** Deliberate — see above.
- **It cannot make a bad edit good.** That is `core.syntax_verify`'s
  half of the job.
- **It is separate from `core/engine_lock.py`.** That one is a
  machine-wide admission token for CPU and RAM: one backtest engine at a
  time, because two on a 4-core box is a 2× slowdown plus an OOM risk.
  This one is many editors, each holding a few files. Different
  resource, opposite granularity; folding them together would either
  serialise all editing or let two engines run at once.

## Stale locks

A crashed agent must not block the next one. A lock whose holder is
provably dead is taken over automatically, so **you do not need to
clean up after someone else**:

```bash
python -m core.source_lock status          # shows LIVE vs STALE
python -m core.source_lock verify --fix-stale
```

If a lock file is damaged rather than stale, the holder reads as
*unknown*, and unknown is treated as **alive**. The worst case is
waiting, never two agents editing at once. If you are certain a lock is
wedged and its owner is gone, `status` shows the pid and you can check
it is dead before clearing it.

## House rules that follow from this

- **One file, one agent.** If you need a file another agent holds, say
  so rather than editing around them.
- **Prefer a new file over a contested one.** Adding
  `execution/funding.py` collided with nobody; editing
  `decision_engine.py` collides with everyone.
- **Make the smallest change.** A focused edit is easier to merge with
  someone else's than a rewrite.
- **Never stage broadly.** `git add -A` in a shared tree stages other
  agents' half-finished work as if it were yours. Stage your own paths.
- **Do not commit or push unless asked.**
- **Re-read a file before editing it.** Another agent may have changed
  it since you last looked, and a `str_replace` against stale context
  is how a fragment lands in the wrong place.
