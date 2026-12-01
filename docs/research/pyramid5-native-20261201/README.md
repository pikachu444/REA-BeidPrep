# Pyramid5 solver 소스 실험 재개 안내

이 묶음은 기존 `OpenCourant latest-20261011`의 물리 결함을 고치는 **별도 소스 실험**입니다. 기존 release native 지원 gate는 유지하며, 검증된 바이너리 쌍을 명시적으로 고르는 제품 Runner 프로필을 후속 연결했습니다. 생성 메시 채택·writer·프로젝트 저장/재열기·제한된 native 해석·보존 결과 창까지 연결했습니다. 실제 Linux 빌드·실행 결과와 남은 범위는 [수치 보고서](../../pyramid-native-solver-findings.md), 바이너리/입력/출력 해시는 [실험 기록](../../../tests/data/solver_gates/generated_mixed_pyramid_experimental_20261201.json)에 있습니다.

## 보존한 소스와 라이선스

상류 저장소는 [OpenCourant/OpenCourant](https://github.com/OpenCourant/OpenCourant), 기준 commit은 `cb760c206e346eff12161a2268b134ef9d48a4ef`입니다. 현재 로컬 solver HEAD는 `6054eb5d8ae1`로 시작하며 정확한 전체 값은 실험 JSON에 있습니다.

| 순서 | 커밋 | 내용 |
|---|---|---|
| 1 | `badc8b9c9` | Python 비활성화 stub에서도 `my_real` 타입 선언이 보이도록 수정 |
| 2 | `89b09a67c` | Starter에서 참조하는 Python 비활성화 stub 누락 4개 추가 |
| 3 | `d89afa395` | 실제 Pyramid5 형상함수 체적·질량 적분과 초기/현재 물리 상태 수정 |
| 4 | `6f85a2442` | Engine context/monitored-volume Python 비활성화 stub 누락 4개 추가 |
| 5 | `6054eb5d8` | 독립 Fortran 적분·질량 state 검사용 드라이버 |

[patches](patches/)에는 위 순서의 `git format-patch` 원문이 있습니다. 상류 저작권 고지를 유지하고 소스 패치는 **AGPL-3.0-or-later**로 제공합니다. [라이선스 전문](LICENSE.md)과 상류 [저작권 고지](UPSTREAM-COPYRIGHT.md)를 함께 보존했습니다. 이 디렉터리는 solver 연구 자료이며 앱에 정적으로 링크한 모듈이 아닙니다. 제품은 사용자가 준비한 solver를 별도 프로세스로 실행합니다. solver 실행 파일, extlib, CFG 배포본은 이 Git 묶음에 넣지 않았습니다. extlib/CFG에는 별도 고지가 있으므로 AGPL 소스 고지와 혼합해 해석하지 않습니다.

## 격리 빌드

기존 설치를 수정하지 않고 새 checkout을 준비합니다. `REA`와 `WORK`는 실제 절대 경로로 지정합니다. 아래 명령은 상류 Git과 extlib를 가져오므로 네트워크가 필요합니다.

```bash
git clone --filter=blob:none https://github.com/OpenCourant/OpenCourant.git "$WORK/OpenCourant-pyramid"
git -C "$WORK/OpenCourant-pyramid" checkout -b research/pyramid5 cb760c206e346eff12161a2268b134ef9d48a4ef
git -C "$WORK/OpenCourant-pyramid" am "$REA"/docs/research/pyramid5-native-20261201/patches/000*.patch

curl -L --fail https://github.com/OpenCourant/extlib/releases/download/upstream-v82-extlib/extlib.zip \
  -o "$WORK/extlib.zip"
```

`extlib.zip`의 SHA-256은 `2d0365018e67dd4813e6a2cf2ebf19d00d4771aa1aeb9b9706b7ea45fbb56982`입니다. 기준 commit의 `EXTLIB_VERSION.json`과 대조한 뒤 압축을 풉니다. 결과의 `extlib/hm_reader/linux64/libhm_reader_linux64.so` 등이 checkout 바로 아래에 있어야 합니다.

사용한 compiler/toolchain의 43개 패키지는 [명시적 Linux lock](conda-linux-64.lock.txt)에 고정했습니다. 실제 설치는 이 파일과 같은 conda-forge GNU Fortran 14.4.0/G++ 14.4.0/CMake 3.31 조합으로 수행했습니다. lock의 새 prefix 생성 계획도 dry-run으로 확인했습니다. host의 `make`, Python 3, `libuuid.so.1`, `libcrypt.so.1`은 별도로 사용합니다.

```bash
micromamba create -y -p "$WORK/pyramid-toolchain" \
  -f "$REA/docs/research/pyramid5-native-20261201/conda-linux-64.lock.txt"
bash "$REA/docs/research/pyramid5-native-20261201/build-isolated-linux.sh" \
  "$WORK/OpenCourant-pyramid" "$WORK/pyramid-toolchain" "$WORK/pyramid-build-logs"
```

이 [빌드 스크립트](build-isolated-linux.sh)는 실제 성공한 `-arch=linux64_gf -debug=1 -nt=1 -no-python` 명령과 conda sysroot의 host `libuuid/libcrypt` 링크 보완을 재현합니다. 원시 최초 빌드와 incremental 재빌드 로그는 아래 보존 경로에 있습니다. 정리된 스크립트는 `bash -n`으로 확인했으며 전체 clean build를 중복 실행하지 않았습니다. Windows/단정도/MPI/최적화 build의 성공을 주장하지 않습니다.

결과는 `exec/starter_linux64_gf_db`, `exec/engine_linux64_gf_db`입니다. 빌드 날짜 등이 바이너리에 들어가므로 같은 소스의 재빌드가 기존 해시와 같다고 가정하지 않습니다. 새 build의 물리 확인은 새 출력 폴더로 수행합니다.

## 실제 해석과 독립 적분 검사 재현

`CONVERTER`는 보존한 `latest-20261011`의 `th_to_csv_linux64_gf` 경로입니다. 이 도구는 결과 파일 변환에만 사용하며 체적·응력을 고치지 않습니다. Python 환경은 NumPy와 REA 검사 의존성을 갖춰야 합니다.

```bash
python "$REA/scripts/reconstruction/probe_patched_pyramid_solver.py" \
  --solver "$WORK/OpenCourant-pyramid" --converter "$CONVERTER" \
  --output "$WORK/new-affine-results"
python "$REA/scripts/reconstruction/probe_pyramid_dynamics.py" \
  --solver "$WORK/OpenCourant-pyramid" --converter "$CONVERTER" \
  --output "$WORK/new-dynamics-results"
```

첫 명령은 기존 물리 fixture의 동일 입력 6조건만 새 solver로 실행합니다. 두 번째는 자유 apex 진동 1조건과 순수 Hex/Tet 2조건입니다. 실패도 raw와 JSON을 남기며 덮어쓰기를 허용하지 않습니다. 원래 배포본을 다시 돌리는 명령이 아닙니다.

실제 Fortran 모듈의 독립 적분 검사는 solver 전체 실행과 구분합니다.

```bash
mkdir -p "$WORK/native-unit"
"$WORK/pyramid-toolchain/bin/x86_64-conda-linux-gnu-gfortran" -cpp -DMYREAL8 -O0 -g -fcheck=all \
  -J "$WORK/native-unit" -o "$WORK/native-unit/pyramid5_integrals_driver" \
  "$WORK/OpenCourant-pyramid/common_source/modules/precision_mod.F90" \
  "$WORK/OpenCourant-pyramid/common_source/elements/pyramid8_integrals_mod.F90" \
  "$WORK/OpenCourant-pyramid/qa-tests/pyramid5_integrals_driver.F90"
python "$REA/scripts/reconstruction/check_pyramid_native_integrals.py" \
  --driver "$WORK/native-unit/pyramid5_integrals_driver" --output "$WORK/native-unit"
```

이 검사는 4형상×24방향 96조건의 부피·절점 질량·열질량·첫 모멘트·관성·운동량·KE를 독립 3³ 적분과 비교합니다. non-Pyramid 패턴과 반전 Jacobian도 확인합니다. 적분점 좌표와 비교에 사용한 native 숫자는 NPZ로 남습니다.

## 보존한 실제 경로

개발 환경의 기준 디렉터리는 `/workspace/scratch/e9195aa3637a/pyramid-native-diagnostic`입니다. 원시 자료를 지우거나 기존 실패 결과를 덮어쓰지 않았습니다.

| 상대 경로 | 내용 |
|---|---|
| `patched-v1/native-probe.json` | 원래 affine 6조건의 바이너리 해시·같은 assertion·독립 물리 비교 |
| `patched-v1/patched-i17-*` | 입력, Starter/Engine 출력·로그, TH·CSV, 물리 oracle |
| `patched-v1/independent-integrals.npz` | 원래 기하 적분과 절점 질량 독립 배열; 변형 체적은 JSON/TH와 연결 |
| `dynamics-v1/dynamics-controls.json` | 자유 apex, 순수 Hex extension, Tet shear 요약 |
| `dynamics-v1/pyramid-free-apex/oscillation-oracle.npz` | 실제 변위/시간/에너지와 이론 해·zero crossing |
| `native-unit/native-integrals.json`, `.npz` | Fortran 수치 모듈 96조건 결과 |
| `starter-build*.log`, `engine-build*.log` | 원본 no-python 오류·수정 뒤 성공을 모두 보존한 build 로그 |
| `solver-patches/` | 소스 패치 원문과 합본 |

별도 solver checkout은 `/workspace/scratch/e9195aa3637a/opencourant-pyramid-native`, compiler는 `/workspace/scratch/e9195aa3637a/pyramid-build-tools/toolchain`입니다. 기존 배포본의 raw/바이너리는 이전 보고서 경로에 그대로 있습니다.

## 구현한 제품 연결 계약

기존 release 지원을 해제하지 않고, **검토된 실험 solver 바이너리 쌍과 제한된 formulation**을 선택한 경우만 별도 경로로 연결합니다. `source SHA` 또는 화면의 프로필 이름만으로 실행 파일을 인정하지 않습니다.

| 파일/경계 | 구현한 책임 |
|---|---|
| 신규 `application/solver_capabilities.py` | immutable profile/실제 Starter·Engine 경로와 SHA-256 쌍/검증 자료/허용 material·Isolid·Ismstr·precision·process 조건. 기존 release와 실험 프로필을 분리하고 혼합 쌍·파일 변경을 거부 |
| `application/mesher_solver_gate.py` | profile 객체를 받아 전체 요소를 확인. 원래 `20261011`은 Pyramid5 차단 유지. 실제 type7만 명시적 실험 매핑 허용하며 반복 ID Hex 위장은 계속 차단 |
| `application/generated_mesh_adoption.py` | source·CAD·연결·품질 검사를 유지한 채 선택된 profile을 admission에 전달. |
| `application/session.py` | 채택/내보내기 transaction 안에서 profile·속성 조건을 확인하고 실제 Pyramid5→허용된 repeated-apex BRICK 매핑·provenance를 보존. 전체 Hex/Tet/Pyramid 수와 각 연결을 보존. |
| `reconstruction/runner/service.py` | `RunRequest`에 내보낸 profile requirement를 연결하고 실제 선택된 두 executable을 실행 직전에 재해시. `run.json`·restart에 일치하는 증거를 저장 |
| `reconstruction/runner/_snapshot.py` | 입력 snapshot과 profile requirement를 연결해 복사·재시작 때 대상 solver 조건이 사라지지 않도록 유지 |
| `ui/reconstruction_runner.py` | 기존 Starter/Engine 선택을 공용 capability 판정에 연결. 사용자가 고른 바이너리가 일치할 때만 실험 상태 표시·저장 |
| `ui/mesh_workflow.py` | saved Hybrid 선택·채택 화면에서 같은 검증된 profile을 사용. 중립 preview와 solver adoption 상태를 각각 실제 기능에 연결 |
| 관련 검사 | 잘못된 쌍/바이너리 교체/속성 변경/재열기/Undo/실행 직전 변경 차단, 진짜 type7의 요소 수·공유 면·part 보존, 같은 바이너리의 실제 native 결과 |

`solver_capabilities.py`, Runner의 실행 전 재검증·원본 모델/RST 재개 계약, 실행 창의 `SolverProfileSelector`는 구현했습니다. `select_solver_profile()`가 실제 두 파일을 확인해 immutable `SolverSelection`을 반환하며, `requirement_for_selection()`은 경로 없는 모델 요구조건을 만듭니다. 선택 기본값 `None`은 기존 release 동작을 유지합니다. 채택/session/UI도 같은 계약을 소비하며, 기존 Tet/Hex 원본 보호·반올림 좌표·품질 검사를 유지합니다. material·property 제한과 재시작 범위를 무시하고 `(7,3,1,5)` 항목만 추가하지 않습니다.

## 제품 원시 자료와 후속 검증

- `pyramid-profile-validation/runner-v2`: 3요소 아핀 Starter→Engine1→Engine2 및 같은 Engine2 재개, 117 TH 곡선 동일.
- `pyramid-profile-validation/adoption-v2`: 보존 실제 Hybrid를 Qt로 채택·저장·재열기·내보내고 376절점/1,108요소를 강체 병진. `summary.json`, `geometry-oracle.npz`, `rigid-translation.npz`, 프로젝트, native deck와 `runs/39293372619d4363a56041b663c64890`를 보존.
- 같은 `results-recovery-v2`: 원 A001–A010 전량과 원 RAD 연결 대조, 별도 cache worker의 5→10프레임 증가, 실제 Runner 결과 버튼, 전체 frame 배열과 PNG. 원 run의 h5py 부재 실패 기록/모든 파일 해시를 변경하지 않음.
- `pyramid-profile-independent-01`: 별도 검토자의 실행 파일 선택·재개 변조·채택/Undo/재열기/내보내기 확인. reader 후속 검토는 별도 기록.

위 경로의 공통 루트는 `/workspace/scratch/e9195aa3637a`입니다. 원시 데이터와 검증 binary/runtime는 중앙 checkpoint로 별도 보존하며 Git에는 소스·패치·재현 스크립트·요약·작은 화면만 넣습니다. 원래 adoption-v2 애니메이션은 geometry/alive/ID만 포함합니다. 후속 native-fields-v1은 기본 신규 Engine 출력 카드가 포함된 별도 실제 아핀 3요소 실행 1건이며, native 변위·속도·von Mises와 TH 물리를 검증했습니다. 두 배치를 혼합하거나 원시 없는 배열을 만들지 않습니다.

```bash
python scripts/reconstruction/probe_pyramid_profile_adoption.py \
  --output /path/to/adoption-v2 --inspect-existing
QT_QPA_PLATFORM=offscreen python scripts/reconstruction/probe_pyramid_profile_results.py \
  --adoption /path/to/adoption-v2 --output /path/to/new-results-recovery
```

후처리 Python에는 정식 `gui` 또는 `reconstruction` extra의 `h5py`와 `meshioplusplus`가 있어야 합니다. worker는 임의 PYTHONPATH를 제거하므로 부모 프로세스의 임시 주입만으로 설치를 대신할 수 없습니다. 이번 격리 Python은 `pyramid-profile-validation/product-runtime.venv/bin/python`이며 설치 로그도 같은 상위 폴더에 있습니다. Windows·실제 GPU·원제품 같은 장면 비교, 열/대변형/접촉/MPI/다른 재료 지원은 이 자료로 통과하지 않습니다.

`native-fields-v1`의 `animation-oracle.json/.npz`, `history-oracle.npz`, `summary.json`과 `runs/7bcd0e8b5eef4dec8b8b31eb6eab1d40`에 새 출력의 근거가 있습니다. `probe_pyramid_profile_fields.py --output <경로> --inspect-existing`로 solver 없이 다시 계산합니다. reader/cache 독립 검토는 `pyramid-profile-independent-01/result-review/final`, 신규 기본 출력의 10프레임 물리·실제 Qt 검토는 `native-fields-review/actual-v2`에서 각각 종결되었습니다. 신규 출력 회귀 57 passed, 확인 범위의 남은 P1/P2 없음이며 추가 solver/메싱은 없었습니다.
