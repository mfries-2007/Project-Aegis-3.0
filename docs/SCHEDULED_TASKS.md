# AEGIS Scheduled Tasks Runbook

## The protocol (Buffy's commitment)

Any time-consuming job (backtests, bulk ingests, model training sweeps,
backfills longer than ~5 minutes) is run as a **Windows scheduled task**,
never inside an editor session — session restarts have killed runs twice.

**Before creating any task, Buffy announces first**, in this exact shape:

> Scheduling: `<task name>` — runs `<what>` — takes about `<duration>` —
> **keep the laptop ON and PLUGGED IN until `<HH:MM>`** — after that you
> can sleep/shutdown freely.

Nothing long runs without that notice, so there are no surprises and no
wasted nights.

## Tasks that exist now

| Task name | What it runs | Duration | How to check / stop |
|---|---|---|---|
| `AEGIS_BacktestRound` | 4-launcher backtest round, sequential (ETH swing → BTC scalp → BTC swing → ETH scalp) | **~1 h total (~11–12 min each; full data-path vectorization 2026-09-23: precomputed 5m/15m aggregates threaded into geometry, numpy ATR kernel — measured 7.6 ms/candle)** | `tools\check_round.bat` · stop: `schtasks /End /TN AEGIS_BacktestRound` |
| `AEGIS_RoundSummary` | dumps round evidence to `backtest_output\round_summary.txt` | seconds | runs 01:45 after a round; one-shot |
| `AEGIS_XRPSweep` | nightly XRP evidence: both XRP legs through their real launchers under the engine lock, each compared against the previous sweep AND the binary baseline, dated report to `data/backtests/xrp_sweep/` + one log line per leg to `backtest_output\xrp_sweep_log.txt` | **~16 min (2 x ~8 min on XRP's 43k-candle archive)** | log: `backtest_output\xrp_sweep_run.log` · report-only (no engine): `python -X utf8 -m tools.xrp_nightly_sweep --report-only` · stop: `schtasks /End /TN AEGIS_XRPSweep` |
| `AEGIS_UptimeStart` | launches AEGIS daily with `AEGIS_AUTOSTART=1` + `AEGIS_EXEC_ARMED=1` + `AEGIS_MAKER_ENTRY=1` in its env; the app arms and enables demo automation through the sanctioned services (`app/services/autostart_service.py`) | seconds (app then runs ~14 h) | `schtasks /Run /TN AEGIS_UptimeStart` (manual test) · disable: `schtasks /Change /TN AEGIS_UptimeStart /DISABLE` |
| `AEGIS_UptimeStop` | touches `data\execution\STOP_NOW`; the running app polls it every 30 s and closes GRACEFULLY — which fires the nightly-learning shutdown pass | seconds | `schtasks /Run /TN AEGIS_UptimeStop` · the app consumes the file on next start too |
| `AEGIS_ForwardAccrual` | **forward evidence channel** for ETH + DOGE (`backtest_output\forward_accrual.bat` → `tools.forward_accrual --cell eth` then `--cell doge`, then `--cell doge_rsi`): each pass replays that cell's FROZEN config over only its LOCKED forward window (candles before the boundary are never loaded) and upserts closed outcomes into `data/reports/forward_<cell>_trades.jsonl`. Idempotent — a skipped hour costs no evidence, only freshness of the feed check. **Created 2026-10-26 with the operator's approval (hourly at :25, right after the candle backfill)** | **seconds–~1 min per cell** (grows as the window grows); exit 3 = clean skip while another engine holds the machine lock | log: `backtest_output\forward_accrual.log` · status: `data/reports/forward_<cell>_state.json` · run now: `schtasks /Run /TN AEGIS_ForwardAccrual` · remove: `schtasks /Delete /TN AEGIS_ForwardAccrual /F` |
| `AEGIS_Watchdog` | keepalive (backtest_output\watchdog.ps1 via hidden watchdog_hidden.vbs — **no console windows**): ONE single-shot check per 5-min task firing; relaunches the app (after killing a hung instance) when `data\execution\app_heartbeat.json` is >10 min stale, with the AUTOSTART + ARMED + MAKER + ALWAYS_ON env set. Runs 06:00-22:00; nothing loops in the background, so firings cannot pile up | continuous 06:00-22:00 | log: `backtest_output\watchdog.log` · stop: `schtasks /End /TN AEGIS_Watchdog` |

`AEGIS_BacktestRound` is DAILY (repaired 2026-09-25); the uptime pair
is DAILY 08:00→22:00 (≈14 h window, the accrual plan's 12 h/day
target); `AEGIS_XRPSweep` is DAILY 02:00; `AEGIS_ForwardAccrual` is
**HOURLY at :25**. All are deletable with `schtasks /Delete /TN
<name> /F`.

**Task-creation gotcha found 2026-10-26 (cost one dead first
attempt):** `schtasks /Create /TR "E:\Project-Aegis 3.0 - Copy\...\x.bat"`
stores the path **split at the first space** — EXEC `E:\Project-Aegis`,
ARGS `3.0 - Copy\...` — and the task then fails instantly with
LastResult `0x80070002` (file not found) while reporting SUCCESS at
creation. Create path-with-space tasks through
`New-ScheduledTaskAction -Execute <path> -WorkingDirectory <root>` +
`Register-ScheduledTask` instead, then verify EXEC/WD came back
intact before trusting the schedule. Battery flags set in the same
call (`-AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
-WakeToRun -StartWhenAvailable`); verified BattOK=True.

**HOLD (2026-10-10 late, operator order "XRP-only"):**
`AEGIS_BacktestRound` is **disabled** — the nightly BTC/ETH 4-leg round
burns ~1 h of CPU on instruments the account cannot trade (sub-$5
balance, XRP-only focus) and contends with the XRP sweep + autopilot
for the engine lock. `AEGIS_XRPSweep` (02:00, both XRP legs vs the
binary baseline) is the ONLY nightly backtest while the hold lasts.
Re-enable with `schtasks /Change /TN AEGIS_BacktestRound /ENABLE` (the
battery-safe XML flags survive the disable; verified `<Enabled>false`
and Next Run N/A at disable time).

**Battery trap (found 2026-10-10, costs a silent night):**
`schtasks /Create ... /TR ...` defaults the new task to
`DisallowStartIfOnBatteries=true`. On a laptop running on battery the
task then reports `Ready`/`Queued`, sets a `Last Run Time`, returns
`Last Result: 0` — and **never starts the program**. The first XRP
tuned-leg task queued exactly this way while the existing round task,
created earlier with the flag off, ran fine. Create tasks from XML
(`backtest_output/xrp_sweep_task16.xml` and
`xrp_tuned_swing_task16.xml` are the templates: UTF-16LE with BOM) with
`DisallowStartIfOnBatteries=false` and `StopIfGoingOnBatteries=false`,
and verify with `schtasks /Query /TN <name> /XML | grep Batteries`
before trusting a schedule.

**Keepalive layer (2026-09-25 evening, the operator's "run whenever
the laptop is on"):** the watchdog task re-runs every 5 minutes
between 06:00 and 22:00 and relaunches a dead app within minutes of a
crash. The app writes `data/execution/app_heartbeat.json` (pid +
timestamp) every 60 s. With `AEGIS_ALWAYS_ON=1` (set by the watchdog
and uptime_start.bat), a launch also enters PAPER execution mode with
paper automation on — via the sanctioned services only; the kill
switch still overrides everything. An in-app daily maintenance pass
(01:45 local, once per day) runs the nightly-learning chain when the
app runs past midnight, so evidence stays fresh without relying on a
shutdown. ONLOGON registration needs admin rights (denied 2026-09-25);
the DAILY+repeat pattern achieves the same window without elevation —
revisit if the operator wants true logon starts.

**2026-09-25 repair:** `AEGIS_BacktestRound` was still One-Time-Only
(Next Run: N/A) after the Sep 24 round — the nightly rounds would have
silently stopped. Recreated DAILY at 19:55 with the same action
(`run_round.bat`), verified Next Run = same day 19:55. The summary
task (`AEGIS_RoundSummary`, 01:45) is a separate once-task: recreate it
after each round or fold it into `run_round.sh` to end this chore.

## Rules for the laptop

- **ON** = no sleep/shutdown while a task's ETA window is open.
  Sleep pauses the run (it resumes on wake, ETA slides); shutdown
  kills it mid-run.
- After the announced ETA, everything can sleep normally.
- If a run dies anyway: the round log (`backtest_output\round_log.txt`)
  shows exactly which launcher failed and its output file has the
  traceback; relaunch is `schtasks /Run /TN AEGIS_BacktestRound` after
  fixing the cause — never launch launchers by hand in parallel.

## What does NOT need scheduling

- Nightly learning: already fires automatically when the app closes.
- Step A testnet rehearsal: minutes, runs interactively.
- Panel refreshes / ingest: seconds, on demand.
