"""Verification for the corpus schema wiring (2026-10-04).

Checks three things after the seam was edited:
  1. decision_engine still imports and DecisionEngine is intact — the seam
     edit happened inside a 2,000-line file that another agent was also
     working on, so a silent structural break is a real risk;
  2. `_market_context_kwargs` returns real context on a normal call;
  3. it returns {} rather than raising when the inputs are unusable —
     a diagnostic must never be able to break a trading decision.

Read-only.
"""
from __future__ import annotations

import inspect


def main():
    import decision.decision_engine as de

    print("DecisionEngine methods:",
          len([n for n in dir(de.DecisionEngine) if not n.startswith("_")]))
    assert hasattr(de.DecisionEngine, "calculate_regime_score"), (
        "calculate_regime_score is missing — the seam edit damaged the file"
    )
    print("calculate_regime_score signature:",
          inspect.signature(de.DecisionEngine.calculate_regime_score))
    print("_market_context_kwargs present:",
          hasattr(de, "_market_context_kwargs"))
    assert hasattr(de, "_market_context_kwargs")

    candles = [
        {"time": 1788100320 + i * 60, "close": 100.0 + i * 0.1,
         "high": 100.2, "low": 99.8, "volume": 10.0 + (i % 3)}
        for i in range(60)
    ]
    analysis = {
        "symbol": "BTCUSD", "regime": "RANGING",
        "indicators": {"atr14": 1.5, "rsi14": 61.0, "adx14": 22.0,
                       "bollinger": {"upper": 102.0, "middle": 100.0}},
    }

    kwargs = de._market_context_kwargs(analysis, candles, 105.9)
    context = kwargs.get("context", {})
    print(f"context fields captured: {len(context)}")
    assert len(context) >= 10, f"only {len(context)} context fields"
    for key in ("market_return_1", "atr_pct", "regime", "session",
                "hour_utc"):
        print(f"  {key:>18} = {context.get(key)}")
    assert context.get("session"), "session was not derived at the seam"
    assert context.get("regime") == "RANGING"

    # Failure paths must be silent, not fatal.
    assert de._market_context_kwargs(analysis, None, 100.0) is not None
    assert de._market_context_kwargs({}, [], 100.0) is not None
    print("failure-safe on empty inputs: OK")

    # No post-outcome field may appear in the context.
    from learning.corpus_schema import MARKET_FIELDS, POST_OUTCOME_FIELDS

    leaked = set(MARKET_FIELDS) & set(POST_OUTCOME_FIELDS)
    assert not leaked, f"schema leaks post-outcome fields: {leaked}"
    print("no post-outcome field in MARKET_FIELDS: OK")

    # A COUNT, not a name list: the seam edit happened inside a 2,000-line
    # class that another agent was also editing, so "did the class survive
    # intact" is the question that matters.
    public = [n for n in dir(de.DecisionEngine) if not n.startswith("_")]
    private = [n for n in dir(de.DecisionEngine) if n.startswith("_")]
    print(f"public methods:  {len(public)}")
    print(f"private methods: {len(private)}")
    for name in ("decide", "calculate_regime_score", "funnel_report"):
        assert hasattr(de.DecisionEngine, name) or hasattr(de, name), (
            f"{name} is MISSING"
        )
    print("core members present: decide, calculate_regime_score, "
          "funnel_report")
    print("public methods on the class:", public)


if __name__ == "__main__":
    main()
