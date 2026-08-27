# The library survey — do this before writing a scan

A screener is one of the most re-implemented programs in this space, which
means somebody has probably already published the part you were about to
write. **Survey first.** The survey is a bounded step with a written verdict,
not open-ended research: at most four candidates, one live probe each, one
decision, one file.

The reason is not laziness. A library that queries a market-wide scanner
returns every symbol's numbers in ONE request; downloading a few hundred
symbols' price history to compute those same numbers locally is hundreds of
requests, minutes of runtime, a rate-limit surface, and a pile of arithmetic
that has to be right. If a library already covers the fields the build needs,
the scan stops being a data pipeline and becomes a query.

## What the build is shopping for

Write the shopping list BEFORE looking at anything, so a library gets judged
against the build instead of the build drifting toward whatever the first
library happened to offer:

- screens **US equities across the whole market**, not one symbol at a time;
- exposes **volume relative to a symbol's own average**, **price against a
  long moving average**, and a **momentum oscillator** as queryable fields —
  the three the build ships with;
- returns the **values, not just the matches** — the dashboard and the email
  both show the reading beside the threshold, so a library that answers only
  "these 12 tickers passed" cannot feed them;
- lets a caller **discover which fields exist**, because the app's filter
  inputs are generated from that list rather than hard-coded;
- installs with **pip, no account, no key** on the current stable Python.

## The candidates worth a look

Names and shapes as of writing — **verify every one live before quoting it on
camera**, because a package's field list is exactly the thing that moves.

| Candidate | Shape | Fits? |
|---|---|---|
| `tradingview-screener` | Builds a query against TradingView's public scanner; one request returns a DataFrame of matching rows with the requested columns. Thousands of pre-computed fields, including relative volume, moving averages at standard lengths, oscillators, market cap, sector, exchange. | Strong fit — market-wide, values returned, fields discoverable. Unofficial endpoint (see the risks below). |
| `finvizfinance` | Wraps a well-known web screener's filter menus. | Partial — filters are menu presets (banded choices) rather than free numeric thresholds, and it reads rendered pages. |
| `yahooquery` | The data portal's own screener endpoints: a set of predefined screens plus limited custom criteria. | Partial — small field set, predefined screens dominate. |
| `openbb` | A platform that aggregates several providers behind one interface. | Heavy — a large dependency tree and its own config layer for one feature of this build. |
| bar downloader + indicator library | Not a screener. Fetches history per symbol; the indicators and the ranking are yours to compute. | This is the **local engine** — the fallback, not the default. |

Add a candidate if you find one; the table is a starting point, not a closed
set. What disqualifies one is failing the shopping list, never its popularity.

## Probing a candidate — five minutes, not an afternoon

For each candidate that survives the table, do exactly this and stop:

1. Install it and **record the exact version**.
2. Run **one real query** — a handful of large-cap symbols, three or four
   columns. If it needs an account or a key, it fails the list; stop here.
3. **Print the column names it returned**, and print the library's own field
   catalog if it publishes one. This is the step people skip, and it is the
   whole point: the build's filter inputs are generated from that catalog, so
   a field that is not in it does not exist for this app.
4. Confirm **by name** that the three fields the build ships with are present.
   A field that "should be there somewhere" is not a finding.
5. Time it. A market-wide scan that takes minutes is not the win it looked
   like.

## Writing the verdict down

The survey's output is a file in the repo — `docs/screener_libraries.md` —
because six months later "why this library" is the first question, and
because the app's own Filters page is derived from the answer:

- the shopping list, verbatim;
- the candidates, what was probed, the version probed, and what each one
  answered;
- **the pick and the one sentence that decided it**;
- **what would make us switch** — the concrete failure that sends the build to
  the next candidate or to the local engine.

That last row matters more than it looks. It is what turns "the library broke"
into a decision that was already made.

## The risks that come with a library, and the answer to them

A public scanner endpoint is a **dependency on somebody else's service that
never promised you anything**. It can rename a column, throttle you, or stop
answering, and none of that is a bug in your code.

That is precisely why this build keeps a **second engine** that computes the
same three readings from downloaded price history. Not as a hedge bolted on
afterwards — as the honest acknowledgement that the fast path is borrowed. The
two engines produce the same run record, so the app, the email and the
dashboard cannot tell which one ran except by the engine name stamped on the
run.

Three habits keep the borrowed path from biting:

- **Pin the version.** A field catalog that changes under you is the failure
  mode; a pin turns it into a deliberate upgrade.
- **One module knows the library.** Everything else in the app speaks the
  app's own vocabulary. Swapping to the next candidate is then one file, which
  is the only reason the survey's "what would make us switch" row is
  actionable.
- **A field the library stopped returning is a failed run, not a blank
  column.** Silently ranking on a column full of nothing produces a shortlist
  that looks perfectly normal and is meaningless — the worst outcome this
  build can have.

# END
