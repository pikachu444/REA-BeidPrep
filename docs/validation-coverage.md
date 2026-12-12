# 검증 요청과 확보된 증거의 대조

**12월 12일 범용 Mesher** · [원 CAD 공동 수리와 저장 검증](mesher-evidence/2026-12-12/README.md)에서 M7·S25의 독립 검사 통과와 S9의 부분 개선을 구분했다. 별도 CLI 범위이며 기존 자동 경로의 전수 결과는 유지한다.

**12월7일 표면 생성 후속.** 원호 과분할 조정과 원 CAD의 실제 길이 기반 UV chart로 Dust890면·Mount 후보1,729면을 전체 저장했다. 전체 체적 합격, 형상 근사, 제품 자동 경로와 Windows 범위는 [국소 표면 개선](research/local-cad-surface-repair.md) 및 [최신 형상별 결과](mesher-evidence/2026-12-07/cad-boundary-continuation.md)에서 구분한다. 원격에 반영한 면별 재개는 PR #17의12개 CI를 통과했다.

12월 7일 피라미드 없는 혼합 메시의 원 CAD 합격은 실무 누적 6/10종, 같은 최대 크기의 별도 산업형 5/9종이다. 추가 Turbo1·DLR의 전체 생성·저장·재열기, 큰 메시의 실제 Qt 열기, 작은 혼합 모델의 실제 해석 경로를 [전체 검증 범위](mesher-evidence/2026-12-07/large-mesh-continuation.md)에 연결했다. 덕트 0.005 mm와 [Turbo2 0.02 mm](mesher-evidence/2026-12-07/turbo2-tolerance-continuation.md)는 별도 명시 공차 성공이다. 이 수치는 모든 옛 입력의 새 전수 재실행이나 큰 모델의 전체 솔버 검증을 뜻하지 않는다. PR #14–16은 기본 브랜치에 반영했고 각 최종 원격 자동 검사를 통과했다. 생성/재열기 자식의 자체 기한·메모리 보호는 [실제 부모 강제 종료·native 확인](research/mesh-worker-lifetime.md)을 포함한다. 타이어·S9의 부분 개선, 마운트/먼지통의 표면 후속, 원 브러시의 경계 품질 제약, 남은 Windows·GUI·고급 기능은 [현재 인계](../HANDOFF.md)에 구분한다. 12월 3일 비교는 [당시 결과](mesher-evidence/2026-12-03/pyramid-free/README.md)로 보존한다.

12월 2일의 Tet 복구, 실제 덕트 재검사 및 Hex 판정은 [마감 결과](mesh-closure-20261202.md)에 있습니다.

2026-12-01 · 기존 요구사항과 자료를 읽은 독립 범위 감사. 이 문서는 새 메시 실행이나 제품 전체 합격 판정이 아니다.

**공개 CAD 10종 × 메시 옵션 9종만으로 기존 요청 전체를 재현했다고 말할 수 없다.** 10종은 모두 단일 솔리드이고, 이 비교는 주로 생성 API를 확인한다. 다중 부품 조립체, 중립면·두께, 실제 GUI 채택부터 저장·해석까지의 흐름, 대형 모델과 원본 대비 성능은 별도 증거가 필요하다.

후속으로 [전체 조립체 2종 × 4경로](assembly-meshing-comparison.md)를 실제 실행했다. Framework 15부품은 Tri 183,552개와 Tet 476,248개를 생성했다. Hybrid 두 경로는 원본 부품 보존 검사에서 거부됐다. Radial 266부품은 Tri/Tet가 원본 면 삼각분할에 실패했고 Hybrid 두 경로가 메모리 제한에 도달했다. 8조건을 모두 관측했지만 전체 조립체의 모든 메시 방법이 성공한 것은 아니다.

**원래 대화의 현재 분기에서 사용자 발언 12건을 직접 회수했다.** [원래 지시와 적용 기준](recovered-user-instructions.md)에 발언별 요청과 적용 방법을 연결했다. 사용자 원문은 전체 기능·성능 축소 금지, 엔진·하우징·가전·전자·자동차의 복잡 형상과 Hex, 옵션별 이미지·성능, 필요 시 객체지향 재설계를 요구한다. U09는 되는 기능부터 완료하고 어려운 부분은 매뉴얼·기술문서·논문을 재조사해 메우라는 실행 순서도 명시한다. 사용자가 정확히 10종·90조건이나 특정 요소 수를 전체 완료 기준으로 지정한 것은 아니다.

[프로젝트 지침](../AGENTS.md), [재구현 범위](../RECONSTRUCTION.md), [CONTROL](reconstruction/CONTROL.json), [FULL_SCOPE](reconstruction/FULL_SCOPE.json)와 실제 구현·측정은 요구를 상세화하거나 이행 상태를 보여 주는 자료다. Free/Pro/Pro+라는 구분과 347항목·18작업 흐름은 과거 기능 조사·계획의 표현이며 사용자 발언의 직접 인용이 아니다. 이 계획은 전체 기능의 누락을 찾는 데 사용하며 시험 수를 채웠다고 전체 요청을 닫지 않는다.

## 요구사항별 증거와 빈칸

| 요구 | 확보된 근거 | 현재 비교가 채우지 못하는 부분 | 다음 완료 판단에 필요한 증거 |
|---|---|---|---|
| 전체 기능, 범위·성능 축소 금지 (U04·U05·U07) | 원문 요구를 상세화한 `FULL_SCOPE`의 Free/Pro/Pro+ 기능 조사·18범주·347검수 항목·18작업 흐름과 `CONTROL`의 후속 구현/실행 기록 | 메시 비교는 전체 제품 검증의 일부다. 최초 목록의 `NOT_RUN`과 항목 수는 이후 구현 상태를 그대로 나타내지 않는다. | 항목별 구현·원본 비교·실제 입력·미해결 사항을 연결하고 WF01–18의 설치본 작업 흐름을 확인 |
| 다양한 실제 복잡 부품 | [10종 입력 목록](complex-meshing-inputs.json): 엔진 5, 전자 2, 로봇청소기 3; 90–1,873면, 원형 보존. 추가 전체 조립체 15/266솔리드의 8조건 관측 | 최초 10종은 전부 단일 솔리드. 추가군은 Framework Tri/Tet만 생성. 엔진 공개 교육/설계 자료를 자동차 양산 부품 검증으로 일반화할 수 없다. | Framework 부품별 원본 ID·접촉 대응, 조립체 Hybrid 거부, Radial 면 삼각분할·메모리 제한의 후속 해결 |
| Tri/Quad/Tet/Hex 옵션별 비교 | 6개 표면/Tet 옵션과 3개 Hex 경로의 실행 도구; [기존 23면·구멍판·절곡 비교](meshing-options.md) | 모델마다 목표 크기 한 개만 비교하면 곡률·국부 크기·정확한 seed·얇은 벽·수렴·Fast/Standard 동일 경계 비교를 대표하지 않는다. | 같은 입력·설정을 고정한 옵션별 실제 생성물, 요소 가족, 실패 원인, 품질, 시간/RSS. 옵션 변화에 영향받는 대표 조건만 추가 |
| 복잡 중립면과 두께 | [공개 PSU 덕트 전체 원본](complex-midsurface-check.md)은 최초2.5GiB 종료 뒤81.95초·290.7MiB에24면 부분 BREP 저장·재열기까지 확인. 기존 [혼합 두께 6조건](reconstruction/mixed-thickness-mapping-evidence.json)과 BREP fixture 재사용; 과거 436건·방향 감사는 별도 유지 | 부분 후보에2개 연결성분·방향 문제·표시 누락2면·내부 및3D 경계의1e-4mm 기준 초과가 남는다. 유효한 BREP 저장을 정확한 중립면 성공으로 세지 않는다. 과거 159건은 표본 형상 일치이며 최근 실제 부품 8건의 차이도 남는다. | 적응 적합과 정확한 교차 경계를 개선하고 일대다 벽 대응·접합·법선·전체 포함을 확인한 뒤 shell PART/PROP→저장·내보내기 확인 |
| GUI에서 쓸 수 있는 결과 | [기존 Linux 앱 작업 실측](complex-mesh-session-check.md): 저장된 V6 155,518 Tet와 Framework 476,248 Tet를 내부 `_finished` 경계로 후보 창에 복원해 표시·GUI 채택·Undo/Redo·저장·새 프로세스 재열기·native 출력/재독해. 새 Netgen **Open saved mesh…**의 사용법과 정상 메뉴·파일 선택 검증은 [별도 복구 보고서](saved-cad-mesh-recovery.md)로 연결. 기존 Windows 23면 CAD·6,080 Hex8 기록은 별도 유지 | 기존 내부 복원 측정을 새 메뉴 진입의 측정으로 바꾸어 세지 않는다. 같은 규모의 Windows 작업과 실제 해석 정확도는 미확인이다. Pyramid5 혼합의 native 채택은 차단돼 있다. | 정상 메뉴 경로의 실제 확인 범위는 별도 보고서를 따르고, 같은 규모의 Windows 작업과 지원 요소 가족의 실제 해석을 확인. 혼합 가족의 물리 응답 문제를 해결한 뒤 채택 범위 재평가 |
| 좋은 메시와 수치 정확도 | [B1/B2/B3 감사](mesher-debate-and-qa-log.md)의 셀 체적·Jacobian·경계·계면 검사; 새 도구의 가족별 지표 | 생성 종료, 높은 Hex 비율, 이미지, 테스트 통과 수만으로 해석 적합성을 판단할 수 없다. | 부품별 CAD/메시 체적, 뒤집힘·퇴화, free/hanging/nonmanifold 경계, 공유면 방향·절점, 최소 품질과 불합격 수 |
| 실제 해석으로 이어지는 입력 | B3 Tet4의 실제 CCX 반력 1,000 N 제어 사례; 공개 Tutorial12 6,080 Hex8의 20 ms 실행·결과 기록 | B3 혼합 Pyramid5는 해당 솔버에서 거부됨. 별도 Hex8 성공은 Pyramid5의 native 지원이나 재료 응답 일치를 증명하지 않는다. | 생성물의 모든 실제 요소 가족을 지원하는 native 경로와 readback/질량/체적/하중·반력 검사. 미지원 가족을 지우거나 퇴화 다른 가족으로 몰래 치환하지 않음 |
| 큰 모델의 속도·메모리 | [성능 측정](meshing-performance.md): V6 155,518 Tet와 Framework 476,248 Tet의 실제 생성 및 별도 Linux 앱 작업 확인. Framework의 GUI/저장과 새 프로세스 재열기/출력은 합계 61.415초, 최대 RSS 1,841.4 MiB | 476,248개를 50만·100만 요소 실증으로 세지 않는다. 공유 환경의 1회 관측이며 같은 규모의 Windows·원제품 대비 성능은 미확인이다. 50만 Quad 객체 구성·100만 요소 품질 계산은 별도 범위다. | 50만·100만 실제 CAD의 전체 작업, Windows, 원제품과 동일 환경의 속도·메모리 비교와 중단·복구 한계 기록 |
| 객체별 책임 분리와 유지보수 | [메시 설계](meshing-design.md): 입력·worker 수명·전략·위상·경계 제약 분리. `CadMeshArchive`가 Netgen 저장 후보를 GUI·메셔와 독립적으로 읽고 쓰며 기존 채택 경로에 연결 | 클래스가 존재하는 것만으로 속도 개선이 입증되지 않는다. Python 요소별 객체·중복 복사 비용이 남음 | 새 경로가 같은 서비스·검증·취소를 사용하는지 코드 검토하고 실제 전체 흐름 메모리 측정 |
| 이미지·보고서·README, 중단 후 재개 | 기존 Git의 옵션 이미지·측정 JSON·Round5 이미지/감사 자료, 입력 URL·SHA·준비 스크립트 | 과거 측정과 새 코드의 결과, CAD 표시와 메시 표시, 로컬 존재와 원격 백업은 다르다. | 결과별 입력/코드/설정 식별자와 상태·로그·실제 배열/이미지 저장, 원격 checkpoint 확인, 복원 명령 및 미실행 작업 명시 |

`FULL_SCOPE`의 성능 축은 deck IO, CAD/중립면, 2D/3D 메시, 편집/품질, 결과/시간이력, fibre/SPH, 반복·오류 안정성까지 포함한다. 이 표에서 좁은 사례를 검증해도 나머지 요구는 남는다. 특히 436건 중립면 비교, 90조건 메시 비교, 68개 외부 도구 검토, 테스트 개수는 서로 다른 분모이며 합산한 성공률을 만들지 않는다.

저장 후보 복구의 새 구현은 Netgen의 `report.json`/`archive.json` 패키지 열기, 원본 CAD 보호, 같은 CAD 범위의 명시적 교체, 구버전의 생성 옵션 미기록 표시를 포함한다. 기존 Hex/Gmsh `metadata.json` 후보 열기와는 별도 경로다. [새 복구 보고서](saved-cad-mesh-recovery.md)의 실제 확인 범위와 실패를 따르며, 이 기능 추가를 범용 Hex·복잡 중립면·Windows 대형 작업·실제 해석 또는 제품 전체 완료로 확대하지 않는다.

## 후속 수정의 실제 범위

구조화 곡면 경계와 Quad CAD 투영을 수정한 뒤 영향받은6조건만 새 배치로 실행했습니다. V6 블록·캠 하우징의 구조화 Quad-Dom, V6·Framework 덮개의 비구조 Quad-Dom/Quad-Only가 전체 CAD 면을 유지하고 열린 경계·비다양체·뒤집힌 Quad0을 기록했습니다. 잔여 Tri와 저품질 요소는 [수정 전후 이미지·수치](complex-meshing-comparison.md#수정-후-추가-확인-7건)에 남깁니다. 기존90조건의 상태·시간·품질을 바꾸거나 후속 성공을 합산하지 않았습니다.

Framework의 최초 Gmsh 독립 조립체는 국부 극점 과분할을 수정한 뒤에도 다른 면에서 native crash가 발생했습니다. 후속으로 동일 Netgen CAD와 저장된183,552Tri를 재사용하는 경로를 구현했습니다. 완료한15부품의 core 판정을 재사용한 v3는70.95초에336,930Tet를 반환했으며 원래1,875면·15부품을 유지했습니다. Hex/Pyramid는0개이므로 명시 Tet fallback의 복구 성공입니다. 원래 표면·소유·부품별 품질을 독립 대조했고, 실제 Mesh 메뉴·두 파일 선택·전체채택·Undo/Redo·저장·새 프로세스 재열기·RAD도 확인했습니다. GUI 전체104.88초·2,501.2MiB, fresh 재열기40.01초·1,992.3MiB로 메모리 부담은 남습니다. 완성 후보의 경계 패키지와 경로가 바뀐 완료 캐시 재사용도 보존했습니다. CAD 실패면 ID·상태와 실제 Locate도 구현했으며, 원형을 자동 수리하거나 실패면을 지워 성공시키지 않습니다.

별도 [Tet4→Hex8 변환](tet-to-hex-conversion.md)은 V6의155,518Tet를622,072Hex로 만들고, 정상 앱 메뉴에서 완전한 저장패키지를11.875초에 다시 표시했습니다. 외피182,904Quad를 저장배열과 전량 대조했고 원래 CAD/Tet·전체 Hex를 보존했습니다. 품질하한0.1 미달3,622개로 V6 native 채택은 차단합니다. 작은2부품 제어 사례의 채택·프로젝트 재열기를 복잡 V6 하중해석으로 확대하지 않습니다.

Pyramid는 기존 배포 솔버의 차단을 유지하면서 별도 소스 수정본의 초기 질량 분포와 적분체적 정규화를 검증했습니다. 기존6아핀 조건·자유 apex 진동·순수 Hex/Tet 회귀가 통과했으며 주기오차0.00530%입니다. [실험 결과와 제외 조건](pyramid-native-solver-findings.md)을 따르며 일반 소성·접촉·큰 변형·MPI·Windows의 완료 근거로 사용하지 않습니다.

## 현재 10종의 정확한 입력 범위

| 묶음 | 사례 | 면 수 | 범위 |
|---|---|---:|---|
| V6 엔진 | block / cylinder head / exhaust manifold | 380 / 172 / 90 | 각 공개 STEP 단일 솔리드 전체; 교육·설계 자료 |
| 방사형 엔진 | `16-Crankcase` / `33-Came Housing` | 141 / 223 | 전체 엔진에서 지정한 부품 정의 2개; 전체 조립체 아님 |
| Framework | 메인보드 케이스 오른쪽 하부 덮개 / Desktop PSU duct | 481 / 115 | 전자는 전체 출력용 케이스의 한 부품, 후자는 공개 단일 솔리드 전체 |
| Oomwoo 로봇청소기 | brush housing / dust bin / suction mount | 1,873 / 890 / 1,729 | 각 공개 STEP 단일 솔리드 전체 |

각 입력의 원본 출처·라이선스·선택 방식·단위·해시는 [카탈로그](complex-meshing-inputs.json)에 있다. 비교 도구의 CAD 원본 그림은 표시용 테셀레이션이고, 생성 메시나 중립면으로 표기하지 않는다. `prepared_hex`, `revolved_hex`, `hybrid_hex`에는 서로 다른 형상 전제가 있으며 조건 불충족을 성공으로 바꾸지 않는다. 조립체와 명시적 Tet fallback 옵션은 [Hex 실행 도구](../scripts/reconstruction/complex_hex_comparison.py)에 별도로 있다.

## 캐시 원본으로 추가 실행한 전체 조립체

2026-12-01에 캐시된 아래 두 STEP을 `STEPControl_Reader`로 읽고 `TransferRoots()` 후 `OneShape()`의 **위치가 포함된 고유 TopAbs_SOLID/TopAbs_FACE**를 `TopExp.MapShapes`로 셌다. 둘 다 1개 root 전체 transfer에 성공했다. 메시 생성·형상 수리·부품 제거·재배치를 하지 않은 입력 inventory다. 읽기 성공 자체는 CAD 유효성·접촉 적합성·메시 성공 판정이 아니다.

| 원본 파일 | 크기 | 솔리드 | 면 | 추가하는 검증 범위 |
|---|---:|---:|---:|---|
| `source-cache/framework_mainboard_printable_case_full_original.step` | 2,506,868 B | 15 | 1,875 | 실제 다중 부품 케이스의 배치·부품 유지, 표면/Tet, 조립체 hybrid와 명시적 fallback |
| `source-cache/radial_engine_assembly.step` | 13,389,913 B | 266 | 10,330 | 전체 엔진 규모의 원형·계층/부품 inventory, 제한 내 생성·진행·취소와 실패 보존 |

파일명은 [다운로드 도구](../scripts/reconstruction/download_complex_mesh_inputs.py)가 사용하는 입력 디렉터리 기준이다. 두 원본은 기존 카탈로그의 `sources`에 이미 등록되어 있다. 이 추가군의 결과는 기존 10×9 비교와 별도 표에 기록한다. 266솔리드 작업의 시간·메모리 제한 도달은 실제 관측 결과로 남기며 작은 부품 추출 성공으로 대체하지 않는다.

추가 실행은 [고정 조립체 카탈로그](assembly-meshing-inputs.json)와 [별도 오케스트레이터](../scripts/reconstruction/assembly_mesh_comparison.py)를 사용했다. 원본 솔리드 각각의 위치 변환·세계 좌표 범위·질량중심·체적을 수치 자료에 남겼다. Framework Tet는 15/15 body와 1,875/1,875면을 유지하고 비양수 Tet는 0개였다. 전체 체적 오차는 0.255%, 부품별 최대 1.542%였다. 이 값은 부품별 원본 ID·접촉의 완전한 대응 또는 해석 정확도 검증은 아니다. Radial은 원형 표시에서도 1개 면의 삼각분할이 불가능했고, 원본의 작은 조각을 삭제하지 않았다.

## 이미 보존된 결과를 먼저 재사용

| 자료 | 회수해서 쓸 수 있는 것 | 해석의 한계 |
|---|---|---|
| [Round5, 2026-11-04](mesher-evidence/2026-11-04/round5/README.md) | Git의 4개 이미지(`practical_cad_overview`, `occt_bottom_tethex_audit_v43_cad_mesh_cutaway`, `mesquite_before_after`, `beam_hex80_transition`), 76개 원감사/실행자료 요약과 SHA, 68항목 카탈로그, 자체 harness | 원본 CAD·대형 메시·외부 실행파일 전체는 저장소 사본에 없다. 복잡 실제 CAD 3종과 별도 준비 입력 연구를 새 10종 실행으로 세지 않음. 범용 자동 Hex나 solver export의 신규 승인 근거가 아님 |
| [Round5 보존 검증](mesher-evidence/2026-11-04/round5/REPOSITORY_VALIDATION.json) | 343개 선별 파일 byte-identical 보존 검사, 감사 표·메타데이터 일관성 검사 | 2026-11-04 연구 자료의 보존 검증이며 새 메셔·Windows·GUI·솔버 실행 아님 |
| [B1/B2/B3 복잡 CAD 제어 사례](mesher-debate-and-qa-log.md), [재현 코드](../tests/test_mesher_complex_3d_benchmarks.py) | 보스·구멍 브래킷, 28블록 회전 하우징, 7솔리드 볼트/가스켓 조립체. 두 계면 정책, hybrid fallback, CCX 평형의 기존 측정 | 실제 OCC 형상이지만 자체 생성 시험편. 새 공개 산업 CAD 또는 전체 상용 기능의 검증 수로 세지 않음. 기록된 Windows/Gmsh 4.15.2와 revision에 한정 |
| [2026-11-02 중립면](mesher-evidence/2026-11-02/midsurface/independent-review.md) | plate/rounded-L의 실제 source/candidate BREP, 해시·치수·두께·경계·재열기 결과 | 두 고정 합성 fixture. 자동 면쌍, rib/junction, 일반 가변 두께·제품 GUI 완료를 증명하지 않음 |
| [두께 fixture](../tests/reconstruction/fixtures/thickness_fields/), [혼합 두께 측정](reconstruction/mixed-thickness-mapping-evidence.json) | 곡면+평판 혼합, tapered plate, drafted rib의 원 BREP와 mapping 기록 | 새 실제 케이스의 복잡 중립면 추출 성공으로 바꾸지 않음 |
| [기존 옵션 이미지](meshing-options.md), [원시 성능 JSON](meshing-performance-data.json), [Windows 제품 기록](reconstruction/PRODUCT_STATUS.md) | 기존 23면 CAD와 구멍·절곡 비교, 실행 범위가 명시된 수치, 공개 6,080 Hex8 결과 | 코드/설정이 영향을 받지 않은 과거 증거로 유지. 현 실행과 동일 버전의 재측정으로 표현하지 않음 |

## 남은 실행의 우선순위

아래는 현재 결함과 미확인을 정리한 구현 계획이다. U09에 따라 가능한 기능의 실제 앱 작업을 먼저 마무리하며, 어려운 부분은 관련 원제품 매뉴얼·기술문서·논문과 구현을 재조사해 수정 경로를 찾는다. 같은 실패의 재실행이나 실패 보고서 작성만으로 기능을 완료 처리하지 않는다.

1. **가능한 기능의 GUI 흐름 완성:** V6 155,518 Tet와 Framework 476,248 Tet의 [기존 Linux 표시·채택·Undo/Redo·저장·재열기·native 출력](complex-mesh-session-check.md)은 내부 후보 복원 경로의 완료 기록으로 유지한다. Netgen 저장 후보의 정상 메뉴 진입을 구현했으며, 파일 선택·이동한 패키지·새 프로세스 재열기의 실제 확인은 [별도 복구 보고서](saved-cad-mesh-recovery.md)를 따른다. 지원 요소의 실제 해석 등 남은 사용 흐름을 우선 마무리하고 같은 규모의 Windows 작업은 해당 환경에서 별도로 확인한다. Pyramid5 혼합의 물리 응답 문제는 아직 남아 있다.
2. **전체 조립체의 어려운 부분 병행 해결:** 2종×4경로의 관측은 완료했다. 성공한 Framework Tri/Tet는 부품별 원본 ID와 공유/분리된 계면까지 확인한다. Framework Hybrid 원본 보존 실패와 Radial 면 삼각분할·메모리 제한은 해당 매뉴얼·기술문서·논문과 구현을 재조사해 수정 경로를 정한 뒤 영향받는 조건을 확인한다.
3. **중립면·가변 두께의 어려운 부분 병행 해결:** [PSU 덕트 추출과 진단](complex-midsurface-check.md)은24면 부분 BREP 저장·재열기까지 진전됐으나 내부·경계 정확도와 연결 기준을 만족하지 못한다. 이미 완료한 적합을 checkpoint에서 재개하며 실제 교차 경계와 벽 대응을 수정한다. 저장된 mixed-field·drafted-rib·variable-plate의 6조건 결과를 재사용하고, 메모리 증가 원인과 관련 추출 알고리즘·원제품 기술 자료를 재조사해 수정한다. 과거 436건을 숫자를 늘리려고 전부 다시 돌리지 않는다.
4. **실제 큰 모델의 추가 비용:** 15.6만·47.6만 Tet의 Linux 전체 앱 작업은 실측했다. 50만·100만 요소에 도달하는 실제 CAD 작업, Windows와 원제품 동일 환경 비교가 남아 있다. 단계별 시간/RSS와 중단·복구 결과를 보존하고 예산을 넘으면 그 한계를 기록한다. 전 입력×전 옵션×전 크기를 무차별로 반복하지 않는다.
5. **누락만 재실행:** 입력·설정·코드 식별자가 같은 완결 결과와 이미지/배열은 재사용한다. 새 코드의 영향을 받은 조건, 누락·손상 결과, 위에서 드러난 검증 축에만 추가 실행을 배정한다. 원본 성능 비교와 전체 기능의 미해결 항목은 계속 열어 둔다.

최초 감사에서는 문서·코드·기존 증거와 두 조립체의 읽기/개수/해시만 확인했다. 후속 작업에서는 고정 제품 checkout으로 전체 조립체의 8개 메시 조건과 2개 원형 표시를 직접 실행했다. 각각 1 thread·180초·프로세스 트리 RSS 2.5 GiB 제한이며 Hybrid API 제한은 165초다. 실패와 제한 종료도 완료된 관측으로 보존했다. 이 담당 작업에서 GUI 조작이나 솔버 해석은 수행하지 않았다.
