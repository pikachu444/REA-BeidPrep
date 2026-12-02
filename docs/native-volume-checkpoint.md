# Native 체적 최적화의 정확한 상태 저장

브러시 하우징의 `.vol` 또는 배열로 다시 만든 크기장은 생성 당시 Netgen의
LocalH와 다릅니다. 그 상태에서 얻은 최적화 개선을 원래 계산의 정확한 재개로
취급할 수 없습니다. 새 저장 경로는 native Mesh와 **실제 원래 크기장**을 함께
보존합니다. 기존 CAD 메시 결과 패키지와 별도의 `.ngopt` 파일입니다.

Linux 앱의 CAD 메시 창에서 직렬 선형 Tet4의 추가 품질 최적화 `ms` **호출 직전**에
일시정지할 수 있습니다. 같은 CPU·런타임으로 다시 열면 원래 크기장과 고정점을 복원해
해당 호출을 처음부터 한 번 실행합니다.

## 앱에서 멈추고 다시 열기

1. **CAD analysis mesh** 창에서 원형 CAD, **Solid tetrahedra**, 메시 크기와 **Mesher threads = 1**을 선택합니다.
2. **Generate Tet mesh and pause before optimization…**을 누르고 복구 폴더를 저장할 위치를 고릅니다. 추가 품질 개선이 필요한 경우 작업이 멈추고 원본 CAD·메시 설정·실제 native 상태를 담은 폴더가 만들어집니다. 품질 경고 요소가 없는 모델은 생성한 메시를 바로 채택할 수 있습니다.
3. 창이나 앱을 닫은 후 **Resume Tet optimization…**에서 그 폴더의 `tet-optimizer.json`을 선택합니다. 본인이 만든 신뢰할 수 있는 복구 폴더를 사용합니다. 원래 CAD를 옮긴 경우에도 폴더 안의 사본과 기록한 설정으로 재개됩니다.
4. 모든 바디에서 품질·체적·CAD 경계 보존을 검사한 뒤 후보가 표시됩니다. **Adopt all regions**로 모델에 반영하거나 **Save mesh and source…**로 최종 메시를 저장합니다. 재개 도중 취소하면 같은 복구 폴더에서 다시 시작할 수 있습니다.

둥근 L 브래킷과 V6 엔진 블록에서 실제 Qt 창의 취소 버튼으로 재개된 worker를 native 호출 직후 종료하고 새 worker로 다시 열었습니다. 세 경우 모두 연속 실행과 재개한 실행의 native 후보 9개 배열과 최종 후보 11개 배열이 같았습니다. 모델 채택·Undo/Redo·프로젝트 저장·재열기도 확인했습니다.

| 입력 | 목표 크기 | 최적화 전 Tet | native 후보 Tet | 품질 0.2 미만 요소 | 실제 채택 |
|---|---:|---:|---:|---:|---|
| 둥근 L 브래킷 | 1 mm | 15,698 | 15,694 | 12 → 11 | 개선된 15,694 Tet |
| 둥근 L 브래킷 | 2 mm | 3,785 | 3,784 | 1 → 1 | 원래 3,785 Tet |
| V6 엔진 블록 | 12.5 mm | 165,356 | 164,874 | 204 → 175 | 원래 165,356 Tet |

V6는 품질 경고가 29개 줄었지만 최저 품질이 0.029113764에서 0.029112466으로 떨어져 원본을 보존했습니다. [모델 출처와 SHA-256](complex-meshing-inputs.json) · [실측 결과와 체크포인트 크기](measurements/tet-optimizer-recovery-20261202.json)

이 복구 지점은 CAD 가져오기와 초기 Tet 생성 이후에 만들어집니다. Windows·MPI·고차 요소와 진행 중인 C++ 반복 내부에서의 재개는 지원 범위 밖입니다.

| 보존 상태 | 처리 |
|---|---|
| 절점·요소·영역·식별 관계·native 형상 | 기존 native Mesh archive 사용 |
| LocalH | 각 레이어의 실제 grading-box 그래프, 배열 길이·빈 슬롯·공유 alias까지 저장 |
| 크기 제한 | global H, minimum H, 도메인별 max H 배열 |
| 고정점 | lockedpoints를 별도 저장한 뒤 point type 재계산 |
| 최적화 호출 | `ms`, 반복 수, badness 지수, 도메인 선택, nthreads=1, parallel_meshing=True 명시 |
| 재개 조건 | native 형식·source/ABI, 실제 로드된 라이브러리 해시, Python·CPU 정보와 옵션 일치 |

LocalH의 슬롯은 바디 ID가 아니라 **MeshPoint의 layer**입니다. 슬롯이 하나이면
여러 레이어가 그 슬롯을 참조하는 기존 fallback도 유지합니다. 새 protocol은
기존 `Mesh::DoArchive` 또는 pickle의 layout/version 규칙을 바꾸지 않습니다.
전용 archive만 pinned source의 layout을 명시합니다. 일반 CAD 기능은 이 추가
기능이 없는 기존 런타임에서도 기존 조건에 따라 사용할 수 있습니다.

`before_call`은 아직 실행하지 않은 한 번의 호출을 보존합니다. worker가 죽으면
그 파일에서 같은 호출 전체를 다시 실행합니다. `after_call`은 완료 기록이며
자동으로 재실행하지 않습니다. **한 번의 ms3은 세 번의 ms1과 같다고 가정하지
않습니다.** 호출마다 native bad-element prepass가 실행되기 때문입니다.

파일은 같은 디렉터리의 임시 완결본에 작성하고, 체크섬·runtime·recipe 검사와
native 복원을 통과한 뒤 원자적으로 발행합니다. 취소나 검증 실패는 이전 완성
파일을 남깁니다. 복원 후 메시/크기장을 직접 수정했거나 runtime이 바뀌면 pending
호출을 거부합니다. 이 native archive는 신뢰하는 로컬 worker용이며, 임의 외부
바이너리를 안전하게 읽기 위한 범용 교환 포맷이 아닙니다.

## 사용과 재현

새 런타임은 [pinned build recipe](../scripts/reconstruction/netgen-edge-parameters/README.md)의
0011 패치를 포함합니다. 원본 런타임 위에 설치하지 않고 새 경로에 설치합니다.
`source-lock.json`의 모든 패치를 설치 전에 해시 검사하며, portable 배포 자산도
같은 lock에서 열거합니다. 패치와 상류 코드는 LGPL-2.1입니다.

```python
from caelab_prep.reconstruction.native_volume_checkpoint import (
    VolumeOptimizerRecipe, save_volume_checkpoint, load_volume_checkpoint,
)
recipe = VolumeOptimizerRecipe()  # ms / 3 / opterrpow 2 / one native thread
# mesh는 완료된 native 호출 뒤 독점 소유해야 합니다.
save_volume_checkpoint("pending.ngopt", mesh, recipe, provenance={"request_sha256": "..."})
# 같은 검증 runtime의 새 프로세스에서:
state = load_volume_checkpoint("pending.ngopt", expected_recipe=recipe)
state.run_pending()
save_volume_checkpoint("complete.ngopt", state.mesh, state.recipe,
                       phase=state.phase, call_id=state.call_id, provenance=state.provenance)
```

생성 요청·제품 CAD 식별·경계/품질 채택 규칙과 기존 후보 패키지의 보존은 호출자의
책임입니다. 이 API는 최적화 결과가 해석에 적합하다는 판정이나 품질 gate를
대신하지 않습니다. native worker의 기존 시간·메모리 한도도 그대로 적용해야 합니다.

작은 실제 회귀는 `scripts/reconstruction/probe_native_volume_checkpoint.py`입니다.
서로 다른 두 실제 레이어/두 바디, 비균일 크기장, 빈 슬롯, 공유 alias,
고정 내부점이 있는 native mesh를 저장하고 새 프로세스에서 동일한 호출을
실행해 배열 전체와 크기 질의를 비교합니다. 원 native 실행과 새 프로세스 결과를
별도 NPZ로 보존합니다. 실행 결과는 아래 표에 기록했습니다.

실제 Qt 중단·재개 회귀는 `tests/reconstruction/test_cad_optimizer_recovery.py`입니다.
고정 Netgen 빌드 위치를 `BEIDPREP_NETGEN_CHECKPOINT_ROOT`에 지정합니다.
옵션 `BEIDPREP_TET_RECOVERY_EVIDENCE`로 화면과 측정 JSON을 보관할 수 있습니다.
임의의 원형 CAD는 `BEIDPREP_TET_RECOVERY_SOURCE`와 `BEIDPREP_TET_RECOVERY_SIZE`를 지정해
동일한 검증을 실행합니다. 원시 후보 배열 대조용 `BEIDPREP_TET_OPTIMIZER_AUDIT`는 기본 꺼짐입니다.

## 상태 범위의 소스 근거

[pinned Netgen 96e5682](https://github.com/NGSolve/netgen/tree/96e5682f6ea43ba77ba3bb2ae4bb4bd1791f506e)의
`libsrc/meshing/meshclass.cpp::DoArchive/GetH/CalcSurfacesOfNode`,
`meshclass.hpp::lochfunc/lockedpoints`, `localh.cpp::DoArchive`,
`meshfunc.cpp::OptimizeVolume`, `smoothing3.cpp` 및 `improve3.cpp`를 대조했습니다.
일반 Mesh archive에 없는 상태를 새 format에 추가하고, topology 등 재생 가능한
cache는 원 native 경로로 다시 구성합니다. hp/refinement state, 고차/비Tet 볼륨,
별도 user data/point curves, MPI build는 v1에서 명시적으로 거부합니다.

## 작은 실제 검증 결과

| 입력 | 상태 | 새 프로세스 결과 |
|---|---|---|
| 10절점·8 Tet, 두 바디·두 실제 레이어 | 서로 다른 비균일 H, 슬롯 `[0, 1, null, 0]`, 내부 고정점 1개 | 저장 전/후 각각 19종 배열·질의가 연속 실행과 정확히 일치. 고정점/외피 유지, 자유 내부점 이동 |
| 같은 두 레이어, LocalH 슬롯 하나 | 기존 단일 슬롯 fallback | 저장 전/후 19종 배열·질의 정확히 일치 |
| 작은 CAD 두 바디, 71절점·142 Tet·122 Tri | 생성 시 H, 두 도메인 max H 0.32/0.55 | 저장 전/후 23종 배열·질의 정확히 일치. CAD 면/바디 수, 질량·중심·이름과 native 경계/영역도 일치 |

측정용 parent와 fresh child를 합한 최대 RSS는 각각 141.34/141.25/145.32 MiB,
전체 시간은 1.52/1.40/1.48초였습니다. 각 native 호출은 nthreads=1이며,
이 값을 프로세스의 모든 OS thread 수가 1이라는 뜻으로 사용하지 않습니다.
이 작은 사례의 저장/복원 동등성은 큰 모델의 비용이나 품질 개선을 보증하지 않습니다.

독립 검토에서 두 수동 fixture의 자유 내부점 1개가 native `ms` 호출 중
layer 2에서 1로 바뀌는 기존 동작도 확인했습니다. LocalH 슬롯/그래프와 질의는
유지되지만, optimizer가 point layer까지 불변으로 유지한다는 뜻은 아닙니다.
연속 실행과 복원 실행에서 같은 변경이 발생했으며, checkpoint는 각 저장
시점의 실제 layer를 보존합니다. 이 패치에서 기존 optimizer의 layer 변경
동작을 수정하거나 서로 다른 native 계산을 같다고 처리하지 않았습니다.

실제 native 호출에서도 잘린/변조된 payload, 다른 형식, 수정된 복원 크기장,
활성 2-thread TaskManager, Prism, 고차와 refinement 이력을 거부했습니다.
복원된 공유 H를 수정하면 alias 슬롯만 함께 바뀌고 다른 레이어는 유지됐습니다.
발행 직전 취소 후 이전 파일은 바이트가 같고 임시 파일은 남지 않았습니다.
기존 `.vol`은 여전히 LocalH가 없으며, 기존 pickle은 이 pinned build의 version
검사에서 거부됩니다. 새 형식 때문에 그 일반 archive 규칙을 우회하지 않았습니다.

추가 Python·패키징 검사 74개가 통과했습니다. 실제 native 회귀를 자동 실행하는
한 검사는 별도 runtime 환경변수 미설정으로 이 묶음에서 skip됐고, 위의 실제
전용 probe와 구분합니다. 기존 runtime의 CAD 검사는 여전히 usable이며 새
checkpoint capability는 false, 새 runtime에서는 실제 native round-trip 후 true입니다.
Windows 실기기 빌드/portable 검사와 Windows 정확 재개는 아직 미확인입니다.

초기 fixture의 미생성 layer 슬롯 접근, `Add(MeshPoint)`의 XYZ 전용 복사,
OCCT와 meshing Point 타입 혼동은 harness에서 고쳤습니다. 기본 생성되는 빈
BisectionInfo를 refinement로 오인한 native 지원 검사도 수정했습니다.
실패·후속 결과, 실행한 probe 소스의 해시와 원문은 모두 별도로 보존했습니다.
[최종 native 빌드·작은 관측 기록](../scripts/reconstruction/netgen-edge-parameters/checkpoint-build-record.json)에
패치/코드·실행 파일과 결과를 연결했습니다. 정확 재개에는 checkpoint뿐 아니라
그 파일에 결합된 원래 runtime도 보관해야 합니다.
