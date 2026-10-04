"""Scalper offer part 6: docstring honesty + research-hook consistency."""
import ast
import io
import os


def patch(path, pairs):
    handle = io.open(path, encoding="utf-8")
    src = handle.read()
    handle.close()
    for i, (old, new) in enumerate(pairs):
        count = src.count(old)
        if count != 1:
            raise SystemExit(
                "%s anchor %d matched %d times:\n%r"
                % (path, i, count, old[:200])
            )
        src = src.replace(old, new, 1)
    ast.parse(src, filename=path)
    tmp = path + ".tmp"
    handle = io.open(tmp, "w", encoding="utf-8", newline="")
    handle.write(src)
    handle.close()
    os.replace(tmp, path)
    print("OK", path)


patch("decision/risk/fee_wall.py", [
    (
        """    What is NOT tautological is the fill rate the geometry demands.
    Solving ``(p*maker + (1-p)*taker + taker) * price / distance <=
    FEE_TO_RISK_MAX`` for p gives the rate below. That number is what a
    demo trial has to beat before the trade may be taken, and it is what
    decision/maker_trial.py compares a measured fill rate against.""",
        """    What is NOT tautological is the fill rate the geometry demands.
    Solving ``(p*maker + (1-p)*taker + exit) * price / distance <=
    FEE_TO_RISK_MAX`` for p gives the rate below, where ``exit`` is the
    resolved closing-leg rate -- a second taker charge until the
    Scalper Offer makes it 0.0. That number is what a demo trial has to
    beat before the trade may be taken, and it is what
    decision/maker_trial.py compares a measured fill rate against.""",
    ),
    (
        """    * a distance already at or beyond the taker floor needs nothing, so
      it returns 0.0 (already covered at p=0);""",
        """    * a distance already at or beyond the entry-leg floor needs
      nothing, so it returns 0.0 (already covered at p=0). Under the
      Scalper Offer that floor is HALF the taker one, so a great many
      geometries that used to demand a real fill rate now demand none;""",
    ),
])

# -------------------------------------------------------------------
# The research hook labelled every candidate with the TAKER wall while
# the gate beside it was pricing the maker schedule, so the corpus's
# ``fee_wall_ok`` column answered a question the engine never asked.
# The offer makes that divergence measurable rather than cosmetic: the
# two would now disagree on every single row.
# -------------------------------------------------------------------
patch("decision/decision_engine.py", [
    (
        """                    fee_wall_ok=(
                        clears_fee_wall(
                            current_price,
                            abs(float(current_price) - float(structural_sl)),
                        )
                        if structural_sl is not None
                        else False
                    ),""",
        """                    fee_wall_ok=(
                        clears_fee_wall(
                            current_price,
                            abs(float(current_price) - float(structural_sl)),
                            symbol=analysis.get("symbol"),
                            **_maker_wall_kwargs(_maker_probability),
                        )
                        if structural_sl is not None
                        else False
                    ),""",
    ),
])