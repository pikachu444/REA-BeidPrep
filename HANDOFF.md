## 2026-12-02 00:36 KST · 거리 불연속 수정

원형 3D edge와 surface상의 pcurve를 섞어 계산하는 경계 전환에서 native 거리차가 약 0.00155 mm 뛰는 구간을 재현했다. 새 `ParametricFaceDistance`는 같은 원형 곡면상의 pcurve를 경계로 사용하며, 첫 불연속 구간을 해결해 잔차 2.92e-10 mm를 얻었다. 이는 별도의 명시적 거리 표현이다. 기존 기본 경로나 수락 기준을 조용히 바꾸지 않았다. 두 번째 실패좌표는 Grad+Tree 후보 합집합으로 회복했다(잔차8.67e-8 mm). 독립65×65 UV격자+16개L-BFGS-B 시작점의 최단거리와1.77e-14 mm 차이로 일치했다. 현재 새 전체 면 실행은 `midmesh-duct-cubic-08`이며 원형 surface/pcurve 거리 표현을 명시적으로 선택한다. 기존native거리 결과는별도로기록한다. 다음은새계산의최종BREP·독립표본검증이다.

## 원격 코드와 계산 복구

- 직접 Git HTTPS 연결은 이 실행환경에서 완료되지 않아 연결된 GitHub API로 같은 전체 tree를 게시했다. 로컬 `9dc610f`와 원격 `b3a10147`는 commit ID는 다르지만 전체 tree `cf35e7407fd3de0498d041f1a0009c0392738506`가 같다. 새 세션에서는 원격 브랜치에서 시작하고 기존 원격 이력을 강제 덮어쓰지 않는다.
- [REA_adaptive_medial_checkpoint.zip](https://chatgpt.com/library?file_id=libfile_fde3_f-0568565217008191bb7fdca8f6366e36_a55d9dfdc8088191b0af2ce7a63d18f8&account_id=personal)에 원형 CAD·비교 baseline·계산한 점·원형 지문·진행 기록·재개 명령을 보존했다. 계산 중간 파일이며 최종 합격 BREP가 아니다. ZIP의 모든 항목 읽기 검사를 통과했고 업로드 성공을 확인했다.
- 현재 344패치의 이전 중간 BREP에 대해 새 검증기를 확인했다. 저장 곡면과 polynomial 위치는 최대 2.30e-13 mm 차이, 1개 연결성분, 공유/자유 경계 개수와 방향은 일치했다. 원형 거리차는 아직 기준 초과라 미통과로 남겼다. 새 검증기는 실제 저장 surface의 위치와 D1 법선, 공유 면 쌍까지 확인한다.

# 2026-12-02 00:03 KST · 독립 중립면 개선 작업의 재개

현재 브랜치 `codex/adaptive-medial-mesh-20261201`의 두 번째 원격 보존은 `b3a10147`에서 확인했다. 다른 세션의 원래 중립면 작업을 덮어쓰지 않는다. [변경·실측·재개 명령](docs/adaptive-medial-research.md)을 먼저 읽는다. 사용자의 명시 지시에 따라 작업 중 약 5~10분 간격과 주요 수정/검증 완료 때 코드와 상태를 같은 원격 브랜치에 저장한다.

실제 원형의 normal-root crossing을 수정해 같은 좌표의 native 잔차 2.20e-9 mm를 확인했다. 최신 전체 면 실행 `/workspace/scratch/6b904b1c966e/midmesh-duct-cubic-06`은 round4 뒤 다른 root의 거리 불연속으로 종료했다. 점 캐시와 진행 기록은 보존됐다. 현재는 native 거리 불연속을 수정하는 중이다. 기존 종료된 `-03`의 최대 복합 오차 0.0034386 mm를 최종 결과로 사용하지 않는다. 새 실행은 좁은 경계층을 초기 분할에 넣으며 60초마다 원자적으로 점 캐시를 보존한다. 마지막 보존 상태는 1,869패치·218미달·최대 복합 오차 0.00138354 mm이다. 세분화만으로 수렴하지 않은 원인은 아래 거리 진단에 기록했다. 전체 면의 최종 기준 통과와 저장 BREP의 연결·방향·독립 정확도 검증은 아직 진행 중이다.

복구 캐시 `medial-root-cache-v2`는 원래 코드와 알고리즘 지문이 일치하는 성공점 15,902개를 병합했다. 수정은 기존 유한 성공점의 반환 분기를 그대로 보존하고 이전 실패의 crossing만 회복한다. 이 호환성 근거와 입력별 지문을 `migration.json`에 보존했다. 새로운 코드 일반에 대한 무조건 캐시 재사용은 허용하지 않는다.

# 중단 후 이어서 작업하기

갱신일: 2026-12-01. 이 기록의 완료 표시는 아래에 명시한 작업 범위에만 적용됩니다. BeidPrep 전체 동등 구현 완료를 뜻하지 않습니다.

## 먼저 확인할 상태

| 항목 | 확인 결과 |
|---|---|
| 기존 대화 분석 | 원래 세션을 직접 열어 현재 대화 분기의 사용자 발언 12건을 처음부터 끝까지 회수·보존했습니다. [원래 지시와 적용 기준](docs/recovered-user-instructions.md)을 먼저 읽습니다. 10종·90조건은 사용자 지정 완료 기준이 아닙니다 |
| 이전 22장·90조건 원시 결과 회수 | 해당 이미지·측정 원시 파일은 찾지 못했습니다. 사용자 대화 원문 회수와 별개입니다. 이미 저장된 소형 비교와 과거 중립면 결과는 재사용했습니다 |
| 복잡 CAD 10종·90조건 | 미실행 0. 메시 반환 20, 실패 31, 시간 초과 19, 형상 조건 불충족 20. 반환된 표면 15건 중 5건에 폐경계 결함이 있어 해석 적합 판정과 구분합니다 |
| 전체 조립체 | Framework 15솔리드·1,875면에서 Tri 183,552 / Tet 476,248 생성. 방사형 엔진 266솔리드·10,330면은 표면/Tet 실패, Hybrid 메모리 제한. [별도 보고서](docs/assembly-meshing-comparison.md) |
| 실제 앱 작업 | V6 155,518 Tet와 Framework 476,248 Tet를 실제 Qt/VTK 화면에서 채택·Undo/Redo·저장·새 프로세스 재열기·native 출력/재독해 확인. 최대 RSS 946.1 / 1,841.4 MiB. [측정](docs/complex-mesh-session-check.md) |
| Netgen 저장 후보 재열기 후속 | PR #3의 Open saved mesh…로 실제 메뉴·파일 선택·이동한 패키지 복구를 확인했습니다. 외부 패키지 삭제 후 새 프로세스 프로젝트 재열기와 RAD 재독해까지 완료했습니다. V6/Framework 후보 열기·표시는 2.629/7.225초, 전체 최대 RSS는 924.3/1,928.0 MiB입니다. 구버전 원본 보호·중복 채택 방지도 수정·독립 재확인했습니다. [사용법·화면·실측](docs/saved-cad-mesh-recovery.md) |
| 순수 Hex8/Tet4 채택 | 회전체 Hex8와 명시적 pure Tet fallback의 회수·채택·Undo/Redo·저장·재열기·출력 구현. 다른 폴더로 옮겨 예전 경로를 없애도 회수 확인. 직접 만든 제어 CAD의 성공이며 복잡 10종 Hex 성공 수는 0입니다 |
| 불완전 표면 거부 | 면별 내부 열린 경계·경계 사용 불일치 검사 추가. V6 구조화 Quad-Dom의 문제를 3.03초에 거부. 별도 추가 관측 1건이며 원래 90조건 결과를 덮어쓰지 않았습니다 |
| 자동 중립면 | 실제 Framework PSU duct에서 2.5 GiB 제한 종료. 후속 15초 진단에서 가변 곡면 적합→교집합 경로와 중복 Build를 확인해 중복만 제거했습니다. 기존 곡면·관통공 등 5개 검사는 완료했으나 덕트 전체 추출·메모리 문제 해결은 미확인입니다. [진단](docs/complex-midsurface-check.md) |
| README·이미지·설계/성능 문서 | 위 결과와 한계를 반영했습니다. [복잡 CAD 비교](docs/complex-meshing-comparison.md)에서 실제 원형·표면·절단 체적 메시를 확인합니다 |

## 중단 시 잃지 않기 위한 작업 방식

- 실행 가능한 작은 변경과 이 인계 기록을 단계마다 해당 작업의 원격 브랜치에 커밋·푸시합니다. 기존 메시 복구는 PR #1, 사용자 원문 회수·요구 정리는 PR #2로 main에 반영했습니다. 저장 후보 재열기 후속은 `codex/cad-candidate-recovery-20261201` / PR #3에 단계별로 게시했습니다. 장시간 계산 전에 입력·명령·남은 조건을 저장하고, 조건 종료마다 결과를 원자적으로 기록합니다.
- 메시 작업은 별도 프로세스에서 시간·메모리 제한을 적용합니다. 병렬 측정은 최대 3개 순차 실행 작업으로 제한했습니다. 무제한 재시도하지 않습니다.
- 실패·시간 초과·형상 부적합도 완료된 관측입니다. 누락 조건만 새 배치에 실행하고 원래 측정과 실행 환경 기록을 바꾸지 않습니다.
- 원시 배열·CAD·실행 기록은 아래 복구 압축본에 따로 보존합니다. 로컬 ZIP 생성이나 로컬 커밋만으로 백업 완료라고 판단하지 않습니다.
- 실행 코드와 측정 코드를 분리한 고정 checkout에서 비교했습니다. 코드 변경을 감지해 중단된 Hex 작업은 후속 배치에서 빠진 조건만 실행했습니다.
- 그림 생성도 계산과 분리했습니다. 모든 면을 그리는 경량 렌더러로 10종 원형 개요를 3.41초/176.2 MiB에 재생성했습니다. 면 생략·샘플링은 하지 않았습니다.

앱/클라우드 세션이 멎었던 원인은 확정하지 못했습니다. 위 조치는 결과 유실·재계산 부담을 줄이며 앱 세션 중단 자체를 막는 보장은 아닙니다.

## 복구 파일

아래 파일의 **최신 버전**을 사용합니다. 원시 중복 관측·초기 환경 오류도 보관하므로 ZIP의 관측 수를 제품 성공률로 읽지 마십시오.

| 파일 | 보존 내용 |
|---|---|
| [REA_original_user_instructions_20261201.md](https://chatgpt.com/library?file_id=libfile_fde3_f-076da509771c819195b8fd78411fc370_a55d9dfdc8088191b0af2ce7a63d18f8&account_id=personal) | 원래 대화의 사용자 발언 12건. 오타를 포함한 본문을 그대로 보존 |
| [REA_original_user_instructions_20261201.json](https://chatgpt.com/library?file_id=libfile_fde3_f-35b8c783ece08191aefcbb8e8ce96976_a55d9dfdc8088191b0af2ce7a63d18f8&account_id=personal) | 같은 원문의 발언 순서·식별자·출처와 회수 범위 |
| [REA_original_instruction_recovery_20261201.zip](https://chatgpt.com/library?file_id=libfile_fde3_f-64cdc7be7b2c8191b23648dff66d3d3a_a55d9dfdc8088191b0af2ce7a63d18f8&account_id=personal) | 위 원문 2개와 과거 Git·이전 백업·복구 방법 조사 자료. 보조 문서의 계획 수치는 사용자 직접 지시와 구별 |
| [REA_complex_mesh_checkpoint.zip](https://chatgpt.com/library?file_id=libfile_fde3_f-56d638479a888191bfcd4134dc9e6a67_a55d9dfdc8088191b0af2ce7a63d18f8&account_id=personal) | 10종 원본 CAD, 전체 90조건의 완료 결과, 초기 배치, 수정 후 경계 검사 1건, 실제 요소 배열·그림·보고서 |
| [assembly-checkpoint-20261201.zip](https://chatgpt.com/library?file_id=libfile_fde3_f-c86a55c1fddc8191a3f64e5aeb4b37cd_a55d9dfdc8088191b0af2ce7a63d18f8&account_id=personal) | 전체 조립체 2종의 원본·표시·Tri/Tet·Hybrid 관측. 새 폴더 복원 뒤 그림 2장 동일 재생성 확인 |
| [complex-mesh-session-evidence.zip](https://chatgpt.com/library?file_id=libfile_fde3_f-703a6582830481919b5165ad14f18aa3_a55d9dfdc8088191b0af2ce7a63d18f8&account_id=personal) | 실제 GUI 화면·측정·작업 문서 2개·native 출력·실패 기록. 입력 배열은 앞의 두 압축본 참조 |
| [REA_saved_mesh_recovery_20261201.zip](https://chatgpt.com/library?file_id=libfile_fde3_f-6b58d941d8e8819183b147d8630d814a_a55d9dfdc8088191b0af2ce7a63d18f8&account_id=personal) | 새 Open saved mesh의 두 대형 GUI 복구, `.caeprep`·RAD·완전한 후보 패키지·화면·측정·초기 검사기 오류와 진단. 최종 배치는 `saved-mesh-ui-v6-reviewed`, `saved-mesh-ui-framework-reviewed`. 원시 115파일 보존 후 ZIP 전체 읽기와 내용 일치 확인 |
| [REA_midsurface_checkpoint.zip](https://chatgpt.com/library?file_id=libfile_fde3_f-721ed4eecd908191979b42f762979b5f_a55d9dfdc8088191b0af2ce7a63d18f8&account_id=personal) | 실제 덕트의 중립면 시도·단계별 메모리 진단·원형 BREP/배열·로그. 최종 중립면은 생성되지 않음 |
| [REA_midsurface_native_diagnostic_20261201.zip](https://chatgpt.com/library?file_id=libfile_fde3_f-78a09dddaa7c8191b536e49e918dcc3f_a55d9dfdc8088191b0af2ce7a63d18f8&account_id=personal) | 동일 덕트의 15초 호출 위치 진단, 원형·수정 전후 코드·환경·로그와 기존 곡면/관통공 검사 결과. 기존 2.5 GiB 문제 해결로 세지 않음 |

## 새 세션에서 재개

1. 저장소 최신 상태와 `AGENTS.md`, [원래 지시와 적용 기준](docs/recovered-user-instructions.md), 이 문서, [요구사항 대조](docs/validation-coverage.md)를 읽습니다. 원격 브랜치와 main, 미커밋 변경을 확인하고 기존 작업을 덮어쓰지 않습니다. U09에 따라 되는 기능부터 완료하되, 어려운 기능은 매뉴얼·기술문서·논문을 재조사해 해결 대상으로 유지합니다.
2. 최신 압축본을 확보하고 새 디렉터리에 복원합니다. [복구 절차](docs/mesh-recovery.md)의 `mesh_checkpoint.py inspect/restore`를 사용합니다.
3. 10종 비교는 `recovery.json`의 `render_command`로 메시 계산 없이 보고서를 재생성합니다. `--supplemental-work-directory`가 포함돼 수정 후 관측이 원래 결과와 분리됩니다.
4. 조립체는 `expected_methods`가 다른 별도 캠페인입니다. 복원된 `surface`, `hybrid`, `inventory` 폴더와 manifest를 [assembly_mesh_comparison.py](scripts/reconstruction/assembly_mesh_comparison.py)의 `--render-only`에 지정합니다. 일반 9옵션 스크립트를 적용하지 않습니다.
5. 이미 끝난 실패/시간 초과를 자동으로 재실행하지 않습니다. 문제를 수정하거나 조건이 바뀐 시험만 새 배치에 실행하고 이전 수치는 보존합니다.
6. 저장 후보 작업은 새 `REA_saved_mesh_recovery_20261201.zip`의 최종 배치에서 `.caeprep`를 바로 엽니다. 후보로 회수하려면 해당 배치의 `legacy-package-for-replay.zip`을 새 폴더에 풀고 **Open saved mesh… → report.json**을 선택합니다. 처음부터 메시를 생성할 필요가 없습니다.

```bash
python scripts/reconstruction/mesh_checkpoint.py inspect /path/to/REA_complex_mesh_checkpoint.zip
python scripts/reconstruction/mesh_checkpoint.py restore /path/to/REA_complex_mesh_checkpoint.zip --destination /path/to/new-recovery
```

## 아직 해결하지 못한 제품 문제

- 복잡 CAD에서의 Quad/Tet 실패·불완전 경계·시간 초과와 범용 자동 Hex 생성. 이번 경계 검사는 나쁜 결과를 거부하는 수정이며 메셔의 생성 성능 자체를 고친 것은 아닙니다.
- 실제 얇은 벽 PSU duct의 자동 중립면 메모리 증가. 마지막 완료된 오프셋 이후 벽면 구성 단계에서 증가했으나 정확한 native 연산은 미확정입니다.
- Pyramid5를 반복 절점 BRICK으로 출력하는 경로. 고정 OpenCourant에서 질량/에너지/응력·체적 응답이 틀려 채택을 차단했습니다. 순수 Hex8/Tet4를 사용하는 경로와 구분합니다.
- 50만/100만 요소 CAD의 전체 GUI 작업, Windows/DPI/실제 데스크톱 입력, 원제품과의 동일 CAD/동일 옵션 비교는 이번에 완료하지 않았습니다. 476,248개를 50만 실증으로 올려 세지 않습니다.
- 나머지 원제품 전체 기능·섬유 응답 등의 범위는 CONTROL/FULL_SCOPE와 [제품 상태](docs/reconstruction/PRODUCT_STATUS.md)를 따릅니다.

## 이 세션의 경로와 환경

다음 경로는 현재 호스트에만 유효합니다. 새 세션에서는 복원 경로로 바꿉니다.

- 저장소: `/workspace/scratch/e9195aa3637a/rea-beidprep`
- 측정 checkout: `/workspace/scratch/e9195aa3637a/comparison-baseline` — 수정하지 않습니다.
- 원본 목록: `/workspace/scratch/e9195aa3637a/complex-inputs/complex_inputs_v1.json`
- 표면/Tet 배치 우선순위: `complex-basic-ready`, `complex-structured-ready`, `complex-basic`, `complex-structured`. ready는 private Netgen 환경의 SciPy 누락 영향 조건과 미실행 조건만 재실행한 배치입니다.
- Hex: `complex-hex`(첫 3조건), `complex-hex-rest`(나머지 27조건).
- 추가 관측: `quad-boundary-final-reviewed`. 이전 진단용 postfix 배치를 최종 비교에 넣지 않습니다.
- 조립체: `/workspace/scratch/e9195aa3637a/assembly-comparison`
- 패치 Netgen: `/workspace/scratch/e9195aa3637a/netgen-runtime`. 실제 선택된 인터프리터에 NumPy·SciPy와 native 라이브러리가 필요합니다.
- GUI: `/workspace/scratch/e9195aa3637a/gui-runtime.venv/bin/python` — VTK 9.7.2. 앱의 기존 CAD용 `.venv`는 OCP가 요구하는 VTK 9.3.1을 유지하며 DISPLAY 없는 실제 GUI 시험에 사용하지 않습니다.
- 새 저장 후보 GUI: `/workspace/scratch/e9195aa3637a/saved-mesh-ui-v6-reviewed`, `/workspace/scratch/e9195aa3637a/saved-mesh-ui-framework-reviewed`. 초기 `*-final`은 파일 선택 검사기 오류 배치이므로 이름만 보고 최종 결과로 선택하지 않습니다. 대기 방식 진단과 초기 실패는 위 ZIP에 그대로 남겼습니다.
- 중립면: 제품의 별도 PythonOCC 7.7.2 런타임. Netgen/GUI Python과 섞지 않습니다.
