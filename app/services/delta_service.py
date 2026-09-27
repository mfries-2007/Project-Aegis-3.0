"""
Delta Service
"""

from exchange.client import ExchangeClient
from market_data.product_mapper import ProductMapper
from app.services.symbol_service import symbol_service

from exchange.endpoints import (
    BALANCES,
    POSITIONS,
    POSITIONS_MARGINED,
    PRODUCTS,
)


class DeltaService:
    def __init__(self):

        self.client = ExchangeClient()

        self.products = None

    def _client_for_current_mode(self):
        """Signed client for the execution mode's environment.

        The user-facing EXECUTION MODE selection (toolbar combo:
        ANALYSIS/PAPER/DEMO) is the source of truth for READ routing —
        not the demo-automation toggle. Routing on the toggle was the
        bug: a manual demo order with automation off made the portfolio
        and positions panels read the LIVE account. DEMO mode reads the
        Delta TESTNET demo account (same place the demo orders land);
        every other mode reads the live credentials. The demo service
        owns testnet access; without testnet credentials its client
        still works for public endpoints, so we return it and let the
        signed call fail soft upstream if keys are truly absent.
        """
        from app.services.demo_trading_service import demo_trading_service
        from app.services.trade_mode_service import execution_mode_service

        if (
            str(execution_mode_service.current()).upper() == "DEMO"
            or demo_trading_service.is_enabled()
        ):
            return demo_trading_service.testnet_client()
        return self.client

    def get_wallet(self):

        # Same mode routing as get_positions(): in DEMO mode the wallet
        # must come from the testnet demo account the demo orders land
        # on, not the live account — otherwise the portfolio panel
        # shows live balance/PnL while positions show demo ones.
        client = self._client_for_current_mode()

        response = client.get(
            BALANCES,
        )

        wallets = response.get("result", [])
        if isinstance(wallets, dict):
            wallets = wallets.get("wallets", wallets.get("balances", [wallets]))

        for wallet in wallets:
            asset = str(
                wallet.get("asset_symbol", wallet.get("asset", ""))
            ).upper()
            if asset in ("USD", "USDT"):
                return wallet

        raise RuntimeError(
            "Delta Exchange returned no USD/USDT wallet balance. "
            f"Assets received: {[w.get('asset_symbol', w.get('asset')) for w in wallets]}"
        )

    def get_positions(self, symbol=None):

        from app.services.demo_trading_service import demo_trading_service

        symbol = symbol or symbol_service.current()

        if self.products is None:
            self.products = ProductMapper()

        product_id = self.products.product_id(symbol)

        if product_id is None:
            raise ValueError(f"No exchange product ID found for {symbol}.")

        client = self._client_for_current_mode()

        # Demo mode: product IDs differ on testnet — resolve them from
        # the demo service's dynamic map (same source the orders use).
        if client is not self.client:
            ids = demo_trading_service.testnet_product_ids()
            product_id = ids.get(symbol, product_id)

        response = client.get(
            POSITIONS,
            params={
                "product_id": product_id,
            },
        )

        return response.get("result", {})

    def get_all_positions(self):
        """Positions across ALL symbols in one signed call — with PnL.

        `/v2/positions/margined` (no params) returns every margined
        position including `mark_price`, `unrealized_pnl` and
        `realized_pnl` (verified on testnet 2026-09-27). The flat
        `/v2/positions` endpoint filtered by `underlying_asset_symbol`
        both missed rows (USDT is not a valid underlying — the asset
        is BTC/ETH/...) and omitted every PnL field, which is why the
        panels showed positions without PnL.
        """
        client = self._client_for_current_mode()
        response = client.get(POSITIONS_MARGINED)
        result = response.get("result", [])
        if isinstance(result, dict):
            result = [result]
        return result

    def get_products(self):

        return self.client.public_get(
            PRODUCTS,
        )
