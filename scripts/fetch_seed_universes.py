"""Fetch the committed seed universes. Run by hand, never by the app.

    python scripts/fetch_seed_universes.py

Writes `data/universes/default.txt`, `sp500.txt` and `nasdaq100.txt`, each with
its source and fetch date in a header comment.

**Why a script and not a list typed into a file.** Asked for the S&P 500, a
language model will produce five hundred plausible tickers, and the list will be
quietly wrong — companies that left years ago, companies that were never in it,
tickers that changed. Nothing about the output looks wrong. That is the exact
failure this whole build is written against, so the list is FETCHED from a named
source, validated, and only then written.

The app never runs this. It reads the committed files once, on first start, and
after that the universes live in the run store and are edited on the Universe
page. Refresh whenever you like: index membership moves a few times a quarter,
and a screener whose watchlist is three months stale is still a working screener.

Three sources, doing three different jobs:

* **A — the scan library's own index-membership field.** Same vendor the app
  already trusts, one request, no new dependency.
* **B — the public encyclopedia constituents tables.** The independent second
  opinion. Its membership data is published under a share-alike licence, which
  is the honest path for a free educational build.
* **C — the exchange's listed-symbol directory.** Plain pipe-delimited text.
  Carries no index membership, so it cannot produce either index list; what it
  is for is *validating* that every symbol is a real, currently-listed US
  security, and building the Default list.

Nothing here uses a browser. Every source is a plain HTTP request.

**One prerequisite that is deliberately NOT in requirements.txt:** the
constituents tables are parsed with `pandas.read_html`, which needs `lxml`
installed. This script runs by hand at build time and never on the host, so
shipping lxml to production would install a parser the app never imports.
Install it here when you need it:

    python -m pip install lxml
"""

from __future__ import annotations

import io
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path

import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tradingview_screener import Query, col  # noqa: E402

from app.config import SEED_UNIVERSE_DIR  # noqa: E402

HEADERS = {"User-Agent": "Mozilla/5.0 (market-screener seed fetch; educational build)"}
TODAY = date.today().isoformat()

NASDAQ_LISTED = "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt"
OTHER_LISTED = "https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt"

WIKI = "https://en.wikipedia.org/wiki/"

#: How big the Default watchlist is: the most liquid US common stocks by
#: average dollar volume. Reproducible, unlike a hand-picked list of large caps.
DEFAULT_SIZE = 300

#: A constituents table's symbol column is not called the same thing on every
#: article — one says `Symbol`, another says `Ticker`. Match a small set rather
#: than one name, and select the table BY its columns, never by position:
#: article layouts change and a positional pick silently grabs a navigation box.
SYMBOL_COLUMNS = {"symbol", "ticker", "ticker symbol"}

#: How far the fetched count may sit from the index's nominal size. An index
#: named for five hundred companies routinely carries a few more tickers,
#: because several companies have more than one share class in it - a check
#: demanding exactly the round number fails on perfectly correct data.
NOMINAL_TOLERANCE = 0.10

#: How far the count may move since the file already in the repo. A couple of
#: names in or out is an ordinary rebalance; a bigger swing means a source
#: changed shape.
DRIFT_TOLERANCE = 0.05

#: How far the two independent sources may disagree with EACH OTHER before the
#: run stops. Compared source to source, never to a number written down here.
DISAGREEMENT_TOLERANCE = 0.05

TICKER_RE = re.compile(r"^[A-Z]{1,5}([.\-][A-Z]{1,3})?$")


class GateFailed(Exception):
    """A validation check said no. The previous committed file stays."""


def _instrument_conditions() -> list:
    """US common stocks on the three main exchanges. Matches the app's engine."""
    return [
        col("type") == "stock",
        col("typespecs").has(["common"]),
        col("is_primary") == True,  # noqa: E712 - builds a filter, not a bool
        col("exchange").isin(["AMEX", "NASDAQ", "NYSE"]),
    ]


# ------------------------------------------------- Source C: the directory --


def listed_symbols() -> set[str]:
    """Every currently-listed US security, from the exchange's own directory.

    Two requests, pipe-delimited text, no key and no parser beyond a split.
    """
    listed: set[str] = set()
    for url, column in ((NASDAQ_LISTED, "Symbol"), (OTHER_LISTED, "ACT Symbol")):
        resp = requests.get(url, headers=HEADERS, timeout=60)
        resp.raise_for_status()
        frame = pd.read_csv(io.StringIO(resp.text), sep="|")
        # The last row of each file is a "File Creation Time" footer, not a
        # security. Dropping it by name rather than by position.
        frame = frame[~frame[column].astype(str).str.contains("File Creation Time", na=False)]
        if "Test Issue" in frame.columns:
            frame = frame[frame["Test Issue"] != "Y"]
        listed.update(frame[column].astype(str).str.strip().str.upper())
        print(f"  directory {url.rsplit('/', 1)[-1]}: {len(frame)} rows")
    print(f"  listed universe: {len(listed)} symbols")
    return listed


# --------------------------------------- Source A: the scanner's own field --


def _index_membership() -> tuple[dict[str, list[str]], Counter]:
    """Every symbol's index memberships, market-wide, in ONE request.

    Whole-market with a high limit, then filtered locally: the endpoint has no
    server-side "contains" operator for a list-valued field, and fighting that
    costs more than filtering a few thousand rows here.

    **Deliberately WITHOUT the app's instrument conditions.** An index's
    membership is the index's membership; narrowing it to primary-listed common
    stock drops the depositary receipts (ARM, ASML, PDD, TRI, FER) and the
    second share classes (GOOGL) that really are constituents. Observed
    2026-08-23: applying that filter here made the two sources disagree on six
    names and the gate correctly refused to write the file. The app's own
    `Market` universe still applies those conditions - that is a decision about
    what this screener screens, not a claim about what the index contains.
    """
    total, frame = (
        Query()
        .select("name", "indexes")
        .set_markets("america")
        .limit(30_000)
        .get_scanner_data()
    )
    print(f"  scanner returned {len(frame)} of {total} instruments")

    memberships: dict[str, list[str]] = {}
    names = Counter()
    for record in frame.to_dict(orient="records"):
        ticker = str(record.get("name") or "").strip().upper()
        entries = record.get("indexes")
        if not ticker or not isinstance(entries, list):
            continue
        index_names = [
            str(e.get("name")) for e in entries if isinstance(e, dict) and e.get("name")
        ]
        memberships[ticker] = index_names
        names.update(index_names)
    return memberships, names


def resolve_index_name(available: Counter, pattern: str) -> str:
    """Pick an index's EXACT string out of what the field actually contains.

    The name is matched literally and the spelling is unforgiving: on a live
    scanner `"NASDAQ 100"` returns the members while `"Nasdaq 100"`,
    `"Nasdaq-100"` and `"NDX"` each return zero rows and no error. Three of
    four reasonable spellings silently produce an empty list, which is the
    hardest kind of wrong to notice — so the name is re-derived here from a
    live listing every time, never typed from intuition.
    """
    matches = [name for name in available if re.fullmatch(pattern, name, re.IGNORECASE)]
    if not matches:
        sample = ", ".join(sorted(n for n, _ in available.most_common(25)))
        raise GateFailed(
            f"no index name matched /{pattern}/ in the live listing. "
            f"The field's most common values right now are: {sample}"
        )
    best = max(matches, key=lambda n: available[n])
    print(f"  /{pattern}/ resolved to the literal {best!r} ({available[best]} members)")
    return best


def from_scanner(memberships: dict[str, list[str]], index_name: str) -> list[str]:
    return sorted(t for t, idx in memberships.items() if index_name in idx)


# ---------------------------------- Source B: the encyclopedia constituents --


def from_wikipedia(article: str) -> list[str]:
    """Pull a constituents table out of one article, selected BY its columns.

    A recipe written against one index does not transfer to the other, and
    which article holds which table is not stable — so each index resolves its
    own article, and a missing table fails loudly with the article's name
    rather than quietly producing an empty list.
    """
    resp = requests.get(WIKI + article, headers=HEADERS, timeout=60)
    resp.raise_for_status()
    tables = pd.read_html(io.StringIO(resp.text))

    for table in tables:
        columns = {str(c).strip().lower() for c in table.columns}
        hit = columns & SYMBOL_COLUMNS
        if not hit:
            continue
        column = next(c for c in table.columns if str(c).strip().lower() in hit)
        symbols = (
            table[column]
            .astype(str)
            .str.strip()
            .str.upper()
            .str.replace(".", "-", regex=False)  # BRK.B is BRK-B to the feeds
        )
        found = sorted({s for s in symbols if TICKER_RE.match(s)})
        if len(found) > 20:
            print(f"  {article}: {len(found)} symbols from the {column!r} column")
            return found

    raise GateFailed(
        f"no usable constituents table on the {article!r} article - it has "
        f"{len(tables)} tables, none with a symbol column. The table has probably "
        f"moved to a separate 'list of' article; find it and pass that name instead."
    )


# ---------------------------------------------------------- the seed files --


def existing_count(path: Path) -> int | None:
    """How many symbols the file already in the repo holds, if there is one."""
    if not path.exists():
        return None
    return sum(
        1 for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    )


def gate(
    label: str,
    symbols: list[str],
    listed: set[str],
    path: Path,
    nominal: int | None = None,
    second_opinion: list[str] | None = None,
) -> None:
    """Every check, before anything is written. Any failure keeps the old file."""
    if not symbols:
        raise GateFailed(f"{label}: the source produced no symbols at all")

    duplicates = [s for s, n in Counter(symbols).items() if n > 1]
    if duplicates:
        raise GateFailed(f"{label}: duplicate symbols: {', '.join(duplicates[:10])}")

    malformed = [s for s in symbols if not TICKER_RE.match(s)]
    if malformed:
        raise GateFailed(
            f"{label}: {len(malformed)} entries do not look like tickers "
            f"({', '.join(malformed[:10])}) - a header or footnote row was probably parsed"
        )

    unlisted = [s for s in symbols if s not in listed and s.replace("-", ".") not in listed]
    if len(unlisted) > len(symbols) * DISAGREEMENT_TOLERANCE:
        raise GateFailed(
            f"{label}: {len(unlisted)} of {len(symbols)} symbols are not in the "
            f"exchange's listed-symbol directory ({', '.join(unlisted[:10])}) - "
            f"the source has probably changed shape"
        )
    if unlisted:
        print(f"  note: {len(unlisted)} not in the directory: {', '.join(unlisted[:10])}")

    if nominal is not None:
        low = nominal * (1 - NOMINAL_TOLERANCE)
        high = nominal * (1 + NOMINAL_TOLERANCE)
        if not low <= len(symbols) <= high:
            raise GateFailed(
                f"{label}: {len(symbols)} symbols is outside {low:.0f}-{high:.0f}, "
                f"the band around this index's nominal size of {nominal}"
            )

    previous = existing_count(path)
    if previous:
        drift = abs(len(symbols) - previous) / previous
        if drift > DRIFT_TOLERANCE:
            raise GateFailed(
                f"{label}: {len(symbols)} symbols against {previous} in the committed "
                f"file - a {drift:.0%} move. A couple of names is a rebalance; this is "
                f"a source that changed shape"
            )
        print(f"  drift against the committed file: {drift:.1%} ({previous} -> {len(symbols)})")

    if second_opinion is not None:
        a, b = set(symbols), set(second_opinion)
        difference = len(a ^ b)
        share = difference / max(len(a | b), 1)
        if share > DISAGREEMENT_TOLERANCE:
            raise GateFailed(
                f"{label}: the two sources disagree on {difference} symbols "
                f"({share:.0%}). One of them changed shape; stopping rather than "
                f"committing the mess. Only in the first: "
                f"{', '.join(sorted(a - b)[:10])}. Only in the second: "
                f"{', '.join(sorted(b - a)[:10])}."
            )
        if difference:
            print(
                f"  the two sources differ on {difference} symbols ({share:.1%}) - "
                f"ordinary timing around a rebalance"
            )
        else:
            print("  both sources agree exactly")

    print(f"  {label}: all checks passed ({len(symbols)} symbols)")


def write_seed(path: Path, symbols: list[str], provenance: list[str]) -> None:
    """Write the file, with where it came from and when, in a header.

    A committed list with no provenance is indistinguishable from a list
    somebody typed, which puts you back at the problem this script exists for.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"# {line}" for line in provenance]
    lines.append(f"# Fetched {TODAY} by scripts/fetch_seed_universes.py")
    lines.append(f"# {len(symbols)} symbols")
    lines.append("#")
    lines.append(
        "# A watchlist named after an index, sourced as stated above on that date. "
        "NOT an official index product; index names are their providers' trademarks."
    )
    lines.extend(symbols)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"  written: {path} ({len(symbols)} symbols)\n")


def default_watchlist(listed: set[str]) -> list[str]:
    """The most liquid US common stocks, by average dollar volume.

    Reproducible, which "some large caps" is not. Ranked by the scan engine's
    own liquidity field so the list means the same thing the app means.
    """
    _, frame = (
        Query()
        .select("name", "AvgValue.Traded_90d")
        .set_markets("america")
        .where(*_instrument_conditions())
        .order_by("AvgValue.Traded_90d", ascending=False)
        .limit(DEFAULT_SIZE * 2)
        .get_scanner_data()
    )
    symbols: list[str] = []
    for record in frame.to_dict(orient="records"):
        ticker = str(record.get("name") or "").strip().upper()
        if ticker and TICKER_RE.match(ticker) and ticker in listed:
            symbols.append(ticker)
        if len(symbols) >= DEFAULT_SIZE:
            break
    return symbols


def main() -> int:
    print(f"Fetching seed universes into {SEED_UNIVERSE_DIR}\n")
    failures: list[str] = []

    print("Source C - the exchange's listed-symbol directory")
    listed = listed_symbols()
    print()

    print("Source A - the scanner's index-membership field")
    memberships, index_names = _index_membership()
    print()

    jobs = [
        (
            "S&P 500",
            r"S&P\s*500",
            "List_of_S%26P_500_companies",
            500,
            "sp500.txt",
        ),
        (
            "Nasdaq-100",
            r"NASDAQ[\s\-]*100",
            # NOT the "Nasdaq-100" article: its constituents table lives on a
            # separate "list of" page, and the main article parses fine while
            # yielding nothing useful. Found by following the navigation box on
            # the main article, 2026-08-23.
            "List_of_NASDAQ-100_companies",
            100,
            "nasdaq100.txt",
        ),
    ]

    for label, pattern, article, nominal, filename in jobs:
        print(f"{label}")
        path = SEED_UNIVERSE_DIR / filename
        try:
            literal = resolve_index_name(index_names, pattern)
            scanner_list = from_scanner(memberships, literal)
            print(f"  scanner: {len(scanner_list)} symbols")
            wiki_list = from_wikipedia(article)
            gate(label, scanner_list, listed, path, nominal, second_opinion=wiki_list)
            write_seed(
                path,
                scanner_list,
                [
                    f"{label} constituents.",
                    f"Source A: the scan library's index-membership field, literal {literal!r}.",
                    f"Source B (cross-check): https://en.wikipedia.org/wiki/{article} "
                    f"({len(wiki_list)} symbols).",
                    "Validated against the exchange's listed-symbol directory.",
                ],
            )
        except (GateFailed, Exception) as exc:  # noqa: B014 - report every kind the same way
            print(f"  FAILED: {type(exc).__name__}: {exc}")
            print(f"  the committed {filename} is unchanged.\n")
            failures.append(label)

    print("Default")
    path = SEED_UNIVERSE_DIR / "default.txt"
    try:
        symbols = default_watchlist(listed)
        print(f"  scanner: {len(symbols)} symbols by 90-day average dollar volume")
        gate("Default", symbols, listed, path)
        write_seed(
            path,
            symbols,
            [
                f"The {DEFAULT_SIZE} most liquid US common stocks on AMEX/NASDAQ/NYSE,",
                "ranked by the scan library's 90-day average dollar-volume field.",
                "Validated against the exchange's listed-symbol directory.",
            ],
        )
    except Exception as exc:  # noqa: BLE001
        print(f"  FAILED: {type(exc).__name__}: {exc}")
        print("  the committed default.txt is unchanged.\n")
        failures.append("Default")

    if failures:
        print(f"FINISHED WITH FAILURES: {', '.join(failures)}")
        print("Every failed list kept the file already in the repo, which was validated")
        print("when it was written. Nothing was overwritten with a suspect list.")
        return 1
    print("All three seed universes fetched, validated and written.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
