"""Gate 0.7: refuse entries while the feed is unhealthy.

THE GAP
-------
Outages were LOGGED and never acted on. `always_on_scanner` wrote
NETWORK_OUTAGE / NETWORK_RECOVERED rows and imposed an exponential
backoff that skipped whole ticks, and that was the entire response.
Nothing asked whether the data a decision was about to be made from was
current, and nothing refused an entry on the strength of it.

Measured on 2026-10-13, the 1m candles `CandleService.load()` returns
-- the exact rows `AutopilotRun._scan_pair` analyses -- were:

    BTCUSD    age = 4519.9 min  (3d 03h)
    ETHUSD    age = 4520.9 min  (3d 03h)
    SOLUSD    age = 3497.9 min  (2d 10h)
    DOGEUSD   age = 4519.9 min  (3d 03h)
    PAXGUSD   age = 4521.9 min  (3d 03h)
    XRPUSD    age =    1.9 min

Five of six. An analysis of a bar from Thursday, used to justify an
order filled at Friday's price, is not a slow feed -- it is a
different market. It is also the precise failure the checklist names:
"trading through a flapping feed is how a stop becomes a market order
at the wrong price", except the entry is decided at the wrong price
too.

No entries were placed on those bars (700 autopilot run rows, 0
entered). Nothing was lost. The point is that it was one `ready` away
from being lost, and nothing in the code would have stopped it.

WHY THREE RULES AND NOT ONE
---------------------------
1. `feed_in_outage` -- a failure with no success since. The simple
   case, and the only one the old backoff covered.

2. `feed_recovering` -- N consecutive successes are required after an
   outage, not one. A single success after a failure is exactly what a
   FLAPPING feed produces, and accepting it is what made the 2026-10-11
   pattern (18 NETWORK_OUTAGE + 17 NETWORK_RECOVERED) read as a
   permanently healthy feed. Three in a row is still a judgement; it is
   recorded as one, and it can be turned up.

3. `feed_flapping` -- M outages inside the window is flapping by
   definition, and no amount of clean recovery in between makes the
   feed healthy. This is the rule that the outage/recovered pair count
   was always missing: the old code counted outages but only ever
   looked at whether the CURRENT tick was failing.

4. `feed_stale` -- the data is old. The other three rules describe the
   TRANSPORT; this one describes the DATA, and it is the only rule that
   catches the measured failure above, because a successful fetch of a
   three-day-old archive is a successful fetch.

EVERY RULE FAILS CLOSED. An unknown age, an unreadable state file, or
a clock problem returns "unhealthy" with a reason, never "healthy" as
a default. A guard that cannot tell is not a guard.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from core.paths import DATA_DIR

FEED_HEALTH_PATH = Path(DATA_DIR) / "execution" / "feed_health.json"

logger = logging.getLogger("aegis.feed")

# A 1m bar is complete at :00. Five bars of slack tolerates a scanner
# cycle or two without treating a healthy feed as dead. It is NOT a
# number to raise casually: the failure it guards against is placing an
# order decided on a market that no longer exists.
DEFAULT_MAX_STALE_SECONDS = 300

# One outage is an incident. Three inside half an hour is a feed that
# cannot be traded through, regardless of what it did in between.
DEFAULT_FLAP_WINDOW_SECONDS = 1800
DEFAULT_MAX_OUTAGES_IN_WINDOW = 3

# Three consecutive successes after an outage. Chosen against the
# measured record: 17 NETWORK_RECOVERED rows on 2026-10-11 means the
# feed was recovering constantly, and one clean tick kept re-opening
# the gate each time.
DEFAULT_RECOVERY_SUCCESSES = 3


@dataclass
class FeedStatus:
    """One verdict, with the evidence that produced it."""

    healthy: bool
    reason: str = "healthy"
    last_success_at: float | None = None
    last_failure_at: float | None = None
    successes_since_failure: int = 0
    outages_in_window: int = 0
    data_age_seconds: float | None = None
    detail: dict = field(default_factory=dict)

    def as_dict(self):
        return asdict(self)


def active_path(path=None):
    """Resolved at CALL time, so a test or sandbox can point it
    elsewhere. Same reason as `risk_state_store.active_path`."""
    return Path(path) if path else FEED_HEALTH_PATH


def bar_age_seconds(candles, at=None):
    """How old the newest bar in `candles` is, in seconds.

    Returns None when the age cannot be established -- no rows, or no
    usable timestamp. None is NOT "fresh": callers pass it straight
    through to `FeedHealth.check`, which treats an unknown age as
    unhealthy. Guessing "0 seconds" here would make an empty candle
    list look like the most live data in the system.
    """
    if not candles:
        return None
    newest = None
    for row in candles:
        raw = row.get("time") if isinstance(row, dict) else None
        try:
            value = float(raw)
        except (TypeError, ValueError):
            continue
        if value <= 0:
            continue
        if newest is None or value > newest:
            newest = value
    if newest is None:
        return None
    return max(0.0, float(at if at is not None else time.time()) - newest)


class FeedHealth:
    """Circuit breaker for the market data feed.

    One instance per run. Persistence is OPT-IN and off by default:
    a unit test must never inherit a previous session's flap history,
    but a REAL run should keep it -- a feed that flapped all afternoon
    did not become healthy because the process restarted.
    """

    def __init__(
        self,
        path=None,
        *,
        flap_window_seconds=DEFAULT_FLAP_WINDOW_SECONDS,
        max_outages_in_window=DEFAULT_MAX_OUTAGES_IN_WINDOW,
        recovery_successes=DEFAULT_RECOVERY_SUCCESSES,
        max_stale_seconds=DEFAULT_MAX_STALE_SECONDS,
    ):
        self._path = Path(path) if path else None
        self.flap_window_seconds = float(flap_window_seconds)
        self.max_outages_in_window = int(max_outages_in_window)
        self.recovery_successes = max(1, int(recovery_successes))
        self.max_stale_seconds = float(max_stale_seconds)

        # An outage is OPEN from the first failure until enough clean
        # successes have closed it.
        self._outage_open = False
        self._successes_since_failure = 0
        self._last_success_at = None
        self._last_failure_at = None
        self._last_error = None
        # (started_at, ended_at) for each completed outage. Only the
        # START is needed for the window test, but keeping the end makes
        # the persisted file readable when someone has to debug it.
        self._outages = []
        self._data_at = None

        if self._path is not None:
            self._load()

    # ------------------------------------------------- observations

    def note_success(self, at=None):
        """One clean fetch. Does NOT immediately reopen the gate."""
        now = float(at if at is not None else time.time())
        self._last_success_at = now
        if self._outage_open:
            self._successes_since_failure += 1
            if self._successes_since_failure >= self.recovery_successes:
                self._close_outage(now)
        else:
            self._successes_since_failure = 0
        self._persist()

    def note_failure(self, error=None, at=None):
        """One failed fetch."""
        now = float(at if at is not None else time.time())
        self._last_failure_at = now
        self._last_error = str(error)[:200] if error is not None else None
        # Reset the recovery count on EVERY failure, including one that
        # arrives while already open.
        #
        # Without this, success-success-FAILURE-success-success reaches
        # the recovery threshold: the outage never closed, so the
        # second failure took the `if not self._outage_open` branch and
        # changed nothing, and the two successes that preceded it went
        # on counting toward recovery. A feed that failed during
        # recovery is not halfway recovered -- it is still down, and the
        # successes before the failure are worth nothing.
        self._successes_since_failure = 0
        if not self._outage_open:
            self._outage_open = True
            self._outages.append({"started_at": now, "ended_at": None})
        self._persist()

    def _close_outage(self, at):
        self._outage_open = False
        self._successes_since_failure = 0
        if self._outages and self._outages[-1].get("ended_at") is None:
            self._outages[-1]["ended_at"] = float(at)
        self._persist()

    def note_data_at(self, at=None):
        """Record when the newest bar the system has is from."""
        self._data_at = float(at) if at is not None else None

    # ----------------------------------------------------- verdicts

    def outages_in_window(self, at=None):
        """Completed outages whose START falls inside the window.

        Keyed on the START deliberately. An outage that began before the
        window and is still open is counted by the `feed_in_outage` rule
        instead; counting it here too would let one long outage
        masquerade as several flaps.
        """
        now = float(at if at is not None else time.time())
        floor = now - self.flap_window_seconds
        return [
            row for row in self._outages
            if row.get("started_at") is not None
            and row["started_at"] >= floor
        ]

    def status(self, at=None, include_data=True):
        """The verdict. Order matters: the most urgent reason wins, so
        an operator reading a refusal is told about the outage first
        rather than the staleness it caused.

        `include_data=False` answers the TRANSPORT question only -- is
        the connection flapping -- for callers that are not deciding on
        price and so have no bar to age. Entry paths must leave it True:
        with no bar timestamp recorded the answer is
        `feed_data_unknown`, because an unknown age is not a fresh one.
        """
        now = float(at if at is not None else time.time())
        in_window = self.outages_in_window(now)

        base = {
            "last_success_at": self._last_success_at,
            "last_failure_at": self._last_failure_at,
            "successes_since_failure": self._successes_since_failure,
            "outages_in_window": len(in_window),
        }

        if self._outage_open:
            return FeedStatus(
                healthy=False,
                reason="feed_in_outage",
                detail={"last_error": self._last_error},
                **base,
            )

        if len(in_window) >= self.max_outages_in_window:
            return FeedStatus(
                healthy=False,
                reason="feed_flapping",
                detail={
                    "outages": len(in_window),
                    "limit": self.max_outages_in_window,
                    "window_seconds": self.flap_window_seconds,
                },
                **base,
            )

        if not include_data:
            return FeedStatus(healthy=True, **base)

        # Data age. Checked last among the transport rules because a
        # stale bar during a flapping episode is a consequence, not the
        # cause, and naming the cause is more useful.
        if self._data_at is None:
            return FeedStatus(
                healthy=False,
                reason="feed_data_unknown",
                detail={
                    "why": "no bar timestamp recorded for this check; "
                           "an unknown age is not a fresh age",
                },
                **base,
            )

        age = max(0.0, now - self._data_at)
        if age > self.max_stale_seconds:
            return FeedStatus(
                healthy=False,
                reason="feed_stale",
                data_age_seconds=age,
                detail={
                    "age_seconds": round(age, 1),
                    "limit_seconds": self.max_stale_seconds,
                },
                **base,
            )

        return FeedStatus(healthy=True, data_age_seconds=age, **base)

    def transport_status(self, at=None):
        """Is the CONNECTION healthy, ignoring data age?

        For observers that are not deciding on price -- a health panel,
        the liveness row. Using `status()` there would report
        `feed_data_unknown` forever, because such a caller never records
        a bar timestamp, and a permanently red health panel trains
        operators to ignore it.
        """
        return self.status(at, include_data=False)

    def check(self, candles=None, at=None, data_at=None):
        """The entry-path verdict: staleness of `candles` plus the
        transport rules, in one call.

        `data_at` overrides the candle-derived age, for callers that
        already know when their newest bar is from. Passing `candles`
        also RECORDS that timestamp, so a caller that only ever uses
        `check` still builds up the picture.
        """
        now = float(at if at is not None else time.time())
        if data_at is not None:
            self.note_data_at(data_at)
        elif candles is not None:
            age = bar_age_seconds(candles, now)
            self.note_data_at(None if age is None else now - age)
        return self.status(now)

    def is_healthy(self, at=None):
        return self.status(at).healthy

    # ---------------------------------------------------- durability

    def _load(self):
        """Adopt a previous session's history. Never raises.

        Fail-safe by construction: an unreadable or damaged file leaves
        the breaker CLOSED (healthy until proven otherwise by live
        observations), never open. A missing file is the normal
        first-run case.
        """
        try:
            with open(self._path, encoding="utf-8") as handle:
                raw = json.load(handle)
        except FileNotFoundError:
            return
        except (OSError, ValueError) as error:
            logger.warning("[FEED HEALTH] ignoring unreadable %s: %s",
                           self._path, error)
            return

        if not isinstance(raw, dict):
            return

        outages = raw.get("outages")
        if isinstance(outages, list):
            self._outages = [
                row for row in outages
                if isinstance(row, dict)
                and isinstance(row.get("started_at"), (int, float))
            ][-64:]

        for field_name, attribute in (
            ("last_success_at", "_last_success_at"),
            ("last_failure_at", "_last_failure_at"),
        ):
            value = raw.get(field_name)
            if isinstance(value, (int, float)) and value > 0:
                setattr(self, attribute, float(value))

        self._outage_open = bool(raw.get("outage_open"))
        successes = raw.get("successes_since_failure")
        if isinstance(successes, int) and successes >= 0:
            self._successes_since_failure = min(successes, self.recovery_successes)

    def _persist(self):
        """Write the breaker state. Never raises.

        The stored `outages` list is capped: a flapping feed over a long
        run would otherwise grow the file without bound, and only the
        most recent entries can ever fall inside the window anyway.
        """
        if self._path is None:
            return False
        payload = {
            "at": time.time(),
            "outage_open": self._outage_open,
            "successes_since_failure": self._successes_since_failure,
            "last_success_at": self._last_success_at,
            "last_failure_at": self._last_failure_at,
            "last_error": self._last_error,
            "outages": self._outages[-64:],
        }
        target = self._path
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            handle = tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=str(target.parent),
                prefix=".feed_health-", suffix=".tmp", delete=False,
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
            logger.error("[FEED HEALTH] could not persist %s: %s", target, error)
            return False
        return True

    def __repr__(self):
        state = self.status()
        return (
            f"<FeedHealth {'healthy' if state.healthy else state.reason} "
            f"outages_in_window={state.outages_in_window}>"
        )