"""
Professional Trading Session Engine
"""

from datetime import datetime, UTC


class SessionEngine:

    def calculate(self):

        hour = datetime.now(UTC).hour

        if 0 <= hour < 7:

            return {
                "session": "ASIA",
                "liquidity": 40,
                "volatility": 40,
            }

        elif 7 <= hour < 12:

            return {
                "session": "LONDON",
                "liquidity": 90,
                "volatility": 85,
            }

        elif 12 <= hour < 16:

            return {
                "session": "LONDON_NEWYORK",
                "liquidity": 100,
                "volatility": 100,
            }

        elif 16 <= hour < 21:

            return {
                "session": "NEWYORK",
                "liquidity": 85,
                "volatility": 90,
            }

        else:

            return {
                "session": "AFTER_HOURS",
                "liquidity": 30,
                "volatility": 35,
            }