"""
Global Constants
"""

from core.version import APP_NAME, VERSION

APPLICATION_NAME = APP_NAME
APPLICATION_VERSION = VERSION

DEFAULT_ENVIRONMENT = "development"
DEFAULT_LOG_LEVEL = "INFO"

LOG_FILE_NAME = "aegis.log"

# ----------------------------
# Delta Exchange (GLOBAL ONLY)
# ----------------------------

DELTA_REST_URL = "https://api.india.delta.exchange"

DELTA_WEBSOCKET_URL = "wss://socket.india.delta.exchange"

REQUEST_TIMEOUT = 15
MAX_RETRIES = 5
RETRY_DELAY = 2

DASHBOARD_REFRESH_SECONDS = 5

# ----------------------------
# Trading economics
#
# Authoritative per-symbol economics (lot size, tick, maker/taker fees)
# live in config/instruments.py — the single source of truth, verified
# against the exchange API and fee page (taker 0.05% + 18% GST = 0.059%).
# DEFAULT_FEE_RATE is the legacy fallback used only when a symbol has no
# instrument spec. PnL stored in trades/records is net of entry and exit
# fees including GST.
# ----------------------------

DEFAULT_FEE_RATE = 0.0005 * 1.18  # 0.059% taker incl. 18% GST

DEFAULT_SYMBOLS = ["BTCUSD", "ETHUSD", "SOLUSD", "DOGEUSD"]