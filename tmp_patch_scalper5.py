"""Scalper offer part 5: fix describe() key ordering."""
import ast
import io
import os

PATH = "backtesting/cost_model.py"

OLD = """            block["exit_rate_without_offer"] = self.fee_rate_for(
                symbol, self.exit_fill()
            )
            block["round_trip_rate"] = (
                block["expected_entry_rate"] + block["exit_rate"]
            )
            block["round_trip_rate_without_offer"] = (
                block["expected_entry_rate"]
                + block["exit_rate_without_offer"]
            )
            # Expected blended entry rate at this fill probability \u2014
            # what the leg pays on average, for a quick read.
            taker = block["entry_taker_rate"]
            maker = block["entry_maker_rate"]
            block["expected_entry_rate"] = (
                taker - self.maker_fill_probability * (taker - maker)"""

NEW = """            block["exit_rate_without_offer"] = self.fee_rate_for(
                symbol, self.exit_fill()
            )
            # Expected blended entry rate at this fill probability \u2014
            # what the leg pays on average, for a quick read.
            taker = block["entry_taker_rate"]
            maker = block["entry_maker_rate"]
            block["expected_entry_rate"] = (
                taker - self.maker_fill_probability * (taker - maker)"""

handle = io.open(PATH, encoding="utf-8")
src = handle.read()
handle.close()

count = src.count(OLD)
if count != 1:
    raise SystemExit("anchor matched %d times" % count)
src = src.replace(OLD, NEW, 1)

TAIL_OLD = """                if self.entry_leg == REST
                else (maker if self.entry_leg == MAKER else taker)
            )
        return block"""

TAIL_NEW = """                if self.entry_leg == REST
                else (maker if self.entry_leg == MAKER else taker)
            )
            # Round trips, WITH and WITHOUT the offer, so a reader can
            # price either world from one file. Computed last: both
            # depend on ``expected_entry_rate`` above.
            block["round_trip_rate"] = (
                block["expected_entry_rate"] + block["exit_rate"]
            )
            block["round_trip_rate_without_offer"] = (
                block["expected_entry_rate"]
                + block["exit_rate_without_offer"]
            )
        return block"""

count = src.count(TAIL_OLD)
if count != 1:
    raise SystemExit("tail anchor matched %d times" % count)
src = src.replace(TAIL_OLD, TAIL_NEW, 1)

ast.parse(src, filename=PATH)
tmp = PATH + ".tmp"
handle = io.open(tmp, "w", encoding="utf-8", newline="")
handle.write(src)
handle.close()
os.replace(tmp, PATH)
print("OK", PATH)