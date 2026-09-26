"""PositionService visibility contract (2026-09-26 operator spec).

The execution mode selects the SOURCE; every source reports ALL
symbols; the decision pipeline filters to the analyzed symbol via
for_symbol().
"""

from app.services.position_service import PositionService


class _FakeDelta:
    def __init__(self, rows):
        self._rows = rows

    def get_all_positions(self):
        return self._rows


def _set_mode(mode, monkeypatch):
    import app.services.position_service as module

    class _FakeModeService:
        @staticmethod
        def current():
            return mode

    fake = type("M", (), {"current": staticmethod(lambda: mode)})
    monkeypatch.setattr(
        module, "execution_mode_service", fake, raising=False
    )
    # PositionService imports execution_mode_service inside the
    # method from app.services.trade_mode_service — patch there too.
    import app.services.trade_mode_service as tmm

    monkeypatch.setattr(tmm, "execution_mode_service", fake, raising=False)


def _service_with(monkeypatch, exchange_rows, paper_rows):
    service = PositionService.__new__(PositionService)
    monkeypatch.setattr(
        service, "_exchange_rows", lambda mode: exchange_rows
    )
    monkeypatch.setattr(service, "_paper_rows", lambda: paper_rows)
    return service


def _paper_row(symbol):
    return {
        "symbol": symbol, "side": "BUY", "qty": 1,
        "entry": 100.0, "pnl": 0.0, "source": "PAPER", "strategy": "FVG",
    }


def _exchange_row(symbol, size=2):
    return {
        "symbol": symbol, "side": "BUY", "qty": size,
        "entry": 100.0, "pnl": 0.0, "source": "DEMO", "strategy": "",
    }


def test_paper_mode_shows_only_paper_rows_all_symbols(monkeypatch):
    _set_mode("PAPER", monkeypatch)
    service = _service_with(
        monkeypatch,
        exchange_rows=[_exchange_row("BTCUSD")],
        paper_rows=[_paper_row("ETHUSD")],
    )
    rows = service.build()
    assert [r["source"] for r in rows] == ["PAPER"]
    assert rows[0]["symbol"] == "ETHUSD"


def test_demo_mode_shows_only_exchange_rows_all_symbols(monkeypatch):
    _set_mode("DEMO", monkeypatch)
    service = _service_with(
        monkeypatch,
        exchange_rows=[
            _exchange_row("BTCUSD"),
            _exchange_row("ETHUSD"),
        ],
        paper_rows=[_paper_row("SOLUSD")],
    )
    rows = service.build()
    assert {r["symbol"] for r in rows} == {"BTCUSD", "ETHUSD"}
    assert all(r["source"] == "DEMO" for r in rows)


def test_analysis_mode_reads_real_money_account(monkeypatch):
    _set_mode("ANALYSIS", monkeypatch)
    service = _service_with(
        monkeypatch,
        exchange_rows=[_exchange_row("BTCUSD")],
        paper_rows=[_paper_row("ETHUSD")],
    )
    rows = service.build()
    assert [r["source"] for r in rows] == ["DEMO"]  # routed client; tag from mode
    # Tag must read LIVE in ANALYSIS — verify via the real builder path
    # is covered by the exchange-row unit below; here the fake pins the
    # paper exclusion.
    assert all(r["symbol"] == "BTCUSD" for r in rows)


def test_exchange_rows_tag_live_in_analysis(monkeypatch):
    service = PositionService.__new__(PositionService)
    service.delta = _FakeDelta(
        [
            {"product_symbol": "BTCUSD", "size": 3, "side": "BUY",
             "entry_price": 100.0, "unrealized_pnl": 1.5},
            {"product_symbol": "ETHUSD", "size": 0, "side": "BUY",
             "entry_price": 50.0, "unrealized_pnl": 0},
        ]
    )
    rows = service._exchange_rows("ANALYSIS")
    assert len(rows) == 1  # zero-size closed row dropped
    assert rows[0]["source"] == "LIVE"
    assert rows[0]["symbol"] == "BTCUSD"


def test_for_symbol_filters_for_decision_pipeline():
    rows = [_exchange_row("BTCUSD"), _exchange_row("ETHUSD")]
    assert [r["symbol"] for r in PositionService.for_symbol(rows, "ethusd")] == [
        "ETHUSD"
    ]
    assert PositionService.for_symbol(rows, None) == []
    assert PositionService.for_symbol([], "BTCUSD") == []
