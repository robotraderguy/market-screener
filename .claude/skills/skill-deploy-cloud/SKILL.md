---
name: skill-deploy-cloud
description: Deploy this project to the cloud — Railway, plus the daily pre-market schedule that makes it a morning screener rather than a script. Use when deploying, scheduling the daily scan, configuring the host, or auditing deployment completeness.
---

# Cloud Deploy

> **Personal skill** — written for this project. Its requirements are part of
> the build, and folding lessons back into it is encouraged.

Gets this build running on Railway and puts it on a schedule. **Railway is the
only host this skill covers** — it is the one this project deploys to, and a
skill carrying steps for hosts the build never touches is a skill you have to
read past to find the ones that apply.

## Local adaptations (this project)

**With no arguments, `/skill-deploy-cloud` deploys THIS project to Railway
and schedules the daily scan** — the sections below override the generic
platform steps wherever they disagree.

- **Host: Railway.** The paid hobby tier, deliberately — a free tier that
  sleeps misses the morning run, and a screener that only runs when someone
  woke it is not the thing the build promises. Deploy from the GitHub repo
  (Railway's own GitHub integration) or the `railway` CLI, whichever the
  session already has authenticated; say which was used.
- **One web service** runs the FastAPI app (uvicorn, reading `PORT` from the
  environment — Railway assigns it).
- **The schedule is the deliverable.** The daily scan fires on a cron
  schedule **before the US market opens, every weekday**. Two rules:
  - The schedule is expressed in the host's clock, which is **UTC** —
    convert from US-Eastern and SAY the conversion out loud in the config
    comment, including that US daylight-saving shifts it an hour twice a
    year (an acceptable, named limitation of a fixed UTC cron; do not build
    timezone machinery to fix it).
  - The scheduled job triggers the app's own scan endpoint (or invokes the
    scan command) — one code path for scheduled, on-camera, and manual runs,
    so a scheduled run can never behave differently from a tested one.
- **The run store must survive deploys.** The SQLite file lives on a Railway
  **volume**, not in the ephemeral filesystem — a deploy that wipes the run
  history silently breaks the History page and the never-send-twice rule.
- **Secrets go in Railway's environment settings**, never in the repo:
  the mail host/account/app password, the delivery address, filter
  thresholds. `.env.example` stays the catalogue of what must be set.
- **Prove the schedule fired from the host's own evidence** — the deploy is
  not done when the app is up; it is done when a scheduled (or
  schedule-path-triggered) run has written a run row and the email arrived,
  with the host's logs showing the trigger. "It should fire tomorrow" is not
  a verification.
- **Railway services cannot open outbound SMTP connections.** Ports 25, 465
  and 587 are blocked for services regardless of plan tier, region, or static
  outbound IP, while HTTPS to the same hosts works normally. It is platform
  policy, not a misconfiguration, and no code change routes around it. **A
  build that emails must therefore deliver over an HTTPS API on this host** —
  decide that before wiring SMTP credentials, not after the first send fails.
- **A Railway SANDBOX is not a Railway SERVICE.** Sandboxes have unrestricted
  networking; services are filtered. A probe from a sandbox proves nothing
  about what a service can reach, and treating the two as equivalent produces a
  confident, wrong conclusion. Probe from the service itself — a temporary
  variable pointed at a different host, and reading which ERROR comes back, is
  enough.
- Health: the app's own health endpoint answers on the deployed URL; check
  it after every deploy.

---

# Step 0: Assess what already exists

Before creating anything, survey the repo:

```
Glob: Procfile
Glob: railway.json
Glob: railway.toml
Glob: nixpacks.toml
Glob: .python-version
Glob: requirements.txt
Glob: Dockerfile
Glob: .dockerignore
```

Read whatever is there. Then read the app's entry point to establish three
things the deploy depends on:

- how the web server starts, and what the ASGI app object is called (the start
  command names it),
- whether anything runs on a schedule separately from the web service,
- how `PORT` is read.

## THE REPO YOU CREATE SHIPS ON `main` -- NEVER ON THE LAUNCHPAD'S BRANCH

**Before creating the remote, rename the local branch to `main`.** A build that
began by cloning a teaching repo is sitting on THAT repo's branch, and pushing
without renaming carries the name across into a repo where it is now a lie.

The failure is quiet and it looks like this. A companion repo publishes its
launchpad on a branch called `start` -- correct there, because it means "the
state you begin from", and a sibling `main` holds the finished build. A viewer
clones it, works on that checkout, and reaches the deploy step. This skill runs
`gh repo create` and pushes. The new repo now has ONE branch, called `start`,
containing a complete application: the broker module, the copier, the web app,
the Procfile, the templates. Nothing errors. GitHub sets that branch as the
default because it is the only one. Anyone opening the repo -- including the
person who built it, months later -- sees a finished project whose only branch
announces that it has not been started.

`start` only ever means something IN CONTRAST to `main`. A repo shipping a
single branch names it `main`, whatever the checkout happened to be called.

```bash
git branch -M main                    # BEFORE gh repo create
gh repo create <name> --private --source=. --remote=origin --push
```

If the remote already exists with the wrong name:

```bash
git branch -m start main
git push -u origin main
gh api -X PATCH repos/<owner>/<repo> -f default_branch=main
git push origin --delete start
```

Two related points:

- **Check the branch before you push, not after.** `git branch --show-current`
  costs nothing, and after the push the fix is a rename plus a default-branch
  change plus a delete, on a remote somebody may already have cloned.
- **This is not specific to one teaching repo.** Any workflow that starts from
  a template, a scaffold, or a clone can carry a stale branch name into the
  artifact. The rule is that the branch is named for what the repo CONTAINS,
  not for where the working copy came from.


## ASK WHERE THE REPO GOES -- never infer it

**The destination of a new repo is the user's decision and cannot be derived from
the machine.** Which account, which name, public or private, a new repo or a
branch on an existing one: none of that is visible in the working tree, and
guessing wrong pushes code somewhere it does not belong -- occasionally somewhere
public.

Two specific traps:

- **A cloned repo's `origin` belongs to wherever it was cloned FROM.** That may be
  the user's own repo, a template they do not own, or a teaching repo. Do not push
  to it, and do not rename it away on the assumption it is a stranger's.
- **The CLI's ACTIVE account is not "who the user is".** `gh auth status` lists
  every authenticated account and the active one is merely whichever was used
  last. A repo returning `READ` permission means THE WRONG ACCOUNT IS ACTIVE, not
  that the repo belongs to somebody else. Read all of `gh auth status` before
  concluding anything about ownership; `gh auth switch -u <user>` selects the
  right one.

Ask, in one question, before creating anything.

## Pre-Work Interview

Before executing any add/create/build mode, check if genuine ambiguities exist that would materially change the output. If so, ask them upfront in a single message. Rules:
- Only ask questions whose answers change what gets generated (not questions answerable from the codebase, arguments, or context)
- Audit/remove modes do NOT need interviews -- just scan and report
- If more than 5 questions, write them to `client_resources/` as a txt file instead of dumping in the terminal
- If zero ambiguities exist, skip the interview and proceed directly

---

# Railway Deployment

Railway builds from the repo with Nixpacks — it detects Python, installs
`requirements.txt`, and runs a start command. There is no buildpack manifest to
write and no `runtime.txt`; the pieces below are the whole configuration.

## Step 1: Pin the Python version

Create `.python-version` with the major.minor the build targets:

```
3.13
```

Nixpacks reads this and provisions that interpreter. Without it you inherit
whatever default the builder currently ships, which is how a build that worked
last month stops working after somebody else's upgrade. Pin it, and keep the
pin the same as the floor `/skill-install` enforces locally — if those two ever
disagree, the machine that built it and the machine that runs it are running
different Pythons.

## Step 2: Write the start command

The start command runs the ASGI app under uvicorn, binding the port Railway
assigns:

```
uvicorn <module>:<app object> --host 0.0.0.0 --port $PORT
```

**Rules:**

- `--host 0.0.0.0`, never `127.0.0.1`. A container binding loopback answers
  only itself, and the symptom at the far end is a health check that times out
  rather than an error that names the cause.
- `$PORT` comes from the environment and is assigned per deploy — never
  hardcode it, and never assume it matches the local default.
- The module path and app object must match what the code actually defines.
- **No gunicorn.** It is a WSGI server; this build is ASGI. Adding it installs a
  dependency nothing runs.

Put it wherever the project already keeps it — a `Procfile` (Railway honours
one) or the service's start-command setting. Whichever you choose, say which,
because the other place then reads as unconfigured to the next person.

## Step 3: Audit requirements.txt

Every third-party import in the codebase appears here, and nothing else does.

```
Grep: pattern="^import |^from " path=. type=py glob="!tests/*"
```

Cross-reference the third-party names (excluding the standard library —
`sqlite3` among them, which is why the database needs no entry) against the
file, and check both directions:

- **Missing:** an import with no requirement fails at run time on the host, not
  at build time, so it surfaces as a crashed deploy rather than a failed build.
- **Unused:** a requirement nothing imports still gets resolved and installed,
  and a dead dependency with tight transitive pins can wreck the whole resolve
  (see the build gotchas below).
- **Dev-only packages do not belong here** — test runners, formatters, linters.
- **Nothing OS-specific.** A Windows-only package in the list fails the build on
  a Linux container.

Use ranges (`>=X,<Y`) rather than exact pins for the ordinary packages, so a
patch release is not a deploy blocker.

## Step 4: Verify PORT handling

The app must read `PORT` from the environment, with a local default:

```python
port = int(os.environ.get("PORT", 8000))
```

Rules:

- Read it from the environment. Railway assigns it per deploy.
- The default is for local development only — in production the start command
  passes the real one.

## Step 5: Give the run store a volume

**The SQLite file must live on a Railway volume, not in the container
filesystem.** A container is replaced on every deploy, so a database written
beside the code is silently discarded each time the app ships — and the failure
is invisible: the app starts cleanly, the History page is simply empty and the
never-send-twice rule has nothing to check against.

- Attach a volume to the service and note its mount path.
- Point the database path at that mount — read it from the environment rather
  than hardcoding it, so local runs keep using a local file.
- **Verify it survived**, by writing a row, deploying again, and confirming the
  row is still there. Nothing else proves it.

## Step 6: Set the environment variables

Every secret and every setting goes in Railway's variables for the service —
never in the repo. `.env.example` stays the catalogue of what must be set, and
the deploy is not configured until every key in it has a value on the host.

`.gitignore` must include `.env`. The real `.env` is never committed.

## Step 7: Schedule the daily run

The schedule is the deliverable, and its rules are in **Local adaptations**
above: a weekday cron before the US open, written in UTC with the conversion
stated in a comment, triggering the app's own scan path so a scheduled run
cannot behave differently from a tested one.

**A scheduled job that finishes is not a crash.** A process that does its work
and exits reports a stopped state, which reads like a failure in the logs.
Check the exit status before treating it as one.

## Step 8: Update the README

Add a deployment section: what the service is, what variables it needs, where
the volume mounts, and when the schedule fires. See
**references/cicd-and-env-vars.md** for the variable reference and the README
template.

---

# Verifying the deploy

**"Build succeeded" is not "the change is live", and "the app is up" is not
"the deploy is done."** Three checks, in order:

1. The health endpoint answers on the deployed URL.
2. The artifact is the one you meant — fetch the public URL and assert on the
   actual content, not on the build log.
3. **The schedule has fired**, evidenced by the host's own logs plus the row it
   wrote and the mail that arrived. "It should fire tomorrow" is not a
   verification; that rule is in Local adaptations and it is the one most often
   skipped.

---

# Edit Mode

Modify an existing deployment:

- **Start command / process** — update the Procfile or the service's start
  command, and keep the two from disagreeing.
- **Python version** — edit `.python-version`; this is a rebuild, not a
  restart.
- **Variables** — change them on the service. **A variable change redeploys the
  app**: it is not a free edit, and it interrupts a run in flight exactly like a
  deploy does. Treat it as one.
- **Schedule** — change the cron expression, and re-state the UTC conversion in
  the comment beside it.
- **Volume** — changing a mount path orphans the data at the old path. Move the
  file deliberately; do not assume the platform follows.

Then run the audit checklist.

# Audit Mode

| Item | Check | Fix |
|---|---|---|
| **Start command** | Exists, names a real app object, binds `0.0.0.0` and `$PORT` | Create or fix |
| **.python-version** | Exists, matches the floor `/skill-install` enforces | Create or align |
| **requirements.txt** | Every import covered, nothing unused, no dev-only or OS-specific packages | Add / remove |
| **PORT handling** | Read from the environment with a local default | Add if missing |
| **Volume** | Attached, and the database path points at the mount | Attach / repoint |
| **Variables** | Every key in `.env.example` has a value on the host | Set the missing ones |
| **.gitignore** | Includes `.env`, and `.env` is not tracked | Add / untrack |
| **Schedule** | Exists, weekday, UTC, conversion stated, triggers the app's own scan path | Create or fix |
| **Health endpoint** | Answers on the deployed URL | Fix |
| **Schedule evidence** | A scheduled run has actually written a row and sent mail | Wait for / trigger and verify |
| **README** | Has a deployment section describing all of the above | Add if missing |

# Remove Mode

1. Delete the Railway configuration the project added: `railway.json` /
   `railway.toml` / `nixpacks.toml`, and the `Procfile` if it exists only for
   the host.
2. Remove host-specific variable references from the code.
3. Remove the deployment section from the README.
4. **Do NOT delete** `.python-version`, `requirements.txt`, `.env` or
   `.gitignore` — those are the project's, not the host's.
5. Deleting the config does not delete the app, the volume, or the schedule.
   Those are removed at the host, and the volume holds the only copy of the run
   history — confirm before destroying it.

---

# Platform CLI gotchas

- **Creating a service with a repo flag can record the repo WITHOUT registering
  the deploy webhook.** The CLI then displays the repo on the service, and a first
  build may even succeed, while pushes silently never deploy — the worst shape of
  failure, because everything looks connected. Verify the trigger exists rather
  than trusting the display, and re-connect the source explicitly if it does not.
  A push that produces no new deployment is the tell.
- **A CLI several major versions behind fails in ways that look like your fault.**
  An authentication call answering `404` is the signature: the command is correct
  and the endpoint it targets no longer exists. Compare the installed version
  against the current one before debugging credentials.
- **A tool installed by one package manager shadows the one the bootstrap would
  install.** The presence check passes, the version is years old, and nothing
  reports a problem. When a CLI misbehaves, check WHERE it came from as well as
  which version it is.
- **Git Bash rewrites arguments that look like absolute paths.** A container mount
  path such as `/data` becomes a Windows path before the CLI ever sees it, and the
  error blames the value you passed. Prefix with `MSYS_NO_PATHCONV=1`, or use a
  shell that does not translate.

# Python build gotchas (source-build failures on the platform)

- **A newer Python (e.g. 3.13) can break a pinned scientific stack.** A pin like `numpy<2` has no
  wheels for the newest interpreter, so pip builds from source and fails (classic tell:
  `ModuleNotFoundError: No module named 'pkg_resources'` while building numpy/pandas). Fix by moving
  the stack to the wheeled major (numpy 2) and swapping any incompatible library for a maintained
  fork — not by downgrading the runtime.
- **A dead dependency with tight transitive pins can wreck the whole resolve.** An unused/old SDK
  that pins `urllib3<2` / `websockets<11` (etc.) forces pip to backtrack every other package,
  sometimes all the way to an ancient source-only version of a core lib that then fails to build.
  Remove deps the code no longer imports, and pin the core scientific libs to a known wheeled
  version so the resolver can't wander.
- **Trust the DEPLOY target's resolved versions, not your local env.** A conda/Anaconda dev box can
  supply a wheel (or a patched build) that plain `pip` on the build server cannot — diagnose against
  what pip resolves for the target platform/Python, not what merely imports locally.
---

# Push-to-deploy gotchas (when a push IS the deploy)

Once the host watches the repo, **`git push` is a production deploy, not a backup** — whether the
remote is the platform itself or a GitHub repo the platform auto-deploys from. The second shape is
the easier one to forget, because the push looks like an ordinary push to an ordinary remote and
nothing in its output mentions a release. Three failure modes recur:

- **A multi-line commit message authored with the wrong shell's syntax corrupts the subject line.**
  A PowerShell here-string (`@'` … `'@`) passed through a POSIX shell is not a here-string — the
  leading `@` is read as the start of the message, so the deployed commit reads `@ Add the thing`.
  Use the syntax of the shell actually running the command (a `<<'EOF'` heredoc, or `-F -` with the
  message on stdin, for POSIX), and **read back `git log --oneline -1` before pushing.** A subject
  line is trivially fixed with `--amend` before the push and permanent in the deploy history after.
- **The first push can die mid-transfer with a connection reset.** `git push` is idempotent, so a
  plain retry is the correct response — nothing is half-deployed, because the platform only builds
  after it has received the full pack. Retry once before investigating; do not start diagnosing
  credentials or the remote URL on a single reset.
- **"Build succeeded" is not "the change is live."** The build log proves the slug compiled, not
  that the intended content renders. After the release, fetch the public URL and assert on the
  actual artifact (the new element is present, the copy changed, the endpoint answers). This costs
  one request and is the only step that distinguishes a deploy from a deploy that shipped the wrong
  thing.

Where the platform's commit-message policy forbids AI attribution, that policy applies to the
message that reaches the production remote — verify it on the amended commit, not the original.

# After Completing

- List every file created or modified.
- Show which variables still need setting on the host.
- Remind the user that `.env` is never committed.
- Suggest running it locally first, with the same start command.
- **Do NOT deploy.** Report what is ready and let the user decide — a deploy is
  theirs to authorise, every time.

## Deploy and push gotchas

The failures that bite at deploy time — a hand-maintained service-worker
CACHE_VERSION, "Repository not found" that is really the wrong account, a
logged-in CLI that still cannot push, confirming what is actually DEPLOYED
rather than pushed, a push that HALF-LANDS, a config-var change being a deploy,
a scheduled worker that exits on purpose reporting as "crashed", and auto-deploy
meaning a docs-only push restarts the running app — are in
`references/deploy-gotchas.md`. Read it whenever a deploy misbehaves.

## A push that dies with a connection reset is transport, not rejection

A deploy push can fail with `Recv failure: Connection was reset` (or a broken pipe) partway through
uploading a large slug. It reads like a refusal — a bad credential, a hook rejecting the push, a
protected branch — and sends the session checking auth and remotes. It is almost always the
transport dropping under a large upload.

The distinguishing tells:

- **A rejection names a reason** (`! [remote rejected]`, an auth prompt, a pre-receive hook
  message) and the remote has clearly decided something. A reset just stops.
- **Nothing changed on the remote.** The release list has no new entry, so a plain retry is safe
  and idempotent — it is not a partial deploy that needs unwinding.

Retry once before diagnosing anything. If it resets repeatedly, then look at slug size and the
network rather than at credentials. Confirm the outcome from the remote's own release feed (a
newly-released version) rather than from the push output alone, and check that the branch actually
advanced (`git log <remote>/<branch>..<branch>` should be empty) — a session that assumes the first
failure was final leaves work committed locally and believes it shipped.

# END
