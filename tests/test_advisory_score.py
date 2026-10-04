"""Did the model's advice ever earn its place?

`tools/advisory_score.py` reads the 83k advisories the ML layer has
produced and scores them against the 1,298 trades that actually
happened.

The headline finding is on this tree, and it is worth stating before
the tests: across all 83,148 advisories the multiplier is 1.0 on every
single row, `model_trusted` is false on every single row, and not one
row carries a probability. The ML layer has been consulted 83,000 times
and has never once expressed an opinion. So the tool's primary job
became reporting THAT, rather than a bucket comparison that had no
signal to compare.

Tests build synthetic journals so the ordering logic can be exercised
in both directions -- including the case that must NOT pass, because a
tool that cannot be wrong about a flat corpus will eventually be wrong
about a real one.
"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools import advisory_score as sc  # noqa: E402


def _write(path, rows):
    path.write_text(
        "".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8"
    )
    return path


def _advice(strategy, side, verdict="favour", multiplier=1.0,
            trusted=False, probability=None, matches=40):
    return {
        "time": "2026-10-04T00:00:00+00:00",
        "symbol": "BTCUSD", "strategy": strategy, "side": side,
        "regime": "TRENDING_BULL", "verdict": verdict,
        "model_trusted": trusted, "probability": probability,
        "multiplier": multiplier, "basis": "strategy+side",
        "matches": matches, "expectancy_r": 0.3,
    }


def _trade(strategy, side, outcome="WIN", pnl=1.0):
    return {
        "timestamp": "2026-10-04T01:00:00+00:00",
        "symbol": "BTCUSD", "strategy": strategy,
        "recommendation": side, "market_regime": "TRENDING_BULL",
        "outcome": outcome, "realized_pnl": pnl, "record_id": "r1",
    }


@pytest.fixture
def pairs(tmp_path):
    """(advisories_path, journal_path) for tests to populate."""
    return tmp_path / "adv.jsonl", tmp_path / "trades.jsonl"


# -------------------------------------------------
# The headline: the model never advised
# -------------------------------------------------

class TestNeverAdvised:
    def test_a_corpus_of_silence_is_reported_as_such(self, pairs):
        adv, jnl = pairs
        _write(adv, [_advice("S", "BUY", verdict="no_evidence")
                     for _ in range(50)])
        _write(jnl, [_trade("S", "BUY") for _ in range(30)])
        result = sc.score(adv, jnl)

        assert result["never_advised"] is True
        assert result["rows_with_a_multiplier_above_one"] == 0
        assert result["rows_with_a_probability"] == 0
        assert result["verdict"] == "INCONCLUSIVE"

    def test_the_banner_names_it(self, pairs, capsys):
        """A bucket table full of dashes reads like a join bug. The
        operator has to be told the model simply never spoke."""
        adv, jnl = pairs
        _write(adv, [_advice("S", "BUY", verdict="no_evidence")])
        _write(jnl, [_trade("S", "BUY")])
        assert sc.main(["--advisories", str(adv), "--journal", str(jnl)]) == 1
        assert "NEVER ADVISED" in capsys.readouterr().out

    def test_one_real_multiplier_clears_the_flag(self, pairs):
        """The flag must be falsifiable: a single row that actually
        moved a multiplier means the model DID speak once."""
        adv, jnl = pairs
        rows = [_advice("S", "BUY", verdict="no_evidence") for _ in range(20)]
        rows.append(_advice("S", "BUY", verdict="favour", multiplier=0.5,
                            trusted=True, probability=0.7))
        _write(adv, rows)
        _write(jnl, [_trade("S", "BUY")])
        result = sc.score(adv, jnl)
        assert result["never_advised"] is False
        assert result["rows_with_a_multiplier_above_one"] == 1

    def test_histogram_counts_every_verdict(self, pairs):
        adv, jnl = pairs
        _write(adv, (
            [_advice("S", "BUY", verdict="no_evidence")] * 7
            + [_advice("S", "BUY", verdict="insufficient_evidence")] * 3
        ))
        _write(jnl, [_trade("S", "BUY")])
        result = sc.score(adv, jnl)
        assert result["verdict_histogram"] == {
            "no_evidence": 7, "insufficient_evidence": 3,
        }


# -------------------------------------------------
# The ordering test
# -------------------------------------------------

class TestOrdering:
    def _corpus(self, adv, jnl, positive_pnl, negative_pnl):
        _write(adv, (
            [_advice("GOOD", "BUY", verdict="favour")] * 60
            + [_advice("BAD", "BUY", verdict="avoid")] * 60
        ))
        _write(jnl, (
            [_trade("GOOD", "BUY", "WIN", positive_pnl)] * 25
            + [_trade("BAD", "BUY", "LOSS", negative_pnl)] * 25
        ))

    def test_a_model_that_orders_correctly_passes(self, pairs):
        adv, jnl = pairs
        self._corpus(adv, jnl, positive_pnl=2.0, negative_pnl=-1.0)
        result = sc.score(adv, jnl, min_trades=20)
        assert result["verdict"] == "ORDERING HOLDS"
        assert result["separation"] == pytest.approx(3.0)
        assert result["clean"] is True

    def test_a_model_that_orders_backwards_is_caught(self, pairs):
        """The load-bearing negative. A scorer that only ever confirms
        is a confirmation-bias machine."""
        adv, jnl = pairs
        self._corpus(adv, jnl, positive_pnl=-1.0, negative_pnl=2.0)
        result = sc.score(adv, jnl, min_trades=20)
        assert result["verdict"] == "ORDERING INVERTED"
        assert result["clean"] is False

    def test_no_spread_cannot_be_scored(self, pairs):
        """Every bucket drawing the same stance is not evidence of
        anything, positive or negative."""
        adv, jnl = pairs
        _write(adv, [_advice("A", "BUY", verdict="favour")] * 40)
        _write(jnl, [_trade("A", "BUY", "WIN", 1.0)] * 25)
        result = sc.score(adv, jnl, min_trades=20)
        assert result["verdict"] == "NO SPREAD - every scorable bucket drew the same stance"
        assert result["clean"] is False

    def test_inconclusive_is_not_a_pass(self, pairs):
        adv, jnl = pairs
        _write(adv, [_advice("A", "BUY", verdict="favour")] * 40)
        _write(jnl, [_trade("A", "BUY", "WIN", 1.0)] * 5)
        assert sc.main(["--advisories", str(adv), "--journal", str(jnl),
                        "--min-trades", "20"]) == 1

    def test_small_buckets_are_not_scorable(self, pairs):
        adv, jnl = pairs
        _write(adv, [_advice("A", "BUY", verdict="favour")] * 40)
        _write(jnl, [_trade("A", "BUY", "WIN", 1.0)] * 19)
        result = sc.score(adv, jnl, min_trades=20)
        assert result["scorable_buckets"] == 0


# -------------------------------------------------
# Join honesty
# -------------------------------------------------

class TestJoinHonesty:
    def test_bucket_join_is_declared_not_hidden(self, pairs):
        adv, jnl = pairs
        _write(adv, [_advice("A", "BUY")])
        _write(jnl, [_trade("A", "BUY")])
        result = sc.score(adv, jnl)
        assert "NOT a per-trade attribution" in result["join"]

    def test_side_is_case_normalised(self, pairs):
        """The advisor writes 'BUY'; the journal writes a
        recommendation that has been upper-cased elsewhere. A mismatch
        here would split one bucket into two and halve both samples."""
        adv, jnl = pairs
        _write(adv, [_advice("A", "buy", verdict="favour")] * 40)
        _write(jnl, [_trade("A", "BUY", "WIN", 1.0)] * 25)
        result = sc.score(adv, jnl, min_trades=20)
        assert len(result["buckets"]) == 1
        assert result["buckets"][0]["trades"] == 25

    def test_advisories_without_trades_still_appear(self, pairs):
        """Half the advisory stream has no matching trade. Dropping it
        would hide how much of the model is unscoreable."""
        adv, jnl = pairs
        _write(adv, [_advice("NEVERTRADED", "BUY", verdict="favour")])
        _write(jnl, [_trade("OTHER", "BUY")])
        result = sc.score(adv, jnl)
        names = [b["strategy"] for b in result["buckets"]]
        assert "NEVERTRADED" in names

    def test_trades_without_advisories_appear_too(self, pairs):
        adv, jnl = pairs
        _write(adv, [_advice("A", "BUY")])
        _write(jnl, [_trade("UNEVALUATED", "BUY")])
        result = sc.score(adv, jnl)
        assert "UNEVALUATED" in [b["strategy"] for b in result["buckets"]]

    def test_ambiguous_verdicts_yield_no_stance(self, pairs):
        """A 50/50 bucket has no opinion, so it cannot be scored for
        ordering."""
        adv, jnl = pairs
        rows = [_advice("A", "BUY", verdict="favour")] * 15
        rows += [_advice("A", "BUY", verdict="avoid")] * 15
        _write(adv, rows)
        _write(jnl, [_trade("A", "BUY", "WIN", 1.0)] * 25)
        result = sc.score(adv, jnl, min_trades=20)
        row = next(b for b in result["buckets"] if b["strategy"] == "A")
        assert row["stance"] is None
        assert row["scorable"] is False


# -------------------------------------------------
# Damaged input
# -------------------------------------------------

class TestDamagedInput:
    def test_truncated_advisory_line_is_counted_not_dropped(self, pairs):
        adv, jnl = pairs
        _write(adv, [_advice("A", "BUY")])
        with open(adv, "a", encoding="utf-8") as handle:
            handle.write('{"verdict": "fav')
        _write(jnl, [_trade("A", "BUY")])
        result = sc.score(adv, jnl)
        assert result["advisory_unreadable"] == 1
        assert result["advisory_rows"] == 1

    def test_missing_files_do_not_crash(self, pairs):
        """An absent journal is a normal early state, not an error."""
        adv, _ = pairs
        _write(adv, [_advice("A", "BUY")])
        result = sc.score(adv, pairs[1])
        assert result["trade_rows"] == 0
        assert result["verdict"] == "INCONCLUSIVE"

    def test_json_output_is_machine_readable(self, pairs, capsys):
        import json as _json

        adv, jnl = pairs
        _write(adv, [_advice("A", "BUY", verdict="favour")] * 40)
        _write(jnl, [_trade("A", "BUY", "WIN", 1.0)] * 25)
        sc.main(["--advisories", str(adv), "--journal", str(jnl),
                 "--json"])
        payload = _json.loads(capsys.readouterr().out)
        assert payload["scorable_buckets"] == 1
        assert payload["verdict"] == "NO SPREAD - every scorable bucket drew the same stance"


class TestAgainstTheRealCorpus:
    def test_real_corpus_reads_without_error(self):
        """Whatever the verdict, the real files must parse and report."""
        result = sc.score()
        assert result["advisory_rows"] > 0
        assert isinstance(result["buckets"], list)
        if result["never_advised"]:
            assert result["rows_with_a_multiplier_above_one"] == 0
