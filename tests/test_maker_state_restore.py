"""Restart recovery for maker rests.

The bug this locks shut: `_rests` is in-memory, so a restart forgot
every post-only order it had resting while the venue kept them live.
Nobody timed them out, nobody cancelled them when crossed, and the fill
arrived for a position nothing in the process had opened.

These are property tests over the journal replay, with the two
directions that matter stated explicitly:

  * an order whose last mention is a PLACED is restored -- this is the
    orphan case and it is the whole point;
  * an order with ANY later terminal mention is NOT restored -- replay
    that resurrects a filled or cancelled order causes a worse failure
    than the one being fixed.

Plus the honesty cases: a missing journal and a torn final line both
yield no live orders WITHOUT claiming to know there are none, because
"nothing is resting" and "we cannot tell" are different states.
"""

from __future__ import annotations

import json

import pytest

from execution.maker_state import (
    PLACED_EVENT,
    TERMINAL_EVENTS,
    replay_live_rests,
    restore_report,
)


def _write(tmp_path, rows, name="maker_events.jsonl"):
    path = tmp_path / name
    path.write_text(
        "".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8"
    )
    return path


def _placed(order_id="o1", symbol="BTCUSD", **kw):
    row = {
        "event": PLACED_EVENT, "symbol": symbol, "side": "BUY",
        "limit_price": 100.0, "order_id": order_id, "strategy": "FVG",
        "post_only": True,
    }
    row.update(kw)
    return row


def _terminal(order_id="o1", symbol="BTCUSD", event="REST_FILLED"):
    return {"event": event, "symbol": symbol, "order_id": order_id,
            "side": "BUY", "limit_price": 100.0}


class TestReplay:
    def test_trailing_placement_is_restored(self, tmp_path):
        path = _write(tmp_path, [_placed()])
        live = replay_live_rests(path)
        assert len(live) == 1
        assert live[0]["symbol"] == "BTCUSD"
        assert live[0]["order_id"] == "o1"
        assert live[0]["limit_price"] == 100.0

    def test_restored_entry_carries_what_check_rest_needs(self, tmp_path):
        path = _write(tmp_path, [_placed()])
        live = replay_live_rests(path)[0]
        for key in ("symbol", "side", "limit_price", "order_id", "strategy"):
            assert key in live, key

    def test_placement_then_fill_is_not_live(self, tmp_path):
        path = _write(tmp_path, [_placed(), _terminal(event="REST_FILLED")])
        assert replay_live_rests(path) == []

    @pytest.mark.parametrize("event", sorted(TERMINAL_EVENTS))
    def test_every_terminal_event_closes_its_order(self, tmp_path, event):
        path = _write(tmp_path, [_placed(), _terminal(event=event)])
        assert replay_live_rests(path) == [], (
            f"{event} leaves the order dead; replaying it would resurrect "
            f"a finished order and cancel an unrelated live one"
        )

    def test_terminal_only_matches_its_own_order(self, tmp_path):
        """Two symbols interleaved must not cancel each other."""
        path = _write(tmp_path, [
            _placed("o1", "BTCUSD"),
            _placed("o2", "ETHUSD"),
            _terminal("o1", "BTCUSD", "REST_FILLED"),
        ])
        live = replay_live_rests(path)
        assert [e["order_id"] for e in live] == ["o2"]

    def test_replacement_order_supersedes_the_first(self, tmp_path):
        """A later PLACED for a new id leaves both live only if no
        terminal closed the first -- one rest per symbol is the
        service's job to enforce, not the replay's to guess."""
        path = _write(tmp_path, [
            _placed("o1", "BTCUSD"),
            _terminal("o1", "BTCUSD", "REST_CANCELLED_TIMEOUT"),
            _placed("o2", "BTCUSD"),
        ])
        assert [e["order_id"] for e in replay_live_rests(path)] == ["o2"]

    def test_placement_without_order_id_is_not_live(self, tmp_path):
        """No venue id means nothing to reconcile or cancel later."""
        path = _write(tmp_path, [_placed(order_id=None)])
        assert replay_live_rests(path) == []

    def test_missing_file_is_empty_not_an_error(self, tmp_path):
        assert replay_live_rests(tmp_path / "nope.jsonl") == []

    def test_none_path_is_empty(self):
        assert replay_live_rests(None) == []


class TestHonesty:
    def test_torn_final_line_is_dropped_not_fatal(self, tmp_path):
        path = tmp_path / "j.jsonl"
        path.write_text(
            json.dumps(_placed()) + "\n" + '{"event": "REST_PLA',
            encoding="utf-8",
        )
        live = replay_live_rests(path)
        assert [e["order_id"] for e in live] == ["o1"], (
            "a half-written trailing line is the normal crash artifact; "
            "the completed placement before it still counts"
        )

    def test_corrupt_line_is_counted_not_hidden(self, tmp_path):
        path = tmp_path / "j.jsonl"
        path.write_text(
            json.dumps(_placed()) + "\nnot json at all\n", encoding="utf-8"
        )
        report = restore_report(path)
        assert report["unreadable"] == 1
        assert len(report["live"]) == 1

    def test_report_distinguishes_absent_from_empty(self, tmp_path):
        absent = restore_report(tmp_path / "nope.jsonl")
        empty = restore_report(_write(tmp_path, [], "empty.jsonl"))
        assert absent["exists"] is False
        assert empty["exists"] is True
        assert empty["rows"] == 0
        assert absent["live"] == empty["live"] == []

    def test_blank_lines_are_not_unreadable(self, tmp_path):
        path = tmp_path / "j.jsonl"
        path.write_text("\n\n" + json.dumps(_placed()) + "\n\n", encoding="utf-8")
        assert restore_report(path)["unreadable"] == 0


class TestTerminalVocabulary:
    def test_placed_is_not_terminal(self):
        assert PLACED_EVENT not in TERMINAL_EVENTS

    def test_the_events_that_imply_the_order_is_gone(self):
        """TAKER_FALLBACK and MISSED_OPPORTUNITY never say 'cancel', but
        both are written once the rest has resolved. Treating either as
        live would resurrect a dead order."""
        assert "TAKER_FALLBACK" in TERMINAL_EVENTS
        assert "MISSED_OPPORTUNITY" in TERMINAL_EVENTS