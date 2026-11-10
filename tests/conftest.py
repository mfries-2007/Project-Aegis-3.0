"""Session-wide test quarantine for the execution layer's on-disk records.

Why this file exists (2026-10-02): the execution layer writes a
hash-chained forensic record of every order it attempts —

    data/execution/audit.jsonl    gate decisions (safety._audit)
    data/execution/events.jsonl   attempts / sends / rejections (event_journal)
    data/execution/demo_trades.jsonl  what the demo autopilot traded
    data/execution/demo_manual_trades.jsonl
    data/trades/completed_trades.jsonl
    data/execution/KILL_SWITCH   the arming trip-wire

Those are PRODUCTION paths, not test paths. Most test files patched
only `AUDIT_PATH` (tests/test_execution_safety.py does; nothing else
did), so every pytest run silently appended to the live journals.
Measured on one run of the five execution test files:

    audit.jsonl    +14 rows
    events.jsonl   +12 rows

The consequences were not cosmetic. The live journals acquired
BOGUS entries that read like catastrophic production failures:

  * a 1000-lot BTCUSD order at 77,900 with `balance: 10000`
    (tests/test_execution_safety.py:307 — a fixture, not a trade)
  * `REJECTED ... insufficient_margin` HTTP 400 rows
    (a canned error string from that file's FakeTransport — the
    exchange was never contacted; those orders never left the test)
  * `DELETE /v2/orders/all` cancel-all rows, i.e. the production log
    claims the system tried to flatten every order on the account
  * hundreds of ARMED / DISARMED / BLOCKED_NOT_ARMED rows

Every one of those was read as a real defect before this was caught.
It also breaks the hash chain's purpose: the journal is the record of
what was actually sent to the exchange, and it had the test suite's
imaginary orders interleaved into it.

This fixture redirects all of them to a per-session temp directory
for every test, so a test run can never touch the real record again.
Individual tests that assert on a specific path (e.g. the `audit_dir`
fixture in test_execution_safety.py) still win — they patch after
this, and monkeypatch applies in reverse order of application.
"""

import hashlib
import json

import pytest


# Module-level attributes that hold production data paths. Each entry is
# (module path, attribute name, new value inside the temp dir).
#
#   safety.*        -> arming + gate decisions
#   event_journal.* -> the hash-chained order-flow journal
#   demo_recorder.* -> completed/manual trade feeds
#   demo_trading_service.* -> the autopilot's own trade trail
_REDIRECTS = (
    # risk_engine keeps its own _audit, separate from execution.safety's,
    # and it used to recompute the directory from core.paths.DATA_DIR on
    # every call — nothing could redirect it, so it kept polluting the
    # live audit.jsonl after the safety/event_journal paths were patched.
    ("risk.risk_engine", "AUDIT_DIR", "execution"),
    ("execution.safety", "EXECUTION_DIR", "execution"),
    ("execution.safety", "AUDIT_PATH", "execution/audit.jsonl"),
    ("execution.safety", "KILL_SWITCH_PATH", "execution/KILL_SWITCH"),
    ("execution.event_journal", "EVENTS_PATH", "execution/events.jsonl"),
    (
        "execution.demo_recorder",
        "COMPLETED_TRADES_PATH",
        "trades/completed_trades.jsonl",
    ),
    (
        "execution.demo_recorder",
        "MANUAL_TRADES_PATH",
        "execution/demo_manual_trades.jsonl",
    ),
    ("app.services.demo_trading_service", "DEMO_TRADES_PATH", "execution/demo_trades.jsonl"),
    # The daily drawdown anchors. A test run that persisted these for
    # real would hand the next live session a peak equity and a loss
    # streak it never earned -- and a stale HIGH peak would refuse every
    # order for the rest of the day.
    ("execution.risk_state_store", "RISK_STATE_PATH", "execution/risk_state.json"),
    # The maker journal. MakerRestService now replays this at construction
    # to re-adopt rests that are still live on the venue after a restart,
    # and the real file really does contain orphaned orders -- it found a
    # live BTCUSD rest the moment this was switched on. Without the
    # redirect every maker test inherited that order, and assertions like
    # "the disarmed layer cancels ('BTCUSD', 777)" saw ('BTCUSD', '1')
    # instead. A test run must not depend on what the venue left behind.
    (
        "app.services.maker_rest_service",
        "MAKER_EVENTS_PATH",
        "execution/maker_events.jsonl",
    ),
    # The rotation ledger. `_ledger_path()` used to recompute itself from
    # core.paths.DATA_DIR on every call -- unredirectable, exactly like
    # risk_engine's AUDIT_DIR above -- so every scanner test appended its
    # own LIVENESS / NETWORK_OUTAGE fixtures to the PRODUCTION journal,
    # and a torn line from one run made three scanner tests fail on the
    # next read. The path is now a module attribute for this redirect.
    (
        "app.services.always_on_scanner",
        "LEDGER_PATH",
        "paper_trading/rotation_log.jsonl",
    ),
    # The latency journal. Found by auditing the file: every row in it
    # was null-stamped, which read as "decision_to_ack_ms is still not
    # being recorded" -- but the stamp path was fine and the rows were
    # fixture rows. This is the one live journal the table had missed,
    # and until now the only reason the latency tests did not pollute it
    # was that each one remembered to pass its own path. That is luck,
    # not protection: one test forgetting is all it takes.
    ("execution.latency", "LATENCY_PATH", "execution/demo_latency.jsonl"),
    # The REAL-money trade journal (operator executive order 2026-10-29).
    # Measured 2026-10-29 16:31Z: tests/test_manual_live_order_service.py
    # runs the real place_manual_live_order() against a FakeClient that
    # reports balance 100 and a FakeManager returning `entry-1` /
    # `stop-1` / `target-1`, so three IMAGINARY live trades (balance
    # 100.0, approved 40.0 -- the real account holds $2.80) were written
    # into data/live_trades/ and stayed `status: open` forever. Nothing
    # in the runtime ever calls record_close, so
    # live_autopilot._open_live_trade() then answered True on every tick
    # and refused every real candidate with "an open real-money position
    # exists". This is the only entry in this table whose omission
    # blocks real orders rather than merely muddying a log.
    ("execution.live_journal", "JOURNAL_DIR", "live_trades"),
    ("execution.live_journal", "TRADES_DIR", "live_trades/trades"),
    ("execution.live_journal", "INDEX_PATH", "live_trades/index.jsonl"),
    ("execution.live_journal", "ERRORS_PATH", "live_trades/errors.log"),
)


@pytest.fixture(scope="session")
def execution_sandbox(tmp_path_factory):
    """One temp tree for the whole test session."""
    root = tmp_path_factory.mktemp("aegis_execution_sandbox")
    return root


@pytest.fixture(autouse=True)
def quarantine_execution_records(execution_sandbox, monkeypatch):
    """Point every execution-layer on-disk record at the sandbox.

    Autouse, so no test can forget it. Cheap: a handful of attribute
    assignments, no I/O.
    """
    import importlib

    for module_path, attribute, relative in _REDIRECTS:
        try:
            module = importlib.import_module(module_path)
        except Exception:  # noqa: BLE001 - optional import, skip silently
            continue
        if not hasattr(module, attribute):
            continue
        monkeypatch.setattr(module, attribute, execution_sandbox / relative)


# ---------------------------------------------------------------------
# Operator .env quarantine (2026-10-30)
#
# config/settings.py runs load_dotenv() at IMPORT time and
# exchange/client.py imports config.settings, so the first
# `import exchange.client` in a session injects the operator's real
# .env into the test process. That file is machine-local state: since
# the 2026-10-29 executive-order turn it carries AEGIS_EXEC_ENV=live
# (and AEGIS_LIVE_CONFIRM). Measured 2026-10-30 (reproducing the
# 2026-10-29 23:21 run): once any test imported exchange.client, every
# later test that sized a DEMO order was classified as a REAL opening
# order and was refused by the live symbol allowlist
#
#     RiskGateBlocked: BTCUSD is not in the live symbol allowlist
#
# 36 failures in full-suite order, each of which passes in isolation
# or in its own group -- a demo test failing because of a file that is
# not in the repo. No test reads .env (zero references under tests/),
# so the whole family of loaders is neutralised here, at conftest
# import time, before any fixture or test body can trigger a load:
#
#   * python-dotenv's load_dotenv -- config/settings.py, the
#     module-level calls in tools/live_trade.py,
#     tools/golive_day_runbook.py and friends; every
#     `from dotenv import load_dotenv` resolves this patched
#     attribute, whenever it runs;
#   * tools.demo_autopilot.load_dotenv_if_present, this repo's own
#     reader, which ap.main() calls -- test_demo_autopilot.TestArming
#     drives main() with valid modes and reaches the load.
#
# An explicit monkeypatch.setenv inside a test still wins: this only
# stops the file from being read.


def _dotenv_never(*args, **kwargs):
    """Stand-in for dotenv.load_dotenv: no file is read here."""
    return False


try:
    import dotenv as _dotenv_module

    _dotenv_module.load_dotenv = _dotenv_never
except ImportError:  # pragma: no cover - python-dotenv is installed
    pass


@pytest.fixture(scope="session", autouse=True)
def quarantine_operator_dotenv():
    """Neutralise the repo's own .env reader for the whole session.

    A fixture rather than module-level code so the import happens with
    the suite's normal sys.path, and guaranteed to run before the first
    test body that could call ap.main().
    """
    try:
        from tools import demo_autopilot as _demo_autopilot

        _demo_autopilot.load_dotenv_if_present = _dotenv_never
    except Exception:  # noqa: BLE001 - collection must survive
        pass
    yield


# ---------------------------------------------------------------------
# Production-journal integrity guard
#
# The redirects above PREVENT writes. This is the half that survives a
# new writer appearing: it catches whatever actually reached the live
# journals during the run. It is the pre-mortem's E1 check
# (docs/PREMORTEM_XRP_REAL_MONEY_2026_10_08.md).
#
# Both checks hold while the LIVE APP is running and appending, because
# it usually is:
#
#   1. PREFIX INTACT. The bytes a journal held when the session started
#      are still its first bytes. Journals are append-only, so an
#      unchanged prefix proves nothing rewrote or truncated history --
#      which is what a torn line is.
#   2. NO TORN LINES. Every complete line appended during the run
#      parses as JSON. A half-written row is how the 2026-10-02
#      corruption showed up, and it is what broke the scanner tests.
#
# Stated limitation, not a hidden one: if the live app itself tears a
# line while the suite runs, this reports that too. Either way a journal
# lost a row, so reporting it is the right way to be wrong.
# ---------------------------------------------------------------------
PRODUCTION_JOURNALS = (
    "paper_trading/rotation_log.jsonl",
    "paper_trading/trades.jsonl",
    "paper_trading/events.jsonl",
    "paper_trading/decision_context.jsonl",
    "journal/trades.jsonl",
    "execution/audit.jsonl",
    "execution/events.jsonl",
    "execution/maker_events.jsonl",
    "trades/completed_trades.jsonl",
    # The real-money journal: it is the record of what was actually
    # ordered with real funds, and its OPEN/CLOSE rows are what the
    # autopilot's stop rules and "is a position open" check read.
    "live_trades/index.jsonl",
)

# (size, sha256) of each journal's bytes at session start.
_JOURNAL_SNAPSHOT = {}


def _torn_complete_lines(appended: bytes) -> int:
    """Complete lines appended during the run that are not valid JSON.

    An unterminated trailing fragment is deliberately IGNORED: the live
    app appends while the suite runs, so catching it mid-write is not
    evidence of anything. A torn line with more lines after it is --
    that is the shape the 2026-10-02 corruption had.
    """
    text = appended.decode("utf-8", errors="replace")
    complete, _separator, _tail = text.rpartition("\n")
    torn = 0
    for line in complete.split("\n"):
        if not line.strip():
            continue
        try:
            json.loads(line)
        except ValueError:
            torn += 1
    return torn


# Directory the journals are read from. None means core.paths.DATA_DIR.
# That indirection is not decoration: it is what lets the failure path
# itself be exercised (repoint the guard at a temp tree, tear a line,
# watch the session fail) without writing to live data to prove that a
# writer would be caught. A guard that can only be tested by corrupting
# the thing it protects does not get tested.
_JOURNAL_BASE_DIR = None


def _journal_base_dir():
    if _JOURNAL_BASE_DIR is not None:
        return _JOURNAL_BASE_DIR
    from core.paths import DATA_DIR

    return DATA_DIR


def fingerprint_journals(data_dir, relatives=PRODUCTION_JOURNALS):
    """(size, sha256) for each journal that exists under `data_dir`."""
    snapshot = {}
    for relative in relatives:
        path = data_dir / relative
        if path.exists():
            data = path.read_bytes()
            snapshot[relative] = (
                len(data),
                hashlib.sha256(data).hexdigest(),
            )
    return snapshot


def _journal_problems(snapshot, data_dir):
    """Every way a live journal can fail to have survived the run.

    Split out of the session hook so the detection itself is testable
    against a temp directory -- a guard whose only test is "it stayed
    quiet" has not been tested at all.
    """
    problems = []
    for relative, (size, digest) in snapshot.items():
        path = data_dir / relative
        if not path.exists():
            problems.append(f"{relative}: DELETED during the test run")
            continue
        data = path.read_bytes()
        if len(data) < size:
            problems.append(f"{relative}: SHRANK {size} -> {len(data)} bytes")
            continue
        if hashlib.sha256(data[:size]).hexdigest() != digest:
            problems.append(
                f"{relative}: recorded bytes REWRITTEN (prefix hash changed)"
            )
            continue
        torn = _torn_complete_lines(data[size:])
        if torn:
            problems.append(f"{relative}: {torn} torn line(s) appended")
    return problems


@pytest.fixture(scope="session", autouse=True)
def production_journal_snapshot():
    """Fingerprint the live journals before the first test can write.

    A session-scoped autouse FIXTURE, not a pytest_sessionstart hook, and
    deliberately so: this is a non-rootdir conftest, and pytest fires
    pytest_sessionstart before it imports this file, so the hook would
    silently never run and the guard would silently never guard -- which
    is precisely the bug class it exists to catch. A session fixture is
    instantiated before the first test body, so the snapshot is real.
    """
    _JOURNAL_SNAPSHOT.update(fingerprint_journals(_journal_base_dir()))
    yield


def pytest_report_header(config):
    """Say out loud that the guard is armed.

    A guard nobody can see running is a guard nobody can trust, and an
    assertion that only ever passes proves nothing. One line, every run:
    if it is missing, the guard is not loaded.
    """
    try:
        from core.paths import DATA_DIR

        present = sum(
            1 for relative in PRODUCTION_JOURNALS if (DATA_DIR / relative).exists()
        )
    except Exception:  # noqa: BLE001 - a broken header must not kill the run
        present = 0
    return (
        f"production journal guard: {present} live journal(s) watched; "
        "a test run that writes to them fails the session"
    )


def pytest_sessionfinish(session, exitstatus):
    """Fail the run if the live journals did not survive it intact."""
    problems = _journal_problems(_JOURNAL_SNAPSHOT, _journal_base_dir())

    if not problems:
        return

    reporter = session.config.pluginmanager.get_plugin("terminalreporter")
    if reporter is not None:
        reporter.write_line("")
        reporter.write_line(
            "PRODUCTION JOURNALS WERE WRITTEN TO during this test run:",
            red=True,
        )
        for problem in problems:
            reporter.write_line(f"  * {problem}", red=True)
        reporter.write_line(
            "  A test run must not touch live data. Redirect the writer"
            " in tests/conftest.py (_REDIRECTS).",
            red=True,
        )
    session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_collection_modifyitems(config, items):
    """Mark specified-but-unbuilt contracts xfail(strict=True).

    The manifest lives in tests/unimplemented_contracts.py rather than
    as a marker on each test, for three reasons: it is auditable in one
    place, it does not rewrite test bodies other agents own, and it can
    be deleted line by line as each feature lands.

    `strict=True` is the whole point and is why this is not a suppression.
    A quarantined test that starts PASSING is reported as an XPASS, which
    is a FAILURE -- so the moment someone implements `funding_paid` the
    build demands the node id come out of the manifest. Without strict,
    landing four features would have left 43 xfails silently claiming
    work that is already done.

    Tests that are real defects rather than unfinished features are NOT
    in the manifest, and stay red on purpose. See the module docstring
    there for which, and why.
    """
    from tests.unimplemented_contracts import CONTRACT_OF, UNIMPLEMENTED_CONTRACTS

    reasons = {
        contract: reason
        for contract, (reason, _node_ids) in UNIMPLEMENTED_CONTRACTS.items()
    }

    matched_contracts = set()
    for item in items:
        contract = CONTRACT_OF.get(item.nodeid)
        if contract is None:
            continue
        matched_contracts.add(contract)
        item.add_marker(
            pytest.mark.xfail(
                strict=True,
                # .get, not []: a CONTRACT_OF key with no matching entry
                # in UNIMPLEMENTED_CONTRACTS is an inconsistency in the
                # manifest, and raising KeyError here would abort the
                # whole session as an INTERNALERROR -- which reads like
                # a broken pytest install rather than a stale manifest.
                reason=f"{contract}: {reasons.get(contract, 'no reason recorded')}",
            )
        )
    del matched_contracts

    # No staleness guard on purpose. An earlier draft raised when a
    # contract matched no collected test, which sounded thorough and was
    # wrong twice over: it aborted the session as an INTERNALERROR, and it
    # fired on every legitimate targeted run (`pytest one_test.py` collects
    # one file, so its sibling contracts match nothing by construction).
    #
    # Strict xfail already covers staleness on its own, better. If a test
    # is renamed its manifest entry stops matching, the test runs
    # unmarked, and it FAILS -- because the feature is still missing. The
    # breakage surfaces as a red test that names itself, which is exactly
    # the signal a reader can act on.