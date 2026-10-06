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


def _cluster_positions(positions, cluster=frozenset({"BTCUSD", "ETHUSD"})):
    """Normalize exchange position rows into risk-gate position dicts."""
    normalized = []
    for position in positions or []:
        symbol = str(
            position.get("product_symbol")
            or position.get("symbol")
            or ""
        ).upper()
        size = position.get("size") or 0
        try:
            size = abs(float(size))
        except (TypeError, ValueError):
            size = 0.0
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
                "side": str(position.get("side") or "").upper(),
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

    Returns None on failure. `RiskGate.refresh_positions` treats None as
    "no data" and keeps the last known list, which is the safe reading:
    a transient error must not silently reopen the cap.
    """
    def read():
        payload = client.get("/v2/positions") or {}
        rows = payload.get("result") or []
        if not isinstance(rows, list):
            return None
        return _cluster_positions(rows)

    return read
