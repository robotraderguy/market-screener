"""Prove the dashboard's failure states. Run by hand.

    python tests/check_dashboard.py

Every page renders fine against a healthy run store, and that proves nothing.
The rule that matters — **every page always loads** — is invisible until
something is wrong, so this drives the states that actually break dashboards:

* an empty store, before the screener has ever run;
* a last run that FAILED;
* a run that only PARTIALLY completed;
* a run whose email failed to send;
* a past run naming a field the engine no longer offers;
* the field catalog UNREACHABLE, which is the one that turns a generated
  Filters page into a blank form with no explanation;
* the whole-market universe offered to an engine that cannot scan it.

It runs the real app in-process against a scratch store. Nothing is sent and
the real database is never touched.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

_SCRATCH = Path(tempfile.gettempdir()) / "market-screener-dash-check.sqlite3"
for leftover in _SCRATCH.parent.glob(_SCRATCH.name + "*"):
    leftover.unlink(missing_ok=True)
os.environ["DATABASE_PATH"] = str(_SCRATCH)
# Never send while checking pages.
os.environ["SMTP_PASSWORD"] = "your_app_password_here"

from fastapi.testclient import TestClient  # noqa: E402

from app import store  # noqa: E402
from app.engines import get_engine  # noqa: E402
from app.models import (  # noqa: E402
    Comparison,
    Reading,
    Rule,
    RunStatus,
    SettingsSnapshot,
    ShortlistEntry,
)
from app.web import app  # noqa: E402

PAGES = ["/", "/history", "/universe", "/filters", "/settings"]

failures: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    if condition:
        print(f"  PASS  {label}")
    else:
        print(f"  FAIL  {label}{' - ' + detail if detail else ''}")
        failures.append(label)


def all_pages_load(client: TestClient, note: str) -> dict[str, str]:
    """Every page, every time. A 500 here is the whole point of this script."""
    bodies: dict[str, str] = {}
    for path in PAGES:
        response = client.get(path)
        bodies[path] = response.text
        check(
            f"{path} loads {note}",
            response.status_code == 200,
            f"HTTP {response.status_code}",
        )
        # A stack trace reaching a reader is a second failure on top of the first.
        check(
            f"{path} shows no traceback {note}",
            "Traceback (most recent call last)" not in response.text,
        )
    return bodies


def snapshot(rules: list[Rule], universe: str = "Market") -> SettingsSnapshot:
    return SettingsSnapshot(
        engine="library", universe_name=universe,
        universe_size=0 if universe == "Market" else 500,
        shortlist_size=10, rules=rules,
    )


DEFAULT_RULES = [
    Rule(id=1, field="relative_volume_10d_calc", comparison=Comparison.GTE, value=1.5,
         label="Relative volume at least 1.5x"),
    Rule(id=2, field="close", comparison=Comparison.GT, value="SMA200", value_is_field=True,
         label="Price above its 200-day average"),
    Rule(id=3, field="RSI", comparison=Comparison.BETWEEN, value=50.0, value2=70.0,
         label="RSI between 50 and 70"),
]


def sample_entry(rank: int, ticker: str, relvol: float) -> ShortlistEntry:
    readings = [
        Reading(field="relative_volume_10d_calc", label="Relative volume",
                comparison=Comparison.GTE, value=relvol, threshold=1.5, passed=True,
                margin=(relvol - 1.5) / 1.5),
        Reading(field="close", label="Above its average", comparison=Comparison.GT,
                value=110.0, threshold=100.0, threshold_field="SMA200", passed=True,
                margin=0.1),
        Reading(field="RSI", label="RSI", comparison=Comparison.BETWEEN, value=60.0,
                threshold=50.0, threshold_high=70.0, passed=True, margin=1.0),
    ]
    return ShortlistEntry(rank=rank, ticker=ticker, name=f"{ticker} Inc.",
                          score=sum(r.margin for r in readings), readings=readings)


def main() -> int:
    print(f"Dashboard failure-state check. Scratch store: {_SCRATCH}\n")
    store.initialise()
    client = TestClient(app, raise_server_exceptions=False)

    # ---- 1. the empty store -------------------------------------------
    print("An empty store — the screener has never run")
    bodies = all_pages_load(client, "with no runs")
    check("the Scan page says so in plain words",
          "Nothing has been scanned yet" in bodies["/"])
    check("and names when the first scan will fire",
          "first scheduled scan is" in bodies["/"])
    check("History says so too rather than showing a bare table",
          "No runs yet" in bodies["/history"])
    check("Settings reports the last run as never",
          ">Never<" in bodies["/settings"])

    # ---- 2. a FAILED last run ------------------------------------------
    print("\nA last run that failed")
    run_id = store.start_run(snapshot(DEFAULT_RULES), "library", "3.2.1")
    store.finish_run(run_id, RunStatus.FAILED,
                     "the scanner did not answer: ConnectionError: connection refused",
                     scanned=0, skipped={}, shortlist=[])
    bodies = all_pages_load(client, "with a failed run")
    check("the Scan page leads with the failure, not a stale success",
          "The scan did not complete" in bodies["/"])
    check("and shows the reason verbatim",
          "connection refused" in bodies["/"])
    check("and explains why there is no shortlist rather than showing a blank table",
          "There is no shortlist for this run" in bodies["/"])
    check("History marks it failed", 'tag bad">Failed' in bodies["/history"])

    # ---- 3. a PARTIAL run with skips and a failed send -----------------
    print("\nA partial run whose email also failed")
    run_id = store.start_run(snapshot(DEFAULT_RULES, "S&P 500"), "library", "3.2.1")
    store.finish_run(
        run_id, RunStatus.PARTIAL,
        "61 of 498 symbols (12%) could not be scanned, above the 10% threshold",
        scanned=437,
        skipped={f"SYM{n}": "no row returned (unknown to the scanner)" for n in range(61)},
        shortlist=[sample_entry(1, "AAA", 4.0), sample_entry(2, "BBB", 1.6)],
    )
    store.mark_delivery_attempted(run_id, "ow***@example.com")
    store.mark_delivery_result(
        run_id, sent=False,
        reason="smtp.gmail.com:587 rejected the login. The server said: 535 b'5.7.8 ...'",
    )
    bodies = all_pages_load(client, "with a partial run")
    check("the partial state is announced above the table",
          "This scan only partly completed" in bodies["/"])
    check("the run stamp says how many were skipped", "61 skipped" in bodies["/"])
    check("the skipped symbols are listed for pruning", "Skipped symbols" in bodies["/"])
    check("the failed send appears on the run stamp",
          "Failed to send" in bodies["/"])
    check("the mail server's own words are kept", "5.7.8" in bodies["/"])
    check("Settings surfaces the failed send too",
          "5.7.8" in bodies["/settings"])
    check("a shortlist still renders with its evidence",
          "AAA" in bodies["/"] and "vs SMA200" in bodies["/"])
    check("a row that crushed it and one that scraped through differ",
          'margin-bar" style="width:100%' in bodies["/"]
          and 'margin-bar" style="width:6%' in bodies["/"],
          "margin bars are not differentiating")
    check("the export offers CSV and Excel for this run",
          f"/api/runs/{run_id}/export.csv" in bodies["/"]
          and f"/api/runs/{run_id}/export.xlsx" in bodies["/"])

    export = client.get(f"/api/runs/{run_id}/export.csv")
    check("a partial run's export carries its status, not a healthier one",
          "partial" in export.text)

    # ---- 4. an EMPTY shortlist is a state, not a bug --------------------
    print("\nA run that found nothing")
    run_id = store.start_run(snapshot(DEFAULT_RULES), "library", "3.2.1")
    store.finish_run(run_id, RunStatus.COMPLETE, "no symbol satisfied every active rule",
                     scanned=4945, skipped={}, shortlist=[])
    bodies = all_pages_load(client, "with an empty shortlist")
    check("it reads as a working morning, not a broken page",
          "The scan ran. Nothing passed the filters." in bodies["/"])
    check("and says that is normal",
          "This is a normal morning" in bodies["/"])

    # ---- 5. a past run naming a RETIRED field ---------------------------
    print("\nA past run measuring a field the engine no longer offers")
    retired_rules = DEFAULT_RULES + [
        Rule(id=9, field="a_field_that_no_longer_exists", comparison=Comparison.GT,
             value=1.0, label="A field since removed"),
    ]
    run_id = store.start_run(snapshot(retired_rules), "library", "3.2.1")
    entry = sample_entry(1, "OLD", 3.0)
    entry.readings.append(
        Reading(field="a_field_that_no_longer_exists", label="A field since removed",
                comparison=Comparison.GT, value=42.0, threshold=1.0, passed=True, margin=41.0)
    )
    store.finish_run(run_id, RunStatus.COMPLETE, "", scanned=4945, skipped={},
                     shortlist=[entry])
    body = client.get(f"/runs/{run_id}").text
    check("the retired column is kept, not dropped",
          "a_field_that_no_longer_exists" in body)
    check("the reading the run recorded is still shown", "42.00" in body)
    check("and the field is marked retired", "retired" in body)

    # ---- 6. the field CATALOG unreachable -------------------------------
    print("\nThe field catalog unreachable")
    import app.engines.library_engine as library_engine

    original_url = library_engine.METAINFO_URL
    engine = get_engine("library")
    original_cache = engine._catalog
    library_engine.METAINFO_URL = "http://127.0.0.1:9/does-not-exist"
    engine._catalog = None
    try:
        bodies = all_pages_load(client, "with no catalog")
        check("the Filters page explains itself in one plain line",
              "field catalog could not be read" in bodies["/filters"])
        check("and keeps the existing rules visible and readable",
              "relative_volume_10d_calc" in bodies["/filters"])
        check("and does not offer an empty dropdown with no reason",
              "Adding a rule needs the field catalog" in bodies["/filters"])
        check("Settings reports the data source as not answering",
              "Not answering" in bodies["/settings"])
        add = client.post("/filters/add",
                          data={"field": "RSI", "comparison": "gt", "value": "50"},
                          follow_redirects=False)
        check("a rule cannot be added while the catalog is unreachable",
              "not%20be%20added" in add.headers.get("location", "")
              or "cannot+be+added" in add.headers.get("location", ""),
              add.headers.get("location", "")[:120])
    finally:
        library_engine.METAINFO_URL = original_url
        engine._catalog = original_cache

    # ---- 7. Market offered to an engine that cannot scan it -------------
    print("\nThe whole-market universe under the per-symbol engine")
    store.update_settings(scan_engine="local", active_universe="Default")
    bodies = all_pages_load(client, "on the local engine")
    check("Market is shown as unavailable rather than offered",
          "Not available" in bodies["/universe"])
    check("and the page says why in one line",
          "works symbol by symbol" in bodies["/universe"])
    activate = client.post("/universe/activate", data={"name": "Market"},
                           follow_redirects=False)
    check("and switching to it is refused rather than left to hang at 6 a.m.",
          "tone=bad" in activate.headers.get("location", ""),
          activate.headers.get("location", "")[:120])
    store.update_settings(scan_engine="library")

    # ---- 8. compliance, which gets screenshotted ------------------------
    print("\nCompliance — this app gets filmed")
    bodies = all_pages_load(client, "for the compliance pass")

    # Scanned where the SHORTLIST lives. The Filters page is excluded on
    # purpose: it lists the data source's own field names, and a catalog
    # entry called `gross_profit` is a field you may filter on, not this app
    # presenting a profit. The disclaimer is stripped first for the same
    # reason it was in the email check - it is allowed to say "recommendation"
    # precisely because it is denying one.
    disclaimer_start = "This screener names"
    presented = ""
    for path in ("/", "/history"):
        body = bodies[path]
        presented += body.split(disclaimer_start)[0].lower()

    for word in ("picks", "buy now", "recommend", "profit", "returns",
                 "p&l", "gain of"):
        check(f"the word {word.strip()!r} is never presented to the reader",
              word not in presented)
    check("no dollar gain figure is shown", "+$" not in presented)
    check("the shortlist is called candidates", "candidate" in presented)

    joined = " ".join(bodies.values()).lower()
    check("the footer denies advice", "financial advice" in joined)
    check("and says these are candidates for the reader's own research",
          "for your own research" in joined)
    settings_body = bodies["/settings"]
    check("the owner's address is never shown whole",
          "@" not in settings_body.split("Currently")[1].split("</span>")[0]
          or "***" in settings_body)

    # ---- 9. no live-updating machinery ----------------------------------
    print("\nStatic by design")
    js = client.get("/static/app.js").text
    check("no polling", "setInterval" not in js)
    check("no websocket", "WebSocket" not in js)
    check("no server-sent events", "EventSource" not in js)
    check("scroll reveals use IntersectionObserver, not a scroll listener",
          "IntersectionObserver" in js and 'addEventListener("scroll"' not in js)
    check("every page carries a render stamp",
          all("Rendered" in body for body in bodies.values()))

    print()
    if failures:
        print(f"{len(failures)} CHECK(S) FAILED:")
        for name in failures:
            print(f"  - {name}")
        return 1
    print("All dashboard checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
