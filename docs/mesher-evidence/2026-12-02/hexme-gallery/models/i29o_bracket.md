# i29o_bracket · GrabCAD Community Library

[63종 목록](../README.md) · 산업 CAD · 동일 위치의 내부 확대

![i29o_bracket의 실제 체적 요소 단면](../images/i29o_bracket.webp)

## 그림에 표시한 메시

각 열은 같은 평면에서 교차한 체적 요소의 수입니다. 산업 모델 일부는 그림에 확대 영역만 표시합니다.

| 범위 | 공식 Tet4 | 적응 순수 Hex8 | CAD 혼합 재실행 |
|---|---:|---:|---:|
| 절단면 전체 | 4,240 | 9,303 | 미확보 |
| 그림에 보이는 영역 | 148 | 313 | 미확보 |

회청색은 Tet4, 녹색은 Hex8, 황색은 Pyramid5입니다. 순수 Hex에서 SJ가 0.1 미만인 셀은 분홍색입니다.

## 전체 3차원 메시 측정

기준 실행에서 품질·형상 조건을 통과한 혼합 메시가 없었습니다. 소요 시간은 76.2초였습니다.

기준 실행에서 후보별로 기록한 사유입니다.

- **Cartesian** Hybrid meshing exceeded its worker time limit.
- **방향장/HXT** Field/HXT candidates exhausted: Standard transition cannot meet cell quality at native hex (3475, 2887, 3384, 990, 1011, 5593, 301, 342) | Standard transition cannot meet cell quality at native hex (271, 930, 726, 274, 512, 1395, 2547, 819) | Standard transition cannot meet cell quality at native hex (785, 772, 771, 786, 779, 624, 623, 780) | Standard transition cannot meet cell quality at native hex (1280, 342, 1312, 4945, 4837, 301, 8173, 4052)

공식 Tet4 31,794개를 적응 순수 Hex8 127,176개로 변환했습니다. 전체 최소 SJ는 0.00041이며, 하한 0.1 미만은 3,097개였습니다.

CAD 제공자는 Joel Dodich (GrabCAD)입니다. 데이터셋이 기재한 CAD 이용 조건은 GrabCAD Terms입니다. [원 CAD 출처](<https://grabcad.com/library/alcoa-bracket-challenge-1>) · [공식 모델 시트](<https://hexme.algohex.eu/catalog/report/sheets/i29u_bracket.pdf>) · [모델별 출처와 이용 조건](../attribution.json)
