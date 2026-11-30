"""Local, user-reviewable issue drafts. No networking or message sending."""

from urllib.parse import quote, urlencode
from email.utils import parseaddr
import platform
import sys
from ... import __version__
from ...product_identity import DISPLAY_NAME


def runtime_summary():
    return {
        "product": DISPLAY_NAME,
        "version": __version__,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "standalone": bool(getattr(sys, "frozen", False)),
    }


def draft_text(title="", steps="", expected="", observed="", *, diagnostics=None):
    values = (title, steps, expected, observed)
    if any(not isinstance(value, str) or "\x00" in value for value in values):
        raise ValueError("Report fields must contain text.")
    info = runtime_summary() if diagnostics is None else dict(diagnostics)
    # No native model, credentials, filesystem paths or logs are collected.
    lines = [
        title.strip() or "Problem report",
        "",
        f"Product: {info.get('product',DISPLAY_NAME)}",
        f"Version: {info.get('version',__version__)}",
        f"Platform: {info.get('platform','unknown')}",
        f"Python: {info.get('python','unknown')}",
        "",
        "Steps to reproduce:",
        steps.strip() or "1.\n2.\n3.",
        "",
        "Expected result:",
        expected.strip(),
        "",
        "Observed result:",
        observed.strip(),
        "",
        "Review this draft before sharing. Attach a model or screenshot only if you choose to share it.",
    ]
    return "\n".join(lines) + "\n"


def mailto(recipient, title, body):
    if any(
        not isinstance(value, str) or "\x00" in value
        for value in (recipient, title, body)
    ):
        raise ValueError("Mail draft fields must contain text.")
    if "\n" in recipient or "\r" in recipient or "\n" in title or "\r" in title:
        raise ValueError("Recipient and subject must be single lines.")
    recipient = recipient.strip()
    if recipient:
        _, address = parseaddr(recipient)
        if (
            address != recipient
            or "@" not in address
            or any(c.isspace() for c in address)
        ):
            raise ValueError(
                "Enter one plain email address, or leave it blank for your mail client."
            )
    return (
        "mailto:"
        + quote(recipient, safe="@+.-_")
        + "?"
        + urlencode(
            {"subject": title or f"{DISPLAY_NAME} problem report", "body": body},
            quote_via=quote,
        )
    )
