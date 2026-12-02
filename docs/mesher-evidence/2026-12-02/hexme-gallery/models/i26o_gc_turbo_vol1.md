# i26o_gc_turbo_vol1 · GrabCAD Community Library

[63종 목록](../README.md) · 산업 CAD · 동일 위치의 내부 확대

![i26o_gc_turbo_vol1의 실제 체적 요소 단면](../images/i26o_gc_turbo_vol1.webp)

## 그림에 표시한 메시

각 열은 같은 평면에서 교차한 체적 요소의 수입니다. 산업 모델 일부는 그림에 확대 영역만 표시합니다.

| 범위 | 공식 Tet4 | 적응 순수 Hex8 | CAD 혼합 재실행 |
|---|---:|---:|---:|
| 절단면 전체 | 105,994 | 미확보 | 미확보 |
| 그림에 보이는 영역 | 140 | 미확보 | 미확보 |

회청색은 Tet4, 녹색은 Hex8, 황색은 Pyramid5입니다. 순수 Hex에서 SJ가 0.1 미만인 셀은 분홍색입니다.

## 전체 3차원 메시 측정

기준 실행에서 품질·형상 조건을 통과한 혼합 메시가 없었습니다. 소요 시간은 76.7초였습니다.

기준 실행에서 후보별로 기록한 사유입니다.

- **Cartesian** Hybrid meshing exceeded its worker time limit.
- **방향장/HXT** Field/HXT candidates exhausted: Standard transition cannot meet cell quality at native hex (9628, 1175, 1011, 9629, 5288, 1174, 266, 1010) | Standard transition cannot meet cell quality at native hex (1723, 9498, 9419, 9497, 11038, 338, 1467, 10983) | Standard transition cannot meet cell quality at native hex (12683, 12898, 670, 2731, 1247, 12509, 276, 669) | Standard transition cannot meet cell quality at native hex (730, 13724, 13644, 17045, 58, 172, 13586, 1772)

적응 순수 Hex8의 전체 독립 검산 결과는 미확보입니다. 공식 VTK 입력이 이번 실행의 128 MiB 한도를 초과했습니다.

CAD 제공자는 Daniel (GrabCAD)입니다. 데이터셋이 기재한 CAD 이용 조건은 GrabCAD Terms입니다. [원 CAD 출처](<https://grabcad.com/library/complete-turbo-including-internal-bits-1>) · [공식 모델 시트](<https://hexme.algohex.eu/catalog/report/sheets/i26u_gc_turbo_vol1.pdf>) · [모델별 출처와 이용 조건](../attribution.json)
