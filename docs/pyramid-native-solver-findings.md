# Pyramid5 native 해석 차단의 소스 원인

2026-12-01 · **기존 OpenCourant `latest-20261011`에 대한 Pyramid5 native 채택·내보내기 차단은 유지합니다.** 설정 변경으로는 해결되지 않았습니다. 별도 소스 수정본을 실제 빌드해 작은 아핀·자유진동 사례의 질량 분포·체적·평균장을 고쳤고, 검증된 실행 파일 쌍을 명시적으로 선택하는 제품 프로필을 연결했습니다. 실제 생성 혼합 메시의 채택·저장·다시 열기·내보내기·제한된 구조 해석과 보존 결과 표시까지 확인했습니다. solver 바이너리는 제품에 배포하지 않습니다. 원래 [실행 기록](../tests/data/solver_gates/generated_mixed_pyramid_20261011.json), [배포본 원인 조사](../tests/data/solver_gates/generated_mixed_pyramid_source_20261201.json), [소스 수정본 실제 결과](../tests/data/solver_gates/generated_mixed_pyramid_experimental_20261201.json)를 분리했습니다.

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
| 제품 지원 연결 | 별도 검증된 solver 버전 프로필, 명시적 Pyramid native 매핑, 조건 DOF·저장/재열기·결과 읽기 | 아래 Linux Qt/실제 solver 경로 확인. Windows·배포 실행은 미확인 |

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

TH 판독에는 `meshioplusplus`가 필요합니다. 이번에는 20.0.0을 별도 의존성 폴더에서 사용했습니다. 프로필/단계 불변성/재개와 Qt 선택·다시 열기 단위검사 17개가 통과했습니다. 후속 채택·결과 확인은 다음 절에 분리했습니다.

### 실제 생성 혼합 메시의 제품 경로

보존된 Gmsh Hybrid 후보를 실제 Qt 창에서 열고 검증된 실행 파일을 선택했습니다. Isolid17/Ismstr4 속성 생성 → 전체 채택 → `.caeprep` 저장 → 새 session으로 다시 열기 → SolverExportDialog 내보내기 → Runner의 Starter/Engine 실행을 확인했습니다. 이 단계에서 CAD를 다시 메싱하지 않았습니다.

| 항목 | 실제 결과 |
|---|---|
| 원 생성 메시와 native 출력 | 376절점, Hex8 12개 + Pyramid5 32개 + Tet4 1,064개, 1파트. 전체 연결·소유·원본 asset 해시 보존 |
| 기하 독립 계산 | analytic Tet4 + 3×3×3 Q1/축약 Pyramid 적분. 체적 640 mm³, COM `(5,4,4)` mm |
| native 조건 | 100 mm/s X방향 강체 병진, 종료 1×10⁻⁶ s, 79 cycles. LAW1·Isolid17·Ismstr4, Linux double, 1 process/thread |
| 총질량 | 4.992×10⁻⁶ Mg, TH 최대 상대오차 8.36×10⁻⁹ |
| X 운동량 / 운동에너지 | 최대 상대오차 3.54×10⁻⁸ / 2.72×10⁻⁹ |
| 불필요한 내부에너지 / 초기 KE | 최대 9.54×10⁻²⁰ |
| 물리 범위 | 이 큰 쪽 생성 사례는 강체 병진 검증. 변형 응력은 앞의 3요소 아핀·6 source patch 사례 근거와 구별 |

프로필이 있는 모델은 저장 후에도 정확한 실행 파일 쌍을 요구합니다. 기본 선택·다른 Engine·선택 후 실행 파일 변경·지원 밖 카드·바뀐 단계 입력/RST는 실행 전에 거부됩니다. 유효한 모델 단위 requirement 없는 `Pyramid5 element` 주석만으로는 실험 Pyramid를 승인하지 않으며, 원 BRICK와 미검증 진단을 유지합니다. INCLUDE의 정상 requirement는 모델 전체에서 확인합니다. 원문 RAD 보존 내보내기와 생성 메시 지원 승인을 혼동하지 않습니다.

독립 검토는 실제 파일 선택창, property/adopt/export 버튼, 원문 불변성, 전체 연결, Undo/Redo, fresh process `.caeprep`, manual/case export의 requirement를 확인했습니다. 작은 모델과 Linux/offscreen Qt의 결과이며 Windows 실증은 아닙니다.

![보존 혼합 후보의 내부 단면과 명시적 프로필](research/pyramid5-native-20261201/images/candidate-selection-review.png)

위 그림은 **해석 후 읽기 전용으로 다시 연 후보 미리보기**입니다. X 50% 단면에서 파란 Hex·주황 Pyramid·초록 Tet와 선택한 실험 속성·실행 파일 안내를 확인했습니다. 최초 채택 당시 캡처와 구별합니다.

![실제 생성 혼합 모델의 제한된 강체 해석 완료](research/pyramid5-native-20261201/images/completed-run.png)

원시는 `/workspace/scratch/e9195aa3637a/pyramid-profile-validation/adoption-v2/`의 `summary.json`, `geometry-oracle.npz`, `rigid-translation.npz`, `generated.caeprep`, `native/`, `runs/39293372619d4363a56041b663c64890/`입니다. [재현 스크립트](../scripts/reconstruction/probe_pyramid_profile_adoption.py)의 `--inspect-existing`는 보존 기하·Starter COM만 다시 계산합니다. 신규 실행에는 별도 출력 폴더가 필요합니다.

### 보존 애니메이션의 Tet 연결과 캐시

Radioss A파일의 Tet4는 8개 슬롯 `(a,a,d,d,b,c,c,b)`에 저장됩니다. 상류
[hm_read_solid.F](https://github.com/OpenCourant/OpenCourant/blob/cb760c206e346eff12161a2268b134ef9d48a4ef/starter/source/elements/reader/hm_read_solid.F)의 확장·방향 정리,
[parsors.F](https://github.com/OpenCourant/OpenCourant/blob/cb760c206e346eff12161a2268b134ef9d48a4ef/engine/source/output/anim/generate/parsors.F)의 8슬롯 출력,
[dparrws.F](https://github.com/OpenCourant/OpenCourant/blob/cb760c206e346eff12161a2268b134ef9d48a4ef/engine/source/output/anim/generate/dparrws.F)의 네 쌍 인식을 대조했습니다.
meshioplusplus 20.0.0의 LS-DYNA 공용 collapse 판독이 남긴 이 패턴만 `(a,b,c,d)`로 읽습니다.
임의의 서로 다른 절점 개수로 일반 Hex를 바꾸지 않습니다. 셀 순서·ID·파트·필드 행은 그대로 유지합니다.

기존 schema 1–3 캐시는 native Radioss provenance가 있는 경우에만 읽는 동안 같은 규칙을 적용하며 파일 바이트와 영수증 해시는 유지합니다.
캐시 갱신은 판독 계약 버전이 달라지면 원 A파일에서 원자적으로 다시 만들고, 같은 버전의 새 프레임만 이후 추가합니다.
일반 VTK/cache의 반복 절점 Hex에는 이 규칙을 적용하지 않습니다.
[후처리 재현 스크립트](../scripts/reconstruction/probe_pyramid_profile_results.py)는 보존 결과만 읽고 별도 폴더에서 실제 cache worker·Qt 결과 창을 확인합니다. solver와 메셔를 실행하지 않습니다.

실제 생성 모델의 최초 cache worker는 시험용 Python에 `h5py`가 없어 실패했습니다. 원 `run.json`의 실패와 모든 원시 결과를 유지하고, 별도 Python 환경에 기존 PySide/NumPy와 h5py 3.16.0·meshioplusplus 20.0.0을 갖춘 뒤 **동일한 A001–A010**으로 복구했습니다. 이 의존성들은 정식 `gui`/`reconstruction` 설치 항목에 이미 포함되어 있습니다.

`adoption-v2/results-recovery-v2/`에서 원시 배열 → 제품 reader → 별도 cache → 실제 저장 Runner의 결과 버튼을 대조했습니다. 10프레임 모두 376절점·1,108셀의 native RAD 연결·ID·파트·좌표·시간·필드와 일치하며 원 run 폴더 모든 파일 해시가 그대로입니다. 별도 live worker의 5→10프레임 증가, 열린 결과 창의 최신 프레임·카메라·고정 색범위 보존도 통과했습니다. 마지막 저장 프레임은 `t=9.018563×10⁻⁷ s`입니다.

![보존된 10번째 프레임의 실제 결과 창](research/pyramid5-native-20261201/images/runner-last-frame.png)

이 A파일은 당시 신규 Engine의 `/ANIM/DT`가 저장한 **형상·활성 상태·material/part/property ID**만 포함합니다. 위 색은 `radioss:alive`이며 응력이나 속도가 아닙니다. 물리량은 TH에서 검사했습니다. 벡터·응력 배열의 reader 보존은 별도 작성 binary fixture로 확인했으며 실제 native animation 출력의 근거로 세지 않습니다. 후속 출력 카드 연결은 별도 변경입니다.

후처리 회귀는 reader/cache 20 passed·4 skipped, live worker/view 23 passed·5 skipped이며, 외부 public fixture 환경이 없는 skipped는 실증으로 세지 않습니다. 첫 후처리 harness는 저장되지 않은 Velocity 필드를 가정해 멈췄고 `results-recovery-v1`과 로그를 남겼습니다. v2는 실제 존재하는 alive 필드의 0–1 색범위로 통과했습니다. 화면은 Linux Qt offscreen 1160×760, DPR 1이며 Windows/GPU·원제품 동일 장면 비교는 미확인입니다.

### 신규 Engine의 실제 변위·속도·등가응력 출력

후속 기본 writer는 `/ANIM/DT`에 `/ANIM/VECT/DISP`, `/ANIM/VECT/VEL`, `/ANIM/ELEM/VONM`을 함께 작성합니다. 공식 [벡터 출력 정의](https://help.altair.com/hwsolvers/rad/topics/solvers/rad/anim_vect_engine_r.htm), [출력 항목 안내](https://help.altair.com/hwsolvers/rad/topics/solvers/rad/model_instrumentation_r.htm), pinned [anim_dcod_key_0.F](https://github.com/OpenCourant/OpenCourant/blob/cb760c206e346eff12161a2268b134ef9d48a4ef/engine/source/output/anim/reader/anim_dcod_key_0.F)의 VECT/ELEM 분기와 대조했습니다. 새로 생성하는 Engine에 적용하며 이미 보존한 Engine이나 결과 파일은 수정하지 않습니다. 일반 내보내기도 이 기본 출력을 요청하지만 추가 물리 지원을 뜻하지 않습니다.

공유 면을 가진 10절점·Hex/Pyramid/Tet 각 1개 아핀 인장 모델을 **실제 SolverExportDialog → Runner로 한 번만 새 실행**했습니다. 종료 10 μs, 출력 간격 1 μs, LAW1/Isolid17/Ismstr4와 검증된 동일 binary 쌍입니다. 0초를 포함한 10개 A파일과 제품 cache에 실제 `Displacement`·`Velocity`·`Von Mises`가 생겼습니다. 원래 강체 1,108요소 실행과 별도 배치입니다.

| 독립 아핀 해 대조 | 관측 최대 오차 |
|---|---:|
| 10프레임 절점 변위 | 절대 5.46×10⁻¹² mm |
| 절점 속도 | 0 mm/s. 0초 초기 상태는 0, 이후 부과 속도와 일치 |
| 9개 비영시간 프레임의 세 요소 von Mises | 상대 4.53×10⁻⁵ 미만 |
| TH 평균 SX / 내부에너지 | 상대 7.31×10⁻⁵ / 4.88×10⁻⁵ 미만 |
| TH 총질량 / 요소 체적 | 상대 3.44×10⁻⁸ / 5.56×10⁻⁸ 미만 |

원래 2×10⁻⁴ 물리 허용오차를 바꾸지 않았습니다. 초기 COM도 해석값과 일치합니다. 마지막 저장 프레임 `9.005861×10⁻⁶ s`에서 등가응력은 해석값 14.547929 MPa에 대해 세 요소 14.547272 MPa입니다. 이 값은 6성분 응력 텐서 출력의 실증이 아니라 실제 scalar von Mises 출력의 검증입니다.

![새 기본 출력의 실제 native von Mises 결과](research/pyramid5-native-20261201/images/native-von-mises.png)

실제 Runner 결과 버튼에서 [변위](research/pyramid5-native-20261201/images/native-displacement.png), [속도](research/pyramid5-native-20261201/images/native-velocity.png), 위 등가응력을 각각 선택하고 단위·필드 행·표시 값을 확인했습니다. cache의 모든 원시 필드와 배열이 동일하며 후처리 전후 run 파일 해시는 불변입니다. Linux/offscreen 화면 검증이고 Windows 검증은 남습니다.

원시는 `/workspace/scratch/e9195aa3637a/pyramid-profile-validation/native-fields-v1/`의 `summary.json`, `animation-oracle.json/.npz`, `history-oracle.npz`, `input/`, `native/`, `runs/7bcd0e8b5eef4dec8b8b31eb6eab1d40/`와 세 PNG입니다. 관련 export/capability/Qt 회귀는 55 passed입니다. [재현 스크립트](../scripts/reconstruction/probe_pyramid_profile_fields.py)의 `--inspect-existing`는 같은 10프레임과 TH를 재판독하며 solver를 재실행하지 않습니다.

별도 검토자는 원 RAD의 좌표·IMPDISP·LAW1을 다시 읽어 10프레임을 독립 계산했고 동일한 변위·속도·von Mises 오차를 확인했습니다. 추가로 TH SX/SY/SZ 전체 최대 상대오차는 1.11×10⁻⁴ 미만이며, TH 응력으로 계산한 von Mises와 A scalar의 최대 차이는 9.54×10⁻⁷ MPa입니다. 실제 Qt 키입력으로 세 필드와 고정 색범위를 선택했고 VTK의 10절점/3셀과 원 run 파일 불변성을 확인했습니다. 이 변경의 독립 회귀 57 passed, 남은 P1/P2 없음입니다. 새 solver/메셔 실행은 없었으며 자료는 `pyramid-profile-independent-01/native-fields-review/actual-v2/`와 `check_v2.py`, `check-v2.log`입니다. reader/cache 독립 검토도 `result-review/final/`에 별도로 종결했습니다.

```bash
QT_QPA_PLATFORM=offscreen python scripts/reconstruction/probe_pyramid_profile_fields.py \
  --solver /path/to/OpenCourant-pyramid --output /path/to/new-native-fields
QT_QPA_PLATFORM=offscreen python scripts/reconstruction/probe_pyramid_profile_fields.py \
  --output /path/to/native-fields-v1 --inspect-existing
```

### 실제 엔진 Head의 저장 후보부터 native 결과까지

이미 완성된 공개 V6 엔진 Head의 Netgen 경계 Hybrid 후보를 **실제 Mesh 메뉴**에서 열었습니다. 경계 패키지·후보·Starter·Engine의 네 Qt 파일 선택창을 거쳐 실험 프로필과 속성을 명시적으로 선택하고 전체를 채택했습니다. `.caeprep` 저장 후 **별도 프로세스**에서 다시 열어 전량 native 입력을 대조하고, 제품 Runner에서 한 번의 제한된 강체병진 해석을 실행했습니다. CAD와 메시를 다시 생성하지 않았습니다.

| 보존한 대상 | 결과 |
|---|---|
| 전체 모델 | 35,675절점, Hex8 4,059개 + Pyramid5 3,906개 + Tet4 115,094개 = 123,059요소, 1파트 |
| 원래 CAD 경계 — 외부 후보·검산 배열 | 172면·39,780 Tri의 연결과 면 ID 유지. 원 Netgen→MSH 좌표 차이 최대 5.68×10⁻¹⁴ mm, 4 ULP로 기존 기록과 동일 |
| 저장·새 프로세스 복구·native 내보내기 | 문서 native 내용·보호 원본 경로·출처 식별 hash 및 모든 native 절점 ID/좌표·요소 ID/연결·파트 일치. native 수치 필드 변환의 최대 좌표 차이 3.56×10⁻¹⁶ mm |
| 기하 독립 계산 | Tet4 해석식 + 3×3×3 Q1/축약 Pyramid 적분. 체적 4,268,857.544357 mm³, COM `(-15.15724762615, -33.71786287056, 3.25444348698)` mm |
| native 조건 | X 방향 초기속도 100 mm/s, 종료 1 μs, 출력 간격 0.1 μs, 27 cycles. LAW1·Isolid17·Ismstr4, 검증된 Linux double 실행 파일 쌍, 1 process/thread |

원 CAD 대비 체적 오차 **0.20086%**는 앞서 생성한 이 메시의 관측값을 그대로 유지했습니다. 경계 좌표가 bitwise 동일하다는 뜻은 아닙니다. 생성 당시의 원형·품질·연결 감사는 원시 `head-netgen-hybrid-product-20261201/REPORT.md`와 `arrays.npz`에 있으며, 이번 단계에서는 그 완성 후보를 검증해 재사용했습니다. 이번 `.caeprep`에는 native 모델과 13개 보호 원본 경로, mesh/part UUID와 원 CAD·request·MSH·report의 출처 hash가 저장됩니다. STEP/BREP asset과 면별 CAD 연결/소유 mapping은 프로젝트 안에 없습니다. 원 CAD bytes와 완전 경계·면 mapping은 외부 후보 패키지에, 대조한 39,780 Tri/172 face ID는 `expected-native.npz`에 보존했습니다.

![실제 Head 후보의 전체 요소와 선택한 실험 프로필](research/pyramid5-native-20261201/images/head-candidate.png)

위 화면은 실제 채택 직전입니다. Y 50% 절단과 요소 계열 표시를 선택했으며, 이 카메라에서는 외부 Tet 표면이 주로 보입니다. 전체 Hex·Pyramid·Tet 수와 명시적 실행 파일/속성 선택을 함께 확인할 수 있습니다.

| 같은 강체병진 해의 독립 대조 | 최대 오차 |
|---|---:|
| TH 질량 0.03329708884598252 Mg | 상대 2.55×10⁻⁸ |
| TH X 운동량 / 운동에너지 | 상대 2.11×10⁻⁸ / 6.70×10⁻⁹ |
| 불필요한 내부에너지 / 초기 운동에너지 | 1.56×10⁻¹⁹ 미만 |
| 10프레임 전체 절점 변위 | 절대 2.96×10⁻¹² mm 미만 |
| 10프레임 전체 절점 속도 | 절대 2.36×10⁻⁷ mm/s 미만 |
| 10프레임 전체 요소 von Mises | 절대 1.41×10⁻⁸ MPa 미만; 강체 운동의 해석값은 0 |

10개 native A파일의 모든 절점·요소 ID, 연결, 파트, 시간과 저장 필드를 제품 reader 및 live cache와 대조했습니다. 실제 저장 Runner의 결과 버튼으로 마지막 프레임 `t=9.028075×10⁻⁷ s`를 열고 `Displacement`·`Velocity`·`Von Mises`를 각각 선택했습니다. VTK에는 35,675절점과 123,059요소가 모두 남아 있습니다. 고정 색범위는 변위 0–0.0001 mm, 속도 0–100 mm/s, von Mises 0–10⁻⁶ MPa입니다.

A파일의 표시 좌표는 float32로 저장되어 전체 프레임에서 `float32(기준 좌표 + U)`와 일치하며, 위치의 최대 반올림 오차는 1.53×10⁻⁵ mm 미만입니다. 위 표의 2.96×10⁻¹² mm는 별도 저장된 변위 필드의 오차로, 표시 좌표의 정밀도와 구별합니다.

![Head 강체병진의 실제 native 변위 표시](research/pyramid5-native-20261201/images/head-displacement.png)

![Head 강체병진에서 거의 0인 native von Mises 표시](research/pyramid5-native-20261201/images/head-von-mises.png)

| 이번 실제 작업 비용 | 시간 | 최대 프로세스 트리 RSS |
|---|---:|---:|
| 메뉴 진입·파일 선택·후보 표시·채택·저장 프로세스 | 50.72 s | 1,318.2 MiB |
| 새 프로세스 복구·native 대조·적분·실행·cache | 26.09 s | 973.1 MiB |
| 보존 결과 전량 대조·실제 결과 창 선택 | 25.61 s | 587.8 MiB |
| 세 프로세스와 supervisor 대기 전체 | **102.44 s** | **1.287 GiB** |

Starter/Engine 실행과 cache 완료를 포함한 Runner 단계는 19.03 s입니다. 한 supervisor가 전체 420 s, native 단계별 120 s, 프로세스 트리 2.5 GiB 한도와 1 thread를 시작 전에 적용했습니다. RSS는 20 ms 간격으로 부모·자손을 합산한 관측치이며 공유 페이지를 중복 계산할 수 있습니다. 원본 13파일과 실행 제품/검사 코드 해시는 전후 불변이고, 후처리도 원 run 파일을 바꾸지 않았습니다.

**이 사례는 복잡한 실제 형상의 GUI·저장 복구·실행 연결과 강체병진 보존을 확인합니다. 변형하는 Head의 응력 정확성이나 일반 왜곡 요소의 시간간격 안정성, 접촉·소성·열·MPI·Windows 지원을 입증하지 않습니다.** 기존 20261011 release gate와 실험 프로필의 제한은 그대로입니다. 이전 소형 아핀·자유진동 실증과 범위를 구별합니다.

원시는 `/workspace/scratch/e9195aa3637a/head-pyramid-gui-native-20261201/attempt-01/`입니다. `summary.json`의 코드/입력 해시·예산, `gui.json`, `reopen_run.json`, `results.json`의 단계 관측, `expected-native.npz`의 모든 native/원 경계 연결, `geometry-oracle.npz`, `rigid-translation.npz`, `frame-arrays/`의 10개 배열과 `frame-audit.json`, `head.caeprep`, 세 필드 PNG를 보존했습니다. 실제 실행 폴더는 `runs/5dc90adf9aec4c62b1a24b53a19f22d2/`이며 Starter/Engine·RST 해시 결합과 원 A/TH/cache를 포함합니다. 제품 기준은 `4c916ab1`, 검사 스크립트는 `eef8890`입니다. Linux Qt offscreen·DPR 1에서 확인했으며 관련 제품 코드는 이 측정으로 수정하지 않았습니다.

별도 검토자는 원 RAD와 프로젝트의 native bytes, 후보→native 전체 ID·방향 연결·파트, 13개 원본과 코드/실행 파일/RST 결합, TH 23곡선, 10개 A/cache의 모든 배열·metadata를 다시 대조했습니다. 셀 체적·COM은 별도 면 사면체 분해식으로 검산했고 같은 물리 오차를 확인했습니다. 원시 수치 검산은 16.61 s이며, 보존 캡처도 별도로 확인했습니다. solver·메셔 호출은 0회, 남은 P1/P2는 없습니다. 검토 원시는 `head-pyramid-independent-review-20261201/review.md`와 같은 폴더의 결과입니다.

[전용 측정 스크립트](../scripts/reconstruction/probe_large_pyramid_profile.py)는 새 출력 폴더에서만 전체 작업을 시작하며 실패하면 이후 단계를 실행하지 않습니다. 기존 결과가 있는 경우에는 원시 자료를 재판독하고 native를 반복하지 않습니다.

```bash
python scripts/reconstruction/probe_large_pyramid_profile.py \
  --candidate /path/to/completed-Head-candidate/report.json \
  --boundary /path/to/original-saved-Netgen-boundary \
  --solver /path/to/OpenCourant-pyramid --netgen-root /path/to/Netgen-runtime \
  --output /path/to/new-Head-gui-native-results
```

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
