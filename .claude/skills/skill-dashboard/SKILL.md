---
name: skill-dashboard
description: Build this project's dashboard — the morning-scan view that shows today's shortlist with each stock's filter readings, the run history, the status page, and the look. Holds the app's UI brief so it can be invoked bare, and composes with a visual-design skill the user names alongside it for the aesthetic direction. Use when building or updating the app's pages.
---

# Dashboard

> **Personal skill** — written for this project. Its requirements are part of
> the build, and folding lessons back into it is encouraged.

Builds the project's server-rendered dashboard. Its centrepiece is one screen
that answers the only question this app exists to answer: **what did the
screener find this morning, and why?**

**This skill composes with a design skill.** It owns WHAT the dashboard contains
(pages, fields, behavior, resilience); a visual-design skill owns HOW it looks
(typography, layout, the signature element). The user names both in the same
instruction — e.g. `/skill-dashboard` alongside a design skill — and when they
do, this brief supplies the content while the design skill supplies the
aesthetic judgment. If only this one was named, build to this brief and say the
design skill exists; don't reach for it yourself. This skill never edits the
design skill; that skill stays exactly as downloaded.

## Local adaptations (this project)

### Bare invocation

**With no arguments, `/skill-dashboard` builds or updates this project's
dashboard to the spec below — it does not ask for a brief, and does not stop at
a proposal.**

- **If the pages do not exist yet** — build them from scratch, exactly as
  specified below.
- **If they already exist** — update them in place so they satisfy every rule as
  this skill currently reads. Edit what's there; never duplicate a page. Leave
  working behavior alone and change only what the current rules require. Report
  what changed and what was already correct.

Treat this section as the complete specification — the user will type only the
slash command and pass no requirements.

### Stack

**FastAPI with Jinja templates**, server-rendered, single user. No React, no
build step, no login. Data comes from two places only:

- The **run store** — the local database file where the screener records
  every run (when it ran, what it scanned, the shortlist, each stock's filter
  readings at the time) AND holds the app's editable settings.
- The **environment**, for the things the app must not let a browser change:
  the mail credentials and the schedule.

The pages never call the data source themselves. A page load reads what the
last run recorded; it does not trigger a scan, so opening the dashboard ten
times costs the data vendor nothing and can never produce a different answer
than the email did.

### Where configuration lives — the split is the design

- **Values the app OWNS are editable in the app**: the universe list, the
  filter rules, the shortlist size, the delivery address. They live in
  the run store, seeded once from `.env` defaults on first run, and the
  Universe, Filters and Settings pages edit them.
- **Values the app must NOT let a browser change stay in the environment**:
  the mail account and app password (secrets never pass through a web form or
  render on a page — shown only as set-or-not), and the schedule (it belongs
  to the host's cron, so the app can only report it).
- **Every settings change applies at the NEXT scan, and every form says so.**
  Nothing re-ranks retroactively; the page states plainly when the change
  will first matter.
- **Every run records a snapshot of the settings it ran with** — the universe
  name and count, the full rule set, the shortlist size, and which scan engine
  ran. History must read true even
  after the settings move; a run shown against today's thresholds instead of
  its own is quietly lying.

### Pages

Five: **Scan, History, Universe, Filters, Settings.** The front door lands on
**Scan**. The menu lists them and highlights the current page.

**Forms are server-rendered and honest.** Each edit is a plain POST; the page
answers with an alert saying in plain words what changed and when it takes
effect — a form that clears itself and says nothing looks exactly like
success. Every settings change is logged (what changed, old value, new
value), because "why did this morning's shortlist look different" must be
answerable from the record.

### The Scan page — the one that matters

This is the screen the whole video is about, and its shape is the point: **the
same shortlist the morning email carried, with the evidence under each row.**

- The **run stamp** first: when this scan ran, how many symbols it scanned,
  how many passed, and whether the email for it was sent. If the email failed,
  this line says so — the dashboard must never look calmer than the morning
  actually went.
- The **shortlist**, ranked, one row per stock: ticker, rank, and **one
  reading per active rule** — each shown as the value AND the threshold it
  beat, labelled with the rule's own plain-language name, so a reader learns
  WHY a row is there without opening anything. The columns come from the run's
  rule set, not from a fixed list: a run with five rules shows five readings,
  and a past run shows the rules IT ran with.
- **A row that barely passed and a row that crushed it should look different
  at a glance** — the readings carry the story, not just the membership.
- Say plainly when the shortlist is EMPTY: "the scan ran and nothing passed"
  is a normal morning and must read as one — dated, stamped, calm. An empty
  table with no explanation reads as broken.
- If the last run only partially completed — symbols skipped, data missing —
  the stamp says so and says how many. A shortlist from a half-scanned
  universe must never present itself as a full one.
- **Export buttons: CSV and Excel.** One click downloads this run's shortlist
  as a file — same columns the page shows (rank, ticker, score, each filter
  reading and its threshold) plus the run stamp fields, filename carrying the
  scan date. History offers the same two buttons on every past run. A partial
  or failed run exports with its status in the file — the spreadsheet must
  not look healthier than the page it came from.

### What the other pages show

- **History:** past runs, newest first — date, symbols scanned, shortlist
  size, email delivered or not. Each opens that day's scan in the same layout
  as the Scan page, **shown against the settings snapshot that run recorded**,
  not today's. This is the page that answers "did it really run every
  morning?" — which is the claim the whole build makes, so the evidence lives
  here.

- **Universe:** the watchlists — plural. The app holds **multiple named
  universes, exactly one ACTIVE at a time**; the active one is what the scan
  reads. This page lists them with their symbol counts, marks the active one,
  and switches the active universe in one click (with the standing "applies
  next scan" note). It ships **seeded with four**: **Market** — the whole
  screenable market, no symbol restriction, shown with no count because it has
  none — plus **Default** (the committed few-hundred liquid-stock list),
  **S&P 500**, and **Nasdaq-100**, each from its own committed seed file, so a
  viewer gets real choices on first run without the app fetching anything.
  **Each seeded list shows its provenance** — where it was sourced from and
  the date it was fetched, read from the seed file's own header. A watchlist
  named after an index is a watchlist named after an index, not an official
  index product, and one dated line on the page is what keeps that honest.
  **Market is offered only when the active scan engine can screen the whole
  market**; when the engine works symbol by symbol the page shows Market
  greyed out with one line saying why, rather than offering a choice that
  would hang. Universes can be created
  (named, starting empty or from a paste), renamed, and deleted — except the
  active one, which must be switched away from first, and the last one, which
  cannot be deleted at all.

  Within the selected universe, editing is as before: add a symbol, remove
  one, and a bulk-paste box that accepts a list (whitespace or comma
  separated). Symbols are uppercased and validated on entry; duplicates are
  dropped AND reported ("3 were already in the list"), never silently.
  Removing is one click per row plus a confirmation. Two guards: the page
  refuses to leave the ACTIVE universe empty (a screener with nothing to
  scan is a misconfiguration, not a choice — Market is exempt, because it
  restricts nothing by design and is not a symbol list to edit), and a symbol
  the last run had
  to skip is marked with why — this is where somebody prunes dead tickers.
  Every run already records its settings snapshot; that snapshot names
  **which universe** ran, and Scan/History display it.

- **Filters:** the active rules, each as a card, plus a control to add
  another. A rule is a **field, a comparison, and one or two values**, and
  **the fields on offer are read from the scan engine's own catalog** — the
  app asks the engine what it supports and builds the inputs from the answer.
  Nothing on this page is a hard-coded list of filters; a field the engine
  does not support simply is not in the dropdown.

  Each card shows a plain-language sentence saying what the rule measures, the
  current value, the seeded default beside it, and the inputs to change it —
  with the field's own units and type driving the input (a number gets a
  number box, a banded field gets its choices, a two-edged comparison gets two
  boxes). The shortlist size sits on this page too.

  **The field catalog is grouped and searchable**, because a market-wide
  scanner supports far more fields than fit a page — group by the catalog's
  own categories and let someone type to find one, rather than printing
  hundreds of options in a flat list.

  Validated on save against the catalog entry, not against a guess: the field
  must exist, the comparison must be one that field's type allows, a
  two-edged comparison's low edge must sit below its high, lengths and ratios
  must be positive, and the shortlist size must be sane — each refusal naming
  the rule it broke in plain words. **Removing rules is allowed down to one**;
  a screener with no rules would shortlist the whole market, which is not a
  screen. A reset control per rule, and one that restores the seeded set for
  the page.

  Two lines the page states plainly: which engine's catalog it is showing
  (the offered fields change with it), and that **rules combine with AND** —
  grouped either/or conditions are beyond the scope of this build, because
  the evidence under each shortlist row is a flat list of readings and a
  nested condition has no honest way to render there.

- **Settings:** delivery and the operational truth in one place —
  - the **delivery address**: shown partially (enough to recognise, never
    whole on screen), with an input to replace it — entering a new address is
    how it changes;
  - a **send-test-email button** that mails the latest run to the current
    address right now and reports the mail server's answer on the page — the
    proof step, one click;
  - the **mail account**: set-or-not only, with the env variable named —
    never the value, never editable here;
  - the **schedule**: read-only, as configured on the host, with the next
    expected fire time and where to change it;
  - the **scan engine**: which one is active, the pinned version of the
    library behind it, and whether its field catalog loaded — read-only, set
    in the environment, because changing where the numbers come from is not a
    thing a browser gets to do;
  - the last run's outcome and duration, the data source's state at last run,
    and the last send's outcome — the health corner of the app.

**A failure that belongs to no particular run still has to appear somewhere.**
The data source unreachable, the mail refused, the schedule never firing:
**Scan** carries it on its run stamp, and **Settings** carries the detail.
Every failure this app can have is reported on one of those two pages.

### Static by design — no auto-refresh

- Each page renders its data fresh on load; the viewer reloads for new data.
  This app changes once a morning — there is nothing to stream.
- **Do NOT add** polling, websockets, or SSE. Live updating is beyond the
  scope of this build — there is one new result a morning, so streaming would
  add moving parts with nothing to carry.
- **Stamp every page with when it was rendered and which run it shows**, so a
  stale tab is obviously a stale tab.

### Never let a page break

- If the run store is empty because the screener has never run, every page
  says that in plain words — "no runs yet; the first scheduled scan is
  <when>" — rather than showing a blank that reads as either calm or broken.
- If the last run failed, the pages show the failure as the newest fact, not
  the previous success as if nothing happened.
- **Every page always loads** — no unhandled exception, no blank screen, no
  stack trace, whatever the run store or the environment contains.

### Look (hand these constraints to the design skill)

- **Editorial restraint** — this is a page someone reads with coffee at 6
  a.m., not a trading cockpit. Calm, typographic, generous spacing; the
  shortlist is the hero.
- **No broker this episode**, so the palette anchors to the dark theme a chart
  platform ships — named in plain English, never as hex codes — dark ground,
  off-white text, one restrained accent.
- **Green only ever means a gain, red only a loss or a failure.** Never
  decorative, and never the accent's job. Most of this app's colour should be
  neither — a shortlist is not a scoreboard.
- Theme colours as CSS custom properties in one `:root` block, so re-theming
  later is a one-place edit.
- **Numbers must survive the styling.** Filter readings, thresholds and dates
  are the content; any type or contrast choice that costs their legibility is
  wrong however good it looks. Check contrast, don't eyeball it.

### Compliance — this app gets screenshotted

The owner films this. Three rules follow, and they are not styling
preferences:

- **The shortlist is never presented as advice.** The word on screen is
  "candidates" (or "passed the filters") — never "picks", "buys", or
  anything a viewer could read as a recommendation.
- **No profit and loss, no returns, no dollar figures presented as gains** —
  a screener has none and must not imply any.
- **The owner's real email address never appears whole** on any page.

---

## Getting it right

- **The always-loads rule is invisible until it fails.** Every page renders
  fine with a healthy run store; that proves nothing. Check the failure states
  deliberately — an empty store, a failed last run, a half-scanned run, a
  failed send — and confirm each page still draws with a plain message rather
  than a stack trace.
- **An empty shortlist is a state, not a bug.** Most mornings some filter
  combination finds little or nothing. "Ran, nothing passed" reads as working;
  a bare table reads as broken. Design the empty state first, not last.
- **Build the Scan page against a run that went WRONG.** It is easy to design
  ten tidy rows and discover at record time that a partial scan or a failed
  email has nowhere to display itself. The interesting run is the one that
  misfired.
- **A log is a source, not a layout.** One row per stock, one line per run —
  never a dump of what the scanner printed.
- **The Filters page is generated, so test it with the catalog MISSING.** If
  the engine cannot report what it supports, the page must say that in one
  plain line and keep the existing rules visible and readable — an empty
  dropdown with no explanation looks exactly like a screener with no filters.
- **A past run's rules may name a field the engine no longer offers.** History
  renders the reading the run recorded and marks the field as retired; it must
  never drop the column or re-render an old run against today's catalog.
- **Test an edit against the morning after it.** The next-scan rule means a
  changed threshold shows no effect until a run fires; check the flow where
  someone edits, sees nothing change, and edits again — both changes must be
  in the log, and the pages must make "applies next scan" impossible to miss.
- **A save that lands mid-scan must not tear a run.** The scan reads its
  settings once at start (the snapshot); an edit during a run applies to the
  next one, same as any other — never half-old, half-new.
- **A page that reports configuration must report what the RUNNING PROCESS
  holds, not what a file says.** An environment variable set on the process
  overrides the file, so a page that reads the file can show "configured" while
  the app cannot actually do the thing. Reading it from the live settings is
  correct even when it produces a confusing answer — the confusing answer is
  true, and the reassuring one is not.
- **A compliance word-scan must exclude the disclaimer and any field names the
  data source supplies.** The disclaimer necessarily contains the words it
  denies, and a searchable field catalog will contain terms like "profit" that
  are names rather than claims. Scan the pages that present the shortlist, with
  the disclaimer stripped, or the check fails on text that is doing its job.
- **Nothing here is worth a client runtime.** If a requirement seems to call
  for live updates, re-read the spec — a reload is the refresh mechanism, and
  adding polling is the easiest way to drift out of scope without noticing.

# END
