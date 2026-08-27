---
name: skill-email
description: Build this project's morning email — one formatted message per scan carrying the top-10 shortlist as a styled table, sent to the owner over free SMTP with an app password, recorded per run so a send never repeats and a failure never hides. Holds the complete delivery brief so it can be invoked bare. Use when building or updating the email template, the send path, or delivery accounting.
---

# Email

> **Personal skill** — written for this project. Its requirements are part of
> the build, and folding lessons back into it is encouraged.

Builds the delivery half of the promise in the video's title: the screener
scans every morning, and **this piece is why the owner never has to go
looking** — the result arrives.

## Local adaptations (this project)

### Bare invocation

**With no arguments, `/skill-email` builds or updates the email path to the
spec below — it does not ask for a brief, and does not stop at a proposal.**
If it exists already, update it in place; never duplicate a module. Treat this
section as the complete specification — the user will type only the slash
command.

### The transport: SMTP where it works, HTTPS where it does not

**Prefer plain SMTP, but establish that the host allows it BEFORE building
around it.** Some hosts block outbound SMTP from application containers as an
anti-spam measure, and the block is invisible until the first send: everything
else the app does over the network keeps working, so the app looks healthy and
only delivery fails.

- **Probe the host early** — before the deploy is finished, not after the first
  scheduled run misses. A single connection attempt to the mail host on 587
  answers it.
- **Diagnose blocks by ELIMINATION, varying one thing at a time**: the port, the
  mail provider, the plan tier, the region, the egress mode. A block survives all
  of them; a real misconfiguration falls to one. Guessing without eliminating is
  how a session spends an hour on ports and TLS when the port was never it.
- **Where SMTP is blocked, send over an HTTPS API instead.** This is the one case
  that justifies a delivery service, and only this case: HTTPS is already proven
  to work by every other request the app makes.
- **Choose the transport by DERIVING it from which credential exists**, never
  with a third setting naming which to use. A credential that is filled in is the
  intent, and a switch that can disagree with the credentials eventually does.
- **Only the send module knows there are two paths.** The message, the delivery
  accounting and the never-send-twice rule are all unchanged.

### Sending — free, boring, reliable

- **Plain SMTP with an app password**, from a mail account the owner controls.
  A mail-delivery API is beyond the scope of this build — SMTP needs no account
  with anybody, and one message a day is nowhere near the volume that makes a
  delivery service worth its setup. Host, port, account, and app password
  come from the environment and only the environment; the send module is the
  only code that reads them, and no web form ever touches them.
- **The delivery address is an editable setting** — it lives in the run store
  with the other settings (seeded from `.env` on first run) and is changed on
  the dashboard's Settings page.
- **One recipient: the owner.** A single address, no list, no CC — a
  single-user build that can only ever mail one inbox cannot become a spam
  cannon by misconfiguration.
- A **test-send exists two ways, one code path**: a command, and the Settings
  page's send-test button (used on camera) — both send the latest run's email
  to the current address immediately and report the mail server's answer, so
  delivery can be proven without waiting for morning.

### The message

- **Subject carries the date and the count**: the reader should know from the
  inbox line whether the morning found anything — e.g. a subject that says
  the scan date and "N candidates" (or "nothing passed").
- **Body is the shortlist as one styled table**: rank, ticker, and one reading
  per rule the run actually ran, matching what the dashboard shows for the
  same run — the email and the Scan page must never tell different stories.
  The columns come from the run's own rule set, so they are read, not
  hard-coded. **A table has a width limit an inbox enforces**: past about five
  reading columns the table stops being readable on a phone, so the mail shows
  the rules in order and says "+N more" with the rest on the dashboard —
  never a table that scrolls sideways in a mail client.
- **A plain-text alternative rides along** with the styled version; mail
  clients that strip styling still get a readable table.
- **An empty morning still sends**: "the scan ran; nothing passed the
  filters today." Silence must only ever mean something is broken, so the
  app never chooses silence on purpose.

### The look

An automated email that arrives looking like a debug dump gets read like one.
The layout below is small, fixed, and the same every morning — the reader
should recognise it before reading a word of it.

**The frame.**

- **One centred card**, `max-width` around 600px, `margin: 0 auto`. A table
  running the full width of a desktop client is unreadable and a table with no
  ceiling is unpredictable.
- **Arial / sans-serif, dark grey text on white** (`#333` on `#fff`) — not pure
  black, which reads as harsh in a mail client's own chrome.
- **A colored header bar across the top of the card** carrying the title, white
  text on the accent color, with the card's rounded corners belonging to
  whichever element is topmost.
- **A muted footer line** in small grey type identifying the message as
  automated output. This is also where the compliance line lives.

**The accent color carries the STATUS, and it is the first thing the eye gets.**
One color per outcome, used for the header bar, so the morning's verdict is
legible before the table is:

| Outcome | Accent |
|---|---|
| Candidates found | green |
| Nothing passed | neutral blue/grey |
| The scan failed or ran partial | red |

That last row is the one that matters: **a failure must not arrive wearing the
same header as a good morning.** A red bar and a plain-words explanation, in
place of the table.

**The table.**

- **A header row in the accent color** (or a darker shade of it), white bold
  text, so the columns are anchored.
- **Zebra striping** — alternating rows in a very light wash of the same hue.
  A shortlist is scanned across, and unstriped rows are where a reader's eye
  slips a line.
- **Numbers right-aligned, text left-aligned, headers matching their column.**
  Every numeric column shares one right edge; a value that switches sides
  because it happens to be long reads as a rendering bug.
- **One consistent decimal place per column.** A column mixing `12.5` and
  `12.5301` is the single fastest way to make generated output look unfinished.
- **Padding around 8px 12px, a hairline rule under each row** (`1px solid
  #eee`) rather than a full grid — borders on every cell make a small table
  look like a spreadsheet export.
- **Column widths set deliberately**, widest for the columns that carry the
  longest values, so one long reading cannot reflow the whole table.

**The rules that keep it rendering anywhere.**

- **Inline styles only.** A `<style>` block is stripped by several major
  clients and a stylesheet link by all of them. Every rule sits on the element.
- **Tables for layout, not flexbox or grid** — neither is safe across mail
  clients, and this is the one context where a layout table is correct.
- **No web fonts, no background images, no external assets of any kind.** They
  fail closed, and a client that blocks remote content shows the reader a hole.
- **No tracking pixel.** It is one person's own mail.
- **One link, at most** — a single line pointing at the dashboard.
- **Test the ugly client**: the plain-text alternative must still read as a
  table (aligned columns, not a run-on line), because that is what a stripped
  client falls back to.
- **A failed or partial scan sends the failure**, in plain words, instead of
  a shortlist — the reader must never do their morning read unaware that the
  scan behind it misfired.
- **Wording is compliance**: candidates, not picks; nothing in the subject,
  body, or footer reads as a recommendation. The footer carries one line
  saying it's automated output for the owner's own research, not advice.

### Delivery accounting — a send never repeats, a failure never hides

- **The send is recorded on the run** (the screener's run store carries a
  delivery outcome): attempted-at, succeeded or the failure reason.
- **Write the attempt before sending, the outcome after.** A restart between
  the two must find evidence the attempt happened rather than sending again
  — a doubled morning email is this app's most visible possible bug.
- One run, at most one successful send. Re-running delivery for a run that
  already sent refuses politely (the test-send command can override this,
  and says it is doing so).
- A failed send is surfaced everywhere the run is shown — the dashboard's
  Status page reads it from the same record. Log the mail server's actual
  response on failure, not just "send failed".

### Scope limits — deliberate, not oversights

- Email only. Any other delivery channel is beyond the scope of this build —
  each one is its own credential, its own failure mode and its own formatting,
  and the message here is a once-a-morning read rather than an alert stream.
- One recipient, one message per run, daily cadence — no digests, no
  per-stock alerts, no throttling logic to get wrong.

---

## Getting it right

- **App passwords, not real passwords.** The account's normal login must
  never appear in the environment file; the provider's app-password mechanism
  exists for exactly this. Say so in `.env.example`'s comments.
- **Never print the credential or the full address.** Logs and error messages
  name the mail host and the outcome, never the password, and show the
  delivery address only partially.
- **Prove the ugly client.** The styled table will be viewed in a client that
  strips it — check the plain-text alternative actually reads as a table, not
  a run-on line.
- **A connection error is not a configuration error, and saying so misleads.**
  "Wrong port or TLS mismatch" is good advice for a REFUSED connection and
  actively harmful for an unreachable or timed-out one, which means the packets
  never arrived. Say what the failure actually was: refused, timed out, or no
  route. An error message that guesses sends the next person to the wrong place
  with confidence.
- **Report every address a host resolved to, with its own reason.** Standard
  connect helpers walk each address DNS returns and re-raise only the LAST
  failure, so one unreachable address hides what the others said. Name them
  individually or the message describes the wrong problem.
- **A compliance check that scans for forbidden words must exclude the
  disclaimer.** The line denying a recommendation necessarily contains the word
  "recommendation", and the line denying advice contains "advice". Strip the
  disclaimer before scanning, or the check fails on the exact text that proves
  compliance — and the temptation is then to weaken the disclaimer to satisfy
  the test.
- **Send failures are usually configuration.** Wrong port, TLS mismatch, app
  password revoked — the error text from the server names it, so keep it in
  the log verbatim; a summarised "auth failed" throws away the answer.
- **Test with the real inbox, look with real eyes.** The on-camera proof is
  the phone buzzing — make the test-send command effortless so that shot
  costs nothing to retake.

# END
