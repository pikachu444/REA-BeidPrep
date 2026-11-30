"""Independent reference installer checks using only locally authored assets."""

from dataclasses import replace
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import stat
from threading import Event
from urllib.request import Request
import zipfile

import pytest

from caelab_prep.reconstruction.support import assets

ZIP = assets.ReferenceAsset(
    "tutorials",
    "Own tutorial fixture",
    "1.0",
    "https://beidersim.com/download/tutorials",
    "zip",
    archive_root="Tutorials",
)
PDF = assets.ReferenceAsset(
    "manual", "Own PDF fixture", "1.0", "https://beidersim.com/manual", "pdf"
)


def own_pdf():
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Contents 4 0 R >>",
        b"<< /Length 0 >>\nstream\n\nendstream",
    ]
    data = b"%PDF-1.4\n"
    offsets = []
    for number, value in enumerate(objects, 1):
        offsets.append(len(data))
        data += str(number).encode() + b" 0 obj\n" + value + b"\nendobj\n"
    start = len(data)
    data += b"xref\n0 5\n0000000000 65535 f \n"
    data += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
    return (
        data
        + b"trailer\n<< /Size 5 /Root 1 0 R >>\nstartxref\n"
        + str(start).encode()
        + b"\n%%EOF\n"
    )


def own_zip(entries=None):
    entries = (
        entries
        if entries is not None
        else [
            ("Tutorials/", b""),
            ("Tutorials/nested/", b""),
            ("Tutorials/nested/model.rad", b"own mesh fixture\n"),
            ("README.txt", b"local test data\n"),
        ]
    )
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_STORED) as output:
        for name, content in entries:
            output.writestr(name, content)
    return buffer.getvalue()


def offline(tmp_path, content, name="source.zip"):
    path = tmp_path / name
    path.write_bytes(content)
    return path


def parent_folder(tmp_path):
    parent = tmp_path / "references"
    parent.mkdir()
    (parent / "user-sentinel.txt").write_bytes(b"preserve existing user file")
    return parent


def assert_rollback(parent):
    assert {item.name for item in parent.iterdir()} == {"user-sentinel.txt"}
    assert (parent / "user-sentinel.txt").read_bytes() == b"preserve existing user file"


class Response(BytesIO):
    def __init__(self, body, *, url=PDF.url, length=None):
        super().__init__(body)
        self.url = url
        self.headers = {} if length is None else {"Content-Length": str(length)}

    def geturl(self):
        return self.url


def test_http_range_response_cannot_be_installed_as_a_whole_reference(tmp_path):
    parent = parent_folder(tmp_path)

    def opener(*args, **kwargs):
        response = Response(own_pdf())
        response.headers["Content-Range"] = "bytes 0-99/1000"
        return response

    with pytest.raises(OSError, match="incomplete HTTP range"):
        assets.install_reference(PDF, parent, opener=opener)
    assert_rollback(parent)


def test_offline_nested_tutorial_inventory_hashes_and_user_edits(tmp_path):
    data = own_zip()
    source = offline(tmp_path, data)
    parent = parent_folder(tmp_path)
    events = []
    result = assets.install_reference(
        ZIP, parent, archive=source, progress=lambda *event: events.append(event)
    )
    root = Path(result["installation"])
    assert result["entry_path"] == str(root / "Tutorials")
    assert result["download_sha256"] == sha256(data).hexdigest()
    assert result["download_bytes"] == len(data)
    assert result["checksum_basis"] == "recorded_offline_copy"
    assert result["transfer"] == "offline_copy"
    assert events and {row[0] for row in events} == {"copy", "extract"}
    assert (parent / "user-sentinel.txt").read_bytes() == b"preserve existing user file"
    assert {row["path"] for row in result["files"]} == {
        "Tutorials/nested/model.rad",
        "README.txt",
    }
    for row in result["files"]:
        content = (root / row["path"]).read_bytes()
        assert (
            len(content) == row["bytes"]
            and sha256(content).hexdigest() == row["sha256"]
        )
    record = json.loads((root / "reference-installation.json").read_text())
    assert record["files"] == result["files"]
    # Tutorial models are working files: opening is not a demand to restore
    # their installation-time contents or erase the user's edits.
    (root / "Tutorials/nested/model.rad").write_bytes(b"user edited mesh\n")
    assert assets.installed_entry(root, key="tutorials") == root / "Tutorials"
    assert source.read_bytes() == data


@pytest.mark.parametrize("known_length", [False, True])
def test_fake_https_get_streams_pdf_with_known_or_unknown_length(
    tmp_path, monkeypatch, known_length
):
    data = own_pdf()
    events, requests = [], []
    monkeypatch.setattr(assets, "CHUNK_BYTES", 13)

    def opener(request, timeout):
        requests.append((request.get_method(), request.full_url, timeout))
        return Response(data, length=len(data) if known_length else None)

    result = assets.install_reference(
        PDF,
        parent_folder(tmp_path),
        opener=opener,
        progress=lambda *row: events.append(row),
    )
    assert requests == [("GET", PDF.url, 30)]
    assert len(events) > 2 and events[-1][1] == len(data)
    assert {row[0] for row in events} == {"download"}
    assert all(row[2] == (len(data) if known_length else None) for row in events)
    assert (
        result["checksum_basis"] == "recorded_https_download"
        and result["transfer"] == "https_download"
    )
    assert Path(result["entry_path"]).read_bytes() == data
    assert assets.installed_entry(result["installation"], key="manual") == Path(
        result["entry_path"]
    )


def test_expected_sha_comparison_is_distinct_from_transfer_origin(tmp_path):
    data = own_pdf()
    result = assets.install_reference(
        replace(PDF, sha256=sha256(data).hexdigest()),
        parent_folder(tmp_path),
        archive=offline(tmp_path, data, "source.pdf"),
    )
    assert result["checksum_basis"] == "expected_sha256"
    assert result["transfer"] == "offline_copy"


@pytest.mark.parametrize(
    "problem",
    [
        "length-short",
        "length-long",
        "negative-size",
        "nonnumeric-size",
        "hash",
        "empty-body",
    ],
)
def test_transfer_size_hash_and_empty_body_fail_atomically(tmp_path, problem):
    parent = parent_folder(tmp_path)
    data = own_pdf()
    length = {
        "length-short": len(data) - 1,
        "length-long": len(data) + 1,
        "negative-size": -1,
        "nonnumeric-size": "invalid",
    }.get(problem)
    asset = replace(PDF, sha256="0" * 64) if problem == "hash" else PDF
    if problem == "empty-body":
        data = b""
    with pytest.raises((OSError, ValueError)):
        assets.install_reference(
            asset, parent, opener=lambda *args, **kwargs: Response(data, length=length)
        )
    assert_rollback(parent)


@pytest.mark.parametrize(
    "url",
    [
        "http://beidersim.com/manual",
        "https://other.example/manual",
        "https://name:password@beidersim.com/manual",
        "https://beidersim.com:444/manual",
    ],
)
def test_initial_and_redirect_urls_require_the_published_https_source(tmp_path, url):
    parent = parent_folder(tmp_path)
    with pytest.raises(ValueError):
        assets.install_reference(
            replace(PDF, url=url),
            parent,
            opener=lambda *a, **k: pytest.fail("Invalid initial URL reached transport"),
        )
    with pytest.raises(ValueError):
        assets.install_reference(
            PDF, parent, opener=lambda *a, **k: Response(own_pdf(), url=url)
        )
    with pytest.raises(ValueError):
        assets._SourceRedirect().redirect_request(
            Request(PDF.url), None, 302, "Found", {}, url
        )
    assert_rollback(parent)


@pytest.mark.parametrize("phase", ["before", "copy", "download", "extract"])
def test_cancel_preserves_existing_files_and_removes_partial_payload(
    tmp_path, monkeypatch, phase
):
    parent = parent_folder(tmp_path)
    event = Event()
    if phase == "before":
        event.set()
    monkeypatch.setattr(assets, "CHUNK_BYTES", 7)

    def progress(name, count, total):
        if name == phase:
            event.set()

    arguments = (
        {"opener": lambda *a, **k: Response(own_zip(), url=ZIP.url)}
        if phase == "download"
        else {"archive": offline(tmp_path, own_zip())}
    )
    with pytest.raises(InterruptedError, match="cancelled"):
        assets.install_reference(
            ZIP, parent, cancel=event, progress=progress, **arguments
        )
    assert_rollback(parent)


@pytest.mark.parametrize(
    "name",
    [
        "../outside.rad",
        "/outside.rad",
        "a/../../outside.rad",
        "a\\outside.rad",
        "a//b.rad",
        "a/./b.rad",
        "C:/outside.rad",
        "NUL.txt",
        "CON",
        "part./mesh.rad",
        "part /mesh.rad",
    ],
)
def test_zip_unsafe_paths_are_refused_before_publication(tmp_path, name):
    parent = parent_folder(tmp_path)
    with pytest.raises(ValueError, match="Unsafe"):
        assets.install_reference(
            ZIP, parent, archive=offline(tmp_path, own_zip([(name, b"own data")]))
        )
    assert_rollback(parent)
    assert not (tmp_path / "outside.rad").exists()


@pytest.mark.parametrize(
    "mode", [stat.S_IFLNK, stat.S_IFIFO, stat.S_IFSOCK, stat.S_IFCHR, stat.S_IFBLK]
)
def test_zip_links_and_special_members_are_refused(tmp_path, mode):
    member = zipfile.ZipInfo("Tutorials/link")
    member.create_system = 3
    member.external_attr = (mode | 0o644) << 16
    parent = parent_folder(tmp_path)
    with pytest.raises(ValueError, match="links or special"):
        assets.install_reference(
            ZIP, parent, archive=offline(tmp_path, own_zip([(member, b"destination")]))
        )
    assert_rollback(parent)


@pytest.mark.parametrize(
    "names",
    [
        ["Tutorials/model.rad", "tutorials/MODEL.rad"],
        ["Part", "part/model.rad"],
        ["Part/a.rad", "part/b.rad"],
        ["Part/a.rad", "Part"],
        ["Part", "Part/a.rad"],
    ],
)
def test_zip_case_and_file_directory_conflicts_are_atomic(tmp_path, names):
    parent = parent_folder(tmp_path)
    with pytest.raises((ValueError, OSError)):
        assets.install_reference(
            ZIP,
            parent,
            archive=offline(tmp_path, own_zip([(name, b"own data") for name in names])),
        )
    assert_rollback(parent)


@pytest.mark.parametrize(
    "name",
    [
        "reference-installation.json",
        "REFERENCE-INSTALLATION.JSON",
        "reference-installation.json/child.rad",
    ],
)
def test_zip_cannot_replace_or_occupy_the_installation_record(tmp_path, name):
    parent = parent_folder(tmp_path)
    with pytest.raises((ValueError, OSError)):
        assets.install_reference(
            ZIP, parent, archive=offline(tmp_path, own_zip([(name, b"own data")]))
        )
    assert_rollback(parent)


def test_zip_crc_is_checked_even_when_download_sha_matches(tmp_path):
    data = own_zip([("Tutorials/model.rad", b"unique test payload for CRC")])
    offset = data.index(b"unique test payload for CRC")
    damaged = data[:offset] + b"X" + data[offset + 1 :]
    parent = parent_folder(tmp_path)
    with pytest.raises(zipfile.BadZipFile, match="CRC"):
        assets.install_reference(
            replace(ZIP, sha256=sha256(damaged).hexdigest()),
            parent,
            archive=offline(tmp_path, damaged),
        )
    assert_rollback(parent)


def test_space_admission_failure_preserves_every_existing_file(tmp_path, monkeypatch):
    parent = parent_folder(tmp_path)
    calls = []

    def reject(path, size, **kwargs):
        calls.append((path, size))
        raise OSError("own simulated insufficient free space")

    monkeypatch.setattr(assets, "require_disk", reject)
    with pytest.raises(OSError, match="insufficient"):
        assets.install_reference(ZIP, parent, archive=offline(tmp_path, own_zip()))
    assert calls and calls[0][1] > 0
    assert_rollback(parent)


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"not a PDF\n%%EOF",
        b"%PDF-1.4\ntruncated",
        b"<html>not the requested file</html>",
    ],
)
def test_empty_incomplete_and_wrong_type_pdf_are_refused(tmp_path, body):
    parent = parent_folder(tmp_path)
    with pytest.raises(ValueError):
        assets.install_reference(
            PDF, parent, archive=offline(tmp_path, body, "source.pdf")
        )
    assert_rollback(parent)


def test_source_changed_in_place_during_offline_copy_is_detected(tmp_path, monkeypatch):
    parent = parent_folder(tmp_path)
    data = own_zip()
    source = offline(tmp_path, data)
    before = source.stat()
    monkeypatch.setattr(assets, "CHUNK_BYTES", 7)
    changed = False

    def progress(phase, count, total):
        nonlocal changed
        if phase == "copy" and not changed:
            changed = True
            with source.open("r+b") as output:
                output.seek(-1, os.SEEK_END)
                output.write(b"X")
            os.utime(
                source, ns=(before.st_atime_ns, before.st_mtime_ns + 1_000_000_000)
            )

    with pytest.raises(OSError, match="changed"):
        assets.install_reference(ZIP, parent, archive=source, progress=progress)
    assert changed
    assert_rollback(parent)


def test_source_replaced_between_stat_and_open_is_detected(tmp_path, monkeypatch):
    parent = parent_folder(tmp_path)
    source = offline(tmp_path, own_zip())
    replacement = offline(tmp_path, source.read_bytes(), "replacement.zip")
    original_open = Path.open
    changed = False

    def intercept(path, mode="r", *args, **kwargs):
        nonlocal changed
        if path == source and mode == "rb" and not changed:
            changed = True
            os.replace(replacement, source)
        return original_open(path, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", intercept)
    with pytest.raises(OSError, match="changed before"):
        assets.install_reference(ZIP, parent, archive=source)
    assert changed
    assert_rollback(parent)


def test_late_existing_empty_directory_is_not_replaced(tmp_path, monkeypatch):
    parent = parent_folder(tmp_path)
    publish = assets._publish
    observation = {}

    def race(stage, target):
        target.mkdir()
        observation.update(
            path=target, identity=(target.stat().st_dev, target.stat().st_ino)
        )
        publish(stage, target)

    monkeypatch.setattr(assets, "_publish", race)
    with pytest.raises(FileExistsError):
        assets.install_reference(ZIP, parent, archive=offline(tmp_path, own_zip()))
    target = observation["path"]
    assert target.is_dir() and not list(target.iterdir())
    assert (target.stat().st_dev, target.stat().st_ino) == observation["identity"]
    assert not any(p.name.startswith(".replica-reference-") for p in parent.iterdir())
    assert (parent / "user-sentinel.txt").read_bytes() == b"preserve existing user file"


def test_existing_installation_is_preserved_exactly(tmp_path):
    parent = parent_folder(tmp_path)
    source = offline(tmp_path, own_zip())
    result = assets.install_reference(ZIP, parent, archive=source)
    root = Path(result["installation"])
    model = root / "Tutorials/nested/model.rad"
    model.write_bytes(b"user's edited model")
    before = {
        p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()
    }
    with pytest.raises(FileExistsError):
        assets.install_reference(ZIP, parent, archive=source)
    assert before == {
        p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()
    }


def test_missing_and_recursively_empty_tutorial_entries_are_refused(tmp_path):
    result = assets.install_reference(
        ZIP, parent_folder(tmp_path), archive=offline(tmp_path, own_zip())
    )
    root = Path(result["installation"])
    entry = root / "Tutorials"
    (entry / "nested/model.rad").unlink()
    assert (entry / "nested").is_dir()
    with pytest.raises(ValueError, match="empty|no remaining files"):
        assets.installed_entry(root, key="tutorials")
    (entry / "nested").rmdir()
    entry.rmdir()
    with pytest.raises((FileNotFoundError, ValueError)):
        assets.installed_entry(root, key="tutorials")


def test_installed_entry_cannot_follow_a_replaced_inner_folder_outside(tmp_path):
    result = assets.install_reference(
        ZIP, parent_folder(tmp_path), archive=offline(tmp_path, own_zip())
    )
    root = Path(result["installation"])
    entry = root / "Tutorials"
    entry.rename(root / "old-tutorials")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "model.rad").write_bytes(b"outside user's model")
    try:
        entry.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("Directory symlink creation is not available in this environment")
    with pytest.raises(ValueError, match="outside"):
        assets.installed_entry(root, key="tutorials")


def test_initial_empty_inner_directory_does_not_become_an_unusable_entry(tmp_path):
    data = own_zip([("Tutorials/empty/", b""), ("README.txt", b"own archive notes")])
    parent = parent_folder(tmp_path)
    with pytest.raises(ValueError, match="empty tutorial"):
        assets.install_reference(ZIP, parent, archive=offline(tmp_path, data))
    assert_rollback(parent)


@pytest.mark.parametrize(
    "problem",
    [
        "root-list",
        "entry-none",
        "entry-list",
        "asset-none",
        "boolean-schema",
        "wrong-key",
    ],
)
def test_malformed_installation_record_is_an_explicit_value_error(tmp_path, problem):
    result = assets.install_reference(
        ZIP, parent_folder(tmp_path), archive=offline(tmp_path, own_zip())
    )
    root = Path(result["installation"])
    path = root / "reference-installation.json"
    record = json.loads(path.read_text())
    if problem == "root-list":
        record = []
    elif problem == "entry-none":
        record["entry"] = None
    elif problem == "entry-list":
        record["entry"] = ["Tutorials"]
    elif problem == "asset-none":
        record["asset"] = None
    elif problem == "boolean-schema":
        record["schema"] = True
    elif problem == "wrong-key":
        record["asset"]["key"] = "manual"
    path.write_text(json.dumps(record))
    with pytest.raises(ValueError):
        assets.installed_entry(root, key="tutorials")


def test_existing_dangling_destination_link_is_never_followed(tmp_path):
    parent = parent_folder(tmp_path)
    data = own_zip()
    target = parent / f"{ZIP.key}-{ZIP.version}-{sha256(data).hexdigest()[:16]}"
    outside = tmp_path / "not-yet-created"
    try:
        target.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("Directory symlink creation is not available in this environment")
    with pytest.raises(FileExistsError):
        assets.install_reference(ZIP, parent, archive=offline(tmp_path, data))
    assert target.is_symlink() and not outside.exists()
