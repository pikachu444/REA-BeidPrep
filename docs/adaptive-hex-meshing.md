# 적응형 순수 Hex와 혼합 Hex

새 CAD의 혼합 메시에서는 형상을 읽어 Cartesian 내부 격자의 방향·위치·피치를 정하고, Gmsh 방향장·사면체 재조합 방식도 같은 품질 조건에서 평가한다. 검사를 통과한 후보 중 전체 메시 체적에서 실제 Hex8이 차지하는 비율이 큰 것을 고른다. 기존의 CAD 경계 삼각망이나 부품 사이 공유면을 유지해야 하는 경우에는 해당 경계를 고정하는 전용 코어 생성기를 사용한다. 순수 Hex가 필요하면 Tet4를 Hex8로 분할하고 CAD 표면과 부품 접합면을 고정한 채 내부 저품질 요소를 개선한다.

**산업 CAD 추가 검증.** CAD의 혼합 Hex 생성이 같은 원 입력·같은 120초에서 51/63에서 54/63으로 늘었다. M8·S6은 박판 재시도의 Hex 비율이 낮고 표면 편차가 커질 수 있다. S26은 경계가 고정된 내부 Tet를 개선해 Hex 체적률 22.92%를 얻었다. [형상별 수치와 외부 10종](mesher-evidence/2026-12-02/cavity-repair/README.md)

## 63종 모델별 실제 단면

**[63종 전체 갤러리](mesher-evidence/2026-12-02/hexme-gallery/README.md)**에서 형상 하나를 누르면 외형, 같은 위치에서 자른 공식 Tet·적응 순수 Hex·CAD 혼합 Hex, 모델별 기준 실행과 그림에 사용한 재실행 수치가 열린다. [합성 17종 개관](mesher-evidence/2026-12-02/hexme-gallery/overview-simple.webp) · [난형 15종 개관](mesher-evidence/2026-12-02/hexme-gallery/overview-nasty.webp) · [산업 31종 개관](mesher-evidence/2026-12-02/hexme-gallery/overview-industrial.webp)

[![산업형 31개의 실제 체적 요소 단면 미리보기](mesher-evidence/2026-12-02/hexme-gallery/overview-industrial.webp)](mesher-evidence/2026-12-02/hexme-gallery/README.md)

아래 세 그림은 이전 실험에서 별도로 보존한 혼합 메시 단면이다.

![교량, limit cycle, 자동차 부품의 실제 혼합 체적 메시 단면](mesher-evidence/2026-12-02/adaptive-portfolio/sections.png)

청록은 Hex8, 황색은 Pyramid5, 회색은 Tet4다. 그림은 사전 지정한 독립 검증용 세 형상의 실제 요소를 절단했다. 그림 위 숫자의 분모는 3차원 전체 요소 체적이다. PCA로 잡은 단면 한 장의 면적비와 다를 수 있다.

## HexMe 전체 63 CAD

저자 배포본의 합성 17개, 난형 15개, 산업형 31개를 전부 사용했다. 20개는 저자의 OpenCASCADE `.geo` 구성식을 실행해 정확한 BREP로 내보냈고, 나머지 43개는 원 STEP/BREP를 읽었다. 각 모델의 bounding-box 대각선 길이 D로 코어 피치 D/12, 경계 목표 길이 D/20를 정했다. 이름별 옵션은 없다. Hex8·Pyramid5·Tet4의 최소 scaled Jacobian 하한은 0.025, Tet4의 SICN 하한은 0.08, CAD 대비 체적 오차 상한은 3%였다. 모든 요소·외피의 소유와 연결을 검사하고 MSH 4.1을 다시 열었다. 순수 Tet 대체는 꺼 두었다. 표의 통과는 이 설정에서 유효한 혼합 메시를 저장했다는 뜻이다.

제품 코드를 고정하고 CPU 작업자 4개로 전체 63종을 실행했다. CAD 하나에 두 방식이 공유하는 기본 시간은 120초다. 다음은 이 한 번의 실행에서 선택된 결과다.

| HexMe 분류 | 조건 충족 / 전체 | Cartesian 선택 | 방향장·재조합 선택 | 통과 모델의 Hex 체적률 중앙값 |
|---|---:|---:|---:|---:|
| 합성 | 17 / 17 | 9 | 8 | 42.05% |
| 난형 | 15 / 15 | 6 | 9 | 40.13% |
| 산업 | 19 / 31 | 5 | 14 | 24.39% |
| 전체 | 51 / 63 | 20 | 31 | 35.22% |

통과한 51개에서 Hex 체적률 범위는 6.85%~66.63%였다. 전체 형상 대비 체적 오차의 최댓값은 2.17%, 모든 통과 모델 중 최저 scaled Jacobian은 0.02501이었다. 통과 모델의 총 실행 시간 중앙값은 12.4초였다. 실행 시간에는 두 후보의 검사가 포함되며, 같은 호스트에서 네 모델을 병렬 처리한 측정이다. [모델별 비교표](mesher-evidence/2026-12-02/adaptive-portfolio/models.csv) · [각 후보의 결과·설정·실행 코드 식별값](mesher-evidence/2026-12-02/adaptive-portfolio/hexme63-default.json)

먼저 방법당 별도 실험을 실행했다. 고정한 적응 Cartesian만 최대 45초 허용한 조건에서는 48/63개가 통과했다. 두 방법을 함께 최대 65초 허용한 첫 실행은 합성 17/17, 난형 15/15, 산업형 19/31로 총 51/63개였다. 둘의 시간 예산이 달라, 같은 시간에서의 속도 향상으로 해석할 수 없다. [65초 실행과 Cartesian 단독 실행의 전체 모델별 값](mesher-evidence/2026-12-02/adaptive-portfolio/hexme63-65s.json)

개발에 사용하지 않은 limit cycle은 Cartesian 단독으로 Hex 체적률이 1.65%였다. 동일 설정의 독립 반복에서는 HXT가 33.40~45.38%를 얻어 매번 선택됐다. 한 번의 공통 조건 비교에서 아치형 교량은 Cartesian 44.38%와 HXT 33.85%, MAMBO M1은 Cartesian 35.95%와 HXT 15.72%로 두 모델 모두 Cartesian을 채택했다. Gmsh의 점 삽입과 동률 후보 선택 순서에 따라, 같은 CAD와 seed에서도 HXT 연결과 비율은 달라질 수 있다. [독립 검산과 반복값](mesher-evidence/2026-12-02/independent-hexme/README.md)

## 순수 Hex와 저품질 요소

기존의 양의 체적 Tet4에서 정합하는 Hex8 네 개를 만든다. 이미 하한을 충족한 경우 원래 좌표를 유지한다. 개선이 필요한 곳은 내부 모절점, 셀 분할점과 CAD에 속하지 않는 공유점을 이동한다. 영향을 받은 셀마다 삼선형 Jacobian의 Bernstein 계수로 양수성을 확인하고 품질 기준을 만족한 이동만 채택한다. 원 CAD에 붙어 있는 경계는 입력 Tet 표면의 이산 경계다. 곡면 투영을 통해 원래 Tet의 기하 오차까지 복원하는 기능은 별도다.

| 입력 | 순수 Hex8 수 | scaled Jacobian 0.1 미만 전 → 후 | 최솟값 전 → 후 | 시간 전 → 후 |
|---|---:|---:|---:|---:|
| 둥근 L 브래킷 | 62,776 | 4 → 0 | 0.08574 → 0.10055 | 2.01 → 2.03초 |
| V6 엔진 블록 | 661,424 | 3,748 → 43 | 0.01523 → 0.01523 | 17.03 → 23.15초 |
| HexMe MAMBO S1 | 621,064 | 36 → 27 | 0.00769 → 0.00769 | 14.10 → 16.64초 |
| HexMe MAMBO M1, 독립 입력 | 298,700 | 5 → 0 | 0.08326 → 0.10007 | [독립 측정](mesher-evidence/2026-12-02/independent-hexme/measurements.json) |

브래킷은 62,776개를 프로젝트에 편입하고 저장한 뒤 다시 열었다. V6의 하한 미달은 98.85% 줄었고 최고 메모리 사용량은 362.5 → 426.9 MiB였다. 5백분위는 0.24011 → 0.23653이었다. V6의 잔여 43개 중 최소 12개, S1의 잔여 27개 중 최소 13개는 고정된 두 경계 모서리의 끼인각 자체가 scaled Jacobian의 상한을 0.1 아래로 제한한다. 이 셀을 추가 개선하려면 경계 메시의 분할과 연결을 바꿔야 한다. [품질 분포·실행 시간·재현 명령](mesher-evidence/2026-12-02/adaptive-thex/README.md)

공식 균일 Tet 63종을 모두 확보했다. 17:40 KST에 50종의 전수검산을 마감했고, 이미 실행 중이던 5종이 17:45:46에 끝났다. 최종 55종의 기본형과 적응형은 각각 19,105,580개 Hex였다. 같은 연결과 이산 경계를 대조한 결과, 모든 Hex의 scaled Jacobian이 0.1 이상인 모델은 21 → 40개, 미달 요소는 5,775 → 3,780개로 바뀌었다. 원래 63종 중 별도의 검산이 남은 8종은 입력 크기 예산 4개, 실제 제품 메모리 검사 3개, 변환 체적 정밀도 검사 1개다. 최신 Gmsh로 같은 번호의 CAD 지지면에 다시 투영하면 일부 원본에서 위치가 달랐다. 위 숫자는 저자 Tet의 이산 경계와 요소 품질에 대한 비교다. [17:40 원래 집계·형상군별 결과](mesher-evidence/2026-12-02/independent-hexme/THEx-catalog.md) · [추가 5종 원자료와 최종 55종 집계](mesher-evidence/2026-12-02/independent-hexme/thex-catalog-addendum.json)

## 구현과 근거

| 적용한 방법 | 실제 제품 동작 | 근거와 측정 |
|---|---|---|
| 적응 Cartesian 코어 | 원본 표면 삼각형의 면적 가중 법선·공분산과 체적/표면적을 이용해 좌표계, 후보 피치와 시작점을 바꾼다. 얇은 코어의 바깥 공동에는 Delaunay와 HXT 채움 순서를 바꾼다. | 회전 전후 동일 피치에서 두께 0.6 mm 판의 Hex8이 모두 756개, 체적률 40.79%. 동일 코어의 채움 순서를 바꿔 12.61 → 2.02초, 회전판은 12.39 → 2.27초. [알고리즘·원자료](research/adaptive-hex/hybrid-core.md) |
| 방향장·Hex 재조합 | Gmsh 4.15.2의 실제 기본 분기인 여섯 방향 FIFO·RTree 점 삽입과 Pellerin 등의 HXTCombine을 사용한다. 비표준 전이 셀의 실제 대각선을 따라 원래 Hex를 표준 Hex8·Pyramid5·Tet4로 분할하고, 원 CAD 면과 표준 셀의 모든 공유면을 대조한다. | Gmsh 분기, 원저자 논문, 독립 6개 CAD, 열기·채택 프로필. 두 산업 모델에서는 방향장이 새 점을 넣지 않고 기존 Tet 재조합만으로 Hex를 생성했다. [알고리즘과 실제 호출](research/adaptive-hex/field-hxt.md) |
| 같은 솔리드의 벽 두께 기반 크기장 | 면 안의 점에서 재료 내부로 보낸 광선의 최초 반대 경계까지 거리로 국소 목표 크기를 정한다. 균일한 넓은 벽에는 중간 깊이에 크기 제한을 분포시키고 주변 크기는 Netgen grading을 따른다. 국소 등방 분할 비용의 추산이 120,000 Tet를 넘으면 입력 전체의 국소 크기 하한을 높인다. | 0.1 mm 공극으로 분리된 두 1 mm 판에서 벽 1 mm를 측정했다. 기본 h = 3 mm인 10×6×1 mm 판에 2층 목표를 주면 Tet 80 → 1,211개로 늘고 두께 15~85% 깊이의 절점이 0 → 54개가 됐다. 거리·층수는 크기장 목표이며 실제 체적 요소를 검사한다. [단위·회전·공극·단차 검산](mesher-evidence/2026-12-02/independent-hexme/README.md) |

추가로 뒤틀린 전이 셀의 내부 꼭짓점에서 모든 셀의 최소 품질을 동시에 최대화했다. 산업 M8의 문제 셀 16개 중 10개가 개선됐지만 CAD 30종 31회에서 이 방법으로 새로 승인된 완성 메시는 0개였다. M8과 S26의 네 메시 크기 모두에서 전이 이전 원생 Tet의 최소 SICN이 이미 0.08 미만이었다. 이 실험은 별도로 보관했다. [원인·실행 결과와 연구 코드](mesher-evidence/2026-12-02/field-star-apex/README.md)

## 해석 성능과 사용 방법

방향장 방식으로 생성한 6개 저장 메시를 그대로 사용해 스칼라 Poisson 문제를 풀었다. 아핀 해의 상대 L² 오차는 최대 3.70×10⁻¹⁴였고 이차 제조해는 2.34~4.14%였다. 후자는 실제 공간 이산화 오차다. 각 형상의 자유도는 844~1,360이었다. 구조응력·접촉·충격에서의 해 정확도나 상용 제품 대비 등급은 이 실험에서 측정하지 않았다. 기본 OpenCourant 및 CalculiX 2.21의 현재 제품 내보내기 프로필은 Pyramid5를 제한한다. 실험적 OpenCourant 프로필의 조건과 순수 Hex 경로를 확인할 수 있다. [요소 적분·오차 원값](mesher-evidence/2026-12-02/field-hxt-poisson.json) · [솔버별 적용 범위](pyramid-native-solver-findings.md)

- **새 CAD에서 혼합 Hex**는 Qt 메시 생성 창의 Hybrid Hex 코어에서 자동 설정을 켜고 단일 솔리드 또는 자동 위상을 고른다. 생성 결과와 저장 후보에 선택 방법과 시도별 Hex 체적률이 기록된다. 명시적인 코어 안전 거리를 주면 그 거리를 검사하는 Cartesian 방식을 사용한다. 저장된 Netgen 경계와 조립품은 면 소유권과 공유 경계를 지키는 전용 경로를 사용한다.
- **기존 Tet에서 순수 Hex**는 Tet4 → Hex8 변환 창의 내부 품질 최적화를 켠다. Python에서는 `convert_tet4_archive(..., adaptive_quality=True)`를 호출한다.
- **체적 Tet의 벽 두께 크기장**은 CAD 메시 창의 `Elements through wall`에서 층수 목표를 주거나 `mesh_cad(..., dimension=3, wall_layers=2)`로 켠다. 기존 저장 설정은 원래 크기 규칙으로 복원된다.

### 재현

저자 자료의 고정 커밋과 라이선스, 발행 원문 2종, 공식 입력 생성 코드, 189개 원저자 특징 보존 통계는 [자료 모음](research/adaptive-hex/README.md)에 있다. 기본 브랜치에서 `scripts/reconstruction/benchmark_hexme_portfolio.py`를 실행하면 모델별 JSON과 전체 집계가 생긴다. 입력별 소유 검산과 순수 Hex 재현 명령은 [독립 검산](mesher-evidence/2026-12-02/independent-hexme/README.md)에 있다.

```sh
git clone https://github.com/cgg-bern/hex-me-if-you-can.git hexme-upstream
git -C hexme-upstream checkout --detach 8f00f02579037cc893042f2ee2c910b20e3fb1b0
PYTHONPATH="$(pwd)/src" python scripts/reconstruction/benchmark_hexme_portfolio.py hexme-upstream /tmp/hexme-run --jobs 4 --timeout 120
```
