# i27o_gc_turbo_vol2 · GrabCAD Community Library

[63종 목록](../README.md) · 산업 CAD · 동일 위치의 내부 확대

![i27o_gc_turbo_vol2의 실제 체적 요소 단면](../images/i27o_gc_turbo_vol2.webp)

## 그림에 표시한 메시

각 열은 같은 평면에서 교차한 체적 요소의 수입니다. 산업 모델 일부는 그림에 확대 영역만 표시합니다.

| 범위 | 공식 Tet4 | 적응 순수 Hex8 | CAD 혼합 재실행 |
|---|---:|---:|---:|
| 절단면 전체 | 97,542 | 미확보 | 미확보 |
| 그림에 보이는 영역 | 94 | 미확보 | 미확보 |

회청색은 Tet4, 녹색은 Hex8, 황색은 Pyramid5입니다. 순수 Hex에서 SJ가 0.1 미만인 셀은 분홍색입니다.

## 전체 3차원 메시 측정

기준 실행에서 품질·형상 조건을 통과한 혼합 메시가 없었습니다. 소요 시간은 79.4초였습니다.

기준 실행에서 후보별로 기록한 사유입니다.

- **Cartesian** Hybrid meshing exceeded its worker time limit.
- **방향장/HXT** Field/HXT candidates exhausted: Standard transition cannot meet cell quality at native hex (212, 2868, 2876, 211, 191, 193, 194, 190) | Standard transition cannot meet cell quality at native hex (430, 2915, 368, 2670, 431, 2914, 3032, 2662) | Standard transition cannot meet cell quality at native hex (5403, 5309, 153, 154, 612, 52, 220, 907) | Standard transition cannot meet cell quality at native hex (7628, 3765, 3274, 69, 3505, 3797, 3796, 506)

적응 순수 Hex8의 전체 독립 검산 결과는 미확보입니다. 공식 VTK 입력이 이번 실행의 128 MiB 한도를 초과했습니다.

CAD 제공자는 Daniel (GrabCAD)입니다. 데이터셋이 기재한 CAD 이용 조건은 GrabCAD Terms입니다. [원 CAD 출처](<https://grabcad.com/library/complete-turbo-including-internal-bits-1>) · [공식 모델 시트](<https://hexme.algohex.eu/catalog/report/sheets/i27u_gc_turbo_vol2.pdf>) · [모델별 출처와 이용 조건](../attribution.json)
