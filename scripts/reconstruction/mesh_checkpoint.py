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
import os
from pathlib import Path, PurePosixPath
import re
import shlex
import shutil
import stat
import tempfile
import zipfile

SCHEMA = "caelab-mesh-checkpoint/1"
CONTINUATION_SCHEMA = "caelab-work-checkpoint/1"
SURFACE_METHODS = ("source", "tri", "quad-dom", "quad-dom-structured", "quad-only", "quad-only-structured", "tet")
HEX_METHODS = ("prepared_hex", "revolved_hex", "hybrid_hex")
TERMINAL = {"generated", "partial_display", "failed", "rejected", "not_applicable", "timeout", "resource_limit", "unsupported"}
WORK_SUFFIXES = {".json", ".npz", ".msh", ".log", ".runtime-info", ".xao"}
INPUT_SUFFIXES = {".step", ".stp", ".brep", ".brp"}
REPORT_SUFFIXES = {".md", ".json", ".png", ".jpg", ".jpeg", ".pdf", ".csv"}
MAX_FILES = 20000


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf8")


def safe_member(name):
    path = PurePosixPath(name)
    if (not name or "\\" in name or ":" in name or path.is_absolute()
            or any(part in {"", ".", ".."} for part in name.split("/"))):
        raise ValueError(f"Unsafe archive path: {name!r}")
    return path


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf8"))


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
        with temporary.open("rb") as stream:
            os.fsync(stream.fileno())
        os.replace(temporary, output)
        return {"archive": str(output), "archive_bytes": output.stat().st_size, **metadata["summary"]}
    finally:
        temporary.unlink(missing_ok=True)


def inspect_archive(archive, max_bytes=1024**3):
    with zipfile.ZipFile(archive) as source:
        infos = source.infolist()
        names = [entry.filename for entry in infos]
        if len(infos) > MAX_FILES + 1 or len(set(names)) != len(names):
            raise ValueError("Checkpoint has too many or duplicate entries.")
        if sum(entry.file_size for entry in infos) > max_bytes:
            raise ValueError("Checkpoint exceeds the uncompressed-size limit.")
        for entry in infos:
            safe_member(entry.filename)
            mode = entry.external_attr >> 16
            if entry.is_dir() or stat.S_ISLNK(mode) or (stat.S_IFMT(mode) not in (0, stat.S_IFREG)):
                raise ValueError("Checkpoint entries must be regular files.")
        if "checkpoint.json" not in names or source.getinfo("checkpoint.json").file_size > 32 * 1024**2:
            raise ValueError("Checkpoint index is missing or oversized.")
        metadata = json.loads(source.read("checkpoint.json"))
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
                digest = hashlib.sha256()
                with source.open(entry["path"]) as stream, target.open("xb") as output:
                    while block := stream.read(1024 * 1024):
                        digest.update(block)
                        output.write(block)
                if digest.hexdigest() != entry["sha256"]:
                    raise ValueError(f"Checkpoint payload is damaged: {entry['path']}")
        if metadata["schema"] == CONTINUATION_SCHEMA:
            recovery = {
                "schema": CONTINUATION_SCHEMA, "summary": metadata["summary"],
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
        shutil.rmtree(stage)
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
    for name in ("inspect", "restore"):
        sub = commands.add_parser(name)
        sub.add_argument("archive", type=Path)
        if name == "restore":
            sub.add_argument("--destination", type=Path, required=True)
    for sub in (packing, *[commands.choices[name] for name in ("inspect", "restore")]):
        sub.add_argument("--max-mib", type=int, default=1024)
    args = parser.parse_args()
    if args.max_mib <= 0:
        parser.error("--max-mib must be positive")
    try:
        if args.command == "pack":
            supplemental = [label_path(value) for value in args.supplemental_work]
            result = pack(args.output, works=[label_path(value) for value in args.work] + supplemental,
                          supplemental_labels=[label for label, _ in supplemental], manifests=args.manifest,
                          reports=args.report, catalog=args.catalog, include_inputs=args.include_inputs,
                          max_bytes=args.max_mib * 1024**2)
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
