"""XRP SCALP filters - volatility guard, liquidation guard, fee guard."""


def volatility_filter(candles, atr_pct_min=0.0001, atr_pct_max=0.008, lookback=14):
    """Reject trades when ATR is too high (liquidation risk) or too low (no edge)."""
    if len(candles) < lookback + 1:
        return False, "insufficient data"

    closes = [float(c['close']) for c in candles[-lookback:]]
    highs = [float(c['high']) for c in candles[-lookback:]]
    lows = [float(c['low']) for c in candles[-lookback:]]

    true_ranges = []
    for i in range(1, len(closes)):
        tr = max(
            highs[i] - lows[i],
            abs(highs[i] - closes[i - 1]),
            abs(lows[i] - closes[i - 1])
        )
        true_ranges.append(tr)

    atr = sum(true_ranges) / len(true_ranges) if true_ranges else 0
    current_price = closes[-1]
    atr_pct = atr / current_price if current_price > 0 else 0

    if atr_pct < atr_pct_min:
        return False, f"ATR too low: {atr_pct:.4%} < {atr_pct_min:.4%}"
    if atr_pct > atr_pct_max:
        return False, f"ATR too high: {atr_pct:.4%} > {atr_pct_max:.4%} (liquidation risk)"

    return True, f"ATR OK: {atr_pct:.4%}"


def liquidation_guard(entry, stop, leverage=100, balance=2.0, lots=1, lot_size=1.0, margin_cap=0.25):
    """Check position can be opened without immediate liquidation risk.

    At 100x leverage, liquidation occurs at ~1% adverse move.
    Stop must be TIGHTER than liquidation distance so stop hits first.

    lot_size: units of base currency per lot (e.g. 1.0 for XRP, 0.01 for ETH, 100 for DOGE).
    """
    notional = entry * lots * lot_size
    margin_required = notional / leverage

    if margin_required > balance * margin_cap:
        return False, f"Margin {margin_required:.4f} > cap {balance * margin_cap:.4f}"

    stop_distance_pct = abs(entry - stop) / entry if entry > 0 else 0

    # At 100x, liquidation at ~1% adverse move. Stop must be < liquidation distance
    # with buffer (0.8x) so stop fills before liquidation even with slippage.
    max_stop_pct = (1.0 / leverage) * 0.8

    if stop_distance_pct > max_stop_pct:
        return False, f"Stop too wide: {stop_distance_pct:.4%} > {max_stop_pct:.4%} (would be liquidated first)"

    return True, f"Liquidation guard OK: stop {stop_distance_pct:.4%} < max {max_stop_pct:.4%}"


def fill_probability(maker_level, current_price, atr, side, volatility):
    """Estimate P(a maker limit order at maker_level fills before being cancelled).

    Model: probability decays exponentially with distance from current price.
    At maker_level == current_price, fill_prob ~ 0.8 (immediate touch). Farther
    out the decay is governed by volatility (and ATR as a regime floor), so a
    stale-looking level in a quiet market decays faster than one in a volatile
    market. Returns a value clipped to [0.05, 1.0].
    """
    maker_level = float(maker_level)
    current_price = float(current_price)
    atr = float(atr)
    volatility = float(volatility)

    distance = abs(maker_level - current_price) / max(current_price, 1e-12)

    # Decay scale: ATR-normalized distance plus a vol floor so quiet markets
    # penalize remote limits more harshly than volatile ones.
    vol_scale = max(volatility, atr / max(current_price, 1e-12), 1e-6)
    scale = max(vol_scale * 2.0, 1e-4)

    # Immediate touch at the current price has a baseline fill prob below 1.0
    # (queue priority / cancellation risk).
    p = 0.8 * math.exp(-distance / scale)
    p = p + 0.05  # small baseline so never-dead levels keep working
    return max(0.05, min(1.0, p))


def slippage_adjust(price, side, volatility):
    """Expected slippage in price terms for a taker exit.

    Side is 'buy' (exit via sell) or 'sell' (exit via buy); slippage works
    against the taker regardless. Returns a signed adjustment: subtract from
    exit price for longs, add for shorts. Magnitude scales with volatility.
    """
    price = float(price)
    volatility = float(volatility)

    # Slippage ~ vol * price, half-width; taker crosses the spread plus impact.
    slip_pct = max(volatility, 1e-6)
    slip = price * slip_pct * 0.5

    side = str(side).lower()
    if side in ("buy", "long", "bid"):
        return -slip  # selling to exit a long: filled below mid
    if side in ("sell", "short", "ask"):
        return slip  # buying to exit a short: filled above mid
    return 0.0


def fee_guard(entry, stop, target, fee_rate=0.00059, lots=1, lot_size=1.0, max_fee_share=0.20, maker=False, fill_probability=1.0):
    """Ensure round-trip fees don't exceed max_fee_share of risk distance.

    lot_size: units of base currency per lot (e.g. 1.0 for XRP, 0.01 for ETH, 100 for DOGE).
    fill_probability: P(maker limit entry fills). If < 1, cancelled/replaced
    orders mean the entry fee is paid multiple times, so entry_fee is scaled
    by 1/fill_probability (effective_fee = entry_fee / fill_probability).
    """
    notional = entry * lots * lot_size
    entry_fee_rate = fee_rate * 0.4 if maker else fee_rate  # maker ~60% cheaper
    exit_fee_rate = fee_rate
    entry_fee = notional * entry_fee_rate
    fp = max(float(fill_probability), 1e-6)
    effective_entry_fee = entry_fee / fp  # pay entry fee N times on retries
    exit_fee = notional * exit_fee_rate
    total_fees = effective_entry_fee + exit_fee

    risk_distance = abs(entry - stop) * lots * lot_size
    risk_amount = risk_distance * 1.0

    if risk_amount <= 0:
        return False, "zero risk distance"

    fee_share = total_fees / risk_amount if risk_amount > 0 else 1.0

    if fee_share > max_fee_share:
        return False, f"Fee share {fee_share:.2%} > {max_fee_share:.2%}"

    return True, f"Fee guard OK: fee share {fee_share:.2%}"
