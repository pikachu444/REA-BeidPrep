# Pyramid5 native 해석 차단의 소스 원인

2026-12-01 · **기존 OpenCourant `latest-20261011`에 대한 Pyramid5 native 채택·내보내기 차단은 유지합니다.** 설정 변경으로는 해결되지 않았습니다. 후속으로 별도 소스 수정본을 실제 빌드했고, 아래의 작은 아핀·자유진동 사례에서는 질량 분포·체적·평균장을 고쳤습니다. 실험 solver를 제품 실행 창에서 명시적으로 선택하는 별도 프로필을 연결했습니다. 생성 메시의 채택·저장 연결은 아직 작업 중이며 solver 바이너리를 제품에 배포하지 않습니다. 원래 [실행 기록](../tests/data/solver_gates/generated_mixed_pyramid_20261011.json), [배포본 원인 조사](../tests/data/solver_gates/generated_mixed_pyramid_source_20261201.json), [소스 수정본 실제 결과](../tests/data/solver_gates/generated_mixed_pyramid_experimental_20261201.json)를 분리했습니다.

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

위 배포본 조사 단계에서는 Fortran 컴파일러가 없어 소스 원인까지만 좁혔습니다. 후속으로 격리 컴파일러를 확보하고 별도 checkout을 빌드한 결과는 다음 절에 기록합니다. 원래 설치된 solver 바이너리는 변경하지 않았습니다.

## 별도 소스 수정본의 실제 검증

물리 패치 `d89afa395`는 세 파일을 수정합니다. [패치·격리 빌드 절차·라이선스](research/pyramid5-native-20261201/README.md)를 함께 보존했습니다. 소스 checkout은 최종 `6054eb5d8`이며 추가 커밋은 빌드와 독립 검사 드라이버입니다. 초기 실제 빌드의 Python 비활성화 분기에서 타입 선언과 8개 callback stub가 빠진 원본 문제를 별도 커밋으로 고쳤습니다. 최종 Linux double-precision Starter와 Engine을 GNU Fortran 14.4.0, CMake 3.31, 단일 빌드 스레드로 만들었습니다.

형상함수는 [GetFEM 공식 Pyramid5 정의](https://getfem.org/userdoc/appendixA.html#lagrange-elements-on-3d-pyramid)와 대조했습니다. 자연좌표 큐브의 Q1 함수 `N₁…N₈`에서 같은 apex에 연결된 네 함수를 합치면 물리 Pyramid의 다섯 함수가 됩니다. `z=(1+t)/2`, `x=(1-z)r`, `y=(1-z)s`를 대입하면 문서의 유리 형상함수와 같습니다. 자유도를 늘리거나 Tet으로 나누지 않습니다.

사용한 수치 정의는 다음과 같습니다.

\[
V=\int_{[-1,1]^3}\det J\,dr\,ds\,dt,\quad
m_i=\int\rho N_i\det J\,dr\,ds\,dt,\quad
\bar{\sigma}=\frac{\sum_q\sigma_q\,dV_q}{\sum_qdV_q}.
\]

Explicit 해석의 대각 절점 질량은 consistent mass matrix의 행 합 `Σⱼ∫ρNᵢNⱼdV=∫ρNᵢdV`입니다. 전체 consistent mass matrix를 시간 적분에 넣었다는 뜻이 아닙니다. 정사각 Pyramid의 네 바닥 절점은 각각 총질량의 3/16, 물리 apex는 1/4를 받습니다. 체적 1/3과 중심 z=1/4는 같은 적분에서 나옵니다. 2×2×2 적분은 이 저차 collapsed geometry의 체적·형상함수 질량 적분에 사용하며, 일반 변형 상태의 모든 stiffness 적분이 정확하다고 확대하지 않습니다.

| 소스 | 실제 변경 |
|---|---|
| `common_source/elements/pyramid8_integrals_mod.F90` | 한 참조 사각면의 네 절점이 같은 apex인 연결만 식별. Jacobian·형상함수 체적 적분, 절점 질량과 첫 모멘트·관성·운동량·운동에너지 배분 |
| `starter/.../s8zinit3.F` | 중심 Jacobian을 strain operator에 남기고 초기 물리 체적을 별도로 적분. 각 적분점의 밀도·체적에서 절점 질량을 누적해 실제 `MSS`와 part mass state에 조립 |
| `engine/.../s8eforc3.F` | 현재 물리 체적으로 평균 응력·밀도 정규화. 초기 적분체적으로 에너지 밀도 정규화. 동일 질량 가중치로 전체 질량·운동량·운동에너지 balance 계산 |

TH 출력에 상수 보정이나 후처리를 넣지 않았습니다. 물리 상태의 분모와 실제 절점 질량 조립을 수정했습니다. 중심 Jacobian은 기존 B operator에서 계속 사용하고 물리 체적과 구분합니다.

| 새 solver 실제 실행 | 결과 |
|---|---|
| 원래 Pyramid·연결 혼합·기울어진 혼합의 인장/전단 6조건 | 원래 입력을 그대로 사용. 총질량·COM·총 IE·8점 응력·평균 응력·IE 밀도·VOL이 기존 물리 문턱 통과 |
| 변형 절점 좌표에서 독립 재적분한 체적 | native VOL 상대오차 최대 1.42×10⁻⁷ |
| 단독/연결/기울어진 초기 COM | 각각 해석값과 일치. 단독 `(0.5,0.5,0.25)` mm |
| 행 합 절점 질량에 의한 KE·운동량 | 세 형상군의 인장/전단 모두 독립 절점 합산과 일치 |
| 바닥 고정, apex z만 자유인 1요소 진동 | 초기 z 속도 1 mm/s로 실제 운동방정식을 적분. 주기 오차 0.00530%, 진폭 오차 0.01588%, 총 IE+KE 최대 변동 0.03193% |
| 순수 Hex8 인장 / Tet4 전단 | 응력·에너지·밀도·체적 기존 2×10⁻⁴ 문턱 통과. Pyramid 없는 분기의 회귀 확인 |

자유진동의 독립 값은 `m_apex=ρV/4`, `k=C₃₃₃₃V/h²`, `T=2π√(m/k)`입니다. 이론 주기는 5.2184338002×10⁻⁷ s, native 주기는 5.2181570579×10⁻⁷ s입니다. 초기 운동에너지도 3.25×10⁻¹⁰과 일치합니다. 변위를 강제하지 않았으므로 질량·강성이 실제 해에 작용한 검사입니다. 이 사례는 거의 감쇠 없는 비교를 위해 양의 인공점성 계수 `qa=qb=10⁻¹²`와 `/DT` 계수 0.2를 명시했으며 mass scaling을 사용하지 않았습니다. 기존 6조건의 설정은 바꾸지 않았습니다.

추가로 실제 Fortran helper를 bounds-check 모드로 컴파일해 정사각·아핀 변환·비직사각·비평면 바닥 4형상 × 참조 큐브의 24개 proper orientation을 검산했습니다. 독립 3×3×3 NumPy 적분과 비교한 질량·열질량·COM 모멘트·관성·운동량·에너지 값의 최대 절대 차이는 8.53×10⁻¹⁴입니다. 잘못된 apex 반복 패턴은 선택하지 않고, 반전 Jacobian은 invalid로 반환합니다. 이것은 96개 실제 구조해석이 아니라 수치 모듈의 독립 검사입니다.

### 남은 solver 범위

실제 해석으로 확인한 범위는 **LAW1·Isolid17·Ismstr4·구조 Lagrange·한 process/thread**입니다. Isolid18, 다른 적분/strain 옵션, 큰 변형·소성·접촉·파괴, 일반 왜곡 요소의 안정 시간간격, MPI·single precision·Windows는 미확인입니다. 특히 erosion mass restoration의 `MSSA`는 기존 단일 corner 질량 스칼라이며, ALE/Eulerian의 `MSSF`에도 균등 corner 배분 경로가 남아 있습니다. 이 옵션들을 검증된 지원으로 포함하려면 해당 저장·복구·조립 계약을 추가로 수정해야 합니다. 현 패치는 검증된 조건의 solver 실증이며 범용 Pyramid 지원 완료가 아닙니다.

열질량 분배는 helper 검사만 했으며 실제 열해석을 검증하지 않았습니다. 자유진동 TH의 절점 속도와 전역 운동량은 반 시간간격의 출력 시점 차이가 있으므로 같은 CSV 행의 속도 제곱으로 전역 KE가 일치한다고 주장하지 않습니다. 독립 검토의 5×5×5 적분도 96조건 58필드와 일치했고, 확인한 작은 구조 사례에서 추가 물리 결함은 발견되지 않았습니다.

### 제품 실행 프로필의 첫 연결

실행 창의 **요소 해석 프로필 → 실험 Pyramid5**에서 검증된 Starter·Engine을 직접 선택합니다. 기본 선택은 기존 solver입니다. 선택·실행 시작·각 단계 직전에 두 실행 파일의 SHA-256 쌍을 다시 확인하며, 프로필 이름이나 source SHA만 같은 재빌드는 인정하지 않습니다. Linux 배정도·LAW1·Isolid17·Ismstr4·1 process/thread의 실제 카드와 옵션을 확인하고, 추가 실행 인자·MPI·미확인 물리 카드는 거부합니다. 작은 변형의 적합성 판단이나 일반 왜곡 요소의 안정 시간간격을 자동으로 보장하는 기능은 아닙니다.

모델의 `# REA solver requirement` 주석은 경로 없는 요구조건이며 필수 `#RADIOSS STARTER` 줄 뒤에 둡니다. 이 요구가 있는 모델을 기본 프로필로 실행할 수 없습니다. 재개에는 동일 프로필의 정상 완료/중지 기록, 원래 모델 사본, 일치하는 RST가 필요합니다. 입력과 재시작 파일은 실행 직전 다시 확인하고, 단계가 생성한 RST도 해시를 남겨 다음 Engine과 연결합니다.

실제 Hex8·Pyramid5·Tet4가 면을 공유하는 3요소를 제품 Runner로 Starter→Engine1→Engine2 실행한 뒤 Engine2를 별도로 재개했습니다. 제품 TH reader가 읽은 **117개 곡선의 시간·값이 모두 동일**합니다. 마지막 시간의 응력 상대 오차 1.54×10⁻⁴, 전체 내부에너지 1.03×10⁻⁴, 질량 3.44×10⁻⁸이며, 세 요소 체적과 Starter COM도 기존 2×10⁻⁴ 기준을 통과했습니다. 이 값은 생성 메시 채택 검증을 대신하지 않습니다.

원시는 `/workspace/scratch/e9195aa3637a/pyramid-profile-validation/runner-v2/`의 `summary.json`, `history-oracle.npz`, 두 `runs/*/run.json`과 native 입력·출력입니다. 최초 `runner-v1`은 요구 주석을 필수 첫 줄 앞에 둔 설정 오류로 실패했으며 그대로 보존했습니다. 최종 RST 연결 보완은 fake executable 단위검사와 별도 독립 경계 검사로 확인했고, 기존 실제 solver 결과를 재실행하지 않았습니다. [실행/재판독 스크립트](../scripts/reconstruction/probe_pyramid_profile_runner.py)의 `--inspect-existing`는 solver를 실행하지 않습니다.

```bash
python scripts/reconstruction/probe_pyramid_profile_runner.py \
  --solver /path/to/OpenCourant-pyramid --output /path/to/new-runner-results
python scripts/reconstruction/probe_pyramid_profile_runner.py \
  --output /path/to/runner-v2 --inspect-existing
```

TH 판독에는 `meshioplusplus`가 필요합니다. 이번에는 20.0.0을 별도 의존성 폴더에서 사용했습니다. 프로필/단계 불변성/재개와 Qt 선택·다시 열기 단위검사 17개가 통과했습니다. 실제 CAD 후보 채택·프로젝트 재열기·내보내기 연결은 다음 변경이며, 상세 소유 경계는 [재개 안내](research/pyramid5-native-20261201/README.md)에 있습니다.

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
