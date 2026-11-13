"""A risk size below one exchange lot must refuse, not round up to a lot.

The 2026-11-12 ETH ADX Pullback trade is the case: 0.4% of a $30 balance across
a 25.14-point stop sizes 0.0048 ETH, which is 0.48 of the 0.01 ETH lot. The
automation promoted that to one lot, opening 2.1x the risk the cap allowed.
"""
import sys

sys.path.insert(0, ".")

from paper_trading.automation import PaperAutomation

ENTRY = 1988.3
STOP = 2013.4357
LEVERAGE = 37.78901372300961


class _Storage:
    @staticmethod
    def load_latest():
        return []


class _Engine:
    storage = _Storage()

    @staticmethod
    def available_margin():
        return 30.0


class _Paper:
    engine = _Engine()


def _decision(position_size):
    return {
        "symbol": "ETHUSD",
        "side": "SELL",
        "entry": ENTRY,
        "stop_loss": STOP,
        "take_profit": 1900.325,
        "position_size": position_size,
        "leverage": LEVERAGE,
        "strategy": "ETH ADX Pullback",
        "confidence": 92,
    }


def test_eth_sub_lot_risk_size_is_refused_on_a_30_balance():
    auto = PaperAutomation(_Paper())

    # 0.4% of $30 across a 25.14-point stop = 0.00477 ETH = 0.48 lot.
    quantity = auto.quantity_for_decision(_decision(0.00477), "ETHUSD")

    assert quantity == 0.0
    assert "below one lot" in auto.last_action
    assert "0.00477" in auto.last_action


def test_a_five_percent_size_still_opens_five_lots():
    auto = PaperAutomation(_Paper())

    # 5% of $30 = $1.50 / 25.14 = 0.0597 ETH, floored to 5 lots of 0.01.
    quantity = auto.quantity_for_decision(_decision(0.0597), "ETHUSD")

    assert quantity == 0.05


def test_zero_size_from_the_engine_is_refused_not_promoted():
    auto = PaperAutomation(_Paper())

    assert auto.quantity_for_decision(_decision(0.0), "ETHUSD") == 0.0
    assert "below one lot" in auto.last_action
