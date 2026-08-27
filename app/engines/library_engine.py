"""The `library` engine — the scan is a QUERY.

**This is the only module in the app that knows the data library's
vocabulary.** Everything else speaks `app.models`. That is what makes the
switch described in `docs/screener_libraries.md` one file's work instead of a
rewrite, and it is why the library version is pinned in `requirements.txt`.

The library is `tradingview-screener`; the survey that picked it, and the
concrete failures that would send us to the next candidate, are in
`docs/screener_libraries.md`.
"""

from __future__ import annotations

import logging
from importlib.metadata import PackageNotFoundError, version as pkg_version

import requests
from tradingview_screener import Query, col

from app.engines.base import EngineError, QueryResult
from app.filters import fields_named_by
from app.models import CatalogField, Comparison, FieldType, Rule

log = logging.getLogger(__name__)

#: The scanner's own field catalog. One plain HTTP request; the library itself
#: publishes no catalog (its `Column` accepts any string), so this is where the
#: vocabulary comes from.
METAINFO_URL = "https://scanner.tradingview.com/america/metainfo"

#: A browser-ish User-Agent. The endpoint is public but bare-client requests
#: get less predictable treatment, and being a polite client costs nothing.
_HEADERS = {"User-Agent": "Mozilla/5.0 (market-screener; educational build)"}

_MARKET = "america"

#: How the scanner types its fields, mapped to the app's own small set.
#: Types absent from this map are NOT offered as filters: `num_slice`, `map`,
#: `interface`, `time` and friends are not scalars a threshold can be compared
#: against, so the Filters page simply does not show them. That is a
#: deliberate narrowing of 3,771 fields to the ones a rule can actually mean.
_TYPE_MAP: dict[str, FieldType] = {
    "number": FieldType.NUMBER,
    "percent": FieldType.PERCENT,
    "price": FieldType.PRICE,
    "fundamental_price": FieldType.PRICE,
    "text": FieldType.TEXT,
    "bool": FieldType.BOOL,
    "set": FieldType.SET,
}

_UNITS: dict[FieldType, str | None] = {
    FieldType.PERCENT: "%",
    FieldType.PRICE: "USD",
    FieldType.NUMBER: None,
    FieldType.TEXT: None,
    FieldType.BOOL: None,
    FieldType.SET: None,
}

#: The three fields the build's seeded rules name, mapped to this engine's own
#: names. Every one of these was confirmed present BY NAME in a live catalog
#: probe on 2026-08-23 (see docs/screener_libraries.md) rather than assumed.
#: If the scanner renames one, this table is the only thing that changes.
SEED_FIELDS = {
    "relative_volume": "relative_volume_10d_calc",
    "price": "close",
    "sma200": "SMA200",
    "rsi14": "RSI",
}

#: Columns every run asks for beyond its rules' own fields — what the shortlist
#: displays, plus the bar timestamp the staleness check needs.
DISPLAY_FIELDS = ["name", "description", "close", "volume", "market_cap_basic", "exchange", "sector"]
TIME_FIELD = "time"

#: `Market` means every US COMMON STOCK on the three main exchanges — not
#: funds, not units, not preferred shares, not OTC. Two readings of "no symbol
#: restriction" were defensible; this is the narrower one, taken because the
#: app is a stock screener and the alternative fills a top-10 with instruments
#: nobody meant to screen. Stated here rather than hidden: it is one condition
#: list, in one place.
def _instrument_conditions() -> list:
    return [
        col("type") == "stock",
        col("typespecs").has(["common"]),
        col("is_primary") == True,  # noqa: E712 - the library builds a filter, not a bool
        col("exchange").isin(["AMEX", "NASDAQ", "NYSE"]),
    ]


def _choice_strings(raw: object) -> list[str] | None:
    """Normalise the scanner's enumerated values to plain strings.

    Most enumerated fields list their values as strings, but some list them as
    `{"id": ..., "name": ...}` objects. The name is the thing a filter is
    matched on, so that is what the Filters page must offer — and matching is
    LITERAL, which is why these are taken from the live catalog rather than
    typed from intuition.
    """
    if not raw or not isinstance(raw, list):
        return None
    out: list[str] = []
    for item in raw:
        if isinstance(item, dict):
            value = item.get("name") or item.get("id")
            if value:
                out.append(str(value))
        elif item != "":
            out.append(str(item))
    return out or None


def _prettify(name: str) -> str:
    """Turn a scanner field name into something readable on the Filters page."""
    return name.replace("_", " ").replace("|", " @ ").strip().capitalize()


class LibraryEngine:
    """Asks a market-wide scanner one question and gets every row back."""

    name = "library"
    supports_market_universe = True

    def __init__(self) -> None:
        try:
            self.library_version = pkg_version("tradingview-screener")
        except PackageNotFoundError:  # pragma: no cover - only if install is broken
            self.library_version = "unknown"
        self._catalog: list[CatalogField] | None = None

    # ---- catalog -------------------------------------------------------

    def catalog(self) -> list[CatalogField]:
        """Fetch the scanner's field catalog.

        Cached for the life of the process: it is the same answer for every
        request, and re-fetching it per page load would be rude to a free
        endpoint. A restart picks up a changed catalog.
        """
        if self._catalog is not None:
            return self._catalog
        try:
            resp = requests.get(METAINFO_URL, headers=_HEADERS, timeout=30)
            resp.raise_for_status()
            payload = resp.json()
        except Exception as exc:
            log.error("catalog fetch failed: %s: %s", type(exc).__name__, exc)
            raise EngineError(
                f"could not fetch the scanner field catalog from {METAINFO_URL}: "
                f"{type(exc).__name__}: {exc}"
            ) from exc

        raw = payload.get("fields")
        if not raw:
            log.error("catalog response carried no 'fields' key; keys were %s", list(payload))
            raise EngineError("the scanner field catalog came back with no fields in it")

        fields: list[CatalogField] = []
        for entry in raw:
            ftype = _TYPE_MAP.get(entry.get("t", ""))
            if ftype is None:
                continue  # not a scalar a rule can compare against
            fname = entry["n"]
            choices = _choice_strings(entry.get("r"))
            fields.append(
                CatalogField(
                    name=fname,
                    label=_prettify(fname),
                    type=ftype,
                    unit=_UNITS[ftype],
                    choices=choices,
                )
            )
        fields.sort(key=lambda f: f.name)
        log.info(
            "catalog: %d of %d scanner fields are filterable scalars", len(fields), len(raw)
        )
        self._catalog = fields
        return fields

    # ---- query ---------------------------------------------------------

    def _condition(self, rule: Rule):
        """Turn one app rule into one library filter.

        The library compares a column against another column when handed a
        field name, which is how "price above its own 200-day average" stays a
        single server-side condition instead of a local post-filter.
        """
        c = col(rule.field)
        cmp_ = rule.comparison
        threshold = col(str(rule.value)) if rule.value_is_field else rule.value
        if cmp_ is Comparison.GT:
            return c > threshold
        if cmp_ is Comparison.GTE:
            return c >= threshold
        if cmp_ is Comparison.LT:
            return c < threshold
        if cmp_ is Comparison.LTE:
            return c <= threshold
        if cmp_ is Comparison.EQ:
            return c == threshold
        if cmp_ is Comparison.NEQ:
            return c != threshold
        if cmp_ is Comparison.BETWEEN:
            return c.between(threshold, rule.value2)
        if cmp_ is Comparison.NOT_BETWEEN:
            return c.not_between(threshold, rule.value2)
        if cmp_ is Comparison.IN:
            return c.isin(list(rule.value))
        if cmp_ is Comparison.NOT_IN:
            return c.not_in(list(rule.value))
        raise EngineError(f"comparison {cmp_} has no library equivalent")

    def run_query(
        self,
        rules: list[Rule],
        symbols: list[str] | None,
        extra_fields: list[str],
    ) -> QueryResult:
        """One request for the matches, one cheap one for the denominator.

        The second request is what lets a skip say WHY. Without it, a symbol
        the scanner has never heard of and a symbol that simply failed the
        rules are indistinguishable, and the run's "scanned" count is a guess.
        """
        # fields_named_by, NOT [r.field for r in rules]: a field-to-field rule
        # needs the far side selected too, or the column it measures against
        # comes back absent and the scan correctly refuses to rank anything.
        rule_fields = fields_named_by(rules)
        wanted = list(dict.fromkeys([*DISPLAY_FIELDS, TIME_FIELD, *rule_fields, *extra_fields]))

        known, known_times = self._known_instruments(symbols)

        query = (
            Query()
            .select(*wanted)
            .set_markets(_MARKET)
            .where(*self._universe_conditions(symbols), *[self._condition(r) for r in rules])
            .limit(20_000)
        )
        try:
            total, frame = query.get_scanner_data()
        except Exception as exc:
            log.error(
                "scanner query failed (universe=%s, %d rules): %s: %s",
                "Market" if symbols is None else f"{len(symbols)} symbols",
                len(rules),
                type(exc).__name__,
                exc,
            )
            raise EngineError(
                f"the scanner did not answer: {type(exc).__name__}: {exc}"
            ) from exc

        rows: dict[str, dict[str, object]] = {}
        names: dict[str, str] = {}
        for record in frame.to_dict(orient="records"):
            ticker = str(record.get("name") or record.get("ticker") or "").strip()
            if not ticker:
                continue
            # A field the source did not populate is ABSENT, not None. The
            # scan's populated-field check depends on that distinction: a
            # column full of nothing must fail the run, not rank as zero.
            rows[ticker] = {k: v for k, v in record.items() if v is not None}
            names[ticker] = str(record.get("description") or "")

        skipped: dict[str, str] = {}
        if symbols is not None:
            for sym in symbols:
                if sym not in known:
                    skipped[sym] = (
                        "not found by the scanner as a common stock on AMEX/NASDAQ/NYSE"
                    )

        # Staleness: compare every bar timestamp against the NEWEST one this
        # run saw. The market's own answer to "what was the last trading day"
        # beats a holiday calendar nobody maintains, and it is holiday-proof.
        # A symbol lagging that maximum is a skip, never scanned with old
        # numbers.
        stale = self._stale_symbols(known_times, rows)
        for sym, why in stale.items():
            skipped.setdefault(sym, why)
            rows.pop(sym, None)

        scanned = len(known) - sum(1 for s in skipped if s in known)

        log.info(
            "scanner answered: %d matching rows, %d scanned, %d skipped "
            "(universe=%s, %d matched the rules before staleness)",
            len(rows),
            scanned,
            len(skipped),
            "Market" if symbols is None else f"{len(symbols)} symbols",
            total,
        )
        return QueryResult(rows=rows, names=names, skipped=skipped, scanned=scanned)

    def _universe_conditions(self, symbols: list[str] | None) -> list:
        """Instrument conditions, plus the universe restriction when there is one.

        The restriction is `name in [...]`, NOT the library's `set_tickers`.
        Probed live: `set_tickers` wants EXCHANGE:TICKER and returns **zero
        rows and no error** for bare tickers, which is the silent-empty
        failure this build is written against. The universe files hold bare
        tickers, so `name` is what they are matched on.
        """
        conditions = _instrument_conditions()
        if symbols is not None:
            conditions.append(col("name").isin(list(symbols)))
        return conditions

    def _known_instruments(
        self, symbols: list[str] | None
    ) -> tuple[set[str], dict[str, float]]:
        """Which symbols the scanner actually has, and each one's bar time.

        This is the run's denominator. One request, no rules applied.
        """
        try:
            total, frame = (
                Query()
                .select("name", TIME_FIELD)
                .set_markets(_MARKET)
                .where(*self._universe_conditions(symbols))
                .limit(20_000)
                .get_scanner_data()
            )
        except Exception as exc:
            log.error(
                "universe probe failed: %s: %s - cannot say how much was scanned",
                type(exc).__name__,
                exc,
            )
            raise EngineError(
                f"the scanner did not answer the universe probe: "
                f"{type(exc).__name__}: {exc}"
            ) from exc

        known: set[str] = set()
        times: dict[str, float] = {}
        for record in frame.to_dict(orient="records"):
            ticker = str(record.get("name") or "").strip()
            if not ticker:
                continue
            known.add(ticker)
            bar_time = record.get(TIME_FIELD)
            if isinstance(bar_time, (int, float)):
                times[ticker] = float(bar_time)
        log.info("universe probe: scanner knows %d of the requested instruments (total %d)",
                 len(known), total)
        return known, times

    @staticmethod
    def _stale_symbols(
        known_times: dict[str, float], rows: dict[str, dict[str, object]]
    ) -> dict[str, str]:
        """Symbols whose latest bar is older than the newest bar this run saw."""
        if not known_times:
            return {}
        newest = max(known_times.values())
        stale: dict[str, str] = {}
        for ticker in rows:
            bar_time = known_times.get(ticker)
            if bar_time is None:
                stale[ticker] = "no bar timestamp returned"
            elif bar_time < newest:
                lag_days = (newest - bar_time) / 86_400
                stale[ticker] = f"stale: last bar {lag_days:.1f} days behind the newest in this run"
        if stale:
            log.info(
                "staleness: %d symbols lag the newest bar in this run and were skipped",
                len(stale),
            )
        return stale
