"""Prove the rules and the ranking against a rigged universe. Run by hand.

    python tests/check_scan.py

A tiny universe of a dozen liquid symbols with known behaviour proves the rules
and the ranking in seconds. A full scan spends minutes proving nothing — if the
arithmetic is wrong, it is wrong on twelve symbols too.

**Both engines run the same check.** That is the point: the `local` engine is
the answer to "what if the scanner stops", and an untested fallback is not an
answer.

Two parts:

* **Part one is offline arithmetic** — synthetic rows with hand-worked expected
  scores. It needs no network and it is where a broken margin formula shows up.
* **Part two is a live scan** through each engine, checking the invariants that
  must hold whatever the market did this morning.

This writes to a scratch database, never the real one. A plain script rather
than a test framework: it adds no dependency, it is one command, and it sits
beside `fetch_seed_universes.py`, which is the other thing here you run by hand.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Point the app at a scratch store BEFORE anything imports the settings.
_SCRATCH = Path(tempfile.gettempdir()) / "market-screener-check.sqlite3"
_SCRATCH.unlink(missing_ok=True)
os.environ["DATABASE_PATH"] = str(_SCRATCH)

from app import store  # noqa: E402
from app.engines import LIBRARY, LOCAL, seed_field_names  # noqa: E402
from app.models import Comparison, RunStatus, Rule  # noqa: E402
from app.ranking import score_row  # noqa: E402
from app.scan import ScanFailed, run_scan  # noqa: E402

#: Twelve large, liquid, long-listed US stocks. Chosen because they have years
#: of history under either engine, so a failure here is the app's fault rather
#: than a thin symbol's.
RIGGED = [
    "AAPL", "MSFT", "NVDA", "AMZN", "GOOG",
    "META", "JPM", "XOM", "JNJ", "WMT",
    "KO", "PG",
]

failures: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    if condition:
        print(f"  PASS  {label}")
    else:
        print(f"  FAIL  {label}{' - ' + detail if detail else ''}")
        failures.append(label)


# ------------------------------------------------- part one: the arithmetic --


def check_ranking() -> None:
    """Hand-worked scores, no network. Where a broken margin formula shows up."""
    print("\nPart one - the ranking arithmetic, offline")

    catalog = {}
    rules = [
        Rule(field="rv", comparison=Comparison.GTE, value=1.5, label="relative volume"),
        Rule(field="close", comparison=Comparison.GT, value="sma", value_is_field=True,
             label="above its average"),
        Rule(field="rsi", comparison=Comparison.BETWEEN, value=50.0, value2=70.0, label="rsi"),
    ]

    # Dead centre of every band: relvol 3.0 is 1.0 past a 1.5 threshold as a
    # fraction of it; 110 against an average of 100 is 0.10; RSI 60 is the
    # middle of 50-70, so 1.0. Total 2.10.
    ideal = {"rv": 3.0, "close": 110.0, "sma": 100.0, "rsi": 60.0}
    qualifies, score, readings = score_row(rules, ideal, catalog)
    check("a symbol passing every rule qualifies", qualifies)
    check("its score is the sum of the three margins", abs(score - 2.10) < 1e-6, f"got {score}")
    check("every rule produced a reading", len(readings) == 3, f"got {len(readings)}")
    check(
        "the field-to-field rule recorded the OTHER field's value as its threshold",
        readings[1].threshold == 100.0 and readings[1].threshold_field == "sma",
        f"got {readings[1].threshold} / {readings[1].threshold_field}",
    )

    # Right on the band edges: still passes, but contributes nothing.
    edge = {"rv": 1.5, "close": 100.0, "sma": 100.0, "rsi": 50.0}
    qualifies, score, _ = score_row(rules, edge, catalog)
    check("price EQUAL to its average fails a strict 'above'", not qualifies)

    edge_ok = {"rv": 1.5, "close": 100.01, "sma": 100.0, "rsi": 50.0}
    qualifies, score, _ = score_row(rules, edge_ok, catalog)
    check("a symbol exactly on the thresholds still qualifies", qualifies)
    check("and scores close to nothing", score < 0.001, f"got {score}")

    # One rule failed: not a candidate at all, whatever the others say.
    one_bad = {"rv": 9.0, "close": 110.0, "sma": 100.0, "rsi": 85.0}
    qualifies, _, readings = score_row(rules, one_bad, catalog)
    check("a huge margin elsewhere cannot rescue a failed rule", not qualifies)
    check("and the failed rule is named in the evidence", not readings[2].passed)

    # A missing value never quietly passes.
    missing = {"rv": 3.0, "close": 110.0, "sma": 100.0}
    qualifies, _, _ = score_row(rules, missing, catalog)
    check("a missing reading fails rather than passes", not qualifies)

    # Ranking order.
    rows = {
        "HIGH": {"rv": 4.5, "close": 150.0, "sma": 100.0, "rsi": 60.0},
        "MID": {"rv": 3.0, "close": 110.0, "sma": 100.0, "rsi": 60.0},
        "LOW": {"rv": 1.8, "close": 101.0, "sma": 100.0, "rsi": 52.0},
    }
    scored = sorted(
        ((t, score_row(rules, r, catalog)[1]) for t, r in rows.items()),
        key=lambda p: -p[1],
    )
    check(
        "further past the thresholds ranks higher",
        [t for t, _ in scored] == ["HIGH", "MID", "LOW"],
        str(scored),
    )


# ------------------------------------------------------ part two: live runs --


def check_engine(engine_name: str) -> None:
    print(f"\nPart two - a live scan through the {engine_name} engine")

    store.update_settings(scan_engine=engine_name, active_universe="Rigged")
    store.restore_default_rules()

    expected_fields = set(seed_field_names(engine_name).values())
    rules = store.list_rules(active_only=True)
    named = {r.field for r in rules} | {str(r.value) for r in rules if r.value_is_field}
    check(
        "the seeded rules name this engine's own field names",
        named <= expected_fields,
        f"{named} vs {expected_fields}",
    )

    try:
        run_id = run_scan()
    except ScanFailed as exc:
        check(f"the {engine_name} scan completed", False, exc.reason)
        return

    run = store.get_run(run_id)
    assert run is not None

    print(
        f"  run {run.id}: {run.status.value}, {run.scanned} scanned, "
        f"{run.skipped} skipped, {len(run.shortlist)} on the shortlist, "
        f"{run.duration_ms} ms"
    )
    if run.reason:
        print(f"  reason: {run.reason}")
    for entry in run.shortlist:
        readings = "  ".join(
            f"{r.field}={r.value}{'' if r.threshold_high is None else ''}"
            for r in entry.readings
        )
        print(f"    {entry.rank}. {entry.ticker:6s} score {entry.score:7.3f}   {readings}")

    check("a run was recorded", run.status is not RunStatus.RUNNING)
    check("the engine stamped its name on the run", run.engine == engine_name)
    check("the library version was stamped", bool(run.library_version))
    check(
        "the settings snapshot carries the rules that produced it",
        len(run.settings_snapshot.rules) == len(rules),
    )
    check(
        "scanned + skipped never exceeds the universe",
        run.scanned + run.skipped <= run.universe_size or run.universe_size == 0,
        f"{run.scanned} + {run.skipped} vs {run.universe_size}",
    )
    check(
        "the shortlist is no longer than the configured size",
        len(run.shortlist) <= run.settings_snapshot.shortlist_size,
    )
    check(
        "every shortlisted symbol passes EVERY active rule",
        all(r.passed for e in run.shortlist for r in e.readings),
    )
    check(
        "every shortlisted symbol carries a reading for every rule",
        all(len(e.readings) == len(rules) for e in run.shortlist),
    )
    check(
        "each score is the sum of its own margins",
        all(
            abs(e.score - sum(r.margin for r in e.readings)) < 1e-5 for e in run.shortlist
        ),
    )
    check(
        "the shortlist is ranked by score, highest first",
        all(
            a.score >= b.score
            for a, b in zip(run.shortlist, run.shortlist[1:])
        ),
    )
    check(
        "ranks are 1..n with no gaps",
        [e.rank for e in run.shortlist] == list(range(1, len(run.shortlist) + 1)),
    )

    if not run.shortlist:
        print("  note: nothing satisfied every rule. That is a normal morning, not a fault.")


def main() -> int:
    print(f"Rigged-universe check. Scratch store: {_SCRATCH}")
    check_ranking()

    store.initialise()
    store.create_universe("Rigged", RIGGED, source="tests/check_scan.py")
    print(f"\nRigged universe: {len(RIGGED)} symbols - {', '.join(RIGGED)}")

    for engine_name in (LIBRARY, LOCAL):
        check_engine(engine_name)

    print()
    if failures:
        print(f"{len(failures)} CHECK(S) FAILED:")
        for name in failures:
            print(f"  - {name}")
        return 1
    print("All checks passed for both engines.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
