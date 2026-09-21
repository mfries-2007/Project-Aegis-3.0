"""Research-only multiple-testing corrections (Phase C).

Every "X wins in Y" claim tested on the same data inflates the family of
hypotheses; a p-value that survives alone can be routine once 20 claims
were tried. This module provides:

- benjamini_hochberg(p_values): FDR-controlled adjusted q-values. A claim
  survives at alpha if its q <= alpha. Less brutal than Bonferroni but
  still honest about discovery under many tests.
- bonferroni(p_values, alpha): the conservative family-wise bound.
- scan_registry(): reads every immutable experiment record, collects the
  result_summary.p_values claims, and re-scores the WHOLE family together
  — the answer to "how many fishing expeditions happened before this
  'insight'?"

Advisory only: never changes execution, thresholds, or the model path.
"""

from __future__ import annotations

import json
from pathlib import Path

from backtesting.experiment_registry import REGISTRY_DIR


def benjamini_hochberg(p_values):
    """Return adjusted q-values (same order/length as the input list).

    Standard step-up FDR: sort ascending, q_i = min over j>=i of
    (n * p_j / j), clipped to 1.0. Ties in p get the same q.
    """
    items = [(float(p), i) for i, p in enumerate(p_values)]
    n = len(items)
    if n == 0:
        return []
    items.sort()
    q = [0.0] * n
    running_min = 1.0
    for rank in range(n, 0, -1):
        p, original_index = items[rank - 1]
        running_min = min(running_min, n * p / rank)
        q[original_index] = min(1.0, running_min)
    return q


def bonferroni(p_values, alpha=0.05):
    """Family-wise verdicts: significant only if p * n <= alpha."""
    ps = [float(p) for p in p_values]
    n = len(ps)
    return [
        {"p": p, "threshold": alpha / n if n else alpha, "significant": p * n <= alpha}
        for p in ps
    ]


def _claims_from_summary(summary):
    """Extract {claim: p} from an experiment's result_summary.

    Convention: result_summary.p_values is a dict of claim-name -> p.
    Nested dicts are recursed one level so grouped cuts (e.g. per-regime
    verdicts) register too.
    """
    claims = {}
    if not isinstance(summary, dict):
        return claims
    p_values = summary.get("p_values")
    if isinstance(p_values, dict):
        for name, value in p_values.items():
            if isinstance(value, (int, float)) and 0.0 <= float(value) <= 1.0:
                claims[str(name)] = float(value)
            elif isinstance(value, dict):
                for sub, sub_value in value.items():
                    if (
                        isinstance(sub_value, (int, float))
                        and 0.0 <= float(sub_value) <= 1.0
                    ):
                        claims[f"{name}.{sub}"] = float(sub_value)
    return claims


def scan_registry(registry_dir=None, alpha=0.05):
    """Score every p-value claim in the registry as ONE family.

    Returns a report dict with per-claim rows (raw p, BH q, Bonferroni
    verdict, surviving flags), the family size, and counts.
    """
    target = Path(registry_dir) if registry_dir else REGISTRY_DIR
    records = []
    if target.exists():
        for path in sorted(target.glob("*.json")):
            try:
                records.append(json.loads(path.read_text(encoding="utf-8")))
            except (json.JSONDecodeError, OSError):
                continue

    claims = {}
    sources = {}
    for record in records:
        summary = record.get("result_summary") if isinstance(record, dict) else None
        for name, p in _claims_from_summary(summary).items():
            claims.setdefault(name, []).append(p)
            sources.setdefault(name, []).append(record.get("experiment_id", "?"))

    # Repeated claim names across runs: use the BEST (smallest) p — the
    # claim's own strongest case — then correct across the family. This
    # is the conservative direction for the researcher.
    names = sorted(claims)
    p_list = [min(claims[name]) for name in names]
    q_values = benjamini_hochberg(p_list)
    bonf = bonferroni(p_list, alpha)

    rows = []
    for i, name in enumerate(names):
        rows.append(
            {
                "claim": name,
                "runs": len(claims[name]),
                "best_p": p_list[i],
                "bh_q": q_values[i],
                "bh_survives": q_values[i] <= alpha,
                "bonferroni_survives": bonf[i]["significant"],
            }
        )
    return {
        "registry": str(target),
        "experiments_scanned": len(records),
        "family_size": len(rows),
        "alpha": alpha,
        "claims": rows,
        "bh_surviving": sum(1 for r in rows if r["bh_survives"]),
        "bonferroni_surviving": sum(1 for r in rows if r["bonferroni_survives"]),
        "note": (
            "q <= alpha under BH controls the false-discovery rate across "
            "the WHOLE family; a raw p < alpha alone is not a discovery"
        )
        if rows
        else "no p-value claims found in the registry",
    }


def print_multiple_testing(report) -> None:
    """Compact family-verdict printout."""
    print()
    print("========== MULTIPLE-TESTING AUDIT ==========")
    if not report or not report.get("family_size"):
        print("No claims registered:", report.get("note") if report else "no report")
        return
    print(
        f"Family: {report['family_size']} claims from "
        f"{report['experiments_scanned']} experiments | alpha={report['alpha']}"
    )
    print("Claim | Runs | best p | BH q | BH | Bonferroni")
    for row in report["claims"]:
        print(
            f"{row['claim']} | {row['runs']} | {row['best_p']:.4f} | "
            f"{row['bh_q']:.4f} | "
            f"{'SURVIVES' if row['bh_survives'] else 'dies'} | "
            f"{'SURVIVES' if row['bonferroni_survives'] else 'dies'}"
        )
    print(
        f"BH surviving: {report['bh_surviving']} / "
        f"Bonferroni surviving: {report['bonferroni_surviving']}"
    )
    print(report["note"])
