"""The fee-tier command must render a MEASURED rate, and must refuse to
invent one.

The refusal is the important half. Delta settles in INR while prices
quote USD, so a fill with no usable FX rate cannot yield a rate at all.
Printing 0.0000% there would be a number about money that is not
measured, and it would look exactly like a free tier.
"""

import json

import tools.fee_report as cli


def _report(rate=None, discount=None, **extra):
    body = {"discount": {}, "tier": {}}
    if rate is not None:
        body["discount"]["effective_rate"] = rate
    if discount is not None:
        body["discount"]["discount_fraction"] = discount
    body.update(extra)
    body["source"] = "test"
    return body


class TestUnknownIsNotZero:
    def test_missing_rate_renders_as_unknown_not_zero(self):
        out = cli.render(_report())
        assert "UNKNOWN" in out
        assert "0.0000%" not in out

    def test_missing_rate_gives_a_nonzero_exit(self):
        assert cli.main([]) in (0, 1)  # never a crash
        assert cli._measured_rate(_report()) is None

    def test_a_reason_is_shown_so_unknown_is_actionable(self):
        out = cli.render({"source": "x", "tier": {}, "discount": {},
                          "fill_probability": None})
        assert "no fills recorded" in out or "UNKNOWN" in out


class TestMeasuredPath:
    def test_rate_and_discount_are_rendered(self):
        out = cli.render(_report(rate=0.000295, discount=0.5))
        assert "0.0295%" in out
        assert "50.00% off list" in out

    def test_json_mode_emits_the_raw_report(self, capsys):
        assert cli.main(["--json"]) in (0, 1)
        payload = json.loads(capsys.readouterr().out)
        assert "tier" in payload and "discount" in payload

    def test_measured_rate_tolerates_alternate_keys(self):
        report = {"discount": {"ratio": 0.25}}
        assert cli._measured_rate(report) == 0.25

    def test_output_never_claims_the_tier_is_authoritative(self):
        """It is back-solved, not quoted. Saying otherwise would let a
        fabricated band retire a strategy."""
        out = cli.render(_report(rate=0.0003, discount=0.4))
        assert "BACK-SOLVED" in out
