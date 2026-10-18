#!/usr/bin/env python3
"""One-shot snapshot: what does each registered phase render to right now.

Reads the live registry + builders (no GUI needed), prints a compact
per-phase summary, and writes a machine-readable snapshot to stdout as
JSON so it can be compared across sessions.
"""
import json
import sys

sys.path.insert(0, ".")

from app.services.phase_analytics_service import phase_analytics_service

RENDERED_PHASES = {8, 9, 10, 13, 15, 16, 17}


def main():
    rows = []
    for meta in phase_analytics_service.metadata():
        phase = meta["phase"]
        report = phase_analytics_service.report(phase)
        rows.append(
            {
                "phase": phase,
                "title": meta["title"],
                "status": meta["status"],
                "renderer": (
                    "dedicated_html"
                    if phase in RENDERED_PHASES
                    else ("planned" if report.get("planned") else "generic_pre")
                ),
                "keys": sorted(report.keys()),
                "text": report.get("text"),
                "error": report.get("error"),
                "planned": report.get("planned"),
            }
        )
    print(json.dumps(rows, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
