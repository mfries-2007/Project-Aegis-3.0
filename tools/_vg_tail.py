"""Print the tail of the valid-gate diagnosis outputs (they are verbose;
the verdict summary is the last block of each file)."""
import sys

for name in ("_vg_sol.txt", "_vg_btc.txt", "_vg_eth.txt", "_vg_doge.txt"):
    try:
        with open(name, "rb") as handle:
            handle.seek(0, 2)
            size = handle.tell()
            handle.seek(max(0, size - 2200))
            tail = handle.read().decode("utf-8", "replace")
        print(f"===== {name} =====")
        print(tail)
    except OSError:
        print(f"===== {name} (pending) =====")
