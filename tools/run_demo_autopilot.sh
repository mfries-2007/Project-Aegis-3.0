#!/bin/bash
# Demo autopilot launcher.
#
# Arms the execution layer for THIS PROCESS ONLY and runs the autopilot
# across all six symbols in demo mode. Virtual funds -- the account
# holds $107.06 of testnet money and live trading is refused at config
# level regardless (execution/config.py: LIVE_ALLOWED = False, verified).
#
# AEGIS_EXEC_ARMED is exported here rather than written into .env so the
# arming is scoped to the process that asked for it: nothing else on
# this machine inherits it, and it dies with this script.
#
# Caps are set to the conservative defaults. The kill switch still
# overrides everything, and the run halts itself on the consecutive-loss
# or daily-drawdown limit rather than needing an operator watching.
set -u
cd "E:/Project-Aegis 3.0 - Copy" || exit 1

export AEGIS_EXEC_ARMED=1
export AEGIS_EXEC_ENV=testnet
export AEGIS_ASSUMED_BALANCE=107.06

# UNBUFFERED. Without this the process writes nothing to a redirected
# log for its whole first cycle, so an unattended run looks dead --
# and "looks dead" is exactly the failure mode the preflight exists to
# prevent. Verified: with buffering the log stayed at 0 bytes through a
# 260s run.
export PYTHONUNBUFFERED=1

exec .venv/Scripts/python.exe -X utf8 -m tools.demo_autopilot \
    --mode demo \
    --symbols BTCUSD,ETHUSD,SOLUSD,DOGEUSD,XRPUSD,PAXGUSD \
    --interval 60 \
    --max-trades 20 \
    --max-consecutive-losses 3 \
    --daily-drawdown-limit 0.10 \
    --i-have-checked-the-roster