"""
Demo-account automation (Phases.md Step A+ / Phase 12 rehearsal).

Routes execution-ready strategy decisions into REAL demo-account
orders on Delta's testnet: risk-gated market entry (1 lot), then the
confirmed bracket attach (TP/SL onto the open position). Virtual
funds only — the environment layer hard-refuses live regardless.

Safety model, in order:
- The user must set AEGIS_EXEC_ARMED=1 AND toggle DEMO: ON in the UI.
  Both are required every time; nothing auto-reenables.
- The kill-switch file blocks everything instantly.
- The risk gate (sizing + drawdown/streak/correlation/notional) runs
  on every order before send — fail-closed.
- A product with an untracked open position is never traded (the
  service manages only positions it opened itself this session).
- Max trades per session cap; every attempt/fill lands in the
  hash-chained execution event journal.
"""

import json
import os
import threading
from datetime import datetime, timezone

from app.services.execution_safety_service import execution_safety_service
from core.paths import DATA_DIR

DEMO_TRADES_PATH = DATA_DIR / "execution" / "demo_trades.jsonl"
MAX_TRADES_PER_SESSION = 5


class DemoTradingService:
    """Demo-mode automation: decisions -> testnet orders (virtual funds)."""

    def __init__(self):
        self._enabled = False
        self._manager = None
        self._trades_today = 0
        self._day = ""
        self._tracked_symbol = None
        self._lock = threading.Lock()

    # -------------------------------------------------
    # Switches
    # -------------------------------------------------

    def set_enabled(self, enabled: bool) -> str:
        """Toggle DEMO mode. Refuses when the layer is not armed."""
        if enabled:
            if not execution_safety_service.is_armed():
                note = (
                    "DEMO refused: execution layer is not armed. Set "
                    "AEGIS_EXEC_ARMED=1 and press ARM first."
                )
                print(note)
                return note
            if execution_safety_service.is_engaged():
                note = "DEMO refused: kill switch is engaged."
                print(note)
                return note
        self._enabled = bool(enabled)
        note = f"DEMO automation {'ENABLED' if self._enabled else 'DISABLED'}"
        print("=" * 60)
        print(note, "(testnet demo account, virtual funds)")
        print("=" * 60)
        return note

    def is_enabled(self):
        return self._enabled

    def set_manager(self, manager):
        """Test seam; production resolves lazily via the safety service."""
        self._manager = manager

    def _get_manager(self):
        if self._manager is None:
            # Demo automation IS the testnet rehearsal: pin the
            # environment here so the always-on boot path works without
            # the operator remembering AEGIS_EXEC_ENV (2026-09-28 canary:
            # OrderManager raised ExecutionConfigError at the first
            # qualifying tick because nothing set the env var).
            os.environ.setdefault("AEGIS_EXEC_ENV", "testnet")
            from execution.order_manager import OrderManager

            from execution.risk_gate import RiskGate

            manager = OrderManager(execution_safety_service._safety)
            gate = RiskGate()
            # Demo-rehearsal floor: on the ~$10 testnet wallet, 1% risk
            # ($0.10) can never fund one BTC/ETH lot at realistic stop
            # distances ($0.30-0.50), so pure risk-sizing refuses every
            # autopilot order (93 RISK_REFUSED rows on 2026-10-02 with
            # zero fills). The gate may fall back to the requested lot
            # when one-lot risk stays within 10% of wallet balance —
            # a capped, survivable rehearsal of the real order path.
            # Live money never sets this attribute, so its sizing is
            # untouched (pure risk-based, fail-closed).
            gate.min_risk_fraction = 0.10
            try:
                gate.load_state_from_balance(self._wallet_balance_fn())
            except Exception as error:  # noqa: BLE001
                raise RuntimeError(
                    f"demo gate could not read wallet balance: {error}"
                )
            manager.attach_risk_gate(gate)
            self._manager = manager
        return self._manager

    def _wallet_balance_fn(self):
        from exchange.client import ExchangeClient

        client = ExchangeClient()
        client.base_url = self._testnet_base()
        client.api_key = os.environ.get("DELTA_TESTNET_API_KEY", "")
        client.api_secret = os.environ.get("DELTA_TESTNET_API_SECRET", "")

        def read():
            payload = client.get("/v2/wallet/balances") or {}
            rows = payload.get("result") or []
            for row in rows:
                code = str(
                    row.get("asset_symbol") or row.get("asset") or ""
                ).upper()
                if code in ("USD", "USDT"):
                    return float(row.get("available_balance") or 0.0)
            return 0.0

        return read

    def _testnet_base(self):
        from execution.config import TESTNET_BASE_URL

        return TESTNET_BASE_URL

    def testnet_client(self):
        """Signed testnet client (demo credentials) for read paths.

        The sanctioned testnet-access owner: other services ask this
        service instead of importing the execution layer directly
        (architecture guard, Phase 12).
        """
        from exchange.client import ExchangeClient

        client = ExchangeClient()
        client.base_url = self._testnet_base()
        client.api_key = os.environ.get("DELTA_TESTNET_API_KEY", "")
        client.api_secret = os.environ.get("DELTA_TESTNET_API_SECRET", "")
        return client

    def testnet_product_ids(self):
        """Symbol -> product_id map for the testnet environment
        (dynamic, process-cached via the order manager resolver)."""
        from execution.order_manager import resolve_product_ids

        return resolve_product_ids("testnet") or {}

    # -------------------------------------------------
    # The tick (called beside paper automation)
    # -------------------------------------------------

    def tick(self, decision):
        """
        One automation pass. Returns a note dict or None. Every path
        is exception-safe: a demo problem must never break analysis.
        Also drives the close recorder (execution.demo_recorder) so
        fills — manual and automated alike — land in the learning feed,
        and the maker rest/replace loop when the experiment is on
        (AEGIS_MAKER_ENTRY=1; docs/MAKER_ENTRY_EXPERIMENT.md Stage 1).
        """
        self._poll_recorder()
        maker_note = self._maker_tick(decision)
        if not self._enabled:
            return maker_note
        if not execution_safety_service.is_armed():
            self._enabled = False
            return {"status": "disabled", "reason": "layer disarmed"}
        if execution_safety_service.is_engaged():
            self._enabled = False
            return {"status": "disabled", "reason": "kill switch"}
        symbol = decision.get("symbol")
        if not symbol:
            return None
        with self._lock:
            try:
                return self._tick_locked(decision, symbol)
            except Exception as error:  # noqa: BLE001
                print("[DEMO AUTOMATION]", error)
                return {"status": "error", "reason": str(error)}

    def _tick_locked(self, decision, symbol):
        if self._trades_today >= MAX_TRADES_PER_SESSION:
            return {
                "status": "skipped",
                "reason": "session trade cap reached",
            }
        if self._day != datetime.now(timezone.utc).strftime("%Y%m%d"):
            self._day = datetime.now(timezone.utc).strftime("%Y%m%d")
            self._trades_today = 0
        if self._tracked_symbol and self._tracked_symbol != symbol:
            return {
                "status": "skipped",
                "reason": f"managing open demo position on {self._tracked_symbol}",
            }

        manager = self._get_manager()
        client = manager.client
        product_id = manager._product_id(symbol)

        position = self._read_position(client, product_id)
        if position and position.get("size", 0) > 0:
            if not self._tracked_symbol:
                return {
                    "status": "skipped",
                    "reason": (
                        "untracked position exists on demo account "
                        f"({position.get('size')} lots); close it first"
                    ),
                }
            # Our own position: exits ride on the attached bracket legs.
            return {"status": "managing", "symbol": symbol}

        if not decision.get("execution_ready") and not decision.get(
            "trade_management"
        ):
            return None  # not an actionable decision; stay silent

        entry = float(
            decision.get("entry")
            or (decision.get("levels") or {}).get("entry")
            or 0
        )
        stop_loss = float(
            decision.get("stop_loss")
            or (decision.get("levels") or {}).get("stop_loss")
            or 0
        )
        take_profit = float(
            decision.get("take_profit")
            or (decision.get("levels") or {}).get("take_profit")
            or 0
        )
        if entry <= 0 or stop_loss <= 0:
            return {"status": "skipped", "reason": "decision lacks levels"}

        side = str(
            decision.get("side")
            or decision.get("direction")
            or "BUY"
        ).upper()
        entry_result = manager.place_market_order(
            symbol,
            side,
            1,
            entry=entry,
            stop_loss=stop_loss,
            risk_per_trade_pct=0.01,
            context={"automation": "demo", "strategy": decision.get("strategy")},
        )
        self._trades_today += 1
        self._tracked_symbol = symbol
        # The recorder tracks this position so its close (fill or
        # manual) lands in the learning feed with corrected money math.
        try:
            from execution.demo_recorder import demo_recorder

            demo_recorder.register_entry(
                manager._product_id(symbol),
                symbol,
                side,
                1,
                entry_price=entry,
                strategy=decision.get("strategy"),
            )
        except Exception as error:  # noqa: BLE001
            print("[DEMO AUTOMATION] recorder register failed:", error)
        self._record(
            {
                "event": "ENTRY",
                "symbol": symbol,
                "side": side,
                "order_id": entry_result.get("order_id"),
                "state": entry_result.get("state"),
                "strategy": decision.get("strategy"),
                "entry": entry,
                "stop_loss": stop_loss,
                "take_profit": take_profit,
            }
        )
        self._notify(
            f"DEMO ENTRY {symbol} {side} 1 lot "
            f"(order {entry_result.get('order_id')})"
        )

        # Bracket attach (schema confirmed on testnet; attaches to the
        # just-opened position). Failure to attach leaves the position
        # with a manual exit — loud notification, never silent.
        if take_profit > 0:
            try:
                manager.place_bracket_order(
                    symbol,
                    "SELL" if side == "BUY" else "BUY",
                    1,
                    limit_price=entry,
                    take_profit_price=take_profit,
                    stop_loss_price=stop_loss,
                    confirm_bracket=True,
                    context={"automation": "demo_bracket"},
                )
                self._record(
                    {
                        "event": "BRACKET",
                        "symbol": symbol,
                        "take_profit": take_profit,
                        "stop_loss": stop_loss,
                    }
                )
                self._notify(
                    f"DEMO BRACKET {symbol}: TP {take_profit} / SL {stop_loss}"
                )
            except Exception as error:  # noqa: BLE001
                self._notify(
                    f"DEMO bracket attach failed on {symbol}: {error}",
                    "warning",
                )

        return {"status": "entered", "symbol": symbol, "side": side}

    def _poll_recorder(self):
        """One close-detection pass. Failure never breaks the tick."""
        try:
            from execution.demo_recorder import demo_recorder

            demo_recorder.poll()
        except Exception as error:  # noqa: BLE001
            print("[DEMO RECORDER]", error)

    def _maker_tick(self, decision):
        """Maker rest/replace lifecycle (Stage 1 trial). Off unless
        AEGIS_MAKER_ENTRY=1; a failure never breaks the demo tick."""
        try:
            from app.services.maker_rest_service import (
                maker_rest_service,
            )

            return maker_rest_service.on_decision(decision)
        except Exception as error:  # noqa: BLE001
            print("[MAKER REST]", error)
            return None

    def recorder_state(self):
        """Tracked demo positions for UI panels (read-only facade over
        the execution-layer recorder)."""
        try:
            from execution.demo_recorder import demo_recorder

            return demo_recorder.tracked_products()
        except Exception:  # noqa: BLE001
            return {}

    # -------------------------------------------------
    # Helpers
    # -------------------------------------------------

    def _read_position(self, client, product_id):
        try:
            payload = client.get(
                "/v2/positions", params={"product_id": product_id}
            )
        except RuntimeError:
            return None
        raw = (payload or {}).get("result")
        if isinstance(raw, dict):
            size = abs(float(raw.get("size") or 0))
            return {"size": size, "entry_price": raw.get("entry_price")}
        for row in raw or []:
            if abs(float(row.get("size") or 0)) > 0:
                return {"size": abs(float(row["size"]))}
        return {"size": 0}

    def _record(self, payload):
        try:
            DEMO_TRADES_PATH.parent.mkdir(parents=True, exist_ok=True)
            row = {
                "at": datetime.now(timezone.utc).isoformat(
                    timespec="seconds"
                ),
                **payload,
            }
            with open(DEMO_TRADES_PATH, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(row, sort_keys=True) + "\n")
        except OSError as error:
            print("[DEMO AUTOMATION] record failed:", error)

    def _notify(self, message, level="info"):
        print("[DEMO]", message)
        try:
            from app.services.notification_service import (
                notification_service,
            )

            notification_service.automation_event(message, level)
        except Exception:  # noqa: BLE001
            pass


demo_trading_service = DemoTradingService()
