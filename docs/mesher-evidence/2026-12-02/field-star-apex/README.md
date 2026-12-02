# 고정 경계를 가진 HXT 전이 셀의 꼭짓점 최적화 실험

HexMe의 CAD 30종에 대한 31회 시험에서 꼭짓점 재배치로 추가 승인된 완성 메시가 없어 이 방법을 연구 도구로 보관했다. 실제 산업용 부품 M8에서는 좌표 한 개를 움직여 16개 불량 전이 중 10개의 품질을 회복했다. 완성 모델을 사용할 수 있는지는 다른 요소와 CAD 표면까지 검사한 결과가 결정했다. [전체 CAD별 결과](full-models.json)

## 시험한 자유도와 판정

Gmsh HXTCombine의 쿼드와 삼각형 두 개가 만나는 곳에는 일치하는 전이 요소가 필요하다. 제품은 원래 Hex의 내부에 작은 Hex를 둔 두 가지 분할을 시험하고, 이어서 내부 꼭짓점 하나와 기존 면을 연결하는 Tet·피라미드 분할을 시험한다. 이 실험에서는 세 방법이 모두 탈락한 경우에만 마지막 꼭짓점의 좌표를 다시 구했다. 기존 면, CAD 절점, 이웃이 지정한 대각선과 연결은 고정했다.

원래 Hex 폭으로 좌표를 정규화하고, 각 전이 요소의 모든 코너 scaled Jacobian 및 사면체의 regular-reference SICN을 직접 계산했다. 피라미드는 제품과 같은 네 개 밑면 코너를 사용한다. 고정된 밑면의 두 단위 모서리 방향을 $u,v$, 꼭짓점 방향을 $w$라 하면 코너 품질은 $(u\times v)\cdot w$이다. Tet의 SICN은 $3\det J/(\lVert J\rVert_F\lVert\mathrm{cof}\,J\rVert_F)$이다. 세 위치 변수와 최저 여유 변수 하나에 대해 모든 지표가 각 기준보다 얼마나 높은지를 동시에 최대화했다. 정규화된 여유는 $(q-q_{\min})/q_{\min}$이고 기준은 SJ 0.025, Tet SICN 0.08이었다. 각 제약의 해석적 기울기를 사용하고, 기하에서 구한 두 초기 위치에서 각각 최대 45회 SLSQP 반복을 허용했다. 보존 좌표에서 기존 물리 품질 검사도 통과시켰다. [실험 코드](../../../../scripts/reconstruction/experiments/field_star_apex.py) · [SciPy SLSQP](https://docs.scipy.org/doc/scipy/reference/optimize.minimize-slsqp.html) · [Gmsh SDK](https://gmsh.info/doc/texinfo/gmsh.html)

## 실측

| 입력 | 표준 분할 실패 셀 | 재배치 후 통과 | 관측 |
|---|---:|---:|---|
| 가늘고 뒤틀린 합성 Hex | 1 | 1 | 최소 SJ 0.011661 → 0.025655, 최소 Tet SICN 0.076549 → 0.082096 |
| 산업 MAMBO M8 `i08o_m8` | 16 | 10 | 네 가지 자동 크기에서 채취. 한 셀의 최소 SJ 0.024536 → 0.037233, Tet SICN 0.061251 → 0.119146 |
| 산업 MAMBO S26 `i21o_s26` | 2 | 0 | 같은 불량 Tet가 고정 경계 전체에서 요구하는 기준을 만족하는 공통 위치를 이 탐색으로 찾지 못함 |

31회 전체 모델 실험 중 20회는 기존 분할에서 이미 승인된 모델이었다. 승인된 최종 분할에서 추가 최적화 사용은 0회였다. 11회는 실험을 적용해도 전체 기준을 충족하지 못했다. 여기에 기존 전이 실패가 보고된 산업 형상 9개가 모두 포함된다. 전이를 적용하기 직전 원생 Tet를 Gmsh SDK로 다시 검사했다. M8과 S26 모두 시도한 네 크기 **각각**에서 이미 원생 Tet의 최소 SICN이 0.08 미만이었다. M8의 네 값은 0.0143, 0.0156, 0.0303, 0.0277이었다. M8은 네 크기 중 세 크기에서 CAD 표면 Quad에도 비양수 품질 지표가 있었다. 이 원생 요소 좌표를 고정한 조건에서는 전이 꼭짓점만 고쳐도 두 모델은 전체 기준에 도달할 수 없다. 승인에는 완성 MSH 재열기와 부품 체적·CAD 표면 검사가 포함됐다. 실험의 유한 탐색 실패는 해당 형상의 모든 꼭짓점 배치가 불가능하다는 수학적 증명이 아니다. [셀별 전후 원자료](results.json) · [완성 메시 승인 결과·크기·시간](full-models.json) · [M8 전이 전 SDK 실측](i08o_m8.json) · [S26 전이 전 SDK 실측](i21o_s26.json)

같은 CAD 피부와 지정 대각선을 고정하는 조건에서는 다음 연구의 자유도를 인접한 여러 셀의 공동 재분할로 넓힐 수 있다. 이미 원생 Tet나 CAD 표면 Quad가 미달인 입력은 그 요소가 만들어지는 단계의 개선도 필요하다.

## 재현 및 입력 출처

저장소 루트에서 다음 명령을 실행한다. 첫 명령은 저장된 19개 셀의 전후 지표, 각 제약의 수치 미분 대조, 기존 제품 판정 통과 여부를 출력한다. 두 번째 명령은 원본 CAD부터 전이 실험을 다시 실행하고 Gmsh MSH 재열기·내보내기 결과를 검사한다. 제품에는 실험 분기가 없다.

```bash
python scripts/reconstruction/experiments/field_star_apex.py docs/mesher-evidence/2026-12-02/field-star-apex/stars.json
python scripts/reconstruction/experiments/field_star_apex.py --cad /path/to/i21o_s26.step --size 13.370863869122507
```

M8과 S26에 대한 `stars.json`의 좌표·연결은 HexMe 공개 CAD로 Gmsh 4.15.2를 실행해 얻은 국소 전이 셀이다. 원 STEP의 SHA-256, 최초 메시 간격과 참조 프로젝트를 함께 기록했다. 두 형상은 HexMe 메타데이터에서 MAMBO 및 Apache 2.0으로 표시된다. 합성 사례는 별도 생성했다. [파생 좌표 및 출처](stars.json) · [M8 메타데이터](https://github.com/cgg-bern/hex-me-if-you-can/blob/8f00f02579037cc893042f2ee2c910b20e3fb1b0/meta/i08o_m8.yaml) · [S26 메타데이터](https://github.com/cgg-bern/hex-me-if-you-can/blob/8f00f02579037cc893042f2ee2c910b20e3fb1b0/meta/i21o_s26.yaml) · [MAMBO](https://gitlab.com/franck.ledoux/mambo) · [Apache 2.0](APACHE-2.0.txt)
