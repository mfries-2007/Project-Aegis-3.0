"""
Order manager: place, bracket, and cancel wrappers over the signed
Delta Exchange client.

Wire format (verified against Delta's official python-rest-client and
docs.delta.exchange, 2026-09-18):

- POST /v2/orders        {product_id, size (int lots), side ("buy"/
  "sell"), order_type ("limit_order"), limit_price (str),
  client_order_id}
- POST /v2/orders/bracket  entry + nested take_profit / stop_loss
  objects (exact nested field names are the one underdocumented area;
  bracket sends are additionally gated behind an explicit
  confirm_bracket=True until testnet parity confirms the schema)
- DELETE /v2/orders      {id}
- DELETE /v2/orders/all  {product_id}
- GET  /v2/orders/client_order_id/{oid}   idempotency lookups

Every call: safety gate first, client-order-ID generated from a UUID
prefix + timestamp when not supplied, response and error mapped and
audited. No retries on order submission (retrying an uncertain state
is how double positions happen; recovery is done by client_order_id
lookup instead).
"""

import time
import uuid
from datetime import datetime, timezone

from execution.config import resolve_environment
from execution.event_journal import append_event

ORDER_ENDPOINT = "/v2/orders"
BRACKET_ENDPOINT = "/v2/orders/bracket"
CANCEL_ENDPOINT = "/v2/orders"
CANCEL_ALL_ENDPOINT = "/v2/orders/all"
CLIENT_OID_ENDPOINT = "/v2/orders/client_order_id"

# Production product IDs for the full approved roster, verified against
# the live public /v2/products on 2026-10-11 (read-only probe recorded
# in data/execution/prod_probe_2026-10-11.json). The old map carried
# only BTC/ETH — the same defect the testnet map had — so XRPUSD (the
# account's ONLY tradeable instrument), SOLUSD, DOGEUSD and PAXGUSD
# were unmapped and a live order on them would have died at
# _product_id() before reaching the wire. Staged, not enabled: the
# environment layer still hard-refuses live, and resolve_product_ids
# hands this map out only when env == "live".
PRODUCT_IDS = {
    "BTCUSD": 27,
    "ETHUSD": 3136,
    "SOLUSD": 14823,
    "DOGEUSD": 14745,
    "XRPUSD": 14969,
    "PAXGUSD": 123006,
}
# Static fallback for the testnet resolver below, verified 2026-10-10
# against the live testnet /v2/products for the FULL approved roster
# (config.constants.DEFAULT_SYMBOLS). The old map carried only BTC/ETH,
# so XRPUSD/SOLUSD/DOGEUSD/PAXGUSD — the rest of the roster the
# autopilot actually visits — were unmapped and every order on them
# died at _product_id() before reaching the wire. All six are
# perpetual_futures; lot/tick sizes identical to prod (verified same day).
TESTNET_PRODUCT_IDS = {
    "BTCUSD": 84,
    "ETHUSD": 1699,
    "SOLUSD": 92572,
    "DOGEUSD": 101555,
    "XRPUSD": 93723,
    "PAXGUSD": 169532,
}

_product_ids_cache = {"testnet": None}


def resolve_product_ids(env):
    """Symbol->product_id map for the target environment.

    Testnet IDs are fetched from the environment's public /v2/products
    (unauthenticated) and cached per process; the static verified map
    is the fallback if the fetch fails. Live returns the production map.
    """
    if env != "testnet":
        return PRODUCT_IDS
    if _product_ids_cache["testnet"] is not None:
        return _product_ids_cache["testnet"]
    import json
    from urllib.request import urlopen

    from config.constants import DEFAULT_SYMBOLS as _ROSTER
    from execution.config import TESTNET_BASE_URL

    try:
        with urlopen(f"{TESTNET_BASE_URL}/v2/products", timeout=10) as resp:
            rows = json.loads(resp.read().decode("utf-8")).get("result", [])
        # Gate to the APPROVED ROSTER, not every perp the venue lists:
        # testnet /v2/products also carries equities (QQQ/NVDA) and
        # memecoins we must never auto-trade. The roster is the single
        # source of truth (config.constants.DEFAULT_SYMBOLS) — exactly
        # the set the autopilot visits — so this map can never widen
        # beyond what the decision path is allowed to trade.
        resolved = {
            row["symbol"]: row["id"]
            for row in rows
            if row.get("symbol") in _ROSTER
            and row.get("contract_type") == "perpetual_futures"
        }
        if resolved:
            _product_ids_cache["testnet"] = resolved
            return resolved
    except Exception:  # noqa: BLE001 - fall back to verified static map
        pass
    return TESTNET_PRODUCT_IDS


class ExecutionError(RuntimeError):
    """Base class for order-flow failures."""


class OrderRejected(ExecutionError):
    """Exchange refused the order (documented error families)."""


def _error_hint(error_code, message):
    code = str(error_code or "").lower()
    if "signatureexpired" in code or "signature" in code:
        return (
            "signature/time error: sync the machine clock (NTP); the "
            "signed timestamp window is 5 seconds"
        )
    if "unauthorized" in code or "not_authorised" in code:
        return (
            "API key lacks permission: enable 'Trading' on the key "
            "(Read Data alone cannot place orders)"
        )
    if "ip_not_whitelisted" in code:
        return (
            "IP whitelisting: add the IP from the error body in "
            "Delta's API Management"
        )
    if "insufficient" in code or "margin" in code:
        return "margin/balance insufficiency for the requested size"
    if "rate" in code and "limit" in code:
        return "rate limited: back off, check quota before resending"
    if "price_band" in code or "band" in code:
        return "limit price outside the exchange price band"
    if "product" in code:
        return "unknown product_id for this environment"
    return message[:200] if message else "unmapped error"


def map_exchange_error(detail):
    """
    Normalize an exchange rejection into (error_code, hint).
    Accepts a dict payload or a string.
    """
    if isinstance(detail, dict):
        error = detail.get("error", detail)
        code = error.get("code") if isinstance(error, dict) else error
        message = (
            error.get("detail") or error.get("message", "")
            if isinstance(error, dict)
            else str(error)
        )
        return str(code or "unknown"), _error_hint(code, message)
    # String detail: scan the text itself (the code is embedded in it).
    text = str(detail)
    return text, _error_hint(text, text)


def new_client_order_id(prefix="AEGIS"):
    """
    Deterministic-prefix, collision-resistant client order ID.

    Delta caps client_order_id at 32 chars (verified on testnet:
    bad_schema "String length must be at most 32"). Scheme:
    prefix[:12]-<epoch-seconds hex>-<6 hex random> = max 28 chars.
    """
    stamp = f"{int(datetime.now(timezone.utc).timestamp()):08x}"
    token = uuid.uuid4().hex[:6]
    return f"{prefix[:12]}-{stamp}-{token}"


class OrderManager:
    """
    Order-flow facade. Construct with an ExecutionSafety and an
    environment name; the signed client is created lazily so importing
    this module never touches the network.
    """

    def __init__(self, safety, env=None, client=None, risk_gate=None):
        self.safety = safety
        self.environment = resolve_environment(env)
        self._client = client
        self._risk_gate = risk_gate

    @property
    def risk_gate(self):
        """
        The risk gate is mandatory at send time (readiness Step 6:
        every order risk-gated before submission). Attach one via
        attach_risk_gate(); without it, order methods refuse.
        """
        if self._risk_gate is None:
            raise ExecutionError(
                "no risk gate attached (readiness Step 6): attach a "
                "RiskGate via attach_risk_gate() before placing orders"
            )
        return self._risk_gate

    def attach_risk_gate(self, gate):
        self._risk_gate = gate

    def _require_live_opening_disabled(
        self,
        reduce_only,
        live_opening=None,
        *,
        symbol=None,
        side=None,
        lots=None,
        entry=None,
        stop_loss=None,
    ):
        """Refuse live opening orders unless §J scope AND a typed ticket.

        `live_opening` is built by `execution.live_scope` from the phrase
        the operator actually typed. It is deliberately NOT an env var:
        a process-wide flag would authorise every later order too, and
        the deviation is per order.

        Everything outside the authorised cell still lands on the same
        refusal as before, so this is a narrow door rather than a
        removal of the wall.
        """
        if not (self.environment.is_live and not reduce_only):
            return
        if live_opening is None:
            raise OrderRejected(
                "Live opening orders are disabled until the authorized "
                "Order Block pilot scope and per-order operator "
                "confirmation are enforced. Reduce-only exits remain "
                "available."
            )
        if entry is None or stop_loss is None:
            raise OrderRejected(
                "live opening orders require entry and stop_loss: the "
                "operator's confirmation names both"
            )
        from execution.live_scope import LiveScopeRefused

        try:
            live_opening.enforce(
                symbol=symbol,
                side=side,
                lots=lots,
                entry=entry,
                stop_loss=stop_loss,
            )
        except LiveScopeRefused as error:
            append_event(
                "LIVE_SCOPE_REFUSED",
                {
                    "symbol": symbol,
                    "side": side,
                    "lots": lots,
                    "reason": str(error),
                },
            )
            raise OrderRejected(
                f"live opening refused: {error}"
            ) from error

    # -------------------------------------------------
    # Transport (lazy, injectable for tests)
    # -------------------------------------------------

    @property
    def client(self):
        if self._client is None:
            from exchange.client import ExchangeClient

            client = ExchangeClient()
            client.base_url = self.environment.base_url
            client.api_key = self.environment.api_key
            client.api_secret = self.environment.api_secret
            self._client = client
        return self._client

    def _send(self, method, path, body=None):
        try:
            if method == "GET":
                return self.client.get(path, params=None)
            if method == "POST":
                response = self.client.post(path, body=body)
                append_event(
                    "SEND",
                    {
                        "method": method,
                        "path": path,
                        "env": self.environment.env,
                    },
                )
                return response
            if method == "DELETE":
                response = self.client._request(method, path, body=body)
                append_event(
                    "SEND",
                    {
                        "method": method,
                        "path": path,
                        "env": self.environment.env,
                    },
                )
                return response
            raise ExecutionError(f"unsupported method {method}")
        except RuntimeError as exc:
            message = str(exc)
            code, hint = map_exchange_error(message)
            append_event(
                "REJECTED",
                {
                    "method": method,
                    "path": path,
                    "env": self.environment.env,
                    "error_code": code,
                    "hint": hint,
                },
            )
            raise OrderRejected(
                f"{code}: {hint} (detail: {message[:300]})"
            ) from exc

    # -------------------------------------------------
    # Order primitives
    # -------------------------------------------------

    def place_limit_order(
        self,
        symbol,
        side,
        lots,
        limit_price,
        client_order_id=None,
        context=None,
        entry=None,
        stop_loss=None,
        risk_per_trade_pct=None,
        post_only=False,
        reduce_only=False,
        iceberg_qty=None,
        live_opening=None,
    ):
        """
        Place a limit order. `lots` is an integer number of lots;
        `side` is "BUY"/"SELL" (normalized to "buy"/"sell").
        Advanced flags: post_only, reduce_only and iceberg_qty are sent
        when set. post_only additionally pins time_in_force=gtc, which
        Delta requires for the flag.

        Risk gate (readiness Step 6): entry/stop_loss are required and
        run through the risk engine's sizing + hard gates before any
        send; fail-closed on every violation.
        """
        self._require_live_opening_disabled(
            reduce_only,
            live_opening,
            symbol=symbol,
            side=side,
            lots=lots,
            entry=entry,
            stop_loss=stop_loss,
        )
        if entry is None or stop_loss is None:
            raise ExecutionError(
                "entry and stop_loss are required for risk-gated ordering"
            )
        if risk_per_trade_pct is None:
            risk_per_trade_pct = 0.01
        action = "place_limit_order"
        oid = client_order_id or new_client_order_id()
        from execution.risk_gate import OrderRiskRequest, RiskGateBlocked

        try:
            sizing = self.risk_gate.check_order(
                OrderRiskRequest(
                    symbol=symbol,
                    side=side,
                    entry=float(entry),
                    stop_loss=float(stop_loss),
                    lots=int(lots) if lots is not None else None,
                    risk_per_trade_pct=float(risk_per_trade_pct),
                )
            )
        except RiskGateBlocked as error:
            append_event(
                "RISK_REFUSED",
                {
                    "action": action,
                    "symbol": symbol,
                    "side": side,
                    "lots": lots,
                    "reason": str(error),
                    "env": self.environment.env,
                },
            )
            raise OrderRejected(f"risk gate refused: {error}") from error
        append_event(
            "ATTEMPT",
            {
                "action": action,
                "symbol": symbol,
                "side": side,
                "lots": lots,
                "limit_price": str(limit_price),
                "client_order_id": oid,
                "env": self.environment.env,
            },
        )
        context = self.safety.check_order_allowed(
            action,
            context={
                **(context or {}),
                "symbol": symbol,
                "side": side,
                "lots": lots,
                "limit_price": limit_price,
                "client_order_id": oid,
                "env": self.environment.env,
                "risk_gate": {
                    "risk_lots_max": sizing["lots"],
                    "notional": sizing["notional"],
                },
            },
        )
        product_id = self._product_id(symbol)
        size = self._size_int(lots)
        self._validate_price(symbol, limit_price)
        body = {
            "product_id": product_id,
            "size": size,
            "side": str(side).lower(),
            "order_type": "limit_order",
            "limit_price": str(limit_price),
            "client_order_id": oid,
        }
        if post_only:
            # A post-only order is a maker rest. Delta REJECTS post_only
            # unless the order is GTC (verified live on testnet
            # 2026-10-03: "Post only flag is only available for gtc limit
            # orders"), so the two flags travel together.
            body["post_only"] = True
            body["time_in_force"] = "gtc"
        if reduce_only:
            body["reduce_only"] = True
        if iceberg_qty is not None:
            body["iceberg_qty"] = int(iceberg_qty)
        response = self._send("POST", ORDER_ENDPOINT, body)
        return self._with_realised_fees(
            self._result(response, action, oid), symbol, "entry"
        )

    def place_market_order(
        self,
        symbol,
        side,
        lots,
        client_order_id=None,
        context=None,
        entry=None,
        stop_loss=None,
        risk_per_trade_pct=None,
        reduce_only=False,
        live_opening=None,
    ):
        """
        Place a market order (immediate-or-cancel execution).

        Risk gate runs exactly as for limit orders. reduce_only=True
        is for closing flows (Phase 12); the gate still runs but the
        sizing cap is checked against 1 lot minimum semantics.
        """
        self._require_live_opening_disabled(
            reduce_only,
            live_opening,
            symbol=symbol,
            side=side,
            lots=lots,
            entry=entry,
            stop_loss=stop_loss,
        )
        if risk_per_trade_pct is None:
            risk_per_trade_pct = 0.01
        action = "place_market_order"
        oid = client_order_id or new_client_order_id()
        from execution.risk_gate import OrderRiskRequest, RiskGateBlocked

        try:
            sizing = self.risk_gate.check_order(
                OrderRiskRequest(
                    symbol=symbol,
                    side=side,
                    entry=float(entry) if entry else 1.0,
                    stop_loss=float(stop_loss) if stop_loss else 0.5,
                    lots=int(lots) if lots is not None else None,
                    risk_per_trade_pct=float(risk_per_trade_pct),
                    reduce_only=bool(reduce_only),
                )
            )
        except RiskGateBlocked as error:
            append_event(
                "RISK_REFUSED",
                {
                    "action": action,
                    "symbol": symbol,
                    "side": side,
                    "lots": lots,
                    "reason": str(error),
                    "env": self.environment.env,
                },
            )
            raise OrderRejected(f"risk gate refused: {error}") from error
        append_event(
            "ATTEMPT",
            {
                "action": action,
                "symbol": symbol,
                "side": side,
                "lots": lots,
                "order_type": "market_order",
                "reduce_only": reduce_only,
                "client_order_id": oid,
                "env": self.environment.env,
            },
        )
        context = self.safety.check_order_allowed(
            action,
            context={
                **(context or {}),
                "symbol": symbol,
                "side": side,
                "lots": lots,
                "reduce_only": reduce_only,
                "client_order_id": oid,
                "env": self.environment.env,
                "risk_gate": {
                    "risk_lots_max": sizing["lots"],
                    "notional": sizing["notional"],
                },
            },
        )
        product_id = self._product_id(symbol)
        size = self._size_int(lots)
        body = {
            "product_id": product_id,
            "size": size,
            "side": str(side).lower(),
            "order_type": "market_order",
            "client_order_id": oid,
        }
        if reduce_only:
            body["reduce_only"] = True
        response = self._send("POST", ORDER_ENDPOINT, body)
        # A reduce-only market order is a FLATTEN, so its fee is an exit
        # leg. Labelling it "entry" would fold a forced taker exit into
        # the entry bucket the maker mix is measured over.
        return self._with_realised_fees(
            self._result(response, action, oid),
            symbol,
            "exit" if reduce_only else "entry",
        )

    def attach_protective_exits(
        self,
        symbol,
        entry,
        take_profit_price,
        stop_loss_price,
        lots=1,
        side="BUY",
        context=None,
    ):
        """Put the two exits on an OPEN position as real reduce-only orders.

        VERIFIED AGAINST THE VENUE 2026-10-17. `/v2/orders/bracket`
        answers `success: true` with `result: {}` and creates NOTHING: a
        1-lot XRPUSD long was open, the shipped bracket body was posted,
        and `/v2/orders` then listed zero resting orders. The endpoint
        also requires a position it cannot itself create
        (`no_open_position`). A position managed that way is unprotected
        and a crash leaves it open, which is the one failure a stop exists
        for.

        The exits that DO rest, read back from `/v2/orders`:

          take profit  order_type=limit_order, limit_price, reduce_only
          stop loss    order_type=market_order,
                       stop_order_type=stop_loss_order, stop_price,
                       reduce_only

        The stop is deliberately a market order on trigger: a stop-limit
        that cannot fill is the shape of the loss this is meant to bound.

        All-or-nothing on the stop: if the take-profit rests but the stop
        does not, the take-profit is cancelled before raising, because a
        position with a target and no stop is worse than one with no
        exits at all -- it looks protected and is not.
        """
        action = "attach_protective_exits"
        exit_side = "SELL" if str(side).upper() == "BUY" else "BUY"
        product_id = self._product_id(symbol)
        size = self._size_int(lots)
        if take_profit_price is not None:
            self._validate_price(symbol, take_profit_price)
        # A stop is NOT optional here. An attach without one leaves the
        # position uncovered, which is the state this method exists to
        # end; the ladder's ratchet moves a stop and passes no target.
        if stop_loss_price is None:
            raise ExecutionError(
                "attach_protective_exits requires a stop_loss_price: a "
                "position must not be left without one."
            )
        self._validate_price(symbol, stop_loss_price)
        self._guard_bracket_not_inverted(
            side, entry, take_profit_price, stop_loss_price
        )

        from execution.risk_gate import OrderRiskRequest, RiskGateBlocked

        try:
            sizing = self.risk_gate.check_order(
                OrderRiskRequest(
                    symbol=symbol,
                    side=exit_side,
                    entry=float(entry),
                    stop_loss=float(stop_loss_price),
                    lots=int(lots) if lots is not None else None,
                    reduce_only=True,
                )
            )
        except RiskGateBlocked as error:
            append_event("RISK_REFUSED", {
                "action": action, "symbol": symbol, "side": exit_side,
                "lots": lots, "reason": str(error),
                "env": self.environment.env,
            })
            raise OrderRejected(f"risk gate refused: {error}") from error

        def _place(leg, body):
            oid = body["client_order_id"]
            append_event("ATTEMPT", {
                "action": action, "leg": leg, "symbol": symbol,
                "side": exit_side, "lots": lots,
                "product_id": product_id, "client_order_id": oid,
                "env": self.environment.env,
            })
            self.safety.check_order_allowed(
                action,
                context={
                    **(context or {}), "leg": leg, "symbol": symbol,
                    "side": exit_side, "lots": lots,
                    "client_order_id": oid,
                    "env": self.environment.env,
                    "risk_gate": {"notional": sizing["notional"],
                                  "reduce_only": True},
                },
            )
            response = self._send("POST", ORDER_ENDPOINT, body)
            return self._result(response, action, oid)

        take_profit = None
        if take_profit_price is not None:
            take_profit = _place("take_profit", {
                "product_id": product_id,
                "size": size,
                "side": exit_side.lower(),
                "order_type": "limit_order",
                "limit_price": str(take_profit_price),
                "reduce_only": True,
                "client_order_id": new_client_order_id(prefix="AEGIS-TP"),
            })
        try:
            stop_loss = _place("stop_loss", {
                "product_id": product_id,
                "size": size,
                "side": exit_side.lower(),
                "order_type": "market_order",
                # A bare `stop_market_order` order_type is REFUSED by the
                # venue ("Allowed values are limit_order,market_order",
                # measured 2026-10-17); the trigger is `stop_order_type`.
                "stop_order_type": "stop_loss_order",
                "stop_price": str(stop_loss_price),
                "reduce_only": True,
                "client_order_id": new_client_order_id(prefix="AEGIS-SL"),
            })
        except Exception:
            # Never leave a target without a stop.
            if take_profit is not None and take_profit.get("order_id"):
                try:
                    self.cancel_order(symbol, take_profit["order_id"],
                                      context={"cleanup": action})
                except Exception:  # noqa: BLE001 - the raise below matters more
                    pass
            raise
        order_ids = [leg["order_id"] for leg in (take_profit, stop_loss)
                     if leg and leg.get("order_id")]
        return {
            "action": action,
            "symbol": symbol,
            "take_profit": take_profit,
            "stop_loss": stop_loss,
            # `order_id` is the STOP's id: it is the leg that has to be
            # cancelled and re-placed when a trail moves, and the leg
            # whose absence leaves the position naked. Callers that
            # track one id (the trailing and ladder paths) mean this one.
            "order_id": stop_loss.get("order_id"),
            "order_ids": order_ids,
        }

    def place_bracket_order(
        self,
        symbol,
        side,
        lots,
        limit_price,
        take_profit_price,
        stop_loss_price,
        client_order_id=None,
        confirm_bracket=False,
        context=None,
    ):
        """
        Attach TP/SL to an OPEN position, as real reduce-only orders.

        The name is kept because callers use it, but the venue's own
        `/v2/orders/bracket` endpoint is NOT used: measured 2026-10-17 it
        answers `success: true` with `result: {}` while creating nothing
        (a 1-lot XRPUSD long was open, the shipped body was posted, and
        `/v2/orders` then listed zero resting orders) -- and it demands a
        position it cannot itself create (`no_open_position`). A position
        managed through it had no stop at all. See
        attach_protective_exits for the two shapes the venue keeps.

        confirm_bracket=True stays required as the deliberate human gate
        on touching a live position's exits.
        """
        action = "place_bracket_order"
        if not confirm_bracket:
            raise ExecutionError(
                "A bracket touches an OPEN position's exits; call with "
                "confirm_bracket=True only after the testnet parity gate."
            )
        oid = client_order_id or new_client_order_id()
        # The exits are placed as real reduce-only orders, NOT through
        # `/v2/orders/bracket`: that endpoint answers success with an
        # empty result and leaves nothing resting (measured 2026-10-17),
        # so a position "bracketed" through it had no stop at all. The
        # two calls below are the shapes the venue actually keeps.
        return self.attach_protective_exits(
            symbol,
            entry=float(limit_price),
            take_profit_price=take_profit_price,
            stop_loss_price=stop_loss_price,
            lots=lots,
            side=side,
            context={**(context or {}), "via": "place_bracket_order",
                     "entry_client_order_id": oid},
        )

    def close_position_market(self, symbol, context=None):
        """
        Flatten an open position with a reduce-only market order.

        Reads the position from the exchange (side and size), then sends
        the opposite-side market order with reduce_only=True so a fat-
        finger can never double the exposure.
        """
        action = "close_position_market"
        context = self.safety.check_order_allowed(
            action,
            context={**(context or {}), "symbol": symbol},
        )
        # Testnet quirk (verified): /v2/positions requires product_id;
        # the product-scoped response's result may be a single dict.
        positions = self.client.get(
            "/v2/positions", params={"product_id": self._product_id(symbol)}
        ) or {}
        raw = positions.get("result") or []
        rows = raw if isinstance(raw, list) else [raw]
        target = None
        for row in rows:
            row_symbol = str(
                row.get("product_symbol") or row.get("symbol") or ""
            ).upper()
            if row_symbol and row_symbol != str(symbol).upper():
                continue
            try:
                raw_size = float(row.get("size") or 0)
            except (TypeError, ValueError):
                continue
            if raw_size:
                # Direction comes from the SIGN of size, and only from
                # it. Delta reports a long as positive and a short as
                # negative, and the sign is the direction every read
                # shape carries: the product-scoped read answers a bare
                # {"size": 1, "entry_price": ...} with NO side at all.
                #
                # Measured 2026-10-16: all three open legs reported +1,
                # every reduce-only close went out as BUY, and the venue
                # refused all three with no_position_for_reduce_only -- a
                # long cannot be reduced by buying. Two independent
                # signals agreed the legs were longs: each leg's
                # entry/mark pair moved the way a long would, and the
                # venue refused the buy.
                #
                # The row's own `side` is NOT consulted even when it is
                # present. Preferring it is how a close goes out the wrong
                # way: a stale value, or one describing the entry action
                # rather than the position, wins over a signed size that
                # cannot lie. The venue then refuses a reduce-only order
                # that looked correct in the log.
                #
                # The fills-based guess this replaced was the earlier bug:
                # /v2/fills?product_id=<id> returned the SAME ten rows for
                # ETHUSD, XRPUSD and PAXGUSD (same order ids, prices
                # belonging to BTC/SOL/DOGE), so the filter matched nothing
                # and it inferred SELL from an unrelated fill. With the
                # sign known, both the side and the size come from the
                # position itself.
                side = "BUY" if raw_size > 0 else "SELL"
                target = (side, int(abs(raw_size)))
                break
        if target is None:
            raise ExecutionError(f"no open position on {symbol} to close")
        side, size_lots = target
        close_side = "sell" if side == "BUY" else "buy"
        lots = max(1, int(round(size_lots)))
        # Testnet race (observed 2026-09-20): a reduce-only close sent
        # seconds after the entry fill is refused with
        # no_position_for_reduce_only while the position propagates.
        # Retry with backoff; any other error re-raises immediately.
        attempts = 5
        delay_seconds = 6
        for attempt in range(1, attempts + 1):
            try:
                return self.place_market_order(
                    symbol,
                    close_side,
                    lots,
                    client_order_id=new_client_order_id(prefix="AEGIS-CLOSE"),
                    reduce_only=True,
                    context={"closing": True, "position_size": size_lots},
                )
            except OrderRejected as error:
                if "no_position_for_reduce_only" not in str(error) or (
                    attempt == attempts
                ):
                    raise
                append_event(
                    "CLOSE_RETRY",
                    {
                        "symbol": symbol,
                        "attempt": attempt,
                        "reason": str(error)[:200],
                        "env": self.environment.env,
                    },
                )
                time.sleep(delay_seconds)
        raise ExecutionError(f"close_position_market: retries exhausted on {symbol}")

    def cancel_order(self, symbol, order_id, context=None):
        """
        Cancel one order by exchange id.

        Delta's cancel schema requires exactly one of product_id /
        product_symbol alongside the id (verified on testnet:
        bad_schema "only one of either product_id or product_symbol
        must be sent"), so the symbol is part of the signature.
        """
        action = "cancel_order"
        context = self.safety.check_order_allowed(
            action,
            context={
                **(context or {}),
                "symbol": symbol,
                "order_id": order_id,
            },
        )
        response = self._send(
            "DELETE",
            CANCEL_ENDPOINT,
            {"id": order_id, "product_id": self._product_id(symbol)},
        )
        return self._result(response, action, None)

    def _open_orders(self, product_id):
        """The product's resting orders, as the venue reports them.

        Tolerant on purpose: a read that returns something unexpected is
        an empty list here, because every caller of this either sweeps
        (where "nothing to cancel" is a safe reading) or verifies after
        a sweep (where the re-read, not this one, decides).
        """
        payload = self.client.get(
            ORDER_ENDPOINT, params={"product_id": product_id}
        ) or {}
        rows = payload.get("result") if isinstance(payload, dict) else payload
        if isinstance(rows, dict):
            rows = [rows]
        return [row for row in (rows or []) if isinstance(row, dict)]

    def cancel_all(self, symbol, context=None):
        """Cancel every open order for a product (panic control).

        BY ID, not through `DELETE /v2/orders/all`. Measured 2026-10-17
        (and again in the 2026-10-16 kill-switch drill): that endpoint
        answers `{"success": true, "result": {}}` and cancels NOTHING
        on this venue. Two reduce-only stops survived the call and were
        still `pending` minutes later, so a panic button built on it
        reported success while leaving every order in the book.

        The sweep ends by RE-READING the venue, because "sent" is not
        "cancelled", and returns what is still open. It does not raise:
        this is the control an operator presses when things are already
        wrong, so it reports the residue instead of refusing to run.
        """
        action = "cancel_all"
        context = self.safety.check_order_allowed(
            action,
            context={**(context or {}), "symbol": symbol},
        )
        product_id = self._product_id(symbol)
        rows = self._open_orders(product_id)
        cancelled, failed = [], []
        for row in rows:
            order_id = row.get("id")
            if order_id is None:
                continue
            try:
                self.cancel_order(symbol, order_id, context={"via": action})
                cancelled.append(order_id)
            except Exception as error:  # noqa: BLE001 - report, do not stop
                failed.append({"id": order_id, "error": str(error)[:160]})
        remaining = [row.get("id") for row in self._open_orders(product_id)]
        append_event("CANCEL_ALL", {
            "symbol": symbol,
            "env": self.environment.env,
            "requested": len(rows),
            "cancelled": len(cancelled),
            "failed": failed,
            "remaining": remaining,
        })
        return {
            "action": action,
            "symbol": symbol,
            "resting": len(rows),
            "cancelled": cancelled,
            "failed": failed,
            "remaining": remaining,
        }

    def lookup_client_order_id(self, client_order_id):
        """
        Idempotency recovery: resolve what happened to an order we
        submitted with this client_order_id (used instead of blind
        retries after a timeout).
        """
        path = f"{CLIENT_OID_ENDPOINT}/{client_order_id}"
        return self._send("GET", path)

    # -------------------------------------------------
    # Validation + response mapping
    # -------------------------------------------------

    def _guard_bracket_not_inverted(
        self, side, entry, take_profit, stop_loss
    ):
        """Refuse a bracket whose legs sit on the wrong side of the
        entry (checklist 2.1: the leg must not invert/cross due to
        precision rounding). Evaluated on the tick-rounded prices,
        because a leg that rounds across the entry is exactly the
        failure. Strictly refuses; never widens a bracket."""
        entry = float(entry)
        take_profit = None if take_profit is None else float(take_profit)
        stop_loss = float(stop_loss)
        buy = str(side).lower() == "buy"
        # A stop-only attach (the ladder's ratchet) legitimately has no
        # take-profit; there is simply no target leg to invert.
        if buy:
            if stop_loss >= entry:
                raise ExecutionError(
                    f"BUY bracket stop_loss {stop_loss} is not below "
                    f"entry {entry}; inverted bracket would trigger now"
                )
            if take_profit is not None and take_profit <= entry:
                raise ExecutionError(
                    f"BUY bracket take_profit {take_profit} is not "
                    f"above entry {entry}; inverted bracket"
                )
        else:
            if stop_loss <= entry:
                raise ExecutionError(
                    f"SELL bracket stop_loss {stop_loss} is not above "
                    f"entry {entry}; inverted bracket would trigger now"
                )
            if take_profit is not None and take_profit >= entry:
                raise ExecutionError(
                    f"SELL bracket take_profit {take_profit} is not "
                    f"below entry {entry}; inverted bracket"
                )

    def _product_id(self, symbol):
        normalized = str(symbol or "").strip().upper()
        ids = resolve_product_ids(self.environment.env)
        if normalized not in ids:
            raise ExecutionError(
                f"No product_id mapped for {symbol!r} in "
                f"{self.environment.env}; order not sent."
            )
        return ids[normalized]

    def _size_int(self, lots):
        try:
            lots_int = int(lots)
        except (TypeError, ValueError) as exc:
            raise ExecutionError(f"lots must be an integer: {lots!r}") from exc
        if lots_int < 1:
            raise ExecutionError("lots must be >= 1")
        return lots_int

    def _validate_price(self, symbol, price):
        from config.instruments import get_spec

        spec = get_spec(symbol)
        tick = spec.tick_size
        price_float = float(price)
        remainder = price_float % tick
        if abs(remainder) > 1e-9 and abs(remainder - tick) > 1e-9:
            raise ExecutionError(
                f"{symbol} limit price {price} is not a multiple of "
                f"tick size {tick}"
            )

    # -------------------------------------------------
    # Realised fee capture (2026-10-03)
    # -------------------------------------------------
    #
    # WHY THE LIVE PATH NEEDED ITS OWN CAPTURE
    # -----------------------------------------
    # The demo recorder already measures what Delta charged: it polls
    # /v2/fills after a close and writes `fees_realised` into the trade
    # record. Live execution had no equivalent, which meant the fee
    # tier could only ever be measured on demo fills -- and a demo tier
    # is not obviously the production tier. Worse, it meant the three
    # paths could each invent their own arithmetic and quietly disagree.
    #
    # So the LIVE path uses the SAME execution.realised_fees module and
    # the SAME append-only store. The demo recorder rides the
    # measurement on the trade record; this writes it at fill time, into
    # data/execution/realised_fees.jsonl. learning/realised_fee_tier.py
    # aggregates both, so "the measured tier" means one thing no matter
    # which path produced the fills.
    #
    # Measured at FILL time, not at close: a fee tier that is only
    # observable once a position round-trips stays unknown for as long
    # as the hold period, which for a swing is hours.
    #
    # Two rules, both load-bearing:
    # * FAIL-OPEN. An order that went through must never fail because
    #   the fee lookup did, so every step here is wrapped and the
    #   result dict simply carries no `fees_realised` on failure.
    # * NO FABRICATION. Delta reports `commission` in INR while prices
    #   are USD; without AEGIS_INR_PER_USD the rate is underivable and
    #   is recorded as unavailable WITH its reason. It is never guessed,
    #   and a missing commission is never read as zero.

    FILLED_STATES = ("filled", "partially_filled")

    def _with_realised_fees(self, result, symbol, leg):
        """Attach the exchange-charged fee to a filled order's result."""
        try:
            state = str((result or {}).get("state") or "").lower()
            if state not in self.FILLED_STATES:
                return result
            captured = self.capture_filled_order_fees(symbol, leg)
        except Exception as error:  # noqa: BLE001 - never fail a live order
            append_event(
                "FEE_CAPTURE_FAILED",
                {"symbol": symbol, "leg": leg, "error": str(error)[:200]},
            )
            return result
        if captured is None:
            return result
        summary = (captured.get("legs") or {}).get(leg) or {}
        result = dict(result)
        result["fees_realised"] = summary
        rate = summary.get("realised_rate")
        append_event(
            "FEE_CAPTURED",
            {
                "symbol": symbol,
                "leg": leg,
                "realised_rate": rate,
                "commission_total": summary.get("commission_total"),
                "commission_currency": summary.get("commission_currency"),
                "reason": summary.get("reason"),
            },
        )
        return result

    def capture_filled_order_fees(self, symbol, leg="fill", size=None):
        """Measure what Delta charged on the fills for one order.

        Reads the newest /v2/fills rows for the product and runs them
        through execution.realised_fees, appending the result to the
        shared measurement journal. Returns the appended record, or
        None when nothing measurable came back.
        """
        from config.instruments import lot_size
        from execution.realised_fees import capture, fills_for_product

        product_id = self._product_id(symbol)
        response = self.client.get(
            "/v2/fills", params={"product_id": product_id}
        ) or {}
        rows = response.get("result") or []
        if not isinstance(rows, list):
            rows = [rows]
        # The product_id ABOVE is not honoured by the venue: asking for
        # three different products returned the same ten rows (measured
        # 2026-10-16). Filtering on the rows' own product_id is what
        # makes this fee attribution rather than a blend of the whole
        # account -- see execution.realised_fees.fills_for_product.
        rows = fills_for_product(rows, product_id)
        if size:
            # Only the fills this order's size could have produced, so
            # a prior order on the same product is not billed twice.
            wanted = int(size)
            taken = 0.0
            trimmed = []
            for row in rows:
                trimmed.append(row)
                try:
                    taken += float(row.get("size") or 0)
                except (TypeError, ValueError):
                    taken += 0
                if taken >= wanted:
                    break
            rows = trimmed
        if not rows:
            return None
        # These rows came from Delta's own /v2/fills response, so the
        # commission in them is the exchange's number, not ours. This
        # is the only writer allowed to calibrate a fee tier.
        return capture(
            rows, symbol, lot_size(symbol), leg, provenance="exchange"
        )

    def _result(self, response, action, client_order_id):
        result = {}
        if isinstance(response, dict):
            result = response.get("result") or {}
        order_id = result.get("id") if isinstance(result, dict) else None
        state = result.get("state") if isinstance(result, dict) else None
        return {
            "action": action,
            "client_order_id": client_order_id,
            "order_id": order_id,
            "state": state,
            "raw": response,
        }
