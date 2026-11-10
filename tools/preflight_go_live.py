"""Go-live preflight alias — the one command review day runs.

Deliberately a THIN alias: `tools/golive_day_runbook.py` owns the four
ordered steps (three keys, live-key allowlist, book-flat, kill-switch
readiness) and every byte of their logic. This module exists so the
Go/No-Go pack and the operator's muscle memory have ONE stable name to
type that cannot drift from the real runbook — review day runs

    python -X utf8 -m tools.preflight_go_live

and gets the same output, receipt
(data/execution/golive_runbook_receipt.json) and exit codes as
`python -X utf8 -m tools.golive_day_runbook`: 0 = every step PASS (arm
the app), 1 = a step FAILED (do not arm), 2 = venue unreachable (NOT a
pass; nothing was verified).

Referenced by docs/OPERATOR_PACK_2026_10_15.md §J (go-live-day
mechanics). Keep this file thin: adding checks here instead of in the
runbook is how the two would start disagreeing.
"""

import sys

from tools.golive_day_runbook import main

if __name__ == "__main__":
    sys.exit(main())
