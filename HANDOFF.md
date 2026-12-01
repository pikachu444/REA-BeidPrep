# 중단 후 이어서 작업하기

갱신일: 2026-12-01. 이 기록의 완료 표시는 아래에 명시한 작업 범위에만 적용됩니다. BeidPrep 전체 동등 구현 완료를 뜻하지 않습니다.

## 현재 이어서 구현 중인 변경

작업 브랜치는 `codex/complex-meshing-continuation-20261201`입니다. 아래는 진행 중인 체크포인트이며, main의 이전 검증 결과와 구분합니다.

| 작업 | 현재 확인 | 다음 동작 |
|---|---|---|
| 구조화 곡면 경계 | native 1D 분할 보존과 CAD 투영을 통합한 같은 원본 재측정: V6 380면/캠 하우징223면 유지, 열린 경계·비다양체·중복 요소0. 20.848/29.140초, 343.0/286.4MiB. 최소 Quad scaled J는0.403/0.305입니다 | 통합 확인 완료. 10° 미만 Tri 87/30개와 촘촘한 메시 비용은 남습니다. 이전 native-sizing만의22.118/25.626초와 다른 배치입니다 |
| 독립 Hybrid 조립체 | 동일 Netgen CAD·저장183,552Tri를 재사용하고 완료15부품core 판정에서 재개해 Framework 전체336,930Tet/104,836절점을70.95초에 생성했습니다. 실제 메뉴·표시·전체채택·Undo/Redo·저장104.88초/2,501.2MiB, 새프로세스복구·RAD40.01초/1,992.3MiB | Hex/Pyramid0인 명시 Tet fallback 성공입니다. 원본·선택·캡처경계 보호와 이동패키지 재개도 확인했습니다. 메모리 여유58.82MiB로 다른 대형 입력의 보장은 아니며 원래 native crash·첫GUI 제한종료를 보존합니다 |
| 조립체 계산 재개 | 완료1D/2D를 source/settings/Gmsh/원형 소유와 원자 저장합니다. 실제 Framework1D 57,858절점·59,646선을 새 프로세스에서 읽고 좌표·매개좌표를 독립 대조했습니다. 짧은 Unknown 곡선 판정도 전체 곡선이 원래 vertex 허용영역 안에 있는 실제 퇴화만 허용하도록 보강·재검토했습니다 | `.hybrid-recovery` 전체를 보존합니다. 수치하한 변경 뒤 새1D도 별도 캐시에 보관합니다. 1D는2D/체적 후보가 아닙니다 |
| Quad의 CAD 투영 | V6/Framework 덮개의 Quad-Only28.91/34.13초, Quad-Dom25.10/21.61초. 네 조건 모두 전체380/481면 보존·열린 경계0·뒤집힌 Quad0입니다. callback 인터럽트도 수정·재검토했습니다 | 잔여 Tri와 기존 Netgen 고정경계의 CAD 미세오차를 별도로 보고합니다. Framework Quad-Only 및 V6 Quad-Dom에는 scaled J<0.1 Quad가 각각1개 남습니다 |
| 자동 중립면 | cubic 적응 적합으로 전체 PSU duct가81.95초·290.7MiB에24면의 partial BREP를 반환했습니다. 새 cell 내부/3D 경계 검사로 기존 후보의 기준 초과를 거부합니다. V방향 검사 누락과 projection pruning은 수정·독립 재검토했습니다 | 2개 연결성분·일대다 벽 대응·표시 누락2면이 남습니다. 더 촘촘한 벽쌍은 저장 pre-trim BREP로 native crash 뒤 재개했으나 독립 내부1표본이1e-4mm를 초과했습니다. 새14,448점 checkpoint를 재사용해136.83초 작업을41.21초에 재개, 신규중앙점풀이0·동일BREP를 확인했습니다. 재개계약의 동시쓰기 P2도 수정·독립 종결했습니다. 단일벽 내부9,656/경계1,206표본은 통과했으나 전체 재개102.49초·328.6MiB는 접합경계 초과로 두께unavailable·partial입니다 |
| CAD 실패 위치 | OCCT 삼각분할 실패의 정확한 원래 face ID·상태를 worker에서 GUI로 전달합니다. 실제 흡입 팬 마운트의 face206은 SelfIntersectingWire로 실패하며 원형을 수정하거나 부분 메시로 성공 처리하지 않습니다 | bbox Locate를 실제 Qt/VTK에서 확인·통합했습니다. 저장프로젝트+실패기록으로 재임포트/재메싱 없이11.47초에 재개했고 stale표시/렌더실패 P2도 수정·독립 재확인했습니다. CAD 수리 성공은 아닙니다 |
| 명시적 Tet→Hex | V6 저장155,518Tet→622,072Hex, 변환6.812초·187.5MiB. 공유면/체적 유지·Jacobian양수. 빈 CAD 창의 정상 메뉴에서 완전한 백업패키지를11.875초에 다시 표시, 전체869.3MiB | 기본J하한0.1 미달3,622개로V6채택불가. ULP·공유CAD내부면·화면실패복구 P2 수정·독립종결. 작은2부품8Hex/23절점만 native 채택·저장 확인. 원래9옵션 성공수에 합산하지 않음 |

최신 표면 배치는 `structured-integrated-cad-projection-20261201`, `cad-quad-constrained-v1-20261201`, `cad-quad-constrained-dom-v1-20261201`입니다. 중립면은 `midsurface-duct-verified-checkpoint-full-02`가 최신 기본 경로의 전체 partial이며, 조립체는 별도 worktree의 `evaluation-output/assembly-continuation`에 있습니다. 장시간 계산 전에 기존 배열·완료 단계와 각 배치의 실제 코드 기준을 먼저 읽습니다. PR #4는 진행 중입니다. 직전 원격729c852의 CI11개가 모두 통과했습니다(Linux/Windows document, 실제 PythonOCC77검사 포함). 이후 통합본은 실제 Netgen·새메뉴·원본보호·실험Runner62검사, 메모리수정 뒤 채택/GUI68검사, 실제 PythonOCC의 국소접합/적합/재개82검사를 통과했습니다. 서로 겹치는 검사 수를 합산한 기능 완료율은 만들지 않습니다. 새 원격 CI 결과는 별도로 확인합니다.

후속 Netgen 경계 재사용 API는 원형 31개 native library·CAD 소유·설정에 묶인 경계 및 부품별 core checkpoint를 구현했습니다. Framework `framework-netgen-boundary-hybrid-v2`는400.45초·801.1MiB에15부품 판정과 prepared checkpoint를 완료한 뒤 최종 집계에서 제한 종료했고, v3가 이를 재사용해 완결 후보를 만들었습니다. 최종 실제GUI 원자료는 `rea-netgen-hybrid-ui/evaluation-output/framework-netgen-hybrid-gui-v2`이며 `.caeprep`·RAD·`portable-completed-result` 전체를 보존합니다. 최초GUI 메모리실패 v1은 별도입니다. 동등한 임시 메시 객체만 일찍 해제한 변경은 원본·품질 검사와 독립 검토를 통과했습니다. 같은 내용의 경계 패키지는 경로만 옮겨도 완료 캐시를 재사용합니다.

Tet 변환의 최초 실제 V6 패키지·파일선택·전체 외피 표시는24.673초·846.2MiB에 완료했습니다. 두 P2를 수정·독립 종결했고 통합검사60개가 통과했습니다. 이어 빈 CAD 창에서 바로 여는 정상메뉴를 연결해 복원백업만으로 재열기11.875초/전체15.559초·869.3MiB를 확인했습니다. 새 측정은 `tet-hex-menu-recovery-v6-20261201`, 이전 배치는 `tet-hex-package-v6-20261201`이며 낮은 품질 때문에 native 생성/채택은 계속 차단됩니다.

Pyramid의 별도 소스 수정본은 기존6아핀 조건, 자유 apex 진동, 순수 Hex/Tet 회귀와 실제 Fortran 모듈96조건을 통과했습니다. [소스·격리 빌드·측정·한계](docs/research/pyramid5-native-20261201/README.md)를 보존했습니다. LAW1·Isolid17·Ismstr4·한 process/thread의 실증이며 기존 배포본 차단을 해제하지 않습니다. 검증된 실제 실행파일 쌍만 선택하는 제품 Runner 프로필과 단계 사이 입력/RST 재검사를 통합했고, 실제3요소 혼합모델의 재시작117곡선이 연속실행과 같았습니다. 생성후보 채택·저장·내보내기 연결 및 animation 요소판독 후속은 별도 worktree에서 구현·독립 검토 중입니다.

곡면 중립면의 국소 접합 helper와 원래 UV 영역 밖 조각만 제외하는 진단을 통합했습니다. 두면 국소의 연결·거리 검사는 통과했지만 fresh 전체29면/2연결성분/branch14가 남아 자동 추출의 기본 hook에는 넣지 않았습니다. 후속 면그룹 최소거리의25개 점과2,205점 재개자료는 보존됐으나 자유XYZ 풀이의 branch 점프 때문에 source82 patch 적합은 실패했습니다. 해당 두anchor의 제약된 root부터 수정 중이며 표본 수만 늘리는 반복은 하지 않습니다.

추가 V6 저장경계 기반 Hex 실험은 원래380면·60,968Tri와 Hex376/Pyramid1,058 코어를 유지했지만 최종Tet품질이 미달해 후보 게시를 거부했습니다. 원래 face39의 고정 삼각형은 어떤 인접Tet도 현재 품질하한을 넘을 수 없는 상계를 갖습니다. 첫 API346.36초 결과와 준비자료를 보존했고 첫 peakRSS는 supervisor 기록 오류로 미측정입니다. 후속 fill 진단만33.81초/855.1MiB로 재개했습니다. 기존 유효 표면의 필요조건을 검사해 다음 복잡 Hex 사례를 고르는 중이며, 로봇청소기 brush housing의 기존7면 표면실패도 별도로 수정 중입니다.

## 이전 복구 단계에서 확인한 상태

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
| [REA_complex_meshing_continuation_checkpoint_20261201.zip](https://chatgpt.com/library?file_id=libfile_fde3_f-63a45f9dc6788191be0ae38d07214480_a55d9dfdc8088191b0af2ce7a63d18f8&account_id=personal) | 후속 원시3,822파일·약301MB, revision4(보관 버전3). 기존 자료와 함께 V6 622,072Hex 완전패키지·실제GUI, Framework v2재개자료/v3완결336,930Tet, 최신 중간면partial·국소접합진단, 실험Pyramid 소스·정확한실행파일·의존라이브러리를 보존했습니다. 새 폴더 전체복원에서 파일 내용 일치를 확인했습니다. 국소 수정과 조건부 실험을 제품 전체 성공으로 확대하지 않습니다 |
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

- 복잡 CAD의 남은 Quad/Tet 실패·시간 초과와 범용 자동 Hex 생성. 두 구조화 형상의 경계 손상과 두 Quad 변환 실패를 실제로 개선했지만, 다른 형상과 작은 요소 품질은 계속 확인해야 합니다.
- 실제 얇은 벽 PSU duct의 자동 중립면. 고차 적합면 폭증은 개선했으나, 최종 경계·면 정확도와 연결·일대다 벽 대응 문제가 남아 있습니다.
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
