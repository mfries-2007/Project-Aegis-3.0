# Live XRPUSD contract + fee check — 2026-10-11

Source fetched live from the Delta live product endpoint:
`https://api.india.delta.exchange/v2/products/XRPUSD`

This note captures the live numbers I verified before any live-money path is
enabled. Do not edit the figures by hand; refresh from the endpoint if needed.

## Contract

- symbol: XRPUSD
- type: perpetual_futures
- state: live
- trading_status: operational
- contract_value: 1
- contract_unit_currency: XRP
- tick_size: 0.0001
- initial_margin: 1%
- maintenance_margin: 0.5%
- default_leverage: 100.000000000000000000
- position_notional_limit: 1250000
- max_leverage_notional: 100000
- position_size_limit: 300000
- impact_size: 45523 contracts
- is_quanto: False
- liquidation_penalty_factor: 0.2

## Fees

- taker_commission_rate: 0.0005 (0.05%)
- maker_commission_rate: 0.0002 (0.02%)

Round-trip scenarios on live endpoint numbers:

- taker both sides: 0.1%
- maker both sides: 0.04%
- taker + maker: 0.07%

## Repo mismatch note

The repo currently assumes a higher XRP fee default than the live endpoint.
The repo path is built around ~0.059% per side, i.e. a ~0.472% round trip fee
wall. The live endpoint currently says taker 0.05% and maker 0.02%, so a
taker-only round trip is ~0.100% on the live endpoint numbers.

This matters before any live XRP math is trusted: the repo fee wall may already
be more conservative than reality, OR the real live account schedule may differ
again from the public endpoint.

## API key requirement

Per the config docstring and Delta API docs, a live key used for orders must be
enabled for Trading permission and IP-whitelisted. Read-only access is not
enough for order placement.
