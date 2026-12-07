# Solid Wedge6 native solver 검증과 재개 자료

2026-12-07. **별도 소스 수정본의 Hex8·solid Wedge6·Tet4 경로를 LAW1 / Isolid17 / Ismstr4 / Linux 배정도 / 1 프로세스·1 스레드에 한정해 연결했습니다.** 기존 OpenCourant `20261011` 지원표는 그대로입니다. 이 연구는 소변형 구조 Lagrange 해석의 작은 물리 시험이며 접촉·소성·파괴·열·질량 조정·ALE·MPI·Windows 검증을 포함하지 않습니다. 새 Wedge 프로필은 Pyramid5도 허용하지 않습니다. 기존 Pyramid 프로필은 별도로 유지됩니다.

[실제 수치](physical-validation.json), [소스·빌드·실행 파일 해시](source-build-manifest.json), [추가 소스 패치](patches/0006-integrate-solid-wedge-mass.patch)를 함께 보존합니다. 바이너리·runtime·원시 RAD/TH/CSV·실패 기록은 Git 밖의 재개 묶음에 있습니다. 해당 묶음은 `manifest.json`, `OpenCourant/`, `corresponding-source/`, `recordings/`, `validation/`으로 구성됩니다. 컴파일러 전체나 다른 CAD/메시를 포함하지 않습니다.

## native 연결과 배포본의 결함

공식 [PENTA6 설명](https://help.altair.com/hwsolvers/rad/topics/solvers/rad/penta6_starter_r.htm)은 이를 Isolid15 thick shell로 구분합니다. 일반 3차원 솔리드 Wedge는 [BRICK 설명](https://help.altair.com/hwsolvers/rad/topics/solvers/rad/brick_starter_r.htm)의 반복 코너 퇴화 요소로 작성해야 합니다. [Solid Elements 안내](https://help.altair.com/hwsolvers/rad/topics/solvers/rad/solid_elements_r.htm)도 퇴화 요소의 질량 분포에 주의를 요구합니다.

| 경계 | 실제 연결 |
|---|---|
| 후보·중립 메시 | Gmsh type 6, 서로 다른 여섯 절점 `(a,b,c,d,e,f)` |
| solver 입력 | `/BRICK`의 `(a,b,c,c,d,e,f,f)` |
| 프로젝트 재열기·viewport | 명시적인 Wedge marker와 일치하는 solver 요구조건을 함께 확인한 뒤 물리 여섯 절점으로 표시 |

이 매핑은 두 삼각면과 세 사각면의 방향을 유지합니다. 8개 Q1 형상함수에서 같은 물리 절점의 두 함수를 합치면 6절점 솔리드 Wedge의 선형 삼각형×선형 축 방향 형상함수가 됩니다. 셀을 thick shell이나 여러 Tet으로 바꾸지 않습니다. marker가 없거나 다른 프로필이면 원래 BRICK 연결을 보존합니다.

직각 Wedge의 체적은 `0.5 mm³`, 균일 밀도 중심은 `(1/3,1/3,0.5) mm`입니다. 기존 배포본의 Isolid1·14·17·24 × 인장·전단 8조건은 총질량·응력·체적·에너지는 맞았지만, Starter의 중심이 모두 `(0.25,0.5,0.5) mm`였습니다. 같은 질량을 8개 코너에 나누면 반복된 물리 절점 두 개가 각각 과도한 질량을 받습니다. 정상 종료만으로 지원을 열 수 없는 이유입니다.

기존 배포본의 자유 top-Z 3절점 시험도 실패했습니다. 균일 모드의 이론 주기에 대한 세 절점의 관측 비는 `0.8260`, `0.9599`, `1.5899`였고 진폭 비는 `0.8671`, `1.9592`, `1.3592`였습니다. 세 절점은 서로 묶지 않았고 변위를 강제하지 않았습니다. 잘못된 질량 조립이 실제 운동방정식의 응답을 바꿉니다.

## 소스 수정

상류 기준은 OpenCourant `cb760c206e346eff12161a2268b134ef9d48a4ef`입니다. 먼저 [보존한 Pyramid 패치 5개](../pyramid5-native-20261201/patches/)를 적용한 뒤 이 디렉터리의 6번 패치를 적용했습니다.

새 인식 함수는 서로 다른 여섯 물리 절점이라는 조건만으로 승인하지 않습니다. 두 반복 쌍이 참조 BRICK의 같은 사각면에 있는 서로 평행한 반대 모서리인지 확인합니다. 잘못된 교차·대각 반복은 거부합니다. 이 유효한 Wedge 패턴을 기존 형상함수 체적·절점 질량 적분 경로에 연결했습니다.

| 소스 | 변경 |
|---|---|
| `common_source/elements/pyramid8_integrals_mod.F90` | Wedge 패턴 인식과 Pyramid/Wedge 공통 dispatch 추가. 기존 적분·질량 state 조립 함수 유지 |
| `starter/.../s8zinit3.F` | 유효한 Wedge의 실제 절점 질량과 part 질량·첫 모멘트·관성·운동량·KE를 적분값으로 조립 |
| `engine/.../s8eforc3.F` | 같은 물리 질량 가중치와 적분체적을 평균장·전역 balance에 사용 |

앱에서 출력 응력이나 COM에 보정 상수를 곱하지 않습니다. solver가 사용하는 실제 절점 질량을 고쳤습니다. 단독 affine Wedge의 물리 여섯 절점 질량은 각각 `ρV/6`입니다. 반복 코너의 두 몫을 합해 그 값이 됩니다.

수치 모듈은 4형상×24개의 참조 정육면체 회전, 96조건에서 독립 `3×3×3` 적분과 비교했습니다. 체적·절점 질량·열질량·첫 모멘트·관성·운동량·KE 최대 절대 차이는 `5.69e-14` 미만입니다. 잘못된 패턴 4개와 반전 Jacobian도 거부했습니다. 기존 Pyramid의 96조건은 그대로 통과했습니다.

## 실제 solver 결과

Wedge 단독, 면을 공유하는 Hex/Wedge/Tet 연결, 기울인 연결의 인장·전단 6조건을 실제 Starter→Engine→TH 변환으로 실행했습니다. 독립 입력은 제품 writer를 사용하지 않습니다. 한 실행 단계의 시간 상한은 30초, 주소 공간 상한은 3 GiB이며 한 스레드만 사용했습니다. 원시 로그와 원자적으로 갱신하는 `ACTIVE.json`을 남겼습니다.

| 확인량 | 새 실행본 결과 |
|---|---:|
| 단독 Wedge 질량 | `3.9e-9 Mg`, 해석값과 일치 |
| 단독 Wedge 초기 COM | `(0.3333333333333, 0.3333333333333, 0.5) mm` |
| 모든 연결 모델의 초기 COM | 독립 체적 모멘트와 일치 |
| 평균 응력·8개 적분점 응력 최대 상대 오차 | `7.30e-5` 미만 |
| 총 내부에너지·요소 에너지 밀도 최대 상대 오차 | `4.91e-5` 미만 |
| 요소 체적 최대 상대 오차 | `3.02e-7` 미만 |
| 질량 가중 KE / 운동량 최대 상대 오차 | `9.10e-8` / `4.63e-7` 미만 |

자유 진동 시험은 아래쪽 세 절점을 고정하고 모든 X/Y 변위를 고정합니다. 위쪽 세 절점의 Z 자유도는 각각 독립적으로 남기고 초기 속도만 `1 mm/s`로 지정합니다. 균일 인장 모드의 이론 각진동수는 `ω² = 2 C₃₃₃₃/(ρh²)`이며 `C₃₃₃₃ = E(1−ν)/((1+ν)(1−2ν))`입니다.

| 자유 DOF 결과 | 관측값 |
|---|---:|
| 이론 주기 | `7.379979854591389e-7 s` |
| 새 solver 주기 | 약 `7.37910109e-7 s` |
| 최대 주기 오차 | `0.01191%` |
| 최대 진폭 오차 | `0.03438%` |
| 초기 KE | `9.75e-10`, 해석값과 일치 |
| 총 IE+KE 최대 상대 변동 | `0.07152%` |
| 세 자유 절점 사이 최대 변위 편차 / 이론 진폭 | `8.52e-8` 미만 |

새 실행본으로 기존 Pyramid 아핀 6조건, Pyramid 자유 apex 진동 1조건, 순수 Hex/Tet 대조 2조건도 통과했습니다. 새 프로필의 허용 요소 범위를 Pyramid까지 확장했다는 뜻은 아닙니다.

## 제품 경계

`opencourant-solid-wedge6-law1-20261207-linux64-dp`는 정확한 실행 파일 쌍을 선택해야 합니다. Starter SHA-256은 `cec537afac28aa08f70b06ab2ac73c0057de196478bdc24641c38377534e05fa`, Engine은 `852ed566ec6b4c8fc4dc0b50b5585c319f72d83aacf0ec4d073d6be1d0823956`입니다. 같은 이름이나 같은 소스로 다시 빌드한 다른 파일을 자동 승인하지 않습니다.

기존 release gate와 Pyramid 프로필은 별도입니다. Wedge 프로필은 실제 모든 물리 요소를 검사하고 요소→PART→PROP/MAT가 참조하는 LAW1·Isolid17·Ismstr4를 확인합니다. 미사용 속성은 보존할 수 있지만 활성 요소가 미지원 속성을 하나라도 참조하면 거부합니다. 전역 해석 옵션은 전체를 검사합니다. 기존 Pyramid의 모든 정의 검사 계약은 바꾸지 않았습니다.

후보의 CAD/외피/면 소유·품질·전체 연결 검사와 native 필드로 반올림한 좌표의 재검사를 유지합니다. generic 메시의 여섯 절점은 writer에서만 8코너로 바뀝니다. 프로젝트의 marker와 경로 없는 solver 요구조건을 저장하고, 내보내기·Runner snapshot·재시작·각 실행 단계 직전에는 실제 바이너리와 입력 hash를 다시 확인합니다. 아래 자동 검사는 fake 실행 파일로 이러한 연결 계약을 확인하며, 위의 native 물리 실증과 구분합니다.

```bash
python -m pytest -q tests/test_solid_wedge_geometry.py tests/test_solid_wedge_profile.py \
  tests/test_solver_capabilities.py tests/test_experimental_generated_adoption.py
```

## 소스부터 재현

소스 패치와 [라이선스](LICENSE.md)는 AGPL-3.0-or-later이며 [상류 저작권 고지](UPSTREAM-COPYRIGHT.md)를 유지합니다. extlib/CFG의 별도 고지는 재개 묶음에 함께 있습니다. 해당 라이브러리를 앱 Git에 추가하지 않습니다. 상류 source archive와 적용한 모든 패치는 binary 재개 묶음의 `corresponding-source/`에도 포함합니다.

`REA`, `WORK`, `SOLVER`, `TOOLS`는 각각 이 저장소·새 실험 폴더·별도 source checkout·격리 compiler prefix의 절대 경로입니다.

```bash
git clone --filter=blob:none https://github.com/OpenCourant/OpenCourant.git "$SOLVER"
git -C "$SOLVER" checkout cb760c206e346eff12161a2268b134ef9d48a4ef
git -C "$SOLVER" apply "$REA"/docs/research/pyramid5-native-20261201/patches/000*.patch
git -C "$SOLVER" apply "$REA"/docs/research/wedge6-native-20261207/patches/0006-integrate-solid-wedge-mass.patch
```

`EXTLIB_VERSION.json`이 지정한 v82 ZIP을 SHA-256 `2d0365018e67dd4813e6a2cf2ebf19d00d4771aa1aeb9b9706b7ea45fbb56982`와 대조해 checkout 아래에 풉니다. 정확한 다운로드 주소는 source manifest에 있습니다. 기존 [43패키지 compiler lock](../pyramid5-native-20261201/conda-linux-64.lock.txt)을 사용합니다.

```bash
micromamba create -y -p "$TOOLS" \
  -f "$REA/docs/research/pyramid5-native-20261201/conda-linux-64.lock.txt"
bash "$REA/docs/research/wedge6-native-20261207/build-isolated-linux.sh" \
  "$SOLVER" "$TOOLS" "$WORK/build-logs"
```

native 수치 모듈만 먼저 확인할 수 있습니다.

```bash
mkdir -p "$WORK/unit"
"$TOOLS/bin/x86_64-conda-linux-gnu-gfortran" -cpp -DMYREAL8 -O0 -g -fcheck=all \
  -J "$WORK/unit" -o "$WORK/unit/wedge6_integrals_driver" \
  "$SOLVER/common_source/modules/precision_mod.F90" \
  "$SOLVER/common_source/elements/pyramid8_integrals_mod.F90" \
  "$REA/docs/research/wedge6-native-20261207/wedge6_integrals_driver.F90"
python "$REA/scripts/reconstruction/check_solid_wedge_native_integrals.py" \
  --driver "$WORK/unit/wedge6_integrals_driver" --output "$WORK/unit/oracle"
```

실제 물리 시험은 별도 전용 환경 변수를 사용합니다. `CONVERTER`는 기존 공식 release의 `th_to_csv_linux64_gf` 경로입니다.

```bash
CAELAB_SOLID_WEDGE_STARTER="$SOLVER/exec/starter_linux64_gf_db" \
CAELAB_SOLID_WEDGE_ENGINE="$SOLVER/exec/engine_linux64_gf_db" \
CAELAB_SOLID_WEDGE_CONVERTER="$CONVERTER" OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 \
python -m pytest -q "$REA/tests/test_generated_solid_wedge_solver.py" \
  --basetemp="$WORK/new-native-results"
```

빌드 경로·날짜 등의 차이로 재빌드 SHA는 달라질 수 있습니다. 새 파일은 별도 물리 확인과 프로필 등록 전까지 기존 고정 pair로 인정되지 않습니다. 보존한 원 실행 파일을 복구하는 경우에는 manifest의 두 SHA를 그대로 확인합니다.
