"""
Execution environment configuration.

Resolves the target environment (testnet vs live) from env vars and
per-request credentials. Production base URL matches
config/constants.py; the testnet base URL is Delta India's documented
demo endpoint (cdn-ind.testnet.deltaex.org).

Credentials: testnet keys come from DELTA_TESTNET_API_KEY /
DELTA_TESTNET_API_SECRET; live keys reuse DELTA_API_KEY /
DELTA_API_SECRET. Live keys must be explicitly enabled for the
"Trading" permission on the exchange side before any order can pass.
"""

import os
from dataclasses import dataclass

from exchange.endpoints import BASE_URL as LIVE_BASE_URL

# Policy lives in config.exec_policy so non-executing layers (decision,
# health reports) can ask "is live allowed?" without importing the order
# layer. Re-exported here so the live gate keeps ONE definition and every
# existing `from execution.config import LIVE_ALLOWED` caller is unchanged.
from config.exec_policy import LIVE_ALLOWED, requested_env

TESTNET_BASE_URL = "https://cdn-ind.testnet.deltaex.org"

ENV_VARS = {
    "testnet": ("DELTA_TESTNET_API_KEY", "DELTA_TESTNET_API_SECRET"),
    "live": ("DELTA_API_KEY", "DELTA_TESTNET_FORBIDDEN_MARKER"),
}

VALID_ENVS = ("testnet", "live")


@dataclass(frozen=True)
class ExecutionEnvironment:
    """Resolved, immutable description of where orders may go."""

    env: str
    base_url: str
    api_key: str
    api_secret: str

    @property
    def is_live(self):
        return self.env == "live"


class ExecutionConfigError(RuntimeError):
    """Raised when the execution environment cannot be resolved."""


# requested_env() is imported from config.exec_policy at the top of this
# module and deliberately NOT redefined here. Two definitions of the live
# gate is the failure mode this repo documents repeatedly ("two copies of
# the buffer"): they agree until someone edits one.


def resolve_environment(env=None):
    """
    Build an ExecutionEnvironment for `env` (or AEGIS_EXEC_ENV).

    Raises ExecutionConfigError when unset, unknown, not yet permitted,
    or when credentials for that environment are missing. A live
    environment additionally requires AEGIS_LIVE_CONFIRM=I_UNDERSTAND
    so that a stray AEGIS_EXEC_ENV=live cannot ever be enough.
    """
    chosen = (env or requested_env() or "").strip().lower()
    if not chosen:
        raise ExecutionConfigError(
            "Execution environment not selected: set AEGIS_EXEC_ENV "
            "to 'testnet' or 'live'."
        )
    if chosen not in VALID_ENVS:
        raise ExecutionConfigError(
            f"Unknown AEGIS_EXEC_ENV value: {chosen!r}"
        )
    if chosen == "live" and not LIVE_ALLOWED:
        raise ExecutionConfigError(
            "Live execution is not permitted yet (Phases.md rollout "
            "gates: testnet parity first). See docs/REAL_MONEY_READINESS.md."
        )
    if chosen == "live":
        confirm = os.environ.get("AEGIS_LIVE_CONFIRM", "")
        if confirm != "I_UNDERSTAND":
            raise ExecutionConfigError(
                "Live execution additionally requires "
                "AEGIS_LIVE_CONFIRM=I_UNDERSTAND."
            )

    if chosen == "testnet":
        key_var, secret_var = (
            "DELTA_TESTNET_API_KEY",
            "DELTA_TESTNET_API_SECRET",
        )
        key = os.environ.get(key_var, "")
        secret = os.environ.get(secret_var, "")
        if not key or not secret:
            raise ExecutionConfigError(
                "Testnet credentials missing: set "
                f"{key_var} and {secret_var} (demo-account API keys)."
            )
    else:
        key_var, secret_var = "DELTA_API_KEY", "DELTA_API_SECRET"
        key = os.environ.get(key_var, "")
        secret = os.environ.get(secret_var, "")
        if not key or not secret:
            raise ExecutionConfigError(
                "Live credentials missing: set DELTA_API_KEY and "
                "DELTA_API_SECRET."
            )

    base = LIVE_BASE_URL if chosen == "live" else TESTNET_BASE_URL
    return ExecutionEnvironment(
        env=chosen, base_url=base, api_key=key, api_secret=secret
    )
