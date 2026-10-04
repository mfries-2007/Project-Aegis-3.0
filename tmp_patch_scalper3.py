"""Scalper Offer, part 3: keep waived closes out of the fee tier."""
import ast
import io


def patch(path, pairs):
    with io.open(path, "r", encoding="utf-8") as fh:
        src = fh.read()
    for i, (old, new) in enumerate(pairs):
        n = src.count(old)
        if n != 1:
            raise SystemExit(
                "ANCHOR %d in %s matched %d times (need 1):\n%r"
                % (i, path, n, old[:200])
            )
        src = src.replace(old, new, 1)
    ast.parse(src, filename=path)
    with io.open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(src)
    print("OK", path)


patch("learning/realised_fee_tier.py", [
    (
        '''from core.paths import DATA_DIR''',
        '''from config.instruments import LEG_EXIT, scalper_offer_active
from core.paths import DATA_DIR''',
    ),
    (
        '''def _leg_row(parent, leg, name):''',
        '''OFFER_WAIVED_REASON = "scalper_offer_waived_closing_fee"


def _offer_waived(row):
    """Did the Scalper Offer -- not a fee tier -- produce this zero?

    Under the offer the exchange really does bill 0.0 on a closing
    fill. That is an honest measurement of the PROMOTION, and it is the
    single most corrupting row this aggregator could admit: averaging
    zero-commission closes in would discover that the account pays
    nothing at all, and ``measured_discount()`` would then apply ~100%
    off the ENTRY leg too, where the offer does nothing.

    So an exit leg is dropped when, and only when, all four hold:

    * the account is actually enrolled (``scalper_offer_active()``) --
      otherwise a genuine zero-commission bug stays visible;
    * the leg is a CLOSING leg, named by the same LEG_* vocabulary the
      fee schedule uses, not by a substring guess;
    * the model expected a real charge (modelled_rate > 0), so a leg
      that was already free is not double-counted as waived;
    * the exchange billed exactly nothing.

    Entry legs are untouched and remain fully measurable: that is where
    the tier lives now, and it is unaffected by the offer.
    """
    if not scalper_offer_active():
        return False
    if str(row.get("leg") or "").strip().lower() != LEG_EXIT:
        return False
    modelled = row.get("modelled_rate")
    realised = row.get("realised_rate")
    if modelled is None or realised is None:
        return False
    if float(modelled) <= 0.0:
        return False
    return float(realised) <= 0.0


def _leg_row(parent, leg, name):''',
    ),
    (
        '''    return [r for r in records if r["realised_rate"] is not None]''',
        '''    records = [r for r in records if r["realised_rate"] is not None]
    # Marked rather than deleted outright, so the exclusion is
    # inspectable on the row instead of being an invisible filter.
    kept = []
    for record in records:
        if _offer_waived(record):
            record["offer_waived"] = True
            record["reason"] = OFFER_WAIVED_REASON
            continue
        kept.append(record)
    return kept''',
    ),
    (
        '''        "reason": reason,
    }''',
        '''        "reason": reason,
        "offer_waived": False,
    }''',
    ),
])