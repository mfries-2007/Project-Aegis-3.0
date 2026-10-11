"""Print the byte-tail of files (verbose diagnosis outputs; verdict
summary is the last block). Scratch helper."""
import sys

for name in sys.argv[1:]:
    try:
        with open(name, "rb") as handle:
            handle.seek(0, 2)
            size = handle.tell()
            handle.seek(max(0, size - 2000))
            tail = handle.read().decode("utf-8", "replace")
        print(f"===== {name} =====")
        print(tail)
    except OSError:
        print(f"===== {name} (missing) =====")
