"""Replay recorded price events through a paper-trading engine."""

from typing import Iterable, Mapping


def replay(engine, events: Iterable[Mapping]) -> None:
    for event in events:
        engine.update_price(
            symbol=str(event["symbol"]),
            price=float(event["price"]),
            timestamp=event.get("timestamp"),
        )
