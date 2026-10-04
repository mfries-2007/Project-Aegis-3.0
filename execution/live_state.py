"""
Live risk-gate state — refreshes an AccountStateProvider from exchange
truth via the existing read-only signed client (readiness Step 6: the
gate must run on real balances/positions, not stale guesses).

Read-only by construction: GET endpoints only. Never raises into the
caller — a failed refresh returns an error note and leaves the
provider's last state untouched (the gate stays fail-closed on its own
checks). The gate itself refuses orders without state, so a failed
refresh can never silently enable trading.

Wallet balance is the single source of account truth; equity/peak
tracking and the loss streak remain the provider's own history (the
exchange cannot tell us either).
"""

from datetime import datetime, timezone

from execution.event_journal import append_event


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


def refresh_state(provider, client, journal=True):
    """
    One read-only refresh. Returns a status note string; never raises.
    """
    try:
        # Verified against the app's own services: both endpoints return
        # a list under "result" (exchange/account.py does the same).
        wallet_payload = client.get("/v2/wallet/balances") or {}
        wallets = wallet_payload.get("result") or []
        balance = _wallet_available_balance(wallets)
        if balance <= 0:
            note = "refresh failed: no usable balance row in wallet"
            if journal:
                append_event("STATE_REFRESH", {"status": note})
            return note

        positions_payload = client.get("/v2/positions") or {}
        positions = _cluster_positions(
            positions_payload.get("result") or []
        )

        provider.balance = balance
        provider.set_open_positions(positions)
        # Equity approximation for a 1x pilot: balance is the anchor;
        # open PnL would require mark prices, deliberately not trusted.
        provider.record_equity(balance)
        provider.refreshed_at = datetime.now(timezone.utc).isoformat(
            timespec="seconds"
        )
        note = (
            f"refreshed: balance={balance:.2f} "
            f"open_positions={len(positions)}"
        )
        if journal:
            append_event(
                "STATE_REFRESH",
                {"status": "ok", "balance": balance,
                 "open_positions": len(positions)},
            )
        return note
    except Exception as error:  # noqa: BLE001 - fail-closed, never fatal
        note = f"refresh failed: {error}"
        if journal:
            append_event("STATE_REFRESH", {"status": note})
        return note
