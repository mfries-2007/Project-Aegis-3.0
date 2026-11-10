# data/live_trades — the real-money trade record

One file per trade, written by `execution/live_journal.py` when a live
order is confirmed, and rewritten in place when it closes.

| path | what |
|---|---|
| `trades/<trade_id>.json` | the whole trade: ticket, ids, caps in force, fills, exit, realized PnL and R |
| `index.jsonl` | append-only ledger: OPEN / CLOSE / NOTE, one JSON row each |
| `errors.log` | every write that failed, with timestamp and reason |

`trade_id` = `LIVE-<UTC stamp>-<SYMBOL>-<SIDE>-<LOTS>`.

## Trade file fields

- `status` — `open` then `closed`
- `opened_at_utc` / `closed_at_utc` — UTC ISO-8601
- `symbol`, `trade_mode`, `strategy`, `side`, `lots`
- `entry`, `stop_loss`, `take_profit` — the reviewed ticket prices
- `quote_at_submit` — the live quote the ticket was checked against
  (rejected if more than one venue tick away)
- `balance_before`, `approved_balance` — venue balance and the
  operator-approved allocation actually used for sizing
- `entry_order_id`, `stop_order_id`, `take_profit_order_id`
- `confirmation_phrase` — the exact phrase that authorised this order
- `caps_in_force` — `LIVE_MAX_OPEN_LOTS`, `LIVE_SYMBOL_ALLOWLIST`,
  `LIVE_ALLOWED` **as they were when the order was placed**. Snapshotted
  so a later cap change cannot rewrite what was true then.
- `fills[]` — fill rows as the venue reports them
- `exit` — reason, price, quantity, order id
- `realized` — `gross_pnl`, `fees`, `net_pnl`, `risk_amount`,
  `r_multiple`, `win`

## Rules

1. The journal is a record, never a control — nothing here sizes,
   rejects or cancels.
2. A failed write is appended to `errors.log`, never raised, never
   swallowed without trace.
3. `caps_in_force` is written once and never re-read from config.
