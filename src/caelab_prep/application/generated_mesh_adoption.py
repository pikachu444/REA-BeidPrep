"""Re-admit generated solids and check the coordinates actually written to RAD.

The generated mesh remains solver-neutral. Only the established solver family
profile crosses into the RAD document; unsupported transitions are never lost
or converted implicitly. SDK checks run in a disposable process, outside Qt.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
import json
import math
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import subprocess
import sys
from uuid import UUID

from ..cae_core.errors import PrepError
from .mesh_candidates import AssetDigest, NativeMesh, _sha


GENERATED_SOLID_SOURCES = frozenset({"revolved_hex_sweep", "hybrid_hex_core", "hybrid_assembly", "tet4_to_hex8", "pyramid_free"})


def _saved_boundary_input_paths(request, report, assets, *, required):
    """Admit historical input paths from a verified saved-boundary request.

    The selected package may since have moved or been deleted. Its recorded
    hashes must agree with the captured candidate's provenance; protection does
    not depend on the historical files still existing at their former paths.
    """
    if request.get('boundary_backend') != 'saved_netgen_cad_boundary':
        return ()
    keys = ('original_input_paths', 'boundary_input_files')
    if not any(key in document for document in (request, report) for key in keys):
        if required:
            raise PrepError('original_source_required',
                'This saved-boundary candidate has no selected-package paths. Reopen it with the original '
                'Netgen boundary package before adoption; its recorded source and mesh hashes must match.')
        return ()
    paths, files = (request.get(key) for key in keys)
    def absolute(value):
        # These are recorded origins, which may belong to a different OS.
        return isinstance(value, str) and bool(value.strip()) and (PurePosixPath(value).is_absolute() or PureWindowsPath(value).is_absolute())
    if (not isinstance(paths, list) or not paths or not all(map(absolute, paths))
            or not isinstance(files, list) or len(files) not in (3, 4)
            or any(not isinstance(entry, dict) or set(entry) != {'role', 'path', 'sha256'}
                   or not isinstance(entry['role'], str) or not absolute(entry['path']) or not isinstance(entry['sha256'], str)
                   or re.fullmatch(r'[0-9a-f]{64}', entry['sha256']) is None for entry in files)
            or any(report.get(key) != request.get(key) for key in keys)):
        raise PrepError('invalid_native_mesh', 'Saved Netgen boundary origin paths or file digests are incomplete or inconsistent.')
    by_role = {entry['role']: entry for entry in files}
    if len(by_role) != len(files) or set(by_role) not in ({'cad', 'report', 'mesh'}, {'cad', 'manifest', 'report', 'mesh'}):
        raise PrepError('invalid_native_mesh', 'A saved boundary needs CAD, report and mesh roles, plus its manifest when recorded.')
    for role, expected in (('report', 'report.json'), ('mesh', 'mesh.npz'), ('manifest', 'archive.json')):
        if role in by_role and PureWindowsPath(by_role[role]['path']).name != expected:
            raise PrepError('invalid_native_mesh', 'A selected boundary file has an invalid role or filename.')
    cad = by_role['cad']
    if (Path(cad['path']).suffix.lower() not in ('.step', '.stp', '.iges', '.igs', '.brep', '.brp')
            or cad['sha256'] != assets['source'].sha256):
        raise PrepError('candidate_changed', 'The selected boundary CAD does not match the captured candidate source.')
    parents = {PureWindowsPath(entry['path']).parent for entry in files}
    hashes = {PureWindowsPath(entry['path']).name: entry['sha256'] for entry in files}
    reuse = report.get('boundary_reuse')
    if (len(parents) != 1 or len(hashes) != len(files) or not isinstance(reuse, dict)
            or request.get('boundary_input_sha256') != hashes
            or report.get('boundary_input_sha256') != hashes
            or reuse.get('boundary_input_sha256') != hashes):
        raise PrepError('candidate_changed', 'The selected boundary file identities differ from the captured generation request.')
    original = report.get('source_original_path')
    if not absolute(original) or not {original, *(entry['path'] for entry in files)} <= set(paths):
        raise PrepError('original_source_required', 'Preserve the original CAD and every selected boundary-package path before adoption.')
    return tuple(paths)


def _saved_boundary_snapshot_paths(request, report, assets, *, required):
    """Verify captured boundary bytes and return their current portable paths.

    Capturing a CadMeshArchive can rewrite its report/NPZ bytes, so snapshot
    digests are separate from the selected input digests. Reading hashes avoids
    materializing a second copy of all original boundary arrays at adoption.
    """
    if request.get('boundary_backend') != 'saved_netgen_cad_boundary':
        return ()
    key = 'boundary_snapshot_sha256'
    if key not in request and key not in report:
        if required:
            raise PrepError('original_source_required',
                'This saved-boundary candidate has no complete captured boundary. Reopen it with the original '
                'Netgen boundary package before adoption; its recorded source and mesh hashes must match.')
        return ()
    hashes = request.get(key)
    if (not isinstance(hashes, dict) or len(hashes) not in (3, 4) or report.get(key) != hashes
            or any(not isinstance(name, str) or Path(name).name != name or PureWindowsPath(name).name != name
                   or not isinstance(digest, str) or re.fullmatch(r'[0-9a-f]{64}', digest) is None
                   for name, digest in hashes.items())):
        raise PrepError('invalid_native_mesh', 'Captured boundary file names or digests are incomplete or inconsistent.')
    sources = set(hashes) - {'report.json', 'mesh.npz', 'archive.json'}
    if (not {'report.json', 'mesh.npz'} <= set(hashes) or len(sources) != 1
            or Path(next(iter(sources))).suffix.lower() not in ('.step', '.stp', '.iges', '.igs', '.brep', '.brp')):
        raise PrepError('invalid_native_mesh', 'A captured boundary needs one CAD source, report, arrays and optional manifest.')
    source = next(iter(sources))
    if hashes[source] != assets['source'].sha256:
        raise PrepError('candidate_changed', 'Captured boundary CAD differs from the generated candidate source.')
    folder = Path(assets['report'].path).resolve().parent / 'boundary-input'
    paths = tuple(str(folder / name) for name in hashes)
    for name, path in zip(hashes, paths):
        if not Path(path).is_file() or _sha(path) != hashes[name]:
            raise PrepError('candidate_changed', 'A captured boundary file changed or is missing.', {'file': name})
    return paths


def require_supported_generated_solid(mesh, *, solver_selection=None):
    from .mesher_solver_gate import require_generated_mesh_support
    if mesh.source_kind not in GENERATED_SOLID_SOURCES or mesh.dimension != 3:
        raise PrepError("invalid_native_mesh", "Expected a generated solid candidate.")
    if solver_selection is None and any(cell.element_type == 7 for cell in mesh.elements):
        raise PrepError("solver_element_unsupported",
                        "Pyramid5 adoption is blocked: the degenerate /BRICK mapping has not passed "
                        "OpenCourant physical-output checks. No transition cells are omitted. "
                        "Use a verified Hex8 sweep or explicitly generate a pure Tet4 fallback.")
    if solver_selection is not None:
        from .solver_capabilities import verify_solver_selection
        solver_selection = verify_solver_selection(solver_selection)
    require_generated_mesh_support(mesh, solver="opencourant",
        version=solver_selection.profile_id if solver_selection is not None else "20261011",
        solver_selection=solver_selection)


@dataclass(frozen=True)
class GeneratedSolidAdmission:
    mesh: NativeMesh
    minimum_scaled_jacobian: float
    minimum_tet_sicn: float
    volumes: dict[int, float]
    source_original_path: str | None = None
    original_input_paths: tuple[str, ...] = ()

    @classmethod
    def read(cls, native, *, solver_adoption=True, solver_selection=None):
        if native.source_kind == 'pyramid_free':
            from .pyramid_free import read_native_admission
            try:
                return read_native_admission(native, solver_adoption=solver_adoption, solver_selection=solver_selection)
            except (PrepError, InterruptedError):
                raise
            except (KeyError, TypeError, ValueError, OSError) as error:
                raise PrepError('invalid_native_mesh', 'Malformed pyramid-free source package.', {'reason': str(error)}) from error
        if native.source_kind == 'tet4_to_hex8':
            from .tet_hex_conversion import read_native_admission
            try:
                return read_native_admission(native, solver_adoption=solver_adoption)
            except (PrepError, InterruptedError):
                raise
            except (KeyError, TypeError, ValueError, OSError) as error:
                raise PrepError('invalid_native_mesh', 'Malformed Tet-to-Hex source assets.', {'reason': str(error)}) from error
        if solver_adoption:
            require_supported_generated_solid(native, solver_selection=solver_selection)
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
        if native.source_kind != 'revolved_hex_sweep':
            try:
                request = json.loads(Path(assets['request'].path).read_text(encoding='utf8'))
                report = json.loads(Path(assets['report'].path).read_text(encoding='utf8'))
                paths = _saved_boundary_input_paths(request, report, assets, required=solver_adoption)
                paths += _saved_boundary_snapshot_paths(request, report, assets, required=solver_adoption)
                selected = report.get("selection_source_paths", [])
                if not isinstance(selected, list) or not all(isinstance(p, str) and
                        (PurePosixPath(p).is_absolute() or PureWindowsPath(p).is_absolute()) for p in selected):
                    raise PrepError("invalid_native_mesh", "Invalid CAD source path in the saved method selection.")
                admission = replace(admission, original_input_paths=tuple(dict.fromkeys((*paths, *selected))))
            except (KeyError, TypeError, ValueError, OSError) as error:
                raise PrepError('invalid_native_mesh', 'Malformed saved boundary source assets.', {'reason': str(error)}) from error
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
        if canonical != native:
            raise PrepError("invalid_native_mesh", "Generated mesh values differ from their complete source assets.")
        # The immutable input is now byte-for-value equivalent to the complete
        # MSH reconstruction. Release that duplicate before the face audit,
        # whose face-owner inventory can be larger than the physical mesh.
        del canonical
        if request.get("field_backend") is not None or report.get("field_backend") is not None:
            from .field_hex import ENGINE, verify_field_export
            if assembly or request.get("field_backend") != ENGINE or report.get("field_backend") != ENGINE:
                raise PrepError("invalid_native_mesh", "Inconsistent field-aligned CAD ownership or engine.")
            verify_field_export(raw, report)
            return cls(native, float(request["min_scaled_jacobian"]), float(request["min_tet_sicn"]),
                       {report["solid"]: float(report["mesh_volume"])}, report.get("source_original_path"))
        nodes = {n.id: n.xyz for n in native.nodes}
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
                connectivity = tuple(map(tuple, block["connectivity"]))
                cells.setdefault(block["element_type"], []).extend(connectivity)
                by_part.setdefault(owner, {}).setdefault(block["element_type"], []).extend(connectivity)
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
        return cls(native, float(request["min_scaled_jacobian"]), float(request["min_tet_sicn"]), volumes,
                   report.get("source_original_path"))

    def validate_coordinates(self, coordinates, *, reference_cad=None):
        """Check full SDK Jacobians and volumes after native field rounding."""
        if self.mesh.source_kind == 'pyramid_free':
            from .pyramid_free import validate_native_coordinates
            return validate_native_coordinates(self, coordinates)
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
                input=json.dumps({"coordinates": coordinates, "volumes": self.volumes,
                                  "reference_cad": str(reference_cad) if reference_cad is not None else None}),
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
        families = {4: "tet4", 5: "hex8", 6: "wedge6", 7: "pyramid5"}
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
        return report["quality"]


def read_generated_solid_candidate(path, *, source_path=None):
    """Recover a complete saved candidate without rerunning CAD meshing.

    Unsupported native families may still be recovered for neutral preview;
    the separate admission boundary continues to refuse their solver adoption.
    """
    candidate, _ = _reopen_with_quality(path, source_path=source_path)
    return candidate


def _reopen_with_quality(path, *, source_path=None, reference_cad=None):
    from .hybrid_hex_core import HybridHexCoreCandidate, _native_mesh
    from .hybrid_assembly import HybridAssemblyCandidate
    from .revolved_mesh import build_revolved_sweep_candidate
    from ..adapters.msh_worker import read_msh
    path = Path(path).expanduser().resolve()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise PrepError("invalid_candidate", "A saved report must be a JSON object.")
        if raw.get('method') == 'ordered-simplex-thirding':
            from .pyramid_free import load_pyramid_free_candidate
            candidate = load_pyramid_free_candidate(path)
            return candidate, candidate.audit
        if raw.get('format') == 'caelab-tet4-to-hex8' or raw.get('source_kind') == 'tet4_to_hex8':
            from .tet_hex_conversion import load_tet_hex_candidate
            return load_tet_hex_candidate(path), None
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
            if not isinstance(request, dict):
                raise PrepError("invalid_candidate", "A saved request must be a JSON object.")
            native = _native_mesh(read_msh(assets[2].path), UUID(raw["mesh_uuid"]), request["length_unit"],
                                  tuple(assets), assembly=request["assembly"])
            candidate = (HybridAssemblyCandidate(native, raw, Path(assets[2].path), path) if request["assembly"] else
                         HybridHexCoreCandidate(native, Path(assets[2].path), path, raw["quality"], raw["face_audit"],
                             raw["core_audit"], raw["cad_volume"], raw["mesh_volume"], raw["backend_version"], raw["fallback_reason"]))
        admission = GeneratedSolidAdmission.read(candidate.native, solver_adoption=False)
        quality = admission.validate_coordinates({n.id: n.xyz for n in candidate.native.nodes}, reference_cad=reference_cad)
        return candidate, quality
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
        quality = inspect_mesh_quality(gmsh, cad_volumes={int(k): v for k, v in payload["volumes"].items()})
        if payload.get("reference_cad"):
            gmsh.model.add("original_reference")
            gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
            gmsh.model.occ.importShapes(payload["reference_cad"], highestDimOnly=False)
            gmsh.model.occ.synchronize()
            solids = gmsh.model.getEntities(3)
            if len(solids) != 1:
                raise ValueError("A hybrid strategy requires one closed OCC solid")
            quality["reference_volume"] = float(gmsh.model.occ.getMass(*solids[0]))
        return quality
    finally:
        gmsh.finalize()


if __name__ == "__main__":
    try:
        result = {"ok": True, "quality": _inspect_written_coordinates(sys.argv[1], json.load(sys.stdin))}
    except Exception as exc:
        result = {"ok": False, "error": str(exc)}
    print(json.dumps(result, allow_nan=False))
    raise SystemExit(0 if result["ok"] else 1)
