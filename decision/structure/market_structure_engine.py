"""
Market Structure Engine
"""

from decision.structure.swing_detector import SwingDetector
from decision.structure.bos_detector import BOSDetector
from decision.structure.choch_detector import CHOCHDetector
from decision.structure.liquidity_engine import LiquidityEngine


class MarketStructureEngine:

    def __init__(self):

        self.swing = SwingDetector()

        self.bos = BOSDetector()

        self.choch = CHOCHDetector()

        self.liquidity = LiquidityEngine()

    def analyze(

        self,

        analysis,

    ):

        candles = analysis["candles"]

        current_price = candles[-1]["close"]

        trend = analysis["trend"]

        swings = self.swing.detect(

            candles,

        )

        bos = self.bos.detect(

            current_price,

            swings,

        )

        choch = self.choch.detect(

            trend,

            bos,

        )

        liquidity = self.liquidity.detect(

            candles,

            swings,

        )

        return {

            "swings": swings,

            "bos": bos,

            "choch": choch,

            "liquidity": liquidity,

        }