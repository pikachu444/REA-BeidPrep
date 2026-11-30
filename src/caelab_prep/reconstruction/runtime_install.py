"""Install a pinned public solver alongside the application, transactionally.

No executable is launched during selection or installation. The user-owned
runtime folder survives application replacement or removal.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from pathlib import Path, PurePosixPath
from threading import Event
from urllib.request import Request, urlopen
import hashlib
import json
import os
import platform
import re
import shutil
import stat
import struct
import tempfile
import zipfile


RELEASE = "latest-20261011"
SOURCE = "https://opencourant.org/downloads/"
_DIGESTS = {
    "linux64": "6cb419677ca36d73acb96218cc0cf5e4f7d50494d9c7812ba27935e3c0f8ec94",
    "linuxa64": "ded9814e2460767353d591c89695ba1f76251291041943ab0ad73070a6c865f7",
    "win64": "6d0ea8b43b68aa12f0a2787b339384a554978cbb65a5d3dbaf1e40598f02e7e6",
}
_CHUNK = 1024 * 1024


@dataclass(frozen=True)
class Package:
    target: str
    release: str
    sha256: str
    url: str

    @property
    def directory(self):
        return f"OpenCourant-{self.release}-{self.target}"


def catalog():
    base = f"https://github.com/OpenCourant/OpenCourant/releases/download/{RELEASE}"
    return {key: Package(key, RELEASE, value, f"{base}/OpenCourant_{key}.zip")
            for key, value in _DIGESTS.items()}


def native_target():
    machine = platform.machine().lower()
    if platform.system() == "Windows" and machine in {"amd64", "x86_64"}:
        return "win64"
    if platform.system() == "Linux":
        if machine in {"amd64", "x86_64"}:return "linux64"
        if machine in {"arm64", "aarch64"}:return "linuxa64"
    raise ValueError("No published OpenCourant package for this operating system and architecture.")


def _cancelled(cancel):
    if cancel is not None and cancel.is_set():raise InterruptedError("Solver installation cancelled.")


def _space(parent, needed):
    if needed > shutil.disk_usage(parent).free:
        raise OSError(f"Solver installation needs {needed:,} additional bytes of free disk space.")


def _binary_target(path):
    with path.open("rb") as handle:
        header = handle.read(64)
        if header[:4] == b"\x7fELF" and len(header) >= 20 and header[4] == 2:
            endian = "<" if header[5] == 1 else ">" if header[5] == 2 else None
            if endian:
                return {62: "linux64", 183: "linuxa64"}.get(struct.unpack(endian+"H", header[18:20])[0])
        if header[:2] == b"MZ" and len(header) >= 64:
            handle.seek(struct.unpack("<I", header[60:64])[0]);pe = handle.read(6)
            if pe[:4] == b"PE\0\0" and pe[4:] == b"\x64\x86":return "win64"
    return None


def inspect_runtime(folder, *, target=None):
    """Resolve an existing serial Starter/Engine pair, without running either."""
    target = target or native_target()
    if target not in _DIGESTS:raise ValueError("Unknown solver target platform.")
    root = Path(folder).expanduser().resolve(strict=True)
    if not (root/"exec").is_dir() and (root/"OpenCourant"/"exec").is_dir():root /= "OpenCourant"
    if not (root/"hm_cfg_files").is_dir():raise ValueError("The solver folder has no hm_cfg_files directory.")
    directory = root/"exec"
    if not directory.is_dir():raise ValueError("The solver folder has no exec directory.")
    result = {"root": str(root), "target": target}
    for role in ("starter", "engine"):
        candidates = sorted(p for p in directory.iterdir() if p.is_file() and
                            p.name.lower().startswith(role+"_") and
                            not any(word in p.stem.lower() for word in ("_ompi", "_impi", "_mpi", "_sp")))
        matches = [p for p in candidates if _binary_target(p) == target]
        if len(matches) != 1:raise ValueError(f"Select a solver folder containing one {target} serial double-precision {role} executable.")
        binary = matches[0].resolve()
        if not binary.is_relative_to(root):raise ValueError("Solver executable points outside its installation folder.")
        if target != "win64" and os.name != "nt" and not os.access(binary, os.X_OK):
            raise ValueError(f"Solver executable is not executable: {binary.name}")
        result[role] = str(binary)
    return result


def _member_path(info):
    name = info.filename
    path = PurePosixPath(name)
    if (not name or "\\" in name or "\0" in name or path.is_absolute() or
        any(part in {".", ".."} or ":" in part or part.rstrip(". ") != part or
            re.match(r"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)", part, re.I)
            for part in name.rstrip("/").split("/"))):
        raise ValueError(f"Unsafe path in solver archive: {name!r}")
    mode = info.external_attr >> 16
    if stat.S_IFMT(mode) not in {0, stat.S_IFREG, stat.S_IFDIR}:
        raise ValueError(f"Unsupported link or special file in solver archive: {name!r}")
    if info.flag_bits & 1:raise ValueError("Encrypted solver archives are not supported.")
    if not path.parts or path.parts[0] != "OpenCourant":raise ValueError("The package has an unexpected root directory.")
    return path


def install_package(package, destination, *, archive=None, cancel=None, progress=None, opener=urlopen):
    """Verify, extract and publish the entire release or leave no installation.

    ``archive`` supports an official zip obtained on another computer. Download
    and expansion are streamed; admission follows available disk space, not a
    fixed model/archive-size ceiling. Existing directories are never replaced.
    """
    if (package.target not in _DIGESTS or not re.fullmatch(r"[A-Za-z0-9_.-]+", package.release) or
        not re.fullmatch(r"[a-f0-9]{64}", package.sha256)):
        raise ValueError("Invalid solver release descriptor.")
    parent = Path(destination).expanduser().resolve();parent.mkdir(parents=True, exist_ok=True)
    final = parent/package.directory
    if final.exists():raise FileExistsError(f"Installation already exists: {final}. Select that installation or another destination.")
    _cancelled(cancel)
    notify = progress or (lambda *_: None)
    with tempfile.TemporaryDirectory(prefix=".opencourant-install-", dir=parent) as working:
        work = Path(working)
        if archive is None:
            if not package.url.startswith("https://"):raise ValueError("Solver downloads require HTTPS.")
            source = work/"download.zip";received = 0
            request = Request(package.url, headers={"User-Agent": "CAELab-Prep runtime installer"})
            with opener(request, timeout=30) as response, source.open("xb") as output:
                if not response.geturl().startswith("https://"):raise ValueError("Solver download redirected to an insecure URL.")
                size = response.headers.get("Content-Length");size = int(size) if size else None
                if size is not None:_space(parent, size)
                while True:
                    _cancelled(cancel);block = response.read(_CHUNK)
                    if not block:break
                    _space(parent, len(block));output.write(block);received += len(block)
                    notify("download", received, size)
                if size is not None and received != size:raise OSError("Solver archive download is incomplete.")
        else:
            original = Path(archive).expanduser().resolve(strict=True)
            _space(parent, original.stat().st_size)
            source = work/"offline.zip"
            with original.open("rb") as input_file, source.open("xb") as output:
                while True:
                    _cancelled(cancel);block = input_file.read(_CHUNK)
                    if not block:break
                    _space(parent,len(block));output.write(block)
        digest = hashlib.sha256();hashed = 0;size = source.stat().st_size
        with source.open("rb") as handle:
            while True:
                _cancelled(cancel);block = handle.read(_CHUNK)
                if not block:break
                digest.update(block);hashed += len(block);notify("verify", hashed, size)
        if digest.hexdigest() != package.sha256:raise ValueError("Solver archive SHA-256 does not match the selected official release.")
        stage = work/"payload";stage.mkdir();files = [];written = 0
        with zipfile.ZipFile(source) as bundle:
            members = bundle.infolist();seen = set();total = sum(info.file_size for info in members)
            _space(parent, total)
            for info in members:
                relative = _member_path(info);key = str(relative).casefold()
                if key in seen:raise ValueError(f"Duplicate archive path: {relative}")
                seen.add(key)
            for info in members:
                _cancelled(cancel);relative = _member_path(info);target = stage.joinpath(*relative.parts)
                if info.is_dir():target.mkdir(parents=True, exist_ok=True);continue
                target.parent.mkdir(parents=True, exist_ok=True);file_hash = hashlib.sha256();count = 0
                with bundle.open(info) as input_file, target.open("xb") as output:
                    while True:
                        _cancelled(cancel);block = input_file.read(_CHUNK)
                        if not block:break
                        _space(parent, len(block));output.write(block);file_hash.update(block);count += len(block);written += len(block)
                        notify("extract", written, total)
                if count != info.file_size:raise OSError("Solver archive member is incomplete.")
                executable = bool((info.external_attr >> 16) & 0o111)
                target.chmod(0o755 if executable else 0o644)
                files.append({"path":str(relative), "size":count, "sha256":file_hash.hexdigest()})
        inspect_runtime(stage/"OpenCourant", target=package.target)
        (stage/"installation.json").write_text(json.dumps({"schema":1,"package":asdict(package),"source":SOURCE,"files":files},indent=2)+"\n",encoding="utf-8")
        _cancelled(cancel)
        if final.exists():raise FileExistsError("Another installation created this destination; the existing installation was preserved.")
        stage.rename(final)
    result = inspect_runtime(final/"OpenCourant", target=package.target)
    result["installation"] = str(final)
    notify("installed", written, written)
    return result
