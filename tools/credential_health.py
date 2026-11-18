"""Is the venue credential working, and for how long has it not been?

    python -X utf8 -m tools.credential_health

Per credential key it prints the four facts that have an answer:

    presence              is DELTA_API_KEY / DELTA_API_SECRET set?
    last signed OK        when a signed call was last accepted
    consecutive failures  how many auth refusals since that success
    log_once state        what core/log_once.py holds for the signed path

NO EXPIRY OR REFRESH ROWS, ON PURPOSE. Delta API keys are static: they are
read from .env once and never issued, expired, rotated or refreshed inside
the process. An expiry row would be structurally empty and would imply a
rotation task that does not exist, so it is not printed. If a venue with
real token lifetimes is ever added, that is a new row in
`core.credential_health.CREDENTIALS` plus whatever it actually records --
not an empty column here.

The numbers come from data/logs/credential_health.json, which
`exchange.client` writes on the signed-call path. They are a file rather
than in-memory state because this report is its own process: log_once's
state is per process, so reading it directly here would always answer
"nothing has happened" no matter what the app was doing.

Read-only. It makes no exchange call and needs no credentials to run --
which is the point: it has to work when they are missing.
"""

from __future__ import annotations

import time

# Import for the .env side effect: load_dotenv(override=False) puts the
# operator's keys into os.environ, so presence here answers "what would a
# client sign with", not "what is exported in this shell".
import config.settings  # noqa: F401
from core import credential_health


def _duration(seconds):
    if seconds is None:
        return "never"
    seconds = int(max(0, seconds))
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m {seconds % 60:02d}s"
    if seconds < 86400:
        return f"{seconds // 3600}h {(seconds % 3600) // 60:02d}m"
    return f"{seconds // 86400}d {(seconds % 86400) // 3600:02d}h"


def _stamp(timestamp, now):
    """Local time plus age, or the honest "never recorded"."""
    if timestamp is None:
        return "never recorded"
    return "%s  (%s ago)" % (
        time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(timestamp)),
        _duration(now - timestamp),
    )


def build(now=None, environ=None):
    """One dict per tracked credential, ready to print or assert on."""
    now = time.time() if now is None else now
    recorded = credential_health.read()
    rows = []
    for name, spec in credential_health.CREDENTIALS.items():
        record = recorded.get(name) or {}
        rows.append({
            "name": name,
            "key_env": spec["key_env"],
            "secret_env": spec["secret_env"],
            "log_once_key": spec["log_once_key"],
            "presence": credential_health.presence(name, environ=environ),
            "last_success_ts": record.get("last_success_ts"),
            "last_error": record.get("last_error"),
            "consecutive_failures": int(record.get("consecutive_failures") or 0),
            "log_once_state": record.get("log_once_state"),
            "now": now,
        })
    return rows


def _present(flag):
    return "SET" if flag else "MISSING"


def report(rows=None, out=print):
    """Print the slice. `rows` is what `build()` returned (tests use it)."""
    rows = build() if rows is None else rows
    out("CREDENTIAL HEALTH")
    out("  Delta keys are static: no expiry and no refresh, so neither is shown.")
    for row in rows:
        now = row["now"]
        out("")
        out("  %s" % row["name"])
        out("    key        %-18s %s"
            % (row["key_env"], _present(row["presence"]["key_present"])))
        out("    secret     %-18s %s"
            % (row["secret_env"], _present(row["presence"]["secret_present"])))
        out("    last OK    %s" % _stamp(row["last_success_ts"], now))

        failures = row["consecutive_failures"]
        out("    failures   %d in a row" % failures)
        if failures:
            out("    last error %s" % (row["last_error"] or "?"))

        state = row["log_once_state"]
        if state is None:
            # Nothing has recorded a state yet; that is not the same claim
            # as "the signed path is fine".
            shown = "no state recorded yet"
        elif state == "ok":
            shown = "ok"
        else:
            shown = "failing (the message above was the last state)"
        out("    log_once   %s -> %s" % (row["log_once_key"], shown))

        if not row["presence"]["complete"]:
            out("")
            out("    VERDICT: a key half is not set -- every signed call is")
            out("             refused before a request is built, so the last")
            out("             OK above (if any) predates that.")
    out("")
    out("  A signed call accepted in another process updates this file; this")
    out("  report never calls the exchange, which is why it still runs when")
    out("  the credentials do not.")
    return 0


def main(argv=None):
    return report()


if __name__ == "__main__":
    raise SystemExit(main())
