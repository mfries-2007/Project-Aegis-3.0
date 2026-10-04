# AEGIS Threat Model

## Scope

Desktop-only Python application. No HTTP server, no public API, no cloud backend. Single user, local machine. Delta Exchange is the sole external service.

## Assets

| Asset | Location | Sensitivity |
|-------|----------|-------------|
| API credentials | `.env` / env vars (`DELTA_API_KEY`, `DELTA_API_SECRET`) | Critical |
| Paper trade records | `data/paper_trading/trades.jsonl` | Low |
| Decision context logs | `data/signals/`, `data/aegis.db` | Medium |
| Historical candles | `data/candles/` | Low |
| Application code | Workspace root | Low |

## Threats

### 1. Credential Exposure

- **Threat:** API keys leaked via hardcoded values, committed `.env` files, or log output.
- **Mitigation:** Credentials loaded exclusively via `python-dotenv`. `Rules.md` prohibits hardcoded secrets. `.env` must be in `.gitignore`. Logging configuration (`config/logging_config.py`) must never serialize credential fields.
- **Impact if exploited:** Unauthorized access to Delta Exchange account, potential fund loss (mitigated by Phase 8 sandbox-only automation policy).

### 2. Data Integrity Corruption

- **Threat:** JSONL files corrupted by concurrent writes, power loss mid-append, or faulty edit operations.
- **Mitigation:** Append-only JSONL writes (one record per line), funnelled through `core/jsonl_append.py`. Session history showed that multi-line `replace_string_in_file` edits can splice incorrectly — file edits must be validated by reading back affected regions. SQLite used for structured queries with transactional guarantees.
- **Impact if exploited:** Invalid trade records, broken analysis pipeline, incorrect strategy validation results.

#### 2a. Source Corruption by Concurrent Agents

- **Threat:** Two agents editing one file interleave, splicing each
  other's fragments into the same region. Measured 2026-10-03:
  `decision/decision_engine.py` was corrupted **three times** in one
  session and `indicators/numpy_engine.py` once, all repaired, any of
  which could have shipped.
- **Mitigation:** Two independent controls, because each covers what
  the other cannot.
  1. **`core/source_lock.py`** — an advisory per-file write lock
     (`edit_lock(path)`). A second agent is refused and told who holds
     the file. Locks whose holder is provably dead are taken over
     automatically; a *damaged* lock reads as unknown-and-therefore-
     alive, so the worst case is waiting rather than a second editor.
     It coordinates cooperating agents only, which is why `AGENTS.md`
     states the convention rather than assuming the lock.
  2. **`core/syntax_verify.py`** — an AST parse-check over the 299
     decision-relevant sources (`python -m core.syntax_verify`, also a
     CI job). The lock prevents interleaving; this catches what gets
     through, including a single mis-aimed edit that no lock can
     prevent. It exists because these splices landed at *syntactically
     valid* positions — a misplaced block does not raise, it returns a
     wrong number. Scope deliberately adds `indicators/` to
     `code_fingerprint.DECISION_PACKAGES`, which omits it and so would
     miss `numpy_engine.py`.
- **Impact if mitigated:** Silent corruption of the decision path is
  caught before commit instead of shipping as a plausible backtest.

### 3. Execution Mode Bypass

- **Threat:** Paper trading logic executing in ANALYSIS mode, persisting trades when the user expects read-only behavior.
- **Mitigation:** `execution_mode_service` enforces ANALYSIS/PAPER separation. `analysis_service.py` gates `route_signal_to_paper()` behind `paper_execution_enabled()` check. Toolbar controls hidden outside PAPER mode. Legacy auto-trade path removed entirely.
- **Impact if exploited:** Unexpected virtual trade entries, confusion between real analysis signals and executed paper positions.

### 4. Supply Chain / Dependency Risk

- **Threat:** Compromised PyPI packages in `requirements.txt` (PySide6, requests, pandas, etc.).
- **Mitigation:** Pin exact versions. Review dependency updates before applying. No arbitrary package execution. Desktop-only deployment reduces attack surface vs. web apps.
- **Impact if exploited:** Arbitrary code execution on user's machine.

### 5. Exchange API Manipulation

- **Threat:** Man-in-the-middle on Delta Exchange REST/WebSocket connections; spoofed responses feeding false market data into decision engine.
- **Mitigation:** HTTPS/TLS enforced by `requests` library. HMAC signature verification via `exchange/signer.py`. WebSocket connection validation. No trust of unauthenticated endpoints for trade decisions.
- **Impact if exploited:** False signals generated, incorrect paper trades, flawed strategy research conclusions.

### 6. Local File System Access

- **Threat:** Malicious code or compromised dependency reading/writing outside `data/` directory.
- **Mitigation:** `core/paths.py` centralizes path resolution. Application operates within workspace root. No elevated privileges required. Windows desktop app runs under standard user permissions.
- **Impact if exploited:** Data exfiltration, system compromise.

### 7. Stale Data / Gap Exploitation

- **Threat:** Missing candles in historical data causing indicators to produce misleading signals during backtesting or live analysis.
- **Mitigation:** Progress.md documents known continuity gaps. Candle gap detector utility planned (Task 5). Strategy validation requires minimum sample sizes before labeling profitable.
- **Impact if exploited:** False confidence in strategy performance, poor trading decisions.

### 8. Log Injection

- **Threat:** Crafted exchange responses or symbol names containing newline/control characters injected into JSONL logs or terminal output.
- **Mitigation:** Input sanitization at exchange client boundary. Structured logging via `config/logging_config.py`. JSONL serialization handles escaping natively.
- **Impact if exploited:** Log forgery, terminal display manipulation.

## Out of Scope

- Network-level attacks (application has no listening ports)
- Multi-user authorization (single-user desktop app)
- Web-based XSS/CSRF (no web interface)
- Cloud infrastructure threats (no cloud deployment)
- Live automated trading risks (Phase 8 sandbox only, Phase 9 pending explicit approval)

## Security Review Checklist

- [ ] `.env` not committed to version control
- [ ] No `print()` statements exposing credentials
- [ ] All exchange calls use authenticated endpoints
- [ ] Execution mode gate verified before any trade persistence
- [ ] Dependencies pinned to specific versions
- [ ] JSONL append operations are atomic (single-line writes)
- [ ] Path traversal impossible via user-controlled input

</content>