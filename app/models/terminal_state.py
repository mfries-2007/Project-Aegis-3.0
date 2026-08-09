from dataclasses import dataclass


@dataclass
class TerminalState:

    market: object

    portfolio: object

    positions: object

    orderbook: object

    ai: object

    history: list