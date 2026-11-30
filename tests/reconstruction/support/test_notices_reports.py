"""Independent local acknowledgement and draft checks; no sent messages."""

from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import pytest

from caelab_prep.product_identity import DISPLAY_NAME, PRODUCT_SLUG
from caelab_prep.reconstruction.support import notices, reports

TEXT = "Own independent notice — 한글\nSecond line.\n"


def test_acceptance_is_exact_product_version_and_utf8_text(tmp_path):
    path = tmp_path / "settings" / "acknowledgement.json"
    store = notices.NoticeStore(path)
    assert store.accepted(TEXT) is False and not path.exists()
    record = store.accept(TEXT)
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert record == saved
    assert saved["schema"] == 1 and saved["product"] == PRODUCT_SLUG
    assert saved["sha256"] == sha256(TEXT.encode("utf-8")).hexdigest()
    assert datetime.fromisoformat(saved["accepted_at"]).tzinfo is not None
    assert store.accepted(TEXT) is True
    assert store.accepted(TEXT + "\n") is False
    assert store.accepted(TEXT, version="different") is False
    assert "한글" not in path.read_text() and "Second line" not in path.read_text()
    assert list(path.parent.iterdir()) == [path]
    fresh = notices.NoticeStore(path)
    assert fresh.accepted(TEXT)
    fresh.accept(TEXT, version="next")
    assert fresh.accepted(TEXT, version="next") and not fresh.accepted(TEXT)


@pytest.mark.parametrize(
    "problem",
    [
        "syntax",
        "root-list",
        "root-null",
        "schema-bool",
        "schema-float",
        "wrong-schema",
        "foreign-product",
        "wrong-version",
        "wrong-sha",
        "missing-sha",
        "missing-time",
        "time-map",
        "time-number",
        "time-invalid",
    ],
)
def test_malformed_or_unrelated_record_is_not_acceptance(tmp_path, problem):
    path = tmp_path / "ack.json"
    store = notices.NoticeStore(path)
    data = store.accept(TEXT)
    if problem == "syntax":
        path.write_text("{broken")
    else:
        if problem == "root-list":
            data = []
        elif problem == "root-null":
            data = None
        elif problem == "schema-bool":
            data["schema"] = True
        elif problem == "schema-float":
            data["schema"] = 1.0
        elif problem == "wrong-schema":
            data["schema"] = 2
        elif problem == "foreign-product":
            data["product"] = "caelab-prep"
        elif problem == "wrong-version":
            data["version"] = "different"
        elif problem == "wrong-sha":
            data["sha256"] = "0" * 64
        elif problem == "missing-sha":
            data.pop("sha256")
        elif problem == "missing-time":
            data.pop("accepted_at")
        elif problem == "time-map":
            data["accepted_at"] = {"wrong": 1}
        elif problem == "time-number":
            data["accepted_at"] = 42
        elif problem == "time-invalid":
            data["accepted_at"] = "not-a-timestamp"
        path.write_text(json.dumps(data))
    before = path.read_bytes()
    assert store.accepted(TEXT) is False
    assert path.read_bytes() == before  # A read does not repair/delete user state.


@pytest.mark.parametrize("text", ["", " \n\t", None, b"text", 3])
def test_invalid_notice_never_creates_or_replaces_acknowledgement(tmp_path, text):
    path = tmp_path / "ack.json"
    store = notices.NoticeStore(path)
    with pytest.raises(ValueError):
        store.accept(text)
    assert not path.exists()
    store.accept(TEXT)
    before = path.read_bytes()
    with pytest.raises(ValueError):
        store.accept(text)
    assert path.read_bytes() == before


@pytest.mark.parametrize("version", ["", " \n", None, 3])
def test_invalid_notice_version_is_atomic(tmp_path, version):
    path = tmp_path / "ack.json"
    store = notices.NoticeStore(path)
    store.accept(TEXT)
    before = path.read_bytes()
    with pytest.raises(ValueError):
        store.accept(TEXT + "changed", version=version)
    assert path.read_bytes() == before
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize("stage", ["fsync", "replace"])
def test_failed_notice_publication_preserves_previous_ack_and_cleans_stage(
    tmp_path, monkeypatch, stage
):
    path = tmp_path / "ack.json"
    store = notices.NoticeStore(path)
    store.accept(TEXT)
    before = path.read_bytes()

    def fail(*args):
        raise OSError("Own simulated storage failure")

    monkeypatch.setattr(notices.os, stage, fail)
    with pytest.raises(OSError, match="storage failure"):
        store.accept(TEXT + "Changed", version="next")
    assert path.read_bytes() == before
    assert list(tmp_path.iterdir()) == [path]
    assert store.accepted(TEXT)


def test_acknowledgement_replaces_link_itself_without_overwriting_external_file(
    tmp_path,
):
    external = tmp_path / "own-external.json"
    external.write_bytes(b"existing unrelated data")
    path = tmp_path / "ack.json"
    try:
        path.symlink_to(external)
    except OSError:
        pytest.skip("File symlink creation unavailable")
    notices.NoticeStore(path).accept(TEXT)
    assert not path.is_symlink()
    assert external.read_bytes() == b"existing unrelated data"
    assert notices.NoticeStore(path).accepted(TEXT)


def test_notice_resource_missing_or_empty_is_explicit(monkeypatch, tmp_path):
    monkeypatch.setattr(notices, "files", lambda _: tmp_path)
    with pytest.raises(FileNotFoundError):
        notices.notice_text()
    (tmp_path / "notice.md").write_text(" \n")
    with pytest.raises(RuntimeError, match="missing"):
        notices.notice_text()
    (tmp_path / "notice.md").write_text(TEXT)
    assert notices.notice_text() == TEXT


def test_packaged_notice_is_own_product_disclosure():
    text = notices.notice_text()
    assert "independent" in text.casefold() and DISPLAY_NAME in text
    assert notices.fingerprint(text) == sha256(text.encode()).hexdigest()


def test_report_contains_only_chosen_fields_and_approved_runtime_metadata(
    monkeypatch, tmp_path
):
    secret = "Own-secret-model-path-and-password"
    monkeypatch.setenv("OWN_PRIVATE_MODEL", secret)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "private.rad").write_text(secret)
    info = {
        "product": "Own product",
        "version": "v1",
        "platform": "Own OS",
        "python": "3.12",
        "model": secret,
        "credentials": secret,
        "log": secret,
    }
    draft = reports.draft_text(
        "  Own title 한글  ", "Step α\nStep β", "Good", "Bad", diagnostics=info
    )
    assert draft.startswith("Own title 한글\n\n")
    for value in (
        "Own product",
        "v1",
        "Own OS",
        "3.12",
        "Step α\nStep β",
        "Good",
        "Bad",
    ):
        assert value in draft
    assert secret not in draft and str(tmp_path) not in draft
    assert info["model"] == secret
    summary = reports.runtime_summary()
    assert set(summary) == {"product", "version", "python", "platform", "standalone"}
    assert summary["product"] == DISPLAY_NAME
    assert (
        secret not in reports.draft_text() and str(tmp_path) not in reports.draft_text()
    )


@pytest.mark.parametrize("field", range(4))
@pytest.mark.parametrize("invalid", [None, 12, "NUL\x00value"])
def test_report_rejects_nontext_and_nul(field, invalid):
    values = ["title", "steps", "expected", "observed"]
    values[field] = invalid
    with pytest.raises(ValueError):
        reports.draft_text(*values)


@pytest.mark.parametrize("recipient", ["", "a@example.test", "a+review@example.test"])
def test_mailto_unicode_body_and_encoded_header_like_text_roundtrip(recipient):
    title = "Own report 한글 & cc=other@example.test ? # %0aBcc: injected"
    body = "First line\n한글 λ\r\n&subject=changed\nBcc: not-a-header@example.test"
    address = reports.mailto(recipient, title, body)
    parsed = urlsplit(address)
    assert parsed.scheme == "mailto" and not parsed.netloc and not parsed.fragment
    assert unquote(parsed.path) == recipient
    assert parse_qs(parsed.query) == {"subject": [title], "body": [body]}
    assert "\n" not in address and "\r" not in address


def test_mailto_blank_recipient_and_subject_are_explicit_user_draft():
    parsed = urlsplit(reports.mailto("  ", "", "own body"))
    assert parsed.path == ""
    assert parse_qs(parsed.query)["subject"] == [DISPLAY_NAME + " problem report"]


@pytest.mark.parametrize(
    "recipient",
    [
        "one@example.test,two@example.test",
        "Name <one@example.test>",
        "one@example.test\nBcc:two@example.test",
        "one@example.test\rBcc:two@example.test",
        "one example@test",
        "no-at-sign",
        "\x00@example.test",
    ],
)
def test_mailto_rejects_nonplain_or_header_injected_recipients(recipient):
    with pytest.raises(ValueError):
        reports.mailto(recipient, "own", "body")


@pytest.mark.parametrize(
    "title", ["a\r\nBcc: other@example.test", "a\rb", "a\nb", "\x00"]
)
def test_mailto_subject_cannot_supply_headers(title):
    with pytest.raises(ValueError):
        reports.mailto("a@example.test", title, "body")


@pytest.mark.parametrize("field", range(3))
@pytest.mark.parametrize("invalid", [None, 3, b"text"])
def test_mailto_rejects_nontext(field, invalid):
    values = ["a@example.test", "own subject", "own body"]
    values[field] = invalid
    with pytest.raises(ValueError):
        reports.mailto(*values)
