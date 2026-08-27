# Environment variables and the README deploy section

Supporting material for `/skill-deploy-cloud`. The skill itself carries the
deploy steps; this file holds the two things that are long enough to be in the
way there — the variable catalogue and the README template.

## Contents

- Auto-deploy from GitHub
- Environment variables reference
- README deploy instructions

---

## Auto-deploy from GitHub

Railway deploys from the repo directly — connect the GitHub repo to the service
and every push to the deploy branch builds and releases. **There is no workflow
file to write**, and adding one is how a project ends up deploying twice per
push.

Two consequences worth stating out loud, because neither is visible in the push
output:

- **A push is a release.** Nothing in `git push` mentions a deploy, so a change
  pushed "just to save it" ships. If work needs saving without shipping, push a
  branch the host does not watch.
- **A docs-only push still restarts the app.** The host does not read the diff;
  a README fix rebuilds and restarts exactly like a code change, interrupting
  anything in flight. Harmless most of the time, and not harmless at all a
  minute before the scheduled run.

If the CLI is used instead, the same rule applies to it: an upload from the
working directory releases whatever is in that directory, including changes not
committed anywhere.

---

## Environment variables reference

Every key here lives in `.env` locally and in the host's variables in
production. `.env.example` is the catalogue: it lists every key with an empty
value, and it is the thing that tells somebody what the app needs.

| Category | What it covers |
|---|---|
| **Mail** | the host, port, account and app password the app sends with, plus the address it delivers to |
| **Data source** | credentials for whatever the app reads, where the source needs them |
| **Storage** | the database file path — pointed at the volume mount in production, a local file otherwise |
| **Application** | the app's own settings and thresholds, and any base URL it builds links from |
| **Host-provided** | `PORT`, and the volume mount path — set by the platform, never by you |

Rules that hold for all of them:

- **The host-provided ones are read, never written.** Setting `PORT` yourself
  overrides the value the platform assigned and the service becomes
  unreachable — with a health check timeout as the only symptom.
- **A secret goes in the host's variables, never in the repo**, and never in a
  committed example file. `.env.example` carries the KEY and an empty value.
- **A missing variable should fail loudly at startup**, naming the key. A
  default quietly substituted for a missing credential produces a run that
  looks healthy and does the wrong thing.
- **Changing a variable redeploys the app.** Treat it as a deploy, not an edit.

Generate any secret key with the standard library rather than by inventing one:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

---

## README deploy instructions

The README's deploy section answers what somebody needs to run this themselves.
Keep it to these five headings:

```markdown
## Deployment

Deployed on Railway.

### Prerequisites

- A Railway account
- A GitHub repo the service deploys from

### Environment variables

Set every key from `.env.example` in the service's variables. Nothing is
optional; the app refuses to start without them.

### Storage

The database is a single SQLite file on a Railway volume. It must be a volume
and not the container filesystem — a container is replaced on every deploy, so
anything written beside the code is discarded when the app ships.

### Schedule

The daily run fires on a cron schedule, expressed in UTC. The comment beside
the expression states the US-Eastern time it corresponds to, and that
US daylight saving shifts it by an hour twice a year.

### Verifying

The deploy is done when the health endpoint answers, a scheduled run has
written a row, and the mail arrived — not when the build goes green.
```

Fill the real values in; do not ship the template with placeholders in it.

# END
