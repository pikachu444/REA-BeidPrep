"""Bind saved Tet bytes to the CAD used to generate them."""
from __future__ import annotations

from hashlib import file_digest
import json
from pathlib import Path
import re

import numpy as np


_MSH_BINDING = re.compile(rb"\$Comments\nREA source CAD sha256: ([0-9a-f]{64})\n\$EndComments\n?\Z")
_CAD_SUFFIXES = {".step", ".stp", ".brep"}


def digest(path):
    with Path(path).open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def bind_gmsh_seed(seed, source):
    """Append a standard ignored MSH comment after writing the seed."""
    with Path(seed).open("ab") as stream:
        stream.write(("\n$Comments\nREA source CAD sha256: " + digest(source)
                      + "\n$EndComments\n").encode("ascii"))


def generation_record(folder):
    """Read a possible old direct-generation record without changing inputs."""
    try:
        value = json.loads((Path(folder) / "report.json").read_text(encoding="utf8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def validate_seed_source(seed, source, *, record=None):
    seed, source = Path(seed), Path(source)
    source_hash = digest(source)
    stored = None
    if seed.suffix.lower() == ".npz":
        with np.load(seed, allow_pickle=False) as data:
            if "source_sha256" in data:
                value = data["source_sha256"]
                if value.shape != () or value.dtype.kind not in "US":
                    raise ValueError("The Tet seed has an invalid original CAD fingerprint")
                stored = str(value.item()) if value.dtype.kind == "U" else value.item().decode("ascii")
        kind = "npz_source_sha256"
    elif seed.suffix.lower() == ".msh":
        with seed.open("rb") as stream:
            stream.seek(max(0, seed.stat().st_size - 512))
            match = _MSH_BINDING.search(stream.read())
        stored = match.group(1).decode("ascii") if match else None
        kind = "msh_source_sha256"
    else:
        raise ValueError("A Tet4 NPZ or MSH seed is required")
    if stored is not None:
        if stored != source_hash:
            raise ValueError("The Tet seed belongs to a different original CAD file")
        return {"kind": kind, "cad_sha256": source_hash, "seed_sha256": digest(seed)}

    # Old complete packages recorded both hashes at direct CAD generation.
    # An unbound standalone checkpoint, or a checkpoint-derived report, cannot
    # manufacture this legacy exception merely by supplying another CAD file.
    record = record if isinstance(record, dict) else {}
    prior = record.get("seed_source_binding", {})
    if isinstance(prior, dict) and prior.get("kind") == "legacy_generation_record":
        record = prior.get("generation_record", {})
    if not isinstance(record, dict):
        record = {}
    reference = record.get("reference_cad", {})
    if not isinstance(reference, dict):
        reference = {}
    seed_hash = digest(seed)
    if (record.get("accepted") is not True
            or record.get("method") != "ordered-simplex-thirding"
            or record.get("seed") not in {"Netgen OCC", "Gmsh Delaunay"}
            or Path(str(record.get("input", ""))).suffix.lower() not in _CAD_SUFFIXES
            or record.get("sha256") != source_hash
            or (reference and "sha256" not in reference)
            or reference.get("sha256", source_hash) != source_hash
            or record.get("seed_checkpoint_sha256") != seed_hash):
        raise ValueError("The Tet seed has no verified original CAD fingerprint or direct-generation record")
    origin = {key: record[key] for key in ("accepted", "method", "seed", "input", "sha256",
                                          "seed_checkpoint_sha256")}
    if reference:
        origin["reference_cad"] = {"sha256": reference["sha256"]}
    return {"kind": "legacy_generation_record", "cad_sha256": source_hash,
            "seed_sha256": seed_hash, "generation_record": origin}
