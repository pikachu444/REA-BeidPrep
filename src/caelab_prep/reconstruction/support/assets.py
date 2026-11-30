"""Stream public reference assets into a new user-owned installation.

Vendor documents/models are downloaded only at the user's request, never bundled.
A recorded SHA is not described as a publisher checksum when none is published.
"""

from __future__ import annotations
from dataclasses import dataclass, asdict
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
import hashlib
import json
import os
import re
import stat
import tempfile
import zipfile
import sys

from ...application.storage import CHUNK_BYTES, require_disk

HOMEPAGE = "https://beidersim.com/beidprep.html"
_ALLOWED_HOSTS = frozenset(
    {"beidersim.com", "pub-3d346e5fed0845b883a9ed3f431dd593.r2.dev"}
)


@dataclass(frozen=True)
class ReferenceAsset:
    key: str
    title: str
    version: str
    url: str
    kind: str
    sha256: str | None = None
    archive_root: str | None = None


def catalog():
    return (
        ReferenceAsset(
            "tutorials",
            "Original BeidPrep tutorial files",
            "2.0b",
            "https://beidersim.com/download/tutorials",
            "zip",
            archive_root="BeidPrep_tutorial_files",
        ),
        ReferenceAsset(
            "manual",
            "Original BeidPrep user manual",
            "2.0.1",
            "https://beidersim.com/manual",
            "pdf",
        ),
        ReferenceAsset(
            "workbook",
            "Original BeidPrep tutorial workbook",
            "2.0.1b",
            "https://pub-3d346e5fed0845b883a9ed3f431dd593.r2.dev/BeidPrep_tutorial_workbook_2.0.1b.pdf",
            "pdf",
        ),
    )


def checked_url(url):
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or parsed.hostname not in _ALLOWED_HOSTS
        or parsed.username
        or parsed.password
        or parsed.port not in (None, 443)
    ):
        raise ValueError("Reference downloads require the published HTTPS source.")
    return url


class _SourceRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        checked_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _cancel(cancel):
    if cancel is not None and cancel.is_set():
        raise InterruptedError(
            "Reference download cancelled; existing files were preserved."
        )


def _member(info):
    name = info.filename.rstrip("/")
    path = PurePosixPath(name)
    if (
        not name
        or "\\" in name
        or "\x00" in name
        or path.is_absolute()
        or any(
            part in {".", ".."}
            or ":" in part
            or part.rstrip(". ") != part
            or re.match(r"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)", part, re.I)
            for part in name.split("/")
        )
        or path.as_posix() != name
    ):
        raise ValueError(f"Unsafe reference archive member: {name!r}")
    if stat.S_IFMT(info.external_attr >> 16) not in {0, stat.S_IFREG, stat.S_IFDIR}:
        raise ValueError("Reference archives cannot contain links or special files.")
    if info.flag_bits & 1:
        raise ValueError("Encrypted reference archives are not supported.")
    return path


def _copy(input_file, output, parent, *, cancel, progress, phase, total=None):
    digest = hashlib.sha256()
    count = 0
    while True:
        _cancel(cancel)
        block = input_file.read(CHUNK_BYTES)
        if not block:
            break
        require_disk(parent, len(block), label="Reference asset")
        output.write(block)
        digest.update(block)
        count += len(block)
        progress(phase, count, total)
    _cancel(cancel)
    if total is not None and count != total:
        raise OSError(
            "Reference transfer is incomplete or has an inconsistent declared size."
        )
    return count, digest.hexdigest()


def _publish(stage, destination):
    # os.rename replaces an existing empty directory on POSIX. Publication must
    # be exclusive even if another process creates the target after our check.
    if os.name == "nt":
        os.rename(stage, destination)
    elif sys.platform.startswith("linux"):
        import ctypes

        libc = ctypes.CDLL(None, use_errno=True)
        rename = getattr(libc, "renameat2", None)
        if rename is None:
            raise OSError(
                "Exclusive directory publication is unavailable on this platform."
            )
        rename.argtypes = [
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_uint,
        ]
        rename.restype = ctypes.c_int
        if rename(-100, os.fsencode(stage), -100, os.fsencode(destination), 1):
            code = ctypes.get_errno()
            raise OSError(code, os.strerror(code), str(destination))
    else:
        raise OSError(
            "Reference installation requires a platform with exclusive directory publication."
        )


def install_reference(
    asset, destination, *, archive=None, cancel=None, progress=None, opener=None
):
    """Download/import, verify every byte and publish a new complete directory.

    No existing directory is replaced. Disk admission follows current available
    space rather than a fixed archive-size limit. Unknown-length HTTP is streamed.
    ``archive`` supports a publisher file obtained on another computer.
    """
    if asset.kind not in {"pdf", "zip"} or not re.fullmatch(r"[a-z0-9-]+", asset.key):
        raise ValueError("Invalid reference asset descriptor.")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", asset.version):
        raise ValueError("Invalid asset version.")
    if asset.sha256 is not None and not re.fullmatch(r"[a-f0-9]{64}", asset.sha256):
        raise ValueError(
            "Expected SHA-256 must contain 64 lowercase hexadecimal characters."
        )
    if asset.archive_root is not None:
        _member(zipfile.ZipInfo(asset.archive_root))
    checked_url(asset.url)
    parent = Path(destination).expanduser().resolve()
    parent.mkdir(parents=True, exist_ok=True)
    notify = progress or (lambda *_: None)
    _cancel(cancel)
    with tempfile.TemporaryDirectory(prefix=".replica-reference-", dir=parent) as temp:
        work = Path(temp)
        source = work / ("download." + asset.kind)
        if archive is None:
            open_url = opener or build_opener(_SourceRedirect()).open
            request = Request(
                asset.url,
                headers={"User-Agent": "BeidPrep-Replica reference downloader"},
            )
            with open_url(request, timeout=30) as response, source.open("xb") as output:
                checked_url(response.geturl())
                if response.headers.get("Content-Range") is not None:
                    raise OSError(
                        "An incomplete HTTP range cannot install a reference."
                    )
                total = response.headers.get("Content-Length")
                total = int(total) if total is not None else None
                if total is not None:
                    if total < 0:
                        raise ValueError("Invalid declared reference size.")
                    require_disk(parent, total, label="Reference download")
                size, digest = _copy(
                    response,
                    output,
                    parent,
                    cancel=cancel,
                    progress=notify,
                    phase="download",
                    total=total,
                )
        else:
            original = Path(archive).expanduser().resolve(strict=True)
            before = original.stat()
            require_disk(parent, before.st_size, label="Offline reference copy")
            with original.open("rb") as stream, source.open("xb") as output:
                opened = os.fstat(stream.fileno())
                if (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino):
                    raise OSError("Reference file changed before reading.")
                size, digest = _copy(
                    stream,
                    output,
                    parent,
                    cancel=cancel,
                    progress=notify,
                    phase="copy",
                    total=before.st_size,
                )
                after = os.fstat(stream.fileno())
                path_after = original.stat()
                if (after.st_size, after.st_mtime_ns, after.st_ino, after.st_dev) != (
                    before.st_size,
                    before.st_mtime_ns,
                    before.st_ino,
                    before.st_dev,
                ) or (path_after.st_ino, path_after.st_dev) != (
                    before.st_ino,
                    before.st_dev,
                ):
                    raise OSError("Reference file changed while reading.")
        if not size:
            raise ValueError("The downloaded reference is empty.")
        if asset.sha256 is not None and digest != asset.sha256:
            raise ValueError("Reference SHA-256 does not match the selected checksum.")
        stage = work / "payload"
        stage.mkdir()
        records = []
        if asset.kind == "pdf":
            with source.open("rb") as stream:
                header = stream.read(1024)
                stream.seek(max(0, size - 4096))
                tail = stream.read()
            if not header.lstrip().startswith(b"%PDF-") or b"%%EOF" not in tail:
                raise ValueError("The reference is not a complete PDF file.")
            name = asset.key + ".pdf"
            source.rename(stage / name)
            records.append({"path": name, "bytes": size, "sha256": digest})
            entry = name
        else:
            written = 0
            with zipfile.ZipFile(source) as bundle:
                infos = bundle.infolist()
                seen = set()
                components = {}
                total = sum(i.file_size for i in infos)
                require_disk(parent, total, label="Expanded tutorial files")
                for info in infos:
                    relative = _member(info)
                    key = str(relative).casefold()
                    if key in seen:
                        raise ValueError("Duplicate path in reference archive.")
                    if key == "reference-installation.json":
                        raise ValueError(
                            "The archive contains a reserved installation-record path."
                        )
                    seen.add(key)
                    for depth in range(1, len(relative.parts) + 1):
                        spelling = "/".join(relative.parts[:depth])
                        component = spelling.casefold()
                        directory = depth < len(relative.parts) or info.is_dir()
                        previous = components.get(component)
                        if previous is not None and previous != (spelling, directory):
                            raise ValueError(
                                "Case-insensitive path or file/directory conflict in reference archive."
                            )
                        components[component] = (spelling, directory)
                for info in infos:
                    _cancel(cancel)
                    relative = _member(info)
                    target = stage.joinpath(*relative.parts)
                    if info.is_dir():
                        target.mkdir(parents=True, exist_ok=True)
                        continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with bundle.open(info) as stream, target.open("xb") as output:
                        count, sha = _copy(
                            stream,
                            output,
                            parent,
                            cancel=cancel,
                            progress=lambda phase, n, _total: notify(
                                "extract", written + n, total
                            ),
                            phase="extract",
                            total=info.file_size,
                        )
                    written += count
                    records.append(
                        {"path": str(relative), "bytes": count, "sha256": sha}
                    )
            if not records:
                raise ValueError("The tutorial archive contains no files.")
            expected = stage / asset.archive_root if asset.archive_root else None
            if expected is not None and expected.is_dir():
                if not any(p.is_file() for p in expected.rglob("*")):
                    raise ValueError(
                        "The tutorial archive contains an empty tutorial folder."
                    )
                entry = asset.archive_root
            else:
                entry = "."
        record = {
            "schema": 1,
            "asset": asdict(asset),
            "source_url": asset.url,
            "download_bytes": size,
            "download_sha256": digest,
            "transfer": "https_download" if archive is None else "offline_copy",
            "checksum_basis": (
                "expected_sha256"
                if asset.sha256
                else (
                    "recorded_https_download"
                    if archive is None
                    else "recorded_offline_copy"
                )
            ),
            "validation": (
                "archive CRC and per-file SHA-256"
                if asset.kind == "zip"
                else "PDF header/end marker"
            ),
            "entry": entry,
            "files": records,
        }
        (stage / "reference-installation.json").write_text(
            json.dumps(record, indent=2) + "\n", encoding="utf-8"
        )
        final = parent / f"{asset.key}-{asset.version}-{digest[:16]}"
        _cancel(cancel)
        if final.exists() or final.is_symlink():
            raise FileExistsError(
                "This reference installation already exists; choose it or another parent folder."
            )
        _publish(stage, final)
    return {**record, "installation": str(final), "entry_path": str(final / entry)}


def installed_entry(folder, *, key=None):
    """Find the actual inner tutorial folder/PDF; user-edited models stay usable."""
    root = Path(folder).expanduser().resolve(strict=True)
    record = json.loads(
        (root / "reference-installation.json").read_text(encoding="utf-8")
    )
    if (
        not isinstance(record, dict)
        or type(record.get("schema")) is not int
        or record.get("schema") != 1
        or not isinstance(record.get("asset"), dict)
        or (key is not None and record["asset"].get("key") != key)
    ):
        raise ValueError("This folder is not the selected reference installation.")
    entry = record.get("entry")
    if not isinstance(entry, str) or not entry:
        raise ValueError("The reference installation has an invalid entry path.")
    if entry == ".":
        target = root
    else:
        info = zipfile.ZipInfo(entry)
        relative = _member(info)
        target = root.joinpath(*relative.parts)
    target = target.resolve(strict=True)
    if not target.is_relative_to(root):
        raise ValueError("Reference entry points outside its installation.")
    if target.is_dir():
        if not any(
            p.is_file()
            and not p.is_symlink()
            and p.name != "reference-installation.json"
            for p in target.rglob("*")
        ):
            raise ValueError("The tutorial folder has no remaining files.")
    elif not target.is_file():
        raise ValueError("The reference entry is unavailable.")
    return target
