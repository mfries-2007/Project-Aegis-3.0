"""
Delta Exchange WebSocket Message Builders
"""

from __future__ import annotations

from typing import Iterable


class WebSocketMessages:

    @staticmethod
    def subscribe(channels: list[dict]) -> dict:

        return {
            "type": "subscribe",
            "payload": {
                "channels": channels
            },
        }

    @staticmethod
    def unsubscribe(channels: list[dict]) -> dict:

        return {
            "type": "unsubscribe",
            "payload": {
                "channels": channels
            },
        }

    @staticmethod
    def ticker(symbols: Iterable[str]) -> dict:

        return {
            "name": "v2/ticker",
            "symbols": list(symbols),
        }

    @staticmethod
    def orderbook(symbols: Iterable[str]) -> dict:

        return {
            "name": "ob_l2",
            "symbols": list(symbols),
        }

    @staticmethod
    def trades(symbols: Iterable[str]) -> dict:

        return {
            "name": "trades",
            "symbols": list(symbols),
        }

    @staticmethod
    def funding() -> dict:

        return {
            "name": "funding_rate"
        }

    @staticmethod
    def heartbeat_disable() -> dict:

        return {
            "type": "disable_heartbeat"
        }

    @staticmethod
    def ping() -> dict:

        return {
            "type": "ping"
        }