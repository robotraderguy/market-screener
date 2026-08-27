# Deploy and Push Gotchas

Failures that happen at the moment of deploying, and how to tell them apart. Read when a push is refused, a deploy appears to succeed but the change is not live, or a restart behaves oddly.

## Contents

- A service worker's CACHE_VERSION must not be a hand-maintained constant
- "Repository not found" on push is usually the WRONG ACCOUNT, not a missing repo
- A logged-in platform CLI does NOT mean git can push to its remote
- Confirm what is actually DEPLOYED, not just what was pushed
- A failed push can HALF-LAND — re-check the release list before re-pushing blind
- A VARIABLE change restarts the app — treat it exactly like a deploy
- A scheduled worker that EXITS on purpose reports as "crashed" — check the exit status
- Auto-deploy means a DOCS-ONLY push restarts the running app

## A service worker's CACHE_VERSION must not be a hand-maintained constant

The standard PWA template ships `const CACHE_VERSION = "app-v1"` with a comment saying
to bump it on deploy. Nobody ever bumps it. The consequences are silent and severe:

- Everything precached **cache-first** (the stylesheet, the app scripts, the offline
  shell) is served from the old cache **forever**. Shipped CSS/JS never reaches a client
  that has the worker installed — you fix a bug, deploy it, and the user still sees the
  old behavior with no error anywhere.
- The precached **offline page** keeps rendering a long-gone layout: an old navbar with
  links that were since removed or re-gated, a pre-fix footer. It looks like a live bug
  in current code, and you will go looking for it in the current templates.

Derive the version from CONTENT instead, and serve the worker through a route rather
than as a static file:

- Hash the bytes of every precached asset AND every template the precached pages are
  rendered from (the offline shell's base/navbar/footer count — that omission is exactly
  how a stale shell survives). Stamp that hash over the file's placeholder at serve time
  with a regex, so the file stays valid JavaScript standalone.
- Serve the worker `no-cache, no-store, must-revalidate`. A cached WORKER can never
  learn its own new version, so the cache could never self-heal.
- Keep `skipWaiting()` + `clients.claim()` so the new worker takes over immediately
  rather than after every tab closes.

Test it by editing a precached file and asserting the served version changes — and that
reverting restores it, proving the version tracks content rather than mtime.

**Symptom to recognize:** a page rendering UI that no longer exists in the templates,
while the same route rendered server-side is correct. That is a stale precache, not a
template bug. Confirm by requesting the route with the test client before hunting.

## "Repository not found" on push is usually the WRONG ACCOUNT, not a missing repo

When a machine has more than one account for a git host, `git push` can fail with
`remote: Repository not found` even though the repository exists and the user has access. The
credential helper (Git Credential Manager on Windows) caches ONE credential per host and hands it to
every push regardless of which account owns the remote. A repo under an organization the cached
account cannot see is then reported as missing rather than forbidden.

Recognize it by the mismatch: the CLI can see the repo while git cannot.

```bash
gh auth status                       # lists every authenticated account
gh repo view <owner>/<repo>          # succeeds under the right account, 404s under the wrong one
```

Fix it **repo-locally** so other projects on the machine are untouched:

```bash
git config --local credential.https://github.com.helper ""
git config --local --add credential.https://github.com.helper "!gh auth git-credential"
```

Switching the CLI's active account (`gh auth switch -u <user>`) is what makes that helper hand over
the right token; note that this part IS global, though it affects only CLI commands, not git's own
credential lookup. Prefer the repo-local helper over editing the global or system config.

## A logged-in platform CLI does NOT mean git can push to its remote

The two authenticate separately. The platform CLI's own whoami can return the right account while
a `git push` to its remote fails with `Authentication failed` — the CLI holds its own session, and
git goes through the OS credential helper, which may hold nothing for that host.

The rescue is not a re-login; it is knowing what the password field wants. **A platform git remote
takes an API TOKEN as the password, and ignores the username.** A person typing their account
password at the prompt will fail no matter how many times they retry, which is exactly the loop this
note exists to short-circuit. Any of these work:

```bash
git push "https://x:$(<cli> auth:token)@<platform-git-host>/<app>.git" main   # one-shot, no prompt
```

Two things worth saying out loud when this happens:

- **A failed push sent nothing.** Reassure before diagnosing — someone unsure what they typed
  usually assumes a half-broken deploy exists.
- **Verify by the REMOTE ref, not the push output.** `git ls-remote --heads <remote>` succeeding at
  all proves the credentials now work, and comparing its SHA to local HEAD proves whether the code
  actually arrived — a prompt answered mid-command can succeed after the visible error text.

Transient `Recv failure: Connection was reset` on a platform git host is worth ONE plain retry
before investigating; it is not an auth problem and not a repo problem.

## Confirm what is actually DEPLOYED, not just what was pushed

Pushing to the source host and deploying are separate events unless the platform is wired for
automatic deploys. A repo carrying both an `origin` and a platform remote will happily accept a push
to `origin` while production keeps running an older commit, and nothing reports a problem.

Check the platform's own release list and compare the commit it names against local `HEAD` before
claiming anything is live. A local platform-remote ref is not evidence — it only moves when that
remote is fetched or pushed, so it can sit many commits behind what is really running.

## A failed push can HALF-LAND — re-check the release list before re-pushing blind

A `git push` to the platform remote that dies mid-transfer (`Recv failure: Connection was reset`,
a broken pipe, a dropped VPN) has not necessarily failed on the far side. The receive hook can have
already accepted the objects and started a build, so the retry produces a SECOND release from the
SAME commit and the version number jumps by two. The platform hints at this with a
"duplicate build version" style warning that is easy to read as a branch-naming complaint.

- **After any push error, check the release list before retrying** — if the top release already
  names the commit being pushed, the deploy landed and a retry only burns a build slot.
- **Retrying is safe when it does duplicate**: same commit, same slug, so the extra release is
  cosmetic. Do not try to "undo" it.
- **Report the real release number**, not the one predicted by incrementing. A summary claiming the
  version that a duplicate skipped past will not match what the dashboard shows, and the next
  session's handoff inherits the wrong number.
- Confirm the service restarted against the release timestamp afterward, per the section above — a
  duplicated release still has to show the service up on the new version.

## A VARIABLE change restarts the app — treat it exactly like a deploy

Setting or updating an environment variable on the host cycles the service. On a system with
sensitive windows this is indistinguishable from pushing code, and it is easy to fire off casually
because it feels like editing a setting rather than shipping.

- **Apply the same timing rules as a deploy.** If deploys are barred during a live session, config
  var changes are too.
- **Check the post-session jobs as well as the session itself.** A daily report or reconciliation
  that runs shortly after close is just as interruptible; confirm it has already completed (read
  its recorded completion timestamp) before changing anything.
- **Never echo the value.** Read the secret from the environment file and PATCH it programmatically,
  printing only lengths, a match/no-match comparison, and the resulting status code.
- **Confirm the service came back.** After the change, check the host's own status and assert the
  service is running — a restart that fails leaves the app down with no error in the app's own
  logs, because the app never got far enough to write one.

## A scheduled worker that EXITS on purpose reports as "crashed" — check the exit status

Many trading and batch workers are written to run only inside a daily window: the entry point
computes a `should_run` flag once at startup and, outside the window, the loop never arms and the
process returns. Restart such a worker after its window has passed and the platform dashboard shows
it as **crashed**, because a process that exits is a crashed process as far as the platform is
concerned — it has no way to tell a deliberate exit from a fatal one.

That word is the trap. It appears at exactly the moment a deploy has just gone out, so it reads as
"the release broke the worker" and invites a rollback of a release that is fine.

- **Read the exit STATUS, not the state word.** `Process exited with status 0` is a clean,
  deliberate exit; a genuine failure exits non-zero or leaves a traceback above the exit line.
- **Confirm the schedule that brings it back.** A worker like this depends on something external
  restarting it for the next session — the host's scheduler, a cron job, or the platform's own
  restart backoff. Verify that thing exists and that its window covers the next session, otherwise
  a post-window deploy silently parks the worker until someone notices.
- **A clean boot then exit is still useful evidence:** it proves the new code imports and starts on
  the deployed runtime, which is most of what a post-deploy smoke check is looking for.

## Auto-deploy means a DOCS-ONLY push restarts the running app

When the platform is wired to auto-deploy from a branch, EVERY push to that branch ships a release
and restarts the service — including a push that touches only tests, documentation, or tooling that
the running code never imports. The commit feels inert, so it gets made casually, at any hour.

On a system with sensitive windows (a live trading session, a batch job, a scheduled report) that
restart is indistinguishable from deploying code, and it lands wherever the timing happens to fall.

- Treat a push to the deploy branch as a deploy regardless of what it contains, and apply whatever
  timing rule governs deploys.
- If housekeeping commits need to be freely pushable, that is an argument for a non-deploying
  branch or for turning auto-deploy off — not for assuming a docs commit is safe.
