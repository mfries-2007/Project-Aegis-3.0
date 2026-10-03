# Frontend Health — Issues and Fixes

**Scope:** the desktop app (PySide6 terminal) and the packaged `.exe`.

**Owner:** this file is the standing register for frontend defects.

**Audited:** 2026-10-03 against the running app, `data/logs/aegis.log`,
`backtest_output/watchdog.log`, `AEGIS.spec`, `tools/build_exe.py`, and git.

**Status (2026-10-03):** #1, #2, #8, #9 are **fixed and verified** — see
"Fixes landed" below. #3, #4, #5, #10, #11 remain open. #6 and #7 are open but
#6 is now expected to resolve as a consequence of the #1 fix.

Every finding below is evidence-backed with the file and line it came from.
Where a cause is unconfirmed, it is marked as such rather than asserted.

---

## Summary

| # | Area | Problem | Severity | Status |
| --- | --- | --- | --- | --- |
| 1 | Responsiveness | Always-on scanner runs on the Qt main thread | **Critical** | **Fixed** |
| 2 | Responsiveness | Nightly learning chain runs on the Qt main thread | **Critical** | **Fixed** |
| 3 | Responsiveness | Terminal refresh runs at 2.87 s against a 3 s timer | High | Open |
| 4 | Responsiveness | Startup ingests the learning database before first paint | Medium | Open |
| 5 | Stability | No failure backoff — a network drop floods the log | High | Open |
| 6 | Stability | App is being relaunched by the watchdog 5x/day | **Critical** | Open (expect fixed by #1) |
| 7 | Stability | Candle persist fails with `Errno 22` | Medium | Open |
| 8 | .exe | Spec references a stylesheet that no longer exists — build fails | **Critical** | **Fixed** |
| 9 | .exe | Spec output name disagrees with the build script | **Critical** | **Fixed** |
| 10 | .exe | Deployed binary is 15 days stale | High | **Fixed** (rebuilt) |
| 11 | Repo | `_internal/` (937 files) and `AEGIS.exe` are committed to git | High | Open |

### Fixes landed (2026-10-03)

**#1 — scanner moved to a worker thread.** New `app/workers/scanner_worker.py`;
`app/application.py` now enqueues via `QMetaObject.invokeMethod(...,
QueuedConnection)` instead of calling `scan_once()` from a main-thread timer.
Verified by thread identity: the tick executes on a different thread id than
the Qt main thread, and repeated ticks emit without error.

Because `data/execution/app_heartbeat.json` is written by `autostart_service`
from the same main-thread timer, freeing the main thread also restores the
heartbeat cadence — this is the expected mechanism behind the #6 restarts.

**#2 — nightly learning moved to a daemon thread.**
`maybe_daily_maintenance()` keeps the cheap date gate and hands
`_run_nightly_pass()` to a daemon thread. The completion marker is written
only after the pass finishes, so a crashed pass is retried rather than marked
done.

**#8 / #9 / #10 — the build works again.** `datas=[]` (the theme is generated in
code by `ui/theme.py`), and both `EXE` and `COLLECT` are named `AEGIS`. The
stale `strategy.atrsqueeze` hidden import was removed — that module no longer
exists, and the squeeze strategies are `strategy.squeeze_breakout` and
`strategy.keltner_squeeze`.

Verified end to end: PyInstaller 6.22.3 built `dist/AEGIS/AEGIS.exe` with no
errors, and the binary boots and logs "AEGIS initialized successfully" with no
traceback. Note the build takes roughly 17 minutes on this machine, so it needs
the scheduler rather than a foreground shell.

---

## 1. The scanner runs on the Qt main thread — CRITICAL

**Where:** `app/application.py:138-141`

```python
_scanner_timer = QTimer(window)
_scanner_timer.setInterval(INTERVAL_SECONDS * 1000)   # 30 s
_scanner_timer.timeout.connect(lambda: scan_once())
```

A `QTimer` created on the main thread fires **on the main thread**. The code
documents this as intentional:

> "Runs on the Qt main thread — serialized with the GUI refresh, never
> overlapping it." — `app/services/always_on_scanner.py`

"Serialized with the GUI refresh" is the problem, not the goal. `scan_once()`
performs **blocking network I/O** through `AnalysisService`, and
`exchange/client.py` uses `timeout=10`. While the timer slot runs, Qt cannot
process paint, input, or resize events. Windows marks the window **"Not
Responding"** once the GUI thread is blocked ~5 s.

With a healthy network this is a periodic short stall. With a slow or dropping
connection it is a hard freeze of up to 10 s per request, and a tick makes
several requests (candles, then price).

A network backoff already exists (`return {"skipped": "network_backoff"}` at
`always_on_scanner.py:281`), which protects the fully-down case. It does **not**
protect the slow-but-not-down case, which is when users see the freeze.

### Fix

Move the scanner off the GUI thread, using the pattern `TerminalWorker` already
uses correctly:

```python
from PySide6.QtCore import QThread, QObject, Slot, Qt, QMetaObject

class ScannerWorker(QObject):
    ticked = Signal(object)

    @Slot()
    def tick(self):
        self.ticked.emit(scan_once())   # runs on the worker thread

_scanner_thread = QThread()
_scanner_worker = ScannerWorker()
_scanner_worker.moveToThread(_scanner_thread)
_scanner_thread.start()

_scanner_timer.timeout.connect(
    lambda: QMetaObject.invokeMethod(_scanner_worker, "tick", Qt.QueuedConnection)
)
```

The timer stays on the main thread (it only enqueues); the blocking work happens
on the worker thread. Note `scan_once()` mutates shared service state, so the
worker needs its own service instances or a lock —
`always_on_scanner.py` already has `_rebuild_services()` for this.

---

## 2. Nightly learning runs on the Qt main thread — CRITICAL

**Where:** `app/services/autostart_service.py:282` -> `maybe_daily_maintenance()`

```python
timer.timeout.connect(maybe_daily_maintenance)
```

`maybe_daily_maintenance()` calls `run_nightly_learning()`, which performs
`ingest_all()` + `stats()` + model training + evidence save + drift + decay +
both Bayesian reports. That is minutes of file and CPU work.

The GUI thread is blocked **solidly, once per day, for the whole run**. This is
the single longest freeze in the app and it is entirely avoidable.

`run_nightly_learning()` is also connected to `aboutToQuit`
(`app/application.py`), where blocking is harmless because the app is closing.
It already swallows exceptions internally, so a failure there will not kill the
app.

### Fix

Wrap the existing call in a daemon thread:

```python
def maybe_daily_maintenance():
    # unchanged gate logic; hand the work to a thread
    threading.Thread(target=_maintenance_pass, daemon=True).start()
```

Alternative, simpler: drop the timer connection entirely and let the
`aboutToQuit` hook handle it, as it did originally. The in-app pass exists only
for multi-day uptime.

---

## 3. Terminal refresh is at 2.87 s against a 3 s timer — HIGH

**Where:** `app/workers/terminal_worker.py`, `app/widgets/terminal/terminal.py`

The worker is **correctly** on a `QThread` with `Qt.QueuedConnection` — that
part is right. But its own docstring records the measured cost:

> "build() blocks on exchange round trips; measured 2.87 s against a 3 s timer,
> so the queue could never drain"

At 95.7% utilization the refresh pipeline has effectively no headroom. Any
slower exchange response, GC pause, or competing process (a backtest leg) pushes
it past the timer, and the GUI thread then receives a continuous stream of state
objects to render.

An overlap guard already exists (`self._refreshing` drops ticks), which prevents
unbounded backlog. But the practical effect is that the terminal runs
permanently saturated, leaving nothing for the UI.

### Fix

- Raise the terminal timer from 3000 ms to ~5000 ms, so headroom comes from the
  guard rather than from saturation.
- Cache the candle/price fetch inside `TerminalStateService.build()` behind a
  TTL, so a refresh inside the TTL reuses the last fetch instead of making a
  network round trip. This is the biggest single win and helps the `.exe` too,
  where I/O is slower.

---

## 4. Startup blocks before the window appears — MEDIUM

**Where:** `core/launcher.py:39` — `self._ingest_learning_records()`

`main()` calls `Launcher().initialize()` **before** `run()`. That synchronously
ingests closed trades into the learning database, so first paint is delayed by a
full database pass on every launch.

### Fix

Defer the ingest to a `QTimer.singleShot(0, ...)` after the window is shown, or
push it onto the scanner worker thread. Startup should be: window up in under a
second, then background work.

---

## 5. No failure backoff — a network drop floods the log — HIGH

**Evidence:** `data/logs/aegis.log`, 2026-10-03 10:26:37

```
refresh failure 1: HTTPSConnectionPool(host='api.india.delta.exchange' ...):
NameResolutionError ... getaddrinfo failed
```

The same error is written dozens of times per second, once per failed request,
and the log has grown past 1 MB. Every failure is a **full HTTPS attempt** —
there is no circuit breaker, so a dead network means a tight retry loop that
burns CPU and floods disk.

The worker already re-emits the last good state on failure, so the UI does not
freeze — this is a cost and noise problem, not a hang.

### Fix

Add a circuit breaker in the refresh path: after N consecutive transport
failures, stop attempting for a cooldown window and serve the last good state
with a "stale" marker. Probe once at the end of the cooldown to decide whether
to resume. The terminal should also rate-limit its own log writes to one summary
line per outage rather than one per tick.

---

## 6. The app is being relaunched 5x/day — CRITICAL

**Evidence:** `backtest_output/watchdog.log`, 2026-10-03

```
10:30:08 relaunched (heartbeat stale)
10:35:10 relaunched (heartbeat stale)
12:25:04 relaunched (heartbeat stale)
13:35:11 relaunched (heartbeat stale)
13:40:04 relaunched (heartbeat stale)
```

Matching startup lines in `aegis.log` ("AEGIS initialized successfully") confirm
each relaunch actually happened.

The app is **dying and being restarted**, not merely running badly. Two
restarts five minutes apart (10:30, 10:35) suggest a crash shortly after
startup rather than a random fault.

**This is the highest-priority item.** Every other responsiveness fix is
provisional until the app stays up — polishing a process that restarts five
times a day addresses the symptom, not the fault.

Note the interaction with issue #1: the watchdog declares the heartbeat stale
after 10 minutes, but `write_heartbeat` is driven by the **same 30 s main-thread
timer** whose slot `scan_once()` blocks. A GUI thread blocked for a long scan
tick can miss heartbeats and get itself relaunched — so a responsiveness bug
can directly cause a restart.

### Fix

- Root-cause first: capture the crash. The app writes `data/logs/aegis.log` and
  `data/notifications.log`; a crash marker written on abnormal exit (or the
  watchdog capturing the exit code) is needed to distinguish a crash from a
  hang-kill.
- Drive `write_heartbeat` from a **dedicated lightweight thread** rather than
  sharing the main-thread timer, so a blocked UI cannot produce a stale
  heartbeat.
- Make the watchdog require N consecutive stale reads before relaunching, and
  escalate the stale threshold.

---

## 7. Candle persist fails with `Errno 22` — MEDIUM

**Evidence:** `data/logs/aegis.log`, 2026-10-03 10:32:45

```
candle persist failed (SOLUSD 1m): [Errno 22] Invalid argument:
'E:\Project-Aegis 3.0 - Copy\data\candles\SOLUSD\1m.json'
```

**Cause not confirmed.** The directory `data/candles/SOLUSD/` *does* exist, so
this is not a simple missing-directory error. A plausible cause is a file lock —
the same file being written concurrently, which Windows surfaces as `Errno 22`
on some operations — but this has not been verified.

### Fix

Confirm the cause before changing anything: reproduce the write with the
candle-persist call isolated, and check whether a second writer (the scanner vs
the terminal) is touching the same path. The persist path should also write to a
temp file and atomically replace, which removes the class of problem regardless
of the specific trigger.

---

## 8. The .exe build fails outright — CRITICAL

**Evidence:** `AEGIS.spec` `datas` vs the working tree

```python
datas=[
    # The Qt stylesheet is read at runtime from app/themes/.
    ("app/themes/dark.qss", "app/themes"),
],
```

**`app/themes/dark.qss` does not exist.** The theme is now generated in code —
`ui/theme.py` builds the stylesheet from a token dict via `theme().qss()` and
applies it with `app.setStyleSheet(...)`. The stylesheet file survived only
inside the stale `_internal/` copy from the Sep 18 build.

PyInstaller fails on a `datas` entry whose source file is missing, so **the
build cannot complete** in its current state. This is the direct cause of "the
.exe is not properly working": it is not a runtime fault, it is a build that
cannot run and has not been rebuilt since Sep 18.

### Fix

Remove the stale entry:

```python
datas=[],   # theme is generated in code by ui/theme.py
```

---

## 9. Spec output name disagrees with the build script — CRITICAL

**Evidence:** `AEGIS.spec` vs `tools/build_exe.py:24-27`

| | Value |
| --- | --- |
| `EXE(... name=...)` in spec | `Project AEGIS` |
| `COLLECT(... name=...)` in spec | `Project Aegis` |
| `APP_DIR = DIST / "AEGIS"` in build script | `AEGIS` |
| `EXE = APP_DIR / "AEGIS.exe"` | `AEGIS/AEGIS.exe` |

PyInstaller would emit `dist/Project Aegis/Project AEGIS.exe`; the build script
then looks for `dist/AEGIS/AEGIS.exe` and does not find it. The deploy step fails
even once #8 is fixed.

The folder name is also inconsistent with itself (`Project Aegis` vs
`Project AEGIS`), and contains spaces, which complicates every path that has to
address it.

### Fix

Name both consistently:

```python
exe  = EXE(..., name="AEGIS", ...)
coll = COLLECT(..., name="AEGIS")
```

---

## 10. The deployed binary is 15 days stale — HIGH

**Evidence:** `dist/AEGIS/AEGIS.exe` and the root `AEGIS.exe`, both dated
**Sep 18**, against source changes through Oct 3.

The binary predates the None-safety fixes (`adaptive_stop.py`,
`market_risk.py`) and every strategy, roster and speed change since. Anything
observed about the packaged app's behaviour is **not** evidence about the current
source.

### Fix

After #8 and #9, rebuild with `python tools/build_exe.py` and re-verify. Treat
every future "the exe behaves differently from dev" report as suspect until the
binary is regenerated.

---

## 11. Build output is committed to git — HIGH

**Evidence:** `git ls-tree -r HEAD`

- **937 files under `_internal/`** are tracked — the entire frozen PyInstaller
  runtime (Qt binaries, `VCRUNTIME140.dll`, the `api-ms-win-core-*` shim set).
- `AEGIS.exe` is tracked too.
- `_internal/` is **186 MB** on disk; the git pack is **116 MB**.

`.gitignore` covers `build/` and `dist/` but **not** the root deploy target —
and the root is exactly where `tools/build_exe.py` copies `AEGIS.exe` and
`_internal/`. That is how a build artifact came to be committed.

Consequences: permanent binary-merge conflicts, slow `git status`, and a
cloning or fresh checkout that silently includes a stale frozen app.

### Fix

1. Add to `.gitignore`:
   ```
   /AEGIS.exe
   /_internal/
   ```
2. Untrack without deleting from disk:
   ```
   git rm -r --cached _internal AEGIS.exe
   ```
3. **Decision required:** these blobs are already in history. `git rm --cached`
   stops them being tracked going forward but leaves ~186 MB in the pack. Purging
   them needs a history rewrite (`git filter-repo` or BFG), which rewrites SHAs
   for every commit. That is a destructive, irreversible operation affecting
   every existing clone and commit id — **not something to do without explicit
   approval.**

---

## Recommended order of work

| Order | Item | Why first |
| --- | --- | --- |
| 1 | #6 watchdog restart loop | An app that restarts 5x/day makes every other fix provisional. Also likely *caused by* #1. |
| 2 | #8, #9 spec repair | Two-line changes; without them there is no buildable `.exe` to test. |
| 3 | #1 scanner off main thread | Largest responsiveness win; also removes a probable cause of #6. |
| 4 | #2 nightly learning off main thread | Removes the longest single freeze. |
| 5 | #10 rebuild the exe | Depends on #8 and #9. |
| 6 | #3, #4, #5 | Meaningful but secondary; do them once the app is stable. |
| 7 | #11 untrack, then decide on history | Independent of everything else. |
