"""Bounded, reproducible midsurface check on an unchanged public product CAD.

The CAD worker runs in the explicitly selected pythonocc environment. Display
triangulation is never an analysis mesh. No repair, FE meshing, or shell adoption
is performed by this check; incomplete coverage remains an open analysis gate.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".pending")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    temporary.replace(path)


def normal_interfaces(shape):
    """Audit orientation of true shared edges, not coincident coordinates."""
    from caelab_prep.reconstruction.cad.midsurface import _faces
    from OCC.Core.TopAbs import TopAbs_EDGE, TopAbs_FORWARD, TopAbs_REVERSED
    from OCC.Core.TopExp import TopExp_Explorer
    edges, owners, buckets = [], [], {}
    for face_index, face in enumerate(_faces(shape)):
        iterator = TopExp_Explorer(face, TopAbs_EDGE)
        while iterator.More():
            edge = iterator.Current()
            iterator.Next()
            key = edge.HashCode(2147483647)
            index = next((i for i in buckets.get(key, []) if edges[i].IsSame(edge)), None)
            if index is None:
                index = len(edges)
                edges.append(edge)
                owners.append({})
                buckets.setdefault(key, []).append(index)
            owners[index].setdefault(face_index, set()).add(int(edge.Orientation()))
    same, opposed, ambiguous, branch = [], [], [], []
    for index, attached in enumerate(owners):
        if len(attached) > 2:
            branch.append(index)
        elif len(attached) == 2:
            signs = list(attached.values())
            if any(len(s) != 1 or not s <= {int(TopAbs_FORWARD), int(TopAbs_REVERSED)} for s in signs):
                ambiguous.append(index)
            elif signs[0] == signs[1]:
                same.append(index)
            else:
                opposed.append(index)
    return {"opposed_two_face_edge_count": len(opposed), "same_direction_two_face_edge_ids": same,
            "ambiguous_two_face_edge_ids": ambiguous, "branch_interface_edge_count": len(branch),
            "limitation": "Shared-edge direction checks local sheet orientation only. Branch interfaces need a shell-side convention; global coverage and source parity are not established."}


def worker(request):
    sys.path.insert(0, str(ROOT / "src"))
    from caelab_prep.reconstruction.cad.io import read_shape, unique_solids
    from caelab_prep.reconstruction.cad.__main__ import run
    from caelab_prep.reconstruction.cad.midsurface import MidsurfaceConfig
    from caelab_prep.reconstruction.cad.audit import surface_area
    from OCC.Core.BRepCheck import BRepCheck_Analyzer
    from OCC.Core.BRepGProp import brepgprop
    from OCC.Core.GProp import GProp_GProps
    from OCC import VERSION
    import numpy as np

    folder = Path(request["work"])
    if request.get("trace_phases"):
        # Observation-only wrappers: call each original function with identical
        # arguments and do not retain shape/array references after return.
        import functools
        from caelab_prep.reconstruction.cad import midsurface, bends, thickness, freeform
        from caelab_prep.reconstruction.cad import __main__ as cad_main
        trace_start = time.monotonic()
        def trace(module, name):
            original = getattr(module, name)
            @functools.wraps(original)
            def observed(*values, **keywords):
                def mark(event):
                    rss = next((int(line.split()[1])*1024 for line in Path('/proc/self/status').read_text().splitlines() if line.startswith('VmRSS:')), None)
                    with (folder / "phases.jsonl").open("a") as stream:
                        stream.write(json.dumps({"phase": name, "event": event,
                                                 "seconds": time.monotonic()-trace_start,
                                                 "rss_bytes": rss}) + "\n")
                mark("enter")
                try:
                    result = original(*values, **keywords)
                except BaseException:
                    mark("error")
                    raise
                mark("exit")
                return result
            setattr(module, name, observed)
        for module, names in ((midsurface, ("_sample_walls", "_group", "_cylinder_face", "_plane_face", "_offset_face", "_step_bridges", "_imprint")),
                              (freeform, ("fit_medial_surface", "_tensor_surface", "_trim_medial_surface")),
                              (bends, ("bend_bridges",)), (thickness, ("build_thickness_field",)),
                              (cad_main, ("write_preview",))):
            for name in names:
                trace(module, name)
    source = read_shape(request["source"])
    props = GProp_GProps()
    brepgprop.VolumeProperties(source, props)
    source_volume = float(props.Mass())
    from caelab_prep.reconstruction.cad.midsurface import _faces
    source_info = {"valid": bool(BRepCheck_Analyzer(source).IsValid()),
                   "faces": len(_faces(source)), "solids": len(unique_solids(source)),
                   "surface_area_mm2": surface_area(source), "volume_mm3": source_volume}
    write_json(folder / "source-info.json", source_info)
    report = run(request["source"], folder / "extraction",
                 MidsurfaceConfig(time_limit_seconds=request["api_timeout"], samples_per_direction=5))
    report["source_geometry"] = source_info
    report["runtime"] = {"python": sys.version.split()[0], "pythonocc": VERSION,
                         "numpy": np.__version__}
    # Preserve the extraction result before any supplementary audit.
    write_json(folder / "worker-result.json", report)
    for solid in report.get("solids", []):
        if not solid.get("output_brep"):
            continue
        shape = read_shape(folder / "extraction" / solid["output_brep"])
        solid["normal_interfaces"] = normal_interfaces(shape)
        solid["reopened_valid"] = bool(BRepCheck_Analyzer(shape).IsValid())
        solid["reopened_area_mm2"] = surface_area(shape)
        solid["area_roundtrip_error_mm2"] = abs(solid["reopened_area_mm2"] - solid["output_area"])
        solid["thickness_values_mm"] = [p["thickness"] for p in solid["face_properties"]]
        # A*thickness is only a coverage diagnostic, not proof of a medial surface.
        from caelab_prep.reconstruction.cad.midsurface import _faces
        solid["area_times_thickness_volume_mm3"] = sum(
            surface_area(face) * record["thickness"]
            for face, record in zip(_faces(shape), solid["face_properties"]))
        solid["source_volume_ratio"] = solid["area_times_thickness_volume_mm3"] / source_volume
    write_json(folder / "worker-result.json", report)


def execute(args):
    import psutil
    if os.name != "posix":
        raise ValueError("This measurement harness requires POSIX process groups; the desktop product's Windows CAD worker is a separate check.")
    folder = args.work.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    if (folder / "result.json").exists():
        raise ValueError("Result already exists; use --render-only or a new work folder.")
    source = args.source.resolve()
    catalog = json.loads((ROOT / "docs/complex-meshing-inputs.json").read_text())
    expected = next(s for s in catalog["sources"] if s["id"] == "framework_psu_duct")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    if digest != expected["sha256"]:
        raise ValueError("This report is for the fixed Framework PSU duct input; source content does not match its catalog.")
    runtime = Path(args.cad_python).resolve()
    environment = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    for name in ("PYTHONPATH", "PYTHONHOME", "PYTHONUSERBASE"):
        environment.pop(name, None)
    environment["PYTHONNOUSERSITE"] = "1"
    request = {"source": str(source), "source_sha256": digest,
               "work": str(folder), "python": str(runtime), "api_timeout": args.timeout - 15,
               "wall_timeout": args.timeout, "rss_limit_gib": args.memory_gib,
               "repair": False, "analysis_meshing": False, "trace_phases": args.trace_phases}
    write_json(folder / "request.json", request)
    probe = subprocess.run([str(runtime), "-c", "import OCC.Core.BRepCheck,numpy; print('CAD runtime ready')"],
                           env=environment, capture_output=True, text=True, timeout=30)
    if probe.returncode:
        result = {"status": "environment_unavailable", "reason": probe.stderr.strip(), "request": request}
        write_json(folder / "result.json", result)
        return result
    command = [str(runtime), str(Path(__file__).resolve()), "--worker", str(folder / "request.json")]
    started, peak, samples, limit = time.monotonic(), 0, 0, None
    with (folder / "worker.log").open("w") as log:
        process = subprocess.Popen(command, env=environment, stdout=log, stderr=subprocess.STDOUT,
                                   start_new_session=True)
        parent = psutil.Process(process.pid)
        while process.poll() is None:
            rss = 0
            try:
                processes = [parent, *parent.children(recursive=True)]
            except psutil.Error:
                processes = [parent]
            for child in processes:
                try:
                    rss += child.memory_info().rss
                except psutil.Error:
                    pass
            peak = max(peak, rss)
            samples += 1
            if time.monotonic() - started > args.timeout:
                limit = "timeout"
            elif rss > args.memory_gib * 1024**3:
                limit = "resource_limit"
            if limit:
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                break
            time.sleep(.05)
        process.wait()
    report_path = folder / "worker-result.json"
    report = json.loads(report_path.read_text()) if report_path.exists() else {}
    result = {"status": limit or ("worker_failed" if process.returncode else report.get("status", "worker_failed")),
              "seconds": time.monotonic() - started, "peak_tree_rss_bytes": peak,
              "memory_sampling_ms": 50, "samples": samples, "returncode": process.returncode,
              "request": request, "report": report,
              "measurement_scope": "Isolated process: CAD import, display tessellation, extraction, thickness/topology audit, BREP save and reopen; excludes rendered chart and FE mesh generation."}
    if (folder / "source-info.json").exists():
        result["source_geometry"] = json.loads((folder / "source-info.json").read_text())
    if (folder / "phases.jsonl").exists():
        result["phase_trace"] = [json.loads(line) for line in (folder / "phases.jsonl").read_text().splitlines()]
    if process.returncode and not limit:
        result["reason"] = (folder / "worker.log").read_text(errors="replace")[-3000:]
    write_json(folder / "result.json", result)
    return result


def render_and_report(args, result):
    import numpy as np
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import pyplot as plt, font_manager
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection
    korean = [f.name for f in font_manager.fontManager.ttflist if "Noto Sans CJK" in f.name or "Nanum" in f.name]
    if korean:
        plt.rcParams["font.family"] = korean[0]
    plt.rcParams["axes.unicode_minus"] = False
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    report = result.get("report", {})
    solid = next(iter(report.get("solids", [])), {})
    label = {"resource_limit": "메모리 제한으로 중단", "timeout": "시간 제한으로 중단",
             "candidate": "중립면 후보 반환", "partial": "부분 추출", "failed": "추출 실패"}.get(result["status"], result["status"])
    folder = args.work / "extraction"
    source_path = folder / "solid-0000-input-preview.npz"
    if not source_path.exists() and args.source_preview:
        source_path = args.source_preview
    candidate_path = folder / "solid-0000-midsurface-preview.npz"
    datasets = []
    for path in (source_path, candidate_path):
        if path.exists():
            with np.load(path) as data:
                datasets.append({k: data[k] for k in data.files})
        else:
            datasets.append(None)
    source = datasets[0]
    fig = plt.figure(figsize=(15, 6), facecolor="#f4f7fb")
    limits = None
    if source:
        points = source.get("positions", source.get("points"))
        lower, upper = points.min(axis=0), points.max(axis=0)
        limits = ((lower + upper)/2, max(upper-lower)*.55)
    for index, data in enumerate(datasets):
        ax = fig.add_subplot(1, 2, index+1, projection="3d")
        ax.set_facecolor("#f4f7fb")
        ax.set_axis_off()
        ax.set_title("원본 PSU 덕트 · 115면 단일 솔리드" if index == 0 else "실제 추출된 중립면 후보", fontsize=15)
        if data:
            points = data.get("positions", data.get("points"))
            triangles = data["triangles"]
            colors = "#adbcc7"
            thickness = data.get("thickness")
            if index and thickness is not None and np.any(np.isfinite(thickness)):
                finite = thickness[np.isfinite(thickness)]
                norm = matplotlib.colors.Normalize(vmin=float(finite.min()), vmax=max(float(finite.max()), float(finite.min())+.01))
                colors = plt.cm.viridis(norm(thickness))
                colors[~np.isfinite(thickness)] = (.65, .65, .65, 1.)
                fig.colorbar(plt.cm.ScalarMappable(norm=norm, cmap="viridis"), ax=ax, shrink=.55, label="검증 전 후보 두께 [mm]", pad=0)
            ax.add_collection3d(Poly3DCollection(points[triangles], facecolors=colors, edgecolor="none", shade=True,
                                                lightsource=matplotlib.colors.LightSource(315, 45)))
            if index:
                centers = points[triangles].mean(axis=1)
                normals = np.cross(points[triangles[:,1]]-points[triangles[:,0]], points[triangles[:,2]]-points[triangles[:,0]])
                lengths = np.linalg.norm(normals, axis=1)
                selected = np.flatnonzero(lengths > 1e-10)[::max(1, len(triangles)//30)]
                if len(selected):
                    normals = normals[selected]/lengths[selected,None]
                    ax.quiver(*centers[selected].T, *normals.T, length=limits[1]*.08, color="#b4232b", linewidth=.6)
            if limits:
                center, span = limits
                for d, setter in enumerate((ax.set_xlim, ax.set_ylim, ax.set_zlim)):
                    setter(center[d]-span, center[d]+span)
                ax.set_box_aspect((1,1,1))
                ax.set_proj_type("ortho")
                ax.view_init(28, -55)
        else:
            ax.text2D(.5, .5, "추출 결과 없음\n" + label, ha="center", color="#af2b2b", transform=ax.transAxes)
        caption = "원본 좌표·전체 형상 유지" if index == 0 else (f"상태: {solid.get('status', result['status'])} · {solid.get('output_face_count', '미확인')}면\n누락·연결·방향 검증은 아래 보고서 참조" if solid else "추출 완료 전 자원 제한으로 중단\n후보 두께·연결·방향은 미측정")
        if index and solid:
            missing = solid.get("previews", {}).get("midsurface", {}).get("missing_face_ids", [])
            if missing:
                caption += f"\n표시 실패 {len(missing)}면 (ID: {', '.join(map(str, missing))}) · 전체 후보가 보이지 않습니다"
        ax.text2D(.5, .02, caption, ha="center", transform=ax.transAxes)
    fig.suptitle("Framework Desktop PSU duct · 자동 중립면 추출 확인", fontsize=19, fontweight="bold")
    fig.text(.5, .025, "CAD 표시용 테셀레이션이며 해석 메시가 아닙니다. 빨간 화살표: 후보 면 법선 · 회색 후보: 두께 미정", ha="center", fontsize=10)
    fig.subplots_adjust(left=0, right=1, bottom=.15, top=.85)
    fig.savefig(output / "framework-psu-duct.png", dpi=140)
    plt.close(fig)
    clean = json.loads(json.dumps(result))
    for public_solid in clean.get("report", {}).get("solids", []):
        field = public_solid.get("thickness_field", {})
        if "samples" in field:
            field["preserved_sample_count"] = len(field.pop("samples"))
            field["sample_storage"] = "Full samples remain in the unchanged raw result.json recovery dataset."
    if (args.work / "source-info.json").exists():
        clean["source_geometry"] = json.loads((args.work / "source-info.json").read_text())
    clean["request"] = {k:v for k,v in result["request"].items() if k not in {"source", "work", "python", "source_sha256"}}
    write_json(output / "measurements.json", clean)
    topology = solid.get("topology", {})
    normals = solid.get("normal_interfaces", {})
    values = solid.get("thickness_values_mm", [])
    audit = solid.get("source_face_audit", [])
    paired = sum(bool(item.get("wall_ids")) for item in audit)
    lines = ["# 실제 얇은 벽 부품의 중립면 확인", "",
             "Framework가 공개한 Desktop PSU duct의 전체 STEP을 사용했습니다. 표면 Tri/Quad 비교와 분리한 자동 중립면 추출 시험입니다. 형상 수리·부품 삭제·단순화·해석 메시 생성은 하지 않았습니다.", "",
             f"**{label}. 전체 중립면 완성이나 해석 적용 승인을 뜻하지 않습니다.** " + ("추출 결과 파일을 얻지 못했으며 두께·연결·방향·저장 후 재열기는 미측정입니다." if not solid else "자동 추출기의 `coverage_verified`는 False입니다.") + " 원제품의 같은 CAD 결과도 확보하지 못했습니다.", "",
             "![원본과 실제 추출 후보](images/complex-midsurface/framework-psu-duct.png)", "",
             "| 확인 항목 | 실제 관측 |", "|---|---|",
             "| 입력 | 원형 유지, 115면·1솔리드, STEP 단위 mm |",
             f"| 추출된 면 / 탐지된 벽 | {solid.get('output_face_count','미확인')} / {solid.get('wall_count','미확인')} |",
             f"| 짝을 찾은 원본 면 / 전체 감사 면 | {f'{paired} / {len(audit)}; 나머지 면은 캡·전이부 등 개별 확인 필요' if audit else '미측정'} |",
             f"| 명시된 미해결 영역 | {len(solid['regions']) if 'regions' in solid else '미측정'} |",
             f"| 공유 모서리 기준 연결 성분 | {topology.get('components_by_shared_edges','미확인')} |",
             f"| 동일 방향인 두 면 공유 모서리 | {len(normals.get('same_direction_two_face_edge_ids', [])) if normals else '미확인'} |",
             f"| 분기 접합 모서리 | {normals.get('branch_interface_edge_count','미확인')}; 쉘 면 방향 규칙은 별도 확인 필요 |",
             f"| 후보 두께 범위 | {f'{min(values):.4f}–{max(values):.4f} mm' if values else '미확인'} |",
             f"| BREP 저장 후 재열기 | 유효성 {solid.get('reopened_valid','미확인')}, 면적 차이 {solid.get('area_roundtrip_error_mm2','미확인')} mm² |",
             f"| 전체 작업 시간 / 최대 RSS | {result.get('seconds',0):.2f}초 / {result.get('peak_tree_rss_bytes',0)/1024**2:.1f} MiB |", "",
             "짝을 찾지 못한 면의 수를 그대로 누락된 중립면 수로 읽을 수 없습니다. 유한 두께의 측면·마감면이 포함되기 때문입니다. 반대로 일부 면을 추출했다고 전체 벽의 면적·연결·두께가 보존된 것도 아닙니다. 공유 모서리 방향은 실제 위상 기준의 국부 검사이고, 좌표가 가까운 별도 면을 임의로 연결하지 않았습니다.", "",
             "## 한계와 적용 판단", "",
             "이 시험의 확인 대상은 CAD 추출·두께 기록·실제 위상·BREP 저장/재열기입니다. 완료된 단계만 위 표에 표시했습니다. " + ("원본 CAD 읽기와 표시용 테셀레이션은 완료됐지만 중립면은 반환되지 않았습니다. 이 결과로 쉘 해석 모델을 구성할 수 없습니다." if not solid else "불완전 후보에 쉘 PART/PROP를 지정하거나 솔버로 보내지 않았습니다. 이 부품의 쉘 해석에는 미해결 영역·분리된 면·방향과 전체 벽 포함 여부를 먼저 확인해야 합니다."), ""]
    for region in solid.get("regions", []):
        lines.append(f"- 원본 면 {region.get('source_faces')}: {region.get('reason')}")
    for diagnostic in solid.get("diagnostics", []):
        lines.append(f"- {diagnostic}")
    if solid.get("error"):
        lines.append(f"- 추출 오류: {solid['error']}")
    if result.get("reason"):
        lines.append(f"- 실행 환경 오류: {result['reason']}")
    if args.diagnostic_work:
        diagnostic = json.loads((args.diagnostic_work / "result.json").read_text())
        events = diagnostic.get("phase_trace", [])
        lines += ["", "### 메모리 병목 진단", "",
                  "위 원본 결과를 보존하고 같은 입력·동일 알고리즘에 단계 진입/종료와 RSS 기록만 추가해 1회 진단했습니다. 진단 실행 시간은 최초 성능 값에 합치지 않았습니다.", "",
                  f"진단도 {diagnostic['seconds']:.2f}초, 최대 RSS {diagnostic['peak_tree_rss_bytes']/1024**2:.1f} MiB에서 종료됐습니다.", "",
                  "| 완료한 단계 | 경과 시간 s | 해당 시점 RSS MiB |", "|---|---:|---:|"]
        for phase, name in (("write_preview", "원본 CAD 표시"), ("_sample_walls", "벽 두께 표본 수집"), ("_group", "벽 그룹 분류"), ("_offset_face", "마지막으로 완료된 곡면 오프셋")):
            completed = [e for e in events if e["phase"] == phase and e["event"] == "exit"]
            if completed:
                event = completed[-1]
                lines.append(f"| {name} | {event['seconds']:.2f} | {event['rss_bytes']/1024**2:.1f} |")
        lines += ["", "벽면을 구성하는 도중 메모리가 증가했으며 최종 접합·imprint 단계에는 도달하지 않았습니다. 초기 읽기나 두께 표본 수집의 대규모 누적으로 보이지는 않습니다. 다만 가변 곡면 피팅과 원추면 생성 내부는 따로 계측하지 않아, 어느 native 연산이 증가를 일으켰는지는 확정하지 못했습니다. 입력 축소나 설정 완화로 성공 수를 바꾸지 않았습니다.", ""]
        clean["diagnostic"] = {k: v for k, v in diagnostic.items() if k not in {"request", "report"}}
        write_json(output / "measurements.json", clean)
    lines += ["", "## 기존 두께 결과 재사용", "",
              "과거 [혼합 두께 결과](reconstruction/mixed-thickness-mapping-evidence.json)와 [원본 fixture](../tests/reconstruction/fixtures/thickness_fields/)를 재사용했습니다. 아래는 이번 PSU 덕트를 다시 실행한 결과가 아닙니다.", "",
              "| 기존 제어 형상 | Tri / Quad 요소 수 | 매핑 두께 범위 mm | 미정 두께 요소 |", "|---|---:|---:|---:|"]
    prior = json.loads((ROOT / "docs/reconstruction/mixed-thickness-mapping-evidence.json").read_text())
    for item in prior:
        lines.append(f"| {item['case']} · {item['mode']} | {item['triangles']} / {item['quads']} | {item['minimum']:.3f}–{item['maximum']:.3f} | {item['nan_count']} |")
    lines += ["", "기존 436건의 비교는 별도의 입력과 기준을 가진 과거 감사입니다. CONTROL에 기록된 내역은 표본 형상 일치 159, 원본 형상은 있으나 차이/오류 234, 원본 출력 형상 없음 39, 외부 420초 제한 3, 원인 미확인 SIGKILL 1입니다. 일치 159건을 전체 중립면 완성 수로 표현하거나 이번 시험과 합산하지 않습니다.", "",
              "## 재현", "", "현재 제품의 공식 CAD 런타임 설치 기능의 고정 패키지는 Python 3.10/PythonOCC 7.7.2/NumPy 1.26.4/SciPy 1.11.4입니다. 표면/Tet의 패치 Netgen 환경과 다릅니다. 본 측정 1회이며 진단은 별도로 분리했습니다. " + f"스레드 1개, 외부 {result['request']['wall_timeout']:g}초/{result['request']['rss_limit_gib']:g} GiB 제한입니다. " + "RSS는 작업 프로세스와 자식의 합을 50 ms 간격으로 관측하며, 공유 메모리를 중복 계산할 수 있습니다. 시간에는 반환 또는 중단까지 수행한 CAD 읽기·표시용 테셀레이션·추출·감사 작업이 포함됩니다. 완료 여부는 위 표와 진단에 구분했으며 보고서 그림과 FE 메싱은 제외합니다.", "",
              "```bash", "python scripts/reconstruction/complex_midsurface_check.py \\",
              "  --source /path/to/framework_desktop_psu_duct_original.step --cad-python /path/to/cad/python \\",
              "  --work /path/to/midsurface-check", "```", "",
              "`result.json`, 단계별 JSON, `extraction/`의 원본 BREP와 NPZ, 로그를 함께 보존했습니다. " + ("최종 추출 결과가 없어 중립면 BREP는 만들어지지 않았습니다. " if not solid else "반환된 후보의 BREP와 감사 결과도 함께 보존했습니다. ") + "같은 폴더는 `--render-only`로 그림만 다시 만들고, 코드나 조건이 바뀌면 새 작업 폴더를 사용합니다.", "",
              "[측정 수치](images/complex-midsurface/measurements.json) · [공개 원본](https://github.com/FrameworkComputer/Framework-Desktop/tree/75ee2c4395f34d5d98c56f81f4930fe44aed41d0/Case) · [입력 출처·배포 조건](complex-meshing-inputs.json)", ""]
    args.document.write_text("\n".join(lines), encoding="utf8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", type=Path)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--source-preview", type=Path)
    parser.add_argument("--cad-python")
    parser.add_argument("--work", type=Path)
    parser.add_argument("--timeout", type=float, default=180)
    parser.add_argument("--memory-gib", type=float, default=2.5)
    parser.add_argument("--render-only", action="store_true")
    parser.add_argument("--trace-phases", action="store_true")
    parser.add_argument("--diagnostic-work", type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / "docs/images/complex-midsurface")
    parser.add_argument("--document", type=Path, default=ROOT / "docs/complex-midsurface-check.md")
    args = parser.parse_args()
    if args.worker:
        worker(json.loads(args.worker.read_text()))
        return
    if not args.work or (not args.render_only and (not args.source or not args.cad_python)):
        parser.error("--work and (unless render-only) --source/--cad-python required")
    if not all(math.isfinite(x) for x in (args.timeout, args.memory_gib)) or args.timeout <= 15 or args.memory_gib <= 0:
        parser.error("timeout must exceed 15 seconds; memory must be positive")
    result = json.loads((args.work / "result.json").read_text()) if args.render_only else execute(args)
    render_and_report(args, result)
    print(json.dumps({"status": result["status"], "document": str(args.document)}))


if __name__ == "__main__":
    main()
