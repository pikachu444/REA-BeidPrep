# 같은 원 CAD 63종의 수정 전후 결과

각 행의 모델명을 누르면 그 형상의 공식 Tet·기존 혼합·순수 Hex 단면을 볼 수 있다. M8·S6·S26의 새 혼합 요소 단면은 [이번에 저장한 실제 메시](README.md#새로-통과한-산업-형상)에 있다. 탈락은 품질·경계·체적·완성·시간 조건을 모두 만족한 혼합 후보를 얻지 못했다는 뜻이다. Hex 비율은 3차원 체적 기준이다. 시간에는 실패한 후보를 평가한 비용도 포함한다. [원래 결과](control-63.json.gz) · [수정 후 결과와 후보별 탈락 사유](candidate-63.json.gz)

## 기본형 17종

| 모델 | 기존 Hex 체적률 | 수정 후 Hex 체적률 | 수정 후 선택 | 수정 후 최저 SJ | CAD 체적 오차 | 기존 → 수정 시간(초) |
|---|---:|---:|---|---:|---:|---:|
| [s01 · HexMe custom CAD](../hexme-gallery/models/s01o_cube.md) | 35.17% | 42.11% | HXT | 0.0255 | 0.000% | 6.2 → 9.4 |
| [s02 · HexMe custom CAD](../hexme-gallery/models/s02o_prism.md) | 30.86% | 29.48% | Cartesian | 0.1482 | 0.000% | 7.6 → 6.9 |
| [s03 · HexMe custom CAD](../hexme-gallery/models/s03o_pentagon.md) | 42.08% | 42.88% | HXT | 0.0260 | 0.000% | 9.8 → 18.0 |
| [s04 · HexMe custom CAD](../hexme-gallery/models/s04o_tetrahedron.md) | 30.34% | 26.93% | HXT | 0.0333 | 0.000% | 3.9 → 2.9 |
| [s05 · HexMe custom CAD](../hexme-gallery/models/s05o_cube_sphere.md) | 52.52% | 52.52% | Cartesian | 0.0842 | 0.249% | 30.4 → 20.6 |
| [s06 · HexMe custom CAD](../hexme-gallery/models/s06o_dodecahedron.md) | 36.62% | 36.62% | Cartesian | 0.0678 | 0.000% | 9.3 → 7.1 |
| [s07 · HexMe custom CAD](../hexme-gallery/models/s07o_notch.md) | 59.70% | 59.70% | Cartesian | 0.1218 | 0.025% | 15.1 → 12.2 |
| [s08 · HexMe custom CAD](../hexme-gallery/models/s08o_cross_cyls_dr.md) | 25.03% | 22.48% | HXT | 0.0265 | 2.187% | 7.1 → 5.9 |
| [s09 · MAMBO B0](../hexme-gallery/models/s09o_bridge.md) | 44.38% | 44.38% | Cartesian | 0.1187 | 0.155% | 11.6 → 9.2 |
| [s10 · HexMe custom CAD](../hexme-gallery/models/s10o_cyl_cutsphere.md) | 35.42% | 35.42% | Cartesian | 0.1000 | 0.549% | 11.5 → 8.8 |
| [s11 · HexMe custom CAD](../hexme-gallery/models/s11o_cube_cyl.md) | 39.28% | 39.28% | Cartesian | 0.1163 | 0.157% | 11.7 → 9.1 |
| [s12 · HexMe custom CAD](../hexme-gallery/models/s12o_cube_rounded_1.md) | 66.63% | 66.63% | Cartesian | 0.0279 | 0.075% | 25.8 → 36.0 |
| [s13 · HexMe custom CAD](../hexme-gallery/models/s13o_cube_rounded_2.md) | 53.15% | 53.15% | Cartesian | 0.0648 | 0.271% | 14.4 → 12.5 |
| [s14 · HexMe custom CAD](../hexme-gallery/models/s14o_cube_corner_sub_sphere.md) | 63.75% | 63.75% | Cartesian | 0.0983 | 0.048% | 72.2 → 12.5 |
| [s15 · HexMe custom CAD](../hexme-gallery/models/s15o_cylinder.md) | 48.04% | 48.89% | HXT | 0.0330 | 0.537% | 10.2 → 8.9 |
| [s16 · HexMe custom CAD](../hexme-gallery/models/s16o_torus.md) | 25.97% | 1.84% | Cartesian | 0.0535 | 0.841% | 24.2 → 18.0 |
| [s17 · HexMe custom CAD](../hexme-gallery/models/s17o_sphere.md) | 32.48% | 32.48% | Cartesian | 0.0861 | 0.981% | 18.3 → 9.2 |

## 난형 15종

| 모델 | 기존 Hex 체적률 | 수정 후 Hex 체적률 | 수정 후 선택 | 수정 후 최저 SJ | CAD 체적 오차 | 기존 → 수정 시간(초) |
|---|---:|---:|---|---:|---:|---:|
| [n01 · HexMe custom CAD](../hexme-gallery/models/n01o_cross_cyls_sr.md) | 23.05% | 23.05% | Cartesian | 0.0507 | 0.669% | 7.9 → 64.7 |
| [n02 · HexMe custom CAD](../hexme-gallery/models/n02o_skijump_anti_box_cyl.md) | 41.38% | 41.38% | Cartesian | 0.0611 | 0.046% | 10.8 → 11.4 |
| [n03 · HexMe custom CAD](../hexme-gallery/models/n03o_skijump_box_cyl.md) | 50.52% | 50.52% | Cartesian | 0.0774 | 0.074% | 15.7 → 14.6 |
| [n04 · HexMe custom CAD](../hexme-gallery/models/n04o_transition_prism.md) | 39.98% | 39.98% | HXT | 0.0282 | 0.206% | 4.0 → 4.1 |
| [n05 · HexMe custom CAD](../hexme-gallery/models/n05o_box_min_pcyls.md) | 26.50% | 27.54% | HXT | 0.0257 | 0.238% | 26.0 → 23.0 |
| [n06 · HexMe custom CAD](../hexme-gallery/models/n06o_anti_pentapyr.md) | 49.66% | 49.66% | Cartesian | 0.0724 | 0.000% | 18.3 → 16.1 |
| [n07 · HexMe custom CAD](../hexme-gallery/models/n07o_anti_pyramid.md) | 42.18% | 42.18% | Cartesian | 0.0675 | 0.000% | 16.4 → 17.5 |
| [n08 · HexMe custom CAD](../hexme-gallery/models/n08o_pentapyr.md) | 27.80% | 26.15% | HXT | 0.0251 | 0.000% | 6.0 → 5.1 |
| [n09 · HexMe custom CAD](../hexme-gallery/models/n09o_pyramid.md) | 39.91% | 39.47% | HXT | 0.0278 | 0.000% | 6.7 → 6.2 |
| [n10 · MAMBO B13](../hexme-gallery/models/n10o_qtorus_cyl.md) | 25.23% | 27.82% | HXT | 0.0258 | 0.525% | 8.9 → 7.4 |
| [n11 · HexMe custom CAD](../hexme-gallery/models/n11o_limit_cycle.md) | 33.38% | 37.42% | HXT | 0.0279 | 0.006% | 7.4 → 6.2 |
| [n12 · HexMe custom CAD](../hexme-gallery/models/n12o_limit_cycle_genus0.md) | 43.30% | 44.62% | HXT | 0.0315 | 0.381% | 10.6 → 8.7 |
| [n13 · HexMe custom CAD](../hexme-gallery/models/n13o_acute_line.md) | 40.88% | 40.95% | HXT | 0.0304 | 0.058% | 6.3 → 5.2 |
| [n14 · HexMe custom CAD](../hexme-gallery/models/n14o_octahedron.md) | 37.58% | 38.58% | HXT | 0.0310 | 0.000% | 4.2 → 4.1 |
| [n15 · HexMe custom CAD](../hexme-gallery/models/n15o_icosahedron.md) | 43.21% | 43.21% | Cartesian | 0.0430 | 0.000% | 11.8 → 10.4 |

## 산업형 31종

| 모델 | 기존 Hex 체적률 | 수정 후 Hex 체적률 | 수정 후 선택 | 수정 후 최저 SJ | CAD 체적 오차 | 기존 → 수정 시간(초) |
|---|---:|---:|---|---:|---:|---:|
| [i01 · MAMBO M1](../hexme-gallery/models/i01o_m1.md) | 35.95% | 35.95% | Cartesian | 0.0475 | 0.187% | 55.7 → 46.5 |
| [i02 · MAMBO M2](../hexme-gallery/models/i02o_m2.md) | 23.27% | 24.29% | HXT | 0.0251 | 1.015% | 6.2 → 6.0 |
| [i03 · MAMBO M3](../hexme-gallery/models/i03o_m3.md) | 8.20% | 28.97% | HXT | 0.0255 | 0.439% | 68.3 → 80.0 |
| [i04 · MAMBO M4](../hexme-gallery/models/i04o_m4.md) | 25.45% | 26.48% | HXT | 0.0252 | 1.121% | 73.3 → 72.2 |
| [i05 · MAMBO M5](../hexme-gallery/models/i05o_m5.md) | 19.97% | 18.76% | HXT | 0.0255 | 1.949% | 69.7 → 69.3 |
| [i06 · MAMBO M6](../hexme-gallery/models/i06o_m6.md) | 30.67% | 30.28% | HXT | 0.0258 | 0.778% | 44.1 → 42.9 |
| [i07 · MAMBO M7](../hexme-gallery/models/i07o_m7.md) | 탈락 | 탈락 | — | — | — | 38.8 → 92.4 |
| [i08 · MAMBO M8](../hexme-gallery/models/i08o_m8.md) | 탈락 | 2.75% | 박판 Cartesian | 0.0441 | 0.032% | 40.1 → 105.9 |
| [i09 · MAMBO M9](../hexme-gallery/models/i09o_m9.md) | 41.57% | 41.57% | HXT | 0.0251 | 0.984% | 67.3 → 67.8 |
| [i10 · HexMe custom CAD](../hexme-gallery/models/i10o_simp.md) | 24.27% | 26.79% | HXT | 0.0291 | 0.990% | 7.1 → 8.1 |
| [i11 · MAMBO S1](../hexme-gallery/models/i11o_s1.md) | 33.05% | 28.92% | HXT | 0.0262 | 0.330% | 9.7 → 10.2 |
| [i12 · MAMBO S5](../hexme-gallery/models/i12o_s5.md) | 탈락 | 탈락 | — | — | — | 75.4 → 76.8 |
| [i13 · MAMBO S6](../hexme-gallery/models/i13o_s6.md) | 탈락 | 4.20% | 박판 Cartesian | 0.0368 | 0.360% | 96.4 → 96.3 |
| [i14 · MAMBO S7](../hexme-gallery/models/i14o_s7.md) | 32.47% | 33.48% | HXT | 0.0255 | 0.374% | 12.4 → 10.8 |
| [i15 · MAMBO S8](../hexme-gallery/models/i15o_s8.md) | 2.83% | 31.85% | HXT | 0.0260 | 0.169% | 58.0 → 26.0 |
| [i16 · MAMBO S9](../hexme-gallery/models/i16o_s9.md) | 탈락 | 탈락 | — | — | — | 79.0 → 80.7 |
| [i17 · MAMBO S20](../hexme-gallery/models/i17o_s20.md) | 22.24% | 21.69% | HXT | 0.0252 | 0.338% | 21.6 → 22.0 |
| [i18 · MAMBO S22](../hexme-gallery/models/i18o_s22.md) | 25.47% | 24.61% | HXT | 0.0264 | 0.328% | 18.3 → 14.9 |
| [i19 · MAMBO S24](../hexme-gallery/models/i19o_s24.md) | 19.97% | 19.97% | Cartesian | 0.0357 | 0.268% | 45.3 → 27.8 |
| [i20 · MAMBO S25](../hexme-gallery/models/i20o_s25.md) | 6.85% | 6.85% | Cartesian | 0.0290 | 0.277% | 40.0 → 33.6 |
| [i21 · MAMBO S26](../hexme-gallery/models/i21o_s26.md) | 탈락 | 22.92% | Cartesian | 0.0315 | 0.074% | 72.7 → 45.7 |
| [i22 · MAMBO S27](../hexme-gallery/models/i22o_s27.md) | 22.72% | 23.27% | HXT | 0.0251 | 0.164% | 18.7 → 18.3 |
| [i23 · MAMBO S31](../hexme-gallery/models/i23o_s31.md) | 22.75% | 19.65% | HXT | 0.0253 | 1.181% | 24.1 → 19.5 |
| [i24 · MAMBO S34](../hexme-gallery/models/i24o_s34.md) | 32.69% | 28.77% | HXT | 0.0257 | 0.422% | 95.0 → 69.6 |
| [i25 · MAMBO S40](../hexme-gallery/models/i25o_s40.md) | 7.21% | 36.97% | HXT | 0.0260 | 0.006% | 17.9 → 34.9 |
| [i26 · GrabCAD Community Library](../hexme-gallery/models/i26o_gc_turbo_vol1.md) | 탈락 | 탈락 | — | — | — | 77.6 → 117.2 |
| [i27 · GrabCAD Community Library](../hexme-gallery/models/i27o_gc_turbo_vol2.md) | 탈락 | 탈락 | — | — | — | 79.7 → 87.2 |
| [i28 · GrabCAD Community Library](../hexme-gallery/models/i28o_gc_tire_1218.md) | 탈락 | 탈락 | — | — | — | 128.0 → 136.3 |
| [i29 · GrabCAD Community Library](../hexme-gallery/models/i29o_bracket.md) | 탈락 | 탈락 | — | — | — | 78.7 → 113.2 |
| [i30 · Threaded plate, ABC model 00009858 part 004](../hexme-gallery/models/i30o_9858_screw.md) | 탈락 | 탈락 | — | — | — | 70.1 → 81.4 |
| [i31 · DLR-F6 workshop geometry](../hexme-gallery/models/i31o_dlr_f6.md) | 탈락 | 탈락 | — | — | — | 62.5 → 117.2 |
