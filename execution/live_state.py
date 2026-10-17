"""
Live risk-gate state -- the read-only readers that let the gate run
on exchange truth rather than stale guesses (readiness Step 6).

Read-only by construction: GET endpoints only. The readers return
None on failure and the gate keeps its last known list, so a
transient exchange read can never silently reopen a cap; the gate
itself refuses orders without state.

This module used to also carry `refresh_state`, which copied the
same wallet/position reads into an AccountStateProvider snapshot.
Nothing in production ever constructed that provider -- the gate
reads balance and positions directly, per check, which is strictly
fresher -- so the snapshot path was removed rather than wired as a
second source of truth. `open_positions_reader` is the shared
normaliser the gate and the tools attach; `_wallet_available_balance`
is the single balance rule.
"""

from exchange.endpoints import POSITIONS_MARGINED


def _position_side(position, signed_size):
    """The direction of one venue position row.

    The SIGN of `size` is authoritative. Delta reports a long as positive
    and a short as negative, and it is the only direction field every
    read shape carries -- a product-scoped answer is a bare
    {"size": 1, "entry_price": ...} with no `side` at all. A normaliser
    that drops the sign leaves every consumer blind to direction, which
    is how a close gets computed from nothing.

    A row's own `side` is used only when the sign is unknown (a zero-size
    row some other caller passed through); next to a signed size it is a
    second opinion that can disagree, and the venue's refusal of a
    reduce-only order is what that disagreement costs.
    """
    if signed_size:
        return "BUY" if signed_size > 0 else "SELL"
    side = str(position.get("side") or "").upper()
    return side if side in ("BUY", "SELL") else ""


def _cluster_positions(positions, cluster=frozenset({"BTCUSD", "ETHUSD"})):
    """Normalize exchange position rows into risk-gate position dicts."""
    normalized = []
    for position in positions or []:
        symbol = str(
            position.get("product_symbol")
            or position.get("symbol")
            or ""
        ).upper()
        # Keep the SIGN before taking the magnitude: it is the only
        # direction the venue always reports, and it is what a close
        # needs. `quantity` and `notional` stay positive -- the aggregate
        # caps compare magnitudes -- while `side` carries the direction.
        try:
            signed_size = float(position.get("size") or 0)
        except (TypeError, ValueError):
            signed_size = 0.0
        size = abs(signed_size)
        if not symbol or size == 0:
            continue
        entry = position.get("entry_price")
        try:
            entry = float(entry)
        except (TypeError, ValueError):
            entry = 0.0
        normalized.append(
            {
                "symbol": symbol,
                "side": _position_side(position, signed_size),
                "quantity": size,
                "notional": size * entry if entry else 0.0,
                "in_cluster": symbol in cluster,
            }
        )
    return normalized


def _wallet_available_balance(wallets):
    """
    The risk engine sizes on account balance in dollars. Currency
    preference is explicit (mixing raw INR with USD by max() would be
    a unit error): stablecoin USD/USDT rows first, INR fallback only
    when no stablecoin row exists. Crypto collateral rows are ignored.
    """
    preference = (("USDT", "USD"), ("INR",))
    for codes in preference:
        best = 0.0
        for wallet in wallets or []:
            code = str(
                wallet.get("asset_symbol")
                or wallet.get("asset")
                or wallet.get("asset_code")
                or ""
            ).upper()
            if code not in codes:
                continue
            for key in ("available_balance", "asset_balance", "balance"):
                try:
                    value = float(wallet.get(key) or 0.0)
                except (TypeError, ValueError):
                    continue
                best = max(best, value)
        if best > 0:
            return best
    return 0.0


def open_positions_reader(client):
    """A `RiskGate.attach_position_source` callable for a signed client.

    The gate's aggregate caps (max_notional, max_open_positions,
    correlation_exposure) read `open_positions`, and a gate armed without
    one believes the account is flat. Production wiring lives in
    app/services/demo_trading_service; this is the same thing for the
    tools that place real testnet orders, so none of them has to
    re-implement the endpoint.

    ONE round trip, on `POSITIONS_MARGINED`. The bare `/v2/positions`
    this used to call is REFUSED by the venue -- `400 bad_schema, "one
    out of product_id or underlying_asset_symbol is required"`, measured
    against Delta testnet on 2026-10-16 -- so the reader raised, the
    documented None never happened, and every gate attached to it was
    reading positions that never arrived. Per-product reads do work but
    cost one request per roster symbol, and the order path's round-trip
    budget (tests/test_order_path_roundtrips.py) deliberately caps a
    refresh at ONE.

    Returns None on failure, as documented: `RiskGate.refresh_positions`
    treats None as "no data" and keeps the last known list, which is the
    safe reading -- a transient error must not silently reopen the cap.
    An EMPTY list is honoured as flat, which is the other direction and
    must stay readable: a close has to be possible on a flat account.
    """
    def read():
        try:
            payload = client.get(POSITIONS_MARGINED) or {}
        except Exception:  # noqa: BLE001 - None is the documented contract
            return None
        if not isinstance(payload, dict):
            return None
        rows = payload.get("result")
        if isinstance(rows, dict):
            # A per-product query answers with ONE dict; the margined
            # endpoint answers with a list. Normalise both.
            rows = [rows]
        if not isinstance(rows, list):
            # No `result` key at all is "no data", not "flat": the gate
            # keeps its last known list on None rather than reopening a
            # cap on a payload that said nothing.
            return None
        return _cluster_positions(rows)

    return read
