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
# 2026-10-03: XRPUSD and PAXGUSD joined the roster. Delta's public
# product endpoint lists exactly six live perpetuals on this venue --
# these four plus XRPUSD and PAXGUSD -- so the default symbol list now
# matches what the exchange will actually let us trade.
#
# `symbol_service.available()` feeds the autopilot scanner's rotation
# (_pairs() in app/services/always_on_scanner.py). Registering a symbol
# in config/instruments.py is NOT enough on its own: without this list
# the scanner never visits the pair and it silently never trades, which
# is the exact failure this line exists to prevent.
#
# PAXGUSD is gold-backed, not crypto -- different volatility and
# regime behaviour, and it has no measured cell yet. It is listed so
# it is reachable, not because it is proven.
DEFAULT_SYMBOLS = [
    "BTCUSD",
    "ETHUSD",
    "SOLUSD",
    "DOGEUSD",
    "XRPUSD",
    "PAXGUSD",
]
