from dataclasses import dataclass


@dataclass
class TerminalState:

    market: object

    portfolio: object

    positions: object

    orderbook: object

    ai: object

    history: list

    execution_mode: str = "ANALYSIS"
    paper_account: object | None = None
    paper_report: dict | None = None
    strategy_research: dict | None = None
    strategy_efficiency: dict | None = None
    maker_trial: list | None = None
    uptime: dict | None = None
    funding_goal: dict | None = None