#!/usr/bin/env python3
"""Reproduce the bounded BeidPrep package investigation with REA.

Requires an existing innoextract and REA CLI (or npm's npx). It never executes
BeidPrep, registers an MCP server, or changes the target. Keep the output outside
the repository: it contains third-party application files for local inspection.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

INSTALLER_SHA256 = "dcb5b195b1b789f277701d454d5d1799128e322288de6875e17ebb89b5e0916f"
REA_VERSION = "7.0.0"
PROBES = (
    "mesh_morph_field", "cad_midsurface", "editing_panel_washer",
    "editing_panel_washer_batch", "mesh_quality_check", "tetra_fastfill_ui",
)


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def run(command: list[str], output: Path, timeout: int = 900) -> None:
    """Keep exact argv and output, including a failed command's diagnostics."""
    output.with_suffix(output.suffix + ".command.json").write_text(
        json.dumps(command, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    with output.open("w", encoding="utf-8") as stdout, output.with_suffix(
        output.suffix + ".stderr.txt"
    ).open("w", encoding="utf-8") as stderr:
        result = subprocess.run(command, stdout=stdout, stderr=stderr, timeout=timeout)
    if result.returncode:
        raise RuntimeError(f"Command failed ({result.returncode}); see {output}")


def summarize_pyc(evidence: dict) -> dict:
    result = evidence["normalized_result"]
    objects = result.get("code_objects", [])
    names = sorted({name for item in objects for name in item.get("names", [])})
    return {
        "evidence_id": evidence["evidence_id"],
        "sha256": result["artifact"]["sha256"],
        "python_version": result["header"]["python_version"],
        "code_object_count": len(objects),
        "pyarmor_wrapper_observed": "__pyarmor__" in names,
        "visible_code_names": [item["name"] for item in objects],
        "visible_bytecode_bytes": [item["bytecode"]["bytes"] for item in objects],
        "source_recovered": False,
        "limitations": evidence.get("limitations", []),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("installer", type=Path)
    parser.add_argument("output", type=Path, help="New directory outside this repository")
    parser.add_argument("--innoextract", required=True, help="Path to innoextract 1.13.0 or compatible")
    parser.add_argument("--rea", help="Existing REA executable; otherwise use pinned npx package")
    parser.add_argument("--expected-sha256", default=INSTALLER_SHA256)
    parser.add_argument("--application-name", default="BeidPrep_2.0.1-beta.exe")
    args = parser.parse_args()
    installer = args.installer.resolve(strict=True)
    output = args.output.resolve()
    repository = Path(__file__).resolve().parents[2]
    if output == repository or repository in output.parents:
        parser.error("Choose an output directory outside the repository.")
    digest = sha256(installer)
    if digest.lower() != args.expected_sha256.lower():
        parser.error(f"Installer SHA-256 mismatch: {digest}; target has not been extracted.")
    if args.rea:
        rea = [str(Path(args.rea).resolve(strict=True))]
    else:
        npx = shutil.which("npx")
        if not npx:
            parser.error("REA or Node/npm is required; no installation was attempted.")
        rea = [npx, "-y", f"rea-agents@{REA_VERSION}"]
    extractor = str(Path(args.innoextract).resolve(strict=True))
    output.mkdir(parents=True, exist_ok=False)
    evidence = output / "evidence"
    evidence.mkdir()
    ledger = {
        "installer": {"name": installer.name, "sha256": digest, "bytes": installer.stat().st_size},
        "application_executed": False,
        "rea_command": rea,
        "probes": {},
        "stage": "started",
    }
    ledger_path = output / "findings.json"

    def save() -> None:
        ledger_path.write_text(json.dumps(ledger, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    save()
    try:
        run([extractor, "--version"], evidence / "innoextract-version.txt")
        run(rea + ["--version"], evidence / "rea-version.txt")
        run(rea + ["inspect-artifact", str(installer), "--detail", "summary",
                   "--evidence_output", str(evidence / "installer.bundle.json"), "--json"],
            evidence / "installer.summary.json")
        extracted = output / "installed-files"
        run([extractor, "--extract", "--output-dir", str(extracted), str(installer)],
            evidence / "innoextract.log")
        matches = list(extracted.rglob(args.application_name))
        if len(matches) != 1:
            raise RuntimeError(f"Expected one application named {args.application_name}; found {len(matches)}")
        app = matches[0]
        ledger["application"] = {"name": app.name, "sha256": sha256(app), "bytes": app.stat().st_size}
        run(rea + ["inspect-artifact", str(app), "--detail", "summary",
                   "--evidence_output", str(evidence / "application.bundle.json"), "--json"],
            evidence / "application.summary.json")
        summary = json.loads((evidence / "application.summary.json").read_text(encoding="utf-8"))
        view = summary["summary"]["normalized_result"]
        ledger["inventory"] = view["summary"]
        ledger["inventory_evidence_id"] = view["parent_evidence_id"]
        ledger["stage"] = "inventoried"
        save()
        unpacked = output / "python-files"
        run(rea + ["extract-artifact", str(app), "--output-root", str(unpacked),
                   "--detail", "summary", "--evidence_output", str(evidence / "extraction.bundle.json"), "--json"],
            evidence / "extraction.summary.json")
        for name in PROBES:
            paths = list(unpacked.rglob(name + ".pyc"))
            if len(paths) != 1:
                ledger["probes"][name] = {"status": "missing-or-ambiguous", "count": len(paths)}
            else:
                result_path = evidence / (name + ".json")
                run(rea + ["inspect-python-pyc", str(paths[0]), "--json"], result_path)
                ledger["probes"][name] = summarize_pyc(json.loads(result_path.read_text(encoding="utf-8")))
            save()
        ledger["stage"] = "bounded-investigation-complete"
        ledger["algorithm_equivalence_verified"] = False
        save()
        print(ledger_path)
        return 0
    except (OSError, RuntimeError, subprocess.TimeoutExpired, ValueError, KeyError) as error:
        ledger["stage"] = "incomplete"
        ledger["error"] = str(error)
        save()
        print(f"Investigation incomplete: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
