"""Prove the morning email, without sending one. Run by hand.

    python tests/check_email.py

Two things get checked, and they are the two that actually go wrong:

* **the message itself**, in all three states — candidates found, nothing
  passed, and a scan that misfired. It writes the styled version to
  a temporary folder (the path is printed) so it can be opened in a browser and
  looked at with real eyes, and it prints the plain-text alternative to the terminal, because
  **that is what a stripping client shows** and it must still read as a table
  with aligned columns rather than a run-on line;
* **the delivery accounting**, which is the mechanism that stops a doubled
  morning email — the single most visible bug this app could have.

Nothing here touches a mail server, so it costs nothing to run and needs no
credentials. To actually send one, use `python -m app.send_test`.
"""

from __future__ import annotations

import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

_SCRATCH = Path(tempfile.gettempdir()) / "market-screener-email-check.sqlite3"
for leftover in _SCRATCH.parent.glob(_SCRATCH.name + "*"):
    leftover.unlink(missing_ok=True)
os.environ["DATABASE_PATH"] = str(_SCRATCH)

from app import store  # noqa: E402
from app.email_message import (  # noqa: E402
    FOOTER_LINE,
    MAX_READING_COLUMNS,
    html_body,
    palette_for,
    subject_for,
    text_body,
)
from app.mailer import AlreadyDelivered, mask  # noqa: E402
from app.models import (  # noqa: E402
    Comparison,
    Delivery,
    DeliveryStatus,
    Reading,
    Rule,
    Run,
    RunStatus,
    SettingsSnapshot,
    ShortlistEntry,
)

#: Previews go to a temp folder, not into the project. They are something to
#: look at once, not part of the app - and a directory that exists only to be
#: git-ignored is a directory that should not have been written here.
PREVIEW_DIR = Path(tempfile.gettempdir()) / "market-screener-email-preview"

failures: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    if condition:
        print(f"  PASS  {label}")
    else:
        print(f"  FAIL  {label}{' - ' + detail if detail else ''}")
        failures.append(label)


# ------------------------------------------------------------ sample runs ----

RULES = [
    Rule(id=1, field="relative_volume_10d_calc", comparison=Comparison.GTE, value=1.5,
         label="Relative volume at least 1.5x", position=0),
    Rule(id=2, field="close", comparison=Comparison.GT, value="SMA200", value_is_field=True,
         label="Last price above its 200-day average", position=1),
    Rule(id=3, field="RSI", comparison=Comparison.BETWEEN, value=50.0, value2=70.0,
         label="14-period RSI between 50 and 70", position=2),
]

SAMPLE = [
    ("HOOD", "Robinhood Markets, Inc.", 3.1681, 108.13, 71.42, 62.4952),
    ("DE", "Deere & Company", 1.9806, 647.47, 512.30, 62.3565),
    ("CSX", "CSX Corporation", 1.5016, 51.59, 33.8811, 61.7982),
    ("FCX", "Freeport-McMoRan Inc.", 2.4697, 76.66, 49.1200, 69.2471),
    ("RIVN", "Rivian Automotive, Inc.", 1.7348, 16.97, 13.4408, 56.7635),
]


def make_run(status: RunStatus, entries: int, reason: str = "", rules: list[Rule] | None = None) -> Run:
    rules = rules or RULES
    shortlist = []
    for rank, (ticker, name, relvol, close, sma, rsi) in enumerate(SAMPLE[:entries], start=1):
        readings = [
            Reading(field="relative_volume_10d_calc", label=rules[0].label,
                    comparison=Comparison.GTE, value=relvol, threshold=1.5,
                    passed=True, margin=(relvol - 1.5) / 1.5),
            Reading(field="close", label=rules[1].label, comparison=Comparison.GT,
                    value=close, threshold=sma, threshold_field="SMA200", unit="USD",
                    passed=True, margin=(close - sma) / sma),
            Reading(field="RSI", label=rules[2].label, comparison=Comparison.BETWEEN,
                    value=rsi, threshold=50.0, threshold_high=70.0,
                    passed=True, margin=min(rsi - 50, 70 - rsi) / 10),
        ][: len(rules)]
        shortlist.append(
            ShortlistEntry(rank=rank, ticker=ticker, name=name,
                           score=sum(r.margin for r in readings), readings=readings)
        )
    return Run(
        id=42,
        started_at=datetime(2026, 8, 24, 12, 0, tzinfo=timezone.utc),
        finished_at=datetime(2026, 8, 24, 12, 0, 2, tzinfo=timezone.utc),
        duration_ms=2128,
        engine="library",
        library_version="3.2.1",
        universe_name="Market",
        universe_size=0,
        scanned=4945,
        skipped=0,
        status=status,
        reason=reason,
        settings_snapshot=SettingsSnapshot(
            engine="library", universe_name="Market", universe_size=0,
            shortlist_size=10, rules=rules,
        ),
        shortlist=shortlist,
        delivery=Delivery(),
    )


# ------------------------------------------------------------- the message ----


def check_message() -> None:
    print("\nThe message, in all three states")
    PREVIEW_DIR.mkdir(parents=True, exist_ok=True)

    found = make_run(RunStatus.COMPLETE, 5)
    empty = make_run(RunStatus.COMPLETE, 0)
    broken = make_run(
        RunStatus.FAILED, 0,
        reason="the scanner did not answer: ConnectionError: connection refused",
    )
    partial = make_run(
        RunStatus.PARTIAL, 3,
        reason="61 of 498 symbols (12%) could not be scanned, above the 10% threshold",
    )

    for name, run in (("found", found), ("empty", empty), ("failed", broken), ("partial", partial)):
        html = html_body(run, dashboard_url="https://example.invalid/")
        (PREVIEW_DIR / f"{name}.html").write_text(html, encoding="utf-8")
        (PREVIEW_DIR / f"{name}.txt").write_text(text_body(run, "https://example.invalid/"),
                                                 encoding="utf-8")

    # The subject must answer "did the morning find anything" from the inbox.
    check("subject carries the date and the count",
          subject_for(found) == "Market screener 2026-08-24 — 5 candidates", subject_for(found))
    check("an empty morning says so in the subject",
          "nothing passed" in subject_for(empty), subject_for(empty))
    check("a failed scan says so in the subject",
          "scan failed" in subject_for(broken), subject_for(broken))
    check("a partial scan is flagged in the subject",
          "PARTIAL" in subject_for(partial), subject_for(partial))

    # The accent colour IS the verdict: a failure must not arrive wearing the
    # same header as a good morning.
    check("candidates get the green accent", palette_for(found).accent == "#1a7f4b")
    check("an empty morning gets the neutral accent", palette_for(empty).accent == "#4a5b6b")
    check("a failed scan gets the red accent", palette_for(broken).accent == "#b3261e")
    check("a partial scan gets the red accent too", palette_for(partial).accent == "#b3261e")
    check(
        "no two outcomes share an accent colour",
        len({palette_for(found).accent, palette_for(empty).accent, palette_for(broken).accent}) == 3,
    )

    html = html_body(found, dashboard_url="https://example.invalid/")

    # The rules that keep it rendering in a real mail client.
    check("no <style> block (several major clients strip it)", "<style" not in html.lower())
    check("no stylesheet link (all of them strip it)", 'rel="stylesheet"' not in html.lower())
    check("no web font", "fonts.googleapis" not in html and "@font-face" not in html)
    check("no external asset of any kind",
          not re.search(r'(src|background)\s*=\s*["\']https?://', html, re.I))
    check("no background image", "background-image" not in html.lower())
    check("no flexbox or grid layout",
          "display:flex" not in html.replace(" ", "") and "display:grid" not in html.replace(" ", ""))
    check("layout is done with tables", html.count("<table") >= 2)
    check("the card is capped at 600px", "max-width:600px" in html.replace(" ", ""))
    check("text is dark grey, not pure black", "#333333" in html and "#000000" not in html)
    check("exactly one link", html.count("<a href") == 1, f"found {html.count('<a href')}")
    check("no tracking pixel",
          not re.search(r'<img[^>]*(1x1|width=["\']?1)', html, re.I))

    # Wording is compliance, not tone.
    lowered = html.lower() + text_body(found).lower()
    check("the word 'candidates' appears", "candidates" in lowered)
    # "recommend" is allowed ONLY inside the disclaimer that denies one.
    # Stripping the footer first is the difference between a real check and one
    # that fails on its own compliance line.
    without_footer = lowered.replace(FOOTER_LINE.lower(), "")
    check("nothing reads as a recommendation",
          not any(w in without_footer for w in
                  ("buy ", "sell ", "recommend", " picks", "pick of", "should ")),
          "found a recommendation-flavoured word outside the disclaimer")
    check("the footer says it is not advice", "financial advice" in lowered)
    check("the footer calls them candidates, not recommendations",
          "candidates, not recommendations" in lowered)

    # The failure must replace the table, not sit beside it.
    broken_html = html_body(broken)
    check("a failed scan sends the reason instead of a table",
          "connection refused" in broken_html and "<tr" in broken_html)
    check("a failed scan carries no shortlist rows",
          "HOOD" not in broken_html)
    check("an empty morning still has a body to send",
          "nothing passed every filter" in html_body(empty).lower())
    check("a partial scan warns before the table",
          html_body(partial).index("Partial scan") < html_body(partial).index("HOOD"))

    # The ugly client. This is the one people skip.
    text = text_body(found, "https://example.invalid/")
    rows = [line for line in text.splitlines() if re.match(r"^\s*\d+\s+[A-Z]{1,5}\s", line)]
    check("the plain-text version has one line per shortlist row", len(rows) == 5, str(len(rows)))
    ticker_starts = {line.index(line.split()[1]) for line in rows}
    check("plain-text columns are aligned, not a run-on line",
          len(ticker_starts) == 1, f"ticker column starts at {ticker_starts}")
    numeric_ends = [len(line.rstrip()) for line in rows]
    check("plain-text numeric columns share a right edge", len(set(numeric_ends)) == 1,
          str(numeric_ends))
    check("the plain-text version has a rule under the header", "---" in text)
    check("the plain-text version names the thresholds", "Measured against:" in text)

    # One consistent decimal place per column.
    for column_index, expected in ((2, 4), (3, 4), (4, 4)):
        cells = [line.split()[column_index] for line in rows]
        decimals = {len(c.split(".")[1]) if "." in c else 0 for c in cells}
        check(f"plain-text column {column_index} uses one decimal format",
              len(decimals) == 1, f"{cells} -> {decimals}")

    # The width limit an inbox enforces.
    many = RULES + [
        Rule(id=n, field=f"extra_{n}", comparison=Comparison.GT, value=0, label=f"extra {n}",
             position=n)
        for n in range(4, 9)
    ]
    wide = make_run(RunStatus.COMPLETE, 3, rules=many)
    wide_html = html_body(wide)
    shown = wide_html.count('color:#ffffff;font-weight:bold;text-align:right;">')
    check(f"never more than {MAX_READING_COLUMNS} reading columns",
          shown <= MAX_READING_COLUMNS + 1, f"{shown} right-aligned headings")
    check("and it says how many rules it left off",
          f"+{len(many) - MAX_READING_COLUMNS} more rule" in wide_html)

    print(f"  previews written to {PREVIEW_DIR} - open the .html files to look at them")


# -------------------------------------------------------------- accounting ----


def check_accounting() -> None:
    print("\nDelivery accounting - the doubled-email guard")

    check("an address is masked in the middle", mask("someone@gmail.com") == "so***@gmail.com",
          mask("someone@gmail.com"))
    check("a short local part is masked too", mask("a@b.com") == "a***@b.com", mask("a@b.com"))
    check("an unset address does not crash the mask", mask("") == "(unset)")

    snapshot = SettingsSnapshot(engine="library", universe_name="Market", universe_size=0,
                                shortlist_size=10, rules=RULES)
    run_id = store.start_run(snapshot, "library", "3.2.1")
    store.finish_run(run_id, RunStatus.COMPLETE, "", scanned=4945, skipped={}, shortlist=[])

    delivery = store.get_delivery(run_id)
    check("a fresh run starts un-attempted", delivery.status is DeliveryStatus.NOT_ATTEMPTED)

    store.mark_delivery_attempted(run_id, mask("owner@example.com"))
    delivery = store.get_delivery(run_id)
    check("the attempt is recorded BEFORE the send",
          delivery.status is DeliveryStatus.ATTEMPTED and delivery.attempted_at is not None)
    check("and it stores only the masked address",
          "@" in delivery.recipient and "owner" not in delivery.recipient, delivery.recipient)

    # This is the crash-mid-send state. A restart must NOT send again.
    stranded = store.get_run(run_id)
    import app.mailer as mailer
    try:
        deliver_run = mailer.deliver_run
        deliver_run(stranded)
        check("an attempt with no outcome refuses a second send", False, "it sent anyway")
    except mailer.AlreadyDelivered as exc:
        check("an attempt with no outcome refuses a second send", True)
        check("and says why, so it can be overridden knowingly",
              "may already have arrived" in str(exc))
    except Exception as exc:  # noqa: BLE001
        check("an attempt with no outcome refuses a second send", False, f"{type(exc).__name__}")

    store.mark_delivery_result(run_id, sent=True)
    delivery = store.get_delivery(run_id)
    check("a successful send is recorded", delivery.status is DeliveryStatus.SENT)
    check("with a sent-at timestamp", delivery.sent_at is not None)

    sent_run = store.get_run(run_id)
    try:
        mailer.deliver_run(sent_run)
        check("a run that already sent refuses a second send", False, "it sent again")
    except mailer.AlreadyDelivered:
        check("a run that already sent refuses a second send", True)
    except Exception as exc:  # noqa: BLE001
        check("a run that already sent refuses a second send", False, type(exc).__name__)

    # A failure must keep the server's own words.
    other = store.start_run(snapshot, "library", "3.2.1")
    store.finish_run(other, RunStatus.COMPLETE, "", scanned=1, skipped={}, shortlist=[])
    verbatim = "smtp.gmail.com:587 rejected the login. The server said: 535 b'5.7.8 ...'"
    store.mark_delivery_attempted(other, mask("owner@example.com"))
    store.mark_delivery_result(other, sent=False, reason=verbatim)
    delivery = store.get_delivery(other)
    check("a failed send is recorded as failed", delivery.status is DeliveryStatus.FAILED)
    check("and keeps the mail server's answer verbatim", delivery.reason == verbatim)

    summaries = {s.id: s for s in store.list_runs()}
    check("the run history carries the delivery status, so a failure never hides",
          summaries[run_id].delivery_status is DeliveryStatus.SENT
          and summaries[other].delivery_status is DeliveryStatus.FAILED)

    full = store.get_run(other)
    check("a run's own record carries its delivery outcome",
          full.delivery.status is DeliveryStatus.FAILED and verbatim in full.delivery.reason)


def check_transport() -> None:
    """Which way mail leaves, and that neither path can send by accident.

    The transport is DERIVED from which credential exists rather than set, so
    the thing worth testing is that the derivation matches intent and that the
    HTTPS path builds the right request without ever touching the network.
    """
    print("\nDelivery transport")

    import importlib
    import app.config
    import app.mailer

    def reload_with(**env):
        for key in ("RESEND_API_KEY", "MAIL_FROM"):
            os.environ.pop(key, None)
        os.environ.update(env)
        importlib.reload(app.config)
        importlib.reload(app.mailer)
        return app.mailer

    m = reload_with()
    check("with no API key the transport is SMTP", m.transport() == m.SMTP, m.transport())

    m = reload_with(RESEND_API_KEY="re_test_key")
    check("an API key alone switches it to HTTPS", m.transport() == m.HTTPS_API, m.transport())
    check("and that needs no third setting to agree with",
          m.is_configured()[0], m.is_configured()[1])

    # The HTTPS path, with the network stubbed out. Nothing leaves the machine.
    sent = {}

    class _Response:
        status_code = 200
        text = '{"id": "abc-123"}'

        @staticmethod
        def json():
            return {"id": "abc-123"}

    def fake_post(url, json=None, headers=None, timeout=None):
        sent.update(url=url, payload=json, headers=headers, timeout=timeout)
        return _Response()

    real_post = m.requests.post
    m.requests.post = fake_post
    try:
        how = m.send_message("Subject line", "<p>html</p>", "text", "owner@example.com")
    finally:
        m.requests.post = real_post

    check("the HTTPS send reports the message id back", "abc-123" in how, how)
    check("it posts to the delivery endpoint", sent["url"] == m.RESEND_ENDPOINT, sent["url"])
    check("the API key rides in the Authorization header, not the body",
          sent["headers"]["Authorization"] == "Bearer re_test_key"
          and "re_test_key" not in str(sent["payload"]))
    check("exactly one recipient is addressed", sent["payload"]["to"] == ["owner@example.com"])
    check("both a styled and a plain-text part are sent",
          sent["payload"]["html"] == "<p>html</p>" and sent["payload"]["text"] == "text")
    check("the request is bounded by a timeout", bool(sent["timeout"]))

    # A refusal must keep the API's own words rather than summarising them.
    class _Refused:
        status_code = 422
        text = '{"message":"The from address is not verified"}'

    m.requests.post = lambda *a, **k: _Refused()
    try:
        m.send_message("s", "h", "t", "owner@example.com")
        check("an API refusal raises rather than reporting success", False, "it returned")
    except m.SendFailed as exc:
        check("an API refusal raises rather than reporting success", True)
        check("and keeps the API's own words verbatim", "not verified" in str(exc), str(exc)[:90])
    finally:
        m.requests.post = real_post
        reload_with()


def main() -> int:
    print("Morning email check. Nothing is sent; no credentials needed.")
    # The store is created up front: is_configured() reads the delivery address
    # from it, and the transport checks call that.
    store.initialise()
    check_message()
    check_transport()
    check_accounting()

    print()
    if failures:
        print(f"{len(failures)} CHECK(S) FAILED:")
        for name in failures:
            print(f"  - {name}")
        return 1
    print("All email checks passed.")
    print("To actually send one: python -m app.send_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
