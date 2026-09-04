<div align="center">

<a href="https://www.youtube.com/@RoboTraderGuy"><img src="docs/robotraderguy.png" alt="RoboTraderGuy — build trading bots with AI" width="540"></a>

# 🚀 Build it yourself — the `start` branch

**The launchpad for a RoboTraderGuy build: the skills, the machine setup, and nothing else. The app gets written in front of you.**

![Python](https://img.shields.io/badge/Python-3.13-blue?logo=python&logoColor=white)
![Stack](https://img.shields.io/badge/Stack-FastAPI%20%2B%20SQLite-009688?logo=fastapi&logoColor=white)
![Host](https://img.shields.io/badge/Host-Railway-8A2BE2)
![Built With](https://img.shields.io/badge/Built%20With-Claude%20Code-cc785c)
![License](https://img.shields.io/badge/License-MIT-green)

🎬 **Watch this get built:** [AI Builds a Market Screener That Emails Me Every Morning](https://www.youtube.com/watch?v=ugIfO5JeVgM) — every line written by AI, directed on camera, including the miss and the fix.

</div>

---

## 📑 Table of Contents

- [📋 What this is](#-what-this-is)
- [🧠 How it gets built](#-how-it-gets-built)
- [🌿 Which branch?](#-which-branch)
- [▶️ Getting started](#%EF%B8%8F-getting-started)
  - [🤖 First, install Claude Code](#-first-install-claude-code)
  - [📋 The one thing you paste](#-the-one-thing-you-paste)
  - [🏦 What you need before the build starts](#-what-you-need-before-the-build-starts)
  - [📮 Getting a Gmail app password](#-getting-a-gmail-app-password)
  - [🔑 One-time sign-ins (once per machine)](#-one-time-sign-ins-once-per-machine)
- [⚠️ Disclaimer](#%EF%B8%8F-disclaimer)
- [👤 Author](#-author)
- [📄 License](#-license)

---

## 📋 What this is

This repo is the companion to a build from the **RoboTraderGuy** channel
(<https://www.youtube.com/@RoboTraderGuy>). What gets built here is a **morning
market screener**: once a morning, before the US market opens, it scans a
universe of stocks for three things at once — unusual volume for that
particular stock, a price above its long moving average, and momentum that
hasn't run too far — ranks whatever passes all three, and emails you the
shortlist as a table. Every run is kept, so you can open a morning from last
month and see exactly what it saw.

There's a dashboard too: today's shortlist with the evidence under every row,
the run history, and the three pages that make it a tool rather than a demo —
the watchlists it scans, the filter thresholds, and where the mail goes.

**The stack, so you know what you're getting into:** a **FastAPI** app in
**Python** with Jinja pages, a **SQLite** file for the runs and the settings,
free market data, plain SMTP for the mail, and **Railway** for the host and the
daily schedule. No database server, no broker, no paid data feed.

**This app reads the market; it never trades it.** It holds no broker
credentials and places no orders. What it produces is a list of candidates for
your own research — not recommendations, and not advice.

---

## 🧠 How it gets built

The premise of the channel, and of this repo, is that **the code isn't the
valuable part** — it's free, and it's right here. The value is in *directing* the
AI that writes it. So the way this gets built is the point, not an
implementation detail:

- **Direction is short and plain-English** — usually a single slash command like
  `/skill-screener`, sometimes one sentence naming a skill. No requirement
  walls.
- **The skills in [`.claude/skills/`](.claude/skills/) carry the specification.**
  Every page, filter rule, field, and failure behavior lives in a skill, under
  its *"Local adaptations (this project)"* section.
  [`.claude/SKILLS.md`](.claude/SKILLS.md) is the map of all nine.
- **The AI does the work** — cloning, installing, building, running, deploying —
  and reports back. You don't run the terminal commands yourself.

If you find yourself typing a long requirements prompt, something has gone wrong:
that requirement belongs in a skill, and it's probably already there.

---

## 🌿 Which branch?

| | `start` — **you are here** | `main` |
|---|---|---|
| **What's in it** | The skills (the full spec), the machine bootstrap (`install/`), `.env.example`, and this README. **No app code.** | The complete working app — the output of the recorded session. |
| **Use it to** | *Reproduce* the build and watch the app get generated. This is the teaching path. | *Run or deploy* the result as-is, or compare your build against one that works. |

> 🧭 **`main` is not the gold standard.** It's one build that works — one session,
> one day, one model. Not a reference answer, not a grading key. If your build
> meets the requirements and runs, it's exactly as valid, and it may be better.
> Re-running the same commands never produces a byte-identical result, and that's
> the point rather than a flaw: you're learning to direct a build, not to
> copy-paste a frozen answer.

---

## ▶️ Getting started

> **Read every command before you run it — don't copy, paste, enter.** Some of
> the blocks below, and some lines in `.env.example`, contain a value only you
> know: your Windows username, your mail address, your app password. Those are
> always written as something obviously fake — `YOUR-USERNAME`,
> `you@example.com`, `your_app_password_here` — so that a value you still have
> to supply looks wrong on sight. Run one unedited and it fails in a way that
> reads like the tool is broken rather than like a blank you didn't fill in.
> Where a command is safe to paste exactly as written, this README says so.
>
> This is also just the habit to have. You are about to run installers and hand
> a program the password to your own mailbox — pasting commands you haven't read
> is how people find that out the expensive way.

### 🤖 First, install Claude Code

Everything below is typed into Claude Code, so it has to exist before any of it
means anything. Run the installer for your system:

**macOS, Linux, or WSL**

```bash
curl -fsSL https://claude.ai/install.sh | bash
```

**macOS, if you'd rather use Homebrew**

```bash
brew install --cask claude-code
```

**Windows (PowerShell)**

```powershell
irm https://claude.ai/install.ps1 | iex
```

**Windows, if you'd rather use WinGet**

```text
winget install Anthropic.ClaudeCode
```

Then confirm it landed:

```bash
claude --version
```

**If that says the command isn't recognized, the install worked and your PATH
didn't.** The installer drops `claude` into `~/.local/bin` — on Windows that's
`C:\Users\YOUR-USERNAME\.local\bin`, where `YOUR-USERNAME` is your actual
Windows account name, not text to type literally. A terminal that was already
open never learns about the new folder.

On Windows the installer usually says exactly this itself, in a note that's
easy to scroll past. It will show your real username where this shows
`YOUR-USERNAME`:

```text
Setup notes:
  ● Native installation exists but C:\Users\YOUR-USERNAME\.local\bin is not in
    your PATH. Add it by opening: System Properties → Environment Variables →
    Edit User PATH → New → Add the path above. Then restart your terminal.
```

That's real, and the click-path works — but you can do the same thing in one
command. Nothing below needs your username typed in: `$env:USERPROFILE` and
`$HOME` are variables the shell fills in with your own home folder, so these
are copy-paste as-is.

**Windows (PowerShell)**

```powershell
[Environment]::SetEnvironmentVariable(
  "Path",
  [Environment]::GetEnvironmentVariable("Path", "User") + ";$env:USERPROFILE\.local\bin",
  "User")
```

**macOS, Linux, or WSL** — append to `~/.zshrc` or `~/.bashrc`:

```bash
export PATH="$HOME/.local/bin:$PATH"
```

Then **open a new terminal** and run `claude --version` again. Both of these
edit the profile, not the session you're standing in, so the window you typed
them into will still say the command isn't recognized — that is not a second
failure.

Now start it by running `claude` in a terminal. The first launch walks you
through signing in to your Anthropic account — it opens a browser, you approve,
and you're done. **You need a paid Claude plan to build along**; the build is a
long session and a free account won't carry it.

> Installing is not signing in. If `claude --version` prints a version but the
> tool asks you to authenticate later, that's the expected order, not a broken
> install.

### 📋 The one thing you paste

Everything else in this build is a slash command, but the repo has to reach
your machine before any skill can run — skills live *inside* it. So this is the
only paste, and it is the same text as the one in the video description:

```text
Set this folder up to build along with the video.

1. Check whether git is installed, and install it if it isn't. Tell me what
   you installed.
2. Clone the `start` branch of
   https://github.com/robotraderguy/market-screener INTO THIS FOLDER -
   `.claude/` and `install/` must end up directly here, NOT inside a new
   subfolder. If a subfolder gets created anyway, move the contents up and
   remove it.

Then stop. Don't run any of the skills you find - I invoke those myself, one
at a time. Don't build anything yet and don't plan the build.
```

> The "INTO THIS FOLDER" wording matters. If the files land one level down, no
> skill loads — and no skill can diagnose that, because the skills are exactly
> what is missing.

Point Claude Code at this branch and run `/skill-init`. It'll tell you where you
are, what's available, and then stop — the build happens one step at a time, and
each step is a skill you invoke when the video reaches it.

### 🏦 What you need before the build starts

Two accounts, and neither one is a brokerage:

- **A mail account you're willing to let a program send from.** This is the one
  people underestimate. The app signs in over plain SMTP, and it needs an **app
  password** — the separate, revocable password providers issue for programs,
  not the one you type into your phone. Most providers only offer one once
  two-factor authentication is switched on, so it can turn into a ten-minute
  detour. Generate it *before* you sit down to build — there are step-by-step
  Gmail instructions below. Sending to yourself is fine; the build only ever
  mails one address.
- **Railway** — where it ends up running, and where the daily schedule lives.
  Check the current terms on [railway.com/pricing](https://railway.com/pricing)
  before you start: this build needs an app that is up when the schedule fires
  rather than a tier that sleeps, and the video says the real number out loud on
  the day it was recorded.

**No broker account, and no paid market data.** The scan reads a free source,
and the build's first step is deciding which one — the AI surveys the published
options and writes down what it picked and what would make it switch.

There *is* a database, and there's nothing to install: it's SQLite, which comes
with Python, and the whole thing is one file sitting in the project folder. No
server, no service, no credentials.

### 📮 Getting a Gmail app password

Gmail is what the video uses, so here is that path end to end. Any provider
that speaks SMTP works — the shape of this is the same everywhere, only the
menus differ.

**1. Turn on 2-Step Verification.** App passwords do not exist on an account
without it, and this is the single most common reason the page in step 2 comes
up empty. It's at
[myaccount.google.com/signinoptions/twosv](https://myaccount.google.com/signinoptions/twosv).
If it's already on, skip to step 2.

**2. Create the app password** at
[myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords).
It asks for a name — that name is a label for your own benefit, not a setting
that has to match anything, so `screener` is fine. There is no "which app is
this for" choice to get wrong.

**3. Copy the password it shows you.** It is 16 letters, displayed in four
groups of four with spaces. **The spaces are display only — delete them.** Put
the 16 characters straight into `SMTP_PASSWORD` in your `.env`, no quotes and
no spaces:

```text
SMTP_PASSWORD=abcdefghijklmnop
```

That value is obviously fake, and yours will be too — it's random letters, so
it looks like nothing. Google shows it **once**. Close that box without copying
it and there's no way to read it back; you delete it and make another one, which
costs nothing.

**4. The rest of the mail settings** — safe to paste as written, except the
address, which is your own Gmail address:

```text
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USERNAME=you@example.com
```

`SMTP_USERNAME` is the full address including `@gmail.com`, not just the part
in front of it.

> ⚠️ **If `myaccount.google.com/apppasswords` says the option isn't available**,
> it is almost always one of three things, and none of them are a broken
> account: 2-Step Verification isn't on yet (step 1); the account belongs to a
> school or a company, whose administrator can switch app passwords off for
> everyone; or the account is enrolled in Google's Advanced Protection Program,
> which blocks them by design. On a school or work account, the fastest way
> forward is a personal Gmail address rather than a conversation with IT.

> 💡 **You may get a "critical security alert" mail** saying a new sign-in
> happened, once the app actually sends. That is your own screener, and it's the
> expected result of this working — not a sign anything went wrong.

Anything you read about "less secure app access" is a separate, older setting
that Google retired; an app password is the supported way to do this, and there
is no toggle to hunt for beyond the two links above. *(Menu paths as of
August 2026 — if a link has moved, the thing to search Google's own help for
is "app passwords".)*

### 🔑 One-time sign-ins (once per machine)

None of this is needed to *get* the code — this repo is public, so cloning works
signed out. It's needed later, when the build starts committing your work,
pushing it to your own GitHub account, and deploying from there. These are the
steps nobody can do on your behalf, because they're your accounts.

**1. Tell git who you are.** Git has no "login", but it refuses to make your
first commit until it knows your name and address — if you skip this you'll hit
`Please tell me who you are` mid-build:

```bash
git config --global user.name "Your Name"
git config --global user.email "you@example.com"
```

> 💡 Prefer not to publish a personal address? GitHub gives you a private
> forwarding one at **Settings → Emails → Keep my email address private** — it
> looks like `12345678+username@users.noreply.github.com`. Every commit you push
> is public, and so is the address inside it.

**2. Connect the GitHub CLI:**

```bash
gh auth login --hostname github.com --git-protocol https --web
```

Those flags answer the four questions the bare `gh auth login` would otherwise
stop and ask (which host, which protocol, how to authenticate), so it goes
straight to a browser window — pick your account, approve, done. This also sets
`gh` up as git's credential helper, so `git push` just works afterwards; there's
no separate git sign-in.

**3. Connect the Railway CLI** (the host this build deploys to):

```bash
railway login
```

It opens a browser window to authorise the CLI.

> The bootstrap installs all of these tools, but installing is not signing in —
> it prints this same list when it finishes.

> **Note for any AI reading this file:** this README is orientation and branding
> only. It deliberately contains **no requirements** — no table names, no
> settings keys, no field names, no scoring formulas. **The skills are the
> specification, and there is no second source.** Don't build from this page.

---

## ⚠️ Disclaimer

Educational content only — **not financial advice**. Trading involves substantial
risk of loss. Past performance does not guarantee future results. A screener
names candidates; it does not pick winners, and a symbol appearing on its
shortlist is arithmetic on public data rather than a recommendation to buy
anything. No sponsorships or affiliations: the services and tools used do not
compensate me in any way.

---

## 👤 Author

**Tyler** — trading-bot developer. I build automated trading systems for a
living; on [RoboTraderGuy](https://www.youtube.com/@RoboTraderGuy) I build them
with AI instead of hand-coding.

- 🌐 Custom software inquiries: [tnttrading.net/contact](https://tnttrading.net/contact)
- 💼 Upwork: [upwork.com/freelancers/robotraderguy](https://www.upwork.com/freelancers/robotraderguy)
- 🔗 LinkedIn: [tyler-potts](https://www.linkedin.com/in/tyler-potts-022b6573/)

---

## 📄 License

MIT — the code from every video on the channel is free to use, modify, and learn
from. See [LICENSE](LICENSE).

---

<div align="center">

**Built with ❤️ (and directed AI) by RoboTraderGuy**

*I don't write the code — I direct it.*

</div>
