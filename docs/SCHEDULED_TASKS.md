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

Both are ONCE-tasks created on demand — they don't recur and can be
deleted afterwards: `schtasks /Delete /TN <name> /F`.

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
