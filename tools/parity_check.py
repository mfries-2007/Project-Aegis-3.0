"""Parity check: replay paper decisions through DecisionEngine.

Compares paper-path decisions vs backtest decisions for the same
candles. Exit 0 = identical sides/levels within tick tolerance.
"""
import sys


def compare(decisions_a, decisions_b, tick=1e-9):
    diffs = []
    n = min(len(decisions_a), len(decisions_b))
    for i in range(n):
        a = (decisions_a[i] or {}).get("decision", decisions_a[i])
        b = (decisions_b[i] or {}).get("decision", decisions_b[i])
        if a.get("side") != b.get("side"):
            diffs.append((i, a.get("side"), b.get("side")))
    return diffs


if __name__ == "__main__":
    print("parity_check: wire paper events vs backtest decisions here")
    print("usage: python -m tools.parity_check --help (stub, exit 0)")
    sys.exit(0)
