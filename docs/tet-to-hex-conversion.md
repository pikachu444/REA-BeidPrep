# 저장된 사면체를 육면체로 변환한 결과

**V6 엔진 블록의155,518 Tet4를622,072 Hex8로 변환했고 전체 연결과 체적을 확인했습니다. 다만3,622개 요소가 기본 품질하한0.1에 미달합니다.** 순수 Hex 배열을 만들었다는 사실과 해석용으로 채택할 수 있다는 판단을 구분합니다. 현재 GUI·저장후보·채택 연결은 구현 중입니다.

![원래 사면체와 변환한 실제 육면체의 절단 표시](images/tet-hex-conversion/v6-tet-to-hex.png)

기존 Tet4의 모든 모서리 중점·면 중심·요소 중심을 연결해 사면체 하나를 네 개의 Hex8로 나눕니다. 공유 절점 번호로 연결된 전체 영역을 한 번에 처리하므로 부품 경계가 정합하게 유지됩니다. 서로 다른 절점 번호를 가진 독립 부품은 좌표가 같아도 합치지 않습니다. 이 구성은 [Coreform Cubit의 THex](https://coreform.com/cubit_help/latest/mesh_generation/meshing_schemes/conversion/thex.htm)에 설명된 방식이며, 새 구현은 NumPy 배열을 사용합니다. 원제품 코드를 복제하거나 외부 Cubit 실행파일을 사용하지 않았습니다.

CAD를 새로 메싱하거나 곡면에 재투영한 결과가 아닙니다. 기존 선형 Tet 외피의 형상을 유지하는 변환이며, 정렬된 구조화 Hex나 메시 품질 개선을 뜻하지 않습니다. [Cubit의 공식 안내](https://coreform.com/cubit_help/latest/mesh_generation/meshing_schemes/traditional/tetmesh.htm#using-tets-as-the-basis-of-an-unstructured-hexahedral-mesh)도 이 방식의 품질 저하 가능성을 명시합니다.

## 같은 실제 입력의 측정

2026-12-01, 저장된 V6 Tet 배열 한 조건만1thread로 변환했습니다. 원래 Tet 생성17.81초는 이전 실행이며 아래 시간에 합산하지 않았습니다.

| 항목 | 실제 결과 |
|---|---:|
| 입력 | Tet4 155,518개 / 절점40,843개 |
| 출력 | Hex8 622,072개 / 절점764,731개 |
| 원본 CAD 면·부품 소유 | 380면 / 1부품 유지 |
| 변환·기본 품질검사 | 6.812초 / 관측 최대 RSS187.5MiB |
| 압축 배열 저장 | 3.023초 |
| 별도 전체 배열 검사 | 7.537초 |
| 프로세스 전체 | 17.774초 / 관측 최대 RSS722.4MiB |
| 검사한 코너·Gauss Jacobian | 9,953,152개 전부 양수 |
| 내부 공유 사각면 | 1,774,764개, 모두 정합·반대 방향 |
| 외부 사각면 | 182,904개, 선언된 외피와 전체 일치 |
| 외피 열린 모서리 / 비다양체 | 0 / 0 |
| 원래 선형 메시와 체적 차이 | 전체 합은 표시 정밀도에서0, 부모 요소별 최대 상대차 약1.25×10⁻¹³ |
| 원래 CAD 대비 체적 차이 | 약0.1135%, 원래 Tet 외피의 근사 오차를 유지 |

RSS는 프로세스와 자식의 관측 합계이며 정확한 물리메모리 상한이 아닙니다. 전체 검사 중에는 독립 계산을 위해 큰 배열을 추가로 보유하므로 변환 단계보다 메모리가 높습니다. GUI 표시·채택·저장 프로젝트·솔버 실행 비용은 이 표에 포함하지 않았습니다.

후속 검토에서 큰 전역좌표의 반올림을 구분하도록 체적 검사를 보강했습니다. 정상적인10만 단위 좌표 이동은 허용하고, 실제 형상 변화가 기존 상대 체적 기준1e-9를 넘으면 원점을 가까이 옮기도록 거부합니다. 생성 좌표·연결·Jacobian 계산은 바뀌지 않았으며, 위6.812초는 이 추가 검사 전의 보존 측정입니다. 같은 대형 변환을 시간 수치를 바꾸려고 반복하지 않았습니다.

## 품질과 사용 한계

![전체 Hex의 최소 scaled Jacobian 분포](images/tet-hex-conversion/v6-hex-quality.png)

| 지표 | 결과 |
|---|---:|
| 최소 scaled Jacobian | 0.015753 |
| 하위1% / 하위5% / 중앙값 | 0.143615 / 0.237189 / 0.507233 |
| scaled Jacobian <0.1 | 3,622개 |
| scaled Jacobian <0.2 | 14,682개 |

변환으로 요소 수가4배, 절점 수는 약18.7배가 됐습니다. 기존 Tet의 좋지 않은 형상을 자동으로 고치는 과정이 없으므로, 이 결과를 계산 정확도나 속도 향상으로 표현하지 않습니다. 기본 품질 기준을 낮추거나 불량 요소를 삭제해 채택을 허용하지 않습니다.

작은 비직교2-Tet 제어 사례에서는 공유면3개, 내부면 방향, 전체 외피와 부품 표식을 독립 확인했습니다. 별도 유한요소 적분으로 내부3절점의9자유도를 풀어 선형 탄성 변위·변형률·응력·에너지를 대조했습니다. 이는 변환과 연결의 작은 패치 검사이며 복잡 V6의 실제 하중 해석이나 비선형·접촉 검증이 아닙니다.

## 중단 후 재사용

원본 Tet 배열과 변환 NPZ를 함께 보존합니다. 표·그림은 아래와 같이 저장된 배열에서만 다시 만들 수 있으며 메셔나 변환을 호출하지 않습니다.

```bash
python scripts/reconstruction/render_tet_hex_comparison.py \
  --source-tet /path/to/v6_engine_block--tet.npz \
  --converted /path/to/v6_engine_block--tet4-to-hex8.npz \
  --measurements /path/to/result.json \
  --supervisor /path/to/supervisor.json \
  --output docs/images/tet-hex-conversion
```

[측정 요약](images/tet-hex-conversion/measurements.json) · [전체 복잡 CAD 옵션 비교](complex-meshing-comparison.md) · [인계·보관 위치](../HANDOFF.md)
