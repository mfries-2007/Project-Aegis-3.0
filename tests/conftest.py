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