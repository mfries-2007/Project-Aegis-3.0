"""
AEGIS Trade Mode Service

Controls the active trading style.

SCALP:
Short-duration opportunities with tighter
entry requirements and faster targets.

SWING:
Higher-timeframe continuation setups with
stricter structural confirmation.
"""


class TradeModeService:

    MODES = (
        "SCALP",
        "SWING",
    )

    def __init__(self):

        self._mode = "SCALP"

    def set_mode(self, mode):

        mode = str(mode).upper()

        if mode not in self.MODES:
            raise ValueError(
                f"Invalid trade mode: {mode}"
            )

        self._mode = mode

    def get_mode(self):

        return self._mode

    def is_scalp(self):

        return self._mode == "SCALP"

    def is_swing(self):

        return self._mode == "SWING"