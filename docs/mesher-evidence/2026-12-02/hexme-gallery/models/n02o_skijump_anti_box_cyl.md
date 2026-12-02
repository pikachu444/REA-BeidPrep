# n02o_skijump_anti_box_cyl · HexMe custom CAD

[63종 목록](../README.md) · 난형 CAD · 전체 단면과 국부 확대

![n02o_skijump_anti_box_cyl의 실제 체적 요소 단면](../images/n02o_skijump_anti_box_cyl.webp)

## 그림에 표시한 메시

각 열은 같은 평면에서 교차한 체적 요소의 수입니다. 산업 모델 일부는 그림에 확대 영역만 표시합니다.

| 범위 | 공식 Tet4 | 적응 순수 Hex8 | CAD 혼합 재실행 |
|---|---:|---:|---:|
| 절단면 전체 | 4,076 | 8,775 | 400 |
| 그림에 보이는 영역 | 4,076 | 8,775 | 400 |

회청색은 Tet4, 녹색은 Hex8, 황색은 Pyramid5입니다. 순수 Hex에서 SJ가 0.1 미만인 셀은 분홍색입니다.

## 전체 3차원 메시 측정

| 기준 실행 방법 | Hex8 | Pyramid5 | Tet4 | Hex 체적률 | 최소 SJ | CAD 체적 오차 | 계산 시간 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Cartesian | 76 | 132 | 3,546 | 41.38% | 0.0611 | 0.046% | 9.7초 |

표는 63종 기준 실행 결과입니다. 그림에는 공개 CAD로 다시 생성해 저장한 혼합 메시를 사용했습니다.

공식 Tet4 48,088개를 적응 순수 Hex8 192,352개로 변환했습니다. 전체 최소 SJ는 0.03364이며, 하한 0.1 미만은 11개였습니다.

CAD 제공자는 HexMe authors (Beaufort et al.)입니다. 데이터셋이 기재한 CAD 이용 조건은 Public Domain입니다. [원 CAD 출처](<https://github.com/cgg-bern/hex-me-if-you-can/blob/8f00f02579037cc893042f2ee2c910b20e3fb1b0/original/n02o_skijump_anti_box_cyl.geo>) · [공식 모델 시트](<https://hexme.algohex.eu/catalog/report/sheets/n02u_skijump_anti_box_cyl.pdf>) · [모델별 출처와 이용 조건](../attribution.json)
