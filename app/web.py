"""The FastAPI application: the API, the five dashboard pages, and the store.

Server-rendered Jinja with no build step and no client framework. The API lives
under `/api` and is what the dashboard and the schedule both call; the pages
live at the root and the front door lands on Scan.

**Every page always loads.** The page handlers catch their own trouble, and the
handler at the bottom of this file is the last resort behind them: whatever
happens, a reader gets a plain message rather than a stack trace or a blank.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app import pages, store
from app.api import router as api_router
from app.config import settings
from app.models import Reading

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
)
log = logging.getLogger(__name__)

HERE = Path(__file__).resolve().parent
TEMPLATE_DIR = HERE / "templates"
STATIC_DIR = HERE / "static"
TEMPLATE_DIR.mkdir(exist_ok=True)
STATIC_DIR.mkdir(exist_ok=True)

templates = Jinja2Templates(directory=str(TEMPLATE_DIR))


# --------------------------------------------------------- template filters --


def _fmt(value: Any) -> str:
    """One reading, formatted the way the whole app formats readings.

    Large values as whole numbers with separators, everything else to two
    decimals. A column mixing `12.5` and `12.5301` is the fastest way to make
    generated output look unfinished, and this is the one place that decision
    is made for the pages.
    """
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (int, float)):
        return f"{value:,.0f}" if abs(value) >= 1000 else f"{value:,.2f}"
    if isinstance(value, (list, tuple)):
        return ", ".join(str(v) for v in value)
    return str(value)


def _thresh(reading: Reading) -> str:
    """What a reading was measured against, as a person would say it."""
    if reading.threshold_high is not None:
        return f"{_fmt(reading.threshold)}–{_fmt(reading.threshold_high)}"
    if reading.threshold_field:
        return f"{reading.threshold_field} ({_fmt(reading.threshold)})"
    return _fmt(reading.threshold)


templates.env.filters["fmt"] = _fmt
templates.env.filters["thresh"] = _thresh
pages.templates = templates


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Create and seed the store before the first request."""
    store.initialise()
    yield


app = FastAPI(
    title="Market Screener",
    version="1.0.0",
    summary="A morning screener: scan, rank, record, and mail the shortlist.",
    description=(
        "Once a morning, before the US market opens, this scans a universe of "
        "stocks for unusual volume, price above a long moving average, and "
        "momentum that has not run too far; ranks whatever passes every rule; "
        "and keeps the run so the morning can be re-read later.\n\n"
        "**It reads the market and never trades it.** There are no broker "
        "credentials here and no orders are placed. What it produces is a list "
        "of candidates for your own research — not recommendations, and not "
        "advice."
    ),
    lifespan=lifespan,
)

app.include_router(api_router)
app.include_router(pages.router)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.exception_handler(500)
@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception) -> HTMLResponse:
    """The last resort behind the page handlers.

    A dashboard that answers a fault with a stack trace has failed twice: once
    at the fault, and once at telling the reader what to do about it. The full
    detail goes to the log, where it can actually be read.
    """
    log.exception("unhandled error serving %s", request.url.path)
    # The API answers in its own idiom; only the pages get an HTML apology.
    if request.url.path.startswith("/api"):
        from fastapi.responses import JSONResponse

        return JSONResponse(
            {"detail": f"{type(exc).__name__}: {exc}"}, status_code=500
        )
    return templates.TemplateResponse(
        request,
        "error.html",
        {
            "request": request,
            "page": "",
            "pages": pages.PAGES,
            "rendered_at": datetime.now(tz=None),
            "message": "",
            "tone": "bad",
            "schedule": None,
            "detail": f"{type(exc).__name__}: {exc}",
        },
        status_code=500,
    )
