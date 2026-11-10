"""The abstention policy builder merges reports by UNION, not overwrite.

The defect this pins (found 2026-10-20 while recording Tier A counts):
files are named by date AND resolution, so the "newest report wins"
comment was wrong the moment B2 emitted both a 1h and a 1m report for
the same date — `condition_coverage_1m_...` sorts after
`condition_coverage_1h_...` and erased BTCUSD's measured A5 (1,615
VOLATILE bars at 1h) from the policy. The gate then abstained where
evidence existed: safe in direction, wrong in measurement.

Contract:

* a (symbol, condition) pair measured by ANY source is TESTED in the
  merged policy, whatever order the files read in;
* `bars` keeps the MAX across sources (never a sum — the windows
  overlap; never the later file's smaller figure);
* a row absent from every report stays `bars: 0, tested: false`.
"""

from __future__ import annotations

import json

from tools.build_abstention_policy import build

# Filenames chosen to reproduce the real collision: same date, and
# `1m` sorts after `1h` so the 1m file is read last (the overwrite
# order that erased BTC's A5 before the fix).
NAME_1H = "condition_coverage_1h_2026-10-19.json"
NAME_1M = "condition_coverage_1m_2026-10-19.json"


def _report(symbol, conditions):
    return {"symbols": {symbol: {"conditions": conditions}}}


def _write(directory, name, payload):
    path = directory / name
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _row(bars, tested=None):
    row = {"bars": bars, "share": 50.0 if bars else 0.0}
    if tested is not None:
        row["tested"] = tested
    return row


def test_1m_read_last_does_not_erase_1h_evidence(tmp_path):
    # BTC A5: 1h measured 1,615 bars; 1m window shows 0. The old
    # later-wins merge recorded 0/untested (the erase defect).
    _write(tmp_path, NAME_1H, _report("BTCUSD", {
        "VOLATILE": _row(1615, tested=True),
        "TRENDING_BULL": _row(10095),
    }))
    _write(tmp_path, NAME_1M, _report("BTCUSD", {
        "VOLATILE": _row(0),
        "TRENDING_BULL": _row(24482),
    }))

    policy, sources = build(tmp_path)
    assert sources == [NAME_1H, NAME_1M]  # 1h read first, 1m last

    volatile = policy["cells"]["BTCUSD"]["VOLATILE"]
    assert volatile["bars"] == 1615       # union keeps the evidence
    assert volatile["tested"] is True


def test_bars_keeps_the_max_in_both_orders(tmp_path):
    # Later file has MORE bars: the union must grow to it.
    bigger_first = tmp_path / "a"
    bigger_first.mkdir()
    _write(bigger_first, NAME_1H, _report("ETHUSD", {
        "TRENDING_BULL": _row(9798),
    }))
    _write(bigger_first, NAME_1M, _report("ETHUSD", {
        "TRENDING_BULL": _row(24225),     # read last, has more
    }))
    policy, _ = build(bigger_first)
    assert policy["cells"]["ETHUSD"]["TRENDING_BULL"]["bars"] == 24225

    # Later file has FEWER bars: the union must not shrink to it
    # (this is the BTC-A5 erase in miniature).
    smaller_last = tmp_path / "b"
    smaller_last.mkdir()
    _write(smaller_last, NAME_1H, _report("ETHUSD", {
        "TRENDING_BULL": _row(24225),
    }))
    _write(smaller_last, NAME_1M, _report("ETHUSD", {
        "TRENDING_BULL": _row(9798),      # read last, has fewer
    }))
    policy, _ = build(smaller_last)
    assert policy["cells"]["ETHUSD"]["TRENDING_BULL"]["bars"] == 24225


def test_row_absent_from_every_report_stays_untested(tmp_path):
    _write(tmp_path, NAME_1H, _report("XRPUSD", {
        "TRENDING_BULL": _row(5672),
        # TRANSITION row missing entirely — absence of evidence.
    }))
    _write(tmp_path, NAME_1M, _report("XRPUSD", {
        "TRENDING_BULL": _row(23130),
    }))

    policy, _ = build(tmp_path)
    transition = policy["cells"]["XRPUSD"]["TRANSITION"]
    assert transition["bars"] == 0
    assert transition["tested"] is False


def test_absence_then_measured_in_one_source_is_tested(tmp_path):
    # 1h has no VOLATILE row for XRP; 1m measures it → tested.
    _write(tmp_path, NAME_1H, _report("XRPUSD", {
        "TRENDING_BULL": _row(5672),
    }))
    _write(tmp_path, NAME_1M, _report("XRPUSD", {
        "VOLATILE": _row(601, tested=True),
    }))

    policy, _ = build(tmp_path)
    volatile = policy["cells"]["XRPUSD"]["VOLATILE"]
    assert volatile["bars"] == 601
    assert volatile["tested"] is True
