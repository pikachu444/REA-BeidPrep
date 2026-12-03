# 복잡 중립면 알고리즘 개선과 재개

## 12월 2일 최종 판정

이 연구를 마감했습니다. 82번 전체 면의 0.0001 mm 정밀 목표는 미달입니다. 가장 정밀한 후보는 1,402개 연결 패치였고, 저장 BREP 8,412점의 최대 양측 거리 차는 기존 검사 0.0007154 mm, 같은 표본·같은 형상에 최종 거리 보정 적용 시 **0.0005658 mm**였습니다. 0.001 mm 초과 0점, 0.0001 mm 초과 202점입니다. 면 꼭짓점에서의 대표 두께는 1.22 mm입니다.

원래 3D 모서리를 사용하는 CAD 커널의 거리도 별도 계산했습니다. 같은 1,402패치 후보의 고정 UV 격자 961점에서 최대 0.00136847 mm였습니다. 이 보조값과 표본 8,412개의 0.0005658 mm는 거리 표현과 표본 배치가 모두 다릅니다. 8,412점의 0.001 mm 미초과 판정은 원래 CAD 곡면 위의 경계 곡선을 사용한 조건에 해당합니다.

세 후보의 실제 재열기 최대 잔차는 기존 분할 0.0007154 mm(1,402패치), 경계 분할선 추가 0.0022540 mm(649패치), 빈 극점을 보정하고 처음부터 적합한 경우 0.0120295 mm(312패치)였습니다. 국소 비교는 동일한 12패치·72개 독립 점에서 0.00080008 → 0.00020168 mm였습니다. 실제 경계 468점의 거리 차이도 1e-7 mm 초과 257 → 5 → 0건으로 줄었습니다. 가장 마지막 보정은 기존 완성 형상의 재측정과 국소 시험에 사용했으며 새 형상을 처음부터 다시 생성하지 않았습니다.

[전체 결과와 시간·품질 수치](mesh-closure-20261202.md) · [기하학 실측](research/adaptive-medial-checkpoints/duct-dec02-full-results.json) · [원본 CAD·세 후보 BREP·독립 검증 원자료](https://chatgpt.com/library?file_id=libfile_fde3_f-4aa38c0884948191a65260a5e7eb1d54_a55d9dfdc8088191b0af2ce7a63d18f8&account_id=personal)

## main에서 복원한 결과 · 12월 3일

원본 STEP과 이전 계산점을 Python 3.10.22 / PythonOCC 7.7.2 / NumPy 1.26.4 / SciPy 1.11.4에서 재개했습니다. 1,402패치와 749정점, 원형 유지, 최대 보간 오차 0.00057072023 mm가 이전 실행과 같았습니다. 경계에 세 줄을 추가한 649패치 BREP도 다시 열었습니다. 3,894점 중 843점이 0.0001 mm를 초과했고 최대 0.0022539862 mm였습니다. 다음 분할을 재개하면 이전과 같은 좌표 (0.008293842744197862, 0.95183)에서 법선 근이 허용오차를 만족하지 못합니다. [재개 코드](../scripts/reconstruction/compare_adaptive_midmesh.py) · [저장 BREP 독립 측정](../scripts/reconstruction/verify_medial_patches.py) · [이전 결과 대조표](research/adaptive-medial-checkpoints/duct-dec02-full-results.json)

[덕트 재개 패키지](research/adaptive-medial-checkpoints/duct-face82-restart.zip)에 Framework의 원본 STEP, 기준 BREP, 세 후보의 실제 BREP·점·분할 상태·요청·결과와 최종 재측정을 넣었습니다. 좌표와 원시 체크포인트는 당시 파일과 동일합니다. 원본 CAD는 Framework Computer Inc.의 CC BY 4.0 자료이며 파생 결과와 출처를 압축 안에 명시했습니다. [고정한 CAD 원본](https://github.com/FrameworkComputer/Framework-Desktop/blob/75ee2c4395f34d5d98c56f81f4930fe44aed41d0/Case/framework_desktop_psu_duct.stp) · [제작사 라이선스](https://github.com/FrameworkComputer/Framework-Desktop/blob/75ee2c4395f34d5d98c56f81f4930fe44aed41d0/README.md#license)

아래 명령은 저장소 루트에서 실행합니다. `CAD_PYTHON`에는 위 버전의 PythonOCC 인터프리터 절대 경로를 지정합니다. 마지막 명령은 배포한 1,402패치 BREP를 독립 검사합니다. 세 후보 모두 같은 디렉터리에서 열 수 있습니다.

```sh
repo="$PWD"
run_dir="$(mktemp -d)"
unzip -q docs/research/adaptive-medial-checkpoints/duct-face82-restart.zip -d "$run_dir"
cd "$run_dir/duct-evidence"
export PYTHONPATH="$repo/src" OPENBLAS_NUM_THREADS=1
"$CAD_PYTHON" "$repo/scripts/reconstruction/compare_adaptive_midmesh.py" \
  --source previous/input/source.step --output resumed --face 82 --group-a 80,81,82 \
  --group-b 60,61,62,63,64,65,66,67,68,69,70,71,72,73 --cubic-patches --cached-distances \
  --cached-containment --parametric-boundaries --transition-face 68 --feature-seeds \
  --divisions 4 --rounds 3 --audit-grid 31 --timeout 700 \
  --resume-points original-complete --resume-mesh original-complete
"$CAD_PYTHON" "$repo/scripts/reconstruction/verify_medial_patches.py" original-complete
```

제품의 면 그룹 계산점 캐시(schema 3·4·5)는 구간 탐색 보정 이전의 **이미 성공한 점**을 재사용합니다. 원본 CAD·지지면·허용오차·거리 알고리즘·런타임 등 나머지 필드가 같고, 기록된 이전 구현에서 해당 후속 구현으로 넘어갈 때만 허용합니다. 연구용 분할 상태의 지문과 거절 규칙은 별도로 유지합니다.

## 이전 작업 기록

2026-12-02 00:03 KST 중간 저장. 이 브랜치는 실패 원인 조사에 머무르지 않고 원래 CAD에 적용할 계산 코드를 개발하는 작업이다. **전체 덕트 완료나 제품 기본 알고리즘 교체를 선언한 상태는 아니다.**

## 현재 변경

| 문제 | 구현한 변경 | 실제 확인 |
|---|---|---|
| CAD 거리 계산을 매번 구성하는 비용 | 원래 trimmed face의 surface/edge projector 재사용, 경계 허용오차 띠와 빈 projection은 일반 BRep 거리로 fallback | 원래 덕트 두 면 그룹 각각 931점에서 최대 거리 차이 2.26e-14 / 1.13e-14 mm. 합산 5.94초 → 2.11초. 추가 임의 변위 800점씩과 관통공 평면 200점도 일치 |
| 조밀한 곡면 검사에서 반복되는 내부 판정 | 전체 원형 face까지 거리로 제한한 내부 구를 재사용하는 선택 옵션 `--cached-containment` | 실제 5,160점에서 판정 불일치 0, 32.33초 → 17.39초. 희박한 688점은 3.55초 → 4.95초로 느려 기본값은 끔. 0.2 mm 벽·관통공 800점의 독립 식과도 일치 |
| 실제 내부 점의 잘못된 OUT 판정 | 모서리/접선 교차를 제외한 두 독립 CAD ray의 홀짝 교차와 방향 교대를 확인 | 기존 실패점의 중립점 오차 1.18e-8 mm. 관통공 있는 상자에서 독립 해석식과 400점 일치 |
| 하나의 매끈한 spline이 최근접 면 전환을 가로지름 | 10점 cubic 삼각 패치, 공유 경계의 4점을 보간해 전체 곡선 C0 연결, 오차 기반 국부 분할 | 곡면 제어 사례의 native BREP 8면·공유모서리 연결 성분 1·유효성 확인. 실제 덕트의 344패치 중간 BREP 저장·재열기는 유효하나 정확도 미달 |
| 주요 최근접 면 전환 | 원래 거리로 전환 곡선 s(t)를 추적하고 chart q=0.5로 정렬 | 실제 덕트 face68 전환을 사용. 원래 face82의 전체 chart를 유지 |
| 좁은 모서리→면 내부 전환 띠와 pcurve 연결점 | 실제 native support 종류로 경계층을 탐지해 초기 분할에 반영. 원래 pcurve chain break도 초기 t축에 포함 | 새 표본의 root crossing을 수정. 경계층 포함 전체 면 재계산 진행 중 |

`AdaptiveMidmesh`는 공유 edge 분할을 관리한다. `CubicMedialPatches`는 CAD 곡면 보간과 Bezier/BREP 생성을 담당한다. `NativeMedialOracle`은 원형 거리·normal root·포함 판정을 연결한다. 선형 midmesh와 cubic CAD patch를 구분하며, `patch-corners-display-only.msh`를 해석 메시로 사용하지 않는다.

## 현재 실행과 해결한 중단

- 원래 chart **s=0.01112377602275459, t=0.0003662109375**에서 일반 native 거리와 캐시 거리 모두 +3.04703e-5 mm의 영점 초과를 냈다. 마지막 음수/양수 구간 안의 이분법을 추가해 **native 재측정 잔차 2.20262e-9 mm**로 해결했다. 허용오차 1e-7 mm와 첫 solid interval 조건은 유지한다.
- 이분법은 구간폭만으로 성공시키지 않는다. 거리 함수의 불연속 때문에 잔차가 줄지 않는 경우 거부한다. 정확한 거리의 2-Lipschitz 성질과, 수치 허용오차 때문에 crossing을 회복하는 분기를 구분한다. 후자는 일반적인 다중 근에서 첫 근의 수학적 보장을 주장하지 않는다. 실제 실패 구간의 독립 101표본에서는 비감소와 단일 부호 전환을 확인했다. [원시 기록](research/adaptive-medial-checkpoints/root-bracket-audit.json)에 위치·거리차를 보존했다.
- `midmesh-duct-cubic-06`은 수정한 root와 실제 native EDGE→FACE 경계층, 원래 pcurve 연결점을 모두 사용해 face82 전체 chart를 계산 중이다. 아직 최종 합격은 아니다. 이전 `-03`은 861패치·179미달·최대 복합 오차 0.0034386 mm까지 보존하고 종료했다.
- 복합 오차는 중립면 거리차와 실제 경계 곡선의 위치 오차를 함께 제한한 값이다. 필드명을 `maximum_interpolation_error`로 고쳤다. 거리차 하나를 의미하지 않는다.
- 점 캐시는 60초마다 새 파일을 완성한 뒤 교체한다. 부분적으로 쓰인 파일로 마지막 정상 캐시를 덮어쓰지 않는다. 원래 알고리즘과 일치했던 유한 성공점 15,902개만 호환성 근거를 남겨 재사용했다.

## 검증과 출력

관련 순수 수치 검사 11개와 별도 실제 PythonOCC 검사 5개를 실행했다. 이것을 실제품 전체 성공 수로 세지 않는다.

완성 후보가 나오면 다음을 실행한다. 최종 판정에서는 선택한 내부 판정 캐시도 해제한다. `result.json`만으로 끝내지 않고 **`saved-brep-verification.json`의 실제 BREP 연결·면 수·방향·거리**도 확인한다.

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

이 작업은 다른 세션의 `codex/midsurface-continuation-20261201`을 수정하지 않는 독립 브랜치 `codex/adaptive-medial-mesh-20261201`에 있다. 기존 추출기의 기본 선택을 바꾸지 않았다. 최종 실제 BREP 검증, 두께와 제품 채택 경로 연결 전에는 전체 자동 중립면 완료로 병합하지 않는다. 사용자 지시에 따라 이 중간 코드·상태를 원격에 보존하고 작업을 계속한다.

## 계산 복구 파일

원형·비교 기준·완료 점·재개 명령은 [REA_adaptive_medial_checkpoint.zip](https://chatgpt.com/library?file_id=libfile_fde3_f-0568565217008191bb7fdca8f6366e36_a55d9dfdc8088191b0af2ce7a63d18f8&account_id=personal)에 보존했다. 이 중간 보존 시점에는 최종 기준을 통과한 전체 면 BREP가 아직 없었다. 후속 결과는 위 현재 실행 기록과 비교한다.

## native 거리 불연속의 추가 원인과 수정

`-06`은 round4의 1,869패치에서 최대0.00138354 mm였으며, 다른 root `(s=.4541776998414355,t=.9372074920815665)`의 불연속 때문에 종료했다. 계산된 원형 점은 보존됐다. 이를 단순 분할로 계속 반복하지 않고 두 원인을 분리했다.

1. 원형 3D edge와 원형 surface의 pcurve가 수입 CAD 허용오차만큼 다를 수 있다. 기존 경계/내부 후보를 섞으면 첫 문제구간에서 거리차가 약0.00155 mm 뛰었다. 원형 surface 위의 pcurve로 경계 후보를 구하는 `ParametricFaceDistance`는 같은 구간의 영점을2.92e-10 mm 잔차로 계산했다. 균등한 depth 61표본의 최대 거리차 증가도 2-Lipschitz 규모인6.67e-5 mm로 줄었다. 원형은 변경하지 않았다. 원래 kernel의 별도3D edge 거리와 이 표현을 같은 지표로 가장하지 않는다.
2. 두 번째 좌표에서는 1e-14 mm 수준으로 다른 질의점에서 `GeomAPI_ProjectPointOnSurf` Grad 탐색이 최소거리 극값을 4개 중1개 누락했다. 같은 face60의 반환 거리가0.864055↔0.864233 mm로 바뀌었다. Grad+Tree 후보를 합쳐 수정했으며 아래 독립 UV 계산과 비교했다.

[OCCT BRepAdaptor_Curve](https://dev.opencascade.org/doc/refman/html/class_b_rep_adaptor___curve.html)의 edge+face 구성은 그 face상의 pcurve를 사용한다. `Extrema_ExtPC`로 해당 원래 경계곡선의 거리 극값과 양 끝점을 함께 검사한다. 이 수정은 아직 전체 자동 추출의 통과 결과가 아니다.

### 거리 수정 후 재개

두 번째 실패좌표도 Grad+Tree 후보를 합쳐 잔차8.67e-8 mm로 회복했다. 해당 face60의 최단거리는 독립적인65×65 UV격자 탐색과16개 L-BFGS-B 시작점으로 확인했으며 새 거리와차이는1.77e-14 mm였다. 원래의Grad query에남은다른국소극값도버리지않는다.

`--parametric-boundaries`에서만 새 표현을 쓴다. 새 `-08` 실행은 이 옵션과 `--cached-containment`를 명시했고, 기존 완료점은 정의가 달라 재사용하지 않았다. 실제 저장 BREP에대한독립위치/법선/인접검사와독립표본을수행하며, 이검사가거리알고리즘자체의독립증명이라는주장은하지않는다. 원래native값은`legacy_native_probes`에별도로남긴다.

기본평면·구멍과구의극점/이음부회귀에서, 범위밖수직foot을가진직선은정확한clamped선분투영으로처리하고원의축상점은일정한거리라는해석식으로처리한다. 임의비선형곡선의실패를끝점으로조용히대체하지않는다. Grad/Tree가모두0후보면UV직사각형의다중시작유계최적화를추가하며, 이마저실패하면명시적으로거부한다.

## 최신 재개 상태

새 거리 모드의 `-08`에서 반환된 점을 보존하고, 실제 경계 전환 부근의 초기 분할을 사용하는 `-09`로 이어갔다. 첫 번째 분할 전에 143개 절점·240개 패치를 사용했다. 완료 판정은 후속 실제 저장 BREP 검사까지 포함한다.

백업 압축파일은 **revision1 / 저장 버전1**로 갱신했다. 새 거리 모드의 점·지문·실행 조건을 포함하며, 이전 native 자료도 유지했다. [수정 전후 비교 그림](https://chatgpt.com/library?file_id=libfile_fde3_f-bd4a9e3fd7d48191a7257f4487a12b16_a55d9dfdc8088191b0af2ce7a63d18f8&account_id=personal)은 저장소의 `render_distance_repairs.py`와 원시 JSON에서 재생성한다.


## 분할 단계까지 이어서 계산

`AdaptiveMeshCheckpoint`는 완성된 점 외에 현재 삼각 분할, cubic 계수, 오차 캐시와 전환선 표를 한 NPZ에 저장한다. 오차 측정 중 저장해도 완성된 항목만 재사용하고 나머지를 이어 계산한다. 소스/알고리즘/옵션/실행 환경 변경, 잘못된 배열과 NaN 오차는 거부한다. 원자적 파일 교체를 사용하며 계산 중 60초와 각 단계 종료 때 저장한다.

새 CLI는 원래 명령에 `--resume-points 이전결과폴더 --resume-mesh 이전결과폴더`를 추가하고 `--output 새결과폴더`로 재개한다. 코드가 바뀐 경우 호환 확인 없이 지문을 덮어쓰면 안 된다. 이번 schema 확장은 점 계산 자체를 바꾸지 않았고 전체 의존 모듈의 동일성을 확인한 [명시적 이행 기록](research/adaptive-medial-checkpoints/point-schema2-migration.json)을 남겼다.

곡면 수치 사례의 단계 중단/측정 중단 두 경우와 실제 CAD 시험편의 재개를 확인했다. CAD 시험편은 좌표·매개좌표·연결·두께·오차·곡면 계수 6배열 및 BREP 바이트가 연속 실행과 동일했다. 관련 순수 수치 검사 21개, native 검사 5개 통과. 이는 복구 동작의 검증이며 덕트 전체 메시 완료와 구별한다.

덕트 `-09`의 초기/4차 분할 최대 복합 오차는 0.0220100 / 0.000355572 mm였다. 5차에서는 1,979패치 중 232패치가 내부 분할 기준 7.5e-5 mm를 넘었고, 새 경계 구간의 최대 0.00141112 mm를 추가 확인하고 있다. 검증 기준을 완화하지 않았다.
# 12월 2일에 다시 측정한 구간

PSU 덕트 82번 면의 원래 차트 좌표 (0.008265913600420395, 0.9518330774004389)에서 법선 위의 등거리점을 구하지 못하는 문제를 재현했습니다. 원래 형상의 60번 면에 속한 비선형 경계에서 OCCT가 내부 극점을 0개 반환했습니다. 같은 경계 위의 점을 직접 최적화하면 커널이 선택한 끝점보다 가까운 점이 있습니다. 같은 면의 pcurve에서 미분 가능한 구간을 나누고 거리 제곱의 미분이 음에서 양으로 바뀌는 곳과 구간 끝을 비교하도록 보강했습니다. 직선·원·축퇴 경계는 원래 경로를 씁니다. `--parametric-boundaries --span-boundaries` 두 옵션으로 실행합니다.

이 좌표에서 양쪽 벽까지의 거리차는 **1.13×10⁻⁸ mm**였습니다. 다른 방법으로 원래 경계 위 거리를 최소화해 구한 중립점과 위치 차이는 **1.72×10⁻¹⁰ mm**였습니다. 표본 사이에 여러 극점이 있을 수 있으므로 이 관측 하나로 일반 오차 상한을 정할 수 없습니다. 새 거리 계산에서는 점을 새로 구합니다. 기존 방식의 재현과 분할선만 바꾼 실험에서는 기존 계산점 23,646개를 읽었습니다. [재현점 수치](research/adaptive-medial-checkpoints/span-boundary-repair-20261202.json) · [Open CASCADE 곡선의 연속 구간 API](https://dev.opencascade.org/doc/refman/html/class_b_rep_adaptor___curve.html)
