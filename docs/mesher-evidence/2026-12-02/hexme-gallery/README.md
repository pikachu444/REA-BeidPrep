# HexMe 63종 실제 메시 단면

원본 Tet4 단면 63종, 적응 순수 Hex8 단면 55종, 원 CAD에서 다시 생성한 혼합 메시 단면 51종을 볼 수 있습니다. 57종에는 전체 단면을, 나머지 6종에는 국부 확대와 원저자의 전체 형상 링크를 실었습니다.

모델 이름을 누르면 큰 그림, 같은 절단면의 요소 수, 전체 모델의 생성 시간과 품질을 볼 수 있습니다. 기준 실행에서 혼합 메시가 생성된 형상은 51종입니다. 순수 Hex 변환을 검산한 55종 중 모든 요소의 SJ가 0.1 이상인 형상은 40종입니다.

후속 실행에서 새로 생성한 산업형 혼합 단면은 [M8·S6·S26 실제 메시](../cavity-repair/README.md#새로-통과한-산업-형상), 각 모델의 최신 수치는 [63종 수정 전후 비교](../cavity-repair/models.md)에 있습니다.

[산업 CAD](#산업-cad) · [난형 CAD](#난형-cad) · [합성 CAD](#합성-cad) · [알고리즘과 검증 조건](../../../adaptive-hex-meshing.md) · [후속 개발과 재현 명령](../../../hex-meshing-next-session.md)

## 산업 CAD

![산업 CAD 전체의 메시 단면](overview-industrial.webp)

| 모델별 상세 그림 | 혼합 메시 · 기준 실행 Hex 체적률 | 순수 Hex8 · SJ 0.1 미만 요소 |
|---|---:|---:|
| [i01o_m1](models/i01o_m1.md) | 35.95% | 0 / 298,700 |
| [i02o_m2](models/i02o_m2.md) | 20.29% | 0 / 635,784 |
| [i03o_m3](models/i03o_m3.md) | 8.20% | 153 / 580,888 |
| [i04o_m4](models/i04o_m4.md) | 25.31% | 0 / 1,234,124 |
| [i05o_m5](models/i05o_m5.md) | 24.39% | 0 / 1,443,196 |
| [i06o_m6](models/i06o_m6.md) | 31.24% | 0 / 524,764 |
| [i07o_m7](models/i07o_m7.md) | 미채택 | 미검산 |
| [i08o_m8](models/i08o_m8.md) | 미채택 | 미검산 |
| [i09o_m9](models/i09o_m9.md) | 41.57% | 1 / 152,636 |
| [i10o_simp](models/i10o_simp.md) | 21.64% | 0 / 200,456 |
| [i11o_s1](models/i11o_s1.md) | 30.39% | 27 / 621,064 |
| [i12o_s5](models/i12o_s5.md) | 미채택 | 142 / 248,920 |
| [i13o_s6](models/i13o_s6.md) | 미채택 | 18 / 541,256 |
| [i14o_s7](models/i14o_s7.md) | 32.45% | 52 / 872,228 |
| [i15o_s8](models/i15o_s8.md) | 27.37% | 0 / 445,936 |
| [i16o_s9](models/i16o_s9.md) | 미채택 | 미검산 |
| [i17o_s20](models/i17o_s20.md) | 23.86% | 0 / 788,640 |
| [i18o_s22](models/i18o_s22.md) | 23.98% | 24 / 349,756 |
| [i19o_s24](models/i19o_s24.md) | 19.97% | 99 / 175,492 |
| [i20o_s25](models/i20o_s25.md) | 6.85% | 72 / 904,492 |
| [i21o_s26](models/i21o_s26.md) | 미채택 | 32 / 1,305,780 |
| [i22o_s27](models/i22o_s27.md) | 21.58% | 39 / 1,120,200 |
| [i23o_s31](models/i23o_s31.md) | 20.49% | 0 / 572,528 |
| [i24o_s34](models/i24o_s34.md) | 33.46% | 0 / 2,136,100 |
| [i25o_s40](models/i25o_s40.md) | 35.22% | 0 / 384,544 |
| [i26o_gc_turbo_vol1](models/i26o_gc_turbo_vol1.md) | 미채택 | 미검산 |
| [i27o_gc_turbo_vol2](models/i27o_gc_turbo_vol2.md) | 미채택 | 미검산 |
| [i28o_gc_tire_1218](models/i28o_gc_tire_1218.md) | 미채택 | 미검산 |
| [i29o_bracket](models/i29o_bracket.md) | 미채택 | 3,097 / 127,176 |
| [i30o_9858_screw](models/i30o_9858_screw.md) | 미채택 | 미검산 |
| [i31o_dlr_f6](models/i31o_dlr_f6.md) | 미채택 | 미검산 |

## 난형 CAD

![난형 CAD 전체의 메시 단면](overview-nasty.webp)

| 모델별 상세 그림 | 혼합 메시 · 기준 실행 Hex 체적률 | 순수 Hex8 · SJ 0.1 미만 요소 |
|---|---:|---:|
| [n01o_cross_cyls_sr](models/n01o_cross_cyls_sr.md) | 23.05% | 0 / 133,300 |
| [n02o_skijump_anti_box_cyl](models/n02o_skijump_anti_box_cyl.md) | 41.38% | 11 / 192,352 |
| [n03o_skijump_box_cyl](models/n03o_skijump_box_cyl.md) | 50.52% | 6 / 39,120 |
| [n04o_transition_prism](models/n04o_transition_prism.md) | 39.98% | 0 / 30,416 |
| [n05o_box_min_pcyls](models/n05o_box_min_pcyls.md) | 25.86% | 0 / 277,940 |
| [n06o_anti_pentapyr](models/n06o_anti_pentapyr.md) | 49.66% | 0 / 1,600 |
| [n07o_anti_pyramid](models/n07o_anti_pyramid.md) | 42.18% | 0 / 659,344 |
| [n08o_pentapyr](models/n08o_pentapyr.md) | 29.20% | 0 / 42,796 |
| [n09o_pyramid](models/n09o_pyramid.md) | 35.50% | 0 / 66,552 |
| [n10o_qtorus_cyl](models/n10o_qtorus_cyl.md) | 23.42% | 0 / 181,128 |
| [n11o_limit_cycle](models/n11o_limit_cycle.md) | 37.64% | 0 / 80,416 |
| [n12o_limit_cycle_genus0](models/n12o_limit_cycle_genus0.md) | 43.60% | 0 / 134,576 |
| [n13o_acute_line](models/n13o_acute_line.md) | 41.36% | 7 / 6,104 |
| [n14o_octahedron](models/n14o_octahedron.md) | 40.13% | 0 / 25,620 |
| [n15o_icosahedron](models/n15o_icosahedron.md) | 43.21% | 0 / 20,168 |

## 합성 CAD

![합성 CAD 전체의 메시 단면](overview-simple.webp)

| 모델별 상세 그림 | 혼합 메시 · 기준 실행 Hex 체적률 | 순수 Hex8 · SJ 0.1 미만 요소 |
|---|---:|---:|
| [s01o_cube](models/s01o_cube.md) | 35.88% | 0 / 36,288 |
| [s02o_prism](models/s02o_prism.md) | 32.93% | 0 / 9,440 |
| [s03o_pentagon](models/s03o_pentagon.md) | 42.21% | 0 / 81,444 |
| [s04o_tetrahedron](models/s04o_tetrahedron.md) | 30.04% | 0 / 34,672 |
| [s05o_cube_sphere](models/s05o_cube_sphere.md) | 52.52% | 0 / 287,612 |
| [s06o_dodecahedron](models/s06o_dodecahedron.md) | 36.62% | 0 / 3,600 |
| [s07o_notch](models/s07o_notch.md) | 59.70% | 0 / 34,064 |
| [s08o_cross_cyls_dr](models/s08o_cross_cyls_dr.md) | 20.52% | 0 / 41,700 |
| [s09o_bridge](models/s09o_bridge.md) | 44.38% | 0 / 217,608 |
| [s10o_cyl_cutsphere](models/s10o_cyl_cutsphere.md) | 42.05% | 0 / 25,684 |
| [s11o_cube_cyl](models/s11o_cube_cyl.md) | 39.28% | 0 / 166,072 |
| [s12o_cube_rounded_1](models/s12o_cube_rounded_1.md) | 66.63% | 0 / 39,576 |
| [s13o_cube_rounded_2](models/s13o_cube_rounded_2.md) | 53.15% | 0 / 38,620 |
| [s14o_cube_corner_sub_sphere](models/s14o_cube_corner_sub_sphere.md) | 63.75% | 0 / 130,504 |
| [s15o_cylinder](models/s15o_cylinder.md) | 50.38% | 0 / 156,880 |
| [s16o_torus](models/s16o_torus.md) | 25.77% | 0 / 174,424 |
| [s17o_sphere](models/s17o_sphere.md) | 32.48% | 0 / 71,300 |

혼합 메시의 기본 조건은 모델당 120초, 최소 SJ 0.025, Tet4 최소 SICN 0.08, CAD 대비 체적 오차 3% 이내입니다. Hex 체적률은 전체 요소가 차지하는 체적 중 Hex8의 비율입니다. 그림에 집계한 단면 요소 수와 전체 모델 요소 수는 집계 범위가 다릅니다.

[원작자와 모델별 출처](attribution.json) · [절단면의 위치·요소 종류](sections.json) · [기준 실행 원자료](../adaptive-portfolio/hexme63-default.json)
