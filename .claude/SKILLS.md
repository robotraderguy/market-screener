# Skills Reference

9 slash-command skills ship with this project. Each one's full text is in its
own `SKILL.md` — the tables below are a one-line summary for navigation.

**The skills are the specification.** This project is built by giving short,
plain-English direction — usually just the slash command — and letting the skill
supply the requirements. There is no separate requirements document, and you are
not expected to paste one.

| Category | Skills |
|----------|--------|
| Session & machine setup | 3 |
| Building the app | 4 |
| Vendor tooling | 2 |

> **Order is not implied by this file.** These are grouped by what they do, not
> by when to run them. The build happens one piece at a time, and the person
> driving it says what comes next.

---

## Personal vs vendor — read this before editing any of them

| Kind | How to tell | Rule |
|------|-------------|------|
| **Personal** | a `> **Personal skill**` note directly under the heading | carries this project's spec; improving it is encouraged |
| **Vendor** | no such note (and usually a `LICENSE` file) | leave **byte-identical** — never add project details |

Vendor skills stay pristine so an upstream update drops in cleanly. When a step
needs a vendor skill *and* this project's details, the details live in a personal
companion skill and the two are invoked together — that's exactly how the
dashboard is built.

Don't infer the kind from anything else. In particular, **"it has a Local
adaptations section" is not the test** — that inference has already caused
personal skills to be mistaken for vendor. If a skill has no marker and no
LICENSE, say so rather than guessing.

---

## Session & machine setup

| Skill | Command | Kind | Description |
|-------|---------|------|-------------|
| **init** | `/skill-init` | personal | Load the context for this project at the start of a session — what's being built, how it gets built, which branch you're on, and the rules that apply. Switches to the build branch when needed. |
| **install** | `/skill-install` | personal | *"Some stranger from YouTube told me it was safe to install this stuff on my computer."* Reviews the `install/` bootstrap scripts for anything malicious, explains them in plain English, and only then runs them. Once per machine. |
| **end** | `/skill-end` | personal | Close a session cleanly — fold what was learned back into the responsible skill so the next build starts smarter. Also the skill to reach for the moment something goes wrong mid-build: teach the lesson, then rebuild. |

## Building the app

| Skill | Command | Kind | Description |
|-------|---------|------|-------------|
| **screener** | `/skill-screener` | personal | The heart of it: the scan that reads the active universe (three ship — Default, S&P 500, Nasdaq-100) off a free data feed, runs three filter families — volume surge, price vs its long moving average, an RSI band — ranks what passes, and records every run so a morning can be inspected after the fact. |
| **email** | `/skill-email` | personal | The delivery: one formatted message per scan, the shortlist as a table, sent to the owner over free SMTP — with the accounting that guarantees a morning never sends twice and a failure never hides. |
| **dashboard** | `/skill-dashboard` | personal | Five screens: the Scan view where today's shortlist sits with the evidence under every row, the run History, and the three that make it a tool rather than a demo — a Universe page managing multiple watchlists with one active, a Filters tuning page, and Settings (delivery address, test send, health). Invoke **together with** the design skill below. |
| **deploy-cloud** | `/skill-deploy-cloud` | personal | Getting it onto Railway with the daily pre-market schedule — and proving the schedule actually fired from the host's own logs, not just that the pages load. |

## Vendor tooling

| Skill | Command | Kind | Description |
|-------|---------|------|-------------|
| **high-end-visual-design** | `/high-end-visual-design` | **vendor** | Visual direction, from the **taste-skill** suite: the restrained, editorial, "expensive" look — right for a page read with coffee at 6 a.m. Supplies the look while `skill-dashboard` supplies the brief. A different design skill from videos 1 and 2, on purpose: the build is the content, the look is the variety. |
| **creator** | `/skill-creator` | **vendor** | The tooling used to write and maintain the personal skills above. Not part of building this app. |

---

## Related

- `.env.example` — **the secrets and the seeds.** The mail credentials and the
  schedule live there for good; the universe, thresholds, shortlist size and
  delivery address are only SEEDED from it — after first run they live in the
  app and are edited on its own pages.
- `install/` — the bootstrap scripts `skill-install` reads before running. They
  install a comprehensive tool set, but every project asks for **only the tags it
  needs**; see that skill's "Local adaptations" section.
- This app **reads** the market; it never trades it. It holds no broker
  credentials, places no orders, and its output is candidates for the owner's
  own research — not financial advice, and never presented as a recommendation.

# END
