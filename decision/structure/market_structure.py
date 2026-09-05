from decision.structure.bos_detector import BOSDetector
from decision.structure.choch_detector import CHOCHDetector


class MarketStructure:

    def __init__(self):

        self.bos = BOSDetector()

        self.choch = CHOCHDetector()

    def detect(

        self,

        current_price,

        swings,

        trend,

    ):

        bos = self.bos.detect(

            current_price,

            swings,

        )

        choch = self.choch.detect(

            trend,

            bos,

        )

        return {

            "bos": bos,

            "choch": choch,

        }