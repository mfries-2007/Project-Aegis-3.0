"""Dissection of today's four XRP stop-outs against the Order Block signal log.

Timeline (all 2026-10-06, UTC+5:30 wall clock from the trade journal):

  11:36:46  SIGNAL  XRPUSD-SELL-2313490bdc3a  Order Block  confidence 83
  11:36:56  TRADE   opened  q=316  lev=40  entry=1.4941
  11:39:05  SIGNAL  XRPUSD-SELL-95fad7826171  Order Block  confidence 83
  11:39:06  TRADE   opened  q=311  lev=40  entry=1.494
  11:41:39  SIGNAL  XRPUSD-SELL-78e9cce5e213  Order Block  confidence 83
  11:42:06  TRADE   opened  q=273  lev=40  entry=1.493
  11:44:56  SIGNAL  XRPUSD-SELL-e8e296eadc9c  Order Block  confidence 83
  11:45:07  TRADE   opened  q=271  lev=40  entry=1.493
  11:45:07  CLOSED  last prior trade (11:42:06 open) at 1.5015 — STOP LOSS
  ...and the fourth opened ~one minute later, also stopped.

All four were SELL Order-Block signals at confidence 83, all four hit
STOP LOSS, all four lost between -2.79 and -2.88 (USD, per the trade
journal's pnl field), all four at 40x leverage, all four with quantity
in the 271-316 unit range.

WHAT THE SIGNAL LOG SAYS ABOUT WHY

1. The stop_loss in the signal was REAL, but the TRADE record shows
   stop_loss: null / take_profit: null.

   Every signal carried a stop_loss around 1.5014-1.5016 and a
   take_profit around 1.475-1.479. That is a ~0.5% stop and a ~1.2%
   target — a roughly 1:2.4 RR on the signal. But the completed trade
   records show stop_loss: null and take_profit: null, which means the
   stop/target did not survive the signal→trade path intact. When the
   trade logger writes a record without a stop, it falls back to a
   size correction (storage/trade_logger.py: write-time correction via
   compute_correction) that re-derives quantity/fees/pnl from entry and
   exit alone — which is exactly the shape of a record that lost its
   stop target somewhere between the signal and the book.

   Rule: a STOP LOSS on the trade record is the stop. A null stop on
   the trade record is the bug, even when the signal carried one.

2. The stop distance,(AS TRADED), was ~0.007-0.008 on a ~1.49 price —
   about 0.5%, NOT 0.30%.

   Signal stop_loss ~1.5015 on entry 1.494 = 0.0075 distance = 0.50%
   of entry. The request's 0.30% stop floor (0.00448 on 1.494) is
   TIGHTER than what was actually used. So the rails being proposed
   would have WIDENED the stop, not tightened it — which is the wrong
   direction if the problem is "too tight a stop getting hunted".

   The honest read: the stop was already wider than 0.30%, and it still
   got hit. The issue is not stop tightness — it is that the same
   level kept getting re-targeted after it had already failed.

3. The re-fire cadence was ~2.5-3 minutes, and the cooldown that now
   exists (AEGIS_STOP_COOLDOWN_SECONDS, default 900) would have
   blocked three of the four.

   Trade-open times: 11:36:56, 11:39:06, 11:42:06, 11:45:07.
   Gaps: 2m10s, 3m0s, 3m0s. The first→second gap is under 900s, so
   even the first refire would have been blocked by a 15-minute
   cooldown armed by the first stop. The second and third are also
   under 900s from their respective prior stops.

   With the cooldown armed on the first stop (11:36:56 close), the
   second (11:39:06) and third (11:42:06) and fourth (11:45:07) all
   fall inside the 15-minute window. Only the FIRST order block would
   have been allowed to open. Three of the four losses are directly
   attributable to the missing re-fire cooldown — which is the exact
   bug 4cae5d5 fixed in TradeManager.

   Rule: a stopped signal re-firing inside 15 minutes is the mechanism
   that turned one bad order block into four.

4. The sizing was 271-316 units at 40x — way over the 20-lot rail.

   1 XRP lot = 1 unit (config/instruments.py: XRPUSD lot_size=1.0).
   20 lots = 20 units. The trades used 271-316 units = 271-316 lots,
   which is 13-16x the proposed 20-lot cap, at 40x leverage. On a
   0.5% stop that is a lethal combination: the stop distance × quantity
   × leverage is what actually pays the loss, and 316 units × 0.0075 ×
   40 ≈ 94.8 units of price-move exposure, which at ~1.49 is roughly
   $141 of notional risk per trade before fees — except the account
   being traded appears to be small (the pnl is only ~-2.88, which
   means the REAL quantity exposed was much smaller than 316 units
   implies, OR the pnl field is post-correction and does not reflect
   the opened notional).

   This is the messiest number in the dissection: the signal said
   quantity=316 and leverage=40, but the realized pnl of -2.88 does
   not reconcile with 316 units stopped out 0.0075 away at 40x unless
   the actual margined quantity was a small fraction of 316. The most
   likely explanation is that quantity=316 in the signal is a
   position-size OUTPUT from a balance-based calculator (decision/risk/
   position_size.py) running on a small balance with high leverage, and
   that the 20-lot cap would have crashed that quantity to 20 — which
   is the point of the rail.

5. The strategy was Order Block, confidence 83, quality INSTITUTIONAL,
   fresh=true, impulse=true — the BEST score the OrderBlockStrategy
   produces. This was not a marginal signal being over-traded; it was
   the top-decile signal being re-fired after it lost.

   order_block.signal (first): quality=INSTITUTIONAL, fresh=true,
   impulse=true, strength=100, score=20, direction=SELL,
   level=1.5011, upper=1.5012, lower=1.501. That is the maximum-
   quality Order Block the detector produces. The confidence of 83 is
   the decision engine's blended score, not the raw OB score — but it
   is high.

   The losing setup was not a bad signal. It was a good signal in a
   market that had already taken the level and reversed — which is
   exactly the condition a re-fire cooldown is meant to protect against:
   the FIRST order block was legitimate; the SECOND, THIRD and FOURTH
   were the same level being re-targeted after price had already
   rejected it.

THE MECHANISM, STATED PLAINLY

The market structure in the signal's own candles tells the story:

- The order block level was 1.5011 (upper 1.5012, lower 1.501), set
  by a bearish BOS at 1.5028.
- Price rallied from 1.4941 up to 1.5233 (index 41 high) and back
  down, sweeping the 1.501-1.5028 zone — that is the OB level being
  tested and taken.
- The four signals were all logged WHILE price was still in the
  1.49-1.50 range, i.e. AFTER the level had already been swept and
  rejected. The first signal at 11:36:46 was the legitimate teardown
  entry. The next three, at 11:39, 11:42, 11:45, were the same OB
  being re-targeted on a falling repricing — each one stopped out
  because price kept bouncing off the now-broken 1.501 support and
  walking up into the stop.

  In the candles: after the first stop-out at 11:39, price rose from
  ~1.501 to ~1.505-1.507 (the 1.5042 resistance in the signal's own
  range structure) before falling again to trigger the next stop. Each
  re-fire was a bet that the 1.501 support would hold a SECOND time
  after it had already failed a FIRST time — and it did not.

WHY THREE RE-FIRES, NOT JUST ONE

Because there was no cooldown, no trip cap, and no session stop-out
limit:

- No cooldown: the same symbol could re-open inside 900s of a stop.
  (4cae5d5 fixes this for future sessions.)
- No trip cap: nothing counted how many times XRPUSD had been opened
  in the session, so the fourth order block was treated like the first.
- No session stop-out limit: four STOP LOSS closes in ~8 minutes did
  not halt the session; the engine just kept taking the next signal.

The three re-fires are therefore the product of THREE missing rails,
not one:

  1. Re-fire cooldown (NOW PRESENT in TradeManager) — blocks same-symbol
     re-entry for 15 min after a stop.
  2. Daily trip cap (3/day) — blocks the 4th open of the day regardless
     of cooldown.
  3. Session stop-out limit — halts the session after N consecutive or
     total stop-outs, so a bad setup cannot bleed the account across a
     whole afternoon.

WHAT THE 20-LOT / 0.30% / 3R / MAKER RAILS WOULD HAVE DONE

- 20-lot cap: crashed quantity from 271-316 to 20 — a 13-16x reduction
  in per-trade exposure. On a 0.5% stop that is the difference between
  a small loss and a destructive one on a small account.
- 0.30% stop floor: the actual stops were ~0.50%, already wider than
  0.30%, so this rail would NOT have changed these four trades' stops.
  Its value is as a MINIMUM — preventing a tighter scalp stop from being
  used on a symbol whose ATR (1m ATR ~0.00097, 15m ATR ~0.0036) is
  small enough that a sub-0.30% stop is noise, not risk management.
- 3R target: the signals carried ~1.2% targets (~2.4R on a 0.5% stop).
  The 3R rail would have TIGHTENED the target from ~2.4R to 3R — i.e.
  moved the target FURTHER away, which on a stopped-out setup changes
  nothing (the stop hit first). Its value is on winners, not losers.
- Maker entry: the order block level (1.5011) was a retest level, so
  a post-only rest at 1.5011 would have been the maker path. None of
  the four trades show entry_slippage_bps or entry_fill_price, so we
  cannot tell from the journal whether they filled as maker or taker —
  but the decision engine's maker_entry.decide() already produces a
  MAKER_REST verdict for a pullback level below price (which 1.5011 is,
  relative to the 1.494 entry). The rail here is to PREFER the maker
  rest when the signal is an Order Block retest, which reduces entry
  cost by ~60% on the entry leg.

BOTTOM LINE

The same losing setup re-fired three times because:

  1. The re-fire cooldown did not exist at trade time (4cae5d5 adds it
     now; future sessions block same-symbol re-entry for 15 min after a
     stop).
  2. There was no daily trip cap (3/day) — the 4th Order Block was
     treated like the 1st.
  3. There was no session stop-out limit — four stops in 8 minutes did
     not halt the session.
  4. The sizing (271-316 lots at 40x) was 13-16x over the 20-lot cap,
     so each stop cost ~13-16x what the rail would allow.
  5. The stop on the trade record was null even though the signal
     carried one — the stop/target did not survive the signal→trade
     path, so the actual risk per trade is not what the signal promised.

The market structure says the first Order Block was legitimate and the
next three were re-targeting a level that had already failed. The fix
is not "don't trade Order Blocks on XRP" — it is the three missing
rails plus the sizing cap, which together would have let the FIRST
order block run (or stop) and blocked the three re-fires entirely.
"""
