"""Sending the morning email.

**This is the only module that reads the mail credentials**, and it reads them
from the environment and nowhere else. No web form touches them, no page can
show them, and the store never holds them. The delivery ADDRESS is different —
that is an ordinary editable setting and lives in the run store with the rest.

**Two transports, chosen by which credential exists** - not by a setting
somebody has to remember, and not by a switch that can be set wrong:

* `RESEND_API_KEY` present -> the message goes over an **HTTPS API**;
* otherwise -> **plain SMTP** with an app password.

SMTP was the original and only design, and it remains the better answer where
it works: it needs no account with anybody, and one message a day is nowhere
near the volume that justifies a delivery service. It stopped being sufficient
for one concrete reason, recorded here because the next person will ask:
**Railway services cannot open outbound SMTP connections.** Established by
elimination on 2026-08-23 - ports 587/465/25, two mail providers, two plans,
two regions and static-IP egress all blocked, while HTTPS to the same hosts
worked throughout. That is platform policy for services, not a
misconfiguration, and not something code can route around.

So the API is the fallback for hosts that block SMTP, and SMTP stays the
default everywhere else.

**One recipient, always: the owner.** A single address, no list, no CC. A
single-user build that can only ever mail one inbox cannot become a spam cannon
by misconfiguration, and that is a design decision rather than a limitation to
fix later.
"""

from __future__ import annotations

import logging
import smtplib
import socket
import ssl
from email.message import EmailMessage

import requests

from app import store
from app.config import settings
from app.email_message import html_body, subject_for, text_body
from app.models import DeliveryStatus, Run

log = logging.getLogger(__name__)

#: The conventional implicit-TLS submission port. Everything else is treated as
#: a submission port that upgrades with STARTTLS, which is what 587 wants.
IMPLICIT_TLS_PORT = 465

#: The HTTPS delivery endpoint. One POST, one message.
RESEND_ENDPOINT = "https://api.resend.com/emails"

SMTP = "smtp"
HTTPS_API = "resend"


def transport() -> str:
    """Which way a message goes out, derived rather than configured.

    A credential that exists is the intent: nobody sets an API key without
    wanting it used. Deriving it means there is no third setting that can
    disagree with the other two.
    """
    return HTTPS_API if settings.resend_api_key else SMTP


def _connect_ipv4(host: str, port: int, timeout: float) -> socket.socket:
    """Open a TCP connection over IPv4 only, naming every address it tried.

    **Why IPv4 is forced.** A container with no IPv6 route that tries an IPv6
    address fails with `Errno 101: Network is unreachable`. Python's
    `create_connection` walks every address DNS returns and re-raises only the
    LAST failure, so one unreachable IPv6 address hides whatever the IPv4
    attempt actually said — and the resulting message sends you looking at
    ports and TLS, which is where a whole afternoon goes.

    Observed live on Railway: outbound IPv6 is disabled by default, and both
    587 and 465 reported Errno 101.

    Restricting to IPv4 removes the ambiguity permanently. Mail hosts all
    publish A records, so nothing is lost, and the error below names each
    address with its own reason instead of collapsing them into one.
    """
    try:
        candidates = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
    except OSError as exc:
        raise OSError(f"could not resolve an IPv4 address for {host}: {exc}") from exc
    if not candidates:
        raise OSError(f"{host} published no IPv4 address")

    attempts: list[str] = []
    for family, socktype, proto, _canonical, address in candidates:
        sock = socket.socket(family, socktype, proto)
        try:
            sock.settimeout(timeout)
            sock.connect(address)
            log.info("connected to %s:%s over IPv4 (%s)", host, port, address[0])
            return sock
        except OSError as exc:
            attempts.append(f"{address[0]} -> {type(exc).__name__}: {exc}")
            sock.close()
    raise OSError("; ".join(attempts))


class _IPv4Mixin:
    """Make smtplib dial over IPv4.

    `SMTP_SSL._get_socket` calls `super()._get_socket(...)` and then wraps the
    result in TLS, so overriding it here fixes the implicit-TLS path too, and
    the hostname (not the address) is still what TLS verifies against.
    """

    def _get_socket(self, host, port, timeout):  # type: ignore[override]
        return _connect_ipv4(host, port, timeout)


class _SMTP(_IPv4Mixin, smtplib.SMTP):
    pass


class _SMTP_SSL(_IPv4Mixin, smtplib.SMTP_SSL):
    pass


class MailNotConfigured(RuntimeError):
    """The environment has no mail account to send from."""


class AlreadyDelivered(RuntimeError):
    """This run has already been emailed successfully."""


class SendFailed(RuntimeError):
    """The mail server refused. The reason carries its own words, verbatim."""


def mask(address: str) -> str:
    """`tw***@gmail.com`. Never log or show a delivery address in full."""
    if "@" not in address:
        return "***" if address else "(unset)"
    local, _, domain = address.partition("@")
    head = local[:2] if len(local) > 2 else local[:1]
    return f"{head}***@{domain}"


def is_configured() -> tuple[bool, str]:
    """Can this app send at all? Returns (yes/no, what is missing)."""
    if transport() == HTTPS_API:
        if not settings.mail_from:
            return False, "MAIL_FROM is not set - the API needs an address to send from"
    else:
        missing = [
            name
            for name, value in (
                ("SMTP_HOST", settings.smtp_host),
                ("SMTP_USERNAME", settings.smtp_username),
                ("SMTP_PASSWORD", settings.smtp_password),
            )
            if not value or value.startswith("your_") or value == "you@example.com"
        ]
        if missing:
            return False, (
                f"{', '.join(missing)} still needs filling in in .env. "
                f"SMTP_PASSWORD must be an app password from your mail provider, "
                f"not your account's own login."
            )
    try:
        recipient = store.get_settings().email_to
    except Exception as exc:  # noqa: BLE001
        # The store is not ready yet. Report it instead of raising: this
        # function is called while RENDERING the Settings page, and a page
        # that cannot answer "can we send?" must still draw.
        log.warning("could not read the delivery address: %s: %s", type(exc).__name__, exc)
        return False, (
            f"the run store could not be read, so the delivery address is unknown "
            f"({type(exc).__name__})"
        )
    if not recipient:
        return False, "no delivery address is set - set it on the Settings page"
    return True, ""


def _send_over_https(subject: str, html: str, text: str, recipient: str) -> str:
    """Hand one message to the delivery API. Returns how it went out.

    One POST over 443, which is the whole reason this path exists: a host that
    blocks SMTP still lets HTTPS through, and this app proves that every
    morning when it fetches its market data over the same port.

    The API key is read from the environment here and nowhere else, exactly
    like the SMTP password - no page can show it and no form can change it.
    """
    payload = {
        "from": settings.mail_from,
        "to": [recipient],
        "subject": subject,
        "html": html,
        "text": text,
    }
    try:
        response = requests.post(
            RESEND_ENDPOINT,
            json=payload,
            headers={"Authorization": f"Bearer {settings.resend_api_key}"},
            timeout=30,
        )
    except requests.RequestException as exc:
        raise SendFailed(
            f"could not reach the delivery API: {type(exc).__name__}: {exc}"
        ) from exc

    if response.status_code >= 400:
        # The API's own words, verbatim. A summarised failure throws away the
        # one thing that names the actual problem - most often a sending
        # address that is not verified, or a revoked key.
        raise SendFailed(
            f"the delivery API refused (HTTP {response.status_code}): "
            f"{response.text[:400]}"
        )

    message_id = ""
    try:
        message_id = response.json().get("id", "")
    except ValueError:
        pass
    log.info(
        "message sent to %s over the HTTPS API (id %s)", mask(recipient), message_id or "?"
    )
    suffix = f" (id {message_id})" if message_id else ""
    return f"the HTTPS delivery API{suffix}"


def send_message(subject: str, html: str, text: str, recipient: str) -> str:
    """Hand one message off for delivery. Returns a short description of how.

    Raises `SendFailed` carrying the server's own words. A summarised
    "auth failed" throws the answer away, and send failures are almost always
    configuration — wrong port, TLS mismatch, an app password that was revoked
    — which the server's actual text names and a summary does not.
    """
    if transport() == HTTPS_API:
        return _send_over_https(subject, html, text, recipient)

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = settings.smtp_username
    message["To"] = recipient
    # The plain-text part is set first and the HTML added as the alternative,
    # which is the order a mail client expects: it shows the richest part it
    # understands and falls back to the text for the ones that strip styling.
    message.set_content(text)
    message.add_alternative(html, subtype="html")

    host, port = settings.smtp_host, settings.smtp_port
    context = ssl.create_default_context()
    try:
        if port == IMPLICIT_TLS_PORT:
            with _SMTP_SSL(host, port, timeout=30, context=context) as server:
                server.login(settings.smtp_username, settings.smtp_password)
                server.send_message(message)
            how = f"{host}:{port} implicit TLS"
        else:
            with _SMTP(host, port, timeout=30) as server:
                server.ehlo()
                server.starttls(context=context)
                server.ehlo()
                server.login(settings.smtp_username, settings.smtp_password)
                server.send_message(message)
            how = f"{host}:{port} STARTTLS"
    except smtplib.SMTPAuthenticationError as exc:
        raise SendFailed(
            f"{host}:{port} rejected the login. The server said: {exc.smtp_code} "
            f"{exc.smtp_error!r}. On most providers this means the app password is "
            f"wrong or has been revoked - the account's normal password will not work."
        ) from exc
    except smtplib.SMTPException as exc:
        raise SendFailed(f"{host}:{port} refused: {type(exc).__name__}: {exc}") from exc
    except OSError as exc:
        raise SendFailed(
            f"could not reach {host}:{port} over IPv4: {exc}. "
            f"Each address tried is named above with its own reason. "
            f"'Network is unreachable' against every one of them means outbound "
            f"SMTP is blocked by the host, not that the port or TLS is wrong."
        ) from exc

    log.info("message sent to %s via %s", mask(recipient), how)
    return how


def deliver_run(run: Run, *, force: bool = False, dashboard_url: str = "") -> str:
    """Email one run's result. Returns how it went out.

    Refuses a run that already sent, unless `force` — one run, at most one
    successful send. The test-send path passes `force` and says so.

    An empty morning still sends: "the scan ran; nothing passed the filters
    today." Silence must only ever mean something is broken, so this never
    chooses silence on purpose. A failed or partial scan sends the failure in
    plain words instead of a shortlist, because the reader must not do their
    morning read unaware that the scan behind it misfired.
    """
    ok, why = is_configured()
    if not ok:
        raise MailNotConfigured(why)

    if run.delivery.status is DeliveryStatus.SENT and not force:
        raise AlreadyDelivered(
            f"run {run.id} was already emailed at "
            f"{run.delivery.sent_at:%Y-%m-%d %H:%M UTC}"
            if run.delivery.sent_at
            else f"run {run.id} was already emailed"
        )
    if run.delivery.status is DeliveryStatus.ATTEMPTED and not force:
        # A previous attempt was recorded but no outcome was. Something died
        # mid-send, and the message may well have gone out - so this stops
        # rather than risking the doubled email.
        raise AlreadyDelivered(
            f"run {run.id} has a delivery attempt from "
            f"{run.delivery.attempted_at} with no recorded outcome. It may already "
            f"have arrived. Use the test send if you want to send it anyway."
        )

    recipient = store.get_settings().email_to
    subject = subject_for(run)

    store.mark_delivery_attempted(run.id, mask(recipient))
    try:
        how = send_message(
            subject,
            html_body(run, dashboard_url),
            text_body(run, dashboard_url),
            recipient,
        )
    except SendFailed as exc:
        store.mark_delivery_result(run.id, sent=False, reason=str(exc))
        raise

    store.mark_delivery_result(run.id, sent=True)
    log.info(
        "run %d delivered to %s: %r (%d on the shortlist)",
        run.id,
        mask(recipient),
        subject,
        len(run.shortlist),
    )
    return how


def send_test() -> tuple[int, str, str]:
    """Send the latest run's email to the current address, right now.

    The one code path behind both the command and the Settings page's
    send-test button. It forces past the already-sent guard on purpose and the
    caller says so, because the point is to prove delivery without waiting for
    morning — and to make the on-camera shot of the phone buzzing cost nothing
    to retake.

    Returns (run id, masked recipient, how it went out).
    """
    run = store.get_latest_run()
    if run is None:
        raise MailNotConfigured(
            "there is no run to send yet - run a scan first, then test the email"
        )
    recipient = store.get_settings().email_to
    log.info("test send: run %d to %s (overriding the already-sent guard)", run.id, mask(recipient))
    how = deliver_run(run, force=True)
    return run.id, mask(recipient), how
