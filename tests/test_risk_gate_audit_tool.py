"""Tests for the risk-gate audit tool.

The house rule for anything that reports on this codebase: a check that
cannot fail proves nothing. Every test here either drives the audit to a
red verdict or pins a specific named finding, so `FIT` in CI means the
caps are reachable rather than that the tool happened to return.
"""

import json
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from tools import risk_gate_audit as audit_mod

ROOT = Path(__file__).resolve().parent.parent


# -------------------------------------------------
# The audit passes today
# -------------------------------------------------

class TestCurrentTreeIsFit:
    def test_the_real_tree_audits_clean(self):
        result = audit_mod.audit()
        assert result["verdict"] == "FIT", (
            f"the audit reports {result['verdict']} on the current tree: "
            f"{result['problems']}"
        )

    def test_it_reports_the_three_aggregate_gates_by_name(self):
        result = audit_mod.audit()
        assert set(result["aggregate_gates"]) == {
            "max_notional", "max_open_positions", "correlation_exposure",
        }

    def test_reachability_is_proved_not_asserted(self):
        """The behavioural check must actually drive check_order and
        record the refusal reason, so a reviewer can see WHICH gate
        stopped the order rather than trusting a boolean."""
        cap = audit_mod.check_cap_reachable()
        assert cap["reachable"] is True
        assert "max_notional" in cap["with_source"]["reason"]

    def test_the_probe_would_breach_the_cap_it_probes(self):
        """Guards the fixture. If OPEN_NOTIONAL + probe_notional ever
        falls under the cap, the probe stops testing anything and
        check_cap_reachable would report a vacuous pass."""
        cap = audit_mod.check_cap_reachable()
        assert cap["open_notional"] + cap["probe_notional"] > \
            cap["max_notional"], (
            "the probe no longer breaches the cap; this audit is now "
            "testing nothing"
        )

    def test_a_gate_without_a_source_REFUSES_the_probe(self):
        """The baseline, now inverted by f9ca0b3.

        A gate with no position source no longer sizes an opening order
        at all -- it refuses before the caps are even consulted. So
        'without source' must refuse, and for the RIGHT reason: a
        refusal that happened to coincide with the cap would make the
        'with source' comparison meaningless.
        """
        cap = audit_mod.check_cap_reachable()
        assert cap["without_source"]["refused"] is True, (
            "a gate with no position source accepted an opening order; "
            "the aggregate caps are being read against a false flat"
        )
        assert "no position source attached" in cap["without_source"]["reason"]

    def test_freshness_is_checked(self):
        assert audit_mod.check_per_order_refresh()["per_order"] is True

    def test_the_control_order_is_measured_not_assumed(self):
        """The control must be a real measurement. Hardcoding it True
        would let a gate that refuses EVERY order report FIT, because
        the breach probe would never get a chance to run."""
        result = audit_mod.check_per_order_refresh()
        assert result["control_allowed"] is True, (
            f"the control order was refused with nothing open "
            f"({result.get('control_reason')}); this gate blocks all "
            f"trading and the audit should say so"
        )

    def test_a_gate_that_refuses_everything_is_unfit(self, monkeypatch):
        """A gate that blocks all orders is NOT evidence the cap works.
        Reported as its own finding so it cannot be read as a pass."""
        monkeypatch.setattr(
            audit_mod, "check_per_order_refresh",
            lambda: {
                "per_order": True, "reason": "risk gate failed: max_notional",
                "control_allowed": False,
                "control_reason": "risk gate failed: max_notional",
                "problems": ["an order was REFUSED with no open positions"],
            },
        )
        result = audit_mod.audit()
        assert result["verdict"] == "UNFIT"

    def test_every_entry_point_is_gated_or_safety_checked(self):
        entry = audit_mod.check_entry_points()
        assert entry["problems"] == []
        for name, info in entry["entry_points"].items():
            assert info["present"], f"{name} vanished; coverage list stale"
            assert info["gated"] or info["safety_checked"], (
                f"{name} reaches the venue unguarded"
            )

    def test_all_four_call_sites_attach_a_source(self):
        wiring = audit_mod.check_source_wiring()
        assert wiring["problems"] == []
        assert len(wiring["call_sites"]) == 4
        for name, info in wiring["call_sites"].items():
            assert info["attaches_source"], f"{name} attaches no source"


# -------------------------------------------------
# Falsifiability: the audit must be able to go red
# -------------------------------------------------

class TestItCanFail:
    def test_an_unreachable_cap_is_unfit(self, monkeypatch):
        """THE falsifiability test. A cap that cannot fire must produce
        UNFIT, or FIT means nothing."""
        def dead_cap():
            return {
                "reachable": False,
                "max_notional": 250.0,
                "probe_notional": 200.0,
                "open_notional": 200.0,
                "with_source": {"refused": False, "reason": None},
                "without_source": {"refused": False, "reason": None},
                "problems": ["a breach of max_notional is ACCEPTED"],
            }

        monkeypatch.setattr(audit_mod, "check_cap_reachable", dead_cap)
        result = audit_mod.audit()
        assert result["verdict"] == "UNFIT"
        assert "max_notional" in " ".join(result["problems"])

    def test_boottime_only_exposure_is_unfit(self, monkeypatch):
        monkeypatch.setattr(
            audit_mod, "check_per_order_refresh",
            lambda: {"per_order": False, "reason": None,
                     "control_allowed": True, "control_reason": None,
                     "problems": ["exposure read once at boot"]},
        )
        result = audit_mod.audit()
        assert result["verdict"] == "UNFIT"
        assert "boot" in " ".join(result["problems"])

    def test_a_missing_source_at_a_call_site_is_unfit(self, monkeypatch):
        monkeypatch.setattr(
            audit_mod, "check_source_wiring",
            lambda: {
                "call_sites": {"app/services/demo_trading_service.py": {
                    "present": True, "arms_gate": True,
                    "attaches_source": False}},
                "problems": ["arms a RiskGate without a position source"],
            },
        )
        result = audit_mod.audit()
        assert result["verdict"] == "UNFIT"

    def test_an_unguarded_entry_point_is_unfit(self, monkeypatch):
        monkeypatch.setattr(
            audit_mod, "check_entry_points",
            lambda: {
                "entry_points": {"place_market_order": {
                    "present": True, "gated": False,
                    "safety_checked": False}},
                "problems": ["place_market_order reaches the venue "
                             "unguarded"],
            },
        )
        result = audit_mod.audit()
        assert result["verdict"] == "UNFIT"

    def test_a_stale_coverage_list_is_itself_a_finding(self, monkeypatch):
        """If OrderManager loses a method the audit does not know
        about, that is a gap in the AUDIT, and must be reported rather
        than silently skipped."""
        monkeypatch.setattr(
            audit_mod, "ORDER_ENTRY_POINTS",
            ("place_limit_order", "place_market_order",
             "place_bracket_order", "close_position_market",
             "cancel_order", "cancel_all", "method_that_does_not_exist"),
        )
        result = audit_mod.check_entry_points()
        assert result["problems"], "a missing entry point went unreported"
        assert any("does not exist" in p for p in result["problems"])


# -------------------------------------------------
# Output contract
# -------------------------------------------------

class TestOutput:
    def test_render_names_the_verdict_and_the_caps(self):
        text = audit_mod.render(audit_mod.audit())
        assert "VERDICT" in text
        for name in ("max_notional", "max_open_positions",
                     "correlation_exposure"):
            assert name in text

    def test_render_does_not_overclaim(self):
        """The tool must not imply the limits are correct. That is a
        risk decision, and a green audit saying so would be the same
        class of error this tool exists to catch."""
        text = audit_mod.render(audit_mod.audit())
        assert "does not say the limits are" in text

    def test_json_mode_is_machine_readable(self):
        proc = subprocess.run(
            [sys.executable, "-X", "utf8", "tools/risk_gate_audit.py",
             "--json"],
            cwd=str(ROOT), capture_output=True, text=True, timeout=180,
        )
        assert proc.returncode == 0, proc.stderr
        payload = json.loads(proc.stdout)
        assert payload["verdict"] == "FIT"
        assert "revision" in payload
        assert payload["revision"]["spans_revisions"] is False

    def test_it_runs_from_the_command_line_and_exits_zero(self):
        """The interface a reviewer actually uses."""
        proc = subprocess.run(
            [sys.executable, "-X", "utf8", "tools/risk_gate_audit.py"],
            cwd=str(ROOT), capture_output=True, text=True, timeout=180,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert "VERDICT" in proc.stdout
        assert "REVISION INTEGRITY" in proc.stdout

    def test_an_exception_is_never_reported_as_a_pass(self):
        """A crash must exit non-zero. An audit that cannot run and
        returns 0 is worse than no audit."""
        import tools.risk_gate_audit as mod

        original = mod.audit
        try:
            mod.audit = lambda: (_ for _ in ()).throw(
                RuntimeError("simulated failure")
            )
            code = mod.main([])
        finally:
            mod.audit = original
        assert code == 2, "a failed audit run exited 0"


class TestInARealSubprocess:
    def test_the_tool_reports_unfit_against_a_broken_gate(self, tmp_path):
        """End to end, out of process: a copy of the repo whose risk gate
        has no position source must be reported UNFIT with exit 1.

        This is the check that makes the tool trustworthy to a reviewer
        who has not read the fix -- it demonstrates the failure, not
        just the success.
        """
        mini = tmp_path / "repo"
        mini.mkdir()
        # Minimal package skeleton: the audit imports these by name.
        for pkg in ("core", "decision", "execution", "risk", "tools",
                    "app", "app/services", "config"):
            (mini / pkg).mkdir(parents=True, exist_ok=True)
            (mini / pkg / "__init__.py").write_text("", encoding="utf-8")
        for name in ("core/paths.py",):
            (mini / name).write_text(
                "from pathlib import Path\n"
                "DATA_DIR = Path(__file__).resolve().parent.parent / 'data'\n",
                encoding="utf-8",
            )
        (mini / "core" / "revision_lock.py").write_text(
            (ROOT / "core" / "revision_lock.py").read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        (mini / "core" / "paths.py").write_text(
            "from pathlib import Path\n"
            "DATA_DIR = Path(__file__).resolve().parent.parent / 'data'\n",
            encoding="utf-8",
        )
        (mini / "config").mkdir(exist_ok=True)
        (mini / "config" / "__init__.py").write_text("", encoding="utf-8")
        # The sweep check drives the app-facing kill-switch service.
        (mini / "app" / "services" / "execution_safety_service.py").write_text(
            "import execution.safety as safety_module\n"
            "from execution.order_manager import resolve_product_ids\n"
            "from execution.safety import ExecutionSafety\n"
            "class ExecutionSafetyService:\n"
            "    def __init__(self):\n"
            "        self._safety = ExecutionSafety(component='app')\n"
            "        self._manager = None\n"
            "        self._last_engage_note = ''\n"
            "    def try_arm(self, reason=''):\n"
            "        return True, 'armed'\n"
            "    def set_manager(self, manager):\n"
            "        self._manager = manager\n"
            "    def is_engaged(self):\n"
            "        return safety_module.kill_switch_present()\n"
            "    def engage_kill_switch(self, reason=''):\n"
            "        safety_module.KILL_SWITCH_PATH.parent.mkdir(\n"
            "            parents=True, exist_ok=True)\n"
            "        safety_module.KILL_SWITCH_PATH.write_text('')\n"
            "        manager = self._manager\n"
            "        seen = []\n"
            "        for symbol in sorted(\n"
            "            resolve_product_ids(getattr(\n"
            "                getattr(manager, 'environment', None), 'env', None))):\n"
            "            manager.cancel_all(symbol)\n"
            "            seen.append(symbol)\n"
            "        return 'cancel-all sent for %d symbol(s)' % len(seen)\n"
            "execution_safety_service = ExecutionSafetyService()\n",
            encoding="utf-8",
        )

        # A gate that never refreshes: the pre-fix defect, reproduced.
        (mini / "execution" / "risk_gate.py").write_text(textwrap.dedent('''
            from dataclasses import dataclass, field

            @dataclass
            class RiskLimits:
                max_notional: float = 250.0
                max_open_positions: int = 99
                max_risk_per_trade: float = 0.02
                max_daily_drawdown: float = 0.05
                max_consecutive_losses: int = 5
                max_leverage: float = 1.0
                correlation_cluster: frozenset = field(
                    default_factory=lambda: frozenset({"BTCUSD", "ETHUSD"}))

            class RiskGateBlocked(RuntimeError):
                pass

            class OrderRiskRequest:
                def __init__(self, symbol=None, side=None, lots=None,
                             entry=None, stop_loss=None, leverage=None,
                             risk_per_trade_pct=None, reduce_only=False):
                    self.symbol = symbol
                    self.lots = lots
                    self.entry = entry
                    self.stop_loss = stop_loss

            class RiskGate:
                def __init__(self, limits=None, state=None):
                    self.limits = limits or RiskLimits()
                    self.state = state
                    self._position_source = None

                def load_state_from_balance(self, fn):
                    class S: pass
                    s = S()
                    s.balance = float(fn())
                    s.peak_equity = s.balance
                    s.daily_start_equity = s.balance
                    s.current_equity = s.balance
                    s.consecutive_losses = 0
                    s.open_positions = []          # never filled
                    self.state = s
                    return s

                def require_state(self):
                    return self.state

                def attach_position_source(self, source):
                    self._position_source = source

                def check_order(self, request):
                    # No refresh_positions(): the pre-fix shape.
                    notional = float(request.lots) * 1.0 * float(request.entry)
                    total = sum(float(p.get("notional", 0.0))
                                for p in self.state.open_positions)
                    if total + notional > self.limits.max_notional:
                        raise RiskGateBlocked("risk gate failed: max_notional")
                    return {"notional": notional}
        ''').lstrip(), encoding="utf-8")
        (mini / "execution" / "order_manager.py").write_text(
            "def resolve_product_ids(env):\n"
            "    return {'BTCUSD': 27, 'ETHUSD': 3136}\n"
            "class OrderManager:\n"
            "    def __init__(self, safety, env=None, client=None,\n"
            "                 risk_gate=None):\n"
            "        self.safety = safety\n"
            "        self._risk_gate = risk_gate\n"
            "    @property\n"
            "    def risk_gate(self):\n"
            "        return self._risk_gate\n"
            "    def attach_risk_gate(self, gate):\n"
            "        self._risk_gate = gate\n"
            "    def place_market_order(self):\n"
            "        return self.risk_gate.check_order(1)\n"
            "    def cancel_all(self, symbol, context=None):\n"
            "        return self.safety.check_order_allowed('cancel_all')\n",
            encoding="utf-8",
        )
        # The kill-switch checks need a real safety module. This one
        # blocks nothing, so the audit reports it as UNFIT -- which is
        # the outcome the surrounding assertions expect.
        (mini / "execution" / "safety.py").write_text(
            "from pathlib import Path\n"
            "KILL_SWITCH_PATH = Path('KILL_SWITCH')\n"
            "class ExecutionBlocked(RuntimeError):\n"
            "    pass\n"
            "def kill_switch_present():\n"
            "    return False\n"
            "class ExecutionSafety:\n"
            "    def __init__(self, component='x'):\n"
            "        self.component = component\n"
            "        self._armed = True\n"
            "    @property\n"
            "    def armed(self):\n"
            "        return self._armed\n"
            "    def arm(self, reason=''):\n"
            "        self._armed = True\n"
            "    def check_order_allowed(self, action, context=None):\n"
            "        return dict(context or {})\n",
            encoding="utf-8",
        )
        (mini / "tools" / "risk_gate_audit.py").write_text(
            (ROOT / "tools" / "risk_gate_audit.py").read_text(
                encoding="utf-8"
            ),
            encoding="utf-8",
        )

        proc = subprocess.run(
            [sys.executable, "-X", "utf8", "tools/risk_gate_audit.py"],
            cwd=str(mini), capture_output=True, text=True, timeout=180,
        )
        assert proc.returncode == 1, (
            f"a gate that cannot enforce must exit 1, got "
            f"{proc.returncode}:\n{proc.stdout}\n{proc.stderr}"
        )
        assert "VERDICT       UNFIT" in proc.stdout
        assert "ACCEPTED (cap dead)" in proc.stdout
        assert "max_notional" in proc.stdout

class TestKillSwitchChecks:
    def test_every_place_path_is_blocked_and_the_sweep_survives(self):
        """The switch stops NEW risk; cancelling REMOVES it, and the
        sweep has to be able to run. Measured on the venue 2026-10-16:
        the engage path writes the file before it sweeps, so a blocked
        cancel made the sweep impossible and left a resting order live
        while the note claimed the sweep had been sent."""
        result = audit_mod.check_kill_switch_blocks_every_path()
        assert result["problems"] == []
        for name in ("place_limit_order", "place_market_order",
                     "place_bracket_order", "close_position_market"):
            info = result["entry_points"][name]
            assert info["blocked"] is True, (
                f"{name} was not blocked by the kill switch: "
                f"{info['reason'][:80]}"
            )
        for name in ("cancel_order", "cancel_all"):
            info = result["entry_points"][name]
            assert info["blocked"] is False, (
                f"{name} was refused by the kill switch, so the sweep "
                f"cannot run: {info['reason'][:120]}"
            )

    def test_the_probes_never_reach_the_network(self):
        """An audit that could place a real order would be a spectacular
        way to discover the kill switch is broken."""
        client = audit_mod._NoNetworkClient()
        with pytest.raises(AssertionError, match="network request"):
            client.get("/v2/orders")
        with pytest.raises(AssertionError):
            client.post("/v2/orders")

    def test_engaging_cancels_resting_orders_per_symbol(self):
        result = audit_mod.check_kill_switch_cancels_resting_orders()
        assert result["problems"] == []
        assert result["cancel_calls"], "no symbol was cancelled"
        assert None not in result["cancel_calls"]

    def test_nothing_can_auto_clear_the_switch(self):
        result = audit_mod.check_kill_switch_has_no_autoclear()
        assert result["offenders"] == []

    def test_the_audit_still_passes_as_a_whole(self):
        assert audit_mod.audit()["verdict"] == "FIT"

    def test_kill_switch_sections_are_rendered(self):
        text = audit_mod.render(audit_mod.audit())
        assert "KILL SWITCH" in text
        assert "place_market_order" in text
        assert "resting-order sweep" in text
