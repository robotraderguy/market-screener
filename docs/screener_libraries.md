# The screener library survey

Run before any scan code was written, per
`.claude/skills/skill-screener/references/library_survey.md`. Bounded: four
candidates, a live probe each, one decision.

**Probed on 2026-08-23, Python 3.13.15, Windows.** Every version below is the
version actually installed and queried on that date, not a version read off a
web page.

---

## The shopping list

Written before anything was installed, so libraries got judged against this
build rather than the build drifting toward the first library that turned up:

- screens **US equities across the whole market**, not one symbol at a time;
- exposes **volume relative to a symbol's own average**, **price against a
  long moving average**, and a **momentum oscillator** as queryable fields —
  the three rules this build ships with;
- returns the **values, not just the matches** — the dashboard and the email
  both show each reading beside the threshold it was measured against, so a
  library that answers only "these 12 tickers passed" cannot feed them;
- lets a caller **discover which fields exist**, because the app's filter
  inputs are generated from that list rather than hard-coded;
- installs with **pip, no account, no key**, on the current stable Python.

---

## The candidates

### `tradingview-screener` 3.2.1 — **PICKED**

Builds a query against TradingView's public scanner endpoint. One request
returns a DataFrame of matching rows with whatever columns were selected.

What the live probe answered:

- **Market-wide in one request.** A `set_markets('america')` query reported
  **7,797 total rows** and returned all of them, with the requested columns,
  in **1.7 s**. A five-column, five-row query took 5.1 s cold.
- **All three build fields exist, confirmed by name**, not by hopeful
  inference:

  | Build rule | Field name | Catalog type |
  |---|---|---|
  | relative volume | `relative_volume_10d_calc` | `number` |
  | 200-day simple moving average | `SMA200` | `number` |
  | 14-period RSI | `RSI` | `number` |

  A probe row: `NVDA close 214.72, relvol 0.996, SMA200 195.29, RSI 51.01`.
  Values, not just matches.
- **The field catalog is discoverable** — `GET
  https://scanner.tradingview.com/america/metainfo` returns **3,771 fields**,
  each with a name and a type, and enumerated allowed values for the
  categorical ones. Types seen: `number` (2,994), `fundamental_price` (293),
  `percent` (199), `price` (108), `text` (64), `time` (57), `num_slice` (29),
  `map` (13), `bool` (8), `interface` (4), `set` (1), `time-yyyymmdd` (1).
  The app's Filters page is generated from this.

  The library itself publishes **no** catalog — `Column` accepts any string —
  so the metainfo request is where the vocabulary comes from. That request
  lives in the same one module that knows the library.
- **pip, no account, no key.**

**The one sentence that decided it:** it is the only candidate that answers
the whole market in one request *and* hands back the actual readings for all
three rules, which is exactly the difference between this scan being a query
and being a data pipeline.

### `finvizfinance` 1.3.0 — runner-up, rejected on banded filters

Wraps a well-known web screener's filter menus. Probed live:

- A 20-row query returned in **0.5 s**. Columns:
  `Ticker, Company, Sector, Industry, Country, Market Cap, P/E, Price,
  Change %, Volume`.
- **The filters are menu presets, not numbers.** Setting relative volume to
  the literal `1.5` raises `ValueError: Invalid filter option '1.5'`; the only
  accepted values are bands — `Over 1.5`, `Over 2`, `Under 1`, and so on.
  RSI is worse: there is no "between 50 and 70", only labels like
  `Not Overbought (<60)` and `Not Oversold (>50)`.
- The overview view **does not return** relative volume, SMA200 or RSI as
  values at all — so the evidence rows under each shortlist entry would have
  nothing to show.

Fails two shopping-list items: free numeric thresholds, and values returned.

### `yahooquery` 2.4.1 — rejected on predefined screens and a missing oscillator

The data portal's own screener endpoints. Probed live:

- **383 predefined screens** (`day_gainers`, `aggressive_small_caps`, ...). The
  screen is chosen, not composed — there is no way to express this build's
  three thresholds.
- Quote rows do carry `twoHundredDayAverage` and `averageDailyVolume10Day`, so
  two of the three readings are derivable — but **there is no RSI or any other
  momentum oscillator** anywhere in the returned fields.

Fails: market-wide custom criteria, and one of the three required fields.

### `openbb` — rejected at the table, not probed

A platform aggregating several providers behind one interface. Rejected on
weight: a large dependency tree and its own configuration layer, adopted for
one feature of this build. Stated plainly because it was **not** live-probed —
if the pick ever fails, this is the candidate to probe rather than the one
already ruled out on evidence.

### bar downloader + own arithmetic — this is the **local engine**, not a candidate

`yfinance` 1.6.0. Not a screener: it fetches history per symbol and the
indicators and ranking are ours to compute. Probed live — three symbols, two
years daily, **501 bars each in 6.1 s**, which is comfortably more than the
200-day average needs for runway.

This is the build's fallback engine, not a rejected candidate. It exists
because the pick is a dependency on somebody else's service that never
promised us anything.

---

## The pick

**`tradingview-screener==3.2.1`**, driving the `library` engine, which is the
default.

Pinned in `requirements.txt`. Exactly one module —
`app/engines/library_engine.py` — knows the library's vocabulary; everything
else in the app speaks the app's own. That is what makes the switch below one
file's work rather than a rewrite.

---

## What would make us switch

Concrete failures, each with the move already decided, so "the library broke"
is a decision that was already made rather than a morning of investigation:

| The failure | The move |
|---|---|
| The metainfo request stops answering, or a field the active rules name disappears from the catalog | Run fails and says so (never a blank column). Set `SCAN_ENGINE=local` and the same three rules run off downloaded bars. |
| The scanner endpoint starts throttling, requiring a key, or returning 4xx/5xx for ordinary queries | `SCAN_ENGINE=local` immediately; then probe `openbb`, the one candidate not yet live-probed. |
| `relative_volume_10d_calc`, `SMA200` or `RSI` is renamed | One mapping table in `library_engine.py`. If the reading is gone rather than renamed, `SCAN_ENGINE=local`. |
| We need free numeric thresholds on fundamentals the scanner does not carry | Probe `openbb`. `finvizfinance` and `yahooquery` are already ruled out on evidence above and should not be re-litigated. |
| The local engine is needed permanently | It is already built and tested against the same rigged universe as the library engine. The only visible change is that `Market` stops being offered, because a per-symbol downloader cannot be asked for "every US stock". |

---

## One finding worth keeping

The `indexes` field is list-valued and **its index names are matched
literally**. Printed from a live market-wide query, the exact strings are
`"S&P 500"` (498 symbols) and `"NASDAQ 100"` (98 symbols) — note the
capitalised NASDAQ. `"Nasdaq 100"`, `"Nasdaq-100"` and `"NDX"` return zero
rows and no error, which is the hardest kind of wrong to notice.

`scripts/fetch_seed_universes.py` re-derives these strings from a live
listing rather than trusting the two written here.
