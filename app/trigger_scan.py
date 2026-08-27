"""Fire one scan, from the outside. This is what the schedule runs.

    python -m app.trigger_scan

**Why this exists rather than the cron job just running the scan itself.** A
Railway volume mounts to exactly ONE service. The run store lives on that
volume and the web service owns it, so a second service running the scan
in-process would have no database to write to — it would either fail or,
worse, quietly write to its own throwaway copy and look like it worked.

So the scheduled job calls the web service's own scan endpoint. That is also
the rule the deploy brief asks for: a scheduled run, a manual run and an
on-camera run are then the same code path, and a scheduled run cannot behave
differently from one that was tested.

Exit status is the contract with the scheduler: 0 means the scan ran, non-zero
means it did not. A scheduled job that finishes and exits reports as "stopped",
which reads like a crash — read the STATUS, not the word.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import time
import urllib.error
import urllib.request

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
log = logging.getLogger("trigger")

#: How long to allow. A whole-market scan is seconds; the local engine over a
#: few hundred symbols is minutes. Sized to the slow case, not padded further:
#: a trigger with no bound does not fail, it hangs, and a hung scheduled job
#: looks exactly like one that is merely slow.
TIMEOUT_SECONDS = 900


def base_url() -> str:
    """Where the web service lives.

    One setting, `SCAN_TRIGGER_URL`, rather than a set of pieces to assemble a
    URL from. On Railway point it at the web service's PRIVATE address so the
    request never leaves the project; anywhere else, its public address. It
    falls back to `DASHBOARD_URL` (the app already knows that one) and then to
    a local default, so nothing has to be configured just to run it by hand.
    """
    for key in ("SCAN_TRIGGER_URL", "DASHBOARD_URL"):
        value = os.environ.get(key, "").strip().rstrip("/")
        if value:
            return value
    return "http://127.0.0.1:8000"


def main() -> int:
    url = f"{base_url()}/api/scan"
    log.info("triggering a scan: POST %s", url)
    started = time.time()

    request = urllib.request.Request(url, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            payload = json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:600]
        if exc.code == 409:
            # Not a failure: something else is already scanning, and running two
            # would race on the store and hammer a free data source for nothing.
            log.warning("a scan was already running; this trigger did nothing (409)")
            return 0
        log.error("the app refused the trigger: HTTP %s — %s", exc.code, detail)
        return 1
    except urllib.error.URLError as exc:
        log.error(
            "could not reach the app at %s: %s. The scheduled scan did NOT run.",
            url, exc.reason,
        )
        return 1
    except Exception as exc:  # noqa: BLE001 - the scheduler only sees the status
        log.error("trigger failed: %s: %s", type(exc).__name__, exc)
        return 1

    elapsed = time.time() - started
    log.info(
        "scan finished in %.1fs — run %s, status %s, %s candidate(s) on the shortlist",
        elapsed,
        payload.get("run_id", "?"),
        payload.get("status", "?"),
        payload.get("shortlist_count", "?"),
    )
    # A failed or partial scan still RAN and still recorded a row and an email,
    # so the trigger did its job. The run's own status is where that verdict
    # lives, not in this exit code.
    return 0


if __name__ == "__main__":
    sys.exit(main())
