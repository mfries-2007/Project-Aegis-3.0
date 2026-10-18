from pathlib import Path
from core.source_lock import edit_lock
import py_compile

PATH = "tools/no_valid_candidate_diagnosis.py"

OLD_IMPORT = "from tools.execution_ready_diagnosis import STAGES, _classify  # noqa: E402"
NEW_IMPORT = ("from tools.execution_ready_diagnosis import (  # noqa: E402\n"
              "    GRADE_VERDICTS,\n"
              "    STAGES,\n"
              "    _classify,\n"
              ")")

OLD_FLOOR = '''        reasons = [str(r) for r in (candidate.get("reasons") or [])]
        if len(reasons) == 1:
            match = CONFIDENCE_REASON.search(reasons[0])
            if match:
                floor_only.append(float(match.group(1)))
                continue'''

NEW_FLOOR = '''        reasons = [str(r) for r in (candidate.get("reasons") or [])]
        if len(reasons) == 1:
            match = CONFIDENCE_REASON.search(reasons[0])
            if match:
                # A floor change only helps if the tick would ALSO clear
                # the next gates. Grade and confirmations are computed
                # independently of `valid`, so they can be read here and
                # the hypothetical counted honestly.
                verdict = str(candidate.get("verdict", "")).upper()
                stamp = candidate.get("confirmations") or {}
                if not isinstance(stamp, dict):
                    stamp = {}
                trigger = bool(stamp.get("trigger"))
                volume = bool(stamp.get("volume"))
                mtf = bool(stamp.get("mtf"))
                if str(mode).upper() == "SCALP":
                    confirmed = trigger and (volume or mtf)
                else:
                    confirmed = trigger and volume and mtf
                would_be_ready = verdict in GRADE_VERDICTS and confirmed
                floor_only.append(
                    (float(match.group(1)), would_be_ready, verdict or "<none>")
                )
                continue'''

OLD_STATS = '''    if floor_only:
        stats = _percentiles(floor_only)
        print("\nFLOOR-ONLY DEATHS (a floor change can move these)")
        print(f"  n={stats['n']}  min={stats['min']:.0f} "
              f"p50={stats['p50']:.0f} p90={stats['p90']:.0f} "
              f"max={stats['max']:.0f}")
        print(f"  highest floor that still admits >=1 tick: {stats['max']:.0f}")
        print("  admitted by floor (cumulative over floor-only ticks):")
        for floor in (72, 70, 68, 65, 62, 60, 55, 50):
            admitted = sum(1 for value in floor_only if value >= floor)
            if admitted or floor in (70, 60, 50):
                print(f"    floor {floor:3d} -> {admitted:4d} tick(s)")'''

NEW_STATS = '''    if floor_only:
        scores = [score for score, _ready, _verdict in floor_only]
        stats = _percentiles(scores)
        print("\nFLOOR-ONLY DEATHS (a floor change can move these)")
        print(f"  n={stats['n']}  min={stats['min']:.0f} "
              f"p50={stats['p50']:.0f} p90={stats['p90']:.0f} "
              f"max={stats['max']:.0f}")
        graded = sum(1 for _s, ready, _v in floor_only if ready)
        print(f"  already graded + confirmed (would be execution_ready "
              f"if valid): {graded}/{stats['n']}")
        verdicts = collections.Counter(
            verdict for _s, _r, verdict in floor_only
        )
        print("  their verdicts: " + ", ".join(
            f"{name}={n}" for name, n in verdicts.most_common(5)
        ))
        print("  admitted by floor (valid / actually execution_ready):")
        for floor in (75, 72, 70, 68, 65, 62, 60, 55, 50, 40):
            hits = [ready for score, ready, _v in floor_only
                    if score >= floor]
            if hits or floor in (70, 60, 50):
                print(f"    floor {floor:3d} -> {len(hits):4d} valid"
                      f" / {sum(1 for r in hits if r):3d} ready")'''

p = Path(PATH)
with edit_lock(PATH) as h:
    if h is None:
        raise SystemExit("could not lock " + PATH)
    t = p.read_text(encoding="utf-8")
    for old, new in ((OLD_IMPORT, NEW_IMPORT),
                     (OLD_FLOOR, NEW_FLOOR),
                     (OLD_STATS, NEW_STATS)):
        assert t.count(old) == 1, (old[:50], t.count(old))
        t = t.replace(old, new, 1)
    p.write_text(t, encoding="utf-8")
print("extended", PATH)
py_compile.compile(PATH, doraise=True)
print("compile ok")
