# 중단 후 이어서 작업하기

갱신일: 2026-12-01. 이 파일은 진행 기록이며 제품 완료 보고서가 아닙니다.

## 현재 요청과 보존 원칙

- 복잡한 실제 CAD 10종의 표면·Tet·Hex 비교, 남은 GUI 모델 채택, 이미지·보고서·README 반영을 마칩니다.
- 기존 결과부터 회수하고 회수하지 못한 시험만 다시 실행합니다. 단순 예제의 성공으로 복잡 형상 완료를 대신하지 않습니다.
- 실행 가능한 변경과 이 진행 기록을 단계마다 원격 브랜치에 푸시합니다. 원시 결과는 별도 복구 압축본으로 보존하며 해당 위치를 이 파일에 기록합니다.
- 실패·시간초과·형상 부적합도 완료된 관측입니다. 완료 결과를 무조건 재실행하거나 이전 측정값을 새 환경의 결과로 바꾸지 않습니다.

## 상태

| 항목 | 상태 |
|---|---|
| 작업 브랜치 | `codex/complex-mesh-recovery-20261201` |
| 시작 기준 | main의 복잡 CAD 비교 실행 코드까지 반영된 상태 |
| 이전 22장·90조건 원시 결과 회수 | 대화 기록·원격 파일·저장된 파일·접근 가능한 작업 폴더에서 발견하지 못함 |
| 기존 소형 형상 비교 | 저장소에 보존됨. 다시 실행하지 않음 |
| 복잡 CAD 입력 10종 | 고정 공개 입력 다운로드 및 전체/선택 부품 확인 완료 |
| 애플리케이션 실행 환경 | Python 3.12, Gmsh 4.15.2, Qt, 테스트 의존성 및 자체 C++ 모듈 준비 완료 |
| 패치 Netgen | 고정 공개 소스 빌드 완료. 분리 런타임의 SciPy 누락을 확인·설치했으며 환경 오류 조건만 재실행 중 |
| 복잡 형상 재측정 | 고정 comparison-baseline checkout에서 실행 중. 코드 수정과 실행 환경이 섞이지 않도록 분리 |
| 회전체·혼합 메시 채택 | 구현 담당 작업 중. 기존의 무조건 비활성화와 세션 검증 경계를 함께 수정 |
| 복구 압축/재개 도구 | 구현·11개 검사·실제 결과 ZIP 새 폴더 복원 완료. docs/mesh-recovery.md 참조 |
| 보고서·README | 실제 측정과 구현 확인 뒤 갱신 예정 |

## 현재 실행 위치

현재 세션에서만 유효할 수 있는 경로입니다. 새 세션에서는 복구 압축본을 새 폴더에 풀고 경로를 지정합니다.

- 저장소: `/workspace/scratch/e9195aa3637a/rea-beidprep`
- 입력 및 manifest: `/workspace/scratch/e9195aa3637a/complex-inputs/complex_inputs_v1.json`
- 패치 런타임: `/workspace/scratch/e9195aa3637a/netgen-runtime`
- Netgen 빌드 로그: `/workspace/scratch/e9195aa3637a/netgen-build.log`
- 입력 취득 로그: `/workspace/scratch/e9195aa3637a/input-download.log`

## 새 세션이 먼저 할 일

1. 이 브랜치와 `AGENTS.md`를 읽고 실제 원격 최신 상태·미커밋 변경을 확인합니다.
2. 아래에 기록될 최신 복구 압축본을 확보하고 완료/미완료 조건을 확인합니다.
3. 완료된 원시 결과가 있으면 그림·문서만 다시 만듭니다. 빠진 조건만 실행합니다.
4. 헥사 채택의 관련 검사, 결과의 형상·품질·실패 판정, 문서 링크를 확인한 뒤 게시합니다.

## 복구 파일

- [REA_complex_mesh_checkpoint.zip](https://chatgpt.com/library?file_id=libfile_fde3_f-56d638479a888191bfcd4134dc9e6a67_a55d9dfdc8088191b0af2ce7a63d18f8&account_id=personal): 최초 부분 백업. 완료 19관측·진행 중 3관측을 보존했으며 이후 결과는 계속 추가합니다. 원형 표시는 메시 생성 건수와 구분합니다.
- 실행 후 `scripts/reconstruction/mesh_checkpoint.py pack/inspect/restore`로 보존·복원합니다. [복구 절차](docs/mesh-recovery.md).
- 초기 `complex-basic`, `complex-structured`의 SciPy 누락 실패는 제품의 실제 실패율에 합산하지 않습니다. `complex-basic-ready`, `complex-structured-ready`에서 영향 조건과 미실행 조건만 실행하고 기존 정상 Tri/Tet/원형 결과는 재사용합니다.
- Hex 최초 3조건은 `complex-hex`, 나머지는 `complex-hex-rest`입니다. 최초 배치가 개발 중 코드 변경을 감지하여 다음 형상 전 중단됐으므로, 후속은 고정 checkout으로 실행합니다.
- 기존 10종은 단일 솔리드입니다. 전체 Framework 15부품·1,875면 및 방사형 엔진 266부품·10,330면의 조립체 검증을 별도 추가합니다. 90조건으로 전체 요구를 완료 처리하지 않습니다.
