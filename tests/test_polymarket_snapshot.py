"""Polymarket snapshot tool: parse/append logic with the network mocked."""

import json

import pytest
import requests

from tools import polymarket_snapshot as ps


class _FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


def _event(title="Will BTC reach 100k?", question="Will Bitcoin reach $100,000?",
           yes="0.25", no="0.75", closed=False, slug="btc-100k-sep"):
    return {
        "title": title,
        "markets": [
            {
                "question": question,
                "slug": slug,
                "outcomes": '["Yes", "No"]',
                "outcomePrices": f'["{yes}", "{no}"]',
                "endDate": "2026-10-01T04:00:00Z",
                "liquidityNum": 12345.6,
                "active": True,
                "closed": closed,
            }
        ],
    }


def test_snapshot_flattens_events_and_prices(monkeypatch):
    monkeypatch.setattr(
        ps, "fetch_crypto_events", lambda **kw: [_event()]
    )
    records = ps.snapshot()
    assert len(records) == 1
    rec = records[0]
    assert rec["yes_price"] == 0.25
    assert rec["no_price"] == 0.75
    assert rec["spread"] == 0.5
    assert rec["event"].startswith("Will BTC")
    assert "captured_at" in rec


def test_snapshot_skips_closed_markets(monkeypatch):
    monkeypatch.setattr(
        ps, "fetch_crypto_events",
        lambda **kw: [_event(closed=True), _event(slug="open-one")]
    )
    records = ps.snapshot()
    assert [r["slug"] for r in records] == ["open-one"]


def test_snapshot_keeps_unparseable_prices_but_strips_them(monkeypatch):
    broken = _event()
    broken["markets"][0]["outcomePrices"] = "not-json"
    monkeypatch.setattr(
        ps, "fetch_crypto_events", lambda **kw: [broken]
    )
    records = ps.snapshot()
    assert records and "yes_price" not in records[0]
    assert records[0]["question"]


def test_append_records_writes_jsonl(tmp_path):
    out = tmp_path / "snap.jsonl"
    ps.append_records(
        [{"slug": "a", "yes_price": 0.1}, {"slug": "b"}], out
    )
    lines = out.read_text(encoding="utf-8").strip().splitlines()
    assert [json.loads(x)["slug"] for x in lines] == ["a", "b"]


def test_main_returns_1_on_request_failure(monkeypatch, tmp_path):
    def boom(**kw):
        raise requests.ConnectionError("no network")

    monkeypatch.setattr(ps, "fetch_crypto_events", boom)
    rc = ps.main(["--output", str(tmp_path / "x.jsonl")])
    assert rc == 1


def test_main_happy_path_writes_output(monkeypatch, tmp_path):
    monkeypatch.setattr(
        ps, "fetch_crypto_events", lambda **kw: [_event()]
    )
    out = tmp_path / "snap.jsonl"
    rc = ps.main(["--output", str(out)])
    assert rc == 0
    assert "yes_price" in out.read_text(encoding="utf-8")
