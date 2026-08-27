"""Send a test email, from the command line.

    python -m app.send_test

Sends the LATEST run's email to the current delivery address immediately and
reports the mail server's answer, so delivery can be proven without waiting for
morning.

This and the Settings page's send-test button are **one code path**
(`mailer.send_test`) — the command is not a second implementation that could
drift from the button and pass while the button fails.

It overrides the one-successful-send-per-run guard on purpose, and says so:
the point is to be able to retake the shot of the phone buzzing at no cost.
"""

from __future__ import annotations

import logging
import sys

from app import store
from app.config import settings
from app.mailer import MailNotConfigured, SendFailed, is_configured, mask, send_test

logging.basicConfig(level=logging.INFO, format="%(levelname)-7s %(message)s")


def main() -> int:
    store.initialise()

    ok, why = is_configured()
    print(f"Mail host:  {settings.smtp_host}:{settings.smtp_port}")
    print(f"Sending as: {mask(settings.smtp_username)}")
    print(f"Sending to: {mask(store.get_settings().email_to)}")
    print()

    if not ok:
        # Not an exception: this is the ordinary state before the .env is
        # filled in, and it deserves an answer rather than a stack trace.
        print(f"Cannot send yet: {why}")
        return 1

    try:
        run_id, recipient, how = send_test()
    except MailNotConfigured as exc:
        print(f"Cannot send: {exc}")
        return 1
    except SendFailed as exc:
        # The server's own words, verbatim. A summarised "auth failed" throws
        # away the one thing that names the actual problem.
        print("SEND FAILED.")
        print(f"  {exc}")
        return 1

    print(f"Sent run {run_id} to {recipient} via {how}.")
    print("Check the inbox - it is a test send, so it went out even if that run had already been emailed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
