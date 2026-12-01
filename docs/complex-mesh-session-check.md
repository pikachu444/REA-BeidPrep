# 복잡 메시의 앱 작업 확인

2026-12-01 Linux 실측. **두 공개 CAD의 저장된 메시로 후보 표시 → GUI 채택 → Undo/Redo → 저장 → 새 프로세스 재열기 → native RAD 출력·재독해까지 통과했습니다.** 새 메시를 생성하지 않았습니다.

이 문서는 내부 완료 지점에 후보를 복원한 당시 관측을 보존합니다. 이후 추가한 **Open saved mesh…의 실제 메뉴·파일 선택과 이동한 패키지 복구**는 [별도 사용법·측정](saved-cad-mesh-recovery.md)에 있습니다. 아래 수치를 새 기능의 측정값으로 덮어쓰지 않았습니다.

| 입력 | 절점 | Tet 요소 | 부품 | 보존 후보 이후 앱 작업 |
|---|---:|---:|---:|---|
| V6 교육용 엔진 블록 | 40,843 | 155,518 | 1 | 전체 경로 통과 |
| Framework 메인보드 출력용 케이스 전체 조립체 | 129,546 | 476,248 | 15 | 전체 경로 1회 통과 |

전체 절점 좌표·요소 연결·부품 소유관계와 재료/속성 연결이 저장·재열기·출력 뒤 유지됐습니다. Undo는 채택 전 상태로 돌아갔고, Redo는 채택한 전체 메시와 부품을 복원했습니다. 원형 CAD도 작업 문서에 함께 저장됐습니다. 시험용 재료와 SOLID 속성을 명시적으로 배정했으며 실제 제품의 재질 구성을 재현한 시험은 아닙니다.

## 실제 화면과 입력

V6는 Pranjali Chauhan의 공개 교육·시각화용 엔진 설계입니다. 원형 380면·1솔리드를 유지했습니다. 출처: [작가의 V6 Engine CAD](https://www.pranjalichauhan.work/en/projects/v6-engine-cad/), **CC BY-SA 4.0**. 양산 엔진 설계로 표시하지 않습니다.

![V6 메시를 작업 문서에서 새로 열고 전체 형상을 맞춘 실제 화면](images/complex-session/v6-reopened.png)

Framework는 실제 메인보드를 위한 공식 3D 출력 케이스 예제입니다. 원형 1,875면·15솔리드와 15개 부품을 유지했습니다. 출처: [Framework Computer Inc.](https://github.com/FrameworkComputer/Framework-Laptop-13), **CC BY 4.0**. 양산 Laptop 13 섀시 CAD는 아닙니다. 위 형상 화면에도 각 원작자·라이선스 출처가 적용됩니다.

![Framework 15부품 메시를 새 프로세스에서 재열고 표시한 실제 화면](images/complex-session/framework-reopened.png)

채택 전 실제 후보 화면도 보존했습니다: [V6 후보](images/complex-session/v6-candidate.png), [Framework 후보](images/complex-session/framework-candidate.png).

## 단계별 시간과 메모리

표의 시간은 검사·화면 갱신을 포함한 단계 경과 시간입니다. 메모리는 전용 작업 프로세스와 자식 프로세스의 RSS를 20 ms 간격으로 관측한 단계별 최대값입니다. 다른 비교 작업이 같은 호스트에서 진행 중이었으며 반복 평균은 아닙니다. 공유 페이지가 중복 계산될 수 있고 짧은 메모리 최대값은 놓칠 수 있습니다.

| 단계 | V6: 초 / MiB | Framework: 초 / MiB |
|---|---:|---:|
| 저장 후보 복구·원형 대조 | 1.051 / 116.7 | 5.164 / 174.5 |
| GUI 시작·기본 모델 준비 | 2.028 / 511.3 | 1.875 / 480.4 |
| 후보 표시 | 2.568 / 708.5 | 5.346 / 1,049.2 |
| GUI 채택·전체 메시 대조 | 4.364 / 941.1 | 15.238 / 1,831.1 |
| Undo | 0.087 / 904.1 | 0.215 / 1,701.4 |
| Redo | 3.129 / 946.1 | 9.098 / 1,832.9 |
| 작업 문서 저장 | 0.585 / 946.1 | 1.718 / 1,769.1 |
| 새 프로세스 재열기 | 1.874 / 224.2 | 6.725 / 695.3 |
| 재열기 후 Fit·렌더 | 3.416 / 769.9 | 6.262 / 1,286.6 |
| native RAD 출력 | 0.292 / 819.5 | 0.762 / 1,500.3 |
| 출력 파일 재독해·전체 대조 | 1.525 / 927.5 | 4.678 / 1,841.4 |

V6의 GUI 작업 프로세스 전체는 **14.738초**, 환경을 분리한 재열기·출력 프로세스는 **8.161초**였습니다. Framework는 각각 **40.897초**, **20.518초**, 합계 **61.415초**였습니다. Framework 전체 작업에 적용한 180초·2.5 GiB 제한을 넘지 않았고 재시도하지 않았습니다. 최대 메모리는 V6 **946.1 MiB**, Framework **1,841.4 MiB**였습니다.

저장 문서와 native 출력 크기는 V6 **3.44 MB / 10.84 MB**, Framework **9.84 MB / 33.54 MB**였습니다. 원래 형상에서 생긴 경계 삼각형을 별도 물리 shell로 중복 채택하지 않았습니다.

## 확인 범위와 남은 한계

- 후보는 보존 배열을 CAD 메시 다이얼로그에 복원한 뒤 실제 채택 버튼으로 진행했습니다. 부족한 부품 소유관계만 원형 CAD에서 다시 읽었습니다. 이번 측정은 새 메시 생성이나 일반 사용자의 저장 후보 열기 기능을 검증한 결과가 아닙니다.
- **476,248개를 50만 또는 100만 요소 실증으로 올려 세지 않습니다.** 해당 크기의 CAD 전체 앱 작업은 미확인입니다. 별도의 100만 요소 품질 계산만 수행한 결과와 합산하지 않습니다. 이번에 해석기를 실행하거나 해석 정확도를 판정하지 않았습니다.
- Linux Qt offscreen에서 실제 VTK 화면을 확인했습니다. Windows·DPI·실제 데스크톱 입력은 미확인입니다. 성능 측정 당시 첫 채택 뒤 자동 화면 맞춤이 부족해 최종 화면은 **Fit** 액션으로 맞췄습니다. 이후 빈 화면에 처음 메시를 채택할 때 자동으로 맞추도록 수정했고, 작은 실제 GUI 입력으로 첫 메시 표시와 기존 사용자의 회전·확대 상태 유지 2조건을 확인했습니다. 위 성능 수치는 그 수정 전 관측을 보존했습니다.

처음의 VTK 9.3.1 환경은 화면 초기화에서 종료됐고, 요구 버전에 맞춘 VTK 9.7.2와 별도 GUI 환경에서 실제 표시를 확인했습니다. 첫 검사기가 새 파일 import 식별자까지 같아야 한다고 판정한 오류는 수정했으며, 기존 성공한 GUI/저장은 보존하고 재열기·출력만 새 환경에서 확인했습니다. Framework는 처음부터 분리 환경에서 실행했습니다.

환경: Python 3.12.14, NumPy 2.3.5, PySide6 6.12.0, VTK 9.7.2, psutil 7.2.2. 측정 원자료와 실패 기록은 [V6 GUI](images/complex-session/v6-gui-batch.json), [V6 최종 재열기](images/complex-session/v6-reopen-batch.json), [Framework 전체](images/complex-session/framework-batch.json), [초기 환경 실패](images/complex-session/v6-vtk931-failure.json)에 보존했습니다. V6의 최종 판정은 완료된 GUI 단계와 새 환경의 완료된 재열기 단계를 함께 사용합니다.

## 재실행

실행기: [complex_mesh_session_check.py](../scripts/reconstruction/complex_mesh_session_check.py). CAD 비교 환경과 GUI 의존성을 분리하고 새 출력 폴더를 사용합니다.

```bash
python -m venv --system-site-packages /path/to/gui-runtime.venv
/path/to/gui-runtime.venv/bin/python -m pip install -e . vtk==9.7.2 PySide6==6.12.0 psutil

CAELAB_NETGEN_ROOT=/path/to/netgen-runtime \
  /path/to/gui-runtime.venv/bin/python scripts/reconstruction/complex_mesh_session_check.py \
  --npz /path/to/complex-basic/v6_engine_block--tet.npz \
  --output-directory /path/to/new-session-check --timeout 180 --memory-gib 2.5
```

원래 측정 JSON·request JSON·`run-metadata.json`은 NPZ와 같은 폴더에 있어야 하며 원형 CAD도 필요합니다. Framework는 입력을 `assembly-comparison/surface/framework_mainboard_case_assembly--tet.npz`로 바꿉니다. 출력 프로젝트·RAD 이름은 입력별로 구분합니다.

이미 완료된 GUI/저장 배치의 작업 문서만 새로운 환경에서 재열려면 다음 명령을 사용합니다. 이 경우 CAD를 다시 읽거나 메시를 다시 생성하지 않습니다.

```bash
/path/to/gui-runtime.venv/bin/python scripts/reconstruction/complex_mesh_session_check.py \
  --reopen-from /path/to/completed-gui-batch \
  --output-directory /path/to/new-reopen-check --timeout 180 --memory-gib 2.5
```
