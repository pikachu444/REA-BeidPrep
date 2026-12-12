# Duct 중립면의 최근접 벽 전환과 누락된 곡면 극값

2026-12-12, Linux ARM64, Python 3.12.16, PythonOCC 8.0.1.2, NumPy 2.5.5, SciPy 1.18.1, 단일 작업자. 이 환경에는 제품 비교용 PythonOCC 7.7.2 패키지가 없었다.

[Framework Computer의 공개 STEP](https://github.com/FrameworkComputer/Framework-Desktop/blob/75ee2c4395f34d5d98c56f81f4930fe44aed41d0/Case/framework_desktop_psu_duct.stp)을 다시 받아 저장소 카탈로그와 SHA-256을 대조했다. [기존 기록](../measurements/duct-closure-20261202.json)의 115면 중 face 82, 벽 그룹 80–82 및 60–73, 전환면 68을 유지했다. 기존 1,402개 패치에서 선택한 두 쌍의 UV 삼각형만 재사용하고, 중립점과 두께는 STEP에서 다시 풀었다. 아래 번호는 패치 배열의 0부터 시작하는 인덱스다.

## 분할과 거리 계산

- [Bloomenthal의 중립면 연구](https://www.unchainedgeometry.com/JBloom/pdf/MidSurfaces.pdf)에서 모서리 양끝의 최근접점 변화를 추적하는 원리를 참고했다. `--support-splits`는 오차가 큰 공유 모서리에서 양쪽 벽 그룹별로 끝점에 가장 가까운 면을 찾는다. 면이 바뀌면 부모 3차 곡선에서 두 면까지 거리 차의 영점을 찾고 다른 면이 그보다 가까운 경우를 제외한다. 이 위치는 분할 제안에만 쓴다. 원래 CAD 법선의 첫 중립점을 다시 풀고, 양쪽 패치가 같은 새 절점과 두께를 공유한다. 유효한 전환을 찾지 못하면 이등분한다.
- `--surface-guard`는 Grad와 Tree가 반환한 UV 극값 사이에서 더 가까운 표본을 발견하면 [OCCT의 Extrema_GenLocateExtPS](https://github.com/Open-Cascade-SAS/OCCT/blob/V7_7_2/src/Extrema/Extrema_GenLocateExtPS.hxx)로 국소 극값을 추가한다. 기존 내부·trim·pcurve 후보와 원형 안쪽 판정을 유지한다. 1120번 패치의 1111번과 공유한 모서리 중앙에서 기존 투영은 거리 0.8128918591300 mm인 면 73을 골랐다. 새 투영은 면 60의 0.8123666596861 mm를 찾아 9개 시작점의 별도 유계 최적화와 2e−14 mm 이내로 일치했다. 유한 표본은 모든 국소 최솟값을 보증하지 않는다.

## 국소 비교

적합 기준은 0.000075 mm, 저장 후 다시 읽은 BREP의 두 벽 거리 차 허용치는 0.0001 mm다. 독립 검사는 각 패치의 6점, 실제 공유 모서리와 인접 관계, 일관된 법선, BREP 유효성 및 저장 전후 위치를 확인한다. 표는 아래 추가 적합 표본을 도입하기 전의 실측이다.

| 패치 | 방법 | 최종 면 수 | 최대 적합 오차 mm | 독립 BREP 최대 mm | 초과 점 |
|---|---|---:|---:|---:|---:|
| 565, 586 | 분할 전 | 2 | 0.000570720 | 0.000565806 | 8/12 |
| 565, 586 | 이등분 1회 | 6 | 0.000241851 | 0.000236709 | 3/36 |
| 565, 586 | 전환 분할 1회 | 6 | 0.000001527 | 0.000002175 | 0/36 |
| 1120, 1111 | 기존 거리, 분할 전 | 2 | 0.000525016 | 0.000123555 | 1/12 |
| 1120, 1111 | 극값 보강, 분할 전 | 2 | 0.000111348 | 0.000123555 | 1/12 |
| 1120, 1111 | 극값 보강, 이등분 또는 전환 분할 1회 | 4 | 0.000287450 | 0.000310189 | 2/24 |

565·586의 분할 전 12개 UV 위치에 새 다항식을 다시 평가해도 전환 분할은 최대 0.000001354 mm로 0점 초과였다. 이등분은 최대 0.000137833 mm로 1점 초과였다. 1120·1111은 극값을 복구한 후 두 분할법 모두 같은 모서리를 이등분했다. 고정한 12점에서는 1점 초과가 남았고, 자식 패치의 독립 위치에서는 더 큰 오차가 발견됐다. 이 구역의 한 차례 분할 결과는 채택할 수 없다.

1111번 부모의 기존 적합 표본이 독립 검사에서 드러난 문제를 놓쳤다. 이에 전환 분할 모드에서만 모서리와 기존 1/7 내부 열 사이의 무게중심 좌표 0.1에 각 5점씩 추가했다. 같은 다항식을 다시 검사하니 1111번은 최대 0.000114345 mm로 분할 대상으로 바뀌었다. 565·586의 전환 분할 자식 6개는 90개 추가 표본의 최대가 0.000002046 mm라 모두 통과했다. 보강 후 1120·1111의 새 자식 형상은 추가 검증해야 한다.

전체 face 82의 8,412점 중 기존 202점 초과 기록은 그대로 남는다. 이 시험으로 전체 면, 전체 부품의 벽 자동 선택, 두께 분포의 실측 정확도나 FE 셸 품질을 판정할 수 없다.

## 재현

저장소 루트에서 CAD 환경으로 실행한다. 기존 압축 파일의 STEP은 재다운로드한 원본과 해시가 같다. 작업 폴더는 새로 만들며 각 방법의 이력·계수·두께·BREP·독립 검사와 부모 UV 위치를 고정한 오차를 저장한다.

```bash
export PYTHONPATH="$PWD/src" OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
work=$(mktemp -d)
python -m zipfile -e docs/research/adaptive-medial-checkpoints/duct-face82-restart.zip "$work"
base="$work/duct-evidence"
args=(--source "$base/previous/input/source.step" --archive "$base/original-complete")
python scripts/reconstruction/compare_support_splits.py "${args[@]}" --patches 565 586 --surface-guard --output "$work/pair-a"
python scripts/reconstruction/compare_support_splits.py "${args[@]}" --patches 1120 1111 --parent-only --output "$work/pair-b-base"
python scripts/reconstruction/compare_support_splits.py "${args[@]}" --patches 1120 1111 --surface-guard --output "$work/pair-b"
```

전체 차트의 `compare_adaptive_midmesh.py`에는 `--cubic-patches --parametric-boundaries --span-boundaries --surface-guard --support-splits`를 함께 줄 수 있다. 거리 방식 변경은 점 캐시를, 분할 방식 변경은 메시 캐시를 무효화한다. 같은 환경·설정으로 `--resume-points`와 `--resume-mesh`를 사용한다.

관련 회귀 36개가 통과했다. 4×6×1 직육면체의 4번과 5번 면을 사용한 전체 차트 CLI에서 처음 실행과 재개 실행의 BREP 바이트가 일치했고, 재개 BREP의 독립 12점이 모두 통과했다. 이 검사는 Duct 전체 차트 재개의 실측과 구별한다.
