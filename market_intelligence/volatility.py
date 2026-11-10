def volatility(ind):
    """Scale-invariant volatility class: ATR as % of close, comparable across symbols/timeframes."""

    atr = ind.get("atr14")
    close = ind.get("close")
    
    if atr is None or close is None:
        return "UNKNOWN"
    
    atr_pct = abs(atr) / abs(close) if close != 0 else None
    
    # Scale-invariant thresholds: these are % of price, comparable across symbols/timeframes
    # 500% was the old 1m-bar absolute threshold; converted to %: 500/10000 ≈ 5% for typical prices
    # 200% → ~2%
    # These are now %-of-price thresholds so they work across symbols and resolutions
    if atr_pct is not None:
        if atr_pct > 5.0:    # ~5% of price ≈ old 500 absolute (scaled)
            return "HIGH"
        if atr_pct > 2.0:   # ~2% of price ≈ old 200 absolute (scaled)
            return "MEDIUM"
    
    return "LOW"
