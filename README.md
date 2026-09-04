<div align="center">

<a href="https://www.youtube.com/@RoboTraderGuy"><img src="docs/robotraderguy.png" alt="RoboTraderGuy — build trading bots with AI" width="540"></a>

# 📈 Market Screener → Morning Email

**A pre-market screener that scans on a schedule, ranks what passes, and emails you the shortlist before the open.
Built entirely with AI.**

![Python](https://img.shields.io/badge/Python-3.13-blue?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.141-009688?logo=fastapi&logoColor=white)
![SQLite](https://img.shields.io/badge/Store-SQLite-003B57?logo=sqlite&logoColor=white)
![Railway](https://img.shields.io/badge/Deploy-Railway-8A2BE2?logo=railway&logoColor=white)
![Built With](https://img.shields.io/badge/Built%20With-Claude%20Code-cc785c)
![License](https://img.shields.io/badge/License-MIT-green)

🎬 **Watch this get built:** [AI Builds a Market Screener That Emails Me Every Morning](https://www.youtube.com/watch?v=ugIfO5JeVgM) — every line written by AI, directed on camera, including the
misses and the fixes.

</div>

---

## 📑 Table of Contents

- [📋 Overview](#-overview)
- [🌿 Which branch? (`start` vs `main`)](#-which-branch-start-vs-main)
- [🏗️ Architecture](#%EF%B8%8F-architecture)
- [🚀 Quick Start](#-quick-start)
- [⚙️ Configuration](#%EF%B8%8F-configuration)
- [📊 Dashboard Pages](#-dashboard-pages)
- [🔍 The Scan](#-the-scan)
- [📧 The Morning Email](#-the-morning-email)
- [🧩 The Skills](#-the-skills)
- [🧱 What It Does / Doesn't Do](#-what-it-does--doesnt-do)
- [☁️ Deployment](#%EF%B8%8F-deployment)
- [🧪 Checks](#-checks)
- [👤 Author & Contact](#-author--contact)
- [⚠️ Disclaimer](#%EF%B8%8F-disclaimer)
- [📄 License](#-license)

---

## 📋 Overview

One job, done every weekday morning before the market opens.

The app reads an active universe of symbols, applies three filter families, ranks whatever passes, and sends a
single email with the shortlist as a table. Every run is recorded, so a morning can be inspected after the fact
rather than taken on trust.

The dashboard is where the screener is tuned. Filters, watchlists, the delivery address and the shortlist size all
live on pages, not in a config file you have to redeploy to change.

<details>
<summary><b>What a morning actually looks like</b></summary>

1. The scheduled job calls the app's own scan endpoint at the configured time.
2. The scan reads its settings once, asks the active engine for the universe's rows, and evaluates each filter.
3. Survivors are scored, ranked, and cut to the shortlist size.
4. The run — every row, every reading, every skip and its reason — is written to SQLite.
5. One email goes out with the shortlist and a link back to the dashboard.
6. A second trigger for that morning does nothing: the run is already recorded, and a morning never sends twice.

</details>

---

## 🌿 Which branch? (`start` vs `main`)

This repo has two branches, for two different goals. Ask Claude Code to clone whichever fits — you don't run git
yourself.

| | `start` | `main` |
|---|---|---|
| **Holds** | The skills, `install/`, `.env.example`. No app code. | Everything in `start`, plus the built app. |
| **Use it to** | Reproduce the build, skill by skill. | Run or deploy it as-is. |
| **Who for** | Following along, directing the AI. | Wanting the result, or a baseline. |

`start` is the teaching path: the skills are the full specification, and you watch the app get generated from them.
`main` is what one session produced from exactly those skills — useful to run, and useful to compare your own build
against.

> 🧭 **This branch is not the gold standard.** It's one build that works — what came out of one session, on one
> day, from one model. Not a reference answer, and not a grading key. If your build satisfies the requirements and
> runs, it is exactly as valid, and it may well be better. The **requirements** are the standard.

**The skills on this branch carry the lessons from the recorded session.** After the build, `/skill-end` folded
back what went wrong — the host that blocks outbound mail entirely, the compliance check that failed on its own
disclaimer, the deploy that displayed a connected repo while never actually deploying. So `main`'s skills are a
little smarter than `start`'s, which are the ones the video begins with.

---

## 🏗️ Architecture

One package, one SQLite file. No database server and no background worker.

```
app/
├── web.py             the FastAPI application: API, pages, and the store
├── api.py             the API
├── pages.py           the five dashboard pages
├── scan.py            the scan: read settings once, ask the engine, rank, record
├── engines/
│   ├── base.py            what an engine is
│   ├── library_engine.py  the `library` engine — the scan is a QUERY
│   └── local_engine.py    the `local` engine — the scan is a PIPELINE
├── filters.py         validating rules against a catalog, evaluating one against a row
├── ranking.py         the score, and the evidence behind it
├── models.py          the app's own vocabulary
├── store.py           the run store — the only module that opens SQLite
├── email_message.py   subject, styled body, and the plain-text twin
├── mailer.py          sending the morning email
├── exports.py         downloading a run's shortlist
├── schedule.py        reading the schedule, so Settings can report it
├── config.py          environment settings
├── trigger_scan.py    fire one scan from the outside — this is what the schedule runs
└── send_test.py       send a test email from the command line
```

<details>
<summary><b>Why the scheduler calls the web service instead of scanning itself</b></summary>

A Railway volume mounts to exactly one service, and the web service owns the run store. A scheduler that ran the
scan in its own container would have no database to write to.

So the scheduled job fires `app.trigger_scan`, which calls the app's own scan endpoint. A scheduled run, a manual
run from the dashboard and an on-camera run are then all the same code path.

</details>

<details>
<summary><b>Two engines, one interface</b></summary>

- **`library`** (the default) asks a market-wide scanner one question and gets rows back. One request per scan, and
  it can run with no symbol restriction at all.
- **`local`** downloads price history per symbol and computes the readings here. It is slower and starts from a
  named universe, and it exists so the build still has an answer if the first service ever stops.

Both satisfy the same interface in `engines/base.py`, so `scan.py` does not know which one it is talking to.

</details>

---

## 🚀 Quick Start

**You do not build this by running commands.** That is the whole point of the channel: you install two tools, paste
one prompt, and direct the AI from there.

### 🤖 First, install Claude Code

The build happens inside Claude Code, so that comes first. Installing it is not the same as signing in — the first
launch handles sign-in, so a version number followed by an auth prompt is the expected order.

```bash
# macOS / Linux / WSL
curl -fsSL https://claude.ai/install.sh | bash

# Windows (PowerShell)
irm https://claude.ai/install.ps1 | iex
```

Homebrew (`brew install --cask claude-code`) and WinGet (`winget install Anthropic.ClaudeCode`) both work if you
install everything that way. Verify with `claude --version`.

<details>
<summary><b>If <code>claude</code> is "not recognized" after a successful install</b></summary>

The installer drops the binary into a per-user folder and does not add it to the PATH of a terminal that is already
open. The install worked; the shell just cannot see it yet.

1. Confirm it is there: `ls ~/.local/bin` (macOS/Linux/WSL) or `dir "$env:USERPROFILE\.local\bin"` (Windows).
2. Add it to your PATH:
   - macOS/Linux/WSL: `echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.bashrc`
   - Windows: `setx PATH "$env:USERPROFILE\.local\bin;$env:PATH"`
3. **Open a NEW terminal.** The edit does not apply to the window you ran it in, so the same error in the same
   window is expected and does not mean the fix failed.

A paid Claude plan is required — a build session is long, and a free account hits its ceiling partway through.

</details>

### 📋 The one thing you paste

Clone this branch, open it in Claude Code, and paste this:

```
/skill-init
```

That loads the project context and tells you what to run next. Everything after it is a skill invocation, not a
shell command.

> ⚠️ **Do not paste-and-enter blindly.** Any value you have to replace is written to be obviously fake on sight —
> `you@example.com`, `your_app_password_here`. A block with none of those is safe to paste as-is. This build ends
> in software that mails you about real money decisions, which is a good reason to build the habit here.

---

## ⚙️ Configuration

Everything lives in `.env`, copied from `.env.example`. Two kinds of value sit there and they behave differently.

**Secrets and the schedule stay in the environment for good.** No page can show them and no page can change them.

| Variable | What it is |
|---|---|
| `SMTP_HOST` / `SMTP_PORT` | The mail server. Gmail's values ship as the defaults. |
| `SMTP_USERNAME` | The account the morning email is sent from — the full address. |
| `SMTP_PASSWORD` | An **app password**, never the account's real one. |
| `RESEND_API_KEY` | Set this and delivery goes over an HTTPS API instead of SMTP. |
| `MAIL_FROM` | The address the HTTPS API sends from. Ignored when sending over SMTP. |
| `SCAN_CRON` | When the daily scan fires, in the host's clock, which is UTC. |
| `DATABASE_PATH` | Where the one SQLite file lives. The deploy points this at a mounted volume. |
| `SCAN_TRIGGER_URL` | Where the scheduled job finds the web service. |
| `PARTIAL_SKIP_THRESHOLD` | How much of a universe may go missing before the run is recorded as partial. |
| `LOG_LEVEL` | `INFO` logs each run's decisions; `DEBUG` adds detail for a morning that looks wrong. |

**Everything else is only a seed.** `EMAIL_TO`, `ACTIVE_UNIVERSE`, `SHORTLIST_SIZE`, `SCAN_ENGINE` and the three
`FILTER_*` families are copied into the app's store on first run. After that they are edited on the pages, and the
store wins.

<details>
<summary><b>Getting a Gmail app password</b></summary>

Switch on 2-Step Verification, then generate one at
[myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords). It is shown as 16 letters in four
groups of four — **delete the spaces**, they are display only.

```
SMTP_USERNAME=you@gmail.com
SMTP_PASSWORD=abcdefghijklmnop
```

`SMTP_USERNAME` is the full address including `@gmail.com`, not just the part in front of it.

</details>

---

## 📊 Dashboard Pages

Five screens, in the order the navigation shows them.

| Page | Route | What it's for |
|---|---|---|
| **Scan** | `/` | Today's shortlist, with the evidence behind every row and a button to run one now. |
| **History** | `/history` | Every recorded run. Open one at `/runs/{run_id}` to see exactly what that morning saw. |
| **Universe** | `/universe` | Manage named watchlists, one active at a time. Three ship: Default, S&P 500, Nasdaq-100. |
| **Filters** | `/filters` | Tune the rules, add and remove them, set the shortlist size, restore the starting three. |
| **Settings** | `/settings` | Delivery address, a test send, the schedule as the app reads it, and health. |

<details>
<summary><b>A run's shortlist downloads as a spreadsheet</b></summary>

Any recorded run can be exported from its detail page. The rows are the shortlist as it was ranked that morning,
with the readings that put each one there — not a re-scan, which would produce different numbers.

</details>

---

## 🔍 The Scan

Three filter families ship, and all three are editable on the Filters page.

- **Relative volume** — volume against the symbol's *own* average, not an absolute share count. Unusual interest by
  that stock's standard.
- **Price vs its long moving average** — last price above the 200-day simple moving average. The plainest
  definition of strength there is.
- **RSI band** — a 14-period RSI between 50 and 70. Moving, but not stretched.

<details>
<summary><b>Partial runs say so, everywhere they are shown</b></summary>

A named universe that loses more than `PARTIAL_SKIP_THRESHOLD` of its symbols is recorded as a **partial** run.

A top-10 of the stocks that happened to answer is not a top-10 of the universe you asked for, and on a page the two
look identical. That is the whole reason the threshold exists.

</details>

---

## 📧 The Morning Email

One message per scan: a subject, the shortlist as a styled table, and a plain-text twin for clients that strip the
formatting. It carries one link, back to the dashboard.

The delivery accounting is the part worth knowing about:

- **A morning never sends twice.** The run is recorded before the send, and a second trigger for the same morning
  finds it already there.
- **A failure never hides.** The server's own error text is kept verbatim in the log rather than summarised into
  "auth failed", which throws away the answer.
- **A delivery address is masked** wherever it is logged or shown.
- **The transport is derived from which credential exists.** Fill in `RESEND_API_KEY` and it goes over HTTPS; leave
  it empty and it goes over SMTP. There is no third setting that can disagree with the credentials.

---

## 🧩 The Skills

Nine skills ship on this branch. They are the specification — the app was generated from them, not the other way
round.

| Skill | Command | What it owns |
|---|---|---|
| **init** | `/skill-init` | Load the project context at the start of a session. |
| **install** | `/skill-install` | Review the `install/` bootstrap scripts for anything malicious, explain them, then run them. |
| **end** | `/skill-end` | Close a session cleanly and fold what was learned back into the responsible skill. |
| **screener** | `/skill-screener` | The scan: universes, the three filter families, ranking, and recording every run. |
| **email** | `/skill-email` | The delivery, and the accounting behind it. |
| **dashboard** | `/skill-dashboard` | The five screens. Invoked together with the design skill. |
| **deploy-cloud** | `/skill-deploy-cloud` | Getting it onto Railway with the daily schedule, and proving the schedule fired. |
| **high-end-visual-design** | `/high-end-visual-design` | Vendor. The restrained, editorial look — right for a page read with coffee at 6 a.m. |
| **creator** | `/skill-creator` | Vendor. The tooling used to write the personal skills above. |

Full text for each is in `.claude/skills/`, and `.claude/SKILLS.md` is the registry.

---

## 🧱 What It Does / Doesn't Do

**It does:**

- Scan a named universe on a weekday schedule, before the US open.
- Rank what passes and keep the evidence behind every row.
- Email one shortlist per morning, over SMTP or an HTTPS API.
- Record every run — including the skips and their reasons — in one SQLite file.
- Let the filters, watchlists, shortlist size and delivery address be changed on pages, with no redeploy.

**It doesn't:**

- **Place orders.** It reads the market and writes an email. There is no broker in this build at all.
- **Mail more than one recipient.** One inbox, on purpose, with no way to grow a list.
- **Deliver anywhere but email.** Any other channel is beyond the scope of this build — each one is its own
  credential, its own failure mode and its own formatting.
- **Update a page live.** A reload is the refresh mechanism; the data changes once a morning.

Those are boundaries of what was built, not defects.

---

## ☁️ Deployment

The app runs on [Railway](https://railway.com), reading `Procfile`:

```
web: uvicorn app.web:app --host 0.0.0.0 --port $PORT
```

`--host 0.0.0.0` because a container binding loopback answers only itself, and the symptom is a health check that
times out rather than an error naming the cause. `$PORT` is assigned per deploy and must never be hardcoded.

You need one sign-in the AI cannot do as you:

```bash
gh auth login   # Opens a browser. Everything after this is the AI's job.
```

<details>
<summary><b>This host does not allow outbound SMTP — plan for it before wiring credentials</b></summary>

As of **August 2026**, Railway services cannot open outbound SMTP connections. Ports 25, 465 and 587 are blocked
for services regardless of plan tier, region, or static outbound IP, while HTTPS to the same hosts works normally.

It was established by elimination — two mail providers, two plans, two regions, and static-IP egress were all
blocked. It is platform policy for services, not a misconfiguration, and no code change routes around it.

That is why `RESEND_API_KEY` exists. Set it and the morning email goes out over an HTTPS API, which every other
request the app makes has already proven works. See [resend.com](https://resend.com) for their current terms; their
shared sender address needs no domain of your own.

A Railway **sandbox** is not a Railway **service** — sandboxes have unrestricted networking. A probe from one
proves nothing about what a service can reach.

</details>

<details>
<summary><b>Verify the deploy trigger exists, don't trust the display</b></summary>

Creating a service with a repo flag can record the repo without registering the deploy webhook. The CLI then shows
the repo on the service, and a first build may even succeed, while pushes silently never deploy.

A push that produces no new deployment is the tell. Re-connect the source explicitly if the trigger is missing.

</details>

---

## 🧪 Checks

Three scripts in `tests/`, run directly. There is no test runner in `requirements.txt`, and none ships to
production.

```bash
python tests/check_scan.py
python tests/check_email.py
python tests/check_dashboard.py
```

They cover the scan pipeline, the email's construction and its failure reporting, and the dashboard's pages and
forms.

---

## 👤 Author & Contact

**Tyler** — trading-bot developer (Upwork Top Rated Plus, 100% Job Success). I build automated trading systems for
a living; on [RoboTraderGuy](https://www.youtube.com/@RoboTraderGuy) I build them with AI instead of hand-coding.

- 🌐 Custom software inquiries: [tnttrading.net/contact](https://tnttrading.net/contact)
- 💼 Upwork: [upwork.com/freelancers/robotraderguy](https://www.upwork.com/freelancers/robotraderguy)
- 🔗 LinkedIn: [tyler-potts](https://www.linkedin.com/in/tyler-potts-022b6573/)

---

## ⚠️ Disclaimer

Educational content only — **not financial advice**. Trading involves substantial risk of loss, and past
performance does not guarantee future results.

A screener surfaces candidates; it does not evaluate them. Every name in the morning email is a starting point for
your own research, not a recommendation to buy anything.

No sponsorships or affiliations: the services and tools used do not compensate me in any way.

---

## 📄 License

MIT — the code from every video on the channel is free to use, modify, and learn from. See [LICENSE](LICENSE).

---

<div align="center">

**Built with ❤️ (and directed AI) by RoboTraderGuy**

*I don't write the code — I direct it.*

</div>
