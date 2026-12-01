#!/usr/bin/env python3
"""Run bounded, resumable comparisons on unchanged whole public assemblies.

The frozen product checkout supplies both existing comparison workers. This
driver only fixes the input inventory, orchestrates cases and publishes their
results. Source CAD, per-case JSON/logs and actual mesh arrays stay in the work
directory; small measurements and labelled images are published to the repo.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import importlib
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
METHODS = ("tri", "tet", "hybrid_assembly", "hybrid_assembly_tet_fallback")


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf8")
    temporary.replace(path)


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inventory(model):
    """Read all located solids; never heal, move, select or remesh geometry."""
    from OCP.STEPControl import STEPControl_Reader
    from OCP.TopAbs import TopAbs_FACE, TopAbs_SOLID
    from OCP.TopExp import TopExp
    from OCP.TopTools import TopTools_IndexedMapOfShape
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    reader = STEPControl_Reader()
    if int(reader.ReadFile(model["path"])) != 1:
        raise ValueError("Cannot read whole original STEP: " + model["id"])
    roots, transferred = reader.NbRootsForTransfer(), reader.TransferRoots()
    if roots < 1 or roots != transferred:
        raise ValueError(f"Incomplete STEP roots: {transferred}/{roots}")
    shape = reader.OneShape()
    solids, faces = TopTools_IndexedMapOfShape(), TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, TopAbs_SOLID, solids)
    TopExp.MapShapes_s(shape, TopAbs_FACE, faces)
    for key, count in (("solids", solids.Extent()), ("faces", faces.Extent())):
        if count != model["expected_geometry"][key]:
            raise ValueError(f"Whole assembly {key} changed: {model['id']}")
    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, box)
    parts = []
    for index in range(1, solids.Extent() + 1):
        solid = solids.FindKey(index)
        prop, bounds = GProp_GProps(), Bnd_Box()
        BRepGProp.VolumeProperties_s(solid, prop)
        BRepBndLib.AddOptimal_s(solid, bounds)
        transform = solid.Location().Transformation()
        parts.append({"source_solid_index": index, "volume_mm3": prop.Mass(),
                      "bbox_mm": list(bounds.Get()),
                      "centre_of_mass_mm": list(prop.CentreOfMass().Coord()),
                      "location_3x4": [[transform.Value(i, j) for j in range(1, 5)] for i in range(1, 4)]})
    return {"source_sha256": model["sha256"], "source_bytes": model["expected_bytes"],
            "roots": roots, "transferred_roots": transferred,
            "solids": solids.Extent(), "faces": faces.Extent(),
            "bbox_mm": list(box.Get()), "volume_mm3": sum(part["volume_mm3"] for part in parts),
            "parts": parts, "geometry_modifications": [],
            "method": "STEPControl all roots; TopExp unique located solid/face inventory; world-space OCC bounding boxes and mass properties. No tessellation, repair or meshing."}


def prepare(args):
    catalog = json.loads(args.catalog.read_text(encoding="utf8"))
    models, inventories = [], {}
    for item in catalog["models"]:
        model = dict(item)
        source = (args.input_directory / model["relative_path"]).resolve()
        if source.stat().st_size != model["expected_bytes"] or digest(source) != model["sha256"]:
            raise ValueError("Pinned original input mismatch: " + model["id"])
        model["path"] = str(source)
        path = args.work_directory / "inventory" / (model["id"] + ".json")
        if path.exists():
            actual = json.loads(path.read_text())
            if actual["source_sha256"] != model["sha256"]:
                raise ValueError("Inventory input changed; choose a new work directory")
        else:
            actual = inventory(model)
            write_json(path, actual)
        model["geometry"] = {key: actual[key] for key in ("solids", "faces", "bbox_mm", "volume_mm3")}
        inventories[model["id"]] = actual
        models.append(model)
    manifest = {"input_set_id": catalog["input_set_id"], "models": models}
    path = args.work_directory / "assembly-inputs-local.json"
    if path.exists() and json.loads(path.read_text()) != manifest:
        raise ValueError("Assembly manifest changed; choose a new work directory")
    write_json(path, manifest)
    return catalog, models, inventories


def modules(product_root):
    folder = product_root / "scripts/reconstruction"
    sys.path.insert(0, str(folder))
    surface = importlib.import_module("complex_mesh_comparison")
    hybrid = importlib.import_module("complex_hex_comparison")
    if Path(surface.ROOT).resolve() != product_root or Path(hybrid.REPO).resolve() != product_root:
        raise ValueError("Comparison modules do not belong to the selected frozen product")
    return surface, hybrid


def load_rows(args):
    rows = []
    for path in sorted(args.surface_directory.glob("*--*.json")):
        if not path.name.endswith((".request.json", ".api-done.json")):
            rows.append(json.loads(path.read_text()))
    for path in sorted(args.hybrid_directory.glob("*/*/result.json")):
        rows.append(json.loads(path.read_text()))
    return rows


def save_state(args, rows, active=None):
    write_json(args.work_directory / "results.json", rows)
    write_json(args.work_directory / "state.json", {
        "updated_utc": datetime.now(timezone.utc).isoformat(),
        "active": active, "completed_records": len(rows),
        "mesh_cases": sum(row["method"] != "source" for row in rows),
        "expected_mesh_cases": 8, "product_root": str(args.product_root),
        "resume": "Run the same command with the same input, product and work directories. Completed cases are checked against their execution identities."})


def placement_audit(row, original):
    """Check referenced-point coordinates without inventing part correspondence."""
    import numpy as np

    path = row.get("npz_path")
    if row["status"] != "generated" or not path or not Path(path).exists():
        return {"state": "not_available", "reason": "No accepted generated mesh arrays."}
    with np.load(path) as data:
        indices = [data[key].reshape(-1) for key in ("triangles", "quads", "tetrahedra", "hexahedra", "pyramids", "wedges") if key in data and data[key].size]
        ids = np.unique(np.concatenate(indices))
        points = data["points"][ids]
        low, high = points.min(axis=0), points.max(axis=0)
        box = np.asarray(original["bbox_mm"])
        outside = np.maximum(np.maximum(box[:3] - low, high - box[3:]), 0)
    return {"state": "measured", "referenced_points": len(ids),
            "mesh_bbox_mm": [*low.tolist(), *high.tolist()],
            "outside_source_bbox_mm": outside.tolist(), "bbox_tolerance_mm": 1e-4,
            "within_source_bbox": bool(np.all(outside <= 1e-4)),
            "per_part_placement_verified": False,
            "limitation": "Global coordinate-frame containment only. Original assembly identities are not mapped to every generated part; this does not prove per-part placement or contact correspondence."}


def failure_text(row, surface):
    if row["status"] == "not_run":
        return "아직 완료된 실행 기록이 없습니다."
    text = surface.failure_explanation(row)
    if any("가" <= character <= "힣" for character in text):
        return text
    reason = row.get("reason", "").lower()
    translations = (
        (("would split or remove an original volume",), "공유 경계를 맞추는 과정에서 원본 부품을 나누거나 없앨 수 있어 결과를 거부했습니다. Tet 대체 옵션도 이 원본 보존 검사를 우회하지 않습니다."),
        (("occ-triangulation could not be built for face 1584",), "원본 CAD의 1584번 면을 삼각분할하지 못해 메시 생성이 중단됐습니다."),
        (("no connected", "no admissible", "empty core", "no core"), "얇은 벽과 경계 여유 조건을 만족하는 Hex 내부 영역을 만들지 못했습니다."),
        (("overlap", "intersect"), "조립체의 겹침 또는 교차 경계를 처리하지 못했습니다."),
        (("surface mesh", "surface meshing", "boundary mesh"), "조립체 경계의 표면 메시를 완성하지 못했습니다."),
        (("non-manifold", "nonmanifold", "manifold"), "유효하게 연결된 폐경계 조건을 만족하지 못했습니다."),
        (("fragment",), "원본 부품의 공유 경계를 분할하는 단계에서 실패했습니다."),
        (("pyramid",), "Hex와 Tet 사이 Pyramid 전이 조건을 만족하지 못했습니다."),
    )
    for needles, translated in translations:
        if any(needle in reason for needle in needles):
            return translated
    return "메셔가 입력 또는 품질 조건을 만족하는 결과를 반환하지 못했습니다. 구체적인 진단은 수치 JSON에 보존했습니다."


def render_panels(model, rows, directory, surface, hybrid):
    """Draw every saved facet with bounded arrays, avoiding 3D artist objects.

    Orthographic centroid depth sorting is the same painter approximation used
    by the standard report. No facet sampling or input/mesh changes occur. The
    raster preview is not a CAD intersection or mesh-quality test.
    """
    import numpy as np
    from PIL import Image, ImageDraw

    renderer = surface.ComparisonRenderer(directory)
    plt = renderer.plt
    source = next(row for row in rows if row["method"] == "source")
    box = np.asarray(source.get("geometry", model.data["geometry"])["bbox_mm"])
    low, high = box[:3], box[3:]
    centre, extent = (low + high) / 2, max(high - low)
    elevation, azimuth = np.radians(model.camera)
    forward = np.array([np.cos(elevation) * np.cos(azimuth), np.cos(elevation) * np.sin(azimuth), np.sin(elevation)])
    right = np.array([-np.sin(azimuth), np.cos(azimuth), 0.0])
    up = np.cross(forward, right)
    cut_axis = surface.ComparisonRenderer.default_cut_axis(low, high)
    names = {**surface.METHODS, **hybrid.METHOD_TITLES, "source": "원본 CAD · 전체 조립체",
             "hybrid_assembly": "조립체 Hex 혼합\nHex/Pyramid/Tet",
             "hybrid_assembly_tet_fallback": "조립체 Hex 혼합\nTet 대체 허용"}
    fig, axes = plt.subplots(2, 3, figsize=(18, 10.8), facecolor="#f4f7fb")
    for ax in axes.flat:
        ax.set_axis_off()
    for ax, row in zip(axes.flat, rows):
        method = row["method"]
        ax.set_title(names[method], fontsize=13, fontweight="bold")
        is_source = method == "source"
        if row["status"] not in ("generated", "partial_display") or not row.get("npz_path"):
            import textwrap
            ax.text(.5, .55, surface.STATUS.get(row["status"], row["status"]), ha="center", fontsize=20, color="#a73535", transform=ax.transAxes)
            reason = failure_text(row, surface)
            if "would split or remove an original volume" in row.get("reason", ""):
                reason = "공유 경계를 맞추면 원본 부품이\n분할·삭제될 수 있어 거부했습니다."
            ax.text(.5, .35, textwrap.fill(reason, 28, replace_whitespace=False), ha="center", va="center", fontsize=11, transform=ax.transAxes)
            continue
        width, height = 1600, 1400
        picture = Image.new("RGB", (width, height), "#f4f7fb")
        draw = ImageDraw.Draw(picture)
        with np.load(row["npz_path"]) as data:
            points = data["points"]
            volume = any(key in data and len(data[key]) for key in ("tetrahedra", "hexahedra", "wedges", "pyramids"))
            triangles, quads = surface.ComparisonRenderer.cut_surface(data, cut_axis, centre[cut_axis]) if volume else (data["triangles"], data["quads"])
            p = points - centre
            xy = np.column_stack((p @ right, -(p @ up))) * (min(width, height) * .86 / extent)
            xy += [width / 2, height / 2]
            depth = p @ forward
            groups = []
            for cells, colour in ((triangles, (136, 189, 213)), (quads, (236, 194, 118))):
                if not len(cells):
                    continue
                geometry = points[cells[:, :3]]
                normal = np.cross(geometry[:, 1] - geometry[:, 0], geometry[:, 2] - geometry[:, 0])
                norms = np.linalg.norm(normal, axis=1)
                light = np.abs((normal @ np.array([-.35, -.5, .79])) / np.maximum(norms, 1e-30))
                base = np.array((174, 189, 200) if is_source else colour)
                rgb = np.clip(base[None, :] * (.58 + .42 * light[:, None]), 0, 255).astype(np.uint8)
                groups.append((cells, depth[cells].mean(axis=1), rgb))
            # Families are merged in depth order so an interior cut is visible.
            order = np.concatenate([np.column_stack((values, np.full(len(values), i), np.arange(len(values)))) for i, (_, values, _) in enumerate(groups)])
            for _, group, index in order[np.argsort(order[:, 0])]:
                cells, _, rgb = groups[int(group)]
                i = int(index)
                draw.polygon(xy[cells[i]].reshape(-1).tolist(), fill=tuple(rgb[i]), outline=None if is_source else (50, 75, 91))
        ax.imshow(picture)
        if is_source:
            geometry = row["geometry"]
            note = f"{geometry['solids']:,}솔리드 · {geometry['faces']:,}면\n표시용 테셀레이션 · 해석 메시 아님"
            if geometry.get("display_missing_faces"):
                note += f"\n원본 {len(geometry['display_missing_faces'])}개 면 표시 불가"
        else:
            metrics = row.get("metrics", {})
            families = (("tetrahedra", "Tet"), ("hexahedra", "Hex"), ("pyramids", "Pyramid")) if volume else (("triangles", "Tri"), ("quads", "Quad"))
            note = " / ".join(f"{label} {metrics[key]:,}" for key, label in families if metrics.get(key))
            if volume:
                note += "\n실제 체적 요소의 내부 절단 표시"
            note += f"\n{surface.number(row.get('seconds'))}초 · {surface.number(row.get('peak_tree_rss_bytes', 0) / 1024**2, 1)} MiB"
        ax.text(.5, -.03, note, ha="center", va="top", transform=ax.transAxes, fontsize=11)
    fig.suptitle(f"{model.name}\n전체 원본 · h={model.size:g} mm · 같은 카메라와 배율", fontsize=18, fontweight="bold")
    fig.subplots_adjust(left=.015, right=.985, top=.88, bottom=.09, hspace=.34, wspace=.05)
    fig.text(.5, .015, "추가 조립체 검증 · 회색: CAD 표시 / 파랑: 삼각 면 / 금색: 사각 면 · 기존 90조건과 별도", ha="center", fontsize=11)
    fig.savefig(Path(directory) / (model.key + "-assembly.png"), dpi=145, facecolor=fig.get_facecolor())
    plt.close(fig)


def run(args, catalog, models, surface, hybrid):
    runner = surface.IsolatedRunner(args.work_directory / "surface", 180.0, 2.5)
    hex_runner = hybrid.IsolatedHexRunner(180.0, 2.5, python_executable=sys.executable)
    settings = hex_runner.execution_settings
    metadata = {"started_utc": datetime.now(timezone.utc).isoformat(),
                "input_set_id": catalog["input_set_id"], "threads_per_case": 1,
                "repetitions": 1, "wall_timeout_seconds": 180.0,
                "api_timeout_seconds": 165.0, "rss_limit_gib": 2.5,
                "execution_settings": settings}
    hex_metadata = args.work_directory / "hybrid/run-metadata.json"
    if hex_metadata.exists():
        if json.loads(hex_metadata.read_text())["execution_settings"] != settings:
            raise ValueError("Hybrid runtime changed; choose a new work directory")
    else:
        write_json(hex_metadata, metadata)
    for data in models:
        model = surface.Model(data)
        for method in ("source", *METHODS):
            rows = load_rows(args)
            save_state(args, rows, {"model": model.key, "method": method})
            if method in ("source", "tri", "tet"):
                row = runner.execute(model, method)
            else:
                if settings != hex_runner.execution_settings:
                    raise ValueError("Frozen product or runtime changed during assembly run")
                request = {"model": data, "method": method, "api_timeout": 165.0,
                           "input_identity": data["sha256"], "execution_settings": settings}
                folder = args.work_directory / "hybrid" / model.key / method
                if (folder / "result.json").exists():
                    if json.loads((folder / "request.json").read_text()) != request:
                        raise ValueError("Hybrid case inputs changed; choose a new work directory")
                    row = json.loads((folder / "result.json").read_text())
                else:
                    if folder.exists():
                        # Preserve an interrupted worker's evidence before a fresh attempt.
                        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
                        target = args.work_directory / "interrupted" / (model.key + "--" + method + "--" + stamp)
                        target.parent.mkdir(parents=True, exist_ok=True)
                        folder.rename(target)
                    print("RUN", model.key, method, flush=True)
                    row = hex_runner.execute(request, folder)
            save_state(args, load_rows(args))
            print(json.dumps({key: row.get(key) for key in ("model", "method", "status", "seconds", "reason")}, ensure_ascii=False), flush=True)


def publish(args, catalog, models, inventories, surface, hybrid, *, render):
    rows = []
    for row in load_rows(args):
        rows.extend(surface.external_rows([row]) if row["method"].startswith("hybrid") else [row])
    surface.compare_original_geometry(rows)
    for row in rows:
        if row["method"] != "source":
            row["coordinate_audit"] = placement_audit(row, inventories[row["model"]])
    by_key = {(row["model"], row["method"]): row for row in rows}
    for data in models:
        for method in ("source", *METHODS):
            if (data["id"], method) not in by_key:
                row = {"model": data["id"], "method": method, "status": "not_run", "reason": "No completed case record."}
                rows.append(row)
                by_key[data["id"], method] = row
    args.output_directory.mkdir(parents=True, exist_ok=True)
    if render:
        for data in models:
            model = surface.Model(data)
            selected = [by_key[model.key, key] for key in ("source", *METHODS)]
            render_panels(model, selected, args.output_directory, surface, hybrid)
    batches = {}
    for label, folder in (("surface", args.surface_directory), ("hybrid", args.hybrid_directory)):
        path = folder / "run-metadata.json"
        if path.exists():
            batches[label] = json.loads(path.read_text())
    payload = {"input_set_id": catalog["input_set_id"], "as_of": datetime.now(timezone.utc).isoformat(),
               "scope": "Two complete unchanged public assemblies; eight meshing attempts separate from the 90 single-solid conditions.",
               "inventory": inventories, "models": catalog["models"],
               "measurement_batches": surface.public_value(batches),
               "rows": surface.public_value(rows)}
    write_json(args.output_directory / "measurements.json", payload)
    statuses = {status: sum(row["status"] == status for row in rows if row["method"] != "source")
                for status in sorted({row["status"] for row in rows if row["method"] != "source"})}
    names = {**surface.METHODS, **hybrid.METHOD_TITLES}
    lines = ["# 전체 공개 조립체 메시 추가 검증", "", "2026-12-01 · 기존 10종 × 9조건과 별도인 전체 조립체 2종 × 4경로", "",
             "Framework 케이스 15부품과 방사형 엔진 266부품의 전체 원본을 사용했습니다. 부품을 빼거나 위치를 옮기지 않았고 작은 시험편으로 바꾸지 않았습니다. 같은 형상에 Tri, Tet, 조립체 Hex 혼합 메시와 Tet 대체 허용 옵션을 적용해 실제 생성 결과와 품질, 실패 원인을 비교합니다.", "",
             "상태 집계(표시용 CAD 테셀레이션 제외): " + ", ".join(f"{surface.STATUS.get(k, k)} {v}건" for k, v in statuses.items()) + ".", "",
             "각 경로는 1 thread, 1회, 전체 worker 180초·프로세스 트리 RSS 2.5 GiB 제한입니다. Hybrid API 제한은 165초입니다. Tri/Tet RSS는 API 반환까지 20 ms 표본, Hybrid는 가져오기·추출/압축을 포함한 전체 worker의 100 ms 표본입니다. 공유 메모리는 중복 집계될 수 있고 짧은 peak는 놓칠 수 있습니다. 표의 시간은 가능한 경우 제품 API, 제한 종료는 관측 종료 시간입니다. 서로 다른 RSS/시간 범위와 병행 실행 환경 때문에 정밀 성능 순위나 원본 제품 대비 동등성을 주장하지 않습니다.", ""]
    for data in models:
        key = data["id"]
        inv = inventories[key]
        lines += ["## " + data["name"], "", f"원본 {inv['solids']:,}솔리드·{inv['faces']:,}면, 합산 CAD 체적 {inv['volume_mm3']:,.6g} mm³, 목표 크기 {data['size_mm']:g} mm. 모든 경로에서 같은 파일과 목표 크기를 사용했습니다. 크기는 해석 정확도·수렴을 보증하지 않습니다.", "",
                  f"출처: [{data['author']}]({data['source_url']}) · [{data['license']}]({data['license_url']}).", "",
                  "원본 CAD 그림은 표시용 테셀레이션입니다. 성공 메시가 있을 때만 실제 요소를 표시하며, 체적 요소는 내부를 보기 위한 동일 좌표 절단 표시입니다. 메시가 생성됐다고 native solver 지원·GUI 채택·해석 정확도까지 통과한 것은 아닙니다.", ""]
        tiny = [part for part in inv["parts"] if part["volume_mm3"] < 1e-3]
        if tiny:
            lines += [f"원본 입력 진단: OCCT가 읽은 솔리드 중 {len(tiny)}개의 체적이 0.001 mm³ 미만이며 최소 {min(part['volume_mm3'] for part in tiny):.6g} mm³입니다. 이 수치는 작은/거의 퇴화한 원본 조각이 포함됨을 보여 줍니다. 자동 삭제·수리하지 않았으며 원본 CAD 품질과 생성 알고리즘의 실패를 구분해 해석해야 합니다.", ""]
        image_path = args.output_directory / (key + "-assembly.png")
        if image_path.exists():
            rel = os.path.relpath(image_path, args.document.parent)
            lines += [f"![{data['name']} 원형과 경로별 결과]({rel})", ""]
        lines += ["| 경로 | 상태 | API/종료 초 | 전체 worker 초 | RSS MiB | 요소 가족·개수 | 생성 body/원본 |", "|---|---|---:|---:|---:|---|---:|"]
        for method in METHODS:
            row = by_key[key, method]
            metric = row.get("metrics", {})
            counts = ", ".join(f"{label} {metric[field]:,}" for field, label in (("triangles", "Tri"), ("quads", "Quad"), ("tetrahedra", "Tet"), ("hexahedra", "Hex"), ("pyramids", "Pyramid"), ("wedges", "Wedge")) if metric.get(field)) or "—"
            bodies = "—" if method == "tri" else metric.get("covered_bodies", row.get("meshed_volume_entity_count", "—"))
            lines.append(f"| {names[method]} | {surface.display_status(row)} | {surface.number(row.get('seconds'))} | {surface.number(row.get('pipeline_seconds', row.get('isolated_process_seconds')))} | {surface.number(row.get('peak_tree_rss_bytes', 0) / 1024**2, 1) if row['status'] != 'not_run' else '—'} | {counts} | {bodies}/{inv['solids']} |")
        lines += [""]
        for method in METHODS:
            row = by_key[key, method]
            metric = row.get("metrics", {})
            if row["status"] != "generated":
                reason = failure_text(row, surface).replace("|", "/")
                lines += [f"- **{names[method]}:** {reason}"]
            else:
                facts = []
                if "covered_faces" in metric:
                    facts.append(f"원본 면 {metric['covered_faces']:,}/{metric['cad_faces']:,}개에 메시 생성")
                if "surface_free_edges" in metric:
                    facts.append(f"열린 모서리 {metric['surface_free_edges']:,}개, 3개 이상 요소가 공유하는 모서리 {metric['surface_nonmanifold_edges']:,}개")
                if "triangle_min_angle_degrees" in metric:
                    facts.append(f"삼각형 최소각 {surface.number(metric['triangle_min_angle_degrees'])}°, 10° 미만 {metric['triangles_below_10_degrees']:,}개")
                area = metric.get("face_area", {})
                if area:
                    facts.append(f"면적합 오차 {surface.number(area.get('total_relative_error_percent'))}%, 면별 최대 상대 오차 {surface.number(area.get('maximum_relative_error_percent'))}%")
                if "nonpositive_tetrahedra" in metric:
                    facts.append(f"체적이 0 이하인 Tet {metric['nonpositive_tetrahedra']:,}개")
                if "minimum_quality" in metric:
                    facts.append(f"Tet 최소 높이/최장 모서리의 정규화 품질 최솟값 {surface.number(metric['minimum_quality'])}, 0.2 미만 {metric['quality_below_02']:,}개")
                if "original_cad_volume_error_percent" in metric:
                    facts.append(f"CAD 대비 체적합 오차 {surface.number(metric['original_cad_volume_error_percent'])}%")
                if metric.get("body_volume"):
                    facts.append(f"부품별 최대 체적 오차 {surface.number(metric['body_volume']['maximum_relative_error_percent'])}%")
                lines += [f"- **{names[method]} 관측:** " + "; ".join(facts or ["가족별 품질·부품/계면 상세는 수치 JSON에 기록했습니다."]) + "."]
                audit = row.get("coordinate_audit", {})
                if audit.get("state") == "measured":
                    coordinate_state = "원본의 전체 좌표 범위 안에 있습니다" if audit['within_source_bbox'] else "원본의 전체 좌표 범위를 벗어나는 값이 있습니다"
                    lines += [f"- **좌표 확인:** 실제 사용된 절점 {audit['referenced_points']:,}개가 {coordinate_state}(허용 0.0001 mm). 각 부품의 원본 ID 대응과 접촉 전체는 별도 확인이 필요합니다."]
        source = by_key[key, "source"]
        if source["status"] not in ("generated", "not_run"):
            lines += ["- **원형 표시:** " + surface.failure_explanation(source)]
        lines += [""]
    lines += ["## 검사 범위와 재현", "",
              "[입력 카탈로그](assembly-meshing-inputs.json)에는 URL·라이선스·해시·원본 범위가, [수치 JSON](images/assembly-meshing/measurements.json)에는 원본 각 솔리드의 세계 좌표 bounding box·질량중심·위치 변환·체적과 경로별 결과가 있습니다. 원본 SHA와 위치 inventory는 비교가 같은 배치에서 시작했음을 확인합니다. 메시가 반환된 경우에만 원본 면/body 개수·체적과 mesh 보고를 비교합니다. 부품 개수 일치만으로 모든 계면·간극·참조 일치를 증명하지 않습니다. 실패/시간 초과에서는 생성 후 부품·경계·품질을 검사할 결과가 없습니다.", "",
              "작업 폴더에는 `inventory/`, `surface/`, `hybrid/`, `results.json`, `state.json`, `assembly-inputs-local.json`을 보존합니다. 각 case JSON/로그는 완료 즉시 저장되며, 기존 완료 결과는 입력·코드·런타임 식별값이 같은 경우만 재사용합니다. 중단된 Hybrid 폴더는 `interrupted/`에 남긴 뒤 해당 조건만 다시 시도합니다. 원시 배열이 없으면 실제 메시 그림을 임의로 복원하지 않습니다.", "",
              "```bash", "# 입력 파일은 기존 pinned 다운로드 도구의 source-cache 두 원본을 사용", "CAELAB_NETGEN_ROOT=/path/to/netgen-runtime .venv/bin/python scripts/reconstruction/assembly_mesh_comparison.py \\", "  --product-root /path/to/frozen-product-checkout \\", "  --input-directory /path/to/complex-inputs \\", "  --work-directory /path/to/assembly-results", "", "# 이미 저장된 결과와 실제 배열만으로 표/그림 재생성", "# 위 명령에 --render-only 추가", "```", "",
              "원본 제품과 같은 환경의 비교, GUI 전체 흐름, 중립면·두께, native solver, 10만/50만/100만 규모의 전체 비용은 [요청 대비 검증 범위](validation-coverage.md)에 별도로 남겨 두었습니다.", ""]
    lines += ["## 중단 후 자료 복원", "",
              "이 조립체 묶음은 `assembly-checkpoint-20261201.zip`으로 따로 보관합니다. 메시 8조건과 원형 표시 2건을 구분하며, 실패·메모리 제한도 완료된 관측입니다. [복원 확인 기록](images/assembly-meshing/recovery-verification.json)은 새 폴더에 복원한 배열만으로 두 그림을 똑같이 다시 만들었음을 기록합니다. 복원 확인 중 CAD를 다시 읽거나 메시를 다시 계산하지 않았습니다.", "",
              "원시 배열과 입력·측정 기록을 묶는 방법은 [복구 안내](mesh-recovery.md)를 따릅니다. 조립체 묶음은 `assembly_surface`, `assembly_hybrid` 두 작업 폴더, `assembly-inputs-local.json`, `inventory/`, `state.json`과 보고서를 함께 포함합니다. 이 별도군을 기본 9옵션 보고서로 바꾸지 않습니다.", "",
              "```bash", "python scripts/reconstruction/mesh_checkpoint.py restore /path/to/assembly-checkpoint-20261201.zip \\", "  --destination /path/to/restored", "", "python scripts/reconstruction/assembly_mesh_comparison.py --render-only \\", "  --product-root /path/to/repo --work-directory /path/to/restored/render \\", "  --catalog /path/to/restored/render/catalog/input-catalog.json \\", "  --manifest /path/to/restored/render/manifests/000-assembly-inputs-local.json \\", "  --surface-directory /path/to/restored/render/work/assembly_surface \\", "  --hybrid-directory /path/to/restored/render/work/assembly_hybrid \\", "  --inventory-directory /path/to/restored/render/reports/000-inventory \\", "  --output-directory /path/to/restored/reports/images \\", "  --document /path/to/restored/reports/assembly-comparison.md", "```", "",
              "그림은 저장된 모든 표시 면과 실제 메시 요소를 사용합니다. 무작위로 면을 줄이거나 원시 배열을 바꾸지 않습니다. 체적 그림의 절단은 내부 요소를 보여 주는 표시 방식이며 저장된 메시 전체는 그대로 남습니다.", ""]
    args.document.parent.mkdir(parents=True, exist_ok=True)
    args.document.write_text("\n".join(lines), encoding="utf8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=ROOT / "docs/assembly-meshing-inputs.json")
    parser.add_argument("--product-root", type=Path, required=True)
    parser.add_argument("--input-directory", type=Path)
    parser.add_argument("--work-directory", type=Path, required=True)
    parser.add_argument("--output-directory", type=Path, default=ROOT / "docs/images/assembly-meshing")
    parser.add_argument("--document", type=Path, default=ROOT / "docs/assembly-meshing-comparison.md")
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--render-only", action="store_true")
    parser.add_argument("--surface-directory", type=Path, help="Restored render-only surface batch")
    parser.add_argument("--hybrid-directory", type=Path, help="Restored render-only hybrid batch")
    parser.add_argument("--inventory-directory", type=Path, help="Restored render-only original part inventory")
    parser.add_argument("--manifest", type=Path, help="Restored render-only local input manifest")
    args = parser.parse_args()
    if not args.render_only and args.input_directory is None:
        parser.error("--input-directory is required for preparation or meshing")
    if not args.render_only and any(getattr(args, key) for key in ("surface_directory", "hybrid_directory", "inventory_directory", "manifest")):
        parser.error("Restored path overrides are render-only")
    for name in ("product_root", "input_directory", "work_directory", "output_directory", "document"):
        if getattr(args, name) is not None:
            setattr(args, name, getattr(args, name).resolve())
    for name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
        os.environ[name] = "1"
    args.work_directory.mkdir(parents=True, exist_ok=True)
    for key, relative in (("surface_directory", "surface"), ("hybrid_directory", "hybrid"), ("inventory_directory", "inventory"), ("manifest", "assembly-inputs-local.json")):
        setattr(args, key, (getattr(args, key) or args.work_directory / relative).resolve())
    if args.render_only:
        # Restored render copies may relocate paths; never probe current runtime
        # or replace original execution metadata merely to redraw saved arrays.
        catalog = json.loads(args.catalog.read_text(encoding="utf8"))
        models = json.loads(args.manifest.read_text())["models"]
        inventories = {data["id"]: json.loads((args.inventory_directory / (data["id"] + ".json")).read_text()) for data in models}
    else:
        catalog, models, inventories = prepare(args)
    surface, hybrid = modules(args.product_root)
    if not args.prepare_only and not args.render_only:
        run(args, catalog, models, surface, hybrid)
    publish(args, catalog, models, inventories, surface, hybrid, render=not args.prepare_only)


if __name__ == "__main__":
    main()
