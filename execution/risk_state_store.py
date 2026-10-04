"""Survive a restart: the daily drawdown anchors must not reset with it.

THE DEFECT THIS EXISTS TO FIX
-----------------------------
`build_state_from_balance` anchors a fresh session at the CURRENT
balance:

    peak_equity=balance, daily_start_equity=balance, consecutive_losses=0

That is correct for a first boot and wrong for every boot after one. The
daily drawdown gate compares equity against `peak_equity`, so restarting
the process mid-session erased the day's high-water mark and re-based
the limit on whatever the balance happened to be at that moment. A
system 4.9% down against a 5% daily limit would, on restart, sit at 0%
drawdown and trade freely. The limit was only ever enforced between
restarts.

The loss streak had the same property and a quieter failure:
`consecutive_losses=0` on every boot.

WHY THE DAY BOUNDARY IS PART OF THE FORMAT, NOT A COMMENT
----------------------------------------------------------
`peak_equity` is the day's peak, not an all-time peak
(`check_daily_drawdown_limit` measures from it). So the anchors MUST
reset at the UTC day boundary -- carrying yesterday's peak into today
would manufacture a drawdown out of nothing and refuse every order
tomorrow morning. That is why the stored record carries the day it
belongs to and is discarded when that day no longer matches.

This is persistence for a RISK control, so every read is fail-safe and
no read can ever loosen a limit:

  - a missing file means "no history", which is the first-boot case;
  - a corrupt file means "no history" AND says so, rather than
    crashing a trading session or silently resuming on a guess;
  - a stored value that fails validation is ignored, per field;
  - a restored peak can only ever be HIGHER than the live balance,
    never lower, so a stale file cannot make a drawdown look smaller
    than it is.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from core.paths import DATA_DIR

RISK_STATE_PATH = Path(DATA_DIR) / "execution" / "risk_state.json"

logger = logging.getLogger("aegis.risk")


def active_path(path=None):
    """Resolve the file to use, resolved at CALL time.

    Same reason watchdog.evaluate resolves HEARTBEAT_PATH at call time:
    binding it as a default argument would make monkeypatching the module
    global silently do nothing, which is the obvious thing for a test or
    a sandboxed run to try.
    """
    return Path(path) if path else RISK_STATE_PATH


def _today_utc():
    return datetime.now(timezone.utc).strftime("%Y%m%d")


def _positive(value):
    """Return a finite positive float, or None.

    Per-field rather than whole-file: one bad key must not discard a
    good peak alongside it.
    """
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    if number <= 0:
        return None
    return number


def _non_negative_int(value):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None


def load(path=None):
    """Read the persisted anchors. Returns a dict, never raises.

    Keys are only present when they were valid on disk, so a caller can
    distinguish "not recorded" from "recorded as zero".
    """
    target = active_path(path)
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        # A corrupt file must not stop trading, but it must be visible:
        # silently starting fresh would re-open the very limit this
        # file exists to hold.
        logger.error(
            "[RISK STATE] unreadable at %s (%s); starting from the live "
            "balance, so the daily drawdown anchor is NOT restored",
            target, error,
        )
        return {}
    if not isinstance(raw, dict):
        logger.error("[RISK STATE] %s is not an object; ignoring", target)
        return {}

    day = raw.get("day")
    if not isinstance(day, str) or not day:
        return {}

    state = {"day": day}
    peak = _positive(raw.get("peak_equity"))
    if peak is not None:
        state["peak_equity"] = peak
    start = _positive(raw.get("daily_start_equity"))
    if start is not None:
        state["daily_start_equity"] = start
    losses = _non_negative_int(raw.get("consecutive_losses"))
    if losses is not None:
        state["consecutive_losses"] = losses
    return state


def save(peak_equity=None, daily_start_equity=None, consecutive_losses=None,
         path=None, day=None):
    """Persist the anchors. Returns True on success, never raises.

    Atomic: a half-written file would be read back as corrupt, which is
    the one outcome that loses the history silently.
    """
    payload = {
        "day": day or _today_utc(),
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "peak_equity": peak_equity,
        "daily_start_equity": daily_start_equity,
        "consecutive_losses": consecutive_losses,
    }
    target = active_path(path)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        handle = tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=str(target.parent),
            prefix=".risk_state-", suffix=".tmp", delete=False,
        )
        try:
            with handle:
                json.dump(payload, handle)
            os.replace(handle.name, target)
        except Exception:
            try:
                os.unlink(handle.name)
            except OSError:
                pass
            raise
    except (OSError, TypeError, ValueError) as error:
        logger.error("[RISK STATE] could not persist to %s: %s", target, error)
        return False
    return True


def restore(balance, path=None, today=None):
    """The anchors a fresh session should start from.

    Returns (peak_equity, daily_start_equity, consecutive_losses), each
    either the persisted value or the live balance / 0.

    The peak is only ever RAISED by a restored value. Yesterday's peak
    carried into today would manufacture a drawdown; a lower one would
    shrink a real one. Taking the maximum is the conservative choice in
    both directions.
    """
    today = today or _today_utc()
    state = load(path)

    if state and state.get("day") == today:
        peak = _positive(state.get("peak_equity"))
        start = _positive(state.get("daily_start_equity"))
        losses = _non_negative_int(state.get("consecutive_losses"))
        if peak is not None or start is not None or losses is not None:
            return (
                max(float(balance), peak) if peak is not None
                else float(balance),
                max(float(balance), start) if start is not None
                else float(balance),
                losses if losses is not None else 0,
            )
    # No state, or it belongs to an earlier UTC day: this is a new
    # session by definition.
    return float(balance), float(balance), 0


def record(provider, path=None):
    """Persist a provider's current anchors. Never raises."""
    return save(
        peak_equity=getattr(provider, "peak_equity", None),
        daily_start_equity=getattr(provider, "daily_start_equity", None),
        consecutive_losses=getattr(provider, "consecutive_losses", None),
        path=path,
    )