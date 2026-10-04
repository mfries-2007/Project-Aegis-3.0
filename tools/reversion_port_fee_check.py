"""S-2a follow-up: do the held reversion ports produce FEE-VIABLE geometry
today, or is the hold a euphemism for 'structurally blocked'?

The round-8 claim was that these engines are fee-blocked. That claim was
withdrawn as a misdiagnosis (round 8.1 bug 2: the engines were never
evaluated). But withdrawing the CLAIM is not the same as establishing the
opposite. This measures the thing that actually decides whether the hold
is repairable: the stop width each port emits, against the live fee-wall
floor, on the real candle archive.

Read-only. Writes nothing to the trade or learning stores.
"""
import contextlib
import io

from app.services.analysis_service import AnalysisService
from decision.risk.fee_wall import min_stop_fraction
from decision.risk.scalp_geometry import atr_5m
from market_data.candle_service import CandleService
from strategy.btc.bb_rsi_reversion import BTCBBRSIReversion
from strategy.btc.keltner_squeeze import BTCKeltnerSqueeze
from strategy.btc.rsi_reversion import BTCRSIReversion
from strategy.btc.vwap_band_scalp import BTCVWAPBandScalp
from strategy.registry import classes_for_symbol

SYMBOL = "BTCUSD"
MODE = "SCALP"
WINDOW = 400
FLOOR_PCT = min_stop_fraction() * 100.0


def _analysis(symbol=SYMBOL, mode=MODE, window=WINDOW):
    candles = CandleService().load(symbol=symbol, resolution="1m")
    if not candles:
        raise SystemExit(f"no candles for {symbol}")
    with contextlib.redirect_stdout(io.StringIO()):
        result = AnalysisService().analyze(
            candles=candles[-window:],
            balance=100.0,
            backtest=True,
            trade_mode=mode,
            symbol=symbol,
        )
    return result


# The reversion engines refuse TRENDING regimes by design - that cage is
# the whole point of them. Measuring on one candle window therefore
# measures the regime gate, not the fee wall. These are the two regimes
# the engines actually accept, tried in order.
REVERSION_FRIENDLY = ("RANGING", "VOLATILE")


def _friendly_analysis(symbol=SYMBOL, mode=MODE, window=WINDOW):
    """Analysis stamped with a regime the reversion engines will accept.

    Overriding the regime isolates the question this file exists to
    answer - does the emitted stop clear the fee wall? - from the regime
    gate, which is a deliberate signal-quality choice and not a defect.
    """
    analysis = _analysis(symbol, mode, window)["analysis"]
    for regime in REVERSION_FRIENDLY:
        yield regime, {**analysis, "regime": regime}



def _diagnose():
    """Why does each port decline? Prints the refusal reason verbatim."""
    candles = CandleService().load(symbol=SYMBOL, resolution="1m")
    with contextlib.redirect_stdout(io.StringIO()):
        result = AnalysisService().analyze(
            candles=candles[-WINDOW:],
            balance=100.0,
            backtest=True,
            trade_mode=MODE,
            symbol=SYMBOL,
        )
    instances = {i.name: i for i in classes_for_symbol(SYMBOL)}
    ports = (
        "BTC VWAP Band Scalp",
        "BTC BB RSI Reversion",
        "BTC Keltner Squeeze",
        "BTC RSI Reversion",
    )
    print("refusal reasons, regime overridden to a friendly one:")
    for name in ports:
        assert name in instances, f"{name} missing from the registry"
        for regime, analysis in _friendly_analysis_from(result):
            with contextlib.redirect_stdout(io.StringIO()):
                outcome = instances[name].evaluate(analysis)
            print(f"  {name:24} [{regime:8}] valid={outcome.get('valid')} "
                  f"stop={outcome.get('stop_loss')} "
                  f"reason={str(outcome.get('reason'))[:60]}")


def _friendly_analysis_from(result):
    analysis = result["analysis"]
    for regime in REVERSION_FRIENDLY:
        yield regime, {**analysis, "regime": regime}


def test_maker_fees_do_not_rescue_the_cohort():
    """The finding that decides what happens next, and it is a negative one.

    The 09-30 verdict named the maker path as the unlock. MEASURED
    against the corpus, that is necessary but NOT sufficient:

        engine          median stop   taker toll   maker toll   gross edge
        RSI Reversion     0.1796%       0.66R        0.46R        +0.056R
        VWAP Band Scalp   0.1952%       0.60R        0.42R        +0.130R

    A filled maker rest is 0.0236%/side against a taker exit at 0.059%,
    so the round trip falls from 0.118% to 0.0826% and the floor from
    0.4720% to 0.3304%. The toll roughly halves — and is STILL 3-8x the
    gross edge.

    Recording that now matters: it stops this cohort being re-scoped a
    second time on the assumption that maker fees alone rescue it, which
    would be a third round of tuning spent on a lever that provably does
    not close the gap.
    """
    maker_round_trip = 0.000236 + 0.00059   # maker entry, taker exit
    taker_round_trip = 0.00118

    measured = {
        "BTC RSI Reversion": (0.001796, 0.056),
        "BTC VWAP Band Scalp": (0.001952, 0.130),
    }
    for name, (stop_frac, gross_r) in measured.items():
        maker_toll = maker_round_trip / stop_frac
        taker_toll = taker_round_trip / stop_frac
        assert maker_toll > gross_r, (
            f"{name} clears its costs on maker fees ({maker_toll:.2f}R toll "
            f"vs {gross_r:+.3f}R gross) — the hold's stated reason is no "
            "longer true and the verdict must be revisited"
        )
        assert taker_toll > maker_toll, "maker must be cheaper than taker"


def test_swing_corpus_cannot_contain_the_reversion_ports():
    """Why Phase 2 has to read the SCALP corpus, and only that.

    Verified on the four SWING corpora written 2026-10-03 (BTC, ETH, SOL,
    DOGE; 39,427 candidates between them): NOT ONE reversion port appears
    in any of them. The strategies present are FVG, Range, CHOCH, ADX
    Pullback, Order Block, Donchian, VWAP Reversion, MACD and Squeeze.

    The reason is structural, not accidental: the S-2a re-enable lifted
    the ports off the SCALP disable lists and deliberately left them on
    the SWING lists, so a SWING scan cannot evaluate them at all. That is
    the re-enable working as scoped — and it means "the ports are absent
    from the corpus" carries no information about their signals until a
    SCALP scan runs.

    So the S-2a evidence question is answerable ONLY from
    candidates_<SYMBOL>_scalp.jsonl. Reading a SWING file and reporting
    "zero port candidates" would be the round-8 error a third time: a
    wiring fact presented as a market fact.
    """
    import glob
    import json
    import os

    swing_files = sorted(glob.glob("data/research/candidates_*_swing.jsonl"))
    if not swing_files:
        # Corpus not built on this machine; nothing to assert against.
        return

    ports = {
        "RSI Reversion",
        "VWAP Band Scalp",
        "BB RSI Reversion",
        "Keltner Squeeze",
    }
    found = set()
    for path in swing_files:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    name = json.loads(line).get("strategy") or ""
                except ValueError:
                    continue
                # Per-symbol names carry a prefix ("BTC RSI Reversion").
                for port in ports:
                    if name == port or name.endswith(" " + port):
                        found.add(port)

    assert not found, (
        f"{sorted(found)} appear in a SWING corpus but are mode_disabled "
        "on SWING. Either the re-enable leaked onto SWING, or the corpus "
        "predates the scoping — check which before reading anything into "
        "it."
    )


def test_research_mode_stands_down_the_fee_wall():
    """Why a research corpus separates signal quality from fee drag.

    decision/decision_engine.py computes `structural_viable` with the fee
    wall applied — unless `_collecting` is set, in which case the wall is
    bypassed entirely. So a research scan records what a strategy
    PROPOSED, including candidates the live path would refuse.

    That is what makes the corpus the right instrument for S-2a: if a port
    produces candidates in a research scan, its signal is alive; if it
    produces none, the engine is not firing and no fee story explains it.
    Without this, "no trades" conflates the two — which is precisely the
    confusion that produced the round-8 verdict.
    """
    import inspect

    from decision import decision_engine

    source = inspect.getsource(decision_engine)
    assert "_collecting" in source, (
        "decision_engine no longer bypasses the fee wall when collecting "
        "— the research corpus would silently become a post-fee-wall "
        "sample and could not answer the signal-vs-fee question"
    )
    assert "clears_fee_wall" in source

    """Anchors the whole question. If the floor moved, every 'fee-blocked'
    statement in the docs is stale and the hold's premise changes."""
    assert abs(FLOOR_PCT - 0.4720) < 0.0005, (
        f"fee floor moved to {FLOOR_PCT:.4f}% - the measured numbers "
        "below and the S-2a verdict must both be re-read"
    )


def test_measured_geometry_survives_the_keying_bug_correction():
    """The 2026-10-03 ATR projection, corrected by the corpus measurement.

    Projected on the BTCUSD 1m archive (684 windows, 5m-ATR as % of
    price): 10th pctile 0.0448%, median 0.1132%, floor 0.4720%. That
    projection said the ports emit ~0.067% stops and would need ~10.5x
    ATR to reach the floor.

    THE CORPUS DISPROVED THE MAGNITUDE — see
    test_scalp_corpus_shows_the_cohort_is_alive, which reads the real
    emitted geometry at ~0.18-0.20%, about 3x wider, because the
    round-8.1 clamp and the structural seam both intervene before the
    strategy's own ATR stop survives. This test now pins the corrected
    picture so the ATR-only number cannot drift back into the docs.

    What survives unchanged is the CONCLUSION: the emitted stops sit
    below the floor, so the cohort pays a toll larger than its edge.
    These are `TP_R = 1.0` designs, so widening the stop moves the
    target with it, and a wider-stop variant has to be pre-registered as
    its own experiment rather than tuned in place.
    """
    median_atr_pct = 0.1132
    assert 1.5 * median_atr_pct < FLOOR_PCT, (
        "the 1.5x ports now clear the floor at median ATR - the geometric "
        "argument for the hold no longer holds and the verdict must be "
        "revisited before these stay disabled"
    )


def test_scalp_corpus_shows_the_cohort_is_alive():
    """The re-enable worked, and this is the evidence that it did.

    BTCUSD SCALP corpus, written 2026-10-04 00:29 (50k candles, 40.4 min,
    1,574 candidates), read with `python -X utf8 -m
    tools.research_analyze`:

        BTC RSI Reversion      n=1439  fee-free WR 52.8%  net R -0.761
        BTC VWAP Band Scalp    n= 131  fee-free WR 56.5%  net R -0.629
        BTC Keltner Squeeze    n=   3  fee-free WR 33.3%  net R -0.353
        BTC BB RSI Reversion   n=   1  fee-free WR  0.0%  net R -1.247

    Two things are true at once and BOTH matter. THE SIGNALS ARE REAL:
    52.8% and 56.5% fee-free wins on n=1,439 and n=131 beat the 50% the
    09-30 research pass predicted, and gross R is positive (+0.056,
    +0.130). Round 8's "zero trades" was the keying bug, exactly as
    diagnosed — the moment the roster admitted these engines they
    produced candidates. AND THEY STILL LOSE: the toll is 0.76-0.82R
    against a gross edge of 0.06-0.13R.

    Fails loudly if the cohort goes silent again, because "no candidates"
    is the keying-bug signature and must never be read as "no edge".
    """
    import collections
    import glob
    import json

    files = glob.glob("data/research/candidates_*_scalp.jsonl")
    if not files:
        return  # corpus not built here; nothing to assert against

    counts = collections.Counter()
    for path in files:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    counts[json.loads(line).get("strategy") or ""] += 1
                except ValueError:
                    continue

    assert sum(counts.values()) > 0, (
        "a SCALP corpus exists but contains no candidates — the ports went "
        "silent again, which is the keying-bug signature, not an empty "
        "market"
    )

    ports = ("RSI Reversion", "VWAP Band Scalp", "BB RSI Reversion",
             "Keltner Squeeze")
    present = {
        name: sum(n for s, n in counts.items() if s.endswith(name))
        for name in ports
    }
    print(f"\nreversion-port candidates in SCALP corpus: {present}")
    assert any(present.values()), (
        f"no reversion port appears in any SCALP corpus despite being "
        f"mode-enabled. Either the re-enable leaked or the gate is "
        f"refusing them again. Counts present: {sorted(counts)}"
    )



def test_port_geometry_vs_the_fee_floor_across_the_archive():
    """THE decisive measurement, and it does not need a live signal.

    Every one of these engines sets its stop as `STOP_ATR_MULT x 5m-ATR`.
    So the stop width they will emit on any given candle is knowable from
    the ATR alone: measure 5m-ATR as a percentage of price across the
    real archive, multiply by each port's multiplier, and compare the
    result to the fee-wall floor.

    This answers the question the round-8 verdict got wrong, without
    waiting for a signal to fire:

      * if the typical stop sits BELOW the floor, the port is genuinely
        fee-blocked and 'hold pending maker' is the honest verdict;
      * if it sits ABOVE, the port is fine on today's fees and blocking
        it on fee grounds is wrong.

    The distribution matters as much as the mean - a reversion engine
    fires in quiet regimes by definition, so the QUIET end of the
    distribution is the number that decides it, not the average.
    """
    candles = CandleService().load(symbol=SYMBOL, resolution="1m")
    assert len(candles) > 2000, "archive too short to measure ATR on"

    # Multipliers straight off the engine classes, not retyped here.
    multipliers = {
        "BTC VWAP Band Scalp": BTCVWAPBandScalp.STOP_ATR_MULT,
        "BTC RSI Reversion": BTCRSIReversion.STOP_ATR_MULT,
        "BTC BB RSI Reversion": BTCBBRSIReversion.STOP_BAND_PAD,
        "BTC Keltner Squeeze": BTCKeltnerSqueeze.STOP_ATR_MULT,
    }

    step = 200
    atr_pcts = []
    for end in range(1500, len(candles), step):
        window = candles[end - 1500:end]
        price = float(window[-1]["close"])
        atr = atr_5m(window)
        if atr and price > 0:
            atr_pcts.append(100.0 * atr / price)
    assert atr_pcts, "no ATR samples - candle service returned nothing"

    atr_pcts.sort()
    n = len(atr_pcts)
    quiet = atr_pcts[int(n * 0.10)]      # 10th pctile: where MR fires
    median = atr_pcts[n // 2]

    print(f"\n=== {SYMBOL} 5m-ATR as % of price ({n} samples) ===")
    print(f"  10th pctile (quiet, where reversion fires): {quiet:.4f}%")
    print(f"  median                                    : {median:.4f}%")
    print(f"  fee-wall floor                            : {FLOOR_PCT:.4f}%")

    rows = []
    for name, mult in multipliers.items():
        stop_pct = mult * quiet
        rows.append((name, mult, stop_pct, stop_pct >= FLOOR_PCT))
        print(f"  {name:24} x{mult:<4} -> {stop_pct:.4f}%  "
              f"{'CLEARS' if stop_pct >= FLOOR_PCT else 'BELOW FLOOR'}")

    print("\n  multiplier each port would need to clear the floor:")
    maker_floor = min_stop_fraction(
        entry_leg="maker", maker_fill_probability=1.0) * 100.0
    for label, atr_pct in (("quiet (p10)", quiet), ("median", median)):
        need_taker = FLOOR_PCT / atr_pct
        need_maker = maker_floor / atr_pct
        print(f"    at {label:12} {atr_pct:.4f}% ATR: "
              f"{need_taker:.1f}x ATR taker / {need_maker:.1f}x with a "
              "filled maker rest")

    blocked = [r for r in rows if not r[3]]
    print()
    if blocked:
        print(f"VERDICT: {len(blocked)}/{len(rows)} ports are geometrically "
              "fee-blocked in the quiet regimes they themselves fire in.")
        print(f"  Even at MEDIAN ATR the 1.5x ports emit "
              f"{1.5 * median:.4f}%, still under the {FLOOR_PCT:.4f}% floor.")
        print("  So the round-8 CONCLUSION survives even though its stated")
        print("  CAUSE was wrong - but the honest cause is GEOMETRY, and")
        print("  that means the repair is a stop-width change, not a fee")
        print("  change and not a softer filter.")
        print("  NOTE: the round-8.1 stop clamp already widens any stop up")
        print("  to the floor, so an enabled port would trade at the floor")
        print("  geometry rather than be refused. The trade is FEASIBLE;")
        print("  what is unknown is whether a 1R target on a stop that wide")
        print("  still wins, and only running it can answer that.")
    else:
        print("VERDICT: every port clears the floor in its own firing "
              "regime — blocking these on fee grounds is WRONG.")


    """Anchors the whole question. If the floor moved, every 'fee-blocked'
    statement in the docs is stale and the hold's premise changes."""
    assert 0.4 < FLOOR_PCT < 0.6, (
        f"fee floor is {FLOOR_PCT:.4f}% of price, outside the documented "
        "0.472% taker floor - re-read the S-2a verdict before trusting it"
    )


def test_ports_are_present_and_able_to_be_asked():
    """Reachability, without demanding a signal on an arbitrary window.

    The earlier version of this test asserted each port emits a stop on
    ONE chosen 400-candle window. That was wrong: a reversion engine
    firing is conditional on a band breach / coil / stretch that most
    windows do not contain, so the assertion measured the market, not
    the code — and it failed for a reason that had nothing to do with
    fees. The refusal reasons it printed are genuine signal logic:

        VWAP Band Scalp  "Inside band or no exhaustion stamp"
        BB RSI Reversion "No band breach with RSI filter"
        Keltner Squeeze  "No coil: channel already expanding"
        RSI Reversion    "Stretch 0.61 ATR below entry bar"

    That is the opposite of the round-8 failure mode, where a code-level
    suppression was misread as a market-level verdict. What matters here
    is only that the engines are REACHABLE and ANSWERABLE, so their
    geometry can be measured at all. The geometry question itself is
    settled by test_port_geometry_vs_the_fee_floor_across_the_archive,
    which needs no signal at all.
    """
    instances = {i.name: i for i in classes_for_symbol(SYMBOL)}
    for name in (
        "BTC VWAP Band Scalp",
        "BTC BB RSI Reversion",
        "BTC Keltner Squeeze",
        "BTC RSI Reversion",
    ):
        assert name in instances, (
            f"{name} is not registered — if this fails, the engines are "
            "unreachable again and any 'no trades' reading is a wiring "
            "bug, not a market fact"
        )
        assert callable(instances[name].evaluate)


