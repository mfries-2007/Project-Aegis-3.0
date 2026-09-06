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

DEFAULT_SYMBOLS = ["BTCUSD", "ETHUSD"]