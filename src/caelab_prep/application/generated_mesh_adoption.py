"""Re-admit generated solids and check the coordinates actually written to RAD.

The generated mesh remains solver-neutral. Only the established solver family
profile crosses into the RAD document; unsupported transitions are never lost
or converted implicitly. SDK checks run in a disposable process, outside Qt.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import subprocess
import sys
from uuid import UUID

from ..cae_core.errors import PrepError
from .mesh_candidates import AssetDigest, NativeMesh, _sha


GENERATED_SOLID_SOURCES = frozenset({"revolved_hex_sweep", "hybrid_hex_core", "hybrid_assembly", "tet4_to_hex8"})


def require_supported_generated_solid(mesh):
    from .mesher_solver_gate import require_generated_mesh_support
    if mesh.source_kind not in GENERATED_SOLID_SOURCES or mesh.dimension != 3:
        raise PrepError("invalid_native_mesh", "Expected a generated solid candidate.")
    if any(cell.element_type == 7 for cell in mesh.elements):
        raise PrepError("solver_element_unsupported",
                        "Pyramid5 adoption is blocked: the degenerate /BRICK mapping has not passed "
                        "OpenCourant physical-output checks. No transition cells are omitted. "
                        "Use a verified Hex8 sweep or explicitly generate a pure Tet4 fallback.")
    require_generated_mesh_support(mesh, solver="opencourant", version="20261011")


@dataclass(frozen=True)
class GeneratedSolidAdmission:
    mesh: NativeMesh
    minimum_scaled_jacobian: float
    minimum_tet_sicn: float
    volumes: dict[int, float]
    source_original_path: str | None = None

    @classmethod
    def read(cls, native, *, solver_adoption=True):
        if native.source_kind == 'tet4_to_hex8':
            from .tet_hex_conversion import read_native_admission
            try:
                return read_native_admission(native, solver_adoption=solver_adoption)
            except PrepError:
                raise
            except (KeyError, TypeError, ValueError, OSError) as error:
                raise PrepError('invalid_native_mesh', 'Malformed Tet-to-Hex source assets.', {'reason': str(error)}) from error
        if solver_adoption:
            require_supported_generated_solid(native)
        elif native.source_kind not in GENERATED_SOLID_SOURCES or native.dimension != 3:
            raise PrepError("invalid_native_mesh", "Expected a generated solid candidate.")
        roles = ({"source", "msh", "metadata", "xao"} if native.source_kind == "revolved_hex_sweep"
                 else {"source", "request", "msh", "report"})
        if (native.source_kind != "revolved_hex_sweep" and isinstance(native.assets, tuple)
                and any(isinstance(a, AssetDigest) and a.kind == "original_source" for a in native.assets)):
            roles.add("original_source")
        if (not isinstance(native.assets, tuple) or len(native.assets) != len(roles)
                or any(not isinstance(a, AssetDigest) for a in native.assets)
                or {a.kind for a in native.assets} != roles or native.groups):
            raise PrepError("invalid_native_mesh", "The complete generated CAD, mesh and report assets are required.")
        assets = {a.kind: a for a in native.assets}
        for a in native.assets:
            if not isinstance(a.path, str) or _sha(a.path) != a.sha256:
                raise PrepError("candidate_changed", "A reviewed generated mesh asset changed.", {"asset": a.kind})
        try:
            admission = (cls._revolved(native, assets) if native.source_kind == "revolved_hex_sweep"
                         else cls._hybrid(native, assets))
        except PrepError:
            raise
        except (KeyError, TypeError, ValueError, OSError) as exc:
            raise PrepError("invalid_native_mesh", "Malformed generated mesh assets.", {"reason": str(exc)}) from exc
        if native != admission.mesh:
            raise PrepError("invalid_native_mesh", "Generated mesh values differ from their complete source assets.")
        if native.source_kind != "revolved_hex_sweep":
            original = admission.source_original_path
            if original is not None and (not isinstance(original, str) or not original.strip()):
                raise PrepError("invalid_native_mesh", "The original CAD path must be a nonempty string.")
            linked = assets.get("original_source")
            if linked and linked.sha256 != assets["source"].sha256:
                raise PrepError("candidate_changed", "The selected original CAD does not match the saved source snapshot.")
            if solver_adoption and original is None and linked is None:
                raise PrepError("original_source_required",
                    "This legacy hybrid candidate has no original CAD path. Choose the original CAD "
                    "in the source field and reopen the saved candidate; its hash must match the snapshot.")
        for a in native.assets:
            if _sha(a.path) != a.sha256:
                raise PrepError("candidate_changed", "A generated mesh asset changed while being inspected.")
        return admission

    @classmethod
    def _revolved(cls, native, assets):
        from .mesh_candidates import read_mesh_candidate
        from .revolved_mesh import build_revolved_sweep_candidate
        raw = json.loads(Path(assets["metadata"].path).read_text(encoding="utf8"))
        advanced = raw["recipe"]["advanced"]
        if advanced.get("block_partition") != "revolved" or not advanced.get("structured_blocks"):
            raise PrepError("invalid_native_mesh", "The source does not describe a revolved Hex8 sweep.")
        # Independently compares all MSH nodes, cells, owners and groups with JSON.
        metadata = Path(assets["metadata"].path)
        read_mesh_candidate(metadata, asset_root=metadata.parent)
        canonical = build_revolved_sweep_candidate(raw, metadata_path=metadata).native
        if any((e.element_type, e.order, len(e.node_ids)) != (5, 1, 8) for e in canonical.elements):
            raise PrepError("unsupported_mesh_family", "A revolved sweep must retain every linear Hex8 cell.")
        volumes = {int(tag): float(row["mesh_volume"]) for tag, row in raw["quality"]["by_volume"].items()}
        return cls(canonical, 0., 0., volumes)

    @classmethod
    def _hybrid(cls, native, assets):
        from ..adapters.msh_worker import read_msh
        from ..adapters.hybrid_hex_core_geometry import audit_assembly_faces, audit_faces
        from .hybrid_hex_core import _check_assembly_source, _native_mesh
        report = json.loads(Path(assets["report"].path).read_text(encoding="utf8"))
        request = json.loads(Path(assets["request"].path).read_text(encoding="utf8"))
        assembly = native.source_kind == "hybrid_assembly"
        if not report.get("ok") or request["assembly"] is not assembly:
            raise PrepError("invalid_native_mesh", "The generated solid report or ownership mode is inconsistent.")
        interface_policy = request.get("interface_policy", "conformal")
        for role in ("source", "request", "msh"):
            entry = report["assets"][role]
            if entry["sha256"] != assets[role].sha256 or entry["name"] != Path(assets[role].path).name:
                raise PrepError("candidate_changed", "Generated mesh assets differ from the stored report.")
        raw = read_msh(assets["msh"].path)
        if raw["format_version"] != "4.1" or report.get("sdk_reopen_verified") is not True:
            raise PrepError("invalid_native_mesh", "An SDK-verified MSH 4.1 artifact is required.")
        canonical = _native_mesh(raw, UUID(report["mesh_uuid"]), request["length_unit"], native.assets, assembly=assembly)
        nodes = {n.id: n.xyz for n in canonical.nodes}
        cells = {}
        by_part, by_surface, solid_groups = {}, {}, {}
        groups = {(g["dimension"], g["tag"]): g["name"] for g in raw["physical_groups"]}
        for block in raw["blocks"]:
            if block["dimension"] == 3:
                owner = block["entity_tag"]
                expected = f"CAD solid {owner}" if assembly else "CAD solid"
                if len(block["physical_tags"]) != 1 or groups.get((3, block["physical_tags"][0])) != expected:
                    raise PrepError("invalid_native_mesh", "Generated solid ownership differs from the published MSH.")
                physical_tag = block["physical_tags"][0]
                if solid_groups.setdefault(owner, physical_tag) != physical_tag:
                    raise PrepError("invalid_native_mesh", "A generated solid has inconsistent physical groups.")
                cells.setdefault(block["element_type"], []).extend(map(tuple, block["connectivity"]))
                by_part.setdefault(owner, {}).setdefault(block["element_type"], []).extend(map(tuple, block["connectivity"]))
            elif block["dimension"] == 2 and block["element_type"] == 2:
                by_surface.setdefault(block["entity_tag"], []).extend(map(tuple, block["connectivity"]))
            else:
                raise PrepError("unsupported_mesh_family", "The hybrid source contains an unexpected physical family.")
        owners = ({int(tag): row["owners"] for tag, row in report["surfaces"].items()}
                  if assembly else dict.fromkeys(by_surface, [1]))
        parts = {int(tag) for tag in report["parts"]} if assembly else {1}
        if set(by_part) != parts or len(set(solid_groups.values())) != len(parts) or set(owners) != set(by_surface):
            raise PrepError("invalid_native_mesh", "Generated source solids or surfaces have missing or ambiguous ownership.")
        if assembly:
            _check_assembly_source(report, owners, set(by_part), interface_policy=interface_policy)
        skin = [face for tag, faces in by_surface.items() if len(owners[tag]) == 1 for face in faces]
        face_audit = (audit_assembly_faces(nodes, by_part, skin, interface_policy=interface_policy)
                      if assembly else audit_faces(nodes, cells, skin))
        if face_audit != report["face_audit"]:
            raise PrepError("mesh_quality", "Generated solid faces no longer match the closed CAD skin.")
        if assembly:
            for solid, families in by_part.items():
                skin = [face if owners[tag][0] == solid else face[::-1]
                        for tag, faces in by_surface.items() if solid in owners[tag] for face in faces]
                used = {node for elements in families.values() for cell in elements for node in cell}
                if audit_faces({node: nodes[node] for node in used}, families, skin) != report["parts"][str(solid)]["face_audit"]:
                    raise PrepError("mesh_quality", "A generated assembly part failed its closed-face audit.")
        for tag, families in by_part.items():
            part_report = report["parts"][str(tag)] if assembly else report
            if set(families) == {4} and (request["allow_tet_fallback"] is not True or not part_report["fallback_reason"]):
                raise PrepError("invalid_native_mesh", "Pure Tet4 requires an explicit, reported fallback decision.")
        volumes = ({int(tag): float(row["mesh_volume"]) for tag, row in report["parts"].items()}
                   if assembly else {1: float(report["mesh_volume"])})
        return cls(canonical, float(request["min_scaled_jacobian"]), float(request["min_tet_sicn"]), volumes,
                   report.get("source_original_path"))

    def validate_coordinates(self, coordinates):
        """Check full SDK Jacobians and volumes after native field rounding."""
        if self.mesh.source_kind == 'tet4_to_hex8':
            from .tet_hex_conversion import validate_native_coordinates
            return validate_native_coordinates(self, coordinates)
        if (set(coordinates) != {n.id for n in self.mesh.nodes}
                or any(len(xyz) != 3 or not all(map(math.isfinite, xyz)) for xyz in coordinates.values())):
            raise PrepError("native_precision", "Native coordinates are missing or non-finite.")
        mesh_path = next(a.path for a in self.mesh.assets if a.kind == "msh")
        env = os.environ.copy()
        env["PYTHONPATH"] = os.pathsep.join(filter(None, (str(Path(__file__).resolve().parents[2]), env.get("PYTHONPATH"))))
        try:
            process = subprocess.run([sys.executable, "-m", __name__, mesh_path],
                input=json.dumps({"coordinates": coordinates, "volumes": self.volumes}),
                capture_output=True, text=True, env=env, timeout=60)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise PrepError("native_precision", "Generated mesh geometry validation did not complete.") from exc
        try:
            report = json.loads(process.stdout)
        except (TypeError, ValueError) as exc:
            raise PrepError("native_precision", "Generated mesh geometry validation did not complete.",
                            {"reason": process.stderr[-1000:]}) from exc
        if process.returncode or not report.get("ok"):
            raise PrepError("native_precision", "Native coordinate rounding invalidated the generated mesh.",
                            {"reason": report.get("error", process.stderr[-1000:])})
        counts = Counter(e.element_type for e in self.mesh.elements)
        families = {4: "tet4", 5: "hex8", 7: "pyramid5"}
        for typ, count in counts.items():
            row = report["quality"]["by_type"][families[typ]]
            floors = {"min_scaled_jacobian": self.minimum_scaled_jacobian,
                      "min_sdk_scaled_jacobian": 0., "min_det_jacobian": 0.,
                      "min_sicn": self.minimum_tet_sicn if typ == 4 else 0.}
            if (row["count"] != count or row["invalid_element_ids"] or any(
                    not math.isfinite(row[key]) or row[key] <= 0 or row[key] < floor
                    for key, floor in floors.items())):
                raise PrepError("native_precision", "Native field rounding violates the generated mesh quality limits.")
        for tag, expected in self.volumes.items():
            actual = report["quality"]["by_volume"][str(tag)]["mesh_volume"]
            if not math.isfinite(expected) or expected <= 0 or not math.isclose(actual, expected, rel_tol=1e-9):
                raise PrepError("native_precision", "Native coordinates changed the generated solid volume.")


def read_generated_solid_candidate(path, *, source_path=None):
    """Recover a complete saved candidate without rerunning CAD meshing.

    Unsupported native families may still be recovered for neutral preview;
    the separate admission boundary continues to refuse their solver adoption.
    """
    from .hybrid_hex_core import HybridHexCoreCandidate, _native_mesh
    from .hybrid_assembly import HybridAssemblyCandidate
    from .revolved_mesh import build_revolved_sweep_candidate
    from ..adapters.msh_worker import read_msh
    path = Path(path).expanduser().resolve()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if raw.get('format') == 'caelab-tet4-to-hex8' or raw.get('source_kind') == 'tet4_to_hex8':
            from .tet_hex_conversion import load_tet_hex_candidate
            return load_tet_hex_candidate(path)
        if raw.get("recipe", {}).get("advanced", {}).get("block_partition") == "revolved":
            candidate = build_revolved_sweep_candidate(raw, metadata_path=path)
        else:
            assets = []
            for role in ("source", "request", "msh"):
                entry = raw["assets"][role]
                if Path(entry["name"]).name != entry["name"]:
                    raise PrepError("invalid_candidate", "Saved hybrid assets must remain in their candidate folder.")
                assets.append(AssetDigest(role, str(path.parent / entry["name"]), entry["sha256"]))
            assets.append(AssetDigest("report", str(path), _sha(path)))
            if source_path is not None:
                original = Path(source_path).expanduser().resolve()
                assets.append(AssetDigest("original_source", str(original), _sha(original)))
            request = json.loads(Path(assets[1].path).read_text(encoding="utf-8"))
            native = _native_mesh(read_msh(assets[2].path), UUID(raw["mesh_uuid"]), request["length_unit"],
                                  tuple(assets), assembly=request["assembly"])
            candidate = (HybridAssemblyCandidate(native, raw, Path(assets[2].path), path) if request["assembly"] else
                         HybridHexCoreCandidate(native, Path(assets[2].path), path, raw["quality"], raw["face_audit"],
                             raw["core_audit"], raw["cad_volume"], raw["mesh_volume"], raw["backend_version"], raw["fallback_reason"]))
        admission = GeneratedSolidAdmission.read(candidate.native, solver_adoption=False)
        admission.validate_coordinates({node.id: node.xyz for node in candidate.native.nodes})
        return candidate
    except PrepError:
        raise
    except (KeyError, TypeError, ValueError, OSError) as exc:
        raise PrepError("invalid_candidate", "Cannot recover the complete generated mesh assets.", {"reason": str(exc)}) from exc


def _inspect_written_coordinates(path, payload):
    import gmsh
    from ..adapters.gmsh_quality import inspect_mesh_quality
    gmsh.initialize(interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.open(path)
        for tag, xyz in payload["coordinates"].items():
            gmsh.model.mesh.setNode(int(tag), xyz, [])
        return inspect_mesh_quality(gmsh, cad_volumes={int(k): v for k, v in payload["volumes"].items()})
    finally:
        gmsh.finalize()


if __name__ == "__main__":
    try:
        result = {"ok": True, "quality": _inspect_written_coordinates(sys.argv[1], json.load(sys.stdin))}
    except Exception as exc:
        result = {"ok": False, "error": str(exc)}
    print(json.dumps(result, allow_nan=False))
    raise SystemExit(0 if result["ok"] else 1)
