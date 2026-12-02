# 단일 CAD 솔리드의 방향장 기반 Hex 하이브리드

STEP/BREP를 읽어 Hex8·Pyramid5·Tet4만 포함하는 정합 MSH 4.1 패키지를 만든다. 사용자는 CAD Hybrid에서 자동 선택을 고르거나 Python 서비스에 CAD와 목표 길이를 준다. 다른 형상을 넣어도 같은 적응 규칙이 적용된다. 고정된 입력 삼각면, 다중 솔리드 인터페이스는 해당 전용 메싱 경로에서 처리한다.

## 구현 근거

- Gmsh 4.15.2에서 알고리즘 9와 3차원 재조합을 함께 쓰면 경계에서 프레임과 크기장을 구하고 여섯 방향에 새 점을 시도한다. 기본 분기는 FIFO·RTree를 쓰는 `Filler::treat_region`이다. HXTCombine은 이어서 기존 사면체를 공유하는 헥사 후보를 열거하고, 서로 양립하는 후보를 품질 순으로 고른다. 기여 패키지의 라이선스와 버전을 고정했다. [Baudouin 등, 2014](https://doi.org/10.1186/2213-7467-1-8) · [Pellerin 등, 2018](https://doi.org/10.1016/j.cad.2018.05.004) · [실제 분기](https://gitlab.onelab.info/gmsh/gmsh/-/blob/657c8e915f60405e6cad0c8ec7faf812bfff1a60/src/mesh/Generator.cpp#L824) · [프런트 구현](https://gitlab.onelab.info/gmsh/gmsh/-/blob/657c8e915f60405e6cad0c8ec7faf812bfff1a60/contrib/domhex/simple3D.cpp#L293) · [후보 선택 및 전이면](https://gitlab.onelab.info/gmsh/gmsh/-/blob/657c8e915f60405e6cad0c8ec7faf812bfff1a60/src/mesh/meshCombine3D.cpp#L90) · [라이선스와 관련 연구](sources.json)
- Gmsh는 내부 사각형의 반대쪽에 삼각형 둘이 있으면 MSH 타입 140을 둔다. REA는 실제 전이 요소에서 대각선을 읽고 원래 Hex를 중심 Hex와 여섯 원뿔대로 나눈다. 일반 사각면 쪽은 Hex로 보존하고, 지정된 대각선을 받는 원뿔대 쪽은 각 면과 내부점으로 Pyramid/Tet를 만든다. 중심이 휘어진 면 가까이에 놓이면 해당 면 지지 평면으로부터 최소 거리를 최대화하는 선형계획으로 옮긴다. 셀 품질을 보고 중심 Hex의 선형 축척을 0.50, 0.27 순으로 줄인다. 그래도 얇은 전이가 생기면 원래 셀의 두께를 모두 쓴다. 기본 형상 변환은 각 실제 인터페이스마다 시행한다. [전이 템플릿](../../../src/caelab_prep/adapters/field_hex_transition.py)
- 최초 요청된 길이에 대해 품질·곡면 근사·소유권을 검사한다. 메싱 또는 품질 문제가 있으면 목표 길이를 최초의 0.8, 0.64, 0.5배로 단계적으로 줄인다. 모든 표면의 삼각·사각 요소 번호와 방향, 점·곡선·면 분류를 보존한다. 독립 형상 표현은 원 솔리드에서 같은 잘린 형상임을 증명할 수 있을 때 대응을 기록한다. 면에 붙지 않는 자유점이나 자유곡선은 입력 오류를 반환한다. 공유면마다 두 부피 요소의 순환 방향이 반대인지 검사한다. 적분한 부피는 휘어진 양선형 사각면을 포함한 외피 체적과 상대 허용오차 1e-8 이내여야 한다. [생성 및 기록](../../../src/caelab_prep/adapters/field_hex_worker.py) · [제품 서비스와 재열기](../../../src/caelab_prep/application/field_hex.py)
- 원래 Pellerin의 셀 조합 알고리즘은 Gmsh의 GPL-2.0-or-later 및 명시된 조합 예외를 따르는 설치형 SDK를 사용한다. 이 저장소의 신규 구현은 전이면 치환, 적응, CAD 자산 보관·검증과 제품 연결이다. 별도 AGPL-3.0 구현인 AlgoHex의 정수 격자 매핑은 이 경로에 포함하지 않았다. [Gmsh 라이선스](https://gitlab.onelab.info/gmsh/gmsh/-/blob/657c8e915f60405e6cad0c8ec7faf812bfff1a60/LICENSE.txt) · [HXT의 GPL-2.0-or-later 및 Gmsh 조합 예외](https://gitlab.onelab.info/gmsh/gmsh/-/blob/657c8e915f60405e6cad0c8ec7faf812bfff1a60/contrib/hxt/LICENSE.txt) · [AlgoHex 라이선스](https://github.com/cgg-bern/AlgoHex/blob/27cd6e7e8557987f4ae79be6e2de1f92e5da9033/LICENSE)

## HexMe 원 CAD 실측

입력 6종(개발 3, 보류 3)은 실험 전에 정했다. 최초 길이는 원 CAD 최대 축 길이/8, 코너 SJ 하한 0.025, Tet SICN 하한 0.08, CAD 상대 체적 허용오차 3%이다. 각 산출물의 모든 물리 셀과 CAD 요소를 SDK에서 다시 열고, 제품 계층에서도 다시 읽었다. 스레드 1개와 난수 시드 1을 지정했다. 표의 시간은 생성 서비스와 두 번째 제품 경로 재열기를 포함한다. [모델과 이용 조건](hexme-samples.json) · [측정값과 메시 해시](../../mesher-evidence/2026-12-02/field-hxt-hexme.json) · [별도 검산](../../mesher-evidence/2026-12-02/independent-hexme/)

| CAD | 구분 | Hex8 / Pyramid5 / Tet4 | Hex 체적률 | CAD 체적 오차 | 생성·재열기 |
|---|---|---:|---:|---:|---:|
| Cube-cylinder | 개발 | 354 / 1185 / 1048 | 27.36% | 0.86% | 2.38 s |
| Quarter torus-cylinder | 개발 | 168 / 879 / 879 | 16.23% | 1.40% | 2.61 s |
| Industrial S1 | 개발 | 373 / 1154 / 1121 | 32.67% | 0.50% | 3.22 s |
| Bridge | 보류 | 305 / 933 / 814 | 30.18% | 0.51% | 2.73 s |
| Limit cycle | 보류 | 299 / 1180 / 1127 | 24.03% | 0.13% | 3.39 s |
| Industrial M1 | 보류 | 128 / 920 / 2177 | 6.34% | 1.67% | 4.34 s |

같은 설정으로 독립 프로세스에서 재실행한 결과도 여섯 가지 모두 통과했다. 두 산업 형상은 MSH 해시가 완전히 같았고 네 형상에서 헥사 체적률은 0.26~3.78%p 달랐다. Gmsh의 네이티브 구현은 포인터 순서로 경계점을 큐에 넣고 품질 동률 조합을 엄격히 정렬하지 않아 정확한 동일 연결을 보장하지 않는다. 재실행에서 네이티브 프런트가 삽입한 점 수는 표 순서대로 69, 26, 0, 43, 10, 0이었다. 두 산업 형상에서 Hex를 만든 기여는 원래 Tet의 HXT 재조합이었다. [두 실행의 해시와 실측](../../mesher-evidence/2026-12-02/field-hxt-repeat.json)

## 실제 혼합 요소로 푼 Poisson 문제

저장된 MSH 해시를 대조하고 내보낸 모든 Hex8·Pyramid5·Tet4에 단위 확산계수인 스칼라 Poisson 방정식 $-\Delta u=f$를 조립했다. $L$은 메시 최대 축 길이, $p=(x-c)/L$에서 $c$는 메시 바운딩박스 중심이다. 두 해는 $u_1=0.43p_x-0.31p_y+0.28p_z$와 $u_2=p_x^2+0.7p_y^2+0.5p_z^2$이다. 모든 외면 절점에 정확해를 지정하고 각각 $f=0$과 $f=-4.4/L^2$를 부여했다. Gmsh 기준요소의 1차 형상함수로 강성·하중을 Gauss7에서 직접 조립하고 내부 미지수를 SuperLU로 풀었다. 수치해와 정확해의 차이는 Gauss9와 Gauss11에서 체적 적분했다. 표는 $\|u_h-u\|_{L^2}/\|u\|_{L^2}$다. [풀이 코드](../../../scripts/reconstruction/verify_field_hex_poisson.py) · [전체 자유도·잔차와 오류](../../mesher-evidence/2026-12-02/field-hxt-poisson.json) · [Gmsh 기준요소 함수](https://gmsh.info/doc/texinfo/#Namespace-gmsh_002fmodel_002fmesh)

| CAD | 총 / 내부 자유도 | 선형장 상대 L² | 이차장 상대 L² |
|---|---:|---:|---:|
| Cube-cylinder | 1236 / 982 | 3.70e-14 | 4.135% |
| Quarter torus-cylinder | 844 / 596 | 8.70e-15 | 3.278% |
| Industrial S1 | 1360 / 912 | 5.37e-15 | 2.421% |
| Bridge | 1026 / 793 | 2.34e-14 | 2.824% |
| Limit cycle | 1260 / 856 | 6.10e-15 | 2.341% |
| Industrial M1 | 1256 / 548 | 4.45e-15 | 2.647% |

이차장 오차의 Gauss9→Gauss11 변화는 최대 5.41e-14, 전역 방정식의 정규화 잔차는 최대 3.34e-16이었다. 이 수치는 표에 있는 스칼라장, 크기와 경계조건에 해당한다. 충돌, 응력 집중, 비선형 재료의 정확도는 해당 하중·재료로 평가해야 한다.

Gmsh MSH와 제품 NativeMesh에는 피라미드를 포함한 모든 표준 요소가 남는다. 저장된 Cube-cylinder를 제품 시험의 실험적 OpenCourant 프로필 연결로 채택해 undo/redo·프로젝트 다시 열기·RAD 내보내기와 실제 연결 순서를 확인했다. 이 writer 시험의 실행파일은 테스트 대역이다. CCX 2.21과 기본 OpenCourant/OpenRadioss 프로필은 Pyramid5가 있으면 내보내기를 거부한다. [제품 솔버 프로필과 기존 실제 물리 시험](../../pyramid-native-solver-findings.md)

## 재현

```bash
python scripts/reconstruction/prepare_hexme_samples.py /tmp/hexme
python scripts/reconstruction/benchmark_field_hex.py /tmp/hexme/upstream/original /tmp/field-candidates /tmp/field-results.json
python scripts/reconstruction/verify_field_hex_poisson.py /tmp/field-candidates /tmp/field-results.json /tmp/field-poisson.json
```

출력 후보는 원 CAD 스냅샷, 요청, CAD 태그를 가진 MSH, 검증 보고서를 함께 보관한다. 재열기와 Poisson 시험은 같은 측정 기록에 들어 있는 MSH 해시를 사용한다.
