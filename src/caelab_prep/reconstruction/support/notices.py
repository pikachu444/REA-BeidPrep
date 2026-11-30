"""The independent product's own acknowledgement, without vendor licence logic."""

from datetime import datetime, timezone
from hashlib import sha256
from importlib.resources import files
from pathlib import Path
import json
import os
import tempfile

from ...product_identity import PRODUCT_SLUG

NOTICE_VERSION = "2026-11-30"


def notice_text():
    text = files(__package__).joinpath("notice.md").read_text(encoding="utf-8")
    if not text.strip():
        raise RuntimeError("The product notice is missing from this installation.")
    return text


def fingerprint(text):
    if not isinstance(text, str) or not text.strip():
        raise ValueError("The product notice cannot be empty.")
    return sha256(text.encode("utf-8")).hexdigest()


class NoticeStore:
    def __init__(self, path):
        self.path = Path(path)

    def accepted(self, text, version=NOTICE_VERSION):
        try:
            record = json.loads(self.path.read_text(encoding="utf-8"))
            accepted_at = record.get("accepted_at")
            if (
                not isinstance(accepted_at, str)
                or datetime.fromisoformat(accepted_at).tzinfo is None
            ):
                return False
            return (
                type(record.get("schema")) is int
                and record.get("schema") == 1
                and record.get("product") == PRODUCT_SLUG
                and record.get("version") == version
                and record.get("sha256") == fingerprint(text)
                and bool(accepted_at)
            )
        except (OSError, ValueError, AttributeError):
            return False

    def accept(self, text, version=NOTICE_VERSION):
        if not isinstance(version, str) or not version.strip():
            raise ValueError("A notice version is required.")
        record = {
            "schema": 1,
            "product": PRODUCT_SLUG,
            "version": version,
            "sha256": fingerprint(text),
            "accepted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix=".notice-", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(record, stream, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, self.path)
        finally:
            if os.path.exists(name):
                os.unlink(name)
        return record
