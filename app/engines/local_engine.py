"""The `local` engine — the scan is a PIPELINE.

This is the honest half of depending on somebody else's scanner. The `library`
engine is fast because a public endpoint answers the whole market in one
request, and that endpoint never promised us anything. This one downloads bar
history per symbol and works the same readings out itself, so the build has an
answer to "what if that service stops" other than a shrug.

**This is the only module in the app that knows `yfinance`.** It deliberately
publishes its fields under the SAME names the library engine uses, so the
seeded rules run unchanged under either engine and switching is a setting
rather than a migration.

Its catalog is small and fixed: the readings it knows how to compute, and
nothing else. That is why the Filters page generates its inputs from a catalog
instead of hard-coding them — the same pages work here, with fewer fields on
offer.
"""

from __future__ import annotations

import logging
import math
from importlib.metadata import PackageNotFoundError, version as pkg_version
from typing import Any

import pandas as pd
import yfinance as yf

from app.engines.base import EngineError, QueryResult
from app.filters import evaluate, threshold_for
from app.models import CatalogField, FieldType, Rule

log = logging.getLogger(__name__)

#: Enough runway for the longest indicator here. A 200-day average needs well
#: over 200 bars before its first value means anything, so two years of daily
#: bars is fetched and a symbol with less is a SKIP, never a zero.
HISTORY_PERIOD = "2y"
MIN_BARS = 220

#: Symbols per download request. `yfinance` batches internally; a few hundred
#: symbols is a real load on a free feed, so this is chunked and never
#: retried in a tight loop.
CHUNK_SIZE = 100

RSI_PERIOD = 14
RELATIVE_VOLUME_WINDOW = 10
SMA_LONG = 200
SMA_SHORT = 50

#: Deliberately the same names the library engine reports. See the module
#: docstring: identical names are what make `SCAN_ENGINE` a setting rather
#: than a migration.
FIELDS: list[CatalogField] = [
    CatalogField(name="close", label="Last price", type=FieldType.PRICE, unit="USD"),
    CatalogField(name="volume", label="Volume", type=FieldType.NUMBER),
    CatalogField(
        name="relative_volume_10d_calc",
        label="Relative volume (10d)",
        type=FieldType.NUMBER,
    ),
    CatalogField(name="SMA200", label="SMA 200", type=FieldType.NUMBER),
    CatalogField(name="SMA50", label="SMA 50", type=FieldType.NUMBER),
    CatalogField(name="RSI", label="RSI (14)", type=FieldType.NUMBER),
    CatalogField(name="change", label="Change today", type=FieldType.PERCENT, unit="%"),
]

#: The three readings the build ships with, under this engine's names.
SEED_FIELDS = {
    "relative_volume": "relative_volume_10d_calc",
    "price": "close",
    "sma200": "SMA200",
    "rsi14": "RSI",
}


def _wilder_rsi(closes: pd.Series, period: int = RSI_PERIOD) -> float | None:
    """Wilder's RSI, the definition the standard charting packages use.

    Wilder's smoothing, not a simple mean of gains and losses — the two give
    visibly different numbers and quoting one while computing the other is
    exactly the wrong-but-plausible reading this build is written against.
    """
    if len(closes) < period + 1:
        return None
    delta = closes.diff().dropna()
    gains = delta.clip(lower=0.0)
    losses = -delta.clip(upper=0.0)
    avg_gain = gains.ewm(alpha=1 / period, adjust=False).mean().iloc[-1]
    avg_loss = losses.ewm(alpha=1 / period, adjust=False).mean().iloc[-1]
    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    value = 100.0 - (100.0 / (1.0 + rs))
    return None if math.isnan(value) else float(value)


class LocalEngine:
    """Downloads bars and computes the readings itself."""

    name = "local"
    #: A per-symbol downloader cannot be asked for "every US stock", so the
    #: unrestricted Market universe is not offered under this engine. The
    #: Universe page says so plainly rather than showing an option that would
    #: hang.
    supports_market_universe = False

    def __init__(self) -> None:
        try:
            self.library_version = pkg_version("yfinance")
        except PackageNotFoundError:  # pragma: no cover - only if install is broken
            self.library_version = "unknown"

    def catalog(self) -> list[CatalogField]:
        """The fixed set this engine knows how to compute."""
        return list(FIELDS)

    def run_query(
        self,
        rules: list[Rule],
        symbols: list[str] | None,
        extra_fields: list[str],  # noqa: ARG002 - see the docstring
    ) -> QueryResult:
        """Download, compute, then apply the rules here.

        `extra_fields` is accepted for interface parity and deliberately
        ignored: this engine returns everything it computes for every symbol,
        because there is no per-column cost once the bars are down.
        """
        if symbols is None:
            raise EngineError(
                "the local engine cannot scan the unrestricted Market universe - "
                "it downloads per symbol. Pick a named universe, or switch "
                "SCAN_ENGINE to 'library'."
            )
        if not symbols:
            raise EngineError("the universe is empty - there is nothing to scan")

        computed, skipped = self._readings_for(symbols)

        # Staleness: compare each symbol's last bar against the NEWEST bar this
        # run saw. The market's own answer to "what was the last trading day"
        # beats a holiday calendar nobody maintains, and it is holiday-proof.
        if computed:
            newest = max(v["_bar_date"] for v in computed.values())
            for ticker in list(computed):
                bar_date = computed[ticker]["_bar_date"]
                if bar_date < newest:
                    lag = (newest - bar_date).days
                    skipped[ticker] = (
                        f"stale: last bar {bar_date.date()} is {lag} day(s) behind "
                        f"the newest bar in this run ({newest.date()})"
                    )
                    computed.pop(ticker)
            if skipped:
                log.info("%d symbols skipped after download", len(skipped))

        rows: dict[str, dict[str, Any]] = {}
        for ticker, values in computed.items():
            row = {k: v for k, v in values.items() if not k.startswith("_")}
            if all(evaluate(r, row.get(r.field), threshold_for(r, row)) for r in rules):
                rows[ticker] = row

        log.info(
            "local engine: %d of %d symbols scanned, %d skipped, %d matched the rules",
            len(computed),
            len(symbols),
            len(skipped),
            len(rows),
        )
        return QueryResult(
            rows=rows,
            names={t: "" for t in rows},
            skipped=skipped,
            scanned=len(computed),
        )

    # ---- the download and the arithmetic --------------------------------

    def _readings_for(
        self, symbols: list[str]
    ) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
        computed: dict[str, dict[str, Any]] = {}
        skipped: dict[str, str] = {}

        for start in range(0, len(symbols), CHUNK_SIZE):
            chunk = symbols[start : start + CHUNK_SIZE]
            log.info(
                "downloading bars for symbols %d-%d of %d",
                start + 1,
                start + len(chunk),
                len(symbols),
            )
            try:
                frame = yf.download(
                    chunk,
                    period=HISTORY_PERIOD,
                    interval="1d",
                    auto_adjust=False,
                    progress=False,
                    group_by="ticker",
                    threads=True,
                )
            except Exception as exc:
                # One bad chunk is not a reason to invent numbers for it. Every
                # symbol in it is counted as a skip with the vendor's own
                # error, and the scan's partial-run threshold decides whether
                # the result is still worth calling complete.
                log.error(
                    "bar download failed for %d symbols (%s...): %s: %s",
                    len(chunk),
                    chunk[0],
                    type(exc).__name__,
                    exc,
                )
                for sym in chunk:
                    skipped[sym] = f"download failed: {type(exc).__name__}: {exc}"
                continue

            if frame is None or frame.empty:
                log.error("bar download returned nothing for %d symbols", len(chunk))
                for sym in chunk:
                    skipped[sym] = "download returned no bars at all"
                continue

            for sym in chunk:
                try:
                    bars = frame[sym] if isinstance(frame.columns, pd.MultiIndex) else frame
                except KeyError:
                    skipped[sym] = "not present in the downloaded data"
                    continue
                values, why = self._compute(bars)
                if values is None:
                    skipped[sym] = why
                    continue
                computed[sym] = values

        return computed, skipped

    @staticmethod
    def _compute(bars: pd.DataFrame) -> tuple[dict[str, Any] | None, str]:
        """Work the readings out for one symbol, or say why it cannot be used."""
        if bars is None or bars.empty:
            return None, "no bars returned"
        bars = bars.dropna(subset=["Close"])
        if len(bars) < MIN_BARS:
            return None, (
                f"only {len(bars)} daily bars, and a {SMA_LONG}-day average needs "
                f"at least {MIN_BARS} to mean anything"
            )

        closes = bars["Close"].astype(float)
        volumes = bars["Volume"].astype(float)

        last_close = float(closes.iloc[-1])
        last_volume = float(volumes.iloc[-1])
        prior_volume = volumes.iloc[-(RELATIVE_VOLUME_WINDOW + 1) : -1].mean()
        rsi = _wilder_rsi(closes)

        if prior_volume is None or math.isnan(prior_volume) or prior_volume <= 0:
            return None, "no usable volume history to compare today's volume against"
        if rsi is None:
            return None, "not enough history to compute RSI"

        return (
            {
                "close": round(last_close, 4),
                "volume": last_volume,
                "relative_volume_10d_calc": round(last_volume / float(prior_volume), 4),
                "SMA200": round(float(closes.iloc[-SMA_LONG:].mean()), 4),
                "SMA50": round(float(closes.iloc[-SMA_SHORT:].mean()), 4),
                "RSI": round(rsi, 4),
                "change": round(
                    (last_close / float(closes.iloc[-2]) - 1.0) * 100.0, 4
                ),
                "_bar_date": bars.index[-1].to_pydatetime(),
            },
            "",
        )
