# Where the seed universes come from

The build ships three committed symbol lists — Default, S&P 500, Nasdaq-100.
This file is about where those lists are OBTAINED, which is a separate question
from how the app uses them. The app never fetches constituents at scan time;
that rule stands. But the committed file has to be produced once, correctly,
and by something other than guesswork.

**How to read the concrete details below.** The rules and the failure modes in
this file are durable. The specific readings — how many symbols an index
returns, how many rows a directory has, which article a table sits on — are
observations from one afternoon, kept only because a concrete example teaches
faster than an abstraction. **None of them is a target to match, and no check
in the build may compare against a number written here.** Where a count is
needed, the script derives it (from the index's nominal size, or from the file
it is about to replace); where a literal string is needed, the script confirms
it against a live listing first. If a reading below turns out to be stale, the
file is doing its job — the lesson beside it is the part that was meant to
last.

## The rule that matters most

**Never write an index's membership from memory.** Asked for the S&P 500, a
language model will produce five hundred plausible tickers, and the list will
be quietly wrong — companies that left the index years ago, companies that were
never in it, tickers that changed. Nothing about the output looks wrong. It is
the exact failure this build names everywhere else: the wrong-but-plausible
answer that nobody catches because it renders beautifully.

The list is FETCHED from a named source by a script, validated, and written to
a file with its source and date stamped in a header. If that has not happened,
the build does not have an S&P 500 list — it has five hundred guesses.

## Do this with a build-time script, not at runtime

`scripts/fetch_seed_universes.py` — run by hand, not by the app, not by the
schedule. It fetches, validates, and writes the seed files. Its output is
committed; the script is committed beside it so the next refresh is one
command instead of an investigation.

Each seed file starts with a comment carrying **the source URL and the date it
was fetched**. A committed list with no provenance is indistinguishable from a
list somebody typed, which puts you back at the problem above.

Refresh it when you feel like it. Index membership changes a few times a
quarter, and a screener whose universe is three months stale is still a working
screener — that is the whole reason this is committed rather than fetched at
6 a.m.

## Source A: the screener library already installed (library engine)

If the survey picked a market-wide scanner, **it very likely already knows
index membership** and no second source is needed. A scanner that returns a
field listing each symbol's index memberships gives both lists from one
request, from the same vendor the app already trusts, with no new dependency
at all.

The shape that works: **request the membership column across the whole market
in ONE query with a high limit, then filter locally.** The whole US listing set
is tens of thousands of rows and comes back in seconds — cheap enough that
paging or caching it would be premature. Do not expect a server-side
"contains" operator to
exist for a list-valued field — probe it, and when the endpoint rejects it,
filter the returned column in your own code rather than fighting it.

**The index's name is a literal string and its spelling is unforgiving.**
Observed on a live scanner: `"NASDAQ 100"` returned the members;
`"Nasdaq 100"`, `"Nasdaq-100"` and `"NDX"` each return **zero rows and no
error**. Three of four reasonable spellings silently produce an empty list.
So: print the distinct index names the field actually contains, pick yours out
of that printout, and hard-code the exact string with a comment saying it came
from a live listing. Never type the name from intuition.

## Source B: the public encyclopedia article (either engine, and the check)

The constituents tables are readable with an HTTP GET and a table parser —
**no browser, no chromedriver, no Selenium.** These are static server-rendered
tables; the browser-automation cost you were worried about does not apply.
Send a normal User-Agent header and parse the returned HTML.

Two traps, and the second is the one that would bite on camera:

- **A recipe written against one index does not transfer to the other, and
  which article holds which table is not stable.** At the time of writing the
  S&P 500 article carried its constituents table directly while the
  Nasdaq-100 article did not — its table lived on a separate "list of"
  article, and the main page parsed fine while yielding nothing useful.
  Whether that is still true is exactly the thing to check rather than assume.
  The durable rule is the behaviour it demands: resolve each index's article
  independently, and **fail loudly with the article name when no usable table
  is found**, so a page that moved reports itself instead of producing an
  empty list.
- **The column is not named the same thing.** One table calls it `Symbol`, the
  other calls it `Ticker`. Match a small set of acceptable column names rather
  than one, and fail loudly when none of them is present.

Do not hunt for the table by position — index 0, index 5 and so on. Article
layouts change and a positional pick silently grabs a navigation box. Select
the table **by its columns**.

## Source C: the official listed-symbol directory (validation, and Default)

The exchange publishes plain pipe-delimited text files listing every US-listed
security — a few thousand rows in each of the two files, one request each, no
key, no scraping, no parser beyond splitting on a pipe.

They do **not** carry index membership, so they cannot produce the S&P or
Nasdaq lists. What they are good for is the other two jobs:

- **Validating** that every symbol a constituents source handed you is a real,
  currently-listed US security. A ticker that is not in the directory is the
  tell that the table changed shape or a footnote got parsed as a row.
- **Building the Default list** — a few hundred liquid US stocks. Take the
  listed universe, rank it by a liquidity measure from the scan engine, and
  keep the top few hundred. That is reproducible, unlike a hand-picked list,
  and it is a better answer than "some large caps".

## The validation gate — run it before writing any file

A fetched list that is wrong is worse than no list, because it looks finished.
The script writes nothing until all of these pass:

- **The count is near the index's nominal size, and the check must not demand
  it exactly.** An index named for five hundred companies routinely carries a
  few more tickers than that, because several companies have more than one
  share class in it. Derive the band from the nominal size — the nominal
  number, plus a small percentage either side — rather than writing two
  magic numbers into the script. A check demanding exactly the round number
  fails on perfectly correct data.
- **The count has not moved much since the last fetch.** This is the check
  that ages best, because it compares the new list against the file already in
  the repo rather than against anything written down: a couple of names in or
  out is an ordinary rebalance, a swing of more than a few percent means a
  source changed shape. It needs no maintenance and it gets more useful with
  every refresh.
- **Every symbol looks like a ticker** (short, uppercase letters with at most a
  separator) and, better, **appears in the listed-symbol directory**.
- **No duplicates, and no obvious header or footnote text** that got parsed as
  a row.
- **Two sources agree.** This is the strongest check available and it costs one
  extra request: fetch each index from BOTH the scanner field and the
  encyclopedia table and compare **to each other**, never to a count recorded
  here. A handful of differences is normal timing around a rebalance and is
  worth printing; a wide disagreement means one source's page or field changed
  and the run should stop rather than commit the mess.
- **Failing the gate means the previous committed file stays.** Never overwrite
  a good list with a suspect one — the fallback is the file already in the
  repo, which was validated when it was written.

## The naming and licensing note

The index names are trademarks of their index providers, and the membership
data is a licensed product for commercial redistribution. For a free
educational build, taking membership from the public encyclopedia article
(which carries a share-alike license) is the honest path, and the seed file's
header should name where it came from.

What this build must not do is present its committed list as an official index
product. It is a watchlist named after an index, sourced from a public article
on a stated date — say that in the file header and on the Universe page, and
the question never comes up.

# END
