"""Scalper offer part 4b: fix the exit-leg vocabulary collision."""
import ast
import io
import os

PATH = "decision/risk/fee_wall.py"

OLD_IMPORT = """from config.instruments import (
    LEG_EXIT,
    fee_rate,
    leg_fee_rate,
    scalper_offer_active,
)"""

NEW_IMPORT = """from config.instruments import (
    LEG_EXIT,
    fee_rate,
    scalper_offer_active,
)"""

OLD_BODY = """    \"\"\"The closing leg's rate under a resolved exit-leg schedule.\"\"\"
    return leg_fee_rate(symbol, resolve_exit_leg(exit_leg))"""

NEW_BODY = """    \"\"\"The closing leg's rate under a resolved exit-leg schedule.

    ``resolve_exit_leg`` speaks in FILL types (taker/maker/free);
    ``fee_rate`` wants one of those as ``order_type`` plus the
    round-trip side as ``leg``. Keeping those two axes separate is the
    whole reason a free exit is still modelled as a taker exit that
    happens to be billed nothing.
    \"\"\"
    resolved = resolve_exit_leg(exit_leg)
    if resolved == EXIT_FREE:
        return 0.0
    return fee_rate(symbol, resolved, leg=LEG_EXIT)"""

handle = io.open(PATH, encoding="utf-8")
src = handle.read()
handle.close()

for i, (old, new) in enumerate(
    [(OLD_IMPORT, NEW_IMPORT), (OLD_BODY, NEW_BODY)]
):
    count = src.count(old)
    if count != 1:
        raise SystemExit(
            "anchor %d matched %d times:\n%r" % (i, count, old[:200])
        )
    src = src.replace(old, new, 1)

ast.parse(src, filename=PATH)
tmp = PATH + ".tmp"
handle = io.open(tmp, "w", encoding="utf-8", newline="")
handle.write(src)
handle.close()
os.replace(tmp, PATH)
print("OK", PATH)