"""AEGIS Boot-Gate Health Persistence

Boot-time health check that validates strategy validity, account projection
validity, and datastore health. Writes data/paper_trading/boot_status.json.

This is read-only diagnostic — it does NOT tune thresholds, adjust confidence
floors, or bypass any guards. It merely reports what the live decision engine
would reject on a given tick.

Usage (from project root, .venv python):
    python -X utf8 -m tools.boot_status
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

# Ensure .venv python path is used
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Project-relative paths
DATA_DIR = Path("data/paper_trading")
BOOT_STATUS_PATH = DATA_DIR / "boot_status.json"

ROTATION_LOG = Path("data/paper_trading/rotation_log.jsonl")
INITIAL_BALANCE = Path("data/paper_trading/initial_balance.json")
TRADES_JSONL = Path("data/paper_trading/trades.jsonl")


def _count_rotation_rejects():
    """Count REJECT entries and why patterns from rotation_log.jsonl."""
    if not ROTATION_LOG.exists():
        return {"total": 0, "rejects": 0, "not_valid": 0, "conf_below_floor": 0,
                "conf<70+not_valid+no_trigger_stamp+no_side": 0, "other_blockers": 0}

    total = 0
    rejects = 0
    not_valid = 0
    conf_below_floor = 0
    pattern_count = 0
    other_blockers = 0

    with open(ROTATION_LOG, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except (json.JSONDecodeError, ValueError):
                continue

            total += 1
            if row.get("event") != "REJECT":
                continue

            rejects += 1
            why = row.get("why", "") or ""

            # Check for not_valid in why
            if "not_valid" in why:
                not_valid += 1

            # Check for confidence below floor
            # Pattern: conf<70+not_valid+no_trigger_stamp+no_side
            # but also plain conf<70
            import re
            conf_match = re.search(r"conf(<70|<72|<65|<75)", why)
            if conf_match:
                try:
                    floor_val = int(conf_match.group(1)[5:])
                    if row.get("confidence", 0) < floor_val:
                        conf_below_floor += 1
                except (ValueError, IndexError):
                    pass

            # Check for the dominant pattern: conf<70+not_valid+no_trigger_stamp+no_side
            if re.search(r"conf<70\+not_valid\+no_trigger_stamp\+no_side", why):
                pattern_count += 1
            elif re.search(r"conf<72\+not_valid\+no_trigger_stamp\+no_side", why):
                pattern_count += 1
            elif re.search(r"conf<65\+not_valid\+no_trigger_stamp\+no_side", why):
                pattern_count += 1

            # Count other blockers (any + in why that is not the dominant pattern)
            tokens = why.split("+")
            has_not_valid = any("not_valid" in t for t in tokens)
            has_conf = any(t.startswith("conf") for t in tokens)
            if has_not_valid and has_conf:
                # Already counted above
                pass
            elif "+" in why:
                other_blockers += 1

    return {
        "total": total,
        "rejects": rejects,
        "not_valid": not_valid,
        "conf_below_floor": conf_below_floor,
        "conf<70+not_valid+no_trigger_stamp+no_side": pattern_count,
        "other_blockers": other_blockers,
    }


def _check_strategy_validity():
    """Check strategy validity using the strategy engine.

    Returns a dict with strategy validity status and reasons.
    Read-only: does not modify any strategy state or thresholds.
    """
    try:
        from strategy.strategy_engine import StrategyEngine
        engine = StrategyEngine()

        # Read the last candle window to evaluate
        from market_data.candle_service import CandleService
        candles = CandleService().load(symbol="BTCUSD", resolution="1m")
        if not candles:
            return {
                "strategy_valid": False,
                "strategy_reason": "no_candles_available",
                "regime": "unknown",
            }

        # Evaluate a sample analysis window (last 150 candles)
        window = candles[-150:]
        analysis = {
            "symbol": "BTCUSD",
            "indicators": {"atr14": 0.0},
            "regime": "ranging",  # default assumption
            "price": candles[-1]["close"],
        }

        try:
            strategy_block = engine.evaluate(analysis, symbol="BTCUSD")
            strategies = strategy_block.get("strategies", [])
            if not strategies:
                return {
                    "strategy_valid": False,
                    "strategy_reason": "no_strategies_fired",
                    "regime": analysis.get("regime", "unknown"),
                }

            # Check the first strategy's validity
            signal = strategies[0]
            valid = signal.get("valid", False)
            reason = signal.get("reason", "none")

            return {
                "strategy_valid": bool(valid),
                "strategy_reason": reason,
                "regime": analysis.get("regime", "unknown"),
                "strategy_name": signal.get("strategy", "unknown"),
                "confidence": signal.get("confidence", 0),
            }
        except Exception as e:
            return {
                "strategy_valid": False,
                "strategy_reason": f"engine_error: {type(e).__name__}",
                "regime": "unknown",
            }

    except ImportError as e:
        return {
            "strategy_valid": False,
            "strategy_reason": f"import_error: {e}",
            "regime": "unknown",
        }
    except Exception as e:
        return {
            "strategy_valid": False,
            "strategy_reason": f"strategy_check_failed: {type(e).__name__}",
            "regime": "unknown",
        }


def _check_account_projection():
    """Check account projection validity using the account projection module.

    Returns a dict with account projection validity status and key metrics.
    Read-only: does not modify any account state or leverage settings.
    """
    try:
        from decision.risk.account_projection import AccountProjection
        from config.symbol_env import symbol_env

        proj = AccountProjection()

        # Get symbol config
        symbol = "BTCUSD"
        min_conf = float(symbol_env(symbol, "min_entry_confidence") or 70)

        # Evaluate with a sample balance
        test_balance = float(symbol_env(symbol, "initial_balance") or 1000.0)

        # Calculate projection - this is read-only, just reads the state
        result = proj.calculate(
            balance=test_balance,
            entry=float(symbol_env(symbol, "entry") or 0),
            stop_loss=float(symbol_env(symbol, "stop_loss") or 0),
            take_profit=float(symbol_env(symbol, "take_profit") or 0),
        )

        return {
            "account_projection_valid": bool(result.get("valid", False)),
            "affordable": bool(result.get("affordable", False)),
            "required_leverage": result.get("required_leverage"),
            "maximum_leverage": result.get("maximum_leverage"),
            "margin_required": result.get("margin_required"),
            "available_margin": result.get("available_margin"),
            "leverage": result.get("leverage"),
            "reason": result.get("reason", "none"),
            "min_confidence": min_conf,
        }

    except ImportError as e:
        return {
            "account_projection_valid": False,
            "affordable": False,
            "required_leverage": None,
            "maximum_leverage": None,
            "margin_required": None,
            "available_margin": None,
            "leverage": None,
            "reason": f"import_error: {e}",
        }
    except Exception as e:
        return {
            "account_projection_valid": False,
            "affordable": False,
            "required_leverage": None,
            "maximum_leverage": None,
            "margin_required": None,
            "available_margin": None,
            "leverage": None,
            "reason": f"account_projection_check_failed: {type(e).__name__}",
        }


def _check_datastore_health():
    """Check datastore health: rotation log, trades ledger, initial balance.

    Returns a dict with datastore health status.
    Read-only: only reads files, does not modify any data.
    """
    health = {
        "rotation_log": {"exists": False, "readable": False, "entries": 0},
        "trades_ledger": {"exists": False, "readable": False, "last_trade": None},
        "initial_balance": {"exists": False, "value": None},
        "boot_status_path": {"exists": False, "writable": False},
    }

    # Check rotation log
    if ROTATION_LOG.exists():
        health["rotation_log"]["exists"] = True
        health["rotation_log"]["readable"] = True
        entries = 0
        try:
            with open(ROTATION_LOG, encoding="utf-8", errors="replace") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        entries += 1
        except (IOError, OSError):
            health["rotation_log"]["readable"] = False
        health["rotation_log"]["entries"] = entries

    # Check trades ledger
    if TRADES_JSONL.exists():
        health["trades_ledger"]["exists"] = True
        health["trades_ledger"]["readable"] = True
        last_trade = None
        try:
            with open(TRADES_JSONL, encoding="utf-8", errors="replace") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        try:
                            row = json.loads(line)
                            opened = row.get("opened_at")
                            if opened:
                                last_trade = opened
                        except (json.JSONDecodeError, ValueError):
                            pass
        except (IOError, OSError):
            health["trades_ledger"]["readable"] = False
        health["trades_ledger"]["last_trade"] = last_trade

    # Check initial balance
    if INITIAL_BALANCE.exists():
        health["initial_balance"]["exists"] = True
        health["initial_balance"]["readable"] = True
        try:
            with open(INITIAL_BALANCE, encoding="utf-8", errors="replace") as f:
                content = f.read().strip()
                health["initial_balance"]["value"] = content or None
        except (IOError, OSError):
            health["initial_balance"]["readable"] = False

    # Check boot_status.json path
    health["boot_status_path"]["exists"] = BOOT_STATUS_PATH.exists()
    health["boot_status_path"]["writable"] = os.access(str(BOOT_STATUS_PATH), os.W_OK) if BOOT_STATUS_PATH.exists() else True

    return health


def main():
    """Run boot-time health check and write boot_status.json.

    Outputs to stderr for logging; the JSON report is written to
    data/paper_trading/boot_status.json.
    """
    import datetime

    stderr = sys.stderr

    stderr.write("=" * 72 + "\n")
    stderr.write("AEGIS BOOT-GATE HEALTH CHECK\n")
    stderr.write("=" * 72 + "\n")
    stderr.write(f"Started at: {datetime.datetime.now().isoformat()}\n")
    stderr.write("\n")

    # 1. Rotation log analysis
    stderr.write("[1/4] Analyzing rotation log...\n")
    rotation_stats = _count_rotation_rejects()
    stderr.write(f"  Total rotation entries: {rotation_stats['total']}\n")
    stderr.write(f"  REJECT entries: {rotation_stats['rejects']}\n")
    stderr.write(f"  not_valid rejections: {rotation_stats['not_valid']} "
                  f"({100.0 * rotation_stats['not_valid'] / rotation_stats['rejects']:.1f}% of rejects)\n" if rotation_stats['rejects'] else "  not_valid rejections: N/A\n")
    stderr.write(f"  conf<70+not_valid+no_trigger_stamp+no_side: "
                  f"{rotation_stats['conf<70+not_valid+no_trigger_stamp+no_side']}\n")
    stderr.write(f"  Other blockers: {rotation_stats['other_blockers']}\n")
    stderr.write(f"  Confidence below floor: {rotation_stats['conf_below_floor']}\n")
    stderr.write("\n")

    # 2. Strategy validity check
    stderr.write("[2/4] Checking strategy validity...\n")
    strategy_check = _check_strategy_validity()
    stderr.write(f"  Strategy valid: {strategy_check['strategy_valid']}\n")
    if not strategy_check['strategy_valid']:
        stderr.write(f"  Reason: {strategy_check['strategy_reason']}\n")
    stderr.write(f"  Regime: {strategy_check['regime']}\n")
    stderr.write(f"  Confidence: {strategy_check['confidence']}\n")
    stderr.write("\n")

    # 3. Account projection validity check
    stderr.write("[3/4] Checking account projection validity...\n")
    account_check = _check_account_projection()
    stderr.write(f"  Account projection valid: {account_check['account_projection_valid']}\n")
    stderr.write(f"  Affordable: {account_check['affordable']}\n")
    stderr.write(f"  Required leverage: {account_check['required_leverage']}\n")
    stderr.write(f"  Maximum leverage: {account_check['maximum_leverage']}\n")
    stderr.write(f"  Margin required: {account_check['margin_required']}\n")
    stderr.write(f"  Available margin: {account_check['available_margin']}\n")
    stderr.write(f"  Current leverage: {account_check['leverage']}\n")
    if not account_check['account_projection_valid']:
        stderr.write(f"  Reason: {account_check['reason']}\n")
    stderr.write("\n")

    # 4. Datastore health check
    stderr.write("[4/4] Checking datastore health...\n")
    datastore = _check_datastore_health()
    stderr.write(f"  Rotation log: {datastore['rotation_log']['entries']} entries, "
                  f"{'readable' if datastore['rotation_log']['readable'] else 'not readable'}\n")
    stderr.write(f"  Trades ledger: {'readable' if datastore['trades_ledger']['readable'] else 'not readable'}\n")
    stderr.write(f"  Initial balance: {'set' if datastore['initial_balance']['value'] else 'not found'}\n")
    stderr.write(f"  Boot status path: {'exists' if datastore['boot_status_path']['exists'] else 'not created yet'}\n")
    stderr.write("\n")

    # 5. Overall health score
    stderr.write("-" * 72 + "\n")
    health_score = 100.0

    # Deduct for not_valid rejections (max 50 points)
    if rotation_stats['rejects'] > 0:
        not_valid_ratio = rotation_stats['not_valid'] / rotation_stats['rejects']
        health_score -= min(50.0, not_valid_ratio * 50.0)

    # Deduct for strategy invalid
    if not strategy_check['strategy_valid']:
        health_score -= 20.0

    # Deduct for account projection invalid
    if not account_check['account_projection_valid']:
        health_score -= 20.0

    # Deduct for datastore issues
    if not datastore['rotation_log']['readable']:
        health_score -= 5.0
    if not datastore['trades_ledger']['readable']:
        health_score -= 5.0
    if not datastore['initial_balance']['value']:
        health_score -= 5.0

    health_score = max(0.0, health_score)
    stderr.write(f"  OVERALL HEALTH SCORE: {health_score:.1f}/100\n")
    stderr.write("\n")

    if health_score >= 70:
        stderr.write("  VERDICT: HEALTHY — system can operate.\n")
    elif health_score >= 50:
        stderr.write("  VERDE: DEGRADED — trade may be blocked by validity gates.\n")
    else:
        stderr.write("  VERDANT: UNHEALTHY — significant blockers detected; no trade until fixed.\n")

    stderr.write("-" * 72 + "\n")

    # Write boot_status.json
    boot_report = {
        "timestamp": datetime.datetime.now().isoformat(),
        "health_score": round(health_score, 1),
        "rotation_stats": rotation_stats,
        "strategy_check": strategy_check,
        "account_check": account_check,
        "datastore": datastore,
        "verdict": (
            "HEALTHY" if health_score >= 70
            else ("DEGRADED" if health_score >= 50 else "UNHEALTHY")
        ),
    }

    # Ensure data directory exists
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    with open(BOOT_STATUS_PATH, "w", encoding="utf-8") as f:
        json.dump(boot_report, f, indent=2, ensure_ascii=False)

    stderr.write(f"\nBoot status written to: {BOOT_STATUS_PATH}\n")
    stderr.write("=" * 72 + "\n")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())