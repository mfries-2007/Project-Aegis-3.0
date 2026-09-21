"""Multiple testing: BH math, Bonferroni bound, registry family scan."""
import json

from backtesting.multiple_testing import (
    benjamini_hochberg,
    bonferroni,
    print_multiple_testing,
    scan_registry,
)


def test_bh_known_example():
    # Classic BH worked example: n=5, ps = [0.01, 0.02, 0.03, 0.04, 0.5]
    ps = [0.01, 0.02, 0.03, 0.04, 0.5]
    q = benjamini_hochberg(ps)
    # Step-up: q5 = 0.5, q4 = min(5*0.04/4=0.05, 0.5)=0.05,
    # q3 = min(5*0.03/3=0.05, 0.05)=0.05, q2 = min(0.05, 0.05)=0.05,
    # q1 = min(5*0.01/1=0.05, 0.05)=0.05
    for value in q:
        assert abs(value - 0.05) < 1e-9 or abs(value - 0.5) < 1e-9
    assert abs(q[0] - 0.05) < 1e-9
    assert abs(q[4] - 0.5) < 1e-9


def test_bh_preserves_order_and_length():
    ps = [0.3, 0.01, 0.2]
    q = benjamini_hochberg(ps)
    assert len(q) == 3
    # The smallest p must get the smallest q.
    assert q[1] == min(q)


def test_bh_never_exceeds_one_and_monotone_in_p():
    ps = [0.001, 0.005, 0.04, 0.2, 0.6, 0.9]
    q = benjamini_hochberg(ps)
    assert all(0.0 <= v <= 1.0 for v in q)
    assert q == sorted(q)


def test_bh_empty():
    assert benjamini_hochberg([]) == []


def test_bonferroni_is_stricter_than_bh():
    ps = [0.004, 0.02, 0.2]
    bonf = bonferroni(ps, alpha=0.05)
    q = benjamini_hochberg(ps)
    assert bonf[0]["significant"] is True
    assert bonf[1]["significant"] is False  # 0.02*3 = 0.06 > 0.05
    # Anything surviving Bonferroni must survive BH.
    for i, row in enumerate(bonf):
        if row["significant"]:
            assert q[i] <= 0.05


def test_bonferroni_threshold_is_alpha_over_n():
    rows = bonferroni([0.01, 0.02, 0.03, 0.04], alpha=0.05)
    assert all(abs(r["threshold"] - 0.0125) < 1e-12 for r in rows)


def _write_experiment(directory, experiment_id, p_values):
    payload = {
        "experiment_id": experiment_id,
        "result_summary": {"p_values": p_values},
    }
    (directory / f"{experiment_id}.json").write_text(
        json.dumps(payload), encoding="utf-8"
    )


def test_scan_registry_scores_family_together(tmp_path):
    _write_experiment(
        tmp_path,
        "exp1",
        {"FVG wins in RANGING": 0.003, "TF wins in TRENDING": 0.4},
    )
    _write_experiment(
        tmp_path,
        "exp2",
        {"Pullback wins in TRANSITION": 0.02},
    )
    report = scan_registry(registry_dir=tmp_path, alpha=0.05)
    assert report["experiments_scanned"] == 2
    assert report["family_size"] == 3
    by_name = {row["claim"]: row for row in report["claims"]}
    # Raw 0.003 alone looks like a discovery; in a family of 3 the BH q
    # must be stricter than the raw p.
    assert by_name["FVG wins in RANGING"]["bh_q"] >= 0.003
    assert by_name["Pullback wins in TRANSITION"]["bh_q"] >= 0.02
    # Bonferroni at family size 3: only p <= 0.01667 survives.
    assert by_name["Pullback wins in TRANSITION"]["bonferroni_survives"] is False


def test_scan_registry_best_p_for_repeated_claims(tmp_path):
    _write_experiment(tmp_path, "a", {"claim": 0.2})
    _write_experiment(tmp_path, "b", {"claim": 0.01})
    report = scan_registry(registry_dir=tmp_path)
    row = report["claims"][0]
    assert row["runs"] == 2
    assert abs(row["best_p"] - 0.01) < 1e-12


def test_scan_registry_empty_dir_is_honest(tmp_path):
    report = scan_registry(registry_dir=tmp_path)
    assert report["family_size"] == 0
    assert "no p-value claims" in report["note"]


def test_scan_registry_skips_corrupt_files(tmp_path):
    (tmp_path / "bad.json").write_text("{not json", encoding="utf-8")
    _write_experiment(tmp_path, "good", {"claim": 0.01})
    report = scan_registry(registry_dir=tmp_path)
    assert report["experiments_scanned"] == 1


def test_nested_p_value_groups_register(tmp_path):
    # Convention: result_summary.p_values maps claim -> p, and grouped
    # cuts (e.g. per-regime verdicts) nest exactly one level deeper.
    _write_experiment(
        tmp_path,
        "nested",
        {"per_regime": {"RANGING": 0.01, "TRENDING": 0.3}},
    )
    report = scan_registry(registry_dir=tmp_path)
    names = {row["claim"] for row in report["claims"]}
    assert "per_regime.RANGING" in names
    assert "per_regime.TRENDING" in names


def test_printout_survives_empty(capsys):
    print_multiple_testing({"family_size": 0, "note": "nothing"})
    out = capsys.readouterr().out
    assert "MULTIPLE-TESTING AUDIT" in out
    assert "No claims registered" in out


def test_printout_lists_claims(capsys):
    report = scan_registry(registry_dir=None)  # real registry dir, may be empty
    print_multiple_testing(report)
    out = capsys.readouterr().out
    assert "MULTIPLE-TESTING AUDIT" in out
