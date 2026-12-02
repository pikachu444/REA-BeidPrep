# REA 중립면 개선 · 2026-12-02

## 12월 2일 최종 판정

이 연구를 마감했습니다. 82번 전체 면의 0.0001 mm 정밀 목표는 미달입니다. 가장 정밀한 후보는 1,402개 연결 패치였고, 저장 BREP 8,412점의 최대 양측 거리 차는 기존 검사 0.0007154 mm, 같은 표본·같은 형상에 최종 거리 보정 적용 시 **0.0005658 mm**였습니다. 0.001 mm 초과 0점, 0.0001 mm 초과 202점입니다. 면 꼭짓점에서의 대표 두께는 1.22 mm입니다.

세 후보의 실제 재열기 최대 잔차는 기존 분할 0.0007154 mm(1,402패치), 경계 분할선 추가 0.0022540 mm(649패치), 빈 극점을 보정하고 처음부터 적합한 경우 0.0120295 mm(312패치)였습니다. 국소 비교는 동일한 12패치·72개 독립 점에서 0.00080008 → 0.00020168 mm였습니다. 실제 경계 468점의 거리 차이도 1e-7 mm 초과 257 → 5 → 0건으로 줄었습니다. 가장 마지막 보정은 기존 완성 형상의 재측정과 국소 시험에 사용했으며 새 형상을 처음부터 다시 생성하지 않았습니다.

[전체 결과와 시간·품질 수치](https://github.com/pikachu444/REA-BeidPrep/blob/codex/mesh-closure-20261202/docs/mesh-closure-20261202.md) · [기하학 실측](https://github.com/pikachu444/REA-BeidPrep/blob/codex/duct-closure-20261202/docs/research/adaptive-medial-checkpoints/duct-dec02-full-results.json) · [원본 CAD·세 후보 BREP·독립 검증 원자료](https://chatgpt.com/library?file_id=libfile_fde3_f-4aa38c0884948191a65260a5e7eb1d54_a55d9dfdc8088191b0af2ce7a63d18f8&account_id=personal)

## 이전 작업 기록

## 12월 2일 재개

14:22 KST에 원래 PSU 덕트 82번 면, 목표 0.0001 mm, 저장 BREP 재열기와 독립 검사를 확정했습니다. 계산 제한은 15:10, 종결은 15:25입니다. 이전 측정의 최악 12개 패치를 대조하니 차트 내부의 세로 좌표 0.9450~0.9528에 모였습니다. 그 주변 세 줄의 측정 분할을 추가한 경우와 기존 방식을 같은 원형에서 비교합니다. 완전히 검사한 마지막 분할까지 저장해 제한 시간 뒤에도 CAD 형상을 평가할 수 있습니다. 원래 거리 계산이 실패하는 좌표도 별도로 확인합니다.

복구 파일의 원형·기준 BREP와 23,646점은 Python 3.10.22, PythonOCC 7.7.2, NumPy 1.26.4, SciPy 1.11.4에서 읽었습니다. 단일 면을 검증합니다. 대조 방법과 통합 결과는 [이번 작업의 판정 기준](https://github.com/pikachu444/REA-BeidPrep/blob/codex/mesh-closure-20261202/docs/mesh-closure-20261202.md)에 모읍니다.

작업 브랜치: `codex/adaptive-medial-mesh-20261201`. 사용자 지시에 따라 코드·현재 상태·재개 절차를 원격에 보존한다. 다른 세션의 작업 브랜치와 제품 기본 알고리즘을 덮어쓰지 않는다.

## 현재 결과와 다음 작업

- 실제 원형의 중립점 탐색을 끊던 두 거리 오류를 수정했다. 원형 surface의 pcurve를 경계로 사용한 구간은 잔차 **2.92e-10 mm**, Grad+Tree 후보를 합친 구간은 **8.67e-8 mm**다. 후자의 최단거리는 독립 UV 격자·16개 시작점 최적화와 **1.77e-14 mm** 차이로 일치했다.
- 거리 함수의 표현 변경은 **`--parametric-boundaries` 명시 옵션**이다. 기존 native 값은 별도로 기록한다. 원본을 변경하거나 기존 native 값과 동일하다고 보고하지 않는다.
- 현재 전체 선택 면 계산은 `/workspace/scratch/6b904b1c966e/midmesh-duct-cubic-09`다. face82 전체 chart, 주요 면 전환 정렬, 좁은 경계 초기 분할, 원래 pcurve 연결점을 사용한다. 4차 분할은 1,622패치·최대 복합 오차 0.000355572 mm였고, 5차 분할은 1,979패치·0.00141112 mm로 새 경계 구간의 오차를 발견했다. 해당 구간을 추가 확인 중이며 최종 합격 BREP는 아직 없다. 끝나면 `verify_medial_patches.py`와 `render_medial_improvement.py`로 저장 곡면·법선·인접·독립 표본을 확인한다.
- Native 검사 **5개**를 재실행해 통과했다. 복구·불량 캐시 거부를 포함한 관련 순수 수치 검사 **21개**도 통과했다. 이 수를 제품 기능 완료율로 사용하지 않는다.
- 이전 native 거리 실행 `-06`은 1,869패치·218미달·최대0.00138354 mm에서 다른 거리 불연속으로 끝났다. 새 거리 모드 `-08`은 계산점을 보존하고 경계 집중 분할을 쓰는 `-09`로 이어갔다. 과거 344패치 BREP의 연결·방향은 정상이나 정확도는 미달이다.

## 중단 후 복구

현재 코드에는 `--resume-mesh 이전결과폴더`가 추가되었다. 점뿐 아니라 분할 단계, 패치 계수, 이미 측정한 오차, 전환선 좌표를 `mesh-state.npz`에 60초마다 원자적으로 저장한다. 재개할 때 `--resume-points`도 같은 이전 폴더로 지정한다. 입력·옵션·계산 코드·Python/PythonOCC/NumPy/SciPy 버전이 다르면 자동 재사용을 거부한다. 출력은 새 폴더를 지정하고 시간·분할 예산은 늘릴 수 있다.

복구 검증: 곡면 수치 사례는 단계 종료·오차 측정 도중 중단 후 좌표/연결/두께/오차가 연속 실행과 완전히 같았다. 실제 CAD 시험편은 6개 배열과 저장 BREP 바이트가 모두 같았고 양쪽 최종 검사를 통과했다. NaN 오차가 합격으로 처리되지 않도록 불량 캐시 검사도 추가했다. 정점 추가·분할 단계 전환 도중 SIGINT를 주입한 두 경우도 수정 후 재개 결과가 동일했다. 파일 기록 중 중단 시 직전 정상 파일 보존도 독립 검토자가 확인했다. [원시 CAD 재개 결과](docs/research/adaptive-medial-checkpoints/native-mesh-state-restart.json).

**이미 실행 중인 `-09`는 이 기능을 읽기 전에 시작되어 점 저장만 한다.** 계산을 강제로 재시작하지 않았다. 기존 점 지문의 보조 함수·실행 환경 범위를 확장했으므로 이전 점은 새 코드에서 그대로 재사용하지 않는다. 이번에 점 계산 모듈이 전혀 바뀌지 않았음을 확인하고 `parametric-cache-schema2`로 옮긴 기록은 [지문 확장 기록](docs/research/adaptive-medial-checkpoints/point-schema2-migration.json)에 있다. 아직 보존 압축본 revision1은 이전 코드 `b65fd134`와 호환되며 새 복구 파일은 다음 압축본 갱신에 포함한다.


[REA_adaptive_medial_checkpoint.zip](https://chatgpt.com/library?file_id=libfile_fde3_f-0568565217008191bb7fdca8f6366e36_a55d9dfdc8088191b0af2ce7a63d18f8&account_id=personal) **revision1 / 저장 버전1**을 확인했다. 원형, 비교 baseline, 새 거리 모드의 완료점과 지문, 실행 조건, 재개 명령, 수정 전후 그림을 포함한다. 이전 native 계산 자료는 `legacy-native` 아래에 유지했다. ZIP 전체 항목 읽기 검사를 통과했다.

코드 기준은 원격 `b65fd134`이며 이후 보고서 변경은 점 계산을 바꾸지 않는다. 계산 중 점은 60초마다 원자적으로 갱신한다. 지문이 다른 점은 자동 재사용하지 않는다. 원의 축상점 예외 회복만 추가된 변경은 이전에 반환된 성공점 경로를 바꾸지 않는다는 근거와 지문 비교를 남겨 제한적으로 이어갔다.

직접 Git HTTPS 연결 대신 연결된 GitHub API로 동일 tree를 게시했다. 로컬 commit ID와 원격 commit ID는 다르므로 새 세션은 원격 브랜치에서 시작한다. 기존 원격 이력을 강제 덮어쓰지 않는다. 자세한 변경·출처·원시 수치는 [연구 기록](docs/adaptive-medial-research.md), 그림은 [거리 오류 수정 비교](https://chatgpt.com/library?file_id=libfile_fde3_f-bd4a9e3fd7d48191a7257f4487a12b16_a55d9dfdc8088191b0af2ce7a63d18f8&account_id=personal)에 있다.

---

아래는 이 독립 브랜치를 시작한 시점의 기반 작업 기록이다. 현재 중립면 작업 상태는 위 내용을 따른다.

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
