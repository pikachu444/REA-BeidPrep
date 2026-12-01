"""Pack portable mesh observations; restore originals and separate render-only views.

This utility never executes a mesher or changes a measurement's execution identity.
Only explicitly selected comparison folders and reports are archived. Publish the
resulting ZIP separately: a successful local pack is not a durable backup.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import ntpath
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import shlex
import shutil
import stat
import tempfile
import zipfile

SCHEMA = "caelab-mesh-checkpoint/1"
CONTINUATION_SCHEMA = "caelab-work-checkpoint/1"
CONTENT_SCHEMA = "caelab-work-checkpoint/2"
SURFACE_METHODS = ("source", "tri", "quad-dom", "quad-dom-structured", "quad-only", "quad-only-structured", "tet")
HEX_METHODS = ("prepared_hex", "revolved_hex", "hybrid_hex")
TERMINAL = {"generated", "partial_display", "failed", "rejected", "not_applicable", "timeout", "resource_limit", "unsupported"}
WORK_SUFFIXES = {".json", ".npz", ".msh", ".log", ".runtime-info", ".xao"}
INPUT_SUFFIXES = {".step", ".stp", ".brep", ".brp"}
REPORT_SUFFIXES = {".md", ".json", ".png", ".jpg", ".jpeg", ".pdf", ".csv"}
MAX_FILES = 20000
MAX_INDEX_BYTES = 32 * 1024**2
MAX_CONTENT_INDEX_BYTES = 64 * 1024**2


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf8")


def safe_member(name):
    path = PurePosixPath(name)
    if (not name or "\x00" in name or "\\" in name or ":" in name or path.is_absolute()
            or any(part in {"", ".", ".."} for part in name.split("/"))):
        raise ValueError(f"Unsafe archive path: {name!r}")
    return path


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf8"))


def sync_archive(path):
    # Windows _commit/FlushFileBuffers requires a writable handle. Only the
    # completed temporary ZIP is opened here; existing source archives are read-only.
    with path.open("r+b") as stream:
        os.fsync(stream.fileno())


def windows_restore_paths(entries):
    """Reject names that Windows would alias or interpret as devices, without renaming them."""
    paths, spellings = set(), {}
    for entry in entries:
        name = entry["path"]
        if any(part.endswith((" ", ".")) or PureWindowsPath(part).is_reserved()
               or any(ord(char) < 32 or char in '<>"|?*' for char in part)
               for part in name.split("/")):
            raise ValueError(f"Archive path cannot be restored unchanged on Windows: {name!r}")
        parts = name.split("/")
        for end in range(1, len(parts) + 1):
            prefix = "/".join(parts[:end])
            key = ntpath.normcase(prefix)
            if key in spellings and spellings[key] != prefix:
                raise ValueError("Archive path components collide on Windows; no files were restored.")
            spellings[key] = prefix
        key = ntpath.normcase(name)
        if key in paths:
            raise ValueError("Archive paths collide on Windows; no files were restored.")
        paths.add(key)
    if any(str(parent) in paths for name in paths for parent in PureWindowsPath(name).parents):
        raise ValueError("Archive file and directory paths collide on Windows.")


def remove_restore_stage(stage):
    def retry_readonly(function, path, error):
        # Only our unpublished staging directory is removed. A Windows read-only
        # file created from a valid archived mode must not mask a later failure.
        if os.name != "nt" or not isinstance(error[1], PermissionError):
            raise error[1]
        os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
        function(path)
    shutil.rmtree(stage, onerror=retry_readonly)


def work_kind(folder):
    metadata = folder / "run-metadata.json"
    if metadata.is_file():
        data = read_json(metadata)
        return "hex" if "execution_settings" in data else "surface"
    if any(folder.glob("*/*/request.json")) or (folder / "results.json").is_file():
        return "hex"
    if any(folder.glob("*--*.request.json")):
        return "surface"
    raise ValueError(f"Not a comparison work directory: {folder}")


def label_path(argument):
    label, separator, value = argument.partition("=")
    if not separator or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", label):
        raise ValueError("Use --work NAME=/absolute/comparison-directory with a simple, unique NAME.")
    path = Path(value).expanduser().resolve()
    if not path.is_dir():
        raise ValueError(f"Comparison directory is missing: {path}")
    return label, path


def selected_files(works, manifests, reports=(), catalog=None, include_inputs=False):
    """Explicit allowlists prevent runtime/checkout/credential trees being packed."""
    files, roots = {}, []

    def add(path, member):
        safe_member(member)
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Checkpoint sources must be regular files, not links: {path}")
        if member in files:
            raise ValueError(f"Duplicate checkpoint entry: {member}")
        files[member] = path.resolve()

    for label, folder in works:
        if any(root["label"] == label for root in roots):
            raise ValueError(f"Duplicate work label: {label}")
        prefix = f"work/{label}"
        roots.append({"label": label, "kind": work_kind(folder), "original_path": str(folder), "prefix": prefix})
        for path in sorted(folder.rglob("*")):
            relative = path.relative_to(folder)
            if any(part.startswith(".") or part in {"node_modules", "site-packages", "__pycache__"} for part in relative.parts):
                continue
            if path.is_file() and path.suffix.lower() in WORK_SUFFIXES | (INPUT_SUFFIXES if include_inputs else set()):
                if any(word in path.name.lower() for word in ("credential", "token", "secret", "password")):
                    raise ValueError(f"Refusing a possible credential file: {path.name}")
                add(path, f"{prefix}/{relative.as_posix()}")
    manifest_members, models = [], []
    for index, path in enumerate(map(Path, manifests)):
        member = f"manifests/{index:03d}-{path.name}"
        add(path, member)
        manifest_members.append(member)
        payload = read_json(path)
        rows = payload if isinstance(payload, list) else payload["models"]
        models.extend(row for row in rows if row.get("recommended", True) is not False)
    if not roots or not manifest_members:
        raise ValueError("At least one comparison work directory and input manifest are required.")
    if include_inputs:
        inputs = sorted({str(Path(row.get("path", row.get("source_path", ""))).resolve()) for row in models})
        for index, value in enumerate(inputs):
            path = Path(value)
            if path.suffix.lower() not in INPUT_SUFFIXES:
                raise ValueError(f"Unsupported CAD input: {path}")
            add(path, f"inputs/{index:03d}-{path.name}")
    for index, path in enumerate(map(Path, reports)):
        if path.is_dir():
            for child in sorted(path.rglob("*")):
                relative = child.relative_to(path)
                if not any(part.startswith(".") for part in relative.parts) and child.is_file() and child.suffix.lower() in REPORT_SUFFIXES:
                    add(child, f"reports/{index:03d}-{path.name}/{relative.as_posix()}")
        else:
            if path.suffix.lower() not in REPORT_SUFFIXES:
                raise ValueError(f"Unsupported report file: {path}")
            add(path, f"reports/{index:03d}-{path.name}")
    if catalog:
        add(Path(catalog), "catalog/input-catalog.json")
    return files, roots, manifest_members, models


def case_inventory(payloads, roots, original_members):
    """Parent-finalized terminal observations include failures and timeouts."""
    result = []
    for root in roots:
        prefix = root["prefix"] + "/"
        candidates = {}
        for member, payload in payloads.items():
            if not member.startswith(prefix) or not isinstance(payload, dict):
                continue
            relative = member[len(prefix):]
            if root["kind"] == "surface":
                if "/" in relative or "--" not in relative or not relative.endswith(".json") or relative.endswith(".api-done.json"):
                    continue
                is_request = relative.endswith(".request.json")
                key = relative.removesuffix(".request.json" if is_request else ".json")
            else:
                parts = relative.split("/")
                if len(parts) != 3 or parts[-1] not in {"request.json", "result.json"}:
                    continue
                is_request = parts[-1] == "request.json"
                key = f"{parts[0]}--{parts[1]}"
            item = candidates.setdefault(key, {})
            item["request" if is_request else "result"] = (member, payload)
        for key, pair in sorted(candidates.items()):
            member, row = pair.get("result", pair.get("request"))
            model = row.get("model_id", row.get("model"))
            model = model.get("id") if isinstance(model, dict) else model
            method = row.get("method")
            if not model or not method:
                raise ValueError(f"Case record has no model or method: {member}")
            finalized = ("isolated_process_seconds" in row and "execution_signature" in row
                         if root["kind"] == "surface" else "wall_seconds" in row and "returncode" in row)
            terminal = "result" in pair and finalized and row.get("status") in TERMINAL
            missing = []
            if terminal and row["status"] in {"generated", "partial_display"}:
                if not row.get("npz_path") or str(row["npz_path"]) not in original_members:
                    missing.append("npz_path")
            result.append({"batch": root["label"], "model": model, "method": method,
                           "status": row.get("status", "interrupted"), "result": pair.get("result", (None,))[0],
                           "state": "missing_artifacts" if missing else "complete" if terminal else "unfinished",
                           "missing_artifacts": missing})
    return result


def path_aliases(value, original_members):
    """Older invocations can record paths relative to their current checkout."""
    aliases = {}
    if isinstance(value, str):
        try:
            member = original_members.get(str(Path(value).resolve()))
        except (ValueError, OSError):
            member = None
        if member is not None:
            aliases[value] = member
    elif isinstance(value, (dict, list)):
        for item in value.values() if isinstance(value, dict) else value:
            aliases.update(path_aliases(item, original_members))
    return aliases


def plan(cases, models, *, surface_methods=SURFACE_METHODS, hex_methods=HEX_METHODS):
    default_methods = (*surface_methods, *hex_methods)
    requirements = {}
    for row in models:
        if row.get("recommended", True) is False:
            continue
        methods = row.get("expected_methods", default_methods)
        if (not isinstance(methods, (tuple, list)) or not methods
                or any(not isinstance(method, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", method) for method in methods)
                or len(set(methods)) != len(methods)):
            raise ValueError(f"Invalid expected_methods for {row['id']}")
        required = tuple(methods)
        if row["id"] in requirements and requirements[row["id"]] != required:
            raise ValueError(f"Conflicting expected_methods for {row['id']}; use separate campaign archives.")
        requirements[row["id"]] = required
    completed = {(row["model"], row["method"]) for row in cases if row["state"] == "complete"}
    missing = [{"model": model, "method": method} for model, methods in sorted(requirements.items())
               for method in methods if (model, method) not in completed]
    return {"observations": len(cases), "states": dict(Counter(row["state"] for row in cases)),
            "completed_statuses": dict(Counter(row["status"] for row in cases if row["state"] == "complete")),
            "missing_cases": missing,
            "expected_case_count": sum(map(len, requirements.values())),
            "render_profile": "complex_options" if all(methods == default_methods for methods in requirements.values()) else "custom",
            "note": "Failures and timeouts are completed observations, not automatically scheduled retries. Different batches retain their own code/runtime provenance."}


def pack(output, *, works, manifests, reports=(), catalog=None, include_inputs=False,
         supplemental_labels=(), max_bytes=1024**3):
    files, roots, manifest_members, models = selected_files(works, manifests, reports, catalog, include_inputs)
    supplemental_labels = set(supplemental_labels)
    if not supplemental_labels.issubset({root["label"] for root in roots if root["kind"] == "surface"}):
        raise ValueError("Supplemental work must name an included surface comparison batch.")
    for root in roots:
        if root["label"] in supplemental_labels:
            root["role"] = "supplemental"
    if len(files) > MAX_FILES or sum(path.stat().st_size for path in files.values()) > max_bytes:
        raise ValueError("Checkpoint exceeds the selected file-count or uncompressed-size limit.")
    output = Path(output).resolve()
    if output in files.values():
        raise ValueError("The checkpoint cannot overwrite one of its inputs.")
    output.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".checkpoint-", suffix=".zip", dir=output.parent)
    os.close(descriptor)
    temporary = Path(temporary)
    entries, payloads = [], {}
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for member, source in sorted(files.items()):
                before = source.stat()
                digest, size, json_parts = hashlib.sha256(), 0, []
                info = zipfile.ZipInfo(member, date_time=(1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = (stat.S_IFREG | 0o600) << 16
                with source.open("rb") as stream, archive.open(info, "w") as target:
                    while block := stream.read(1024 * 1024):
                        size += len(block)
                        if size > before.st_size:
                            raise ValueError(f"A work file changed while packing; retry after its case ends: {source}")
                        digest.update(block)
                        target.write(block)
                        if source.suffix == ".json":
                            if size > 32 * 1024**2:
                                raise ValueError(f"JSON exceeds the checkpoint metadata limit: {source}")
                            json_parts.append(block)
                after = source.stat()
                if (before.st_size, before.st_mtime_ns, before.st_ino) != (after.st_size, after.st_mtime_ns, after.st_ino) or size != before.st_size:
                    raise ValueError(f"A work file changed while packing; retry after its case ends: {source}")
                entries.append({"path": member, "original_path": str(source), "bytes": size, "sha256": digest.hexdigest()})
                if json_parts:
                    try:
                        payloads[member] = json.loads(b"".join(json_parts))
                    except ValueError as exc:
                        raise ValueError(f"Incomplete JSON; retry after its case ends: {source}") from exc
            original_members = {entry["original_path"]: entry["path"] for entry in entries}
            aliases = path_aliases(payloads, original_members)
            original_members.update(aliases)
            cases = case_inventory(payloads, roots, original_members)
            metadata = {"schema": SCHEMA, "roots": roots, "manifests": manifest_members,
                        "files": entries, "cases": cases, "summary": plan(cases, models),
                        "path_aliases": aliases, "inputs_included": include_inputs}
            encoded_metadata = json_bytes(metadata)
            if sum(entry["bytes"] for entry in entries) + len(encoded_metadata) > max_bytes:
                raise ValueError("Checkpoint metadata exceeds the selected uncompressed-size limit.")
            info = zipfile.ZipInfo("checkpoint.json", date_time=(1980, 1, 1, 0, 0, 0))
            archive.writestr(info, encoded_metadata)
        sync_archive(temporary)
        os.replace(temporary, output)
        return {"archive": str(output), "archive_bytes": output.stat().st_size, **metadata["summary"]}
    finally:
        temporary.unlink(missing_ok=True)


def inspect_archive(archive, max_bytes=1024**3):
    with zipfile.ZipFile(archive) as source:
        infos = source.infolist()
        names = [entry.filename for entry in infos]
        # v2 adds one blob for the original index as well as its own index.
        if len(infos) > MAX_FILES + 2 or len(set(names)) != len(names):
            raise ValueError("Checkpoint has too many or duplicate entries.")
        if sum(entry.file_size for entry in infos) > max_bytes:
            raise ValueError("Checkpoint exceeds the uncompressed-size limit.")
        for entry in infos:
            # ZipInfo normalizes separators on Windows and truncates NULs.
            # Validate the original central-directory name, not only its alias.
            safe_member(entry.orig_filename)
            if entry.orig_filename != entry.filename:
                raise ValueError(f"Unsafe archive path was normalized: {entry.orig_filename!r}")
            safe_member(entry.filename)
            mode = entry.external_attr >> 16
            if entry.is_dir() or stat.S_ISLNK(mode) or (stat.S_IFMT(mode) not in (0, stat.S_IFREG)) or entry.flag_bits & 1:
                raise ValueError("Checkpoint entries must be regular files.")
        if "checkpoint.json" not in names or source.getinfo("checkpoint.json").file_size > MAX_CONTENT_INDEX_BYTES:
            raise ValueError("Checkpoint index is missing or oversized.")
        metadata = json.loads(source.read("checkpoint.json"))
        if not isinstance(metadata, dict):
            raise ValueError("Checkpoint index must be an object.")
        if metadata.get("schema") == CONTENT_SCHEMA:
            return inspect_content(source, metadata, max_bytes)
        if source.getinfo("checkpoint.json").file_size > MAX_INDEX_BYTES:
            raise ValueError("Checkpoint index is oversized.")
        if len(infos) > MAX_FILES + 1:
            raise ValueError("Checkpoint has too many entries.")
        # Earlier continuation archives contain native diagnostic results and
        # portable candidates, not the standard nine-option comparison layout.
        # Recognize their original index without inventing comparison cases or
        # rewriting measured paths, clocks and runtime identities.
        if ("schema" not in metadata and metadata.get("schema_version") == 1
                and metadata.get("state") == "in_progress_recovery_checkpoint"):
            metadata = {**metadata, "schema": CONTINUATION_SCHEMA}
        if metadata.get("schema") not in {SCHEMA, CONTINUATION_SCHEMA}:
            raise ValueError("Unsupported checkpoint schema.")
        entries = metadata["files"]
        if {entry["path"] for entry in entries} != set(names) - {"checkpoint.json"} or len(entries) != len(names) - 1:
            raise ValueError("Checkpoint index does not match its payload.")
        for entry in entries:
            if source.getinfo(entry["path"]).file_size != entry["bytes"]:
                raise ValueError("Checkpoint entry size does not match its index.")
            if not re.fullmatch(r"[0-9a-f]{64}", entry.get("sha256", "")):
                raise ValueError("Checkpoint entry has an invalid content digest.")
        if metadata["schema"] == CONTINUATION_SCHEMA:
            metadata["summary"] = {
                "kind": "engineering_continuation", "files": len(entries),
                "uncompressed_bytes": sum(entry["bytes"] for entry in entries),
                "revision": metadata.get("revision"),
                "published_checkpoint": metadata.get("published_checkpoint"),
                "render_profile": "preserved_artifacts",
            }
            return metadata
        labels = set()
        for root in metadata["roots"]:
            label = root["label"]
            if (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", label)
                    or label in labels or root["prefix"] != f"work/{label}"
                    or root["kind"] not in {"surface", "hex"}
                    or root.get("role", "primary") not in {"primary", "supplemental"}
                    or (root.get("role") == "supplemental" and root["kind"] != "surface")):
                raise ValueError("Checkpoint has an invalid comparison root.")
            labels.add(label)
        indexed = set(names) - {"checkpoint.json"}
        if any(member not in indexed or not member.startswith("manifests/") for member in metadata["manifests"]):
            raise ValueError("Checkpoint manifest reference is invalid.")
        if any(member not in indexed for member in metadata.get("path_aliases", {}).values()):
            raise ValueError("Checkpoint path alias is invalid.")
        for case in metadata["cases"]:
            if case["batch"] not in labels or (case["result"] is not None and case["result"] not in indexed):
                raise ValueError("Checkpoint case reference is invalid.")
        return metadata


def copy_verified(source, member, expected, output=None):
    """CRC is checked by ZipFile; also check SHA and actual size with bounded RAM."""
    digest = hashlib.sha256()
    size = 0
    with source.open(member) as stream:
        while block := stream.read(1024 * 1024):
            size += len(block)
            if size > expected["bytes"]:
                raise ValueError(f"Checkpoint payload is oversized: {member}")
            digest.update(block)
            if output is not None:
                output.write(block)
    if size != expected["bytes"] or digest.hexdigest() != expected["sha256"]:
        raise ValueError(f"Checkpoint payload is damaged: {member}")


def inspect_content(source, metadata, max_bytes):
    origin = metadata.get("source_archive")
    if (metadata.get("schema_version") != 2 or metadata.get("file_mode_source") != "source_zip_permission_bits"
            or not isinstance(origin, dict) or type(origin.get("bytes")) is not int or origin["bytes"] <= 0
            or not isinstance(origin.get("sha256"), str) or not re.fullmatch(r"[0-9a-f]{64}", origin["sha256"])):
        raise ValueError("Content checkpoint has invalid source archive provenance.")
    entries = metadata.get("files")
    if not isinstance(entries, list) or not entries or len(entries) > MAX_FILES + 1:
        raise ValueError("Content checkpoint has an invalid logical file count.")
    paths, blobs, logical_bytes = {}, {}, 0
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("Content checkpoint file entry must be an object.")
        path, size, digest, mode = (entry.get(key) for key in ("path", "bytes", "sha256", "mode"))
        if not isinstance(path, str):
            raise ValueError("Content checkpoint file path must be a string.")
        safe_member(path)
        if path in paths or type(size) is not int or size < 0:
            raise ValueError("Content checkpoint has duplicate paths or invalid sizes.")
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError("Content checkpoint has an invalid content digest.")
        if type(mode) is not int or not 0 <= mode <= 0o777:
            raise ValueError("Content checkpoint only supports regular file permission bits.")
        blob = "blobs/" + digest
        if entry.get("blob") != blob:
            raise ValueError("Content checkpoint blob reference is not canonical.")
        if blob in blobs and blobs[blob]["bytes"] != size:
            raise ValueError("Content checkpoint aliases disagree about blob size.")
        paths[path], blobs[blob] = entry, entry
        logical_bytes += size
    for path in paths:
        if any(parent.as_posix() in paths for parent in PurePosixPath(path).parents):
            raise ValueError("Content checkpoint file and directory paths conflict.")
    if logical_bytes + source.getinfo("checkpoint.json").file_size > max_bytes:
        raise ValueError("Checkpoint exceeds the logical restored-size limit.")
    if set(source.namelist()) != set(blobs) | {"checkpoint.json"}:
        raise ValueError("Content checkpoint has missing or unindexed blobs.")
    for blob, entry in blobs.items():
        if source.getinfo(blob).file_size != entry["bytes"]:
            raise ValueError("Content checkpoint blob size does not match its index.")
        copy_verified(source, blob, entry)
    original = paths.get("checkpoint.json")
    if original is None or original["bytes"] > MAX_INDEX_BYTES or metadata.get("source_manifest_sha256") != original["sha256"]:
        raise ValueError("Content checkpoint has no valid original index.")
    previous = json.loads(source.read(original["blob"]))
    if not isinstance(previous, dict) or not (previous.get("schema") == CONTINUATION_SCHEMA or
            ("schema" not in previous and previous.get("schema_version") == 1 and
             previous.get("state") == "in_progress_recovery_checkpoint")):
        raise ValueError("Content checkpoint original index is not a continuation archive.")
    old_files = previous.get("files")
    if not isinstance(old_files, list) or len(old_files) != len(paths) - 1:
        raise ValueError("Content checkpoint does not preserve its original file inventory.")
    old_paths = set()
    for entry in old_files:
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            raise ValueError("Content checkpoint original inventory is malformed.")
        path = entry["path"]
        if path in old_paths or path == "checkpoint.json" or path not in paths:
            raise ValueError("Content checkpoint original inventory has duplicate or missing paths.")
        old_paths.add(path)
        if any(entry.get(key) != paths[path][key] for key in ("bytes", "sha256")):
            raise ValueError("Content checkpoint does not match the original path contents.")
    for key in ("revision", "state", "notes", "published_checkpoint"):
        if metadata.get(key) != previous.get(key):
            raise ValueError("Content checkpoint changed original provenance.")
    metadata["summary"] = {
        "kind": "engineering_continuation", "files": len(entries),
        "source_payload_files": len(entries) - 1, "unique_blobs": len(blobs),
        "uncompressed_bytes": logical_bytes, "revision": metadata.get("revision"),
        "published_checkpoint": metadata.get("published_checkpoint"),
        "render_profile": "preserved_artifacts", "payload_hashes_verified": True,
    }
    return metadata


def compact_continuation(archive, output, *, max_bytes=1024**3, max_archive_bytes=None):
    """Lossless continuation transport; an already-v2 input is copied exactly."""
    archive, output = Path(archive).resolve(), Path(output).resolve()
    if archive == output or output.exists():
        raise ValueError("Compact into a new archive; existing data is never overwritten.")
    before = archive.stat()
    identity_fields = ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns", "st_mode")
    identity = tuple(getattr(before, key) for key in identity_fields)
    metadata = inspect_archive(archive, max_bytes)
    if metadata["schema"] not in {CONTINUATION_SCHEMA, CONTENT_SCHEMA}:
        raise ValueError("Only continuation archives can be compacted.")
    digest = hashlib.sha256()
    with archive.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            digest.update(block)
    output.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix=".checkpoint-compact-", suffix=".zip", dir=output.parent)
    os.close(descriptor)
    temporary = Path(name)
    try:
        if metadata["schema"] == CONTENT_SCHEMA:
            shutil.copyfile(archive, temporary)
            if max_archive_bytes is not None and temporary.stat().st_size > max_archive_bytes:
                raise ValueError("Compacted checkpoint exceeds the compressed archive limit.")
            checked = inspect_archive(temporary, max_bytes)
            if tuple(getattr(archive.stat(), key) for key in identity_fields) != identity:
                raise ValueError("Source archive changed during compaction.")
            sync_archive(temporary)
            os.link(temporary, output)  # Atomic no-replace publication; temporary is removed below.
            return {"archive": str(output), "archive_bytes": output.stat().st_size,
                    "source_archive": metadata["source_archive"], "already_compact": True, **checked["summary"]}
        entries, written = [], set()
        with zipfile.ZipFile(archive) as source, zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as target:
            raw_index = source.read("checkpoint.json")
            old_files = metadata["files"] + [{"path": "checkpoint.json", "bytes": len(raw_index),
                                               "sha256": hashlib.sha256(raw_index).hexdigest()}]
            for old in sorted(old_files, key=lambda row: row["path"]):
                mode = stat.S_IMODE(source.getinfo(old["path"]).external_attr >> 16)
                if mode & ~0o777:
                    raise ValueError("Special file permission bits are not supported.")
                blob = "blobs/" + old["sha256"]
                entry = {key: old[key] for key in ("path", "bytes", "sha256")}
                entry.update(blob=blob, mode=mode)
                if blob not in written:
                    info = zipfile.ZipInfo(blob, date_time=(1980, 1, 1, 0, 0, 0))
                    info.compress_type = zipfile.ZIP_DEFLATED
                    info._compresslevel = 6
                    with target.open(info, "w", force_zip64=True) as stream:
                        copy_verified(source, old["path"], entry, stream)
                    written.add(blob)
                else:
                    # A damaged duplicate must not be hidden by an intact alias.
                    copy_verified(source, old["path"], entry)
                entries.append(entry)
            compact = {key: value for key, value in metadata.items() if key not in {"schema", "schema_version", "files", "summary"}}
            compact.update(schema=CONTENT_SCHEMA, schema_version=2, files=entries,
                source_manifest_sha256=hashlib.sha256(raw_index).hexdigest(),
                source_archive={"sha256": digest.hexdigest(), "bytes": before.st_size},
                file_mode_source="source_zip_permission_bits")
            target.writestr("checkpoint.json", json_bytes(compact))
        if max_archive_bytes is not None and temporary.stat().st_size > max_archive_bytes:
            raise ValueError("Compacted checkpoint exceeds the compressed archive limit.")
        checked = inspect_archive(temporary, max_bytes)
        if tuple(getattr(archive.stat(), key) for key in identity_fields) != identity:
            raise ValueError("Source archive changed during compaction.")
        sync_archive(temporary)
        os.link(temporary, output)  # No existing file can be overwritten, including a publication race.
        return {"archive": str(output), "archive_bytes": output.stat().st_size,
                "source_archive": compact["source_archive"], **checked["summary"]}
    finally:
        temporary.unlink(missing_ok=True)


def relocated(value, mapping):
    """Only archived file paths move; runtime, identity and measured clocks stay."""
    if isinstance(value, str):
        return mapping.get(value, value)
    if isinstance(value, list):
        return [relocated(item, mapping) for item in value]
    if isinstance(value, dict):
        return {key: relocated(item, mapping) for key, item in value.items()}
    return value


def restore(archive, destination, *, max_bytes=1024**3):
    metadata = inspect_archive(archive, max_bytes)
    if os.name == "nt":
        windows_restore_paths(metadata["files"])
    destination = Path(destination).expanduser().absolute()
    if destination.exists() or destination.is_symlink():
        raise ValueError("Restore into a new directory; existing data is never overwritten.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".checkpoint-restore-", dir=destination.parent))
    try:
        with zipfile.ZipFile(archive) as source:
            for entry in metadata["files"]:
                target = stage / "original" / entry["path"]
                target.parent.mkdir(parents=True, exist_ok=True)
                member = entry["blob"] if metadata["schema"] == CONTENT_SCHEMA else entry["path"]
                with target.open("xb") as output:
                    copy_verified(source, member, entry, output)
                if metadata["schema"] == CONTENT_SCHEMA:
                    # POSIX applies all nine permission bits. Windows applies
                    # S_IWRITE (owner write) as its read-only file attribute.
                    target.chmod(entry["mode"])
        if metadata["schema"] in {CONTINUATION_SCHEMA, CONTENT_SCHEMA}:
            recovery = {
                "schema": metadata["schema"], "summary": metadata["summary"],
                "original_files": "original/", "render_only_files": None,
                "render_command": None,
                "notes": metadata.get("notes", []),
                "instruction": (
                    "Original bytes and measurement metadata are preserved under original/. "
                    "Open complete portable candidate packages with their documented application entry point. "
                    "Use the matching report-specific render script for saved arrays; no mesher, solver, "
                    "automatic code execution or standard nine-option report is started. "
                    "Historical absolute paths are not rewritten. Resume into a new work directory; "
                    "select restored CAD/cache/runtime locations explicitly."
                ),
            }
            if metadata["schema"] == CONTENT_SCHEMA:
                recovery["file_permissions"] = {
                    "recorded": "source_zip_permission_bits",
                    "applied": "windows_readonly_from_owner_write_bit" if os.name == "nt" else "posix_mode_bits",
                }
            (stage / "checkpoint.json").write_bytes(json_bytes(metadata))
            (stage / "recovery.json").write_bytes(json_bytes(recovery))
            os.rename(stage, destination)
            return {"directory": str(destination), **recovery}
        mapping = {entry["original_path"]: str(destination / "render" / entry["path"]) for entry in metadata["files"]}
        mapping.update({old: str(destination / "render" / member) for old, member in metadata.get("path_aliases", {}).items()})
        incomplete = {row["result"] for row in metadata["cases"] if row["state"] != "complete" and row["result"]}
        for entry in metadata["files"]:
            if entry["path"] in incomplete:
                continue
            original = stage / "original" / entry["path"]
            target = stage / "render" / entry["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.suffix == ".json" and target.name != "run-metadata.json":
                target.write_bytes(json_bytes(relocated(read_json(original), mapping)))
            else:
                shutil.copyfile(original, target)
        # Aggregates may lag the latest atomically written per-case result.
        # Rebuild only render views from finalized records, preserving originals.
        for root in metadata["roots"]:
            rows = [read_json(stage / "render" / row["result"]) for row in metadata["cases"]
                    if row["batch"] == root["label"] and row["state"] == "complete"]
            target = stage / "render" / root["prefix"] / ("results.json" if root["kind"] == "hex" else "measurements.json")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(json_bytes(rows))
        surface = [root for root in metadata["roots"]
                   if root["kind"] == "surface" and root.get("role") != "supplemental"]
        command = None
        if surface and metadata["summary"].get("render_profile", "complex_options") == "complex_options":
            argv = ["python", "scripts/reconstruction/complex_mesh_comparison.py"]
            for member in metadata["manifests"]:
                argv += ["--manifest", str(destination / "render" / member)]
            argv += ["--work-directory", str(destination / "render" / surface[0]["prefix"])]
            for root in surface[1:]:
                argv += ["--additional-work-directory", str(destination / "render" / root["prefix"])]
            for root in metadata["roots"]:
                if root["kind"] == "hex":
                    argv += ["--hex-results", str(destination / "render" / root["prefix"] / "results.json")]
                elif root.get("role") == "supplemental":
                    argv += ["--supplemental-work-directory", str(destination / "render" / root["prefix"])]
            argv += ["--render-only", "--output-directory", str(destination / "reports/images/complex-meshing"),
                     "--document", str(destination / "reports/complex-meshing-comparison.md")]
            command = shlex.join(argv)
        recovery = {"schema": SCHEMA, "summary": metadata["summary"], "cases": metadata["cases"],
                    "render_command": command, "original_files": "original/",
                    "render_only_files": "render/", "inputs_included": metadata["inputs_included"],
                    "instruction": "Do not run mesh workers in original/ or render/. Use a new batch for missing cases; keep old measurements unchanged and add the new batch when rendering. Custom campaigns must use their own render-only entry point; a standard nine-option report is not inferred."}
        (stage / "checkpoint.json").write_bytes(json_bytes(metadata))
        (stage / "recovery.json").write_bytes(json_bytes(recovery))
        os.rename(stage, destination)
        return {"directory": str(destination), **recovery}
    except BaseException:
        remove_restore_stage(stage)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    packing = commands.add_parser("pack")
    packing.add_argument("--work", action="append", required=True, help="NAME=/path/to/comparison-work")
    packing.add_argument("--supplemental-work", action="append", default=[],
                         help="NAME=/path/to/post-fix-batch, kept separate from the original comparison")
    packing.add_argument("--manifest", action="append", type=Path, required=True)
    packing.add_argument("--report", action="append", type=Path, default=[])
    packing.add_argument("--catalog", type=Path)
    packing.add_argument("--include-inputs", action="store_true", help="Also include explicitly referenced public/user-authorized CAD inputs")
    packing.add_argument("--output", type=Path, required=True)
    compacting = commands.add_parser("compact", help="Deduplicate an existing continuation v1 archive without changing its files")
    compacting.add_argument("archive", type=Path)
    compacting.add_argument("--output", type=Path, required=True)
    compacting.add_argument("--max-archive-mib", type=int, help="Optional compressed output limit, separate from the logical restore limit")
    for name in ("inspect", "restore"):
        sub = commands.add_parser(name)
        sub.add_argument("archive", type=Path)
        if name == "restore":
            sub.add_argument("--destination", type=Path, required=True)
    for sub in (packing, compacting, *[commands.choices[name] for name in ("inspect", "restore")]):
        sub.add_argument("--max-mib", type=int, default=1024)
    args = parser.parse_args()
    if args.max_mib <= 0:
        parser.error("--max-mib must be positive")
    if args.command == "compact" and args.max_archive_mib is not None and args.max_archive_mib <= 0:
        parser.error("--max-archive-mib must be positive")
    try:
        if args.command == "pack":
            supplemental = [label_path(value) for value in args.supplemental_work]
            result = pack(args.output, works=[label_path(value) for value in args.work] + supplemental,
                          supplemental_labels=[label for label, _ in supplemental], manifests=args.manifest,
                          reports=args.report, catalog=args.catalog, include_inputs=args.include_inputs,
                          max_bytes=args.max_mib * 1024**2)
        elif args.command == "compact":
            result = compact_continuation(args.archive, args.output, max_bytes=args.max_mib * 1024**2,
                max_archive_bytes=None if args.max_archive_mib is None else args.max_archive_mib * 1024**2)
        elif args.command == "inspect":
            data = inspect_archive(args.archive, args.max_mib * 1024**2)
            result = {"schema": data["schema"], "summary": data["summary"], "cases": data.get("cases", [])}
        else:
            result = restore(args.archive, args.destination, max_bytes=args.max_mib * 1024**2)
    except (ValueError, OSError, zipfile.BadZipFile) as exc:
        parser.exit(1, f"Checkpoint error: {exc}\n")
    print(json_bytes(result).decode(), end="")


if __name__ == "__main__":
    main()
