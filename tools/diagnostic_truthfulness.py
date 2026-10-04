"""Phase 4 â€” two diagnostic/reporting bugs found on 2026-10-04.

Both are the same failure class as the round-8 misdiagnosis: a tool or a
label that reports something confidently untrue, and that nobody catches
because the output looks like a result.

  1. tools/strategy_probe.py hooked StrategyEngine.evaluate with a STALE
     SIGNATURE (`wrapped(engine_self, payload)`), while the real method is
     `evaluate(self, analysis, symbol=None)` and decision_engine calls it
     with `symbol=` as a keyword. Every call raised TypeError; the bare
     `except` swallowed all 1500 of them; the tool printed an empty
     census and exited 0. "No strategies fired" was the tool being
     broken, not the market being empty.

  2. config/instruments.py printed `(1 - discount)` for BOTH "% off list"
     and "% of list", so a list-price tier announced "100.00% off list
     (fee_rate now returns 100.000% of list)" â€” two contradictory claims
     in one line, on every run, in the fee path. It also hid the real
     story: the measured ratio is 22.89x the model, which clamps the
     discount to 0.0 and means the account is charged MORE than assumed,
     not less.
"""


def test_probe_hook_signature_matches_the_real_method():
    """The probe's monkeypatch must not drift from the method it wraps.

    Asserted structurally against the real signature rather than by
    running a census: a census needs candles and takes minutes, but this
    invariant is what caused the bug and can be checked in microseconds.
    """
    import inspect

    from strategy.strategy_engine import StrategyEngine
    from tools import strategy_probe

    params = list(inspect.signature(
        StrategyEngine.evaluate).parameters)
    assert "symbol" in params, (
        f"StrategyEngine.evaluate no longer takes 'symbol' "
        f"(params: {params}) - re-check the hook in tools/strategy_probe.py "
        "for a stale wrapper signature"
    )

    # The wrapper must forward *args/**kwargs rather than restating the
    # parameter list by hand, which is exactly how it went stale before.
    source = inspect.getsource(strategy_probe)
    assert "def wrapped(" in source, (
        "the probe no longer wraps StrategyEngine.evaluate at all - the "
        "census would report nothing without saying why"
    )
    wrapper = source.split("def wrapped(", 1)[1].split(":", 1)[0]
    assert "*args" in wrapper and "**kwargs" in wrapper, (
        f"probe wrapper signature is {wrapper.strip()} - it restates the "
        "real signature by hand, which is what went stale. Use "
        "*args/**kwargs."
    )


def test_probe_refuses_to_return_an_empty_census():
    """A run where every window failed must not look like a census.

    Pinned by reading the source for the guard rather than by executing a
    full-failure probe (which would need the engine deliberately broken).
    """
    import inspect

    from tools import strategy_probe

    source = inspect.getsource(strategy_probe.run_census)
    assert "analysis_errors == len(slice_)" in source, (
        "run_census no longer refuses to return a census when every "
        "analyze() call failed - that guard is what stops a broken probe "
        "reporting 'no strategies fire'"
    )
    assert "first_error" in source, (
        "run_census no longer records the first exception - without it a "
        "total failure cannot be explained, only counted"
    )


def test_measured_tier_message_is_not_inverted():
    """`value` is the DISCOUNT, so "% off list" is value*100 and
    "% of list" is (1-value)*100. The bug printed (1-value) for both.

    Captured with redirect_stdout rather than by patching `print`:
    `_note_measured_tier` resolves print from its module globals, so
    assigning `instruments.print` does not intercept it. An earlier
    version of this test did exactly that and silently asserted against
    the PREVIOUS call's captured line - a test that could not fail.
    """
    import contextlib
    import io

    import config.instruments as instruments

    assert instruments.fee_rate("BTCUSD", "taker") > 0, (
        "sanity: a list-price tier must still charge something"
    )

    try:
        for discount in (0.0, 0.25, 0.5, 0.788):
            instruments._measured_source["value"] = None
            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer):
                instruments._note_measured_tier(discount)
            output = buffer.getvalue()
            line = next((row for row in output.splitlines()
                         if "tier now MEASURED" in row), "")
            assert line, (
                f"discount {discount}: no tier line was printed at all"
            )
            off = f"{discount * 100:.2f}% off list"
            of_list = f"{(1 - discount) * 100:.3f}% of list"
            assert off in line, (
                f"discount {discount}: expected {off!r}, got {line!r}"
            )
            assert of_list in line, (
                f"discount {discount}: expected {of_list!r}, got {line!r}"
            )
            # The two halves must be complements, not duplicates. That is
            # the exact shape of the original bug.
            if discount != 0.5:
                assert off.split("%")[0] != of_list.split("%")[0], (
                    f"discount {discount}: '% off list' and '% of list' "
                    "report the same number - one of them is inverted"
                )
    finally:
        instruments._measured_source["value"] = None


def test_probe_refuses_to_return_an_empty_census():
    """A run where every window failed must not look like a census.

    Pinned by reading the source for the guard rather than by executing a
    full-failure probe (which would need the engine deliberately broken).
    """
    import inspect

    from tools import strategy_probe

    source = inspect.getsource(strategy_probe.run_census)
    assert "analysis_errors == len(slice_)" in source, (
        "run_census no longer refuses to return a census when every "
        "analyze() call failed - that guard is what stops a broken probe "
        "reporting 'no strategies fire'"
    )
    assert "first_error" in source, (
        "run_census no longer records the first exception - without it a "
        "total failure cannot be explained, only counted"
    )

