"""Run product mesh options on identical inputs and render a user-facing report.

External CAD files and mesh arrays stay in --work-directory. Only the compact
measurements and rendered pictures go into --output-directory. No screenshot or
mesh is synthesized: every edge shown comes from a completed product API call.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import platform
import statistics
import sys
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))


@dataclass(frozen=True)
class ModelCase:
    key: str
    title: str
    source: Path
    size: float
    camera: tuple[float, float] = (25, -55)


@dataclass(frozen=True)
class MeshOption:
    key: str
    title: str
    parameters: dict


class MeshMeasurements:
    """Geometric metrics evaluated on the actual returned analysis elements."""

    @staticmethod
    def triangle_min_angles(points, triangles):
        if not len(triangles):
            return np.empty(0)
        p = points[triangles]
        angles = []
        for i in range(3):
            a, b = p[:, (i + 1) % 3] - p[:, i], p[:, (i + 2) % 3] - p[:, i]
            denominator = np.linalg.norm(a, axis=1) * np.linalg.norm(b, axis=1)
            if np.any(denominator <= 0) or not np.isfinite(denominator).all():
                raise ValueError("Surface metric contains a degenerate edge.")
            cosine = np.einsum("ij,ij->i", a, b) / denominator
            angles.append(np.degrees(np.arccos(np.clip(cosine, -1, 1))))
        return np.min(angles, axis=0)

    @staticmethod
    def quad_corner_jacobians(points, quads):
        if not len(quads):
            return np.empty(0)
        p = points[quads]
        normal = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]) + np.cross(p[:, 2] - p[:, 0], p[:, 3] - p[:, 0])
        norm = np.linalg.norm(normal, axis=1)
        if np.any(norm <= 0) or not np.isfinite(norm).all():
            raise ValueError("Quad metric contains an undefined element normal.")
        normal /= norm[:, None]
        values = []
        for i in range(4):
            a, b = p[:, (i + 1) % 4] - p[:, i], p[:, (i - 1) % 4] - p[:, i]
            denominator = np.linalg.norm(a, axis=1) * np.linalg.norm(b, axis=1)
            if np.any(denominator <= 0) or not np.isfinite(denominator).all():
                raise ValueError("Quad metric contains a degenerate edge.")
            values.append(np.einsum("ij,ij->i", np.cross(a, b), normal) / denominator)
        return np.min(values, axis=0)

    @classmethod
    def surface(cls, points, triangles, quads):
        used = np.unique(np.concatenate((triangles.ravel(), quads.ravel())))
        angles, jacobians = cls.triangle_min_angles(points, triangles), cls.quad_corner_jacobians(points, quads)
        return {"nodes": len(used), "stored_points": len(points), "triangles": len(triangles), "quads": len(quads),
                "quad_percent": 100 * len(quads) / max(1, len(triangles) + len(quads)),
                "triangle_min_angle_degrees": float(angles.min()) if len(angles) else None,
                "quad_min_scaled_jacobian": float(jacobians.min()) if len(jacobians) else None,
                "triangles_below_10_degrees": int(np.count_nonzero(angles < 10)),
                "quads_below_01_scaled_jacobian": int(np.count_nonzero(jacobians < .1))}

    @staticmethod
    def volume(points, cells):
        from caelab_prep.reconstruction.native.tetra import quality_values
        p = points[cells]
        signed = np.linalg.det(np.stack((p[:, 1] - p[:, 0], p[:, 2] - p[:, 0], p[:, 3] - p[:, 0]), axis=1)) / 6
        q = quality_values(points, cells)
        return {"nodes": len(np.unique(cells)), "stored_points": len(points), "tetrahedra": len(cells), "minimum_quality": float(q.min()),
                "quality_p05": float(np.quantile(q, .05)), "quality_below_02": int(np.count_nonzero(q < .2)),
                "nonpositive_tetrahedra": int(np.count_nonzero(signed <= 0)), "volume": float(signed.sum())}


class ComparisonRunner:
    """Own invocation, timing and persisted mesh arrays; never alter app state."""

    def __init__(self, work_directory: Path, repetitions: int):
        self.work_directory = work_directory
        self.work_directory.mkdir(parents=True, exist_ok=True)
        self.repetitions = repetitions
        self.rows = []

    def cad(self, model: ModelCase, option: MeshOption):
        from caelab_prep.reconstruction.cad_meshing import mesh_cad
        key = f"{model.key}--{option.key}"
        parameters = {"size": model.size, "threads": 1, "timeout": 90, **option.parameters}
        row = {"key": key, "group": "cad", "model": model.key, "model_title": model.title,
               "option": option.key, "option_title": option.title, "parameters": parameters}
        print(f"Running {key}", flush=True)
        try:
            durations, mesh = [], None
            for _ in range(self.repetitions):
                started = time.perf_counter()
                current = mesh_cad(model.source, **parameters)
                durations.append(time.perf_counter() - started)
                if mesh is None:
                    mesh = current
                elif (len(current.points), len(current.triangles), len(current.quads), len(current.tetrahedra)) != (len(mesh.points), len(mesh.triangles), len(mesh.quads), len(mesh.tetrahedra)):
                    row["repeated_counts_differ"] = True
            row.update(status="ok", seconds=statistics.median(durations), seconds_samples=durations,
                       metrics=MeshMeasurements.surface(mesh.points, mesh.triangles, mesh.quads),
                       cad_faces=mesh.report["face_count"], covered_faces=len(set(mesh.face_ids) | set(mesh.quad_face_ids)),
                       structured_faces=sum(bool(x.get("structured")) for x in mesh.report.get("face_diagnostics", {}).values()),
                       engine=mesh.report["netgen_version"])
            cad_area = sum(mesh.report["cad_face_areas"][face] for face in mesh.report.get("selected_face_ids", range(mesh.report["face_count"])))
            row["metrics"]["surface_area_error_percent"] = 100 * abs(mesh.report["mesh_area"] - cad_area) / cad_area
            if len(mesh.tetrahedra):
                row["metrics"].update(MeshMeasurements.volume(mesh.points, mesh.tetrahedra))
            np.savez_compressed(self.work_directory / f"{key}.npz", points=mesh.points, triangles=mesh.triangles,
                                quads=mesh.quads, tetrahedra=mesh.tetrahedra)
        except (RuntimeError, ValueError, TimeoutError, ImportError, OSError) as error:
            row.update(status="failed", error=str(error)[-4000:])
        self.rows.append(row)
        self.checkpoint()
        return row

    def fill(self, model: ModelCase, option: MeshOption):
        from caelab_prep.reconstruction.netgen_fill import fill_with_fallback
        key = f"{model.key}--{option.key}"
        parameters = {"fast_timeout": 30, "timeout": 90, "threads": 1, **option.parameters}
        row = {"key": key, "group": "fill", "model": model.key, "model_title": model.title,
               "option": option.key, "option_title": option.title, "parameters": parameters}
        print(f"Running {key}", flush=True)
        try:
            with np.load(self.work_directory / f"{model.key}--tri.npz") as source:
                points, triangles = source["points"].copy(), source["triangles"].copy()
            # Match GUI capture_surface: retain every referenced node exactly,
            # and omit storage-only points that no surface element uses.
            used, inverse = np.unique(triangles, return_inverse=True)
            points, triangles = points[used], inverse.reshape(triangles.shape)
            row.update(boundary_nodes=len(points), boundary_triangles=len(triangles))
            durations, result = [], None
            for _ in range(self.repetitions):
                start = time.perf_counter()
                current = fill_with_fallback(points, triangles, **parameters).require_success()
                durations.append(time.perf_counter() - start)
                if result is None:
                    result = current
                elif len(current.tetrahedra) != len(result.tetrahedra):
                    row["repeated_counts_differ"] = True
            row.update(status="ok", seconds=statistics.median(durations), seconds_samples=durations,
                       metrics=MeshMeasurements.volume(result.points, result.tetrahedra), diagnostics=result.diagnostics)
            np.savez_compressed(self.work_directory / f"{key}.npz", points=result.points, triangles=triangles,
                                quads=np.empty((0, 4), int), tetrahedra=result.tetrahedra)
        except (RuntimeError, ValueError, TimeoutError, ImportError, OSError) as error:
            row.update(status="failed", error=str(error)[-4000:])
        self.rows.append(row)
        self.checkpoint()

    def checkpoint(self):
        (self.work_directory / "measurements.json").write_text(json.dumps(self.rows, indent=2, ensure_ascii=False) + "\n", encoding="utf8")


class MeshFigureRenderer:
    """Render actual connectivity with a fixed camera and scale per model."""

    def __init__(self, work_directory: Path, output_directory: Path):
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib import font_manager
        fonts = {f.name for f in font_manager.fontManager.ttflist}
        if "Noto Sans CJK JP" in fonts:
            plt.rcParams["font.family"] = "Noto Sans CJK JP"
        plt.rcParams.update({"font.size": 11, "axes.unicode_minus": False})
        self.plt, self.work_directory, self.output_directory = plt, work_directory, output_directory

    @staticmethod
    def cutaway_faces(points, cells, cut_y):
        # Remove the front half of the real tetrahedra, then extract the
        # remaining boundary. This exposes real interior cells, not a skin.
        centroid = points[cells].mean(axis=1)
        active = cells[centroid[:, 1] >= cut_y]
        faces = np.concatenate([active[:, list(face)] for face in ((0, 2, 1), (0, 1, 3), (1, 2, 3), (2, 0, 3))])
        keys, index, counts = np.unique(np.sort(faces, axis=1), axis=0, return_index=True, return_counts=True)
        return faces[index[counts == 1]]

    def reference_frame(self, model: ModelCase, rows: list[dict]):
        reference = self.work_directory / f"{model.key}--tri.npz"
        if not reference.is_file():
            reference = next((self.work_directory / (row["key"] + ".npz") for row in rows if row["status"] == "ok"), None)
        if reference is None:
            return np.zeros(3), 1.0, 0.0
        with np.load(reference) as source:
            low, high = source["points"].min(axis=0), source["points"].max(axis=0)
        return (low + high) / 2, max(high - low) * .55, float((low[1] + high[1]) / 2)

    def render(self, model: ModelCase, rows: list[dict], filename: str, *, cutaway=False):
        from mpl_toolkits.mplot3d.art3d import Poly3DCollection
        middle, span, cut_y = self.reference_frame(model, rows)
        columns = min(3, len(rows))
        count_rows = (len(rows) + columns - 1) // columns
        fig = self.plt.figure(figsize=(6 * columns, 5.1 * count_rows), facecolor="#f6f8fc")
        for i, row in enumerate(rows):
            ax = fig.add_subplot(count_rows, columns, i + 1, projection="3d")
            ax.set_facecolor("#f6f8fc")
            ax.set_axis_off()
            ax.set_title(row["option_title"], fontweight="bold", pad=3)
            if row["status"] != "ok":
                ax.text2D(.1, .5, "메시 생성 실패\n이 옵션의 결과를 채택하지 않았습니다.", transform=ax.transAxes, color="#b64a42")
                continue
            data = np.load(self.work_directory / (row["key"] + ".npz"))
            points = data["points"]
            triangles = self.cutaway_faces(points, data["tetrahedra"], cut_y) if cutaway else data["triangles"]
            quads = np.empty((0, 4), int) if cutaway else data["quads"]
            for cells, color in ((triangles, "#7bb8d6"), (quads, "#edc171")):
                if len(cells):
                    ax.add_collection3d(Poly3DCollection(points[cells], facecolor=color, edgecolor="#2d4658", linewidth=.28, alpha=1))
            ax.set_xlim(middle[0] - span, middle[0] + span)
            ax.set_ylim(middle[1] - span, middle[1] + span)
            ax.set_zlim(middle[2] - span, middle[2] + span)
            ax.set_box_aspect((1, 1, 1))
            ax.view_init(*model.camera)
            ax.set_proj_type("ortho")
            m = row["metrics"]
            if cutaway:
                detail = f"Tet {m['tetrahedra']:,} · 최소 품질 {m['minimum_quality']:.3f}"
            else:
                detail = f"Tri {m['triangles']:,} / Quad {m['quads']:,} · 사각형 {m['quad_percent']:.1f}%"
            ax.text2D(.5, .05, detail + f"\n{row['seconds']:.2f}초", ha="center", transform=ax.transAxes)
        fig.suptitle(model.title + (" — 내부 단면 비교" if cutaway else " — 동일 CAD·동일 표시 배율"), fontsize=17, fontweight="bold", y=.995)
        fig.text(.5, .005, "실제 생성 메시 · 같은 카메라와 배율 · 파란색: 삼각형 / 금색: 사각형" if not cutaway else "같은 y 위치를 기준으로 내부를 표시 · CAD 직접 Tet는 표면도 재생성 / 나머지는 동일 표면 입력", ha="center", fontsize=10)
        fig.subplots_adjust(left=0, right=1, bottom=.035, top=.93, hspace=.06, wspace=0)
        fig.savefig(self.output_directory / filename, dpi=150, facecolor=fig.get_facecolor())
        self.plt.close(fig)


    def render_quality(self, model: ModelCase, rows: list[dict]):
        from mpl_toolkits.mplot3d.art3d import Poly3DCollection
        middle, span, _ = self.reference_frame(model, rows)
        fig = self.plt.figure(figsize=(12, 5.8), facecolor="#f6f8fc")
        for index, row in enumerate(rows):
            ax = fig.add_subplot(1, len(rows), index + 1, projection="3d")
            ax.set_facecolor("#f6f8fc"); ax.set_axis_off()
            data = np.load(self.work_directory / (row["key"] + ".npz"))
            points, triangles, quads = data["points"], data["triangles"], data["quads"]
            tri_bad = MeshMeasurements.triangle_min_angles(points, triangles) < 10
            quad_bad = MeshMeasurements.quad_corner_jacobians(points, quads) < .1
            row["metrics"].update(triangles_below_10_degrees=int(tri_bad.sum()), quads_below_01_scaled_jacobian=int(quad_bad.sum()))
            for cells, bad in ((triangles, tri_bad), (quads, quad_bad)):
                if len(cells):
                    ax.add_collection3d(Poly3DCollection(points[cells], facecolor="#9ab0c2", edgecolor="#869bad", linewidth=.2, alpha=.12))
                    if bad.any():
                        ax.add_collection3d(Poly3DCollection(points[cells[bad]], facecolor="#dd3d36", edgecolor="#8f171d", linewidth=.8, alpha=.95))
                        centres = points[cells[bad]].mean(axis=1)
                        ax.scatter(centres[:, 0], centres[:, 1], centres[:, 2], s=10, color="#d62728", depthshade=False)
            ax.set_xlim(middle[0] - span, middle[0] + span); ax.set_ylim(middle[1] - span, middle[1] + span); ax.set_zlim(middle[2] - span, middle[2] + span)
            ax.set_box_aspect((1, 1, 1)); ax.view_init(*model.camera); ax.set_proj_type("ortho")
            ax.set_title(row["option_title"], fontweight="bold")
            ax.text2D(.5, .03, f"빨간색: 삼각형 {tri_bad.sum()}개 / 사각형 {quad_bad.sum()}개", ha="center", transform=ax.transAxes)
        fig.suptitle("23면 부품 — 낮은 품질 요소의 위치", fontsize=17, fontweight="bold")
        fig.text(.5, .035, "표시 기준: 삼각형 최소각 < 10° 또는 사각형 모서리 scaled Jacobian < 0.1", ha="center", fontsize=11)
        fig.text(.5, .005, "위치 확인용 기준이며 해석 적합성 판정이 아닙니다. 배경은 내부 요소도 보이도록 반투명하게 표시합니다.", ha="center", fontsize=10)
        fig.subplots_adjust(left=0, right=1, bottom=.10, top=.90, wspace=0)
        fig.savefig(self.output_directory / "public-quality.png", dpi=160, facecolor=fig.get_facecolor())
        self.plt.close(fig)


def angle(value):
    return "—" if value is None else number(value) + "°"


def number(value, digits=2):
    if value is None:
        return "—"
    return f"{value:.2g}" if 0 < abs(value) < .01 else f"{value:.{digits}f}"


class ComparisonDocument:
    def __init__(self, output: Path):
        self.output = output

    def write(self, rows: list[dict], metadata: dict):
        successful = {(row["model"], row["option"]): row for row in rows if row["status"] == "ok"}
        opening = "**메시 옵션은 형상별 결과를 보고 선택하십시오.** Tri-Only로 전체 형상을 확인한 뒤 Quad-Dom, 구조화 우선, Quad-Only의 요소 배치와 최소 품질을 비교합니다. Quad-Only를 선택해도 삼각형이 남을 수 있습니다."
        standard = successful.get(("public", "fill-standard"))
        off = successful.get(("public", "fill-unimproved"))
        improvement = "사면체 내부 개선은 생성시간과 품질을 함께 비교합니다."
        if standard and off:
            improvement = (f"**이 부품의 Standard 내부 개선 비교:** 10회 개선은 {standard['seconds']:.2f}초, 품질 0.2 미만 {standard['metrics']['quality_below_02']}개입니다. "
                           f"개선을 끄면 {off['seconds']:.2f}초, 기준 미만 {off['metrics']['quality_below_02']}개입니다.")
        sections = ["# 메시 옵션 선택과 실제 결과 비교", "",
            opening, "", improvement, "",
            "이 문서는 앱이 사용하는 메시 API를 직접 실행한 결과입니다. 그림은 반환된 노드와 요소를 그렸으며, 생성 시간에는 별도 작업 프로세스 시작·CAD 읽기·결과 검사가 포함됩니다. GUI 표시·문서 채택·해석 시간은 포함하지 않습니다. 상용 프로그램과의 속도 또는 해석 정확도 비교는 아닙니다.", "",
            "모델 규모를 늘린 실측과 Python 데이터 변환의 메모리 비용은 [생성 속도와 메모리](meshing-performance.md)에 따로 정리했습니다.", "",
            "## 어떤 옵션을 선택하면 되나요?", "",
            "| 옵션 | 적합한 작업 | 확인할 점 |", "|---|---|---|",
            "| Tri-Only | 복잡한 CAD의 첫 메시, 삼각형 쉘 | 원래 CAD의 모든 면이 있는지, 작은 구멍과 곡률이 충분히 분할됐는지 |",
            "| Quad-Dom | 사각형 중심의 쉘 메시 | 일부 삼각형을 허용합니다. 사각형 비율과 최소 품질을 함께 확인합니다. |",
            "| Quad-Only | 사각형 변환을 더 적극적으로 시도 | 전부 사각형이라는 보장은 없습니다. 남은 삼각형 수를 확인합니다. |",
            "| Prefer structured surfaces | 네 변으로 대응 가능한 면에 규칙적인 격자 | 대응하지 않는 면은 일반 변환으로 처리됩니다. 원형 구멍이 있는 면 전체가 자동 매핑되는 것은 아닙니다. |",
            "| Volume tetrahedra | 닫힌 CAD 솔리드의 체적 메시 | 외피 쉘과 솔리드를 중복해 해석 요소로 쓰지 않습니다. |",
            "| Native Fast → Standard | 이미 있는 닫힌 삼각 표면을 유지하면서 체적 채우기 | Fast가 거절되면 Standard로 전환됩니다. 실제 사용한 방법을 결과에서 확인합니다. |",
            "| Native Standard | 내부 크기를 직접 주거나 Fast가 어려운 표면 | Fast의 최소 품질 문턱과 별개입니다. 생성 후 낮은 품질 요소를 확인합니다. |", "",
            "## 비교 조건", "",
            f"- 실행 환경: {metadata['platform']}, Python {metadata['python']}. Netgen {metadata['engine'].split('-0-g')[0]} (패치된 실행 환경).",
            f"- CPU: {metadata.get('cpu_model', metadata.get('cpu', 'unknown'))}.",
            f"- 생성 스레드 1개, 각 옵션 {metadata['repetitions']}회 실행의 중앙값입니다. 공유 실행 환경의 관측값이며 작은 시간 차이를 성능 우열로 해석하지 않습니다.",
            "- 노드 수는 실제 요소가 참조하는 노드 수입니다. 내부 저장 배열에 남은 미참조 점은 제외합니다.",
            "- 표의 요소 수와 그림은 첫 실행 결과입니다. 반복 실행의 요소 수가 달라진 경우 별도 표시합니다.",
            "- 표면 비교 기본값: grading 0.3, curvature safety 2, segments per edge 1. 모델별 목표 크기는 아래에 표시합니다.",
            "- 구멍 평판은 40 × 30 mm, 구멍 반지름 5 mm인 저장소 예제입니다. 절곡면은 저장소의 둥근 L 중립면 예제입니다.",
            "- 23면 부품은 [pythonocc-demos 공개 CAD](https://github.com/tpaviot/pythonocc-demos/blob/02ad16678a01f2047d110331f77c8ceabd34bfb3/assets/models/face_recognition_sample_part.stp)입니다. 입력 파일은 비교 실행 때 따로 받으며 이 문서에 재배포하지 않습니다.", "",
            "## 표면 요소 옵션 비교", ""]
        for key, title, size in (("hole", "구멍 있는 평판", 2.5), ("bend", "둥근 L 절곡면", 5), ("public", "23면 공개 기계부품", 30)):
            group = [row for row in rows if row["model"] == key and row["option"] in {"tri", "quad-dom", "quad-only", "quad-dom-structured", "quad-only-structured"}]
            if not group:
                continue
            sections += [f"### {title} · 목표 크기 {size:g} mm", "", f"![{title} 메시 옵션 비교](images/meshing-options/{key}-surface.png)", "",
                "| 옵션 | 시간(초) | 삼각형 | 사각형 | 사각형 비율 | 삼각형 최소각 | 사각형 최소 scaled J | 면 누락 |",
                "|---|---:|---:|---:|---:|---:|---:|---:|"]
            for row in group:
                if row["status"] != "ok":
                    sections.append(f"| {row['option_title']} | 생성 실패 | — | — | — | — | — | — |")
                    continue
                m = row["metrics"]
                sections.append(f"| {row['option_title']} | {row['seconds']:.2f} | {m['triangles']:,} | {m['quads']:,} | {m['quad_percent']:.1f}% | {angle(m['triangle_min_angle_degrees'])} | {number(m['quad_min_scaled_jacobian'], 3)} | {row['cad_faces'] - row['covered_faces']} |")
            sections.append("")
            by_option = {row["option"]: row for row in group if row["status"] == "ok"}
            dom, mapped, only = (by_option.get(option) for option in ("quad-dom", "quad-dom-structured", "quad-only"))
            if key == "hole" and dom and only:
                a, b = dom["metrics"], only["metrics"]
                preference = "**이 평판은 Quad-Dom을 권장합니다.** " if (a["quad_percent"] >= b["quad_percent"] and a["quad_min_scaled_jacobian"] is not None and b["quad_min_scaled_jacobian"] is not None and a["quad_min_scaled_jacobian"] >= b["quad_min_scaled_jacobian"]) else ""
                statement = (f"{preference}Quad-Dom은 사각형 {a['quad_percent']:.1f}%, 최소 scaled J {number(a['quad_min_scaled_jacobian'], 3)}입니다. "
                             f"Quad-Only는 사각형 {b['quad_percent']:.1f}%, 최소 scaled J {number(b['quad_min_scaled_jacobian'], 3)}, 남은 삼각형 {b['triangles']}개입니다.")
                if mapped and mapped["structured_faces"] == 0:
                    statement += " 구조화 우선을 켜도 매핑된 면은 없었습니다."
                sections += [statement, ""]
            elif key == "bend" and dom and mapped:
                a, b = dom["metrics"], mapped["metrics"]
                preference = "**이 절곡면은 구조화 우선이 유리합니다.** " if (mapped["structured_faces"] > 0 and b["triangles"] == 0 and a["quad_min_scaled_jacobian"] is not None and b["quad_min_scaled_jacobian"] is not None and b["quad_min_scaled_jacobian"] >= a["quad_min_scaled_jacobian"]) else ""
                sections += [f"{preference}구조화 우선으로 {mapped['structured_faces']}개 면을 매핑했습니다. 구조화 끔/켬의 사각형 수는 {a['quads']}/{b['quads']}개, 삼각형 수는 {a['triangles']}/{b['triangles']}개, 최소 scaled J은 {number(a['quad_min_scaled_jacobian'], 3)}/{number(b['quad_min_scaled_jacobian'], 3)}입니다. 이 결과는 해당 예제에 대한 것이며 복잡한 분기·리브까지 자동 처리한다는 뜻은 아닙니다.", ""]
            elif key == "public" and dom and mapped and only:
                a, b, c = dom["metrics"], mapped["metrics"], only["metrics"]
                preference = "**이 부품에서는 Quad-Dom의 구조화 우선을 끄는 편이 낫습니다.** " if (a["quad_min_scaled_jacobian"] is not None and b["quad_min_scaled_jacobian"] is not None and b["quad_min_scaled_jacobian"] < a["quad_min_scaled_jacobian"]) else ""
                statement = f"{preference}구조화 끔/켬의 최소 scaled J은 {number(a['quad_min_scaled_jacobian'], 3)}/{number(b['quad_min_scaled_jacobian'], 3)}입니다. Quad-Only의 최소 삼각각은 {angle(c['triangle_min_angle_degrees'])}입니다."
                if c["triangle_min_angle_degrees"] is not None and c["triangle_min_angle_degrees"] < .01:
                    statement += " 거의 퇴화한 삼각형이 있어 **이 Quad-Only 결과를 해석에 바로 쓰시면 안 됩니다.** 문제 면의 국부 크기·분할·요소 품질을 수정한 뒤 사용해야 합니다."
                sections += [statement, ""]
        sections += ["### 낮은 품질 요소는 어디에 있나요?", "",
            "![낮은 품질 요소 위치](images/meshing-options/public-quality.png)", "",
            "빨간색은 삼각형 최소각 10° 미만 또는 사각형 모서리 scaled Jacobian 0.1 미만인 요소입니다. 이 수치는 문제 위치를 찾기 위한 표시 기준이며 솔버별 품질 기준을 대신하지 않습니다. 전체 보기에서 거의 보이지 않는 가늘고 작은 요소도 빨간 점으로 표시했습니다.", ""]
        sensitivity = [row for row in rows if row["option"].startswith("setting-")]
        if sensitivity:
            sections += ["## 크기·곡률·성장률을 바꾸면", "", "23면 부품의 Tri-Only에서 한 번에 한 옵션만 바꿨습니다.", "",
                "![메시 크기 및 곡률 옵션 비교](images/meshing-options/public-settings.png)", "",
                "| 설정 | 시간(초) | 노드 | 삼각형 | 최소각 | CAD 표면적 차이 |", "|---|---:|---:|---:|---:|---:|"]
            for row in sensitivity:
                if row["status"] == "ok":
                    m = row["metrics"]
                    sections.append(f"| {row['option_title']} | {row['seconds']:.2f} | {m['nodes']:,} | {m['triangles']:,} | {angle(m['triangle_min_angle_degrees'])} | {m['surface_area_error_percent']:.3f}% |")
                else:
                    sections.append(f"| {row['option_title']} | 생성 실패 | — | — | — | — |")
            sections.append("")
        if sensitivity:
            by_setting = {row["option"]: row for row in sensitivity if row["status"] == "ok"}
            if all(key in by_setting for key in ("setting-baseline", "setting-fine", "setting-curvature")):
                base, fine, curved = (by_setting[key]["metrics"] for key in ("setting-baseline", "setting-fine", "setting-curvature"))
                baseline_size = by_setting["setting-baseline"]["parameters"]["size"]
                fine_size = by_setting["setting-fine"]["parameters"]["size"]
                preference = "**이 모델에서는 Curvature safety를 올리면 총면적 차이가 줄었습니다.** " if curved["surface_area_error_percent"] < base["surface_area_error_percent"] else ""
                sections += [f"{preference}목표 크기 {baseline_size:g}/{fine_size:g} mm의 삼각형 수는 {base['triangles']:,}/{fine['triangles']:,}개, 총면적 차이는 {base['surface_area_error_percent']:.3f}/{fine['surface_area_error_percent']:.3f}%입니다. Curvature safety 변경 결과의 총면적 차이는 {curved['surface_area_error_percent']:.3f}%입니다. 크기와 곡률 설정의 효과를 각각 확인하십시오.", ""]
        volume = [row for row in rows if row["group"] == "fill" or row["option"] == "cad-tet"]
        if volume:
            sections += ["## 닫힌 표면의 사면체 채우기", "",
                "23면 부품의 Tri-Only에서 만든 **동일한 표면 노드와 삼각형**을 입력했습니다. GUI와 같이 어떤 요소도 참조하지 않는 저장용 점만 제외했고, 노드 좌표나 경계 삼각형을 병합·수정하지 않았습니다. CAD 직접 체적 메시 행은 CAD에서 표면까지 다시 생성하므로 별도 기준값입니다. 아래 그림은 표면만 보여주지 않고 공통 입력 경계 상자의 y방향 중간 위치를 기준으로, 요소 중심이 앞쪽에 놓인 사면체를 제거해 내부를 드러냈습니다. 모든 옵션에 같은 절단 위치를 사용합니다.", "",
                "![동일 표면의 사면체 채우기 비교](images/meshing-options/public-volume.png)", "",
                "| 요청 옵션 | 실제 방법 | 시간(초) | Tet 수 | 최소 품질 | 하위 5% 품질 | 품질 0.2 미만 | 비양수 체적 |", "|---|---|---:|---:|---:|---:|---:|---:|"]
            for row in volume:
                if row["status"] != "ok":
                    sections.append(f"| {row['option_title']} | 생성 실패 | — | — | — | — | — | — |")
                    continue
                m = row["metrics"]
                diag = row.get("diagnostics", {})
                method = {"netgen": "Standard", "independent_fast": "Fast"}.get(diag.get("engine"), "CAD / Netgen")
                if diag.get("fast_message"):
                    method = "Standard (Fast 거절 후 전환)"
                sections.append(f"| {row['option_title']} | {method} | {row['seconds']:.2f} | {m['tetrahedra']:,} | {m['minimum_quality']:.3f} | {m['quality_p05']:.3f} | {m['quality_below_02']:,} | {m['nonpositive_tetrahedra']} |")
            sections.append("")
        by_fill = {row["option"]: row for row in volume if row["status"] == "ok"}
        if all(key in by_fill for key in ("fill-auto", "fill-standard", "fill-fewer", "fill-unimproved")):
            auto, standard, fewer, off = (by_fill[key] for key in ("fill-auto", "fill-standard", "fill-fewer", "fill-unimproved"))
            diagnosis = auto.get("diagnostics", {})
            automatic = ("Fast가 거절되어 Standard로 전환됐습니다." if diagnosis.get("fallback") else
                         "Fast가 체적 메시를 생성했습니다." if diagnosis.get("engine") == "independent_fast" else
                         "자동 선택은 Standard를 사용했습니다.")
            preference = "**Standard 설정끼리 비교하면 이 표면은 개선 10회가 유리합니다.** " if (standard["metrics"]["quality_below_02"] < off["metrics"]["quality_below_02"] and standard["metrics"]["minimum_quality"] >= fewer["metrics"]["minimum_quality"]) else ""
            sections += [f"{preference}{automatic} 자동 선택은 {auto['seconds']:.2f}초·{auto['metrics']['tetrahedra']:,}개 Tet, 직접 Standard는 {standard['seconds']:.2f}초·{standard['metrics']['tetrahedra']:,}개 Tet입니다. 개선을 끈 결과는 {off['seconds']:.2f}초, 품질 0.2 미만 {off['metrics']['quality_below_02']}개이며, 3회 개선은 {fewer['seconds']:.2f}초, 기준 미만 {fewer['metrics']['quality_below_02']}개입니다. 이것은 이 부품의 관측이며 다른 형상의 성능을 일반화하지 않습니다.", ""]
        sections += ["## 품질 수치 읽는 법", "",
            "- **삼각형 최소각**: 모든 삼각형의 가장 작은 내각입니다. 가늘고 긴 삼각형일수록 작습니다. 정삼각형은 60°입니다.",
            "- **사각형 최소 scaled Jacobian**: 각 꼭짓점의 두 변이 이루는 정규화된 방향성 면적의 최솟값입니다. 직각 평면 격자는 1, 찌그러지면 0에 가까워지며 음수이면 뒤집힌 모서리가 있습니다. 무차원 지표이며 원래 Jacobian 행렬식이나 앱 품질 경고의 corner ratio와는 정의가 다릅니다. 워페이지·종횡비까지 모두 평가하는 지표는 아닙니다.",
            "- **Tet 품질**: 앱의 정규화된 최소 높이/최장 변 지표입니다. 정사면체가 1이고 납작해질수록 0에 가까워집니다. 하위 5% 값과 0.2 미만 개수도 함께 보십시오. 0.2는 이 앱 Fast 설정의 기본 문턱이며 모든 해석에 통용되는 합격 기준은 아닙니다.",
            "- **사각형 비율**은 표면 요소 개수 기준입니다. 삼각형과 사각형은 면적과 노드 수가 다르므로 비율만으로 해석 정확도나 계산비용을 판단하지 않습니다.",
            "- **CAD 표면적 차이**는 메시 평면 요소들의 총면적과 원래 CAD 총면적 차이의 절댓값입니다. 곡률 분할 영향을 읽는 보조 지표이며 국부 최대 형상 오차를 대신하지 않습니다.",
            "- 면 누락 0은 모든 CAD 면에 요소가 생겼다는 뜻입니다. 곡면 근사 오차, 접합·접촉, 두께, 하중 응답까지 맞다는 뜻은 아닙니다.", "",
            "## 나머지 설정의 사용법", "",
            "| 설정 | 조절 효과와 사용 시점 | 이번 비교 범위 |", "|---|---|---|",
            "| Target size | 전체 목표 요소 크기입니다. 작게 하면 대체로 요소와 계산량이 증가합니다. | 23면 부품 15 / 30 / 45 mm |",
            "| Mesh grading | 크기가 변하는 속도입니다. 작은 값은 더 완만한 전이를 유도합니다. | 0.15 / 0.3 비교 |",
            "| Curvature safety | 굽은 부분을 더 촘촘하게 나눌 때 올립니다. | 2 / 4 비교 |",
            "| Segments per edge | CAD 모서리 분할을 더 확보할 때 올립니다. | 1 / 3 비교 |",
            "| Local face size | 구멍·접촉부 등 지정한 면만 세밀하게 만듭니다. | 전체 옵션 비교와 별도로 사용합니다. |",
            "| Edge node count / bias | 경계 노드 수를 고정하거나 한쪽으로 촘촘히 배치합니다. | 패치된 Netgen이 필요하며 자동 구조화의 경계 분할에도 사용됩니다. |",
            "| Selected faces | 전체 모델 중 일부 면만 표면 메시로 만듭니다. | 체적 생성에는 전체 닫힌 경계가 필요합니다. |",
            "| Threads | CAD 면 생성 병렬도입니다. | 이번에는 비교 조건을 맞추기 위해 1로 고정했습니다. |",
            "| Fast quality gate / minimum | Fast 결과의 최소 품질 문턱입니다. | 기본 0.2; 끄더라도 뒤집힘이나 열린 경계가 허용되는 것은 아닙니다. |",
            "| Interior growth / size | Standard 내부 크기 전이와 목표 크기입니다. | growth 1.3; 양의 내부 크기는 Standard를 선택합니다. |",
            "| Improve / fewer passes | Standard 내부 최적화 유무, 10회와 3회 차이입니다. | 같은 닫힌 표면으로 직접 비교했습니다. |", "",
            "## 다시 실행하기", "",
            "앱의 CAD/메시 실행 환경과 native 모듈이 설치된 상태에서 저장소 루트에서 실행합니다. `--public-part`에는 위 공개 STEP를 내려받은 경로를 지정합니다.", "",
            "```bash", "python scripts/reconstruction/mesh_option_comparison.py \\",
            "  --public-part /path/to/face_recognition_sample_part.stp \\",
            "  --work-directory /path/to/mesh-comparison-work \\",
            "  --output-directory docs/images/meshing-options --repetitions 3", "```", "",
            "`--render-only`는 작업 폴더의 측정값과 `run-metadata.json`을 그대로 사용해 그림·문서만 다시 만듭니다. 재표시하는 PC의 환경이나 `--repetitions` 값으로 원래 측정 기록을 바꾸지 않습니다.", "",
            "구조화 메시와 정확한 경계 분할은 **Tools → CAD and meshing runtime setup**에서 설치한 패치 Netgen을 사용합니다. 별도 실행 환경을 명시하려면 `CAELAB_NETGEN_ROOT` 또는 `CAELAB_NETGEN_PYTHON`과 `CAELAB_NETGEN_PREFIX`를 지정합니다.", "",
            "[수치 데이터](images/meshing-options/measurements.json) · [실행 스크립트](../scripts/reconstruction/mesh_option_comparison.py)", ""]
        failures = [row for row in rows if row["status"] != "ok"]
        if failures:
            sections += ["## 이 실행에서 생성하지 못한 조합", ""]
            for row in failures:
                reason = row["error"].strip().splitlines()[-1]
                sections.append(f"- {row['model_title']} / {row['option_title']}: `{reason}`")
            sections.append("")
        varying = [row for row in rows if row.get("repeated_counts_differ")]
        if varying:
            sections += ["반복 실행에서 요소 수가 달라진 조합: " + ", ".join(row["option_title"] for row in varying) + ". 표와 그림은 첫 실행입니다.", ""]
        self.output.write_text("\n".join(sections), encoding="utf8")


def run_metadata(work_directory: Path, repetitions: int, *, render_only: bool):
    """Preserve the measuring machine and trial count across later rendering."""
    path = work_directory / "run-metadata.json"
    if render_only:
        if not path.is_file():
            raise ValueError("Original run-metadata.json is required; rendering must not invent a measuring environment.")
        metadata = json.loads(path.read_text(encoding="utf8"))
        if not isinstance(metadata.get("repetitions"), int) or metadata["repetitions"] < 1:
            raise ValueError("The saved measurement repetition count is invalid.")
        return metadata
    metadata = {"created_utc": datetime.now(timezone.utc).isoformat(), "platform": platform.platform(), "python": platform.python_version(),
                "repetitions": repetitions, "cpu_model": next((line.partition(":")[2].strip() for line in Path("/proc/cpuinfo").read_text().splitlines() if line.startswith("model name")), platform.machine()) if Path("/proc/cpuinfo").exists() else platform.processor(),
                "engine": "unavailable", "cpu": platform.processor() or platform.machine()}
    work_directory.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf8")
    return metadata


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--public-part", type=Path, required=True)
    parser.add_argument("--work-directory", type=Path, required=True)
    parser.add_argument("--output-directory", type=Path, default=ROOT / "docs/images/meshing-options")
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--render-only", action="store_true")
    args = parser.parse_args()
    if args.repetitions < 1:
        parser.error("--repetitions must be positive")
    if not args.public_part.is_file():
        parser.error("--public-part must be the downloaded public STEP file")
    args.output_directory.mkdir(parents=True, exist_ok=True)
    models = [ModelCase("hole", "구멍 있는 평판", ROOT / "docs/research/beidprep-rea-20261130/netgen-lab/inputs/plate_with_hole.step", 2.5, (90, -90)),
              ModelCase("bend", "둥근 L 절곡면", ROOT / "docs/mesher-evidence/2026-11-02/midsurface/results/rounded_L/candidate.brep", 5, (25, -65)),
              ModelCase("public", "23면 공개 기계부품", args.public_part.resolve(), 30, (25, -55))]
    options = [MeshOption("tri", "Tri-Only", {"surface_mode": "tri-only"}),
               MeshOption("quad-dom", "Quad-Dom / 구조화 끔", {"surface_mode": "quad-dom", "structured": False}),
               MeshOption("quad-only", "Quad-Only / 구조화 끔", {"surface_mode": "quad-only", "structured": False}),
               MeshOption("quad-dom-structured", "Quad-Dom / 구조화 켬", {"surface_mode": "quad-dom", "structured": True}),
               MeshOption("quad-only-structured", "Quad-Only / 구조화 켬", {"surface_mode": "quad-only", "structured": True})]
    settings = [MeshOption("setting-baseline", "기본 / 크기 30 mm", {}),
                MeshOption("setting-fine", "크기 15 mm", {"size": 15}),
                MeshOption("setting-coarse", "크기 45 mm", {"size": 45}),
                MeshOption("setting-grading", "Grading 0.15", {"grading": .15}),
                MeshOption("setting-curvature", "Curvature safety 4", {"curvature_safety": 4}),
                MeshOption("setting-segments", "Segments per edge 3", {"segments_per_edge": 3})]
    fills = [MeshOption("fill-auto", "Fast → Standard", {"fast_enabled": True}),
             MeshOption("fill-standard", "Standard / 개선 10회", {"fast_enabled": False}),
             MeshOption("fill-fewer", "Standard / 개선 3회", {"fast_enabled": False, "fewer_passes": True}),
             MeshOption("fill-unimproved", "Standard / 개선 끔", {"fast_enabled": False, "improve": False})]
    metadata = run_metadata(args.work_directory, args.repetitions, render_only=args.render_only)
    runner = ComparisonRunner(args.work_directory, metadata["repetitions"])
    if args.render_only:
        runner.rows = json.loads((args.work_directory / "measurements.json").read_text())
    else:
        for model in models:
            for option in options:
                runner.cad(model, option)
        for option in settings:
            runner.cad(models[-1], option)
        runner.cad(models[-1], MeshOption("cad-tet", "CAD 직접 Tet", {"dimension": 3}))
        for option in fills:
            runner.fill(models[-1], option)
    successful = [row for row in runner.rows if row["status"] == "ok"]
    if not args.render_only:
        metadata["engine"] = next((row.get("engine") for row in successful if row.get("engine")), "unavailable")
        (args.work_directory / "run-metadata.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf8")
    renderer = MeshFigureRenderer(args.work_directory, args.output_directory)
    for model in models:
        renderer.render(model, [row for row in runner.rows if row["model"] == model.key and row["option"] in {o.key for o in options}], f"{model.key}-surface.png")
    renderer.render(models[-1], [row for row in runner.rows if row["option"].startswith("setting-")], "public-settings.png")
    renderer.render(models[-1], [row for row in runner.rows if row["group"] == "fill" or row["option"] == "cad-tet"], "public-volume.png", cutaway=True)
    quality_rows = [row for row in runner.rows if row["model"] == "public" and row["option"] in {"quad-dom", "quad-only"} and row["status"] == "ok"]
    if quality_rows:
        renderer.render_quality(models[-1], quality_rows)
    successful = [row for row in runner.rows if row["status"] == "ok"]
    for row in runner.rows:
        row.get("diagnostics", {}).pop("runtime_prefix", None)
    (args.output_directory / "measurements.json").write_text(json.dumps({"environment": metadata, "results": runner.rows}, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    ComparisonDocument(ROOT / "docs/meshing-options.md").write(runner.rows, metadata)
    print(f"Completed {len(successful)}/{len(runner.rows)} combinations", flush=True)


if __name__ == "__main__":
    main()
