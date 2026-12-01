# 복잡 중립면 알고리즘 개선과 재개

2026-12-01 23:50 KST 중간 저장. 이 브랜치는 실패 원인 조사에 머무르지 않고 원래 CAD에 적용할 계산 코드를 개발하는 작업이다. **전체 덕트 완료나 제품 기본 알고리즘 교체를 선언한 상태는 아니다.**

## 현재 변경

| 문제 | 구현한 변경 | 실제 확인 |
|---|---|---|
| CAD 거리 계산을 매번 구성하는 비용 | 원래 trimmed face의 surface/edge projector 재사용, 경계 허용오차 띠와 빈 projection은 일반 BRep 거리로 fallback | 원래 덕트 두 면 그룹 각각 931점에서 최대 거리 차이 2.26e-14 / 1.13e-14 mm. 합산 5.94초 → 2.11초. 추가 임의 변위 800점씩과 관통공 평면 200점도 일치 |
| 실제 내부 점의 잘못된 OUT 판정 | 모서리/접선 교차를 제외한 두 독립 CAD ray의 홀짝 교차와 방향 교대를 확인 | 기존 실패점의 중립점 오차 1.18e-8 mm. 관통공 있는 상자에서 독립 해석식과 400점 일치 |
| 하나의 매끈한 spline이 최근접 면 전환을 가로지름 | 10점 cubic 삼각 패치, 공유 경계의 4점을 보간해 전체 곡선 C0 연결, 오차 기반 국부 분할 | 곡면 제어 사례의 native BREP 8면·공유모서리 연결 성분 1·유효성 확인. 실제 덕트의 344패치 중간 BREP 저장·재열기는 유효하나 정확도 미달 |
| 주요 최근접 면 전환 | 원래 거리로 전환 곡선 s(t)를 추적하고 chart q=0.5로 정렬 | 실제 덕트 face68 전환을 사용. 원래 face82의 전체 chart를 유지 |
| 좁은 모서리→면 내부 전환 띠와 pcurve 연결점 | 실제 native support 종류로 경계층을 탐지해 초기 분할에 반영. 원래 pcurve chain break도 초기 t축에 포함 | 구현 후 새로운 표본에서 아래 root crossing 문제를 발견. 아직 합격시키지 않음 |

`AdaptiveMidmesh`는 공유 edge 분할을 관리한다. `CubicMedialPatches`는 CAD 곡면 보간과 Bezier/BREP 생성을 담당한다. `NativeMedialOracle`은 원형 거리·normal root·포함 판정을 연결한다. 선형 midmesh와 cubic CAD patch를 구분하며, `patch-corners-display-only.msh`를 해석 메시로 사용하지 않는다.

## 지금 이어서 고칠 위치

- 명령 `compare_adaptive_midmesh.py --cubic-patches --transition-face 68 --feature-seeds`의 새 경계층 표본에서 `first_distance_root`가 `The medial search crossed its first distance root`를 발생시킨다.
- 원래 chart 좌표 **s=0.01112377602275459, t=0.0003662109375**. 거리 projector의 native tolerance 전환과 positive crossing 크기를 측정하고, 원래 첫 solid interval 안에서 bracketed root 보완을 검토한다. 오차 기준을 완화하거나 점/영역을 삭제하지 않는다.
- `--feature-seeds` 없는 실행은 face82 전체를 계속 세분화했다. 마지막 보존 중간 상태는 861패치, 179패치 미달, 최대 복합 오차 0.0034386 mm이다. 이 최대값은 거리차와 경계 곡선 오차를 함께 검사한 값이며 최종 성공이 아니다.
- 기존 첫 실패 보고의 원인은 source s≈0.008~0.016에서 CAD EDGE→FACE로 바뀌는 좁은 띠이다. face68 전환 정렬만으로 해결되지 않는다. `OriginalTrimGrid.left`에는 t=0.999609989442의 실제 pcurve 연결점도 있다.
- `worst-patches.json`에는 최대 오차 패치의 chart 좌표, 내부 거리차, 경계 chord 오차가 따로 남는다. 점 cache에는 수치적 점프가 관찰되지 않았다.

## 검증과 출력

관련 순수 수치 검사 8개와 별도 실제 PythonOCC 검사 3개를 실행했다. 이것을 실제품 전체 성공 수로 세지 않는다.

완성 후보가 나오면 다음을 실행한다. 최종 판정은 `result.json`만으로 끝내지 않고 **`saved-brep-verification.json`의 실제 BREP 연결·면 수·방향·거리**도 확인한다.

```bash
PYTHONPATH=src "$CAD_PYTHON" scripts/reconstruction/compare_adaptive_midmesh.py \
  --source /path/to/framework_desktop_psu_duct_original.step \
  --face 82 --group-a 80,81,82 \
  --group-b 60,61,62,63,64,65,66,67,68,69,70,71,72,73 \
  --cubic-patches --cached-distances --transition-face 68 --feature-seeds \
  --output /path/to/new-output --timeout 2400

PYTHONPATH=src "$CAD_PYTHON" scripts/reconstruction/verify_medial_patches.py /path/to/new-output
PYTHONPATH=src "$CAD_PYTHON" tests/reconstruction/cad/test_medial_native_queries.py -v
```

CAD runtime은 기존 제품의 PythonOCC 7.7.2 / Python 3.10 환경을 사용했다. NumPy·SciPy가 필요하다. 일반 Python 실행환경의 pytest는 CAD SDK를 대체하지 않는다. 원형 출처는 [기존 입력 명세](complex-meshing-inputs.json)의 Framework Desktop PSU duct이다.

## 문헌·기술문서에서 적용한 내용

- [Bloomenthal, Triangulation of Implicitly Defined Mid-Surfaces, IMR 2013](https://www.unchainedgeometry.com/JBloom/pdf/MidSurfaces.pdf): 원형으로의 최근접점과 암시적 중립면, 연결 경계의 별도 처리라는 접근을 참고했다. 논문의 tetrahedral contour follower 전체를 재현한 것은 아니다.
- [Wang 외, Towards Voronoi Diagrams of Surface Patches, 2024](https://arxiv.org/html/2411.06471v1): 원래 surface patch 사이의 거리 전환을 구분하는 관점을 참고했다. 이번 구현은 원래 CAD 거리를 직접 사용하며 논문의 4D hyperplane cutting 구현은 아니다.
- [Mitchell, 30 Years of Newest Vertex Bisection](https://math.nist.gov/~WMitchell/papers/wfmICNAAM15full.pdf): 국부 분할과 공유 edge 일치의 필요성을 검토했다. 현재는 공유 edge의 동시 분할이며 NVB의 품질 정리를 주장하지 않는다. CAD patch의 각도는 FE 메시 품질을 뜻하지 않는다.
- [OCCT GeomAPI_ProjectPointOnSurf](https://dev.opencascade.org/doc/refman/html/class_geom_a_p_i___project_point_on_surf.html): 여러 점에 대한 native projector 재사용. 실제 trim edge·hole 검사를 추가했다.
- [CGAL Side_of_triangle_mesh](https://doc.cgal.org/latest/Polygon_mesh_processing/classCGAL_1_1Side__of__triangle__mesh.html): 경계 교차가 생긴 ray를 버리고 다른 방향으로 재판정하는 원리를 참고했다. 이번 구현은 삼각화 대신 OCCT의 원래 CAD 교차를 쓴다.

## 통합 주의

이 작업은 다른 세션의 `codex/midsurface-continuation-20261201`을 수정하지 않는 독립 브랜치 `codex/adaptive-medial-mesh-20261201`에 있다. 기존 추출기의 기본 선택을 바꾸지 않았다. 알려진 root 실패 수정, 최종 실제 BREP 검증, 두께와 제품 채택 경로 연결 전에는 전체 자동 중립면 완료로 병합하지 않는다. 사용자 지시에 따라 이 중간 코드·상태를 원격에 보존하고 작업을 계속한다.
