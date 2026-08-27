"""The five dashboard pages: Scan, History, Universe, Filters, Settings.

Server-rendered Jinja, plain form POSTs, no client framework and no build step.
The front door lands on Scan, which is the only question this app exists to
answer: what did the screener find this morning, and why?

**A page load reads what the last run recorded. It never triggers a scan and
never calls the data source.** Opening the dashboard ten times costs the data
vendor nothing and can never produce a different answer than the email did.

**Every page always loads.** Whatever the store or the environment contains —
never run, last run failed, catalog unreachable, mail refused — each page draws
with a plain message instead of a blank or a stack trace. That rule is invisible
when things are healthy, so it is enforced here rather than hoped for: the
handlers catch, and `app/web.py` installs a last-resort error page behind them.

**Every settings change applies at the NEXT scan**, and every form says so.
Nothing re-ranks retroactively.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlencode

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from app import schedule, store
from app.config import settings as env
from app.engines import ENGINE_NAMES, EngineError, get_engine
from app.filters import RuleError, validate_rule
from app.mailer import (
    HTTPS_API,
    MailNotConfigured,
    SendFailed,
    is_configured,
    mask,
    send_test,
    transport,
)
from app.models import (
    ALLOWED_COMPARISONS,
    NUMERIC_TYPES,
    TWO_VALUED,
    CatalogField,
    Comparison,
    DeliveryStatus,
    Rule,
    Run,
    RunStatus,
)
from app.store import MARKET_UNIVERSE

log = logging.getLogger(__name__)

router = APIRouter(include_in_schema=False)
templates: Jinja2Templates | None = None  # set by app.web on startup

PAGES = (
    ("scan", "/", "Scan"),
    ("history", "/history", "History"),
    ("universe", "/universe", "Universe"),
    ("filters", "/filters", "Filters"),
    ("settings", "/settings", "Settings"),
)


# --------------------------------------------------------------- plumbing ----


def _redirect(path: str, message: str, tone: str = "ok") -> RedirectResponse:
    """Answer a form POST with a message the next page shows.

    A form that clears itself and says nothing looks exactly like success, so
    every edit comes back with words. Carried in the query string rather than a
    session, because this app has no login and no session to put it in.
    """
    # `&` when the path already carries a query string. A second `?` produces a
    # URL whose message is silently dropped - the exact failure this function
    # exists to prevent.
    joiner = "&" if "?" in path else "?"
    return RedirectResponse(
        f"{path}{joiner}{urlencode({'msg': message, 'tone': tone})}", status_code=303
    )


def _catalog() -> tuple[dict[str, CatalogField], str]:
    """The active engine's field catalog, or an empty one and the reason why.

    Never raises. The Filters page is GENERATED from this, so a catalog that
    cannot be fetched must produce one plain line of explanation and leave the
    existing rules visible — an empty dropdown with no reason looks exactly
    like a screener with no filters.
    """
    engine_name = store.get_settings().scan_engine
    try:
        return {f.name: f for f in get_engine(engine_name).catalog()}, ""
    except EngineError as exc:
        log.error("catalog unavailable for the %s engine: %s", engine_name, exc)
        return {}, str(exc)
    except Exception as exc:  # noqa: BLE001 - a page must still draw
        log.exception("unexpected error reading the %s catalog", engine_name)
        return {}, f"{type(exc).__name__}: {exc}"


def _engine_info() -> dict[str, Any]:
    """What is known about the active engine without touching the network twice."""
    name = store.get_settings().scan_engine
    info: dict[str, Any] = {"name": name, "version": "", "market_capable": False,
                            "catalog_ok": False, "catalog_error": "", "field_count": 0}
    try:
        engine = get_engine(name)
        info["version"] = engine.library_version
        info["market_capable"] = engine.supports_market_universe
    except Exception as exc:  # noqa: BLE001
        info["catalog_error"] = str(exc)
        return info
    catalog, error = _catalog()
    info["catalog_ok"] = bool(catalog)
    info["catalog_error"] = error
    info["field_count"] = len(catalog)
    return info


def _context(request: Request, page: str, **extra: Any) -> dict[str, Any]:
    """Everything every page needs, including the render stamp.

    The stamp is what makes a stale tab obviously a stale tab: this app changes
    once a morning and does not stream, so a page that cannot say when it was
    drawn is a page you cannot trust.
    """
    context = {
        "request": request,
        "page": page,
        "pages": PAGES,
        "rendered_at": datetime.now(timezone.utc),
        "message": request.query_params.get("msg", ""),
        "tone": request.query_params.get("tone", "ok"),
        "schedule": schedule.report(env.scan_cron),
    }
    context.update(extra)
    return context


def _render(request: Request, template: str, page: str, **extra: Any) -> HTMLResponse:
    return templates.TemplateResponse(request, template, _context(request, page, **extra))


def _retired_fields(run: Run, catalog: dict[str, CatalogField]) -> set[str]:
    """Fields a past run measured that the engine no longer offers.

    History renders the reading the run RECORDED and marks the field retired.
    It never drops the column and never re-renders an old run against today's
    catalog — a run shown against thresholds that are not its own is quietly
    lying. With no catalog to compare against, nothing is marked: "unknown" is
    not "retired".
    """
    if not catalog:
        return set()
    return {r.field for r in run.settings_snapshot.rules if r.field not in catalog}


def _margin_bars(run: Run | None) -> dict[tuple[int, str], int]:
    """Bar width per reading, as a percentage of the strongest in ITS column.

    A row that barely passed and a row that crushed it must look different at a
    glance; the number alone does not carry that, because a relative-volume
    margin and an RSI margin are not on the same scale. Comparing each reading
    only against the same column keeps the comparison honest.
    """
    if run is None or not run.shortlist:
        return {}
    strongest: dict[str, float] = {}
    for entry in run.shortlist:
        for reading in entry.readings:
            strongest[reading.field] = max(strongest.get(reading.field, 0.0), reading.margin)
    bars: dict[tuple[int, str], int] = {}
    for entry in run.shortlist:
        for reading in entry.readings:
            top = strongest.get(reading.field, 0.0)
            if top > 0 and reading.margin > 0:
                # A floor of 6% so a real-but-tiny margin is still visible as
                # something rather than reading as nothing at all.
                bars[(entry.rank, reading.field)] = max(6, round(reading.margin / top * 100))
    return bars


# ------------------------------------------------------------------- scan ----


@router.get("/", response_class=HTMLResponse)
def scan_page(request: Request) -> HTMLResponse:
    run = store.get_latest_run()
    catalog, _ = _catalog()
    return _render(
        request,
        "scan.html",
        "scan",
        run=run,
        bars=_margin_bars(run),
        retired=_retired_fields(run, catalog) if run else set(),
        skips=store.get_run_skips(run.id) if run else {},
    )


@router.get("/runs/{run_id}", response_class=HTMLResponse)
def run_page(request: Request, run_id: int) -> HTMLResponse:
    """One past run, in the same layout as Scan and against ITS OWN snapshot."""
    run = store.get_run(run_id)
    catalog, _ = _catalog()
    return _render(
        request,
        "scan.html",
        "history",
        run=run,
        bars=_margin_bars(run),
        historical=True,
        missing_run=run is None,
        retired=_retired_fields(run, catalog) if run else set(),
        skips=store.get_run_skips(run_id) if run else {},
    )


@router.post("/scan/run")
def run_now(request: Request) -> RedirectResponse:
    """The one place a page may start a scan: an explicit button press.

    Never on page load. This also sends the email for the run, the same as the
    morning schedule would.
    """
    from app.scan import ScanFailed, ScanInProgress, run_scan

    try:
        run_id = run_scan()
    except ScanInProgress:
        return _redirect("/", "A scan is already running. Reload in a moment.", "warn")
    except ScanFailed as exc:
        return _redirect("/", f"The scan failed and was recorded: {exc.reason}", "bad")
    except Exception as exc:  # noqa: BLE001
        log.exception("scan trigger failed outside the scan's own handling")
        return _redirect("/", f"The scan could not start: {type(exc).__name__}: {exc}", "bad")
    run = store.get_run(run_id)
    count = len(run.shortlist) if run else 0
    return _redirect(
        "/",
        f"Scan complete — {count} candidate{'s' if count != 1 else ''} "
        f"passed every filter." if count else
        "Scan complete — nothing passed every filter today.",
    )


# ---------------------------------------------------------------- history ----


@router.get("/history", response_class=HTMLResponse)
def history_page(request: Request) -> HTMLResponse:
    return _render(request, "history.html", "history", runs=store.list_runs(limit=100))


# --------------------------------------------------------------- universe ----


@router.get("/universe", response_class=HTMLResponse)
def universe_page(request: Request, selected: str | None = None) -> HTMLResponse:
    universes = store.list_universes()
    active = store.get_settings().active_universe
    name = selected or active
    chosen = store.get_universe(name) or (store.get_universe(active) if universes else None)

    last_run = store.get_latest_run()
    return _render(
        request,
        "universe.html",
        "universe",
        universes=universes,
        chosen=chosen,
        active=active,
        engine=_engine_info(),
        market_name=MARKET_UNIVERSE,
        # Symbols the last run had to skip, so this is where somebody prunes
        # dead tickers rather than guessing at them.
        skips=store.get_run_skips(last_run.id) if last_run else {},
        last_run=last_run,
    )


@router.post("/universe/activate")
def activate_universe(name: str = Form(...)) -> RedirectResponse:
    universe = store.get_universe(name)
    if universe is None:
        return _redirect("/universe", f"There is no universe called {name!r}.", "bad")
    engine = _engine_info()
    if universe.is_market and not engine["market_capable"]:
        return _redirect(
            "/universe",
            f"The {engine['name']} engine works symbol by symbol and cannot scan "
            f"{MARKET_UNIVERSE}. Pick a named list instead.",
            "bad",
        )
    previous = store.get_settings().active_universe
    store.update_settings(active_universe=name)
    store.record_change("Universe", "active universe", previous, name)
    return _redirect(
        "/universe",
        f"{name} is now the active universe. It applies at the next scan — "
        f"this morning's result is unchanged.",
    )


@router.post("/universe/create")
def create_universe(name: str = Form(...), symbols: str = Form("")) -> RedirectResponse:
    name = name.strip()
    if not name:
        return _redirect("/universe", "A universe needs a name.", "bad")
    if store.get_universe(name) is not None:
        return _redirect("/universe", f"There is already a universe called {name!r}.", "bad")
    parsed, _, invalid = _parse_symbols(symbols)
    store.create_universe(name, parsed, source="Created on the Universe page")
    store.record_change("Universe", f"created universe {name!r}", "", f"{len(parsed)} symbols")
    note = f" {len(invalid)} entry(s) were not ticker-shaped and were dropped." if invalid else ""
    return _redirect(
        "/universe",
        f"Created {name} with {len(parsed)} symbol(s).{note} "
        f"It is not active yet — switch to it when you want the scan to use it.",
    )


@router.post("/universe/rename")
def rename_universe(name: str = Form(...), new_name: str = Form(...)) -> RedirectResponse:
    try:
        store.rename_universe(name, new_name.strip())
    except KeyError:
        return _redirect("/universe", f"There is no universe called {name!r}.", "bad")
    except ValueError as exc:
        return _redirect("/universe", str(exc), "bad")
    store.record_change("Universe", "renamed universe", name, new_name)
    return _redirect(f"/universe?selected={new_name}", f"Renamed to {new_name}.")


@router.post("/universe/delete")
def delete_universe(name: str = Form(...)) -> RedirectResponse:
    try:
        store.delete_universe(name)
    except KeyError:
        return _redirect("/universe", f"There is no universe called {name!r}.", "bad")
    except ValueError as exc:
        return _redirect("/universe", str(exc), "bad")
    store.record_change("Universe", f"deleted universe {name!r}", name, "")
    return _redirect("/universe", f"Deleted {name}.")


def _parse_symbols(raw: str) -> tuple[list[str], list[str], list[str]]:
    """Split a pasted blob into (clean, duplicates-within-the-paste, rejected).

    Whitespace or comma separated, uppercased. Anything not ticker-shaped is
    REPORTED rather than silently dropped — a paste that quietly loses three
    entries is how a universe ends up smaller than the person who pasted it
    believes.
    """
    import re

    ticker = re.compile(r"^[A-Z]{1,5}([.\-][A-Z]{1,3})?$")
    clean: list[str] = []
    duplicates: list[str] = []
    invalid: list[str] = []
    for token in re.split(r"[\s,;]+", raw.strip()):
        if not token:
            continue
        candidate = token.strip().upper()
        if not ticker.match(candidate):
            invalid.append(token)
        elif candidate in clean:
            duplicates.append(candidate)
        else:
            clean.append(candidate)
    return clean, duplicates, invalid


@router.post("/universe/symbols/add")
def add_symbols(name: str = Form(...), symbols: str = Form(...)) -> RedirectResponse:
    universe = store.get_universe(name)
    if universe is None:
        return _redirect("/universe", f"There is no universe called {name!r}.", "bad")
    if universe.is_market:
        return _redirect(
            "/universe",
            f"{MARKET_UNIVERSE} restricts nothing by design — it has no symbol list to edit.",
            "bad",
        )

    parsed, dup_in_paste, invalid = _parse_symbols(symbols)
    if not parsed and not invalid:
        return _redirect(f"/universe?selected={name}", "Nothing to add.", "warn")

    existing = list(universe.symbols)
    already = [s for s in parsed if s in existing]
    fresh = [s for s in parsed if s not in existing]
    store.set_universe_symbols(name, existing + fresh)
    store.record_change(
        "Universe", f"added symbols to {name!r}", f"{len(existing)} symbols",
        f"{len(existing) + len(fresh)} symbols",
    )

    parts = [f"Added {len(fresh)} symbol(s) to {name}."]
    if already:
        parts.append(f"{len(already)} were already in the list ({', '.join(already[:8])}).")
    if dup_in_paste:
        parts.append(f"{len(dup_in_paste)} were repeated in the paste.")
    if invalid:
        parts.append(f"{len(invalid)} were not ticker-shaped and were skipped "
                     f"({', '.join(invalid[:8])}).")
    parts.append("Applies at the next scan.")
    return _redirect(f"/universe?selected={name}", " ".join(parts))


@router.post("/universe/symbols/remove")
def remove_symbol(name: str = Form(...), symbol: str = Form(...)) -> RedirectResponse:
    universe = store.get_universe(name)
    if universe is None:
        return _redirect("/universe", f"There is no universe called {name!r}.", "bad")
    remaining = [s for s in universe.symbols if s != symbol.upper()]
    try:
        store.set_universe_symbols(name, remaining)
    except ValueError as exc:
        return _redirect(f"/universe?selected={name}", str(exc), "bad")
    store.record_change("Universe", f"removed {symbol.upper()} from {name!r}", symbol.upper(), "")
    return _redirect(
        f"/universe?selected={name}",
        f"Removed {symbol.upper()} from {name}. Applies at the next scan.",
    )


# ---------------------------------------------------------------- filters ----


@router.get("/filters", response_class=HTMLResponse)
def filters_page(request: Request, q: str = "") -> HTMLResponse:
    catalog, catalog_error = _catalog()
    rules = store.list_rules()
    app_settings = store.get_settings()

    # Grouped by the catalog's OWN attribute - the field type - because the
    # source publishes no categories of its own and inventing some would be
    # putting a shape on the data that the source never claimed. Searchable
    # because a market-wide scanner supports far more fields than fit a page.
    needle = q.strip().lower()
    matches = [
        f for f in catalog.values()
        if not needle or needle in f.name.lower() or needle in f.label.lower()
    ]
    grouped: dict[str, list[CatalogField]] = {}
    for field in sorted(matches, key=lambda f: f.name.lower()):
        grouped.setdefault(field.type.value, []).append(field)

    return _render(
        request,
        "filters.html",
        "filters",
        rules=rules,
        catalog=catalog,
        catalog_error=catalog_error,
        grouped={k: v[:120] for k, v in sorted(grouped.items())},
        group_totals={k: len(v) for k, v in sorted(grouped.items())},
        total_fields=len(catalog),
        match_count=len(matches),
        query=q,
        engine=_engine_info(),
        shortlist_size=app_settings.shortlist_size,
        allowed=ALLOWED_COMPARISONS,
        numeric_types=NUMERIC_TYPES,
        two_valued=TWO_VALUED,
        defaults=_seeded_defaults(),
    )


def _seeded_defaults() -> dict[str, str]:
    """The shipped values, shown beside the current ones on each card."""
    return {
        "relative_volume": f"{env.filter_relative_volume_min:g}",
        "sma": f"{env.filter_sma_period}-day",
        "rsi": f"{env.filter_rsi_min:g}–{env.filter_rsi_max:g} over {env.filter_rsi_period}",
        "shortlist_size": str(env.shortlist_size),
    }


def _build_rule(
    field: str, comparison: str, value: str, value2: str, compare_to_field: bool,
    label: str, rule_id: int | None = None,
) -> Rule:
    """Turn form strings into a Rule, or raise RuleError in plain words."""
    try:
        chosen = Comparison(comparison)
    except ValueError as exc:
        raise RuleError(f"{comparison!r} is not a comparison this app knows") from exc

    if compare_to_field:
        parsed_value: Any = value.strip()
        parsed_high: Any = None
    else:
        def number(text: str, what: str) -> float:
            try:
                return float(text)
            except (TypeError, ValueError) as exc:
                raise RuleError(f"{what} must be a number, not {text!r}") from exc

        if chosen in TWO_VALUED:
            parsed_value = number(value, "the low edge")
            parsed_high = number(value2, "the high edge")
            if parsed_value >= parsed_high:
                raise RuleError(
                    f"the low edge ({parsed_value:g}) must sit below the high edge "
                    f"({parsed_high:g})"
                )
        elif chosen in (Comparison.IN, Comparison.NOT_IN):
            parsed_value = [v.strip() for v in value.split(",") if v.strip()]
            parsed_high = None
            if not parsed_value:
                raise RuleError("this comparison needs at least one value")
        else:
            parsed_value = number(value, "the threshold")
            parsed_high = None

    try:
        return Rule(
            id=rule_id, field=field.strip(), comparison=chosen, value=parsed_value,
            value2=parsed_high, value_is_field=compare_to_field, label=label.strip(),
        )
    except ValueError as exc:
        raise RuleError(str(exc)) from exc


@router.post("/filters/add")
def add_rule(
    field: str = Form(...),
    comparison: str = Form(...),
    value: str = Form(""),
    value2: str = Form(""),
    compare_to_field: str = Form(""),
    label: str = Form(""),
) -> RedirectResponse:
    catalog, catalog_error = _catalog()
    if catalog_error:
        return _redirect(
            "/filters",
            f"A rule cannot be added while the field catalog is unreachable: {catalog_error}",
            "bad",
        )
    try:
        rule = _build_rule(field, comparison, value, value2, bool(compare_to_field), label)
        validate_rule(rule, catalog)
    except RuleError as exc:
        return _redirect("/filters", f"That rule was not saved: {exc}", "bad")
    saved = store.add_rule(rule)
    store.record_change("Filters", f"added rule on {saved.field}", "", _rule_text(saved))
    return _redirect(
        "/filters",
        f"Added a rule on {saved.field}. It applies at the next scan — "
        f"this morning's shortlist is unchanged.",
    )


@router.post("/filters/{rule_id}/update")
def update_rule(
    rule_id: int,
    field: str = Form(...),
    comparison: str = Form(...),
    value: str = Form(""),
    value2: str = Form(""),
    compare_to_field: str = Form(""),
    label: str = Form(""),
    active: str = Form(""),
) -> RedirectResponse:
    catalog, catalog_error = _catalog()
    if catalog_error:
        return _redirect(
            "/filters",
            f"A rule cannot be changed while the field catalog is unreachable: {catalog_error}",
            "bad",
        )
    before = next((r for r in store.list_rules() if r.id == rule_id), None)
    if before is None:
        return _redirect("/filters", f"There is no rule {rule_id}.", "bad")
    try:
        rule = _build_rule(field, comparison, value, value2, bool(compare_to_field),
                           label, rule_id)
        rule.active = bool(active)
        validate_rule(rule, catalog)
        saved = store.update_rule(rule_id, rule)
    except RuleError as exc:
        return _redirect("/filters", f"That change was not saved: {exc}", "bad")
    except KeyError:
        return _redirect("/filters", f"There is no rule {rule_id}.", "bad")
    store.record_change("Filters", f"changed rule on {saved.field}",
                        _rule_text(before), _rule_text(saved))
    return _redirect("/filters", f"Updated the rule on {saved.field}. Applies at the next scan.")


@router.post("/filters/{rule_id}/delete")
def delete_rule(rule_id: int) -> RedirectResponse:
    rules = store.list_rules()
    if len(rules) <= 1:
        # A screener with no rules would shortlist the whole market, which is
        # not a screen.
        return _redirect(
            "/filters",
            "This is the last rule. A screener with no rules would shortlist the "
            "whole market, so one must remain.",
            "bad",
        )
    target = next((r for r in rules if r.id == rule_id), None)
    try:
        store.delete_rule(rule_id)
    except KeyError:
        return _redirect("/filters", f"There is no rule {rule_id}.", "bad")
    store.record_change("Filters", f"removed rule on {target.field}" if target else "removed a rule",
                        _rule_text(target) if target else "", "")
    return _redirect("/filters", "Rule removed. Applies at the next scan.")


@router.post("/filters/restore")
def restore_rules() -> RedirectResponse:
    before = "; ".join(_rule_text(r) for r in store.list_rules())
    rules = store.restore_default_rules()
    store.record_change("Filters", "restored the seeded rule set", before,
                        "; ".join(_rule_text(r) for r in rules))
    return _redirect(
        "/filters",
        "Restored the three rules this build ships with. They apply at the next scan.",
    )


@router.post("/filters/shortlist-size")
def set_shortlist_size(shortlist_size: str = Form(...)) -> RedirectResponse:
    try:
        size = int(shortlist_size)
    except (TypeError, ValueError):
        return _redirect("/filters", f"{shortlist_size!r} is not a whole number.", "bad")
    if not 1 <= size <= 200:
        return _redirect("/filters", "The shortlist size must be between 1 and 200.", "bad")
    previous = store.get_settings().shortlist_size
    store.update_settings(shortlist_size=size)
    store.record_change("Filters", "shortlist size", previous, size)
    return _redirect("/filters", f"The shortlist will keep {size} rows from the next scan.")


def _rule_text(rule: Rule) -> str:
    """One rule as a line, for the change record."""
    if rule.value_is_field:
        return f"{rule.field} {rule.comparison.value} field:{rule.value}"
    if rule.value2 is not None:
        return f"{rule.field} {rule.comparison.value} {rule.value}..{rule.value2}"
    return f"{rule.field} {rule.comparison.value} {rule.value}"


# --------------------------------------------------------------- settings ----


@router.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request) -> HTMLResponse:
    app_settings = store.get_settings()
    last_run = store.get_latest_run()
    mail_ok, mail_detail = is_configured()
    return _render(
        request,
        "settings.html",
        "settings",
        settings=app_settings,
        recipient=mask(app_settings.email_to),
        mail_ok=mail_ok,
        mail_detail=mail_detail,
        # Set-or-not only. The value never renders and no form can change it.
        smtp_set=bool(env.smtp_password) and not env.smtp_password.startswith("your_"),
        # Which way mail actually leaves this app. Derived from the
        # credentials, so the page reports what WILL happen rather than what
        # somebody once configured.
        transport=transport(),
        uses_api=transport() == HTTPS_API,
        api_key_set=bool(env.resend_api_key),
        mail_from=env.mail_from,
        smtp_host=env.smtp_host,
        smtp_port=env.smtp_port,
        smtp_user_masked=mask(env.smtp_username),
        engine=_engine_info(),
        engines=ENGINE_NAMES,
        last_run=last_run,
        changes=store.recent_changes(20),
        dashboard_url=env.dashboard_url,
    )


@router.post("/settings/recipient")
def set_recipient(email_to: str = Form(...)) -> RedirectResponse:
    address = email_to.strip()
    if "@" not in address or len(address) < 5:
        return _redirect("/settings", f"{address!r} does not look like an address.", "bad")
    previous = store.get_settings().email_to
    store.update_settings(email_to=address)
    # Masked on both sides: the record is read on screen and the owner's real
    # address never appears whole anywhere in this app.
    store.record_change("Settings", "delivery address", mask(previous), mask(address))
    return _redirect(
        "/settings",
        f"The morning email will go to {mask(address)} from the next scan onward.",
    )


@router.post("/settings/test-email")
def test_email() -> RedirectResponse:
    try:
        run_id, recipient, how = send_test()
    except MailNotConfigured as exc:
        return _redirect("/settings", f"Nothing was sent: {exc}", "bad")
    except SendFailed as exc:
        # The mail server's own words. A summarised "auth failed" throws away
        # the one thing that names the actual problem.
        return _redirect("/settings", f"The mail server refused: {exc}", "bad")
    except Exception as exc:  # noqa: BLE001
        log.exception("test send failed unexpectedly")
        return _redirect("/settings", f"The send failed: {type(exc).__name__}: {exc}", "bad")
    return _redirect(
        "/settings",
        f"Sent run {run_id} to {recipient} via {how}. Check the inbox.",
    )


__all__ = ["router", "templates", "DeliveryStatus", "RunStatus"]
