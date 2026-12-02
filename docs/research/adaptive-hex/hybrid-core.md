# CAD 경계를 보존하는 적응형 혼합 Hex 코어

STEP/BREP 단일 솔리드와 어셈블리, 저장한 Netgen 삼각 경계에서 같은 코어 선택기를 쓴다. 사용자가 지정한 코어 간격 단위는 CAD 좌표 단위다. Qt에서 **형상에 맞춰 코어 방향과 간격 조정**이 기본으로 켜진다. 새 단일 CAD는 제품의 적응형 혼합 선택기에서 이 방법과 HXT 결과를 비교한다. 양수 안전 여유, 공유 어셈블리 면, 저장된 삼각 경계에는 해당 경계를 인증하는 경로가 쓰인다. Python에서 코어 방법을 직접 실행하려면 `generate_hybrid_hex_core`, `generate_hybrid_assembly`, `generate_hybrid_from_netgen_boundary`에 `adaptive_core=True`를 준다. 기존 고정 간격 호출은 `False`다. [서비스](../../../src/caelab_prep/application/hybrid_hex_core.py) · [프레임 선택](../../../src/caelab_prep/adapters/hybrid_core_frames.py) · [인증 및 재시도](../../../src/caelab_prep/adapters/hybrid_hex_core_worker.py)

## 방법과 근거

1. 원 경계 삼각형의 균일 면적 분포에서 무게중심과 공분산을 적분한다. 넓이 (A), 무게중심을 뺀 꼭짓점 (p_i), (s=\sum_i p_i)인 삼각형의 이차 모멘트는 (A(\sum_i p_i p_i^T+ss^T)/12)이다. 삼각형이 작게 분할된 부분에도 총면적에 해당하는 가중치만 들어간다. 공분산 고유축은 OBBTree의 면적 가중 경계 프레임을 따른다. [Gottschalk·Lin·Manocha, 1996, OBB 좌표계 구성](https://www.cs.cornell.edu/courses/cs667/2005sp/readings/gottschalk96.pdf)
2. 전역 축과 공분산 주축에 더해 넓은 평면의 법선 쌍으로 오른손 좌표계를 만든다. 각 후보에서 삼각형 단위법선과 가장 가까운 축의 내적 절댓값의 네제곱을 면적에 따라 합산하고, 외접 상자 부피 증가의 세제곱근으로 나눈다. 동일한 격자에 해당하는 축 교환·부호 반전은 한 번만 평가한다. Bernard 등의 논문은 경계에 맞춘 방향으로 점을 놓는 원리를 제공한다. 이 코어에서 한 솔리드에는 하나의 일정한 좌표계가 적용된다. 논문의 국부 프레임 평활화와 인접 Tet 재조합은 공간적으로 방향이 변하는 다른 알고리즘이다. [Bernard 등, CAD 72, 2016](https://doi.org/10.1016/j.cad.2015.10.003) · [저자 공개 본문](https://orbi.uliege.be/bitstream/2268/208909/1/paper_cad.pdf)
3. 피치 (h)의 격자 중심을 외접 상자 각 끝에서 $\sqrt{3}h/2+\text{margin}+\text{kernel tolerance}$만큼 떨어진 범위에 대칭 배치한다. 각 중심에 대해 원래 세계좌표에서 CAD 내부 및 인접 원 CAD 면까지의 거리를 검사한다. 원 경계 삼각형까지의 정확한 거리와 사면각 합에 의한 내부 판정으로 곡면의 평면 근사도 검사한다. 이 공 안에 정육면체의 여덟 꼭짓점과 피라미드 꼭짓점이 모두 들어간다. [코어 기하](../../../src/caelab_prep/adapters/hybrid_hex_core_geometry.py) · [Gmsh 4.15.2 참조](https://gmsh.info/doc/texinfo/gmsh.html#gmsh_002fmodel_002focc_002fgetDistance)
4. 요청 간격으로 코어가 없거나 Tet 환형 구역의 품질이 부족하면 작은 간격, 두께 추정값 $2V/A$에 비례한 간격, 원래 직교 격자 및 층 위치 변경을 최대 다섯 가지로 제한해 순차 검토한다. (V)와 (A)는 구멍·내부 표면을 포함한 원 삼각 외피의 재료 체적과 총면적이다. 넓은 얇은 판에서는 $2V/A$가 판 두께에 접근한다. 각 후보는 최대 100,000개 격자 칸과 공통 작업 시간·취소 제한을 따른다. Netgen과 Gmsh가 별도 프로세스인 저장 경계 경로는 원 CAD가 있을 때 대안 하나를 미리 인증하고, 원 절점을 공유해 추가 내부 절점만 저장한다.
5. 각 Hex8 외곽의 사각면에 Pyramid5를 정합시키고 삼각형 공동을 Tet4로 채운다. 원래 고정된 삼각형/절점, 양쪽 방향의 면 소유 관계, 원 CAD 체적 대비 편차, Gmsh 요소별 최소 Jacobian·Tet SICN 한계와 MSH 재개방을 검사한다. `core_audit.attempts`는 시도별 방향, 실제 피치, 방식, 기하 인증 결과와 채움 결과를 담는다. 순수 Tet 대체는 명시적으로 허용했을 때 모든 혼합 시도가 거절된 후에만 사용하며 Hex 체적 분율이 0으로 기록된다. [Gmsh 요소 품질 정의](https://gmsh.info/doc/texinfo/gmsh.html#gmsh_002fmodel_002fmesh_002fgetElementQualities)

일부 STEP은 동일 트림 면·곡선·꼭짓점을 솔리드 경계와 독립 표현으로 같이 담는다. 원본의 각 독립 점에 동등한 경계 꼭짓점이 하나뿐인지 확인한 후 곡선과 면을 차례로 검증한다. 후보의 경계 자식이 전부 대응하고 OCCT Boolean Common의 길이·면적이 양쪽 트림 전체에 대해 상대 허용오차 $10^{-9}$ 이내여야 같은 형상으로 인정한다. 점과 외접 상자의 좌표 허용오차는 $10^{-7}$ CAD 단위와 최대 절대 좌표에서 64 ULP 중 큰 값이다. `source_boundary_aliases`에 원 태그·이름과 경계 태그를 저장한다. 대응이 불완전하거나 모호하면 원 CAD 소유권 오류를 낸다. [CAD 별칭 인증](../../../src/caelab_prep/adapters/hybrid_cad_ownership.py) · [OCC 교집합 API](https://gmsh.info/doc/texinfo/gmsh.html#gmsh_002fmodel_002focc_002fintersect)

## Gmsh 4.15.2 실측

공개 개발용 3종의 원본 STEP에서 동일한 세계좌표 외접 상자 대각선 (D)를 구해 코어 피치 (D/12), 외피 크기 (D/20)을 적용했다. 회전 대조군에는 회전 전후 정확히 같은 물리 피치 1.25 mm와 외피 크기 0.8 mm를 적용했다. 두 방법 모두 Tet4 대체를 끄고 scaled Jacobian 0.025, Tet SICN 0.08, 허용 상대 체적 오차 3%, 작업 제한 120초를 적용했다. 표의 Hex 비율은 전체 요소 부피 합에 대한 Hex8 부피 합이다. 회전은 축 (1, 2, 3) 기준 0.68 rad다. 단일 실행 벽시계 시간 및 50 ms마다 표본화한 벤치마크 프로세스와 하위 프로세스 합산 최대 RSS를 기록했다.

| 원 CAD | 고정 Hex 부피 | 적응 Hex 부피 | 적응 Hex8 / Pyramid5 / Tet4 | 최소 scaled Jacobian / Tet SICN | 고정 / 적응 시간, 초 | 고정 / 적응 RSS, MiB |
|---|---:|---:|---:|---:|---:|---:|
| HexMe s11 cube/cylinder | 35.85% | 39.28% | 80 / 128 / 3,724 | 0.1163 / 0.3523 | 0.783 / 0.799 | 159 / 167 |
| HexMe n10 quarter torus/cylinder | 소유권 거절 | 16.62% | 16 / 50 / 5,547 | 0.0446 / 0.2986 | 0.161 / 1.013 | 154 / 175 |
| HexMe i11 산업 부품 | 코어 없음 | 16.76% | 176 / 496 / 8,972 | 0.0296 / 0.0888 | 0.519 / 3.439 | 165 / 184 |
| 15 × 5 × 4 mm 직육면체 | 13.02% | 42.97% | 66 / 122 / 2,718 | 0.1521 / 0.3341 | 0.504 / 0.499 | 168 / 167 |
| 같은 직육면체 회전 | 23.44% | 42.97% | 66 / 122 / 2,698 | 0.1743 / 0.3596 | 0.762 / 0.519 | 168 / 166 |
| 10 × 6 × 0.6 mm 판 | 코어 없음 | 40.79% | 756 / 1,626 / 11,532 | 0.0291 / 0.1180 | 0.212 / 2.023 | 157 / 214 |
| 같은 판 회전 | 코어 없음 | 40.79% | 756 / 1,626 / 11,561 | 0.0301 / 0.1311 | 0.224 / 2.272 | 171 / 217 |

n10의 독립 표현 119개는 점 63개, 곡선 48개, 면 8개였다. i11은 부피/면적 재시도로 피치 6.4816 mm를 선택했으며 CAD 대비 체적 오차는 0.191%였다. 두 판은 코어 피치 0.2688 mm로 한 층을 생성했다. 코어가 1–2층이고 안쪽 고정 삼각면이 외피보다 많은 경우 Gmsh Delaunay를 먼저, HXT를 다음에 시도한다. 동일한 원 경계와 코어에서 HXT 우선 시 12.61초·12.39초였던 전체 소요 시간이 Delaunay 우선 시 2.02초·2.27초였다. 두 알고리즘 모두 사용자가 요청한 요소 품질을 통과해야 한다. [입력 해시·후보 단계·측정 원값](hybrid-core-results.json) · [HexMe 자료와 이용조건](README.md)

```sh
PYTHONPATH=src OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python scripts/benchmark_adaptive_hybrid.py \
  --rigid-controls --output /tmp/hybrid-comparison \
  hexme-upstream/original/s11o_cube_cyl.stp \
  hexme-upstream/original/n10o_qtorus_cyl.step \
  hexme-upstream/original/i11o_s1.step
```

같은 Qt 창에서 자동 위상을 유지하면서 실제 단일 브래킷 STEP을 생성한 후 7부품 볼트 어셈블리 STEP으로 바꾸었다. 브래킷은 20,196개 요소를 6.42초에, 어셈블리는 Hex8 2,898개·Pyramid5 6,532개·Tet4 102,850개를 43.38초에 생성하고 MSH를 재개방했다. 어셈블리의 일곱 부품 각각에 Hex8이 들어갔다. 이 측정은 3D 뷰포트를 끈 실제 Qt 대화상자에서 수행했다. [부품별 요소 수와 해시](hybrid-core-results.json)

여기서 비교한 수치는 한 솔리드에 한 프레임을 선택하는 Cartesian 코어의 결과다. 부품 내부에서 방향이 계속 변하거나 얇은 가지가 이어지면 코어 피복률이 작아질 수 있다. i11에서는 clearance를 통과한 후보 중 주 연결 성분에 속한 176개를 채웠고 분리된 25개는 제외했다. 그 25개의 산술적 부피 합은 전체의 2.38%로, 여러 내부 공동을 정합시킬 때 얻을 수 있는 증가분의 상한이다. 실제 해석 오차나 선형 시스템 조건수는 이 요소 품질 검사와 별도 측정량이다.
