# AEGIS Environment

## Requirements

- Python 3.14+ (development uses 3.14.6).
- Windows desktop (Qt Widgets via PySide6). No web frontend, no hosted
  services.
- Network access to Delta Exchange only when live market/account data is
  needed; everything else runs offline.

## Environment variables

| Variable | Purpose | Typical value |
| --- | --- | --- |
| `DELTA_API_KEY` | Delta Exchange API key | set only for live connectivity |
| `DELTA_API_SECRET` | Delta Exchange API secret | set only for live connectivity |
| `LOG_LEVEL` | Root logger level (`config/settings.py`) | `INFO` (`DEBUG`/`WARNING`/`ERROR` also valid) |
| `APP_ENV` | Runtime environment selector | `development` |

No secret values belong in this file or in source control. `.env` is
git-ignored; only `.env.example` is tracked.

## Local setup

1. Clone the repository and open a terminal at its root.
2. Create a virtual environment: `python -m venv .venv`.
3. Activate it on Windows: `.venv\Scripts\Activate.ps1`.
4. Install dependencies: `python -m pip install -r requirements.txt`.
5. Copy `.env.example` to `.env`.
6. Set Delta credentials only if live exchange data is required.
7. Run tests: `python -m pytest`.
8. Start the desktop application: `python main.py`.
9. Run a historical launcher, for example:
   `python -m backtesting.backtest_launcher.launch_btc_scalp`.

## Offline mode

Historical candle datasets (`data/candles/`), the SQLite cache
(`data/aegis.db`), paper trading, backtests, and reports all run without a
Delta API key. Live panels require credentials and connectivity; without them
they show an unavailable state rather than stale data presented as live.

## Logging

- Destination: `data/logs/aegis.log`, rotated by
  `config/logging_config.py` (5 MB per file, 5 backups), plus console output.
- Format: `timestamp | LEVEL | logger | message`.
- Never log API secrets, signed payloads, or sensitive account data
  (`Rules.md`). Log files are git-ignored.

## External accounts and keys

- A Delta Exchange account/API key is required only for authenticated or live
  market connectivity.
- Historical candle files and paper trading can run locally without external
  accounts.

## Troubleshooting

- **`ModuleNotFoundError` on startup** — the virtual environment is not
  activated or dependencies were not installed (step 4).
- **Live panels show unavailable data** — check that `.env` exists, the Delta
  key/secret are set, and connectivity works; `diagnostics/` contains
  ad-hoc scripts for testing exchange reachability.
- **No log file appears** — ensure the `data/` directory is writable; the
  logger creates `data/logs/` on first run.
- **Tests fail on candle-dependent cases** — regenerate or restore the
  tracked datasets under `data/candles/` (see `Schema.md` for the format).
