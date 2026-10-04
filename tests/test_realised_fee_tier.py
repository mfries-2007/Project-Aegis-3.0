"""A fee tier may only be measured from what the EXCHANGE charged.

WHY THIS TEST EXISTS (2026-10-04)
--------------------------------
The measured fee tier once read 22.89x the modelled rate, then 1.94x,
and clamped itself to "0% off list" -- a number that looked measured and
was pure artefact. Two separate faults produced it:

1. Paper-engine fills were written into the same journal the tier reads.
   Their commission is COMPUTED from ``config.instruments``, so its
   ratio to the model is exactly 1.0 by construction. Averaging them in
   can only ever reproduce the assumption, and cannot reveal a tier.
2. Those paper rows also had a units fault (base units where exchange
   fills report contracts), inflating the apparent rate 100x-1000x.

The fixture filter in ``collect_records`` already caught the tiniest
scaffolding. It did not catch the plausible-looking rows, because a
$60-notional paper fill does not look like a fixture. Provenance is the
invariant that actually holds: paper is not a measurement, whatever it
is sized.

These tests pin that invariant at the level that failed.
"""

import json

from learning.realised_fee_tier import (
    collect_records,
    effective_fee_tier,
)


def _leg(rate, modelled, notional, fills=1):
    return {
        "realised_rate": rate,
        "modelled_rate": modelled,
        "notional_total_usd": notional,
        "fills": [{"role": "taker"}] * fills,
        "commission_total": (rate or 0) * notional,
    }


def _row(provenance, rate, modelled=0.00059, notional=100.0, leg="entry"):
    row = {
        "time": "2026-10-04T12:00:00+00:00",
        "symbol": "BTCUSD",
        "leg": leg,
        "legs": {leg: _leg(rate, modelled, notional)},
    }
    if provenance is not None:
        row["provenance"] = provenance
    return row


def _write(path, rows):
    path.write_text(
        "\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8"
    )
    return path


def test_paper_engine_rows_cannot_set_a_tier(tmp_path):
    """A model echo must not be aggregated as an observation."""
    fills = _write(
        tmp_path / "fills.jsonl",
        [_row("paper_engine", 0.00059, notional=60.0) for _ in range(40)],
    )
    assert collect_records(fills_path=fills) == []


def test_rows_without_provenance_are_not_trusted(tmp_path):
    """Absence of provenance is not evidence of an exchange fill."""
    fills = _write(
        tmp_path / "fills.jsonl",
        [_row(None, 0.00059, notional=60.0) for _ in range(40)],
    )
    assert collect_records(fills_path=fills) == []


def test_exchange_rows_are_measured(tmp_path):
    """Real exchange rows still flow through, and are discounted."""
    fills = _write(
        tmp_path / "fills.jsonl",
        [_row("exchange", 0.0003, notional=100.0) for _ in range(40)],
    )
    records = collect_records(fills_path=fills)
    assert len(records) == 40

    tier = effective_fee_tier(records)
    assert tier["measured"] is True
    assert tier["taker"]["sufficient"] is True
    # 0.0003 against a modelled 0.00059 is roughly a 49% discount.
    assert 0.4 < tier["taker"]["implied_discount"] < 0.55


def test_no_real_fill_means_no_measured_tier(tmp_path):
    """No exchange fill => the tier stays unearned, at list price.

    ``measured_discount()`` takes no arguments -- it reads the real
    journals -- so the check is made where it can be isolated: on the
    records this test controls.
    """
    fills = _write(
        tmp_path / "fills.jsonl",
        [_row("paper_engine", 0.00059, notional=60.0) for _ in range(40)],
    )
    records = collect_records(fills_path=fills)
    assert effective_fee_tier(records)["measured"] is False


def test_a_huge_paper_ratio_cannot_poison_the_tier(tmp_path):
    """The original symptom: paper rows at 1000x the modelled rate."""
    fills = _write(
        tmp_path / "fills.jsonl",
        [
            _row("paper_engine", 0.59, modelled=0.00059, notional=0.10)
            for _ in range(40)
        ],
    )
    records = collect_records(fills_path=fills)
    assert records == []
    assert effective_fee_tier(records)["measured"] is False


def test_paper_and_exchange_together_measure_only_the_exchange_legs(tmp_path):
    """Mixing the two must not let the loudest rows set the tier."""
    fills = _write(
        tmp_path / "fills.jsonl",
        [_row("paper_engine", 0.59, notional=0.10) for _ in range(40)]
        + [_row("exchange", 0.0003, notional=100.0) for _ in range(40)],
    )
    records = collect_records(fills_path=fills)
    assert len(records) == 40
    tier = effective_fee_tier(records)
    assert tier["taker"]["implied_discount"] > 0.4