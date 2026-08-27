---
name: skill-screener
description: Build this project's screener — the FastAPI app and the scan itself. Surveys the published Python screening libraries FIRST and screens through one where it fits, falling back to computing the readings from downloaded price history; filters are rules over whatever fields the chosen source actually supports, ranked into a shortlist, every run recorded so it can be inspected later. Holds the complete build brief so it can be invoked bare. Use when building or updating the scan engine, the filters, the universe, or the run store.
---

# Screener

> **Personal skill** — written for this project. Its requirements are part of
> the build, and folding lessons back into it is encouraged.

Builds the heart of the project: the scan that reads the market once a
morning, ranks what it finds, and records the result. Everything else in this
build — the email, the dashboard, the schedule — is a way of looking at what
this piece produced.

## Local adaptations (this project)

### Bare invocation

**With no arguments, `/skill-screener` builds or updates the screener to the
spec below — it does not ask for a brief, and does not stop at a proposal.**
If the code exists already, update it in place to satisfy every rule as this
skill currently reads; never duplicate a module. Treat this section as the
complete specification — the user will type only the slash command.

### Step one: survey the published libraries. Do not start by writing a scan.

**Read `references/library_survey.md` and run its survey before writing any
scan code.** Screening the US market is a solved problem with several
published Python packages behind it, and one that queries a market-wide
scanner answers in a single request what downloading a few hundred symbols'
history answers in a few hundred. Writing the download loop first is choosing
the slow path without having looked at the fast one.

The survey is bounded — at most four candidates, one live probe each, one
decision — and it ends by writing `docs/screener_libraries.md`: the shopping
list, what each candidate answered, the pick, and **what would make us
switch**. That file is part of the build, not a note.

Its verdict decides which of the two engines below gets built. Build the one
the survey picked; the other is specified here so the switch is a known move
rather than a redesign.

### Stack

- **FastAPI** (with Jinja templates for anything rendered — the dashboard
  skill owns the pages themselves). Current stable Python.
- The framework's **auto-generated `/docs` page must work** — every endpoint
  typed and described, because that page is shown on camera as the proof the
  API is real. An endpoint that renders wrong there is a defect.
- **Run store: SQLite, one local file.** No database server — nothing to
  install, nothing to host, and the deploy step can mount it as a volume. All
  reads and writes go through one small module; nothing else in the app opens
  the file directly. **It also holds the editable settings** — the universe,
  the filter rules, the shortlist size, the delivery address — seeded once
  from `.env` defaults on first run, edited through the dashboard's pages
  afterwards. Secrets (the mail credentials) and the schedule stay in the
  environment only.

### Two engines, one interface

The app has a setting, `SCAN_ENGINE`, with two values. Whichever runs, it
returns the same shape and stamps its name on the run, so nothing downstream
can tell them apart except by reading that stamp.

- **`library` (the default).** The scan is a QUERY. One module wraps the
  library the survey picked; nothing else in the app imports it. The module
  exposes two things: the **field catalog** (every field the library supports,
  with its label, type, and units) and **run a query** (a list of filter rules
  in, matching rows with their values out).
- **`local` (the fallback).** The scan is a PIPELINE. One module wraps a free
  bar-data library, fetches enough history per symbol, and computes the
  readings itself. Its field catalog is the small fixed set it knows how to
  compute — which is why the filter inputs are generated from the catalog
  rather than hard-coded: the same pages work, with fewer fields offered.

The local engine is the honest half of depending on somebody else's scanner.
It exists because a public endpoint never promised us anything, and because a
build that cannot answer "what if that service stops" on camera has not
thought about it.

### The universe — a restriction, not a download list

- **Multiple named universes, exactly one ACTIVE.** The scan reads the active
  one and records its name on the run.
- **Under the `library` engine the seeded active universe is `Market`** — no
  symbol restriction at all, because the whole point of a market-wide scanner
  is that it does not need a list. Three symbol lists ship beside it as plain
  files committed to the repo — **Default** (a few hundred liquid US stocks),
  **S&P 500** and **Nasdaq-100** — and selecting one narrows the query to
  those symbols. Committed, not fetched: the starting lists must be
  reproducible and must not depend on scraping someone's constituents page at
  6 a.m.
- **Those committed files are FETCHED ONCE by a build-time script, never
  written from memory — read `references/seed_universes.md` before creating
  any of them.** Asked for the S&P 500, a model will produce five hundred
  plausible tickers that are quietly wrong, and nothing about the output looks
  wrong. That file names the free sources (the scan library's own index-
  membership field; the public constituents articles; the exchange's listed-
  symbol directory), the gotchas in each, and the validation gate
  that must pass before a file is written. **No browser automation is
  involved** — every source is a plain HTTP request.
- **Under the `local` engine `Market` is not offered** and **Default** is
  active, because that engine downloads per symbol and "every US stock" is not
  a thing it can be asked to do. The Universe page says so plainly rather than
  showing an option that would hang.
- After seeding, **the universes live in the run store and the dashboard's
  Universe page manages them** — switch the active one, create/rename/delete
  lists, add/remove/bulk-paste symbols. The scan reads the stored lists, never
  the seed files, so an edit survives and the seeds are only ever a first-run
  default.
- A symbol that fails to load data is **skipped and counted**, never silently
  dropped — the run records how many of the universe it actually scanned, and
  marks the skipped symbols so the Universe page can show them. Under the
  `library` engine a restricted universe records which of its symbols the
  scanner returned nothing for; under `Market` the scanned count is simply
  what the query matched against.
- The shortlist size (default 10) is an editable setting like the rest.

### The filters — rules over the supported fields

**A filter is a rule: a field, a comparison, and one or two values.** The
fields on offer are exactly the ones the chosen engine's catalog reports —
they are not invented here and not hard-coded anywhere. A field the source
does not support is a field this app does not have, and the pages simply do
not offer it.

**Three rules ship as the seeded default set**, so a first run is a working
screener rather than an empty form. Each maps to a catalog field; if the
engine's catalog names it differently, the mapping is the wrapper module's
job, not the rest of the app's:

1. **Volume against the symbol's own average** — relative volume ≥ 1.5.
   Unusual interest, by the stock's own standard, not an absolute share count.
2. **Price above a long moving average** — last price above the 200-day simple
   moving average. The scan looks for strength, and this is the plainest
   definition of it.
3. **Momentum, not stretched** — 14-period RSI between 50 and 70.

The rule SET is editable — add a rule from the catalog, remove one, change a
threshold — and the seeded three can be restored in one click. Every rule is
validated against its catalog entry on save: the field must exist, the
comparison must be one the field's type allows, and a two-valued comparison
must have its low edge below its high.

**Pass/fail plus a score.** A symbol must satisfy EVERY active rule to be a
candidate; candidates are then ranked by a composite of how far past each
threshold they sit, normalised per rule and summed — documented in one place
in the code, and computed from the values the engine returned. The shortlist
is the top N by that score. No machine learning, no external signal, no
forecasting — the method is arithmetic on the data, on purpose.

**The scan reads its settings ONCE at start** and records that snapshot on the
run: a mid-scan edit applies to the next run, and a run can always say exactly
which rules produced it.

### Every run is recorded

One scan = one run row, written to the store:

- when it ran and how long it took;
- **which engine ran**, and the pinned version of the library it used;
- universe name and size, symbols actually scanned, symbols skipped (and why,
  in aggregate);
- the shortlist: rank, ticker, score, and **every active rule's reading with
  the threshold it was measured against** — the evidence, captured at scan
  time, because tomorrow the data will say something else;
- the **settings snapshot** it ran with — which universe by name, its symbol
  count, the full rule set, shortlist size — so history reads true after the
  settings move;
- the outcome: complete, partial, or failed, with the reason.

The record is written **even when the scan fails or finds nothing** — a
morning with no row is indistinguishable from a morning where the schedule
never fired, and that distinction is the first thing anyone debugging this
will need.

### Endpoints

Small and typed, consumed by the dashboard and the schedule:

- trigger a scan (the schedule calls this; so does the on-camera live fire);
- fetch the latest run and its shortlist;
- fetch a past run by id/date;
- **fetch the field catalog** — what the active engine supports, which is what
  the Filters page builds its inputs from;
- **download a run's shortlist as CSV and as Excel** — same columns the
  dashboard shows plus the run stamp, filename carrying the scan date (the
  Excel writer is the standard Python spreadsheet library; keep both formats
  behind one shared row-builder so they can never disagree);
- a health endpoint that says the app is up, when the last run was, and which
  engine is active.

Triggering a scan while one is already running refuses politely rather than
running two.

### Honest failure — the wrong-but-plausible shortlist is the enemy

- If the data source is unreachable, the run records a failure. It does
  **not** produce a shortlist from whatever fraction happened to load first,
  and it does **not** quietly switch engines — a run says which engine it
  asked for and what that engine answered.
- **A field the source stopped returning is a failed run, not a blank
  column.** Ranking on a column full of nothing produces a shortlist that
  looks entirely normal and means nothing; that is the worst outcome this app
  can have, so the scan checks that every field its rules name came back
  populated before it ranks anything.
- If more than a small share of a restricted universe fails to load (threshold
  in the environment, default 10%), the run is marked **partial** and says so
  everywhere the run is shown — a top-10 of the stocks that happened to answer
  is not a top-10 of the market.
- Stale data is failed data: a symbol whose latest reading is older than the
  last trading day is counted as a skip, not scanned with old numbers.
- Log the WHY at every skip and every fallback — the vendor's actual error,
  the count, the branch taken. If diagnosing a bad morning requires guessing,
  the logging here failed.

### Scope limits — deliberate, not oversights

- No broker, no orders, no account credentials — this app only reads.
- No intraday re-scans and email-only delivery (the email skill owns
  delivery). Both are beyond the scope of this build, for the same reason: the
  reader acts on this once, in the morning.
- Rules combine with AND only — grouped rules with OR are beyond the scope of
  this build, because the evidence shown under each shortlist row is a flat
  list of readings and a nested condition has no honest way to render there.
- The shortlist is **candidates, never advice** — that word choice is a
  compliance rule, not a tone preference, and it applies to code comments and
  API descriptions too, because both end up on camera.

---

## Getting it right

- **The field catalog is the contract, and it moves.** Whichever engine runs,
  pin the library version in requirements and let exactly one module know the
  library's vocabulary. Then a renamed field is one file's problem, and
  swapping to the survey's runner-up is a real option rather than a rewrite.
- **Verify a field by NAME before building on it.** Print the catalog, find
  the field, then write the rule. A field that "should be in there somewhere"
  is how a build discovers on camera that it is not.
- **A string that names something — an index, a sector, an exchange — is
  matched literally and fails silently.** Observed on a live scanner:
  `"NASDAQ 100"` returned its members while `"Nasdaq 100"` and `"Nasdaq-100"`
  each returned zero rows and no error. Treat the spelling as something to
  re-derive, never to copy: print the distinct values a field
  actually contains, pick yours out of that printout, and comment where it
  came from. An empty result from a plausible spelling is the hardest kind of
  wrong to notice.
- **Be a polite client.** A market-wide query is one request and costs
  nothing; the local engine's few hundred symbols is a real load. Batch where
  the library supports it, back off on errors, and never hammer retries in a
  loop — a free feed that bans the IP is a build that dies on camera.
- **An indicator needs runway.** Under the local engine a 200-day average
  needs well over 200 bars; fetch enough history and treat a symbol with too
  little as a skip, not a zero.
- **Test the scan against a rigged universe first.** A tiny file of a dozen
  symbols with known behaviour proves the rules and the ranking before a full
  scan spends minutes proving nothing. Both engines must pass the same test.
- **The empty shortlist is a normal result.** Some mornings nothing satisfies
  every rule. Everything downstream (store, email, dashboard) must treat that
  as a valid, reportable outcome — it is the most likely state to be
  discovered broken at 6 a.m.

# END
