# 저장한 CAD 메시를 다시 열고 작업 이어가기

**Netgen CAD 메시 창에서 저장된 표면·Tet 메시를 다시 열 수 있습니다.** 메시와 CAD를 함께 저장한 폴더를 옮겨도 재생성 없이 불러오며, 모델에 적용한 뒤에는 `.caeprep` 프로젝트로 보존할 수 있습니다. 복구 과정에서 원본 CAD를 프로젝트나 해석 파일로 덮어쓰지 않도록 보호합니다.

## 앱에서 사용하는 순서

1. **Mesh → CAD analysis mesh · surface / solid…**를 엽니다.
2. **Open saved mesh…**에서 저장 폴더의 `report.json` 또는 `archive.json`을 선택합니다. 같은 폴더의 `mesh.npz`와 `source.step` 등 CAD 파일도 필요합니다.
3. 메시 형상·품질 경고·영역별 요소 수를 확인하고 재료와 속성을 지정합니다.
4. **Adopt all regions**로 적용합니다. 같은 CAD 영역의 메시가 이미 있으면 교체 내용을 확인하는 화면이 먼저 나옵니다. 확인 전에는 같은 메시를 중복으로 추가하지 않습니다. 교체·채택 모두 Undo/Redo를 사용합니다.
5. 후보만 따로 보관하려면 **Save mesh and source…**, 현재 모델 전체를 보관하려면 프로젝트를 `.caeprep`로 저장합니다.

새 후보 저장은 완성된 패키지를 새 폴더로 게시하며 기존 패키지를 덮어쓰지 않습니다. 읽기·쓰기·품질 요약은 작업 스레드에서 처리합니다. 취소·읽기 실패 시 이전의 유효한 후보를 유지합니다.

| 저장물 | 보관해야 할 것 | 복원하는 내용 |
|---|---|---|
| Netgen CAD 메시 패키지 | `report.json`, `mesh.npz`, `source.*`, 새 형식의 `archive.json`을 포함한 폴더 전체 | 생성된 배열, 면·부품 소유관계, 저장된 경우 요소별 두께와 실제 생성 설정 |
| `.caeprep` 프로젝트 | 프로젝트 파일 | 채택한 메시·재료·속성·CAD 연결과 함께 보존한 CAD 자산 |
| Radioss `.rad` 출력 | 해석 입력과 필요한 INCLUDE | 해석용 메시·카드와 CAD 식별 정보. 독립적인 CAD 원본 보관 파일은 아님 |

과거 패키지에는 생성 옵션이 없을 수 있습니다. 이 경우 화면에 **Original generation settings were not recorded**를 표시하며, 현재 컨트롤의 기본값을 당시 생성 조건으로 취급하지 않습니다. 위 절차는 Netgen 표면/Tet 후보용입니다. Hex·Hybrid 후보의 별도 회수 경로는 [README](../README.md#hex와-저장한-생성-결과-사용)를 참고하십시오.

## 복잡한 두 모델의 실제 복구

2026-12-01 Linux에서 기존 저장 배열을 재사용해 확인했습니다. 원래 비교 NPZ에 없는 CAD 소유관계만 같은 원본에서 읽어 구형 Save 패키지를 구성했습니다. **메시 연결과 좌표를 다시 생성하지 않았습니다.** 시험용 원본 사본을 지우고 패키지를 다른 위치로 옮긴 다음 실제 메뉴·Open 버튼·Qt 파일 선택창으로 열었습니다. 이전 [내부 완료 지점 재생 시험](complex-mesh-session-check.md)과 구분한 새 관측입니다.

| 입력 | 절점 | Tet | CAD 면 / 부품 | 결과 |
|---|---:|---:|---:|---|
| V6 교육용 엔진 블록 | 40,843 | 155,518 | 380 / 1 | 열기·채택·Undo/Redo·저장·재열기·RAD 재독해 통과 |
| Framework 메인보드 출력용 케이스 전체 | 129,546 | 476,248 | 1,875 / 15 | 같은 전체 경로 통과 |

![이동한 V6 패키지를 Open saved mesh로 연 실제 후보 화면](images/saved-mesh-recovery/v6-candidate.png)

![외부 패키지를 제거한 뒤 새 프로세스에서 연 Framework 15부품 프로젝트](images/saved-mesh-recovery/framework-reopened.png)

화면과 형상의 출처: V6는 [Pranjali Chauhan의 공개 교육·시각화 설계](https://www.pranjalichauhan.work/en/projects/v6-engine-cad/), **CC BY-SA 4.0**입니다. Framework는 [Framework Computer Inc.의 공식 출력용 케이스](https://github.com/FrameworkComputer/Framework-Laptop-13), **CC BY 4.0**입니다. 각각 양산 엔진·양산 노트북 섀시 검증으로 일반화하지 않습니다. 추가 화면: [V6 파일 선택](images/saved-mesh-recovery/v6-file-picker.png), [V6 재열기](images/saved-mesh-recovery/v6-reopened.png), [Framework 파일 선택](images/saved-mesh-recovery/framework-file-picker.png), [Framework 후보](images/saved-mesh-recovery/framework-candidate.png).

원시 배열 전체와 CAD 면·부품 소유관계·면적·체적을 대조했습니다. 채택 후에는 모든 절점·Tet 연결과 PART 배정, 재료·속성 연결을 확인했습니다. 저장 뒤 외부 메시 패키지도 제거하고 새 프로세스에서 프로젝트를 열어 CAD 원본 바이트와 모델이 유지되는지 확인했습니다. RAD 내보내기 후에는 해석 카드·요소·소유관계를 다시 읽어 비교했습니다. 시험용 재료를 사용했으며 실제 제품의 재질이나 해석 응답을 검증한 시험은 아닙니다.

## 시간과 메모리

| 단계 | V6, 초 | Framework, 초 |
|---|---:|---:|
| 메뉴·파일 선택·후보 표시 및 대조 | 2.629 | 7.225 |
| GUI 채택·전체 메시 대조 | 5.285 | 14.780 |
| Undo / Redo | 0.092 / 3.060 | 0.210 / 8.142 |
| 프로젝트 저장 | 0.554 | 1.659 |
| 새 프로세스 프로젝트 읽기 / 화면 표시 | 1.656 / 2.751 | 5.523 / 5.307 |
| RAD 출력 / 재독해·대조 | 0.189 / 1.597 | 0.739 / 4.809 |
| 준비·앱 작업과 새 프로세스 전체 합계 | **23.245** | **61.519** |
| 전체 작업 중 최대 RSS, MiB | **924.3** | **1,928.0** |

시간은 화면 갱신과 대조 검사를 포함한 단계 경과 시간입니다. 합계에는 시험 패키지 준비·CAD 대조·앱 시작·종료도 들어갑니다. 공유 호스트에서 각 조건을 1회 측정했으며 반복 평균이나 원제품 대비 성능은 아닙니다. 전용 작업 프로세스와 자식의 RSS를 20 ms마다 합산했습니다. 공유 페이지 중복과 짧은 최대값 누락 가능성이 있습니다. 1 thread, 전체 180초·2.5 GiB 제한 안에서 완료했습니다. 실행 중 제품·검증 코드가 바뀌지 않았습니다.

초기 검사기의 반복 `QTest.qWait` 대기에서는 후보 표시가 약 30초/95초로 길어졌고, 파일 선택을 너무 일찍 수행하면 입력란이 비는 문제도 있었습니다. 앱과 같은 Qt 이벤트 루프로 기다리고 파일명 필드에 실제 키 입력을 보내도록 검사기를 수정한 뒤 위 결과를 얻었습니다. 초기 오류·진단도 보존했으며 이 차이를 메셔 성능 개선으로 보고하지 않습니다.

## 품질과 확인 범위

V6 경계 삼각형은 **2,462 / 60,968개**, Framework는 **10,697 / 183,552개**에 기존 기준의 품질 경고가 있습니다. 후보를 열고 저장할 수 있다는 사실은 해석 적합 판정이 아닙니다. 복구는 저장된 품질 경고를 그대로 보여 주며 나쁜 요소를 없애거나 형상을 줄이지 않습니다.

Linux Qt offscreen과 실제 VTK 화면에서 Qt 입력 API로 실행했습니다. Windows 대형 모델·DPI·실제 데스크톱 마우스 입력은 이 측정에 포함하지 않았습니다. **476,248개를 50만/100만 요소 실증으로 세지 않습니다.** 범용 Hex, 실제 복잡 중립면과 혼합 Pyramid5의 물리 응답 문제도 별도로 남아 있습니다.

패키지 손상·취소·옵션 보존·구버전 원본 경로 보호·중복 채택 방지는 관련 회귀 검사와 독립 코드 검토로 확인했습니다. 새 패키지의 파일 처리와 원본 보호는 Linux/Windows CI 대상이며, 두 대형 CAD의 Windows GUI 실행을 대신하지 않습니다.

## 다시 확인하거나 이어가기

측정값: [V6](images/saved-mesh-recovery/v6-measurement.json), [Framework](images/saved-mesh-recovery/framework-measurement.json). 프로젝트·RAD·이동 가능한 후보 패키지·실패와 진단 기록은 [인계 기록의 복구 파일](../HANDOFF.md#복구-파일)에 함께 보존합니다.

원래 비교 NPZ와 측정 JSON·request JSON·`run-metadata.json`, 원형 CAD를 확보한 환경에서는 다음과 같이 실행합니다. [환경 준비](complex-mesh-session-check.md#재실행)와 별도 GUI/Netgen 런타임을 사용합니다.

```bash
CAELAB_NETGEN_ROOT=/path/to/netgen-runtime \
  /path/to/gui-runtime.venv/bin/python scripts/reconstruction/complex_mesh_session_check.py \
  --npz /path/to/complex-basic/v6_engine_block--tet.npz \
  --through-saved-package --output-directory /path/to/new-saved-mesh-check \
  --timeout 180 --memory-gib 2.5
```

새 계산 없이 앱에서 작업만 재개하려면 백업의 `.caeprep`를 열거나, `legacy-package-for-replay.zip`을 새 폴더에 풀고 위 **Open saved mesh…**에서 `report.json`을 선택하면 됩니다.
