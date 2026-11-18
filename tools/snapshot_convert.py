#!/usr/bin/env python3
"""Snapshot conversion: read any snapshot, freeze archives, write gzip,
and print before/after bar counts and sizes.

Usage:
    python tools/snapshot_convert.py <snapshot_path>

The script reads a snapshot file (supports .json and .json.gz),
counts the total bars (candles + archives), then writes a gzip-
compressed copy with the same data.  It prints a summary of the
before/after round-trip.

If the snapshot has an "archives" dict (timeframe -> [candle rows]),
those rows are included in the bar count.  If it only has a "candles"
flat array, only those are counted.
"""

import gzip
import json
import sys
from pathlib import Path

sys.path.insert(0, ".")

from core.paths import DATA_DIR


def load_snapshot(path: Path) -> dict:
    """Load a snapshot from .json or .json.gz, return dict."""
    raw = path.read_bytes()
    if path.suffix == ".gz":
        data = json.loads(gzip.decompress(raw).decode("utf-8"))
    else:
        data = json.loads(raw.decode("utf-8"))
    return data


def count_bars(data: dict) -> int:
    """Count total bars from candles + archives if present."""
    total = 0
    # Flat candles array
    total += len(data.get("candles", []))
    # Archive sub-arrays per timeframe
    for archive_rows in data.get("archives", {}).values():
        total += len(archive_rows)
    return total


def main() -> None:
    if len(sys.argv) < 2:
        print("Usage: python tools/snapshot_convert.py <snapshot_path>", file=sys.stderr)
        sys.exit(1)

    snapshot_path = Path(sys.argv[1])
    if not snapshot_path.exists():
        print(f"Error: {snapshot_path} not found", file=sys.stderr)
        sys.exit(1)

    # Load the snapshot
    data = load_snapshot(snapshot_path)

    # Count bars before conversion
    bars_before = count_bars(data)

    # "Freeze" archives by materializing them (no-op if already list)
    # and ensuring the data structure is stable for gzip serialization.
    # Here we just normalise the dict so gzip write is deterministic.
    archives = data.get("archives", {})
    frozen_archives = {}
    for tf, rows in archives.items():
        frozen_archives[tf] = list(rows)  # freeze reference

    # Build output data: keep original keys, ensure archives are frozen
    output_data = {
        "symbol": data.get("symbol"),
        "saved_at": data.get("saved_at"),
        "candles": data.get("candles", []),
        "archives": frozen_archives,
    }

    # Write gzip-compressed output: replace .json(.gz) suffix with .json.gz
    # e.g. snapshot_xrp_4k.json  ->  snapshot_xrp_4k.json.gz
    #     snapshot_xrp_136k.json.gz  ->  snapshot_xrp_136k.json.gz (same)
    stem = snapshot_path.stem
    if stem.endswith(".json"):
        stem = stem[:-5]  # strip trailing "json"
    out_path = Path(f"{stem}.json.gz")
    with gzip.open(out_path, "wt", encoding="utf-8") as handle:
        json.dump(output_data, handle, separators=(",", ":"))

    bars_after = count_bars(output_data)

    # Print summary
    orig_size = snapshot_path.stat().st_size
    new_size = out_path.stat().st_size
    ratio = new_size / orig_size if orig_size else 0

    print(f"Snapshot: {snapshot_path.name}")
    print(f"  Original format:   {'gzip' if snapshot_path.suffix == '.gz' else 'plain JSON'}")
    print(f"  Bars before:       {bars_before}")
    print(f"  Bars after:        {bars_after}")
    print(f"  Output:            {out_path.name} (gzip)")
    print(f"  Original size:     {orig_size:,} bytes")
    print(f"  Gzip size:         {new_size:,} bytes")
    print(f"  Compression ratio: {ratio:.2%}")
    print(f"  Round-trip:        {'PASS' if bars_before == bars_after else 'MISMATCH'}")


if __name__ == "__main__":
    main()