"""Notification service: dedup, level normalization, backend isolation."""

from app.services.notification_service import (
    LogNotifier,
    NotificationService,
    TrayNotifier,
)


class CaptureBackend:
    def __init__(self):
        self.calls = []

    def deliver(self, title, message, level):
        self.calls.append((title, message, level))


class ExplodingBackend:
    def deliver(self, title, message, level):
        raise RuntimeError("boom")


def make_service():
    service = NotificationService()
    backend = CaptureBackend()
    service.add_backend(backend)
    return service, backend


def test_notify_delivers_and_returns_true():
    service, backend = make_service()
    assert service.notify("T", "M", "success") is True
    assert backend.calls == [("T", "M", "success")]


def test_dedup_suppresses_same_pair_within_window():
    service, backend = make_service()
    assert service.notify("T", "M") is True
    assert service.notify("T", "M") is False
    # A different message is a different alert.
    assert service.notify("T", "M2") is True
    assert len(backend.calls) == 2


def test_invalid_level_normalized_to_info():
    service, backend = make_service()
    service.notify("T", "M", "banana")
    assert backend.calls[0][2] == "info"


def test_backend_failure_does_not_break_delivery():
    service = NotificationService()
    good = CaptureBackend()
    service.add_backend(ExplodingBackend())
    service.add_backend(good)
    assert service.notify("T", "M") is True
    assert good.calls == [("T", "M", "info")]


def test_listener_receives_and_failure_isolated():
    service, _backend = make_service()
    seen = []
    service.add_listener(lambda t, m, l: seen.append((t, m, l)))
    service.add_listener(lambda t, m, l: 1 / 0)
    assert service.notify("T", "M", "warning") is True
    assert seen == [("T", "M", "warning")]


def test_log_notifier_writes_line(tmp_path):
    path = tmp_path / "notifications.log"
    notifier = LogNotifier(path)
    notifier.deliver("TITLE", "body", "critical")
    text = path.read_text(encoding="utf-8")
    assert "TITLE" in text and "body" in text and "CRITICAL" in text


def test_tray_notifier_safe_without_application():
    # No QApplication in tests: deliver must be a silent no-op.
    notifier = TrayNotifier()
    notifier.deliver("T", "M", "info")  # must not raise


def test_trade_closed_level_reflects_pnl():
    service, backend = make_service()

    class Pos:
        symbol = "BTCUSD"
        close_reason = "TAKE_PROFIT"
        realized_pnl = 12.5

    service.trade_closed(Pos())
    assert backend.calls[0][0] == "PAPER TRADE CLOSED"
    assert backend.calls[0][2] == "success"

    class Loser(Pos):
        realized_pnl = -3.0

    service.trade_closed(Loser())
    assert backend.calls[1][2] == "warning"
