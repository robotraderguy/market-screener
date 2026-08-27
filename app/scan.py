"""The scan: read the settings once, ask the engine, rank, record.

Every guard in here is written against one specific outcome — **the
wrong-but-plausible shortlist**. A run that quietly covered half its universe,
or ranked on a column the source stopped filling, produces output that looks
exactly like a good morning. That is the worst thing this app can do, so the
scan would rather record a failure than a pretty lie.

The scan reads its settings ONCE at start and records that snapshot on the run.
A mid-scan edit applies to the next run, and a run can always say exactly which
rules produced it.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any

from app.config import settings as env
from app.engines import EngineError, get_engine
from app.filters import fields_named_by
from app.models import (
    CatalogField,
    Rule,
    RunStatus,
    SettingsSnapshot,
    ShortlistEntry,
)
from app.ranking import score_row
from app.store import (
    MARKET_UNIVERSE,
    finish_run,
    get_settings,
    get_universe,
    list_rules,
    start_run,
)

log = logging.getLogger(__name__)

#: One scan at a time. Triggering while one is running refuses politely rather
#: than running two: two scans would race on the same store and the second
#: would hammer a free data source for no reason.
_scan_lock = threading.Lock()


class ScanInProgress(RuntimeError):
    """A scan is already running."""


class ScanFailed(RuntimeError):
    """The scan recorded a failed run. The run id is on the exception."""

    def __init__(self, run_id: int | None, reason: str) -> None:
        super().__init__(reason)
        self.run_id = run_id
        self.reason = reason


def scan_in_progress() -> bool:
    return _scan_lock.locked()


def run_scan() -> int:
    """Run one scan end to end. Returns the run id.

    Raises `ScanInProgress` if one is already going, and `ScanFailed` if the
    run could not produce a trustworthy shortlist — in which case a FAILED run
    has already been recorded with the reason.
    """
    if not _scan_lock.acquire(blocking=False):
        raise ScanInProgress("a scan is already running")
    try:
        run_id = _run_scan_locked()
    except ScanFailed as exc:
        # A failed scan is emailed too, in plain words. The reader must never
        # do their morning read unaware that the scan behind it misfired, and
        # a morning with no mail at all is indistinguishable from a schedule
        # that never fired.
        if exc.run_id is not None:
            _deliver(exc.run_id)
        raise
    finally:
        _scan_lock.release()
    _deliver(run_id)
    return run_id


def _deliver(run_id: int) -> None:
    """Email the run. A mail problem is never allowed to fail the scan.

    The scan already succeeded or failed on its own terms and that verdict is
    recorded; whether the message got out is a separate outcome, recorded
    separately on the same run and surfaced wherever the run is shown.
    """
    # Imported here rather than at module scope: the mail path pulls in the
    # message templates, and the scan has no business loading them when the
    # store is only being queried.
    from app.mailer import AlreadyDelivered, MailNotConfigured, SendFailed, deliver_run
    from app.store import get_run

    run = get_run(run_id)
    if run is None:  # pragma: no cover - the row was written moments ago
        log.error("run %d vanished before delivery", run_id)
        return
    try:
        deliver_run(run, dashboard_url=env.dashboard_url)
    except MailNotConfigured as exc:
        log.warning("run %d not emailed: %s", run_id, exc)
    except AlreadyDelivered as exc:
        log.info("run %d not emailed: %s", run_id, exc)
    except SendFailed as exc:
        # Already recorded on the run by deliver_run; logged here too so the
        # scan's own log tells the whole morning's story in one place.
        log.error("run %d email failed: %s", run_id, exc)


def _run_scan_locked() -> int:
    started = time.monotonic()

    # ---- settings, read ONCE ------------------------------------------
    app_settings = get_settings()
    rules = [r for r in list_rules(active_only=True)]
    universe_name = app_settings.active_universe
    universe = get_universe(universe_name)

    if universe is None:
        # No run row yet, so there is nothing to close - but this still must
        # not fail silently.
        log.error(
            "active universe %r does not exist in the store; cannot scan", universe_name
        )
        raise ScanFailed(None, f"the active universe {universe_name!r} does not exist")

    symbols = None if universe.is_market else list(universe.symbols)
    snapshot = SettingsSnapshot(
        engine=app_settings.scan_engine,
        universe_name=universe_name,
        universe_size=0 if universe.is_market else len(universe.symbols),
        shortlist_size=app_settings.shortlist_size,
        rules=rules,
    )

    try:
        engine = get_engine(app_settings.scan_engine)
    except EngineError as exc:
        log.error("cannot build engine %r: %s", app_settings.scan_engine, exc)
        raise ScanFailed(None, str(exc)) from exc

    run_id = start_run(snapshot, engine.name, engine.library_version)

    def fail(reason: str) -> ScanFailed:
        log.error("run %d FAILED: %s", run_id, reason)
        finish_run(run_id, RunStatus.FAILED, reason, scanned=0, skipped={}, shortlist=[])
        return ScanFailed(run_id, reason)

    # ---- the engine must be able to do what was asked of it -----------
    if universe.is_market and not engine.supports_market_universe:
        raise fail(
            f"the {engine.name} engine cannot scan the {MARKET_UNIVERSE} universe - "
            f"it works per symbol. Pick a named universe, or switch the engine."
        )
    if not rules:
        raise fail("no active filter rules - there is nothing to screen on")

    # ---- the catalog, and the rules checked against it ----------------
    try:
        catalog_list = engine.catalog()
    except EngineError as exc:
        raise fail(f"could not read the field catalog: {exc}") from exc
    catalog: dict[str, CatalogField] = {f.name: f for f in catalog_list}

    missing = [f for f in fields_named_by(rules) if f not in catalog]
    if missing:
        # A field the source stopped offering is a FAILED run, never a blank
        # column: ranking on nothing produces a shortlist that looks entirely
        # normal and means nothing.
        raise fail(
            f"the {engine.name} engine no longer offers "
            f"{', '.join(repr(m) for m in missing)}, which the active rules name. "
            f"Nothing was ranked."
        )

    # ---- ask ----------------------------------------------------------
    try:
        result = engine.run_query(rules, symbols, extra_fields=[])
    except EngineError as exc:
        raise fail(f"the {engine.name} engine could not answer: {exc}") from exc
    except Exception as exc:  # noqa: BLE001 - anything here still has to be recorded
        log.exception("run %d: unexpected error from the %s engine", run_id, engine.name)
        raise fail(f"unexpected error from the {engine.name} engine: {type(exc).__name__}: {exc}")

    # ---- every field the rules name must have come back POPULATED -----
    if result.rows:
        empty = _unpopulated_fields(rules, result.rows)
        if empty:
            raise fail(
                f"{', '.join(repr(f) for f in empty)} came back empty for every one of the "
                f"{len(result.rows)} matching rows. Ranking on an empty column produces a "
                f"shortlist that looks normal and means nothing, so nothing was ranked."
            )

    # ---- rank ---------------------------------------------------------
    candidates: list[ShortlistEntry] = []
    for ticker, row in result.rows.items():
        qualifies, score, readings = score_row(rules, row, catalog)
        if not qualifies:
            # The engine already filtered, so this is a disagreement worth
            # seeing rather than a routine miss.
            log.warning(
                "run %d: %s came back from the engine but fails a rule here (%s)",
                run_id,
                ticker,
                ", ".join(r.field for r in readings if not r.passed),
            )
            continue
        candidates.append(
            ShortlistEntry(
                rank=0,
                ticker=ticker,
                name=result.names.get(ticker, ""),
                score=score,
                readings=readings,
            )
        )

    candidates.sort(key=lambda e: (-e.score, e.ticker))
    shortlist = candidates[: snapshot.shortlist_size]
    for position, entry in enumerate(shortlist, start=1):
        entry.rank = position

    # ---- how much of the universe actually answered -------------------
    status, reason = _outcome(universe.is_market, snapshot.universe_size, result.skipped)

    if not shortlist:
        # A normal result, not a failure: some mornings nothing satisfies every
        # rule. Said out loud so nobody reads an empty page as a broken app.
        note = "no symbol satisfied every active rule"
        reason = f"{reason}; {note}" if reason else note
        log.info("run %d: %s", run_id, note)

    finish_run(
        run_id,
        status,
        reason,
        scanned=result.scanned,
        skipped=result.skipped,
        shortlist=shortlist,
    )
    log.info(
        "run %d finished in %.1fs: %d candidates, %d on the shortlist",
        run_id,
        time.monotonic() - started,
        len(candidates),
        len(shortlist),
    )
    return run_id


def _unpopulated_fields(rules: list[Rule], rows: dict[str, dict[str, Any]]) -> list[str]:
    """Fields the rules name that no returned row actually carries.

    The engines return a field as ABSENT rather than None when the source did
    not fill it, which is what makes this check possible at all.
    """
    empty: list[str] = []
    for field in fields_named_by(rules):
        if not any(field in row for row in rows.values()):
            log.error("field %r is absent from all %d returned rows", field, len(rows))
            empty.append(field)
    return empty


def _outcome(
    is_market: bool, universe_size: int, skipped: dict[str, str]
) -> tuple[RunStatus, str]:
    """Complete or partial, and why.

    A top-10 of the stocks that happened to answer is not a top-10 of the
    universe that was asked for, so a restricted universe that loses more than
    `PARTIAL_SKIP_THRESHOLD` of its symbols is marked partial and says so
    everywhere the run is shown.
    """
    if is_market or universe_size == 0:
        return RunStatus.COMPLETE, ""
    share = len(skipped) / universe_size
    if share > env.partial_skip_threshold:
        return RunStatus.PARTIAL, (
            f"{len(skipped)} of {universe_size} symbols ({share:.0%}) could not be scanned, "
            f"above the {env.partial_skip_threshold:.0%} threshold - this shortlist covers "
            f"only part of the universe"
        )
    if skipped:
        return RunStatus.COMPLETE, (
            f"{len(skipped)} of {universe_size} symbols could not be scanned "
            f"({share:.0%}, within the {env.partial_skip_threshold:.0%} threshold)"
        )
    return RunStatus.COMPLETE, ""
