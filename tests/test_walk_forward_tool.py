"""Tests for tools/walk_forward_validation.py — the DISJOINT-fold contract.

Why these exist
---------------
The tool originally passed each fold a growing PREFIX of the archive
(`candles[:stop]`) and then counted every trade that run produced.
Fold 2 therefore re-counted all of fold 1's trades. The four reported
samples were nested, not independent, and `_pool` summed them into a
headline sample that counted the same trades two to three times.

The BTC swing Donchian run reported "pooled n=75, PF 1.417, 3/4 folds
clear 1.2 — SURVIVES" from per-fold counts 8, 17, 21, 29. Those are
exactly the nested-prefix counts of a single 29-trade sample: 29 real
trades, reported four times over. The gate that cleared the strategy
was computed on overlapping windows — the precise failure this tool
exists to catch, committed by the tool itself.

These tests pin two separate properties, because they can break
independently: the SEGMENTS handed to the engine must not overlap, and
the TRADES counted in each fold must not either.
"""

from __future__ import annotations

import pytest

from tools import walk_forward_validation as wfv


def _candles(count, step=60):
    """Minimal candle list with epoch `time` fields."""
    return [
        {"time": 1_700_000_000 + i * step, "close": 100.0 + i}
        for i in range(count)
    ]


class TestInWindow:
    def test_keeps_only_trades_opened_inside_the_window(self):
        trades = [
            {"opened_at": 100, "pnl": 1.0},
            {"opened_at": 200, "pnl": -1.0},
            {"opened_at": 300, "pnl": 1.0},
        ]
        kept = wfv._in_window(trades, 150, 250)
        assert [t["opened_at"] for t in kept] == [200]

    def test_bounds_are_inclusive(self):
        trades = [{"opened_at": 100}, {"opened_at": 200}]
        assert len(wfv._in_window(trades, 100, 200)) == 2

    def test_trade_without_timestamp_is_dropped_not_kept(self):
        # A fold that cannot place a trade in time cannot claim it.
        # Keeping it would silently re-introduce the double count.
        assert wfv._in_window([{"pnl": 1.0}], 0, 10) == []

    def test_missing_window_bounds_pass_through(self):
        trades = [{"opened_at": 5}]
        assert wfv._in_window(trades, None, None) == trades


class TestFoldsAreDisjoint:
    def _capture(self, monkeypatch, total=800, folds=4, warmup=100):
        """Run walk_forward against a fake engine; return the segments."""
        seen = []

        def fake_run(segment, symbol, mode, balance):
            seen.append([c["time"] for c in segment])
            # One trade per 200 candles of segment, stamped with the
            # candle time so _in_window has something real to filter.
            trades = []
            for i in range(200, len(segment), 200):
                trades.append(
                    {
                        "opened_at": segment[i]["time"],
                        "strategy": "Donchian Breakout",
                        "pnl": 1.0 if i % 400 == 200 else -1.0,
                    }
                )
            return {"completed_trades": trades}

        monkeypatch.setattr(wfv, "_run", fake_run)
        results = wfv.walk_forward(
            "BTCUSD", "SWING", "Donchian Breakout",
            _candles(total), folds, 10000.0, warmup,
        )
        return seen, results

    def test_segments_do_not_overlap(self, monkeypatch):
        seen, _ = self._capture(monkeypatch)
        for (a, b) in zip(seen, seen[1:]):
            assert max(a) < min(b), (
                "consecutive folds share candle times: the engine is "
                "re-scoring history an earlier fold already scored"
            )

    def test_no_candle_is_scored_twice(self, monkeypatch):
        seen, _ = self._capture(monkeypatch)
        flat = [t for seg in seen for t in seg]
        assert len(flat) == len(set(flat))

    def test_total_scored_work_is_folds_times_span(self, monkeypatch):
        # 800 candles / 4 folds = 200 per fold. The nested-prefix
        # version scored 200+400+600+800 = 2000.
        seen, _ = self._capture(monkeypatch)
        assert [len(s) for s in seen] == [200, 200, 200, 200]

    def test_warmup_is_included_in_the_segment_but_excluded_from_counts(
        self, monkeypatch
    ):
        # Each fold needs its own prior history so its indicators are
        # warm, but trades opened inside that warm-up are not the
        # fold's sample.
        seen, results = self._capture(monkeypatch, total=800, warmup=100)
        assert all(len(s) == 200 for s in seen)
        assert all(r["scored_candles"] == 100 for r in results)

    def test_pooled_count_equals_distinct_trades_not_their_sum(
        self, monkeypatch
    ):
        seen, results = self._capture(monkeypatch, total=800, warmup=100)
        pooled = wfv._pool(results)
        # Every fake trade is unique per segment, so the honest total is
        # the number of trades actually opened in scored windows.
        honest = sum(r["trades"] for r in results)
        assert pooled["trades"] == honest
        # The bug: pooled was the sum of nested counts, which exceeded
        # the number of distinct candles ever scored.
        assert pooled["trades"] <= len(set(t for s in seen for t in s))


class TestVerdictStillGates:
    def test_too_few_trades_is_inconclusive(self):
        rows = [
            {"trades": 3, "wins": 2, "win_rate": 66.7,
             "profit_factor": 2.0, "net_pnl": 30.0},
        ]
        call, why, _ = wfv.verdict(rows)
        assert call == "INCONCLUSIVE"
        assert str(wfv.MIN_TRADES) in why

    def test_pooled_loss_fails_even_when_a_fold_wins(self):
        # Fold 1 is spectacular and fold 2 loses three times as much, so
        # pooling gross win/loss (never averaging PFs) must say FAILS.
        rows = [
            {"trades": 20, "wins": 19, "win_rate": 95.0,
             "profit_factor": 9.0, "net_pnl": 900.0},
            {"trades": 20, "wins": 1, "win_rate": 5.0,
             "profit_factor": 0.1, "net_pnl": -1500.0},
        ]
        call, why, _ = wfv.verdict(rows)
        assert call == "FAILS"
        assert str(wfv.MIN_PF) in why

    def test_a_big_winner_does_not_rescue_a_mild_aggregate_loss(self):
        # The trap _pool exists for: one 3-trade fold at PF 9 must not
        # launder a 40-trade sample that is underwater.
        rows = [
            {"trades": 3, "wins": 3, "win_rate": 100.0,
             "profit_factor": 9.0, "net_pnl": 300.0},
            {"trades": 40, "wins": 15, "win_rate": 37.5,
             "profit_factor": 0.9, "net_pnl": -100.0},
        ]
        call, _, _ = wfv.verdict(rows)
        assert call in {"FAILS", "INCONSISTENT"}
        assert call != "SURVIVES"

    def test_one_strong_fold_is_inconsistent_not_a_pass(self):
        rows = [
            {"trades": 20, "wins": 19, "win_rate": 95.0,
             "profit_factor": 9.0, "net_pnl": 900.0},
            {"trades": 20, "wins": 9, "win_rate": 45.0,
             "profit_factor": 0.9, "net_pnl": -10.0},
            {"trades": 20, "wins": 9, "win_rate": 45.0,
             "profit_factor": 0.9, "net_pnl": -10.0},
            {"trades": 20, "wins": 9, "win_rate": 45.0,
             "profit_factor": 0.9, "net_pnl": -10.0},
        ]
        call, why, _ = wfv.verdict(rows)
        assert call == "INCONSISTENT"
        assert "1 of 4" in why


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
