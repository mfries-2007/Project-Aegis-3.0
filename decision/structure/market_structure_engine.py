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

        swings=None,
    ):

        candles = analysis["candles"]

        current_price = candles[-1]["close"]

        trend = analysis["trend"]

        # Swings reuse: the analysis service runs the SAME SwingDetector
        # on the SAME candles a few lines earlier (profiled 2026-10-01:
        # two identical full detections per candle, 9.2s of a 75s slice).
        # `swings` passed in = trusted precomputed (same detector, same
        # candles); None = compute, so standalone callers are unaffected.
        if swings is None:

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