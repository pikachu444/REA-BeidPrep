# Pyramid5 native 해석 차단의 소스 원인

2026-12-01 · OpenCourant `latest-20261011`에 대한 후속 조사입니다. **Pyramid5가 포함된 Hybrid 후보의 native 채택·내보내기 차단을 유지합니다.** 설정 변경으로 해결되지 않았고 솔버 수정본을 만들거나 배포하지 않았습니다. 원래 [실행 기록](../tests/data/solver_gates/generated_mixed_pyramid_20261011.json)은 그대로 두고 [후속 수치·입력 해시·소스 위치](../tests/data/solver_gates/generated_mixed_pyramid_source_20261201.json)를 분리했습니다.

Hybrid의 `mesh.msh`와 후보 패키지는 Hex8·Pyramid5·Tet4의 실제 연결과 소유 관계를 보존하는 중립 메시입니다. 이 파일을 생성·검토·보관할 수 있다는 사실은 OpenCourant에서 혼합 요소를 해석할 수 있다는 뜻이 아닙니다. 5절점 Pyramid를 서로 다른 8절점 Hex라고 표시하거나, 요소를 삭제하거나, 출력 모델을 Tet으로 바꾸지 않았습니다.

## 확인한 물리량

기존 Pyramid 단독·Hex/Pyramid/Tet 연결·아핀 변환한 연결 모델의 인장/전단 6조건은 저장된 원시 입력·Starter 출력·시간이력으로 다시 계산했습니다. 솔버를 다시 실행하지 않았습니다. 같은 바이너리 해시는 원래 기록과 일치했습니다.

| 물리량 | 실제 기하·독립 계산 | native 결과 |
|---|---:|---:|
| 단독 Pyramid의 초기 체적 | 1/3 mm³ | TH `VOL`: 3/16 mm³ |
| 총질량 | 2.6×10⁻⁹ Mg | 일치 |
| 총 내부에너지 | 선형 탄성 아핀 해의 값 | 기존 2×10⁻⁴ 상대 허용오차 안 |
| 8개 적분점 응력 | 아핀 해의 응력 | 기존 허용오차 안 |
| 요소 평균 응력 | 적분점과 같은 균일 응력 | 약 4/3배 |
| 요소 내부에너지 밀도 | 총에너지/실제 초기 체적 | 약 4/3배 |
| 단독 Pyramid의 초기 무게중심 | (0.5, 0.5, 0.25) mm | (0.5, 0.5, 0.5) mm |

연결 모델에서도 질량중심이 틀립니다. 직교 연결 모델의 z는 실제 −0.253571429 mm에 대해 −0.196428571 mm입니다. 아핀 변환한 연결 모델의 실제 중심은 (0.586428571, 0.431785714, −0.431071429) mm이고, Starter는 (0.597857143, 0.4375, −0.333928571) mm를 출력합니다.

독립 검산은 원래 BRICK 형상함수와 좌표의 3×3×3 Gauss 적분으로 체적·첫 체적 모멘트·절점 형상함수 적분을 구했습니다. 원래 Tet4는 선형 사면체의 닫힌 식을 사용했습니다. 새로운 해석 요소를 만들지 않았습니다. 변형 체적은 원시 TH 절점 변위로 좌표를 갱신한 뒤 다시 적분했습니다.

## 소스에서 확인한 연결

대상 commit은 `cb760c206e346eff12161a2268b134ef9d48a4ef`입니다. 아래 함수명과 호출은 해당 고정판을 기준으로 합니다.

1. Starter의 [S8ZINIT3](https://github.com/OpenCourant/OpenCourant/blob/cb760c206e346eff12161a2268b134ef9d48a4ef/starter/source/elements/solid/solide8z/s8zinit3.F)는 [S8ZDERIC3](https://github.com/OpenCourant/OpenCourant/blob/cb760c206e346eff12161a2268b134ef9d48a4ef/starter/source/elements/solid/solide8z/s8zderi3.F)를 호출해 중심 Jacobian으로 구한 체적을 `GBUF%VOL`에 둡니다. 반복 apex Pyramid에서는 1/4이며, 8점 적분체적 1/3과 다릅니다.
2. 초기 평균 [SVALUE0](https://github.com/OpenCourant/OpenCourant/blob/cb760c206e346eff12161a2268b134ef9d48a4ef/starter/source/elements/thickshell/solidec/scinit3.F)와 Engine의 [S8EFMOY3](https://github.com/OpenCourant/OpenCourant/blob/cb760c206e346eff12161a2268b134ef9d48a4ef/engine/source/elements/solid/solide8e/s8efmoy3.F)는 적분점 체적을 전역 체적으로 나눠 합칩니다. Engine의 분모도 [S8EDERIC3](https://github.com/OpenCourant/OpenCourant/blob/cb760c206e346eff12161a2268b134ef9d48a4ef/engine/source/elements/solid/solide8e/s8ederic3.F)가 구한 중심 체적입니다. 균일 응력·밀도의 합계 가중치가 `(1/3)/(1/4)=4/3`이 됩니다.
3. [THSOL](https://github.com/OpenCourant/OpenCourant/blob/cb760c206e346eff12161a2268b134ef9d48a4ef/engine/source/output/th/thsol.F)의 Lagrange 체적 출력은 초기 `GBUF%VOL × 초기 재료밀도 / 평균밀도`입니다. 따라서 초기 출력은 `(1/4)/(4/3)=3/16`이며 실제 체적의 9/16입니다. 단순 CSV 열 해석 문제가 아닙니다.
4. [SMASS3](https://github.com/OpenCourant/OpenCourant/blob/cb760c206e346eff12161a2268b134ef9d48a4ef/starter/source/elements/solid/solide/smass3.F)는 평균밀도×중심체적으로 총질량을 만들기 때문에 위 두 오차가 총질량에서는 상쇄됩니다. 각 BRICK corner에 같은 질량을 배분하므로 네 번 반복된 apex는 총질량의 1/2를 받습니다. 동일 형상함수의 정확한 질량 적분에서 apex 몫은 1/4입니다. 기존 Starter의 잘못된 무게중심과 일치합니다.
5. [SBILAN](https://github.com/OpenCourant/OpenCourant/blob/cb760c206e346eff12161a2268b134ef9d48a4ef/engine/source/elements/solid/solide/sbilan.F)도 에너지 밀도×저장 체적을 사용합니다. 총에너지가 맞았다는 사실만으로 평균장·질량 분포가 맞다고 판단할 수 없습니다.

## 공식 설정 대안의 실제 실행

[BRICK 매뉴얼](https://help.altair.com/hwsolvers/rad/topics/solvers/rad/brick_starter_r.htm)은 절점 반복에 의한 퇴화 요소를 허용합니다. [TH/BRIC](https://help.altair.com/hwsolvers/rad/topics/solvers/rad/th_bric_starter_r.htm)는 다중 적분점 응력을 평균값으로, `IE`를 초기 체적당 내부에너지로, `VOL`을 체적으로 정의합니다. 관측한 계수는 그 출력 정의와 맞지 않습니다.

[SOLID 속성](https://help.altair.com/hwsolvers/rad/topics/solvers/rad/prop_type14_solid_starter_r.htm)과 [DEF_SOLID](https://help.altair.com/hwsolvers/rad/topics/solvers/rad/def_solid_starter_r.htm)에 근거해 두 대안만 조사했습니다. 각각 단독 Pyramid의 같은 인장/전단 입력으로 실행했습니다.

| 설정 | 실행 | 결과 |
|---|---|---|
| Isolid17, Icpre3, Iframe1, Ismstr4 | 2조건, 오류·경고 0 | 평균응력 약 4/3, 밀도 약 4/3, VOL 9/16, 중심 z=0.5 유지 |
| Isolid18, Icpre3, Iframe2, Ismstr0 → 자동2 | 2조건, 오류·경고 0 | 같은 오차 유지 |

두 대안 모두 총질량·총에너지·8점 응력은 기존 허용오차 안입니다. 최초 Isolid18/Ismstr4 시도는 추천 Ismstr2를 안내하는 경고 1574가 나왔으며, 정상 4조건에 포함하지 않고 원시 자료를 남겼습니다. `Imas` 옵션은 매뉴얼상 Tet4/Tet10 대상이므로 Pyramid의 반복 corner 질량 배분을 고치는 설정으로 사용할 수 없습니다. 공식 [Solid Elements 안내](https://help.altair.com/hwsolvers/rad/topics/solvers/rad/solid_elements_r.htm)도 퇴화 요소의 질량 분포에 주의하도록 설명합니다.

## 수정 범위와 비용 판단

앱 writer의 속성값 또는 TH 요청 하나를 바꿔 고치는 방법은 확인되지 않았습니다. 출력에 3/4 같은 보정계수를 곱해 native 지원을 열지 않습니다. 전체 동역학에서 사용하는 질량 분포와 내부 평균 상태까지 검토해야 합니다.

| 작업 | 필요한 수정·검증 | 비용 판단 |
|---|---|---|
| 평균장·체적 수정 | 중심 Jacobian과 적분체적을 분리하고 초기/현재 평균의 정규화를 맞춤. `GBUF`를 사용하는 에너지·밀도·압력·시간간격·출력을 함께 확인 | 중간 이상. TH writer만 수정하는 범위가 아님 |
| 질량 분포 수정 | 반복 corner를 합친 실제 절점에 형상함수 적분에 따른 질량을 조립하고 `MSS`, nodal mass, part 첫 모멘트와 병렬 합산을 일치시킴 | 높음. 총질량 보존 외에도 동적 응답·시간간격 검증 필요 |
| 제품 지원 연결 | 별도 검증된 solver 버전 프로필, 명시적 Pyramid native 매핑, 조건 DOF·저장/재열기·결과 읽기와 Linux/Windows 배포 확인 | 별도 구현 작업. 기존 지원표의 type7 추가만으로 끝나지 않음 |

첫 수정 후보는 충분히 좁혀졌지만 이번에는 솔버 전체를 빌드하지 않았습니다. 현재 환경에는 Fortran 컴파일러가 없고, 확보된 바이너리는 변경하지 않았습니다. 소스 수정 후에는 이 작은 아핀 패치에서 질량·첫 모멘트·에너지·평균/적분점 응력·체적을 모두 통과시키고, 변형된 Pyramid·회전·자유 동적 응답·혼합 접합부로 확인을 넓혀야 합니다. 접촉·비선형 재료·Windows는 이번 조사에서 확인하지 않았습니다.

## 재현

보존 자료 재검산은 솔버를 실행하지 않습니다.

```bash
python scripts/reconstruction/audit_pyramid_solver_recordings.py \
  --recordings /path/to/hex-solver-probe/pytest-results \
  --options /path/to/pyramid-native-diagnostic \
  --output /path/to/new-audit
```

필요할 때만 4개의 설정 대안을 다시 실행합니다. 일치하는 입력과 정상 종료 자료가 이미 있는 출력 폴더에서는 이를 재사용합니다.

```bash
PYTHONPATH=src python scripts/reconstruction/probe_pyramid_solver_options.py \
  --installation /path/to/OpenCourant \
  --output /path/to/options
```

[물리 회귀](../tests/test_generated_mixed_solver.py)는 기존 공유 6패치에 체적·무게중심·에너지 밀도 검사를 추가했습니다. 추가 검사 때문에 솔버 실행 수가 늘지는 않습니다. 기존 raw를 재생한 결과는 **7 passed, 27 strict physical xfailed**이며, solver 환경변수를 지정하지 않은 검사에서는 **1 passed, 33 skipped**입니다. 오류·파싱 실패를 물리적 예상 실패로 처리하지 않습니다. 이는 해결을 뜻하는 통과 수가 아니라 유지 중인 차단 원인을 자동으로 확인한 결과입니다.
