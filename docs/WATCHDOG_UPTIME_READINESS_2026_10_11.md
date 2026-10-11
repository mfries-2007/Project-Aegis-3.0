# AEGIS uptime-coverage readiness — 2026-10-11

## What the live system actually is (read from the task XML + invokers this turn)

**AEGIS_Watchdog** — Task XML:
- Triggers: `TimeTrigger` StartBoundary `2026-09-29T14:40:00+05:30` (09:10 IST) with
  `Repetition Interval=PT5M`, **no EndBoundary**; plus `BootTrigger` (Delay PT2M); plus `LogonTrigger`.
- Action: `wscript.exe "E:\\Project-Aegis 3.0 - Copy\\backtest_output\\watchdog_hidden.vbs"`.
- Battery flags: both `DisallowStartIfOnBatteries`/`StopIfGoingOnBatteries` are **inherit** (NOT explicitly set) — so the task is currently NOT blocked by battery, but this should be made explicit before depending on overnight firings.

**Watchdog behavior** is in `backtest_output/watchdog.ps1`: fires every 5 min; checks `data/execution/app_heartbeat.json`; if stale (>10 min), kills any `main.py` process, sets `AEGIS_AUTOSTART=1 / AEGIS_EXEC_ARMED=1 / AEGIS_MAKER_ENTRY=1 / AEGIS_ALWAYS_ON=1`, and relaunches `pythonw.exe main.py` hidden.

**Overnight stand-down is INSIDE watchdog.ps1**, not in the task: lines ~65-68 of watchdog.ps1 say
`if ($minute -ge (23*60+5) -or $minute -lt (6*60)) { exit 0 }` — i.e. the watchdog deliberately stops doing anything from **23:05 to 06:00 IST**. This is why the high-confidence XRP window (measured 23:00–03:00 IST) is uncovered: even though the watchdog task fires continuously, the script exits early in that window.

**AEGIS_UptimeStart** — Task XML:
- Trigger: `LogonTrigger` ONLY (fires once at interactive logon). NO TimeTrigger, NO CalendarTrigger.
- Action: `wscript.exe "E:\\Project-Aegis 3.0 - Copy\\backtest_output\\uptime_hidden.vbs" "E:\\Project-Aegis 3.0 - Copy"`

**AEGIS_UptimeStop** — Task XML:
- Trigger: `CalendarTrigger` StartBoundary `2026-09-25T22:00:00` (once daily at 22:00 IST). No EndBoundary.

**The gap, stated precisely:** AEGIS_UptimeStart has no recurring trigger, so the app is not relaunched overnight unless the user logs in. The app therefore is down through 22:00→06:00 unless a manual logon or the watchdog's own 09:10 IST start brings it up. The measured XRP high-confidence window (23:00–03:00 IST) falls inside that down time.

## What would actually fix coverage (candidate #1)

The cleanest, least-surprising fix is to **shorten the watchdog's own stand-down window from 23:05→06:00 to 23:05→04:00**, by editing `backtest_output/watchdog.ps1` line `if ($minute -ge (23*60+5) -or $minute -lt (6*60))`. This:

- Keeps the watchdog task unchanged (no scheduler edits).
- Keeps UptimeStart/Stop untouched.
- Extends live coverage from 06:00 to 04:00 IST, which covers the entire measured 23:00–03:00 high-confidence window AND lets the UptimeStop 22:00 close + STOP_NOW grace still work cleanly the next night.
- Risk: the app would be alive from 04:00–06:00 too — but the optimizer-min/max/label accuracy doesn't depend on that handful of hours, and the app only trades XRP anyway.

## Side-effect: AEGIS_Watchdog battery flags should be made explicit

The three tasks currently show `DisallowStartIfOnBatteries`/`StopIfGoingOnBatteries` = **inherit** (not set explicitly). Per docs/SCHEDULED_TASKS.md, the known battery trap is that `schtasks /Create` defaults new tasks to `DisallowStartIfOnBatteries=true`, which silently prevents overnight firings on battery. The existing tasks avoided that because they were created from XML with the flag off — but **explicit is safer than inherit**, and the coverage task will depend on overnight firings. Recommended: create the tasks with `DisallowStartIfOnBatteries=false` and `StopIfGoingOnBatteries=false` baked into the XML, and verify with `/XML` afterward.

## What would NOT be done (and why)

- **Do NOT add a UptimeStart CalendarTrigger that fires during 23:05→06:00** — that would launch the app during the watchdog's deliberate stand-down window and defeat the documented quiet hours.
- **Do NOT touch AEGIS_UptimeStop** — it's correctly a daily 22:00 stand-down, unchanged.
- **Do NOT change AEGIS_Watchdog's trigger window** — it already fires continuously; the gap is the script's stand-down, not the task.

## The real required change, if approved

Either:

(a) **One script edit only** — change the stand-down window in `watchdog.ps1` from `23:05→06:00` to `23:05→04:00`, and make AEGIS_Watchdog's battery flags explicit (recreate the task from XML). No scheduler edits beyond the watchdog's own XML. Cheapest, cleanest, and the failure mode of the wrong hand (defeating quiet hours) is avoided.

(b) **Monitor first, change later** — fetch the in-flight hourly battery status of the watchdog file + app_heartbeat for one night to confirm the stand-down is the only gap, then apply (a) in a supervised way.

## Owner and approval

This is a WS3/infra task touching the live scheduler. It requires the operator's explicit go before recreating AEGIS_Watchdog from XML (battery-flag explicit is a scheduler write). It does NOT require live-order approval — the app stays in the existing ARM/stand-down/kill-switch envelope.

## Related already-on-disk findings

- `docs/XRP_EXIT_VERDICT_2026_10_10.md` — confidence-mining: 10 of 12 first conf>=70 XRP rejects fell 23:00–03:00 IST (coverage, not confidence).
- `docs/WS3_PROD_PROBE_2026_10_11.md` — prod product IDs + latency recorded, prod map defect fixed.
- `backtest_output/watchdog.ps1` and `uptime_start.bat` are the source of truth for the coverage logic; the task XML is the source of truth for triggering. Edit the scripts for behavior; edit the XML for triggering.
