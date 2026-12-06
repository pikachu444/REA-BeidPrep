# Hex 메시 다음 세션 인계

피라미드를 지원하지 않는 솔버용 경로는 원 CAD의 Netgen Tet4 생성과 공통 세분화로 재개할 수 있다. **12월 7일 V6 엔진 블록의 자동 접선 분할 재시도가 합격해 원 CAD 누적 6/10종이다.** 초기 Tet·CAD·단계 보고서를 보존하며, 옮긴 폴더와 새 프로세스에서도 재개한다. 브러시 품질, 덕트 국부 경계, 흡입 마운트 CAD 수리, 먼지통의 완료 시간·메모리는 남는다. [새 그림·원값·재현](mesher-evidence/2026-12-07/README.md) · [이전 10종 장시간 기록](mesher-evidence/2026-12-03/pyramid-free/README.md#seed-diagnosis)

HexMe 미통과 산업형 9종의 별도 피라미드 없는 경로는 같은 크기에서 M7·S5·브래킷, 더 작은 목표 크기로 스크류가 통과했다. M7의 원 CAD→자동 3→2 연결 수리→831,530개 혼합 요소 재열기는 25.083초·399.95MiB다. 아래 Cartesian/HXT 54/63과 합산하지 않는다. [원저자 입력·알고리즘 재현 지도](research/adaptive-hex/industrial-reproduction.md)와 새 실행 결과를 함께 읽고 남은 형상을 진행한다.

덕트의 보존 seed는 755,856Tet, SICN 미달5개·코너 SJ 미달6개다. 전체 CAD 소속과 유향 외피 보존은 확인했지만 합격 메시가 아니다. 원곡선 분할과 삼각화에서 두 하한을 함께 만족하는 여유가 필요하며, 현재 경계에서 단일 apex 이동이나 degree 4~7 edge 교환을 반복할 근거는 없다. 마운트는 원곡선과 면 위 경계의 공차 문제가 있고 단순 재투영 후보는 BREP invalid로 거절했다. [최신 원값·복구 자료](mesher-evidence/2026-12-07/README.md)를 먼저 복원해 같은 초기 생성 작업을 반복하지 않는다.

**현재 재개 지점은 산업형 9종과 별도 실무 CAD 10종이다.** 원 CAD의 혼합 메시는 기본형 17/17, 난형 15/15, 산업형 22/31까지 통과했다. M8·S6·S26은 이번에 실제 메시와 원 CAD 곡선·면 대응까지 확인했다. [현재 63종 표](mesher-evidence/2026-12-02/cavity-repair/models.md) · [단면·실무 10종·재측정](mesher-evidence/2026-12-02/cavity-repair/README.md) · [출처와 구현](research/adaptive-hex/cavity-repair.md) · [코드·검증 PR #8](https://github.com/pikachu444/REA-BeidPrep/pull/8)

## 다음 개발 순서

1. **얇은 곡면의 국부 정밀도.** M8과 S6은 길게 휜 CAD 면에서 곡률 분할을 줄일 때 표면 오차가 늘었다. 재시도의 전역 곡률 완화를 국부 CAD 곡률·현 오차 제어로 바꾸고, 24분할 표면의 최대 치수 편차(M8 0.1939 mm, S6 0.2444 mm)와 같은 지점들을 비교한다. Hex 체적률·CAD 모서리/인접 면·완성 시간도 함께 기록한다.
2. **기존 형상의 실패 위치에서 경계를 재생성한다.** M7·S5·S9 및 외부 캠 하우징·브러시 하우징의 최초 누락·중복 경계 면을 원 CAD 태그로 분리한다. 원 곡선을 고정한 국부 표면 재메시 뒤 다중 Tet 공동의 연결 변경을 시험한다. 이번 2→3 전환 단독과 국부 크기장 시험의 미달 사유를 출발점으로 쓴다. 터보·타이어·브래킷·스크류·DLR F6도 같은 공통 판정 집합에 남긴다.
3. **무익한 재시도의 시간.** 외부 10종 중 일곱 모델은 박판 재시도에서 worker 제한에 도달했다. 앞선 시도가 남긴 격자 여유·연결 성분·불량 면 정보를 이용해 완료 가능성이 있는 작업에 시간을 배분한다. CPU/시간 한도·품질 하한·순수 Tet 대체 정책을 기록하고 모든 63+10 형상의 전후 수치를 남긴다.
4. **순수 Hex와 해석.** 공식 uniform Tet 중 남은 8종은 아래 기준 기록의 메모리·정밀도 원인을 다룬다. 공식 curvature 및 box 입력을 포함한 전체 189개 태그의 점·곡선·면 검증과 실제 하중의 해석 응답은 별도 후속 과제다.

아래는 **12월2일 당시** 고정 버전의 HexMe 워크플로와 Gmsh4.15.2 재현명령이다. CAD 경로와 출력경로는사용자의checkout에맞게지정한다. 당시비교한구버전제품은7b0a80d, 개선제품은746e6c3이며12월7일코드기준이아니다. HXT결과는실행에따라달라질수있어새실행의후보별수치도보존한다.

~~~bash
PYTHONPATH=src OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python scripts/reconstruction/benchmark_hexme_portfolio.py /path/to/hex-me-if-you-can /path/to/results --jobs 4 --timeout 120
PYTHONPATH=src python scripts/reconstruction/experiments/native_tet_cavities.py /path/to/i08o_m8.step 10.562973821312582 /path/to/m8-native.json
PYTHONPATH=src python scripts/reconstruction/experiments/local_surface_sizing.py /path/to/i08o_m8.step 10.562973821312582 /path/to/m8-local.json
python scripts/reconstruction/audit_hybrid_cad_features.py /path/to/saved-cartesian-package /path/to/audit.json --cad /path/to/i08o_m8.step --compare-curvature 24
~~~

## 이전 세션 브랜치의 복원 지점

12월 3일 통합의 첫 기준은 [PR #9의 main](https://github.com/pikachu444/REA-BeidPrep/commit/79f93792c6157d77b5e56d960c0ca2954cbb9e29)입니다. 아래 링크는 작업 브랜치 정리 후에도 당시 코드를 엽니다. 현재 개발은 최신 `main`에서 이어갑니다.

| 세션 브랜치 | 보존된 끝 커밋 |
|---|---|
| codex/adaptive-hex-methods-20261202 | [afe5c72e](https://github.com/pikachu444/REA-BeidPrep/commit/afe5c72ef513cbd771d86d67a50e6b64e021bf2b) |
| codex/cad-candidate-recovery-20261201 | [a2681c06](https://github.com/pikachu444/REA-BeidPrep/commit/a2681c061d2418d7b5953de40a6f50d796e06347) |
| codex/complex-mesh-recovery-20261201 | [48011a0a](https://github.com/pikachu444/REA-BeidPrep/commit/48011a0a2534ec9434e59b94c14cffb3fcb179c9) |
| codex/complex-meshing-continuation-20261201 | [0235a7ba](https://github.com/pikachu444/REA-BeidPrep/commit/0235a7baa43b3df4e5731f661c854d3ae812441c) |
| codex/hexme-gallery-handoff-20261202 | [6e2dd7c9](https://github.com/pikachu444/REA-BeidPrep/commit/6e2dd7c9fb161238b38f6a2eb253928dd693ecef) |
| codex/hybrid-cavity-repair | [1e5cc86c](https://github.com/pikachu444/REA-BeidPrep/commit/1e5cc86cdef63ed986a8f0d6a2c9ad13e937dcc8) |
| codex/mesh-closure-20261202 | [9260a87a](https://github.com/pikachu444/REA-BeidPrep/commit/9260a87ab47dbe7fd39ef2826411d34d6e69e781) |
| codex/meshing-resume-and-windows-20261201 | [9260a87a](https://github.com/pikachu444/REA-BeidPrep/commit/9260a87ab47dbe7fd39ef2826411d34d6e69e781) |
| codex/recover-original-instructions-20261201 | [f8400c66](https://github.com/pikachu444/REA-BeidPrep/commit/f8400c66ce9ab8820805cdafa9de549c45b84d09) |

덕트·중립면의 13개 커밋(이 중 적응형 중립면 8개 포함)과 제품 버전의 9개 충돌 파일은 [통합 PR #10](https://github.com/pikachu444/REA-BeidPrep/pull/10)에서 조정했습니다. 원 CAD 면·접선 검증을 유지하고 새 거리 영점 알고리즘 및 기존 계산점의 복원을 결합했습니다. [덕트 원본 커밋](https://github.com/pikachu444/REA-BeidPrep/commit/78a8563e2d7d5e3cebb7cf82827bb509197b00d4) · [연구 결과·재개 방법](adaptive-medial-research.md) · [새 Hex 전략 등록](meshing-design.md)

## PR #6의 기준 기록

이하 51/63과 미채택 12종은 2026-12-02의 수정 전 수치다. M8·S6·S26의 현재 결과는 위의 후속 실험에서 확인할 수 있다. [기준 PR #6](https://github.com/pikachu444/REA-BeidPrep/pull/6) · [63종 기준 단면 갤러리](mesher-evidence/2026-12-02/hexme-gallery/README.md)

## 병합된 결과

| 대상 | 같은 조건에서 확인한 결과 | 판정 범위 |
|---|---|---|
| 새 CAD에서 혼합 Hex | 63종 중 51종. 합성 17/17, 난형 15/15, 산업 19/31. Cartesian 선택 20종, Gmsh 방향장·HXT 재조합 선택 31종. 채택 모델의 Hex 체적률 중앙값 35.22%. | 원 CAD에서 실제 Hex8과 전이 요소를 생성해 MSH를 다시 열었다. 최소 scaled Jacobian(SJ) 0.025, Tet4의 최소 SICN 0.08, CAD 대비 체적 오차 3% 이내, 순수 Tet 대체 끔. [63개 모델과 양쪽 후보 사유](mesher-evidence/2026-12-02/adaptive-portfolio/hexme63-default.json) · [모델별 CSV](mesher-evidence/2026-12-02/adaptive-portfolio/models.csv) |
| 공식 uniform Tet에서 순수 Hex | 공식 63종 중 기본형·적응형 모두 저장하고 독립 검산한 형상은 **55종**. 이 가운데 모든 Hex가 SJ 0.1 이상인 형상은 **21 → 40종**, 미달 요소는 **5,775 → 3,780개**. 양쪽 각각 19,105,580 Hex8. | 저자가 배포한 동일 선형 Tet 경계·소유 ID·연결·적분 체적의 비교다. 55종 중 15종은 한 개 이상이 품질 하한 미달이다. 새 Gmsh의 같은 번호 CAD 면과 원 VTK 지지면이 달라지는 사례(s08, n04)도 별도 기록했다. [최종 55종 집계](mesher-evidence/2026-12-02/independent-hexme/thex-catalog-addendum.json) · [형상별 원자료와 CAD 투영](mesher-evidence/2026-12-02/independent-hexme/thex-catalog-benchmark.json) |
| 요소 해석 | 혼합 6종, 스칼라 Poisson의 아핀 제조해 상대 L² 최대 $3.70\times10^{-14}$. 이차 제조해 2.34~4.14%. | 압력·접촉·충격 응력에 대한 검증 범위는 별개다. 기본 OpenCourant와 CalculiX 2.21 제품 프로필은 Pyramid5 내보내기를 제한한다. 실험적 OpenCourant 프로필과 순수 Hex 경로는 따로 확인한다. [방법·재현](research/adaptive-hex/field-hxt.md) · [Poisson 원값](mesher-evidence/2026-12-02/field-hxt-poisson.json) · [솔버별 실제 확인](pyramid-native-solver-findings.md) |

**순수 Hex 독립 검산이 남은 8종**은 모두 산업형이다. 공식 입력 SHA는 63종 모두 확보했다. 입력 크기 128 MiB 한도를 넘어 제출하지 않은 4종은 M7(`i07`), turbo vol1·2(`i26`, `i27`), DLR F6(`i31`)이다. 제품의 실제 추가 작업 메모리 검사로 중단한 3종은 M8(`i08`), tire(`i28`), screw(`i30`)로, 각각 약 8.54·9.81·7.93 GB가 필요했다. S9(`i16`)는 자식 요소 체적의 좌표 정밀도 검사 $10^{-9}$에 걸렸다. 앞선 50종 마감에 이미 실행 중이던 5종을 합친 결과가 위의 55종이다. [8종의 식별자와 분류](mesher-evidence/2026-12-02/independent-hexme/thex-catalog-addendum.json) · [사례별 필요 바이트·오류](mesher-evidence/2026-12-02/independent-hexme/thex-catalog-benchmark.json)

## 혼합 메시를 채택하지 못한 산업 CAD 12종

표는 모델당 두 후보가 공유한 기본 120초 실행에서 관측한 사유다. 시간 초과·보고서 미생성은 내부 기하 오류의 진단이 아니다. `전이 품질`은 Gmsh 원생 Hex에서 표준 셀로 나눌 때 요청 품질을 달성하지 못한 경우다. [모든 시도와 셀 ID](mesher-evidence/2026-12-02/adaptive-portfolio/hexme63-default.json)

| CAD ID와 이름 | Cartesian 후보 | 방향장/HXT 후보 |
|---|---|---|
| i07 M7 | 읽을 수 있는 worker 보고서 미생성 | 전이 품질, 일부 시도에서 Quad4 2개 기하 불량 |
| i08 M8 | 연결 코어 소실 또는 격자 179,172셀 요구(한도 100,000) | 네 크기에서 전이 품질. 추가 진단에서 원생 Tet과 CAD 사각면도 불량 |
| i12 S5 | 시간 초과 | 전이 품질 또는 Hex8 1개 기하 불량 |
| i13 S6 | 시간 초과 | 전이 품질 또는 Quad4 3개 기하 불량 |
| i16 S9 | 시간 초과 | 전이 품질 또는 Tet 최소 SICN 약 $4\times10^{-8}$ |
| i21 S26 | 연결 코어 소실 또는 공동 채움 Tet SICN 0.0754~0.0769 | Tet 최소 SICN 0.01545~0.05367 또는 전이 품질 |
| i26·i27 turbo vol1·2 | 두 모델 모두 시간 초과 | 두 모델 모두 전이 품질 |
| i28 tire 1218 | 시간 초과 | 시간 초과 |
| i29 bracket, i30 screw | 두 모델 모두 시간 초과 | 두 모델 모두 전이 품질 |
| i31 DLR F6 | 시간 초과 | 경계 선분·면 교차 또는 원 CAD 면 누락 |

## PR #6에서 제안했던 첫 실험과 종료 조건

1. **M8과 S26의 수정 전 원생 요소를 확보한다.** 네 자동 크기마다 최악 Tet의 좌표·SICN, 원 CAD 면 ID와 Quad 품질, 주변 요소 연결, 셀 종류·체적과 파일 해시를 기록한다. 기존 M8 진단에서 최소 Tet SICN은 0.0143~0.0303이고 네 크기 중 세 크기의 CAD Quad에서 비양수 품질이 나왔다. S26은 0.01545~0.05367이며 네 크기 모두 원생 Tet에서 이미 하한 0.08을 밑돈다. [M8 실측](mesher-evidence/2026-12-02/field-star-apex/i08o_m8.json) · [S26 실측](mesher-evidence/2026-12-02/field-star-apex/i21o_s26.json)
2. **첫 방법은 원래 경계와 무관한 내부 불량 Tet의 국소 재분할이다.** 나쁜 셀과 이웃으로 공동(cavity)을 만들고 공동 껍질의 삼각면, 방향, 부품 소유를 고정한다. Marot·Remacle의 Growing SPR처럼 공동을 넓히며 내부 연결을 바꾸는 방법과 현재 연결에서의 내부점 이동을 비교한다. 새 사면체 품질을 확인한 뒤 HXT 재조합과 표준 전이를 다시 실행한다. 경계에 닿지 않는 수정이 S26에 유효한지 먼저 본다. [Growing SPR 저자 원문](https://arxiv.org/abs/2008.08508) · [제품 필드 worker](../src/caelab_prep/adapters/field_hex_worker.py) · [전이와 공유면 검사](../src/caelab_prep/adapters/field_hex_transition.py)
3. **두 번째 방법은 CAD 지지면의 불량 구역과 맞닿은 공동을 함께 다시 채우는 것이다.** M8처럼 원 CAD 사각면 품질이 이미 비양수이면, 원 점·곡선은 유지하고 해당 CAD 면의 매개변수 영역에서 표면 패치를 재삼각화한다. 원 지지면에 대한 거리, CAD 소유, 패치 외곽 곡선 및 공유면 정합을 확인하고, 새 표면에 맞춰 바로 안쪽 공동만 재분할한다. 다른 Gmsh 버전의 같은 면 번호를 기하 대응으로 간주하면 안 된다. [CAD 소유 검산](../src/caelab_prep/adapters/hybrid_cad_ownership.py) · [원 CAD와 FE 경계 비교](mesher-evidence/2026-12-02/independent-hexme/THEx-catalog.md)
4. **완성 메시로 채택 여부를 결정한다.** 두 CAD에 공통 형상 규칙을 쓴다. 한 모델이라도 기본 120초와 기존 품질·체적·CAD 검사를 통과하고 표준 MSH 재열기까지 되면 같은 설정으로 3회 반복하고 채택 횟수·시간·Hex 체적률을 남긴다. 2/3 이상이면 동일 환경에서 기존·새 구현을 63종에 비교하고 새로 통과한 모델과 잃은 모델을 명시한다. 기존 51개 보존 및 추가 통과를 제품 도입 목표로 한다. 두 방법 모두 새 승인 모델을 만들지 못하거나 기존 통과 모델에서 보존할 대안이 없으면, 기준 구현을 유지하고 원인·원자료·비용을 저장한 뒤 이 시도를 마감한다.

전이 꼭짓점 하나를 다시 최적화하는 방식은 이미 CAD 30종에서 31회 검사했다. M8의 불량 전이 16개 중 10개가 개선됐으나 새로 승인된 완성 메시는 0개였다. 변경 없는 재실행으로 새 방법의 성능을 주장하지 않는다. [연구 코드·31회 결과](mesher-evidence/2026-12-02/field-star-apex/README.md)

순수 Hex의 다음 과제는 별도로 진행할 수 있다. S9는 근처 원점에서 자식 체적을 계산한 뒤 원래 좌표계로 복원된 **저장 파일**에서도 동일한 체적·면 소유·경계 오차를 검산한다. 대형 입력은 먼저 단일 작업으로 최고 메모리와 추가 할당량을 측정하고, 작업 배열의 청크 처리 또는 디스크 기반 저장을 비교한다. 메모리 검사와 복원 후 좌표 정밀도 검사는 유지한다. [순수 변환의 메모리 판정](../src/caelab_prep/application/tet_hex_conversion.py) · [자식 요소 체적 판정](../src/caelab_prep/reconstruction/tet_hex.py)

## 새 checkout에서 재현

아래는 Linux의 새 작업 디렉터리에서 PR #6 수치를 재현하는 절차다. 새 구현은 최신 `origin/main`에서 별도 기능 브랜치를 시작하고 동일 입력과 명령을 사용한다. 공식 uniform VTK 제작 환경은 Gmsh 4.9.3-git-ac3fcda9f, 후속 비교 환경은 Linux x86_64의 Gmsh 4.15.2(OpenCASCADE 7.8.1, DomHex·HXT 포함), 독립 검산 VTK 9.3.1이다. 비교 환경은 Python 3.12 계열을 썼다. [공식 CAD와 uniform VTK별 URL·SHA-256·라이선스](research/adaptive-hex/hexme-uniform-catalog.json) · [연구 원문과 입력 제작 절차](research/adaptive-hex/README.md)

```sh
git clone https://github.com/pikachu444/REA-BeidPrep.git rea
cd rea
git merge-base --is-ancestor bb3fc2b2add7094e4320541551ff3ca51f75ab6b origin/main
git switch --detach bb3fc2b2add7094e4320541551ff3ca51f75ab6b
python3.12 -m venv ../hex-venv
. ../hex-venv/bin/activate
python -m pip install -e '.[cad,reconstruction,dev]' vtk==9.3.1
export PYTHONPATH="$PWD/src" OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
export HEX_DATA="$PWD/../hex-data" HEX_RUN="$PWD/../hex-results"
mkdir -p "$HEX_DATA" "$HEX_RUN"
git clone https://github.com/cgg-bern/hex-me-if-you-can.git "$HEX_DATA/upstream"
git -C "$HEX_DATA/upstream" checkout --detach 8f00f02579037cc893042f2ee2c910b20e3fb1b0
```

두 원 CAD의 전이 직전 진단을 별도 JSON으로 저장한다. 연구 도구에서 원생 Tet과 CAD Quad의 수치를 채집한다. 제품 포트폴리오와 원저자 Tet 변환은 다음 두 명령으로 각각 재현한다.

```sh
python scripts/reconstruction/experiments/field_star_apex.py --cad "$HEX_DATA/upstream/original/i08o_m8.step" --size 10.562973821312582 > "$HEX_RUN/m8-native.json"
python scripts/reconstruction/experiments/field_star_apex.py --cad "$HEX_DATA/upstream/original/i21o_s26.step" --size 13.370863869122507 > "$HEX_RUN/s26-native.json"
python scripts/reconstruction/benchmark_hexme_portfolio.py "$HEX_DATA/upstream" "$HEX_RUN/mixed" --jobs 4 --timeout 120
python scripts/reconstruction/benchmark_hexme_thex_catalog.py "$HEX_DATA" "$HEX_RUN/pure" --fetch --independent --max-vtk-mib 32 --jobs 3
python scripts/reconstruction/benchmark_hexme_thex_catalog.py "$HEX_DATA" "$HEX_RUN/pure" --fetch --independent --max-vtk-mib 128 --jobs 1
```

혼합 전체 측정은 **CAD 간 4개 프로세스**, 순수 변환은 소형 최대 3개·대형 1개를 사용했다. 기기 가용 메모리를 확인하고 동시 프로세스를 줄일 수 있다. 순수 스크립트는 해당 출력 폴더에 모델별 JSON이 있으면 건너뛴다. 메모리 확보 후 거절 사례를 다시 검산할 때는 새 출력 폴더와 `--models i08o_m8`처럼 명시적인 ID를 사용한다. 128 MiB 초과 입력은 충분한 자원을 갖춘 별도 단일 작업으로 분리한다. 검사 하한을 낮춰 성공 수를 늘리는 것은 이 기준선의 재현이 아니다. [혼합 실행 코드](../scripts/reconstruction/benchmark_hexme_portfolio.py) · [순수 실행 코드](../scripts/reconstruction/benchmark_hexme_thex_catalog.py)

**현재 개발을 재개할 때** 최신 `main`에서 PR #8의 54/63을 기준으로 위의 ‘다음 개발 순서’를 따른다. 첫 비교에는 보관한 M8·S6 메시를 사용한다. 곡면 편차를 줄인 후보가 생기면 같은 시간·품질 조건에서 63종과 외부 10종의 채택 여부, 추가·탈락 형상과 비용을 비교한다. [PR #8의 모델별 기준값](mesher-evidence/2026-12-02/cavity-repair/models.md) · [기존 메시 패키지](mesher-evidence/2026-12-02/cavity-repair/meshes/REA_M8_S6_S26_meshes.zip)

Hex 작업 밖의 원래 REA 범위는 [회수한 사용자 요구](recovered-user-instructions.md), [제품 상태와 남은 기능](reconstruction/PRODUCT_STATUS.md), [덕트 중립면·Windows·솔버 마감 기록](mesh-closure-20261202.md), [전체 구현 요구](../RECONSTRUCTION.md)에서 이어간다.
