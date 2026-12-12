# 공개 산업 형상과 Hex 알고리즘의 재현 경로

2026-12-12 · [MarchingHex 3종 직접 실행, HexDom 품질 단계와 HexMe 8종 재검산](../../mesher-evidence/2026-12-12/README.md)을 추가했다. 아래는 이전 조사 기록이다.

2026-12-07 확인. **원 CAD에서 아직 통과하지 못한 HexMe 산업형 9종을 먼저 다시 시험하고, 외부 알고리즘은 실제 입력·출력 파일이 있는 사례부터 비교한다.** 아래의 파일 확보는 해당 알고리즘의 REA 구현이나 생성 성공을 뜻하지 않는다. 기존 혼합 포트폴리오의 기준 기록은 [54/63종, 산업형 22/31종](../../mesher-evidence/2026-12-02/cavity-repair/models.md)이다. 별도 실무 CAD 10종의 피라미드 없는 경로와 공식 Tet의 순수 Hex 변환은 각각 다른 시험이다.

## 1. 바로 재실행할 HexMe 9종

원저자 저장소의 고정 버전 `8f00f02579037cc893042f2ee2c910b20e3fb1b0`에서 아래 STEP/BREP를 모두 내려받아 기존 [입력 카탈로그](hexme-uniform-catalog.json)의 SHA-256과 대조했다. 공식 uniform VTK는 원저자가 만든 **태그 있는 Tet 입력**이다. 2022년 논문의 Hex 출력과 같은 파일이 아니다. 원저자 Hex의 특징 보존 통계는 [공식 보충 표](publications/hexme-2022-feature-counts.csv)에 있고, 모델별 최종 Hex 파일 다운로드는 이 조사에서 확인하지 못했다. [논문·데이터 설명](https://www.algohex.eu/publications/hex-me-if-you-can/)

| 원저자 형상 | 고정 원 CAD | 공식 uniform Tet | 다음 실험에서 먼저 분리할 병목 |
|---|---|---|---|
| MAMBO M7 | [i07o_m7.step][m7] | [i07u_m7.vtk][m7tet] · 177.3 MiB | 경계/전이 실패와 작업자 보고 누락 |
| MAMBO S5 | [i12o_s5.step][s5] | [i12u_s5.vtk][s5tet] · 3.0 MiB | 불량 Hex·전이 경계와 시간 초과 |
| MAMBO S9 | [i16o_s9.step][s9] | [i16u_s9.vtk][s9tet] · 53.6 MiB | 매우 낮은 초기 Tet 품질과 전이 경계 |
| GrabCAD turbo 1 | [i26o_gc_turbo_vol1.brep][t1] | [i26u_gc_turbo_vol1.vtk][t1tet] · 207.4 MiB | 초기 표면·전이 생성과 시간 예산 |
| GrabCAD turbo 2 | [i27o_gc_turbo_vol2.brep][t2] | [i27u_gc_turbo_vol2.vtk][t2tet] · 190.6 MiB | 초기 표면·전이 생성과 시간 예산 |
| GrabCAD tire | [i28o_gc_tire_1218.step][tire] | [i28u_gc_tire_1218.vtk][tiretet] · 125.6 MiB | 시간·메모리와 미완료 단계 |
| GrabCAD bracket | [i29o_bracket.step][bracket] | [i29u_bracket.vtk][brackettet] · 1.7 MiB | 전이 경계와 시간 초과 |
| ABC threaded plate | [i30o_9858_screw.step][screw] | [i30u_9858_screw.vtk][screwtet] · 86.8 MiB | 나사 경계의 전이 생성과 시간 초과 |
| DLR-F6 | [i31o_dlr_f6.brep][dlr] | [i31u_dlr_f6.vtk][dlrtet] · 870.9 MiB | 선·면 교차/누락 면과 시간 초과 |

병목은 [2026-12-02 후보별 원기록](../../mesher-evidence/2026-12-02/cavity-repair/candidate-63.json.gz)을 재실행하기 위한 출발점이다. 새 코드에서 원인이 같다고 가정하지 않는다. 작은 CAD와 큰 공식 Tet를 구분해 먼저 원 CAD를 직접 메싱한다. MAMBO는 카탈로그상 Apache 2.0, GrabCAD·ABC·DLR은 각 원출처 조건을 따른다. 전체 데이터가 동일한 공개 라이선스라고 취급하지 않는다.

## 2. HexMe 밖의 실제 파일과 저자 결과

| 원 연구·예제 | 지금 접근 가능한 정확한 입력·출력 | 알고리즘과 REA의 남은 구현 |
|---|---|---|
| **HexDom — rockerarm, mountwithhole** | 저자 저장소의 원 표면 [rockerarm.k][rockerin], [mountwithhole.k][mountin]와 준비된 polycube가 있다. 공식 최종 [rockerarm_improve.vtk][rockerout], [mountwithhole_improve.vtk][mountout]를 실제로 읽어 각각 VTK type 12 셀 **3,840개, 3,712개**를 확인했다. | [HexDom][hexdom]은 표면 분할→polycube→Hex·Prism·Tet 생성→품질 개선의 단계별 도구다. `.k` 입력은 `ELEMENT_SHELL` 표면이며 원 STEP가 아니다. 준비된 polycube와 작업자 개입을 포함해 비교해야 한다. REA에는 이 파이프라인이 없다. 셀 형식 확인만으로 전체 영역 보존·최저 품질을 합격 처리하지 않는다. BSD-3-Clause. |
| **marchinghex — CAD0, CAD1, CAD2** | 저자 [CAD0.mesh][cad0], [CAD1.mesh][cad1], [CAD2.mesh][cad2]가 있다. CAD0의 공식 생성 명령과 결과 그림은 [README][marching]에 있다. 이 세 입력에 대응하는 완성 Hex 배열 파일은 확인하지 못했다. 제조사나 실제 부품의 원 CAD 출처도 미확인이다. | 규칙 Hex 격자와 Tet 영역을 받아 Dhondt cut 및 분할·경계 이동으로 Hex를 만든다. Tri·Edge 입력을 투영 대상으로 사용한다. 저자는 규칙 격자에서 양의 SJ를 보장하지만 경계의 완전한 일치를 보장하지 않는다고 명시한다. REA에는 이 실행기·입출력 연결이 없다. AGPL-3.0. |
| **AlgoHex — HexMe 산업형 비교** | 공식 tagged Tet는 위 링크로 확보할 수 있다. 저자 결과 [Zenodo 8211557][algodata]의 [hexmeshes+pdf.zip][algozip]은 **442,830,957바이트**, MD5 `c88e842bafed6543d8676da3e6625aa6`이다. ZIP 중앙 목록에서 내부 메시 ZIP과 `output_hexmeshes.pdf`를 확인했다. 내부 메시와 산업형 9종의 파일별 대응은 아직 확인하지 않았다. | [AlgoHex][algohex]는 국부 메시 가능 프레임장 보정→정수 격자 사상→Hex 추출이다. 저장소도 전역 메시 가능성이 없어 불완전한 출력이 생길 수 있다고 명시한다. REA의 Gmsh 방향장/HXT 재조합과 다른 방법이며, 이 파이프라인은 미구현이다. 무료 Bonmin 경로를 사용할 수 있다. 코드 AGPL-3.0, 결과 데이터 CC BY 4.0. |
| **Sandia Sheet-Based — engine, Part29** | [원 논문][sheet]에 ANSYS 제공 엔진 케이싱 224,496 Hex·내부 274,095 Hex, Part29 17,386 Hex와 과정 그림이 있다. **그 원 산업 CAD·최종 메시·실행 스크립트의 공개 다운로드는 확인하지 못했다.** | SCIRun/CUBIT에서 단순화·스윕한 메시의 시트를 삽입하고 경계를 맞춘 사례다. 논문 그림만으로 동일 입력의 자동 재현을 주장할 수 없다. REA에는 시트 삽입/삭제와 해당 산업 사례가 없다. 원 자료 확보 전에는 수치 비교 기준에 넣지 않는다. |
| **automesh — 산업 예제 목록** | [공식 industry.md][autoindustry]는 engine block·connecting rod·bracket·gear·turbine blade·heat sink·pressure vessel 모두 **Planned**이며 저장소에 없다고 명시한다. | 공개 구현이 있다는 사실과 산업 예제가 있다는 사실을 구분한다. 이 목록을 Sandia Sheet-Based의 실행 가능 예제나 REA 실증으로 인용하지 않는다. |

고정 코드 버전은 HexDom `9f76c4d7`, marchinghex `3cb2f3f8`, AlgoHex `27cd6e7e`, automesh `c54a4873`이며 아래 링크는 전체 SHA를 사용한다. 외부 코드의 조건과 모델 자체의 이용 조건은 별개다.

## 3. 구현과 다음 실험의 경계

REA에는 [Cartesian/HXT 혼합 후보와 국부 내부점 이동](cavity-repair.md), [방향장/HXT 호출](field-hxt.md), [Tet→4 Hex](../../../src/caelab_prep/reconstruction/tet_hex.py), [Tet→1 Hex·6 Wedge·3 Tet](../../pyramid-free-meshing.md)가 있다. 위의 외부 프레임장·polycube·marching·시트 알고리즘을 구현한 것으로 집계하지 않는다.

1. **HexMe9:** 같은 원 CAD와 기존 품질 하한으로 표면 생성, 초기 Tet, 전이 영역을 나눠 저장한다. 고정된 불량 경계 삼각형 때문에 Tet 품질을 달성할 수 없는 경우 CAD 곡선/면의 분할을 수정한다. 내부 연결 문제에는 HXT 논문의 작은 edge-removal 공동을 시험할 수 있다. 두 수정의 효과를 같은 이름의 시험으로 합치지 않는다. [Marot·Remacle §2–3](https://arxiv.org/abs/2008.08508)
2. **HexDom 두 부품:** 내려받은 공식 VTK부터 뒤집힘·외피·입력 표면의 대응을 검사해 유효한 비교 기준을 만든다. 그다음 저자 도구의 단계별 결과와 준비된 polycube를 재현한다. 표면 입력과 원 CAD 입력의 난이도를 동일시하지 않는다.
3. **marchinghex CAD0:** 저자 명령 `gridgenerator CAD0.mesh grid.mesh 2.`와 `marchinghex_hexmeshing grid.mesh CAD0.mesh hexmesh.mesh`를 먼저 재현한다. CAD1/2와 실제 CAD 확장은 경계 편차·특징선 손실·전체 Hex Jacobian을 확인한 뒤 진행한다. AlgoHex는 작은 공식 S5·bracket Tet부터 저자 출력 파일을 대응하고 무료 최적화기로 재현한다.

각 실험은 원 파일·단위·크기장·전처리·계산 시간/최대 메모리, 셀별 수와 Hex **체적률**, 최소 품질, 원 곡선/면 보존, 저장 메시 재열기를 함께 기록한다. 실제 솔버 응답과 Windows/GUI 통합은 별도 미완료 범위다. 외부 사례 확보나 단위 시험 통과로 전체 제품 완료를 선언하지 않는다.

[m7]: https://raw.githubusercontent.com/cgg-bern/hex-me-if-you-can/8f00f02579037cc893042f2ee2c910b20e3fb1b0/original/i07o_m7.step
[s5]: https://raw.githubusercontent.com/cgg-bern/hex-me-if-you-can/8f00f02579037cc893042f2ee2c910b20e3fb1b0/original/i12o_s5.step
[s9]: https://raw.githubusercontent.com/cgg-bern/hex-me-if-you-can/8f00f02579037cc893042f2ee2c910b20e3fb1b0/original/i16o_s9.step
[t1]: https://raw.githubusercontent.com/cgg-bern/hex-me-if-you-can/8f00f02579037cc893042f2ee2c910b20e3fb1b0/original/i26o_gc_turbo_vol1.brep
[t2]: https://raw.githubusercontent.com/cgg-bern/hex-me-if-you-can/8f00f02579037cc893042f2ee2c910b20e3fb1b0/original/i27o_gc_turbo_vol2.brep
[tire]: https://raw.githubusercontent.com/cgg-bern/hex-me-if-you-can/8f00f02579037cc893042f2ee2c910b20e3fb1b0/original/i28o_gc_tire_1218.step
[bracket]: https://raw.githubusercontent.com/cgg-bern/hex-me-if-you-can/8f00f02579037cc893042f2ee2c910b20e3fb1b0/original/i29o_bracket.step
[screw]: https://raw.githubusercontent.com/cgg-bern/hex-me-if-you-can/8f00f02579037cc893042f2ee2c910b20e3fb1b0/original/i30o_9858_screw.step
[dlr]: https://raw.githubusercontent.com/cgg-bern/hex-me-if-you-can/8f00f02579037cc893042f2ee2c910b20e3fb1b0/original/i31o_dlr_f6.brep
[m7tet]: https://hexme.algohex.eu/catalog/meshes/i07u_m7.vtk
[s5tet]: https://hexme.algohex.eu/catalog/meshes/i12u_s5.vtk
[s9tet]: https://hexme.algohex.eu/catalog/meshes/i16u_s9.vtk
[t1tet]: https://hexme.algohex.eu/catalog/meshes/i26u_gc_turbo_vol1.vtk
[t2tet]: https://hexme.algohex.eu/catalog/meshes/i27u_gc_turbo_vol2.vtk
[tiretet]: https://hexme.algohex.eu/catalog/meshes/i28u_gc_tire_1218.vtk
[brackettet]: https://hexme.algohex.eu/catalog/meshes/i29u_bracket.vtk
[screwtet]: https://hexme.algohex.eu/catalog/meshes/i30u_9858_screw.vtk
[dlrtet]: https://hexme.algohex.eu/catalog/meshes/i31u_dlr_f6.vtk
[hexdom]: https://github.com/CMU-CBML/HexDom/tree/9f76c4d7ba74c7d4ef714396166a972b61d3dc1d
[rockerin]: https://raw.githubusercontent.com/CMU-CBML/HexDom/9f76c4d7ba74c7d4ef714396166a972b61d3dc1d/1-HBECVT/example/rockerarm/rockerarm.k
[mountin]: https://raw.githubusercontent.com/CMU-CBML/HexDom/9f76c4d7ba74c7d4ef714396166a972b61d3dc1d/1-HBECVT/example/mountwithhole/mountwithhole.k
[rockerout]: https://raw.githubusercontent.com/CMU-CBML/HexDom/9f76c4d7ba74c7d4ef714396166a972b61d3dc1d/6-QUALITY/example/rockerarm/rockerarm_improve.vtk
[mountout]: https://raw.githubusercontent.com/CMU-CBML/HexDom/9f76c4d7ba74c7d4ef714396166a972b61d3dc1d/6-QUALITY/example/mountwithhole/mountwithhole_improve.vtk
[cad0]: https://raw.githubusercontent.com/fprotais/marchinghex/3cb2f3f82bfc15510bf6441604fe9e08c96c978d/meshes/CAD0.mesh
[cad1]: https://raw.githubusercontent.com/fprotais/marchinghex/3cb2f3f82bfc15510bf6441604fe9e08c96c978d/meshes/CAD1.mesh
[cad2]: https://raw.githubusercontent.com/fprotais/marchinghex/3cb2f3f82bfc15510bf6441604fe9e08c96c978d/meshes/CAD2.mesh
[marching]: https://github.com/fprotais/marchinghex/blob/3cb2f3f82bfc15510bf6441604fe9e08c96c978d/README.md
[algohex]: https://github.com/cgg-bern/AlgoHex/tree/27cd6e7e8557987f4ae79be6e2de1f92e5da9033
[algodata]: https://zenodo.org/records/8211557
[algozip]: https://zenodo.org/api/records/8211557/files/hexmeshes+pdf.zip/content
[sheet]: https://www.osti.gov/servlets/purl/1145649
[autoindustry]: https://github.com/autotwin/automesh/blob/c54a4873f657a0634f41bd0e042e624e2cee82a8/book/examples/gallery/industry.md
