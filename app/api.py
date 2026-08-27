"""The API.

Small and typed, consumed by the dashboard and by the schedule. Every endpoint
carries a description because the auto-generated `/docs` page is built from
them and that page is the proof this API is real.

The shortlist these endpoints serve is a list of **candidates for the reader's
own research**. It is never advice, and this app holds no broker credentials
and places no orders — it only reads.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Body, HTTPException, Query, Response, status
from pydantic import BaseModel, Field

from app import store
from app.engines import ENGINE_NAMES, EngineError, get_engine
from app.exports import filename_for, to_csv, to_excel
from app.filters import RuleError, validate_rule
from app.mailer import (
    AlreadyDelivered,
    MailNotConfigured,
    SendFailed,
    deliver_run,
    is_configured,
    mask,
    send_test,
)
from app.config import settings as env
from app.models import (
    AppSettings,
    CatalogField,
    Delivery,
    HealthResponse,
    Rule,
    Run,
    RunSummary,
    Universe,
)
from app.scan import ScanFailed, ScanInProgress, run_scan, scan_in_progress

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api")


class ScanStarted(BaseModel):
    """What a trigger returns."""

    run_id: int
    status: str
    shortlist_count: int


class SettingsUpdate(BaseModel):
    """Any subset of the editable settings. Omitted fields are left alone."""

    scan_engine: str | None = Field(default=None, description=f"One of: {', '.join(ENGINE_NAMES)}")
    active_universe: str | None = None
    shortlist_size: int | None = Field(default=None, ge=1, le=200)
    email_to: str | None = None


class UniverseCreate(BaseModel):
    name: str
    symbols: list[str] = Field(default_factory=list)
    source: str = ""


class SymbolList(BaseModel):
    symbols: list[str] = Field(
        description="Replaces the universe's list wholesale. The bulk-paste path."
    )


class UniverseRename(BaseModel):
    name: str


class MailStatus(BaseModel):
    """Whether this app can send at all, and where to."""

    configured: bool
    detail: str = Field(default="", description="What is still missing, when it cannot send.")
    recipient: str = Field(
        default="", description="Partially masked. The full address is never returned."
    )
    smtp_host: str = Field(default="", description="The mail host. Never the credentials.")


class SendResult(BaseModel):
    """What a send did."""

    run_id: int
    recipient: str = Field(description="Partially masked.")
    detail: str = Field(description="How the message went out, or why it did not.")


# ------------------------------------------------------------------ scan ----


@router.post(
    "/scan",
    response_model=ScanStarted,
    summary="Run a scan now",
    description=(
        "Runs one scan end to end and returns when it is finished. The daily "
        "schedule calls this, and so does the button on the dashboard. "
        "Triggering while a scan is already running refuses with 409 rather "
        "than running two."
    ),
)
def trigger_scan() -> ScanStarted:
    try:
        run_id = run_scan()
    except ScanInProgress as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except ScanFailed as exc:
        # The FAILED run is already recorded. The caller gets the reason too,
        # because a schedule that logs a 500 with no detail is a morning lost.
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            detail={"run_id": exc.run_id, "reason": exc.reason},
        ) from exc
    run = store.get_run(run_id)
    return ScanStarted(
        run_id=run_id,
        status=run.status.value if run else "unknown",
        shortlist_count=len(run.shortlist) if run else 0,
    )


# ------------------------------------------------------------------ runs ----


@router.get(
    "/runs/latest",
    response_model=Run,
    summary="The most recent run and its shortlist",
    description=(
        "Includes the evidence under every row and the settings snapshot the "
        "run used, so it reads true even after the settings move."
    ),
)
def latest_run() -> Run:
    run = store.get_latest_run()
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no scan has run yet")
    return run


@router.get(
    "/runs",
    response_model=list[RunSummary],
    summary="Run history, newest first",
)
def run_history(
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> list[RunSummary]:
    return store.list_runs(limit=limit, offset=offset)


@router.get(
    "/runs/on/{day}",
    response_model=Run,
    summary="The run from a given day",
    description="`day` is `YYYY-MM-DD` in UTC. Returns the latest run started that day.",
)
def run_on_day(day: str) -> Run:
    run = store.get_run_on_date(day)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no run on {day}")
    return run


@router.get("/runs/{run_id}", response_model=Run, summary="One run by id")
def run_by_id(run_id: int) -> Run:
    run = store.get_run(run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no run {run_id}")
    return run


@router.get(
    "/runs/{run_id}/skips",
    response_model=dict[str, str],
    summary="Which symbols a run skipped, and why",
    description="Symbol to reason. The Universe page shows these so a skip is never silent.",
)
def run_skips(run_id: int) -> dict[str, str]:
    if store.get_run(run_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no run {run_id}")
    return store.get_run_skips(run_id)


def _run_or_404(run_id: int) -> Run:
    run = store.get_run(run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no run {run_id}")
    return run


@router.get(
    "/runs/{run_id}/export.csv",
    summary="Download a run's shortlist as CSV",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}, "description": "The shortlist as CSV."}},
)
def export_csv(run_id: int) -> Response:
    run = _run_or_404(run_id)
    return Response(
        content=to_csv(run),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename_for(run, "csv")}"'},
    )


@router.get(
    "/runs/{run_id}/export.xlsx",
    summary="Download a run's shortlist as Excel",
    response_class=Response,
    responses={200: {"content": {"application/vnd.openxmlformats-officedocument."
                                 "spreadsheetml.sheet": {}},
                     "description": "The shortlist as an Excel workbook."}},
)
def export_excel(run_id: int) -> Response:
    run = _run_or_404(run_id)
    return Response(
        content=to_excel(run),
        media_type=(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ),
        headers={"Content-Disposition": f'attachment; filename="{filename_for(run, "xlsx")}"'},
    )


# --------------------------------------------------------------- catalog ----


@router.get(
    "/catalog",
    response_model=list[CatalogField],
    summary="What the active engine can filter on",
    description=(
        "Every field the active engine supports, with its label, type and "
        "units. The Filters page builds its inputs from this — a field that is "
        "not here does not exist for this app."
    ),
)
def field_catalog(
    search: str | None = Query(
        None, description="Case-insensitive substring match on the field name or label."
    ),
    limit: int = Query(200, ge=1, le=5000),
) -> list[CatalogField]:
    engine_name = store.get_settings().scan_engine
    try:
        fields = get_engine(engine_name).catalog()
    except EngineError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    if search:
        needle = search.lower()
        fields = [f for f in fields if needle in f.name.lower() or needle in f.label.lower()]
    return fields[:limit]


# ----------------------------------------------------------------- rules ----


def _validated(rule: Rule) -> Rule:
    """Check a rule against the ACTIVE engine's live catalog before it is saved."""
    engine_name = store.get_settings().scan_engine
    try:
        catalog = {f.name: f for f in get_engine(engine_name).catalog()}
    except EngineError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    try:
        validate_rule(rule, catalog)
    except RuleError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    return rule


@router.get("/rules", response_model=list[Rule], summary="The active filter rule set")
def list_rules(active_only: bool = False) -> list[Rule]:
    return store.list_rules(active_only=active_only)


@router.post(
    "/rules",
    response_model=Rule,
    status_code=status.HTTP_201_CREATED,
    summary="Add a rule",
    description="Validated against the active engine's catalog on save.",
)
def add_rule(rule: Rule) -> Rule:
    return store.add_rule(_validated(rule))


@router.put("/rules/{rule_id}", response_model=Rule, summary="Change a rule")
def update_rule(rule_id: int, rule: Rule) -> Rule:
    try:
        return store.update_rule(rule_id, _validated(rule))
    except KeyError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no rule {rule_id}") from exc


@router.delete(
    "/rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Remove a rule"
)
def delete_rule(rule_id: int) -> Response:
    try:
        store.delete_rule(rule_id)
    except KeyError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no rule {rule_id}") from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/rules/restore-defaults",
    response_model=list[Rule],
    summary="Restore the three shipped rules",
    description=(
        "Relative volume against the symbol's own average, price above its "
        "200-day moving average, and RSI inside a band. One click."
    ),
)
def restore_defaults() -> list[Rule]:
    return store.restore_default_rules()


# ------------------------------------------------------------- universes ----


@router.get("/universes", response_model=list[Universe], summary="Every universe")
def list_universes(include_symbols: bool = False) -> list[Universe]:
    return store.list_universes(include_symbols=include_symbols)


@router.get("/universes/{name}", response_model=Universe, summary="One universe with its symbols")
def get_universe(name: str) -> Universe:
    universe = store.get_universe(name)
    if universe is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no universe {name!r}")
    return universe


@router.post(
    "/universes",
    response_model=Universe,
    status_code=status.HTTP_201_CREATED,
    summary="Create a universe",
)
def create_universe(payload: UniverseCreate) -> Universe:
    if store.get_universe(payload.name) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"{payload.name!r} already exists")
    return store.create_universe(payload.name, payload.symbols, payload.source)


@router.put(
    "/universes/{name}/symbols",
    response_model=Universe,
    summary="Replace a universe's symbols",
)
def set_symbols(name: str, payload: SymbolList) -> Universe:
    try:
        return store.set_universe_symbols(name, payload.symbols)
    except KeyError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no universe {name!r}") from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc


@router.put("/universes/{name}/name", response_model=Universe, summary="Rename a universe")
def rename_universe(name: str, payload: UniverseRename) -> Universe:
    try:
        return store.rename_universe(name, payload.name)
    except KeyError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no universe {name!r}") from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc


@router.delete(
    "/universes/{name}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a universe"
)
def delete_universe(name: str) -> Response:
    try:
        store.delete_universe(name)
    except KeyError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no universe {name!r}") from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# -------------------------------------------------------------- settings ----


@router.get(
    "/settings",
    response_model=AppSettings,
    summary="The editable settings",
    description="Never any secret: the mail credentials and the schedule live in the environment.",
)
def get_settings() -> AppSettings:
    return store.get_settings()


@router.put("/settings", response_model=AppSettings, summary="Change the editable settings")
def update_settings(payload: SettingsUpdate = Body(...)) -> AppSettings:
    changes = payload.model_dump(exclude_none=True)

    if "scan_engine" in changes and changes["scan_engine"] not in ENGINE_NAMES:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"scan_engine must be one of: {', '.join(ENGINE_NAMES)}",
        )

    if "active_universe" in changes:
        universe = store.get_universe(changes["active_universe"])
        if universe is None:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, f"no universe {changes['active_universe']!r}"
            )
        engine_name = changes.get("scan_engine", store.get_settings().scan_engine)
        if universe.is_market and not get_engine(engine_name).supports_market_universe:
            # Refused rather than accepted-and-failed-at-6am: the pairing is
            # impossible, and finding that out from a failed run tomorrow is
            # strictly worse than finding it out now.
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"the {engine_name} engine cannot scan {universe.name} - it works per "
                f"symbol. Pick a named universe, or use the library engine.",
            )

    return store.update_settings(**changes)


# ----------------------------------------------------------------- email ----


@router.get(
    "/email",
    response_model=MailStatus,
    summary="Can the app send email, and to where",
    description=(
        "The credentials themselves are never returned - they live in the "
        "environment and no page can show them. The delivery address comes "
        "back partially masked."
    ),
)
def mail_status() -> MailStatus:
    ok, detail = is_configured()
    return MailStatus(
        configured=ok,
        detail=detail,
        recipient=mask(store.get_settings().email_to),
        smtp_host=env.smtp_host,
    )


@router.post(
    "/runs/{run_id}/send",
    response_model=SendResult,
    summary="Email one run's result",
    description=(
        "One run, at most one successful send: a run that already went out is "
        "refused with 409 rather than mailed twice. An empty morning still "
        "sends, and a failed scan sends the failure in plain words."
    ),
)
def send_run(run_id: int) -> SendResult:
    run = _run_or_404(run_id)
    try:
        detail = deliver_run(run, dashboard_url=env.dashboard_url)
    except AlreadyDelivered as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except MailNotConfigured as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    except SendFailed as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    return SendResult(run_id=run_id, recipient=mask(store.get_settings().email_to), detail=detail)


@router.post(
    "/email/test",
    response_model=SendResult,
    summary="Send a test email now",
    description=(
        "Sends the latest run's email to the current address immediately and "
        "reports the mail server's answer, so delivery can be proven without "
        "waiting for morning. This is the Settings page's send-test button and "
        "the `python -m app.send_test` command - one code path. It overrides "
        "the already-sent guard on purpose, and says so."
    ),
)
def test_email() -> SendResult:
    try:
        run_id, recipient, detail = send_test()
    except MailNotConfigured as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    except SendFailed as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    return SendResult(
        run_id=run_id, recipient=recipient, detail=f"{detail} (test send, guard overridden)"
    )


@router.get(
    "/runs/{run_id}/delivery",
    response_model=Delivery,
    summary="Whether a run's email got out",
    description="The same record the dashboard's Status page reads. A failed send never hides.",
)
def run_delivery(run_id: int) -> Delivery:
    delivery = store.get_delivery(run_id)
    if delivery is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no run {run_id}")
    return delivery


# ---------------------------------------------------------------- health ----


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Is the app up, when did it last scan, which engine is active",
)
def health() -> HealthResponse:
    last = store.get_latest_run()
    return HealthResponse(
        status="ok",
        engine=store.get_settings().scan_engine,
        scan_in_progress=scan_in_progress(),
        last_run_at=last.started_at if last else None,
        last_run_status=last.status if last else None,
        last_run_id=last.id if last else None,
    )
