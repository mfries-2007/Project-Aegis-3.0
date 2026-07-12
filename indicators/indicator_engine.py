"""
Indicator Engine
"""

from indicators.adx import adx
from indicators.atr import atr
from indicators.bollinger import bollinger
from indicators.ema import ema
from indicators.macd import macd
from indicators.momentum import momentum
from indicators.rsi import rsi
from indicators.sma import sma
from indicators.vwap import vwap


class IndicatorEngine:

    def calculate(self, candles):

        return {

            "sma20": sma(candles, 20),

            "sma200": sma(candles, 200),

            "ema20": ema(candles, 20),

            "ema50": ema(candles, 50),

            "rsi14": rsi(candles, 14),

            "macd": macd(candles),

            "atr14": atr(candles, 14),

            "adx14": adx(candles, 14),

            "bollinger": bollinger(candles, 20),

            "vwap": vwap(candles),

            "momentum": momentum(candles, 10),

        }