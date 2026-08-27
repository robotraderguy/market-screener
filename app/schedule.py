"""Reading the schedule, so the Settings page can report it.

The schedule belongs to the HOST's cron, not to this app: nothing here writes
it, and no page can change it. All this does is parse `SCAN_CRON` well enough
to say in plain English when it fires and when it next will.

**Why a parser rather than a dependency.** It is forty lines and every one of
them is checkable. It is also the kind of thing that fails quietly: a "next
fire" time that is confidently wrong looks exactly like one that is right, and
this build treats that as the worst class of bug. So the parse is strict — an
expression it does not fully understand is reported as unparseable rather than
guessed at.

Standard five-field cron: minute, hour, day-of-month, month, day-of-week.
Supports `*`, numbers, `a-b` ranges, `a,b,c` lists and `*/n` or `a-b/n` steps.
Day-of-week takes 0-7 with both 0 and 7 meaning Sunday.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

log = logging.getLogger(__name__)

#: (name, low, high) for each of the five fields, in cron's own order.
FIELDS = (
    ("minute", 0, 59),
    ("hour", 0, 23),
    ("day of month", 1, 31),
    ("month", 1, 12),
    ("day of week", 0, 7),
)

_DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


class CronError(ValueError):
    """The expression could not be parsed. Better than a confident wrong answer."""


def _parse_field(text: str, low: int, high: int, name: str) -> set[int]:
    values: set[int] = set()
    for part in text.split(","):
        part = part.strip()
        if not part:
            raise CronError(f"empty {name} field")
        step = 1
        if "/" in part:
            part, _, step_text = part.partition("/")
            if not step_text.isdigit() or int(step_text) < 1:
                raise CronError(f"{name}: {step_text!r} is not a step")
            step = int(step_text)
        if part == "*":
            start, end = low, high
        elif "-" in part.lstrip("-"):
            start_text, _, end_text = part.partition("-")
            if not (start_text.isdigit() and end_text.isdigit()):
                raise CronError(f"{name}: {part!r} is not a range")
            start, end = int(start_text), int(end_text)
        elif part.isdigit():
            start = end = int(part)
        else:
            raise CronError(f"{name}: {part!r} is not a number, range or *")
        if start < low or end > high or start > end:
            raise CronError(f"{name}: {part!r} is outside {low}-{high}")
        values.update(range(start, end + 1, step))
    if not values:
        raise CronError(f"{name} matched nothing")
    return values


@dataclass(frozen=True)
class Schedule:
    """A parsed cron expression, and the plain-English version of it."""

    expression: str
    minutes: set[int]
    hours: set[int]
    days_of_month: set[int]
    months: set[int]
    days_of_week: set[int]

    def matches(self, moment: datetime) -> bool:
        """Cron's day rule: when BOTH day fields are restricted, either may match."""
        if moment.month not in self.months:
            return False
        # Python's Monday=0 to cron's Sunday=0.
        weekday = (moment.weekday() + 1) % 7
        dom_restricted = len(self.days_of_month) < 31
        dow_restricted = len(self.days_of_week - {7}) < 7
        dom_hit = moment.day in self.days_of_month
        dow_hit = weekday in self.days_of_week or (weekday == 0 and 7 in self.days_of_week)
        if dom_restricted and dow_restricted:
            if not (dom_hit or dow_hit):
                return False
        elif not (dom_hit and dow_hit):
            return False
        return moment.hour in self.hours and moment.minute in self.minutes

    def next_fire(self, after: datetime | None = None) -> datetime | None:
        """The next moment this fires, or None if it cannot within a year.

        Walks days and then only the minutes the expression allows, rather than
        every minute of the year - the same answer, fast enough for a page load.
        """
        moment = (after or datetime.now(timezone.utc)).replace(second=0, microsecond=0)
        moment += timedelta(minutes=1)
        day = moment.date()
        for offset in range(367):
            current_day = day + timedelta(days=offset)
            probe = datetime(current_day.year, current_day.month, current_day.day,
                             tzinfo=timezone.utc)
            for hour in sorted(self.hours):
                for minute in sorted(self.minutes):
                    candidate = probe.replace(hour=hour, minute=minute)
                    if candidate < moment:
                        continue
                    if self.matches(candidate):
                        return candidate
        log.warning("cron %r has no fire time within a year", self.expression)
        return None

    def describe(self) -> str:
        """Plain English, for a page that must not make anyone read cron."""
        if len(self.minutes) == 1 and len(self.hours) == 1:
            when = f"{next(iter(self.hours)):02d}:{next(iter(self.minutes)):02d} UTC"
        else:
            when = f"{len(self.minutes) * len(self.hours)} times a day"

        days = sorted(d % 7 for d in self.days_of_week)
        if len(set(days)) == 7:
            which = "every day"
        elif set(days) == {1, 2, 3, 4, 5}:
            which = "weekdays"
        elif set(days) == {0, 6}:
            which = "weekends"
        else:
            which = ", ".join(_DAY_NAMES[(d - 1) % 7] for d in days)

        # The day-of-month field is easy to forget here, and forgetting it makes
        # a monthly schedule read as a daily one - confidently, and wrongly.
        if len(self.days_of_month) < 31:
            dates = sorted(self.days_of_month)
            on = dates[0] if len(dates) == 1 else ", ".join(str(d) for d in dates)
            which = f"on day {on} of the month" if which == "every day" else f"{which}, day {on}"
        if len(self.months) < 12:
            which += f" (months {', '.join(str(m) for m in sorted(self.months))})"
        return f"{when}, {which}"


def parse(expression: str) -> Schedule:
    parts = expression.split()
    if len(parts) != 5:
        raise CronError(
            f"expected 5 fields (minute hour day-of-month month day-of-week), "
            f"got {len(parts)}: {expression!r}"
        )
    parsed = [
        _parse_field(part, low, high, name)
        for part, (name, low, high) in zip(parts, FIELDS)
    ]
    return Schedule(expression, *parsed)


@dataclass(frozen=True)
class ScheduleReport:
    """What the Settings page shows. Never raises; says so when it cannot parse."""

    expression: str
    readable: str
    next_fire: datetime | None
    error: str = ""

    @property
    def ok(self) -> bool:
        return not self.error


def report(expression: str) -> ScheduleReport:
    """Describe the configured schedule, whatever it contains."""
    try:
        schedule = parse(expression)
    except CronError as exc:
        log.error("SCAN_CRON %r cannot be parsed: %s", expression, exc)
        return ScheduleReport(
            expression=expression,
            readable="could not be read",
            next_fire=None,
            error=(
                f"{exc}. The scan will run whenever the host's scheduler decides, "
                f"which may be never - check SCAN_CRON."
            ),
        )
    return ScheduleReport(
        expression=expression,
        readable=schedule.describe(),
        next_fire=schedule.next_fire(),
    )
