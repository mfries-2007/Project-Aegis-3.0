"""The daily drawdown anchors must survive a process restart.

`build_state_from_balance` used to anchor every session at the CURRENT
balance: `peak_equity=balance, daily_start_equity=balance,
consecutive_losses=0`. Correct for a first boot, wrong for every boot
after one.

Because `check_daily_drawdown_limit` measures from `peak_equity`, a
restart mid-session re-based the day's high-water mark on whatever the
balance happened to be. A system 4.9% down against a 5% daily limit
would restart into 0% drawdown and trade freely -- the limit was only
ever enforced between restarts.

The day boundary is the other half of the contract. `peak_equity` is
the day's peak, not an all-time peak, so carrying yesterday's forward
would manufacture a drawdown out of nothing and refuse every order
tomorrow morning.
"""

import json

import pytest

from execution import risk_state_store as store
from execution.risk_gate import AccountStateProvider, RiskGate
from risk.risk_engine import (
    check_consecutive_loss_limit,
    check_daily_drawdown_limit,
)


@pytest.fixture()
def state_file(tmp_path, monkeypatch):
    """Redirect the store the way tests/conftest.py does in CI."""
    path = tmp_path / "execution" / "risk_state.json"
    monkeypatch.setattr(store, "RISK_STATE_PATH", path)
    return path


def _provider(balance=10_000.0, peak=None, start=None, losses=0):
    return AccountStateProvider(
        balance=balance,
        peak_equity=peak if peak is not None else balance,
        daily_start_equity=start if start is not None else balance,
        current_equity=balance,
        consecutive_losses=losses,
    )


def _gate(balance):
    gate = RiskGate()
    gate.load_state_from_balance(lambda: balance)
    return gate


class TestTheRestartCase:
    def test_the_peak_survives_a_restart(self, state_file):
        """THE case: a session 4% down must not restart into 0%."""
        store.record(_provider(balance=10_000.0, losses=3))
        gate = _gate(9_600.0)
        assert gate.state.peak_equity == 10_000.0
        assert gate.state.daily_start_equity == 10_000.0

    def test_the_drawdown_limit_still_bites_after_a_restart(self, state_file):
        """5% is the default cap; 4% down must pass, 6% must not."""
        store.record(_provider(balance=10_000.0))
        gate = _gate(9_400.0)          # 6% down
        assert gate.state.peak_equity == 10_000.0
        assert check_daily_drawdown_limit(
            9_400.0, gate.state.peak_equity, 0.05
        ) is False, (
            "a restart re-based the limit; a 6% drawdown passed a 5% cap"
        )

    def test_the_loss_streak_survives_a_restart(self, state_file):
        store.record(_provider(balance=10_000.0, losses=4))
        gate = _gate(10_000.0)
        assert gate.state.consecutive_losses == 4
        assert check_consecutive_loss_limit(
            gate.state.consecutive_losses, 5
        ) is True
        # And a fifth loss must still be enforceable, not reset.
        assert check_consecutive_loss_limit(5, 5) is False

    def test_a_first_boot_still_anchors_at_the_balance(self, state_file):
        """No file is the first-boot case, and must stay permissive."""
        gate = _gate(10_000.0)
        assert gate.state.peak_equity == 10_000.0
        assert gate.state.consecutive_losses == 0

    def test_a_higher_balance_raises_the_peak_not_lowers_it(self, state_file):
        """A stale LOW peak must never shrink a real drawdown."""
        store.record(_provider(balance=9_000.0))
        gate = _gate(10_000.0)
        assert gate.state.peak_equity == 10_000.0


class TestTheDayBoundary:
    def test_yesterdays_peak_is_discarded(self, state_file):
        """Otherwise tomorrow morning refuses every order."""
        store.save(
            peak_equity=10_000.0, daily_start_equity=10_000.0,
            consecutive_losses=3, path=state_file, day="19990101",
        )
        gate = _gate(10_100.0)
        assert gate.state.peak_equity == 10_100.0
        assert gate.state.consecutive_losses == 0

    def test_todays_peak_is_kept(self, state_file):
        from datetime import datetime, timezone

        today = datetime.now(timezone.utc).strftime("%Y%m%d")
        store.save(
            peak_equity=10_000.0, daily_start_equity=10_000.0,
            consecutive_losses=3, path=state_file, day=today,
        )
        gate = _gate(9_800.0)
        assert gate.state.peak_equity == 10_000.0
        assert gate.state.consecutive_losses == 3

    def test_restore_takes_the_max_of_stored_and_live(self, state_file):
        """Conservative in both directions: a lower stored peak must not
        be adopted, and a higher one must be."""
        store.save(peak_equity=8_000.0, daily_start_equity=8_000.0,
                   path=state_file)
        peak, start, losses = store.restore(10_000.0)
        assert peak == 10_000.0
        assert start == 10_000.0
        assert losses == 0


class TestFailsSafe:
    def test_a_corrupt_file_does_not_crash_a_session(self, state_file):
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text("{not json at all", encoding="utf-8")
        gate = _gate(10_000.0)
        assert gate.state.peak_equity == 10_000.0

    def test_a_corrupt_file_is_reported_not_silently_ignored(
        self, state_file, caplog
    ):
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text("}}}not json", encoding="utf-8")
        with caplog.at_level("ERROR", logger="aegis.risk"):
            store.load()
        assert any("unreadable" in r.message for r in caplog.records), (
            "a corrupt risk-state file was swallowed; the next session "
            "would silently start with no drawdown anchor"
        )

    @pytest.mark.parametrize("bad", ["-5", "0", "abc", None, float("nan")])
    def test_an_invalid_peak_is_ignored_per_field(self, state_file, bad):
        """One bad key must not discard a good streak alongside it."""
        state_file.parent.mkdir(parents=True, exist_ok=True)
        from datetime import datetime, timezone

        state_file.write_text(json.dumps({
            "day": datetime.now(timezone.utc).strftime("%Y%m%d"),
            "peak_equity": bad,
            "daily_start_equity": 10_000.0,
            "consecutive_losses": 2,
        }), encoding="utf-8")
        state = store.load()
        assert "peak_equity" not in state
        assert state["consecutive_losses"] == 2

    def test_a_non_object_file_is_ignored(self, state_file):
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text("[1, 2, 3]", encoding="utf-8")
        assert store.load() == {}

    def test_save_is_atomic_and_leaves_no_temp_files(self, state_file):
        assert store.save(peak_equity=10_000.0, path=state_file) is True
        leftovers = list(state_file.parent.glob(".risk_state-*"))
        assert leftovers == [], f"temp files left behind: {leftovers}"

    def test_save_failure_is_reported_not_raised(self, tmp_path):
        # A path whose parent is a FILE, not a directory: mkdir and every
        # write beneath it fail, which is the shape a real failure takes.
        blocker = tmp_path / "blocker"
        blocker.write_text("not a directory", encoding="utf-8")
        assert store.save(peak_equity=1.0, path=blocker / "x.json") is False


class TestRecording:
    def test_record_equity_persists_the_new_peak(self, state_file):
        provider = _provider(balance=10_000.0)
        provider.record_equity(10_500.0)
        assert provider.peak_equity == 10_500.0
        assert store.load(state_file)["peak_equity"] == 10_500.0

    def test_record_loss_then_win_persists_the_streak(self, state_file):
        provider = _provider()
        provider.record_loss()
        assert store.load(state_file)["consecutive_losses"] == 1
        provider.record_loss()
        provider.record_win()
        assert store.load(state_file)["consecutive_losses"] == 0

    def test_the_provider_persists_equity_the_gate_reads(self, state_file):
        """The production path is load_state_from_balance ->
        build_state_from_balance -> store.restore; record_equity
        persists the peak so a restart cannot reset it."""
        provider = _provider(balance=10_000.0)
        provider.record_equity(9_800.0)
        gate = _gate(9_800.0)
        assert gate.state.peak_equity == 10_000.0

    def test_a_persist_failure_never_raises(self, monkeypatch):
        """Losing the file must not stop a trade."""
        provider = _provider()
        monkeypatch.setattr(
            store, "record",
            lambda *a, **k: (_ for _ in ()).throw(RuntimeError("disk")),
        )
        assert provider._persist() is False