"""
The decision payload contract, and the terminal's obligation to honour it.

`app/services/decision_contract.py` declares REQUIRED_DECISION_KEYS and
`validate_decision_payload`, which raises a named error when the payload
is incomplete. `TerminalStateService.build()` calls that validator and
then maps the payload into `AIState` by DIRECT SUBSCRIPT -- roughly 38
`decision["..."]` reads.

That ordering is the whole problem this file closes. The validator can
only catch what it knows about. If the terminal reads a key the contract
does not require, validation PASSES and `build()` dies further down on a
bare `KeyError` -- in the terminal, on the decision path, at runtime.

So the tests here are mostly about AGREEMENT between two lists that live
in different files and are edited by different people:

  * the keys the terminal actually reads, and
  * the keys the contract says are required.

Nothing enforced that agreement. `tests/test_always_on_scanner.py` is
the only file that touches the contract, and it does not compare them.
"""

import ast
from pathlib import Path

import pytest

from app.services.decision_contract import (
    REQUIRED_DECISION_KEYS,
    validate_decision_payload,
)

REPO = Path(__file__).resolve().parent.parent
SERVICE = REPO / "app" / "services" / "terminal_state_service.py"


def _valid_payload():
    """A payload satisfying every structural rule the validator has."""
    payload = {key: None for key in REQUIRED_DECISION_KEYS}
    payload["lifecycle"] = {"stage": "ARMED", "message": "ready"}
    return payload


# -------------------------------------------------
# What the terminal actually reads
# -------------------------------------------------

def _decision_keys_read_by_service():
    """Every `decision["key"]` subscript in TerminalStateService.

    Parsed from the source rather than hand-listed, because a hand-list
    is a third copy that drifts silently. If this returns an empty set
    the parse broke and every parity test below would pass vacuously --
    `test_the_parser_finds_keys` guards exactly that.
    """
    tree = ast.parse(SERVICE.read_text(encoding="utf-8"))
    found = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Subscript):
            continue
        target = node.value
        if not (isinstance(target, ast.Name)
                and target.id == "decision"):
            continue
        key = node.slice
        if isinstance(key, ast.Constant) and isinstance(key.value, str):
            found.add(key.value)
    return found


class TestParserIsNotVacuous:
    def test_the_parser_finds_keys(self):
        keys = _decision_keys_read_by_service()
        assert len(keys) >= 30, (
            f"only {len(keys)} decision keys parsed out of the service; "
            f"the parity tests below would pass without checking "
            f"anything. {sorted(keys)[:10]}"
        )

    def test_the_service_is_the_one_we_think_it_is(self):
        assert SERVICE.exists()
        assert "TerminalStateService" in SERVICE.read_text(
            encoding="utf-8"
        )


# -------------------------------------------------
# Agreement between contract and consumer
# -------------------------------------------------

class TestContractCoversEveryKeyTheTerminalReads:
    def test_every_read_key_is_required_by_the_contract(self):
        """THE GAP. A key read by the terminal but absent from the
        contract validates clean and then raises KeyError inside
        build() -- a runtime crash on the decision path that the
        validator existed to prevent."""
        read = _decision_keys_read_by_service()
        missing = sorted(read - set(REQUIRED_DECISION_KEYS))
        assert not missing, (
            f"the terminal reads these keys but the contract does not "
            f"require them, so validate_decision_payload() passes and "
            f"build() then raises KeyError: {missing}"
        )

    def test_the_contract_is_not_stricter_than_the_consumer(self):
        """The mirror image: a required key nobody reads is dead
        contract, which invites someone to 'simplify' the consumer and
        drop a field the UI still shows."""
        read = _decision_keys_read_by_service()
        extra = sorted(set(REQUIRED_DECISION_KEYS) - read)
        assert not extra, (
            f"the contract requires keys the terminal never reads: "
            f"{extra}. Either the consumer lost a field or the contract "
            f"is carrying dead weight."
        )

    def test_the_two_lists_are_the_same_size(self):
        """A cheap invariant that catches a one-sided edit instantly."""
        assert len(REQUIRED_DECISION_KEYS) == len(
            _decision_keys_read_by_service()
        )


# -------------------------------------------------
# The validator itself
# -------------------------------------------------

class TestValidator:
    def test_a_complete_payload_passes(self):
        validate_decision_payload(_valid_payload())  # must not raise

    def test_a_missing_key_is_named(self):
        payload = _valid_payload()
        removed = sorted(REQUIRED_DECISION_KEYS)[0]
        payload.pop(removed)
        with pytest.raises(ValueError) as exc:
            validate_decision_payload(payload)
        assert removed in str(exc.value), (
            "the error must name the missing key; an unnamed failure "
            "sends the reader hunting"
        )

    def test_every_required_key_is_actually_checked(self):
        """One key at a time. A validator that only spot-checks passes
        every test above while missing most of its own contract."""
        for key in sorted(REQUIRED_DECISION_KEYS):
            payload = _valid_payload()
            payload.pop(key)
            with pytest.raises(ValueError):
                validate_decision_payload(payload)

    def test_lifecycle_must_be_a_mapping(self):
        payload = _valid_payload()
        payload["lifecycle"] = "ARMED"
        with pytest.raises(TypeError):
            validate_decision_payload(payload)

    def test_lifecycle_needs_a_stage_and_a_message(self):
        for missing in ("stage", "message"):
            payload = _valid_payload()
            payload["lifecycle"] = {
                k: v for k, v in payload["lifecycle"].items()
                if k != missing
            }
            with pytest.raises(ValueError) as exc:
                validate_decision_payload(payload)
            assert missing in str(exc.value)

    def test_a_none_valued_key_is_still_present(self):
        """Presence, not truthiness. Most of these fields are legitimately
        None when there is no position, and a falsy check would reject a
        correct payload."""
        payload = _valid_payload()
        payload["position"] = None
        payload["risk_score"] = None
        validate_decision_payload(payload)


# -------------------------------------------------
# Order of operations
# -------------------------------------------------

class TestValidationRunsBeforeConsumption:
    def test_the_validator_is_called_before_the_mapping(self):
        """Structural, from source. If the mapping were built first, an
        incomplete payload would raise KeyError before the validator
        ever got to name the missing key."""
        source = SERVICE.read_text(encoding="utf-8")
        validate_at = source.index("validate_decision_payload(decision)")
        ai_state_at = source.index("ai = AIState(")
        assert validate_at < ai_state_at, (
            "the terminal maps the decision into AIState before "
            "validating it, so a bad payload crashes on a bare KeyError"
        )

    def test_a_payload_missing_a_mapped_key_fails_loudly_either_way(self):
        """Whichever guard fires, it must be an explicit error and not a
        silently half-built AIState."""
        payload = _valid_payload()
        payload.pop("trailing_stop")
        with pytest.raises((ValueError, KeyError)):
            validate_decision_payload(payload)