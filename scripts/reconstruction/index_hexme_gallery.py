"""Build the browsable HexMe index from the published measurements and sections."""
import argparse
import csv
import hashlib
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs/mesher-evidence/2026-12-02"
GALLERY = EVIDENCE / "hexme-gallery"
GROUPS = {"industrial": "산업 CAD", "nasty": "난형 CAD", "simple": "합성 CAD"}
METHODS = {"cartesian": "Cartesian", "hxt": "방향장/HXT"}
MISSING = {
    "product_memory_guard": "제품의 작업 메모리 한도를 초과했습니다.",
    "product_volume_precision_guard": "자식 요소의 체적 보존 오차가 허용 범위를 넘었습니다.",
    "not_submitted_input_resource_limit": "공식 VTK 입력이 이번 실행의 128 MiB 한도를 초과했습니다.",
}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def count(value):
    return f"{value:,}" if value is not None else "미확보"


def load_records():
    pure_dir = EVIDENCE / "independent-hexme"
    sections = {r["id"]: r for r in read(GALLERY / "sections.json")}
    baseline = {r["model"]: r for r in read(EVIDENCE / "adaptive-portfolio/hexme63-default.json")["cases"]}
    pure = {r["id"]: r for r in read(pure_dir / "thex-catalog-benchmark.json")["rows"]}
    addendum = read(pure_dir / "thex-catalog-addendum.json")
    for item in addendum["additional_run_records"]:
        pure[item["id"]] = item["raw_product_and_independent_vtk_record"]
    missing = {r["id"]: MISSING[r["outcome_class"]] for r in addendum["remaining_original_models"]}
    credits = read(GALLERY / "attribution.json")["models"]
    if set(sections) != set(baseline) or set(sections) != set(credits) or set(sections) != set(pure):
        raise ValueError("Model inventories differ")
    for key, section in sections.items():
        for folder, digest in (("images", "image_sha256"), ("previews", "preview_sha256")):
            with (GALLERY / folder / f"{key}.webp").open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != section[digest]:
                    raise ValueError(f"Section asset changed for {key} in {folder}")
        result = pure[key].get("runs", {}).get("adaptive") if key not in missing else None
        if (result is not None) != (section["section_counts"]["pure"] is not None):
            raise ValueError(f"Pure mesh inventory differs for {key}")
        yield key, section, baseline[key], result, missing.get(key), credits[key]


def model_page(key, section, base, pure, missing, credit, recovered):
    counts = section["section_counts"]
    group = GROUPS[credit["category"]]
    view = "전체 단면과 국부 확대" if section["view"] == "whole" else "동일 위치의 내부 확대"
    page = [f"# {key} · {credit['cad_source_name']}", "", f"[63종 목록](../README.md) · {group} · {view}", "",
            f"![{key}의 실제 체적 요소 단면](../images/{key}.webp)", "", "## 그림에 표시한 메시", "",
            "각 열은 같은 평면에서 교차한 체적 요소의 수입니다. 산업 모델 일부는 그림에 확대 영역만 표시합니다.", "",
            "| 범위 | 공식 Tet4 | 적응 순수 Hex8 | CAD 혼합 재실행 |", "|---|---:|---:|---:|"]
    for label, data in (("절단면 전체", counts), ("그림에 보이는 영역", section["displayed_counts"])):
        page.append("| " + " | ".join([label] + [count(data.get(s)) for s in ("reference", "pure", "hybrid")]) + " |")
    page.extend(["", "회청색은 Tet4, 녹색은 Hex8, 황색은 Pyramid5입니다. 순수 Hex에서 SJ가 0.1 미만인 셀은 분홍색입니다.",
                 "", "## 전체 3차원 메시 측정", ""])
    if base["status"] == "mixed":
        cells = base["elements"]
        page += ["| 기준 실행 방법 | Hex8 | Pyramid5 | Tet4 | Hex 체적률 | 최소 SJ | CAD 체적 오차 | 계산 시간 |",
                 "|---|---:|---:|---:|---:|---:|---:|---:|",
                 f"| {METHODS[base['selected']]} | {cells['hex8']:,} | {cells.get('pyramid5', 0):,} | {cells.get('tet4', 0):,} | "
                 f"{base['hex_fraction']:.2%} | {base['scaled_jacobian_min']:.4f} | {base['cad_volume_error']:.3%} | {base['seconds']:.1f}초 |",
                 "", "표는 63종 기준 실행 결과입니다. 그림에는 공개 CAD로 다시 생성해 저장한 혼합 메시를 사용했습니다."]
    else:
        page.append(f"기준 실행에서 품질·형상 조건을 통과한 혼합 메시가 없었습니다. 소요 시간은 {base['seconds']:.1f}초였습니다.")
        page += ["", "기준 실행에서 후보별로 기록한 사유입니다.", ""]
        for attempt in base.get("attempts", ()):
            reason = attempt.get("reason", attempt["status"]).replace("\n", " ")
            page.append(f"- **{METHODS.get(attempt['method'], attempt['method'])}** {reason}")
    if pure:
        page += ["", f"공식 Tet4 {pure['source_tetrahedra']:,}개를 적응 순수 Hex8 {pure['hex8']:,}개로 변환했습니다. "
                 f"전체 최소 SJ는 {pure['minimum_scaled_jacobian']:.5f}이며, 하한 0.1 미만은 {pure['below_limit']:,}개였습니다."]
    else:
        page += ["", f"적응 순수 Hex8의 전체 독립 검산 결과는 미확보입니다. {missing}"]
    if key in recovered:
        page += ["", "후속 메셔에서는 이 형상의 완성 혼합 메시를 생성했습니다. "
                 "[새 실제 단면과 CAD 검산](../../cavity-repair/README.md#새로-통과한-산업-형상)에서 확인할 수 있습니다."]
    page += ["", f"CAD 제공자는 {credit['cad_credit']}입니다. 데이터셋이 기재한 CAD 이용 조건은 {credit['license_as_declared']}입니다. "
             f"[원 CAD 출처](<{credit['cad_source_url']}>) · [공식 모델 시트](<{credit['official_catalog_url']}>) · "
             "[모델별 출처와 이용 조건](../attribution.json)", ""]
    return "\n".join(page)


def build():
    with (EVIDENCE / "cavity-repair/models.csv").open(encoding="utf-8", newline="") as stream:
        recovered = {r["model"] for r in csv.DictReader(stream)
                     if r["control_status"] != "mixed" and r["changed_status"] == "mixed"}
    rows = list(load_records())
    totals = Counter(k for _, s, *_ in rows for k, n in s["section_counts"].items() if n is not None)
    whole = sum(s["view"] == "whole" for _, s, *_ in rows)
    good = sum(p is not None and p["below_limit"] == 0 for _, _, _, p, *_ in rows)
    pages = {}
    index = ["# HexMe 63종 실제 메시 단면", "",
             f"원본 Tet4 단면 {totals['reference']}종, 적응 순수 Hex8 단면 {totals['pure']}종, 원 CAD에서 다시 생성한 혼합 메시 단면 {totals['hybrid']}종을 볼 수 있습니다. "
             f"{whole}종에는 전체 단면을, 나머지 {len(rows)-whole}종에는 국부 확대와 원저자의 전체 형상 링크를 실었습니다.", "",
             "모델 이름을 누르면 큰 그림, 같은 절단면의 요소 수, 전체 모델의 생성 시간과 품질을 볼 수 있습니다. "
             f"기준 실행에서 혼합 메시가 생성된 형상은 {sum(b['status']=='mixed' for _, _, b, *_ in rows)}종입니다. "
             f"순수 Hex 변환을 검산한 {totals['pure']}종 중 모든 요소의 SJ가 0.1 이상인 형상은 {good}종입니다.", "",
             "후속 실행에서 새로 생성한 산업형 혼합 단면은 [M8·S6·S26 실제 메시](../cavity-repair/README.md#새로-통과한-산업-형상), "
             "각 모델의 최신 수치는 [63종 수정 전후 비교](../cavity-repair/models.md)에 있습니다.", "",
             "[산업 CAD](#산업-cad) · [난형 CAD](#난형-cad) · [합성 CAD](#합성-cad) · [알고리즘과 검증 조건](../../../adaptive-hex-meshing.md) · "
             "[후속 개발과 재현 명령](../../../hex-meshing-next-session.md)", ""]
    for category, label in GROUPS.items():
        index.extend([f"## {label}", "", f"![{label} 전체의 메시 단면](overview-{category}.webp)", "",
                      "| 모델별 상세 그림 | 혼합 메시 · 기준 실행 Hex 체적률 | 순수 Hex8 · SJ 0.1 미만 요소 |", "|---|---:|---:|"])
        for key, section, base, pure, missing, credit in rows:
            if credit["category"] != category:
                continue
            mixed = f"{base['hex_fraction']:.2%}" if base["status"] == "mixed" else "미채택"
            quality = f"{pure['below_limit']:,} / {pure['hex8']:,}" if pure else "미검산"
            path = f"models/{key}.md"
            index.append(f"| [{key}]({path}) | {mixed} | {quality} |")
            pages[path] = model_page(key, section, base, pure, missing, credit, recovered)
        index.append("")
    index += ["혼합 메시의 기본 조건은 모델당 120초, 최소 SJ 0.025, Tet4 최소 SICN 0.08, CAD 대비 체적 오차 3% 이내입니다. "
              "Hex 체적률은 전체 요소가 차지하는 체적 중 Hex8의 비율입니다. 그림에 집계한 단면 요소 수와 전체 모델 요소 수는 집계 범위가 다릅니다.", "",
              "[원작자와 모델별 출처](attribution.json) · [절단면의 위치·요소 종류](sections.json) · [기준 실행 원자료](../adaptive-portfolio/hexme63-default.json)", ""]
    pages["README.md"] = "\n".join(index)
    return pages


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Check the published pages without writing")
    args = parser.parse_args()
    for name, content in build().items():
        path = GALLERY / name
        if args.check:
            if not path.is_file() or path.read_text(encoding="utf-8") != content:
                raise SystemExit(f"Missing or outdated gallery page: {name}")
        else:
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_text(content, encoding="utf-8")
