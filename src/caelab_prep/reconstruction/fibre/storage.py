"""Versioned material library and resumable per-model workflow state."""

from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
import hashlib
import json
import os
import tempfile
from filelock import FileLock
import numpy as np
from .curves import StressStrain
from .mechanics import Orthotropy
from .calibration import CalibrationRequest, FitCandidate, CalibratedMaterial
from .curves import HardeningCurve
from .mapping import OrientationMapping


def _json(value):
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.generic):
        return value.item()
    raise TypeError(type(value).__name__)


def atomic_json(path, record):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = (
        json.dumps(
            record,
            default=_json,
            ensure_ascii=False,
            allow_nan=False,
            sort_keys=True,
            indent=2,
        )
        + "\n"
    )
    fd, name = tempfile.mkstemp(prefix=".fibre-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf8") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def request_record(request):
    record = asdict(request)
    record["curves"] = {str(a): c.to_record() for a, c in request.curves.items()}
    record["profile"] = [[float(w), np.asarray(a).tolist()] for w, a in request.profile]
    return record


def request_from_record(record):
    data = dict(record)
    data["curves"] = {int(a): StressStrain(**c) for a, c in data["curves"].items()}
    data["matrix"] = Orthotropy(**data["matrix"])
    data["reinforcement"] = Orthotropy(**data["reinforcement"])
    data["profile"] = tuple(
        (float(w), np.asarray(a, float)) for w, a in data.get("profile", ())
    )
    if data.get("failure_reference_spectrum") is not None:
        data["failure_reference_spectrum"] = tuple(data["failure_reference_spectrum"])
    result = CalibrationRequest(**data)
    result.validate()
    return result


def material_record(material):
    return {
        "schema": 1,
        "request": request_record(material.request),
        "candidate": asdict(material.candidate),
        "candidates": [asdict(c) for c in material.candidates],
        "ud_stiffness": material.ud_stiffness.tolist(),
        "master": material.master.curve.to_record(),
        "master_modulus": material.master.modulus,
        "measured": {str(a): c.to_record() for a, c in material.measured.items()},
        "moduli": material.moduli,
        "yield_ratios": material.yield_ratios,
        "confidence": material.confidence,
        "reasons": material.reasons,
        "machine_compliance": material.machine_compliance,
        "density": material.density,
        "alignment_cap": material.alignment_cap,
        "specimen_anisotropy": material.specimen_anisotropy,
    }


def material_from_record(record):
    if record.get("schema") != 1:
        raise ValueError("unsupported fibre material schema")

    def candidate(c):
        return FitCandidate(
            **dict(c, predicted={int(a): float(v) for a, v in c["predicted"].items()})
        )

    return CalibratedMaterial(
        request_from_record(record["request"]),
        candidate(record["candidate"]),
        tuple(candidate(c) for c in record["candidates"]),
        np.asarray(record["ud_stiffness"], float),
        HardeningCurve(StressStrain(**record["master"]), record["master_modulus"]),
        {int(a): StressStrain(**c) for a, c in record["measured"].items()},
        {int(a): float(v) for a, v in record["moduli"].items()},
        {int(a): float(v) for a, v in record["yield_ratios"].items()},
        record["confidence"],
        tuple(record["reasons"]),
        record["machine_compliance"],
        record["density"],
        record["alignment_cap"],
        record["specimen_anisotropy"],
    )


class MaterialLibrary:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)

    def entries(self):
        result = []
        for path in self.directory.glob("*.json"):
            record = json.loads(path.read_text(encoding="utf8"))
            if record.get("kind") == "fibre-material":
                result.append(
                    {
                        "id": record["id"],
                        "revision": record["revision"],
                        "name": record["material"]["request"]["name"],
                        "confidence": record["material"]["confidence"],
                        "modified": record["modified"],
                    }
                )
        return sorted(result, key=lambda r: r["name"].casefold())

    def save(self, material, *, entry_id=None, expected_revision=None):
        identity = entry_id or str(uuid4())
        from uuid import UUID

        UUID(identity)
        path = self.directory / (identity + ".json")
        with FileLock(str(path) + ".lock"):
            current = json.loads(path.read_text()) if path.exists() else None
            revision = current["revision"] if current else 0
            if expected_revision is not None and revision != expected_revision:
                raise ValueError(
                    "material library entry changed; reload before replacing it"
                )
            body = material_record(material)
            fingerprint = hashlib.sha256(
                json.dumps(body, sort_keys=True, default=_json).encode()
            ).hexdigest()
            record = {
                "kind": "fibre-material",
                "id": identity,
                "revision": revision + 1,
                "sha256": fingerprint,
                "modified": datetime.now(timezone.utc).isoformat(),
                "material": body,
            }
            atomic_json(path, record)
        return {"id": identity, "revision": revision + 1, "sha256": fingerprint}

    def load(self, entry_id):
        from uuid import UUID

        UUID(entry_id)
        record = json.loads(
            (self.directory / (entry_id + ".json")).read_text(encoding="utf8")
        )
        digest = hashlib.sha256(
            json.dumps(record["material"], sort_keys=True, default=_json).encode()
        ).hexdigest()
        if digest != record["sha256"]:
            raise ValueError("material library checksum mismatch")
        return material_from_record(record["material"]), {
            k: record[k] for k in ("id", "revision", "sha256")
        }


def mapping_record(mapping):
    # JSON null preserves unmatched tensors without nonstandard NaN literals.
    tensors = [
        a.tolist() if s != "unmatched" else None
        for a, s in zip(mapping.tensors, mapping.status)
    ]
    return dict(
        element_ids=mapping.element_ids.tolist(),
        tensors=tensors,
        status=mapping.status.tolist(),
        source_ids=mapping.source_ids.tolist(),
        reasons=mapping.reasons.tolist(),
        distance_limit_mm=mapping.distance_limit_mm,
        angle_limit_deg=mapping.angle_limit_deg,
        provenance=mapping.provenance,
    )


def mapping_from_record(record):
    data = dict(record)
    data["tensors"] = np.array(
        [a if a is not None else np.full((3, 3), np.nan) for a in data["tensors"]]
    )
    for key, dtype in [
        ("element_ids", np.int64),
        ("source_ids", np.int64),
        ("status", "U12"),
        ("reasons", "U32"),
    ]:
        data[key] = np.array(data[key], dtype=dtype)
    return OrientationMapping(**data)


def save_workflow(
    path,
    *,
    model_key,
    part_id,
    step,
    material=None,
    mapping=None,
    inputs=None,
    view=None,
    material_reference=None,
):
    if not 0 <= step <= 4:
        raise ValueError("invalid wizard step")
    record = {
        "kind": "fibre-workflow",
        "schema": 1,
        "model_key": model_key,
        "part_id": part_id,
        "step": step,
        "material": material_record(material) if material else None,
        "mapping": mapping_record(mapping) if mapping else None,
        "inputs": inputs or {},
        "view": view or {},
        "material_reference": material_reference,
    }
    atomic_json(path, record)


def load_workflow(path, *, model_key):
    record = json.loads(Path(path).read_text(encoding="utf8"))
    if record.get("kind") != "fibre-workflow" or record.get("schema") != 1:
        raise ValueError("unsupported fibre workflow file")
    if record["model_key"] != model_key:
        raise ValueError("workflow belongs to a different model snapshot")
    record["material"] = (
        material_from_record(record["material"]) if record["material"] else None
    )
    record["mapping"] = (
        mapping_from_record(record["mapping"]) if record["mapping"] else None
    )
    return record


def store_project_workflow(
    session,
    *,
    part_id,
    step,
    material=None,
    mapping=None,
    inputs=None,
    view=None,
    material_reference=None,
    source_files=None,
    expected_revision=None,
):
    """Save workflow JSON and binary mapping/source assets in one project Undo."""
    import io
    from ...application.feature_archives import store_feature
    from .workflow import model_key

    data = {
        "schema": 1,
        "model_key": model_key(session),
        "part_id": int(part_id),
        "step": int(step),
        "material": material_record(material) if material else None,
        "inputs": inputs or {},
        "view": view or {},
        "material_reference": material_reference,
    }
    files = dict(source_files or {})
    if mapping is not None:
        stream = io.BytesIO()
        np.savez_compressed(
            stream,
            element_ids=mapping.element_ids,
            tensors=mapping.tensors,
            status=mapping.status,
            source_ids=mapping.source_ids,
            reasons=mapping.reasons,
        )
        files["mapping.npz"] = stream.getvalue()
        data["mapping"] = {
            "distance_limit_mm": mapping.distance_limit_mm,
            "angle_limit_deg": mapping.angle_limit_deg,
            "provenance": mapping.provenance,
        }
    return store_feature(
        session, "fibre", data, files, expected_revision=expected_revision
    )


def load_project_workflow(session):
    import io
    from ...application.feature_archives import load_feature
    from .workflow import model_key

    archive = load_feature(session, "fibre")
    if archive is None:
        return None
    data = archive["data"]
    if data.get("schema") != 1:
        raise ValueError("unsupported fibre workflow archive")
    if data["model_key"] != model_key(session):
        raise ValueError("saved fibre workflow is stale because the model changed")
    data["material"] = (
        material_from_record(data["material"]) if data["material"] else None
    )
    if data.get("mapping"):
        with np.load(
            io.BytesIO(archive["files"]["mapping.npz"]), allow_pickle=False
        ) as arrays:
            data["mapping"] = OrientationMapping(
                **{
                    name: arrays[name].copy()
                    for name in (
                        "element_ids",
                        "tensors",
                        "status",
                        "source_ids",
                        "reasons",
                    )
                },
                **data["mapping"],
            )
    else:
        data["mapping"] = None
    data["source_files"] = {
        name: raw for name, raw in archive["files"].items() if name != "mapping.npz"
    }
    return data
