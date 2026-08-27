"""Building the morning email: subject, styled body, and the plain-text twin.

Nothing here sends anything — `app/mailer.py` does that. This module turns one
run into one message, and it is the only place the message's wording and look
are decided.

**Wording is compliance, not tone.** What this app produces are *candidates for
the reader's own research*. Nothing in the subject, the body or the footer may
read as a recommendation, a pick, or advice.

**Why the look is pinned rather than left to taste.** An automated email that
arrives looking like a debug dump gets read like one. The layout is small,
fixed and identical every morning so the reader recognises it before reading a
word — and the header bar's colour carries the morning's verdict, so a failed
scan can never arrive wearing the same face as a good one.

The rendering rules that keep it working in real mail clients:

* **inline styles only** — a `<style>` block is stripped by several major
  clients and a stylesheet link by all of them;
* **tables for layout**, never flexbox or grid; this is the one context where a
  layout table is the correct answer;
* **no web fonts, no background images, no external assets** — they fail closed,
  and a client blocking remote content shows the reader a hole;
* **no tracking pixel**; it is one person's own mail.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.models import Reading, Run, RunStatus, ShortlistEntry

#: Past about five reading columns the table stops being readable on a phone.
#: The mail shows the rules in order and says "+N more"; the rest are on the
#: dashboard. A table that scrolls sideways in a mail client is worse than a
#: table that admits it left something out.
MAX_READING_COLUMNS = 5


@dataclass(frozen=True)
class Palette:
    """One colour set per outcome. The header bar is the verdict."""

    accent: str
    header: str
    stripe: str
    label: str


#: Green for a morning that found something, neutral for one that did not, red
#: for a scan that misfired. The red row is the one that matters: a failure
#: must not arrive looking like a good morning.
PALETTES = {
    "found": Palette(accent="#1a7f4b", header="#14663c", stripe="#f1f8f4", label="candidates"),
    "empty": Palette(accent="#4a5b6b", header="#3a4855", stripe="#f2f5f8", label="nothing passed"),
    "broken": Palette(accent="#b3261e", header="#8f1e18", stripe="#fdf2f1", label="scan problem"),
}

TEXT = "#333333"
MUTED = "#777777"
HAIRLINE = "#eeeeee"
FONT = "Arial, Helvetica, sans-serif"

FOOTER_LINE = (
    "Automated output from your own market screener, for your own research. "
    "These are candidates, not recommendations, and nothing here is financial advice."
)


def palette_for(run: Run) -> Palette:
    """Which colour this morning wears."""
    if run.status in (RunStatus.FAILED, RunStatus.PARTIAL):
        return PALETTES["broken"]
    return PALETTES["found"] if run.shortlist else PALETTES["empty"]


def subject_for(run: Run) -> str:
    """The inbox line must answer "did the morning find anything" on its own."""
    day = run.started_at.strftime("%Y-%m-%d")
    if run.status is RunStatus.FAILED:
        return f"Market screener {day} — scan failed"
    count = len(run.shortlist)
    tail = "nothing passed" if not count else f"{count} candidate{'s' if count != 1 else ''}"
    if run.status is RunStatus.PARTIAL:
        return f"Market screener {day} — {tail} (PARTIAL scan)"
    return f"Market screener {day} — {tail}"


# ------------------------------------------------------------- the columns --


@dataclass(frozen=True)
class Column:
    """One reading column, with the formatting decided once for the whole column."""

    field: str
    heading: str
    decimals: int
    thousands: bool


def _columns_for(run: Run) -> tuple[list[Column], int]:
    """The reading columns, and how many rules were left off the table.

    Taken from the run's OWN rule set, so the email and the dashboard's Scan
    page can never tell different stories about the same run — and so a run
    from last month keeps last month's columns.
    """
    rules = run.settings_snapshot.rules
    shown = rules[:MAX_READING_COLUMNS]
    columns: list[Column] = []
    for rule in shown:
        values = [
            r.value
            for entry in run.shortlist
            for r in entry.readings
            if r.field == rule.field and isinstance(r.value, (int, float))
        ]
        # One consistent format per COLUMN. A column mixing 12.5 and 12.5301 is
        # the fastest way to make generated output look unfinished; and a
        # column of share counts rendered to two decimals looks equally wrong,
        # so a column whose values are all large is shown as whole numbers.
        big = bool(values) and all(abs(v) >= 1000 for v in values)
        columns.append(
            Column(
                field=rule.field,
                heading=_heading(rule.field),
                decimals=0 if big else 2,
                thousands=big,
            )
        )
    return columns, len(rules) - len(shown)


#: Suffixes a scanner tacks onto a field name that carry no meaning for a
#: reader. Dropping them is the difference between a column headed
#: "relative volume 10d" and one headed "relative volume 1…".
_NOISE_SUFFIXES = (" calc", " basic")

#: Wider than this and the column heading starts pushing the table past what an
#: inbox will show on a phone.
_MAX_HEADING = 20


def _heading(field: str) -> str:
    """A short column heading. The rule's full sentence belongs on the page."""
    pretty = field.replace("_", " ").replace("|", " ")
    for suffix in _NOISE_SUFFIXES:
        if pretty.endswith(suffix):
            pretty = pretty[: -len(suffix)]
    return pretty if len(pretty) <= _MAX_HEADING else pretty[: _MAX_HEADING - 1] + "…"


def _format(value: object, column: Column) -> str:
    if value is None:
        return "—"
    if isinstance(value, (int, float)):
        if column.thousands:
            return f"{value:,.0f}"
        return f"{value:.{column.decimals}f}"
    return str(value)


def _reading_of(entry: ShortlistEntry, field: str) -> Reading | None:
    for reading in entry.readings:
        if reading.field == field:
            return reading
    return None


def _threshold_text(reading: Reading | None) -> str:
    """What the rule measured against, as a person would say it."""
    if reading is None:
        return "—"
    if reading.threshold_high is not None:
        return f"{reading.threshold}–{reading.threshold_high}"
    if reading.threshold_field:
        return f"> {reading.threshold_field}"
    return str(reading.threshold)


# ---------------------------------------------------------------- the HTML --


def _cell(content: str, *, align: str = "left", bold: bool = False, color: str = TEXT,
          size: str = "14px", width: str = "") -> str:
    weight = "bold" if bold else "normal"
    width_rule = f"width:{width};" if width else ""
    return (
        f'<td style="padding:8px 12px;border-bottom:1px solid {HAIRLINE};'
        f'font-family:{FONT};font-size:{size};color:{color};text-align:{align};'
        f'font-weight:{weight};{width_rule}">{content}</td>'
    )


def _table(run: Run, palette: Palette) -> str:
    columns, hidden = _columns_for(run)

    # Widths set deliberately: the ticker and the reading columns carry the
    # longest values, so one long reading cannot reflow the whole table.
    headings = (
        f'<td style="padding:8px 12px;font-family:{FONT};font-size:12px;color:#ffffff;'
        f'font-weight:bold;text-align:right;width:36px;">#</td>'
        f'<td style="padding:8px 12px;font-family:{FONT};font-size:12px;color:#ffffff;'
        f'font-weight:bold;text-align:left;">Ticker</td>'
    )
    for column in columns:
        headings += (
            f'<td style="padding:8px 12px;font-family:{FONT};font-size:12px;'
            f'color:#ffffff;font-weight:bold;text-align:right;">{column.heading}</td>'
        )

    rows = ""
    for index, entry in enumerate(run.shortlist):
        # Zebra striping: a shortlist is scanned across, and unstriped rows are
        # where a reader's eye slips a line.
        background = palette.stripe if index % 2 else "#ffffff"
        cells = _cell(str(entry.rank), align="right", color=MUTED, size="13px")
        cells += _cell(entry.ticker, bold=True)
        for column in columns:
            reading = _reading_of(entry, column.field)
            value = _format(reading.value if reading else None, column)
            cells += _cell(
                f'{value}<br><span style="font-size:11px;color:{MUTED};">'
                f'vs {_threshold_text(reading)}</span>',
                align="right",
            )
        rows += f'<tr style="background-color:{background};">{cells}</tr>'

    note = ""
    if hidden:
        note = (
            f'<p style="margin:12px 0 0;font-family:{FONT};font-size:12px;color:{MUTED};">'
            f'+{hidden} more rule{"s" if hidden != 1 else ""} applied — '
            f'every reading is on the dashboard.</p>'
        )

    return (
        f'<table role="presentation" cellpadding="0" cellspacing="0" border="0" '
        f'width="100%" style="border-collapse:collapse;">'
        f'<tr style="background-color:{palette.header};">{headings}</tr>'
        f"{rows}</table>{note}"
    )


def _explanation(run: Run) -> str:
    """Plain words instead of a table, when the scan misfired or found nothing.

    The reader must never do their morning read unaware that the scan behind it
    misfired, so this replaces the shortlist rather than sitting beside it.
    """
    if run.status is RunStatus.FAILED:
        return (
            f"The scan did not complete, so there is no shortlist this morning.<br><br>"
            f"<strong>What went wrong:</strong> {run.reason or 'no reason was recorded.'}"
        )
    return (
        "The scan ran and completed normally. Nothing passed every filter today — "
        "which is an ordinary result, not a fault."
    )


def html_body(run: Run, dashboard_url: str = "") -> str:
    palette = palette_for(run)
    scanned = f"{run.scanned:,}" if run.scanned else "0"

    if run.status is RunStatus.FAILED or not run.shortlist:
        content = (
            f'<p style="margin:0;font-family:{FONT};font-size:14px;color:{TEXT};'
            f'line-height:1.55;">{_explanation(run)}</p>'
        )
    else:
        content = _table(run, palette)

    partial_banner = ""
    if run.status is RunStatus.PARTIAL:
        partial_banner = (
            f'<p style="margin:0 0 16px;padding:10px 12px;background-color:{palette.stripe};'
            f'border-left:3px solid {palette.accent};font-family:{FONT};font-size:13px;'
            f'color:{TEXT};line-height:1.5;"><strong>Partial scan.</strong> {run.reason} '
            f'This list covers only part of the universe.</p>'
        )

    link = ""
    if dashboard_url:
        link = (
            f'<p style="margin:20px 0 0;font-family:{FONT};font-size:13px;">'
            f'<a href="{dashboard_url}" style="color:{palette.accent};">'
            f"Open the dashboard</a></p>"
        )

    meta = (
        f"{run.started_at.strftime('%A %d %B %Y, %H:%M UTC')} &middot; "
        f"{run.universe_name} &middot; {scanned} scanned"
        + (f" &middot; {run.skipped} skipped" if run.skipped else "")
        + f" &middot; {run.engine} engine"
    )

    return f"""<!doctype html>
<html><body style="margin:0;padding:24px 12px;background-color:#f4f4f4;">
<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%"
       style="border-collapse:collapse;">
<tr><td align="center">
<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="600"
       style="max-width:600px;width:100%;margin:0 auto;background-color:#ffffff;
              border-collapse:collapse;border-radius:6px;overflow:hidden;">
  <tr><td style="background-color:{palette.accent};padding:18px 24px;">
    <div style="font-family:{FONT};font-size:18px;font-weight:bold;color:#ffffff;">
      Morning market screener
    </div>
    <div style="font-family:{FONT};font-size:13px;color:#ffffff;opacity:0.9;padding-top:4px;">
      {subject_for(run).split('—', 1)[-1].strip()}
    </div>
  </td></tr>
  <tr><td style="padding:22px 24px 8px;">
    <p style="margin:0 0 18px;font-family:{FONT};font-size:12px;color:{MUTED};">{meta}</p>
    {partial_banner}
    {content}
    {link}
  </td></tr>
  <tr><td style="padding:18px 24px 22px;border-top:1px solid {HAIRLINE};">
    <p style="margin:0;font-family:{FONT};font-size:11px;color:{MUTED};line-height:1.5;">
      {FOOTER_LINE}
    </p>
  </td></tr>
</table>
</td></tr></table>
</body></html>"""


# ---------------------------------------------------------- the plain text --


def text_body(run: Run, dashboard_url: str = "") -> str:
    """The alternative a stripping client falls back to.

    It must still read as a TABLE — aligned columns, not a run-on line — which
    is the whole reason the widths below are computed rather than guessed.
    """
    lines = [
        "MORNING MARKET SCREENER",
        run.started_at.strftime("%A %d %B %Y, %H:%M UTC"),
        f"{run.universe_name} | {run.scanned:,} scanned"
        + (f" | {run.skipped} skipped" if run.skipped else "")
        + f" | {run.engine} engine | {run.status.value}",
        "",
    ]

    if run.status is RunStatus.PARTIAL:
        lines += [f"PARTIAL SCAN: {run.reason}", "This list covers only part of the universe.", ""]

    if run.status is RunStatus.FAILED:
        lines += [
            "The scan did not complete, so there is no shortlist this morning.",
            f"What went wrong: {run.reason or 'no reason was recorded.'}",
        ]
    elif not run.shortlist:
        lines += [
            "The scan ran and completed normally.",
            "Nothing passed every filter today - an ordinary result, not a fault.",
        ]
    else:
        columns, hidden = _columns_for(run)
        headers = ["#", "TICKER", *[c.heading.upper() for c in columns]]
        table: list[list[str]] = [headers]
        for entry in run.shortlist:
            row = [str(entry.rank), entry.ticker]
            for column in columns:
                reading = _reading_of(entry, column.field)
                row.append(_format(reading.value if reading else None, column))
            table.append(row)

        widths = [max(len(r[i]) for r in table) for i in range(len(headers))]
        for index, row in enumerate(table):
            rendered = "  ".join(
                cell.ljust(widths[i]) if i == 1 else cell.rjust(widths[i])
                for i, cell in enumerate(row)
            )
            lines.append(rendered)
            if index == 0:
                lines.append("-" * len(rendered))

        thresholds = []
        for column in columns:
            first = next(
                (
                    _reading_of(entry, column.field)
                    for entry in run.shortlist
                    if _reading_of(entry, column.field)
                ),
                None,
            )
            thresholds.append(f"{column.heading} {_threshold_text(first)}")
        lines += ["", "Measured against: " + "; ".join(thresholds)]
        if hidden:
            lines.append(
                f"+{hidden} more rule{'s' if hidden != 1 else ''} applied - "
                f"every reading is on the dashboard."
            )

    if dashboard_url:
        lines += ["", f"Dashboard: {dashboard_url}"]
    lines += ["", "-" * 60, FOOTER_LINE]
    return "\n".join(lines)
