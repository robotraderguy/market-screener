"""Downloading a run's shortlist.

CSV and Excel come from **one shared row-builder**, so the two formats can
never disagree with each other or with the dashboard. Two writers over one row
list; nothing computes anything here.
"""

from __future__ import annotations

import csv
import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

from app.models import Reading, Run

#: Columns that stamp WHICH run this is. They lead every row so a file that
#: gets renamed or emailed on still says where it came from.
STAMP_COLUMNS = ["Run", "Scan date (UTC)", "Engine", "Universe", "Status"]

BASE_COLUMNS = ["Rank", "Ticker", "Name", "Score"]


def _reading_columns(run: Run) -> list[str]:
    """One pair of columns per active rule: what it read, what against.

    Headed by the FIELD name, not the rule's plain-English label: the labels
    run to a full sentence each, which reads well under a dashboard row and
    terribly as a spreadsheet column header.

    Taken from the run's own settings snapshot rather than from today's rules,
    so a downloaded run from last month has last month's columns.
    """
    columns: list[str] = []
    for rule in run.settings_snapshot.rules:
        columns.append(rule.field)
        columns.append(f"{rule.field} — threshold")
    return columns


def _threshold_text(reading: Reading) -> str:
    """The threshold as a person would say it out loud."""
    if reading.threshold_high is not None:
        return f"{reading.threshold} to {reading.threshold_high}"
    if reading.threshold_field:
        return f"{reading.threshold_field} ({reading.threshold})"
    return str(reading.threshold)


def shortlist_rows(run: Run) -> tuple[list[str], list[list[object]]]:
    """The header and the rows. The single source both writers read."""
    scan_date = run.started_at.strftime("%Y-%m-%d %H:%M")
    stamp = [run.id, scan_date, run.engine, run.universe_name, run.status.value]

    header = [*STAMP_COLUMNS, *BASE_COLUMNS, *_reading_columns(run)]
    rows: list[list[object]] = []
    for entry in run.shortlist:
        row: list[object] = [*stamp, entry.rank, entry.ticker, entry.name, entry.score]
        by_field = {r.field: r for r in entry.readings}
        for rule in run.settings_snapshot.rules:
            reading = by_field.get(rule.field)
            if reading is None:
                row.extend(["", ""])
            else:
                row.extend([reading.value, _threshold_text(reading)])
        rows.append(row)
    return header, rows


def filename_for(run: Run, extension: str) -> str:
    """`shortlist-2026-08-24.csv` — the scan date, not today's date."""
    return f"shortlist-{run.started_at.strftime('%Y-%m-%d')}.{extension}"


def to_csv(run: Run) -> bytes:
    header, rows = shortlist_rows(run)
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(header)
    writer.writerows(rows)
    # utf-8-sig so a spreadsheet opening the file on Windows reads the accented
    # company names correctly instead of showing mojibake.
    return buffer.getvalue().encode("utf-8-sig")


def to_excel(run: Run) -> bytes:
    header, rows = shortlist_rows(run)
    book = Workbook()
    sheet = book.active
    sheet.title = f"Run {run.id}"

    sheet.append(header)
    for cell in sheet[1]:
        cell.font = Font(bold=True)
        cell.alignment = Alignment(vertical="top", wrap_text=True)
    for row in rows:
        sheet.append(row)

    sheet.freeze_panes = "A2"
    for index, name in enumerate(header, start=1):
        width = max(len(str(name)), *(len(str(r[index - 1])) for r in rows)) if rows else len(name)
        sheet.column_dimensions[get_column_letter(index)].width = min(max(width + 2, 10), 46)

    if not rows:
        # An empty shortlist is a normal result. Saying so in the file beats
        # handing someone a blank grid they will read as a broken download.
        sheet.append([])
        sheet.append(["No symbol satisfied every active rule on this run."])

    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()
