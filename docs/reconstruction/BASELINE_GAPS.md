# BeidPrep 독립 복제 baseline gap map

감사 날짜: 2026-11-30 · baseline: `8529bc2123289808a2729d63bc791ce7f6be3aea` · 대상: BeidPrep BeidPrep 2.0.1-beta

현재 baseline은 일부 전처리 작업이 가능한 출발점이다. 전체 기능이나 성능의 복제 완료가 아니다. 원본의 전처리·후처리·시간이력·해석 실행·고급 기능은 모두 계속 목표 범위에 포함한다. 과거 Prep/Workbench 소유 경계는 이 독립 제품의 기능을 제외하는 이유가 아니다.

이 보고서는 고정 commit의 source/test를 검토한다. 동시 진행 중인 후속 구현은 별도 검증 전까지 이 baseline 판정을 바꾸지 않는다. 감사자는 이 문서와 JSON만 작성했으며 제품 코드는 변경하지 않았다.

전체 원본 workflow의 동등성 확인 완료 항목: **0**. 표의 local counterpart는 기능 동등성 인증이 아니다. 기준 목록은 [FULL_SCOPE.json](FULL_SCOPE.json)의 문서 항목 319개와 미확정 후보 28개, 총 347개이며 모두 연결했다. 미확정 후보도 범위에서 제외하지 않았다.

Inventory SHA256: `001bb92cbeaeb64d3eb5edc2676248aa9eac662e05a478626b6cd13edf850cb1`. 상세 구조·hash·모든 증거는 [BASELINE_GAPS.json](BASELINE_GAPS.json)에 있다.

## 실제 원본 증거와 남은 oracle

Disrobe 0.10.6으로 보호 payload 654개를 strict unpack했고 코드 객체 16,265개, AST parse 가능 source 613개를 확보했다. 초기 wrapper-only 한계가 그대로라는 평가는 현재 증거와 맞지 않는다. 이 수치는 source 접근성의 증거이며 기능 동등성은 아니다.

제한 함수 oracle도 존재한다. 원본 모핑 helper의 bytecode 기반 fixture 36개, ownmesh PE numerical leaf 12개, fastfill PE numerical leaf 58개를 독립 fixture와 비교했다. bytecode 진입/종료 보호 표지 처리나 PE leaf에 필요한 CRT 수학 함수 공급은 별도 기록되어 있다. 전체 원본 Windows 앱·GUI·solver 흐름·대규모 성능을 실행한 증거와는 범위가 다르다.

### Baseline 모핑의 확인된 수학 차이

동일 정규 quad grid에서 원본 helper와 baseline의 Dome/Cone을 비교했다. 원본 helper는 seed 자체를 출력하지 않으므로 공통 non-seed 노드만 비교했다. 네 경우 모두 절대 오차 1e-12 기준에 실패한다. 기존 local invariant 테스트 성공이 원본과 같은 모핑을 보장하지 않는 직접 반례다.

| 원본 fixture | 비교 노드 수 | 최대 weight 절대오차 | 1e-12 일치 |
| --- | --- | --- | --- |
| regular-ring-smoothstep-N2 | 8 | 0.00343860543207 | 아니오 |
| regular-ring-smoothstep-N5 | 48 | 0.13449139339 | 아니오 |
| regular-ring-exponential-N2 | 8 | 0.176813730185 | 아니오 |
| regular-ring-exponential-N5 | 48 | 0.10062229908 | 아니오 |

이후 모핑 재구현에서 원본의 거리 방식·fade·ring cutoff·seed/boundary 동작과 실제 적용 후 품질 정책까지 별도로 검증해야 한다. 이 표는 commit 8529bc2의 차이를 말하며 후속 코드의 판정은 아니다.

## 수행한 검증

독립 replica source 경로를 지정한 선별 회귀 테스트: **387 passed, 13 skipped, 0 failed**, 7.77초. Python 3.12.14, Linux, Qt offscreen 환경이다. 전체 test suite 결과가 아니며 이전 109개 실행과 중복되므로 합산하지 않는다.

13개 skip은 Gmsh SDK가 실행 interpreter에 없어서 발생했다(모델링 adoption 3개, 외부 mesh import 10개). 외부 solver 물리 해석, Windows 배포, 원본 앱 전체 workflow, 실제 사용자의 대형 GUI session은 실행하지 않았다.

실행 파일: [tests/test_project_roundtrip.py](../../tests/test_project_roundtrip.py), [tests/test_radioss_editing.py](../../tests/test_radioss_editing.py), [tests/test_modeling_commands.py](../../tests/test_modeling_commands.py), [tests/test_analysis_cases.py](../../tests/test_analysis_cases.py), [tests/test_source_models.py](../../tests/test_source_models.py), [tests/test_meshing_criteria.py](../../tests/test_meshing_criteria.py), [tests/test_surface_tet.py](../../tests/test_surface_tet.py), [tests/test_mesh_edit_candidates.py](../../tests/test_mesh_edit_candidates.py), [tests/test_external_mesh.py](../../tests/test_external_mesh.py), [tests/test_structured_geometry.py](../../tests/test_structured_geometry.py), [tests/test_morph_field.py](../../tests/test_morph_field.py), [tests/test_morph_quad_quality.py](../../tests/test_morph_quad_quality.py), [tests/test_node_morph.py](../../tests/test_node_morph.py), [tests/test_node_morph_ui.py](../../tests/test_node_morph_ui.py).

## 규모·성능 한계

새 subprocess에서 정규 quad grid를 만들고 pure morph field만 한 번씩 측정했다. rings=5, seed는 중앙, 변위는 Z=0.1이며 매번 이동 노드 수는 81개다. 시간은 fixture 생성 제외, RSS는 fixture를 포함한 process 최고치다. AMD EPYC 9V45 / Python 3.12.14 환경이다.

| Quad 수 | 노드 수 | 이동 노드 수 | field 초 | process peak RSS MiB |
| --- | --- | --- | --- | --- |
| 400 | 441 | 81 | 0.002365 | 11.12 |
| 10,000 | 10,201 | 81 | 0.041416 | 21.23 |
| 90,000 | 90,601 | 81 | 0.433105 | 124.84 |
| 250,000 | 251,001 | 81 | 1.432252 | 308.98 |

이는 p95·성능 상한·원본 대비 속도·전체 앱 비용을 확정하지 않는다. 작은 이동 영역이어도 전체 인접 graph 생성 비용이 커진다. session apply, quad 품질 검사, VTK, undo snapshot, 저장/재열기는 포함하지 않았다.

기존 CURRENT_STATE에는 1M-element 표시 토글의 p50 55.432 ms / p95 97.601 ms / max 106.555 ms 기록이 있다. 이번 감사에서 재실행하지 않은 과거 특정 동작의 기록이며 전체 앱 성능이나 현재 원본 대비 우위의 근거로 확대하지 않는다.

| 구현 경로 | 하드 한계/기본값 | 근거 |
| --- | --- | --- |
| Structured recipe | 250,000 elements / 500,000 nodes / recipe 1 MiB | structured_geometry.py:13 |
| Closed TRI 입력/평활화 | 입력 32 MiB / 100,000 nodes / 200,000 TRI / 250,000 pairs / 200,000 tet / 100 iterations / edge aspect 4 | surface_tet.py:16 |
| Hybrid hex core | grid 100,000 voxels | hybrid_hex_core_geometry.py:19 |
| Gmsh worker | 기본 timeout 120초, 설정 가능 | gmsh_backend.py:155 |
| Structured worker | 기본 timeout 30초, 설정 가능 | structured_mesh.py:234 |

대형 형상 meshing, 고차/혼합 요소, 수백만 요소 결과 frame 전환, 장시간 해석·worker 실패/재개, 100회 반복 soak와 메모리 회수의 실측은 남아 있다. 원본과 같은 입력·hardware·설정에서 시간과 peak memory를 함께 비교해야 한다.

## Round-trip 경계

| 경로 | 현재 근거/상태 | 손실·미검증 경계 |
| --- | --- | --- |
| untouched RAD bytes | limited_fixtures_verified | arbitrary full-card semantic corpus not verified |
| edited node coordinates | known_precision_reduction | 12 significant decimal digits; not arbitrary binary-float lossless |
| foreign native solver/project formats | not_implemented_or_not_verified | no general BeidPrep project or full other-solver deck round-trip |
| fresh CAD topology IDs | new_identity_by_design | cross-import topology matching explicitly not claimed |
| unsupported cards during structural remap | rejected | preserving raw text does not make reference rewrite safe or supported |
| standalone MSH mixed/high-order | restricted_adoption | reader inventory preservation and adoption/native support are distinct |

## Local 판정 정의와 inventory 연결

| 판정 | 의미 | 항목 수 |
| --- | --- | --- |
| limited_counterpart | 좁은 local command와 fixture를 확인; 원본 acceptance 항목 전체 완료는 아님 | 13 |
| partial_counterpart | 관련 구현이 있으나 원본 항목의 기능/범위/옵션/워크플로가 부족 | 106 |
| no_product_counterpart | baseline 제품에서 해당 원본 작업의 실행 경로를 확인하지 못함 | 184 |
| not_individually_verified | 관련 기반은 있지만 이 원본 command/분류/gesture의 endpoint를 개별 확정하지 못함 | 12 |
| original_contract_unresolved | 원본 자체의 정확한 기능/카드/필드 명세가 미확정 | 29 |
| independent_policy_required | 원본 서비스/identity와 분리된 자체 capability/공지/배포정책 설계 필요 | 3 |

이 수량은 요구 항목의 연결/분류 수이며 개발 완료율이 아니다. 한 항목이 여러 baseline 그룹에 연결될 수 있다. 원본 Free/Pro/상세 미확정 구분과 수록 여부는 JSON에 보존했고 전부 full replica 범위에 포함했다.

## 기능군별 구현과 부족한 부분

### BG001 · RAD 원문·INCLUDE 읽기/저장

Local 판정: `implemented_narrow` · 원본 비교: `unverified_full_workflow`.

원문과 sparse patch를 분리하고 .caeprep에 소스 자원을 묶는다. 명시 INCLUDE·#ENDDATA·CRLF 및 저장 실패 원자성의 제한 fixture가 있다.

- 무편집 원문 보존은 임의 버전/모든 카드의 의미 해석을 뜻하지 않는다.
- BeidPrep가 같은 입력을 읽고 다시 쓴 출력과의 전수 비교가 없다.

Source: [src/caelab_prep/radioss/deck.py](../../src/caelab_prep/radioss/deck.py), [src/caelab_prep/radioss/includes.py](../../src/caelab_prep/radioss/includes.py), [src/caelab_prep/application/storage.py](../../src/caelab_prep/application/storage.py).

Test 근거: [tests/test_project_roundtrip.py](../../tests/test_project_roundtrip.py), [tests/test_radioss_editing.py](../../tests/test_radioss_editing.py).

남은 검증: 여러 solver 버전·포함 깊이·인코딩·비표준 행의 양방향 round-trip corpus; 원문 byte 비교와 카드/참조/단위 의미 비교를 분리.

Inventory: FILES-002, FILES-003, FILES-005, FILES-006, FILES-012, FILES-014, FILES-015.

### BG002 · 전체 파일 포맷·원제품 프로젝트 호환

Local 판정: `absent` · 원본 비교: `unverified_full_workflow`.

제품 CLI의 문서 중심은 RAD/.caeprep이며 CAD 교환 형상과 제한 MSH reader를 별도로 연결한다.

- BeidPrep 고유 프로젝트 reader/writer가 없다.
- BDF/INP/K/결과 포맷 등의 전체 원제품 지원표와 대응하는 범용 import/export 구현은 확인되지 않는다. 외부 예제나 mesh-only CalculiX writer는 전체 포맷 지원이 아니다.

Source: [src/caelab_prep/cli.py](../../src/caelab_prep/cli.py), [src/caelab_prep/application/external_mesh.py](../../src/caelab_prep/application/external_mesh.py), [src/caelab_prep/application/mesher_solver_gate.py](../../src/caelab_prep/application/mesher_solver_gate.py).

Test 근거: [tests/test_external_mesh.py](../../tests/test_external_mesh.py), [tests/test_project_roundtrip.py](../../tests/test_project_roundtrip.py).

남은 검증: 원본 포맷 목록을 개별 subtype/version으로 고정; 포맷별 ID·요소순서·단위·그룹·재료·조건·좌표계·메타데이터 손실 계측.

Inventory: FILES-002, FILES-003, FILES-004, FILES-006, FILES-009, FILES-010, FILES-011, FILES-012, FILES-014, FILES-015.

### BG003 · 전체 solver 카드 편집

Local 판정: `partial` · 원본 비교: `unverified_full_workflow`.

기존 LAW1/LAW36 일부 탄성 scalar, shell/beam/truss 단면 일부 값, PART, BCS, TYPE7/24 마찰 등의 한정 schema가 있다. 신규 생성 writer 범위는 더 좁다.

- LAW36 전체 플라스틱 거동을 작성하는 완전 편집기가 아니다.
- 미지원 카드를 원문으로 보관하는 것과 필드/참조를 이해하고 수정하는 것은 다르다. 전체 카드 카탈로그·버전별 discriminator가 없다.

Source: [src/caelab_prep/radioss/deck.py:259](../../src/caelab_prep/radioss/deck.py), [src/caelab_prep/radioss/modeling.py](../../src/caelab_prep/radioss/modeling.py), [src/caelab_prep/application/rad_provider.py](../../src/caelab_prep/application/rad_provider.py).

Test 근거: [tests/test_radioss_editing.py](../../tests/test_radioss_editing.py), [tests/test_radioss_defaults.py](../../tests/test_radioss_defaults.py), [tests/test_modeling_commands.py](../../tests/test_modeling_commands.py).

남은 검증: 원본 카드 목록×버전×옵션의 필드 coverage 및 fail-closed 목록; 각 카드 생성/수정/복사/삭제/저장 후 실제 solver reader 대조.

Inventory: PLATFORM-011, FILES-017, FILES-018, CARDS-001, CARDS-002, CARDS-003, CARDS-004, CARDS-005, CARDS-006, CARDS-007, CARDS-008, CARDS-011, CARDS-016, CARDS-017, CANDIDATE-013, CANDIDATE-027.

### BG004 · 재료 생성·재료 라이브러리·보정

Local 판정: `partial` · 원본 비교: `unverified_full_workflow`.

등방 선형 탄성 LAW1 생성, 기존 제한 재료 scalar 수정과 part 할당을 지원한다.

- 광범위 비선형·점탄성·손상·복합재·시험곡선 보정 library가 없다.
- 재료 수치와 curve 연결의 전체 원제품 의미 대응이 검증되지 않았다.

Source: [src/caelab_prep/application/session.py:469](../../src/caelab_prep/application/session.py), [src/caelab_prep/application/material_binding.py](../../src/caelab_prep/application/material_binding.py), [src/caelab_prep/radioss/modeling.py:64](../../src/caelab_prep/radioss/modeling.py).

Test 근거: [tests/test_modeling_workflow.py](../../tests/test_modeling_workflow.py), [tests/test_live_material_binding_d19.py](../../tests/test_live_material_binding_d19.py).

남은 검증: 재료 family별 원본 작업과 동일 시험입력/보정계수/방향 응답 비교; 단위·밀도·온도/변형률속도 의존성 및 solver field readback.

Inventory: CARDS-009, CARDS-010, AUTOMATION-018.

### BG005 · 단면·두께·파트 할당

Local 판정: `partial` · 원본 비교: `unverified_full_workflow`.

shell 두께와 제한 solid property 생성, 일부 beam/truss 값과 PART material/property 관계를 편집한다.

- 일반 단면 형상 계산·composite layup·분포 두께·전 솔버 단면 family는 없다.
- 고급 요소 형식은 display/생성과 native 채택 가능 범위가 서로 다르다.

Source: [src/caelab_prep/application/session.py:479](../../src/caelab_prep/application/session.py), [src/caelab_prep/radioss/modeling.py:188](../../src/caelab_prep/radioss/modeling.py), [src/caelab_prep/application/rad_provider.py:430](../../src/caelab_prep/application/rad_provider.py).

Test 근거: [tests/test_modeling_commands.py](../../tests/test_modeling_commands.py), [tests/test_part_reassignment.py](../../tests/test_part_reassignment.py).

남은 검증: 원본 단면 family 및 assignment sharing 의미 비교; 질량·관성·두께 방향·적층 순서 실제 solver 검증.

Inventory: CARDS-009, CARDS-010, CONNECTORS-003, AUTOMATION-018.

### BG006 · 조립체·소스·ID/좌표계

Local 판정: `partial` · 원본 비교: `unverified_full_workflow`.

닫힌 native 참조 profile 안에서 source-qualified ID, 명시 remap, INCLUDE archive, part 및 좌표계 관계를 관리한다.

- SUBSET·센서·일부 TYPE7 옵션·per-card unit override 등은 assembly remap에서 거절한다.
- instance 관계가 일반 placement/형상 복제/transform 지원을 뜻하지 않는다.

Source: [src/caelab_prep/radioss/assembly.py:17](../../src/caelab_prep/radioss/assembly.py), [src/caelab_prep/radioss/assembly.py:95](../../src/caelab_prep/radioss/assembly.py), [src/caelab_prep/application/source_models.py](../../src/caelab_prep/application/source_models.py).

Test 근거: [tests/test_source_models.py](../../tests/test_source_models.py), [tests/test_instance_references.py](../../tests/test_instance_references.py), [tests/test_mixed_relations.py](../../tests/test_mixed_relations.py).

남은 검증: 중복 native ID·중첩변환·assembly hierarchy·local/global frame corpus; 원제품 가져오기 후 편집/재내보내기 의미 보존.

Inventory: FILES-007, FILES-008, FILES-016, GROUPS-007.

### BG007 · 집합·선택·멤버 검토

Local 판정: `implemented_narrow` · 원본 비교: `unverified_full_workflow`.

명시 절점/요소/파트 집합과 선택, 멤버 변경 영향 검토 및 stale 재연결을 제공한다.

- 원제품의 모든 선택 조건·surface/segment 집합·기하 질의 선택과의 대응표가 없다.
- 동적 또는 규칙 기반 집합의 변경 후 유지 동작은 확인되지 않았다.

Source: [src/caelab_prep/application/group_members.py](../../src/caelab_prep/application/group_members.py), [src/caelab_prep/application/reconnection_review.py](../../src/caelab_prep/application/reconnection_review.py), [src/caelab_prep/cae_core/document.py](../../src/caelab_prep/cae_core/document.py).

Test 근거: [tests/test_group_member_review.py](../../tests/test_group_member_review.py), [tests/test_groups_ui.py](../../tests/test_groups_ui.py), [tests/test_selection_menu.py](../../tests/test_selection_menu.py).

남은 검증: 선택/필터 종류별 원본 입력과 정확한 ID 집합 비교; 문서/geometry 변경 후 membership 및 stale 의미 비교.

Inventory: GROUPS-001, GROUPS-002, GROUPS-003, GROUPS-004, GROUPS-005, GROUPS-006, GROUPS-007, GROUPS-008.

### BG008 · 3D 표시·피킹·단면·색상

Local 판정: `partial` · 원본 비교: `unverified_full_workflow`.

VTK mesh 표시, part 숨김/격리, entity 선택, 요소 계열 색상과 축 정렬 crinkle 단면을 제공한다.

- 원본 전체 selection mode·interactive widget·CAD editing view·measure/annotation·dense-model UX 동등성은 미검증이다.
- offscreen 위젯 검사나 저장 PNG는 Windows OS 입력·GPU 렌더·피킹 정확도의 전체 판정이 아니다.

Source: [src/caelab_prep/ui/viewport.py:496](../../src/caelab_prep/ui/viewport.py), [src/caelab_prep/ui/viewport.py:689](../../src/caelab_prep/ui/viewport.py), [src/caelab_prep/ui/viewport.py:707](../../src/caelab_prep/ui/viewport.py).

Test 근거: [tests/test_viewport_visibility.py](../../tests/test_viewport_visibility.py), [tests/test_prep_hybrid_slice_gui.py](../../tests/test_prep_hybrid_slice_gui.py), [tests/test_viewport_scaling.py](../../tests/test_viewport_scaling.py).

남은 검증: 같은 모델·카메라·DPI에서 원제품 표시/선택/취소/오류 복구 비교; 가려진 셀·뒤면·고차 요소·대규모 선택 오차 및 frame latency.

Inventory: PLATFORM-014, PLATFORM-015, PLATFORM-016, INTERFACE-001, INTERFACE-003, INTERFACE-004, INTERFACE-005, INTERFACE-006, INTERFACE-007, INTERFACE-008, INTERFACE-009, INTERFACE-010, INTERFACE-011, INTERFACE-012, INTERFACE-015, INTERFACE-017, INTERFACE-018, INTERFACE-019, INTERFACE-020, INTERFACE-022, INTERFACE-023, INTERFACE-024, INTERFACE-025, CANDIDATE-011, CANDIDATE-012.

### BG009 · 절점 이동·변환·투영

Local 판정: `partial` · 원본 비교: `unverified_full_workflow`.

source-qualified 절점의 절대좌표 이동을 품질/조건 검토 후 한 Undo로 적용한다.

- 원제품 mouse drag, 법선 이동, CAD면 투영, 회전/스케일/대칭 등 전체 변환 계약이 구현·대조되지 않았다.
- 변경 좌표는 native 필드의 12자리 유효숫자로 반올림되므로 edited-float bitwise 보존이 아니다.

Source: [src/caelab_prep/application/node_moves.py:143](../../src/caelab_prep/application/node_moves.py), [src/caelab_prep/radioss/deck.py:461](../../src/caelab_prep/radioss/deck.py), [src/caelab_prep/ui/node_moves.py](../../src/caelab_prep/ui/node_moves.py).

Test 근거: [tests/test_node_moves.py](../../tests/test_node_moves.py), [tests/test_node_moves_ui.py](../../tests/test_node_moves_ui.py).

남은 검증: 변환별 정확한 좌표 oracle, frame/단위/선택 공유/취소/Undo 비교; 원제품 native 숫자 정밀도 및 허용오차 규정.

Inventory: INTERFACE-014, EDIT-002, EDIT-003, EDIT-004, EDIT-009, EDIT-010, EDIT-014, EDIT-015, EDIT-016.

### BG010 · 셸 모핑

Local 판정: `partial` · 원본 비교: `known_math_difference_full_workflow_unverified`.

자체 Rings/edge-Distance와 Dome/Cone/Fade, 다중 seed 동일 변위, 공유 PART/비셸 경계 고정, 품질/Undo/save를 연결했다.

- 후속 원본 수학 bytecode fixture와 baseline Rings N2/N5·Dome/Cone을 비교해 4/4에서 가중치 불일치를 확인했다. 전체 drag/경계/Distance·GUI oracle는 아직 미검증이다.
- 면내/면외 제한 shell 작업만 확인했다. 일반 솔리드 모핑·형상 구속·원제품 성능 비교가 없다.

Source: [src/caelab_prep/cae_core/morph.py](../../src/caelab_prep/cae_core/morph.py), [src/caelab_prep/application/node_moves.py:101](../../src/caelab_prep/application/node_moves.py), [src/caelab_prep/application/mesh_edit_candidates.py:267](../../src/caelab_prep/application/mesh_edit_candidates.py).

Test 근거: [tests/test_morph_field.py](../../tests/test_morph_field.py), [tests/test_morph_quad_quality.py](../../tests/test_morph_quad_quality.py), [tests/test_node_morph.py](../../tests/test_node_morph.py), [tests/test_node_morph_ui.py](../../tests/test_node_morph_ui.py).

남은 검증: 원본과 동일 mesh/seed/변위/각 옵션에서 전체 좌표와 거절 결과 비교; Windows drag interaction, 큰 모델 session preview/apply/cancel/Undo 지연·메모리.

Inventory: EDIT-012, EDIT-013.

### BG011 · 절점 merge·접합

Local 판정: `partial` · 원본 비교: `unverified_full_workflow`.

명시 source→keeper pair와 tolerance, part/contact 경계 승인 및 native reference 갱신을 지원한다.

- 근접점 전체 자동 welding, 일반 seam stitching, CAD/mesh 합치기 및 원제품 merge 정책은 없다.
- 폐쇄된 native profile 밖 연결 참조는 안전하게 거절하며 자동 보존하지 않는다.

Source: [src/caelab_prep/application/node_merges.py](../../src/caelab_prep/application/node_merges.py), [src/caelab_prep/application/mesh_edit_candidates.py](../../src/caelab_prep/application/mesh_edit_candidates.py).

Test 근거: [tests/test_node_merges_native.py](../../tests/test_node_merges_native.py), [tests/test_node_merge_orientation.py](../../tests/test_node_merge_orientation.py), [tests/test_node_coalescence_native.py](../../tests/test_node_coalescence_native.py).

남은 검증: near-duplicate/part-contact/source 경계의 원제품 keeper/ID/품질 정책 대조; 질량·하중·접촉 집합 변경을 실제 solver로 검증.

Inventory: EDIT-005, EDIT-006, EDIT-007, EDIT-008, EDIT-011.

### BG012 · 셸 반전·요소 삭제·PART 이동

Local 판정: `implemented_narrow` · 원본 비교: `unverified_full_workflow`.

닫힌 native 범위의 명시 shell winding 반전, 요소 삭제/orphan 처리, 요소 PART 소유 이동을 제공한다.

- 일반 mixed/high-order topology 편집 전체가 아니다.
- 원제품의 자동 repair·오류 highlighting·재료축/접촉 보존과의 비교가 없다.

Source: [src/caelab_prep/application/shell_normals.py](../../src/caelab_prep/application/shell_normals.py), [src/caelab_prep/application/element_deletion.py](../../src/caelab_prep/application/element_deletion.py), [src/caelab_prep/application/part_reassignment.py](../../src/caelab_prep/application/part_reassignment.py).

Test 근거: [tests/test_shell_normals.py](../../tests/test_shell_normals.py), [tests/test_element_deletion.py](../../tests/test_element_deletion.py), [tests/test_part_reassignment.py](../../tests/test_part_reassignment.py).

남은 검증: 요소 family별 connectivity·orientation·property·set 영향 동등성; 삭제 실패/취소/Undo/save/native export의 동일 작업 비교.

Inventory: INTERFACE-013, INTERFACE-021, TETRA-008, TETRA-012, EDIT-022, EDIT-023, EDIT-024, EDIT-025.

### BG013 · 분할·collapse·swap·local remesh/cleanup

Local 판정: `partial` · 원본 비교: `unverified_full_workflow`.

명시 SH3N 1~2개 shared edge에 midpoint 절점과 winding-preserving 자식 요소를 만드는 제한 split가 있다.

- 일반 edge collapse/swap, quad split/merge, topology repair, 표면 유지 local remesh, interactive cleanup은 확인되지 않는다.
- 순수 helper나 옵션명 존재를 사용자 실행 가능한 topology 편집으로 세지 않는다.

Source: [src/caelab_prep/application/edge_splits.py:13](../../src/caelab_prep/application/edge_splits.py), [src/caelab_prep/application/mesh_edit_candidates.py](../../src/caelab_prep/application/mesh_edit_candidates.py).

Test 근거: [tests/test_edge_split_and_mesh_edits_d23_d25.py](../../tests/test_edge_split_and_mesh_edits_d23_d25.py).

남은 검증: 원본 topology 편집 명령별 전후 graph/ID/경계·기하 오차/Undo 비교; 품질 악화 및 미지원 mixed/high-order 입력의 명시 거절.

Inventory: EDIT-001, EDIT-017, EDIT-018, EDIT-019, EDIT-020, EDIT-021.

### BG014 · 메시 품질 metric·threshold·검색

Local 판정: `partial` · 원본 비교: `unverified_full_workflow`.

tri/tet mean ratio, corner/Gmsh Jacobian, 일부 edge aspect/equiangular skew/min dihedral/measure 집계와 퇴화·반전 admission, 모핑 전용 quad warpage 제한이 있다.

- 원본의 모든 aspect/skew/warpage/Jacobian/time-step 등 지표·수식·임계값 대응이 없다.
- 현재 0.1·30° 등의 자체 문턱을 원제품/solver 적합성으로 간주할 수 없다.

Source: [src/caelab_prep/application/mesh_edit_candidates.py](../../src/caelab_prep/application/mesh_edit_candidates.py), [src/caelab_prep/application/mesh_candidates.py](../../src/caelab_prep/application/mesh_candidates.py), [src/caelab_prep/adapters/gmsh_quality.py](../../src/caelab_prep/adapters/gmsh_quality.py).

Test 근거: [tests/test_mesh_edit_candidates.py](../../tests/test_mesh_edit_candidates.py), [tests/test_morph_quad_quality.py](../../tests/test_morph_quad_quality.py), [tests/test_minimum_size_audit.py](../../tests/test_minimum_size_audit.py).

남은 검증: metric×요소형식별 손계산·원본 출력 수치 oracle; bad-element 선택/필터·허용치설정·결과색상·시간간격 추정 검증.

Inventory: QUALITY-001, QUALITY-002, QUALITY-003, QUALITY-004, QUALITY-005, QUALITY-006, QUALITY-007, QUALITY-008, QUALITY-009, QUALITY-010, QUALITY-011, QUALITY-012, QUALITY-013, QUALITY-014, QUALITY-015, QUALITY-016, QUALITY-017, QUALITY-018, QUALITY-019, QUALITY-020, QUALITY-021, QUALITY-022, QUALITY-023, QUALITY-024.

### BG015 · 연결성·중복·자기교차 검사

Local 판정: `partial` · 원본 비교: `unverified_full_workflow`.

제한 closed TRI admission에 edge incidence·방향·교차 검사를 수행하고 candidate 중복 connectivity를 거절한다.

- 전체 모델의 free-edge/nonmanifold/intersection/duplicate/isolated topology GUI 검사와 일괄 수정은 없다.
- 현재 검사 형상군과 resource/pair 예산 밖 입력을 처리하지 못한다.

Source: [src/caelab_prep/application/surface_tet.py](../../src/caelab_prep/application/surface_tet.py), [src/caelab_prep/application/mesh_edit_candidates.py](../../src/caelab_prep/application/mesh_edit_candidates.py).

Test 근거: [tests/test_surface_tet.py](../../tests/test_surface_tet.py), [tests/test_mesh_edit_candidates.py](../../tests/test_mesh_edit_candidates.py).

남은 검증: 결함별 위치/수량/오탐·누락률 정답 mesh corpus; 대규모 broad phase·근접 허용오차·mixed-family 진단 비교.

Inventory: TETRA-001, TETRA-002, TETRA-003, TETRA-004, TETRA-005, TETRA-006, TETRA-007, TETRA-009, TETRA-010, TETRA-011, TETRA-013, TETRA-014, TETRA-015, TETRA-016, TETRA-017, TETRA-018, TETRA-019, TETRA-020, TETRA-021, TETRA-022, TETRA-023, TETRA-024, TETRA-025.

### BG016 · CAD import·형상 inventory

Local 판정: `partial` · 원본 비교: `unverified_full_workflow`.

Gmsh/OCCT worker로 STEP/IGES/BREP/XAO를 검사하고 새 geometry UUID와 제한 named topology를 만든다.

- 외부 CAD 재import 간 topology identity 추적을 하지 않는다.
- 전체 CAD assembly 색상/계층/메타데이터·원제품 import 오류 회복 및 일반 CAD export round-trip은 미검증이다.

Source: [src/caelab_prep/adapters/gmsh_backend.py:32](../../src/caelab_prep/adapters/gmsh_backend.py), [src/caelab_prep/adapters/gmsh_backend.py:72](../../src/caelab_prep/adapters/gmsh_backend.py), [src/caelab_prep/application/geometry_inspection.py](../../src/caelab_prep/application/geometry_inspection.py).

Test 근거: [tests/test_gmsh_adapter.py](../../tests/test_gmsh_adapter.py), [tests/test_gmsh_topology.py](../../tests/test_gmsh_topology.py), [tests/test_geometry_inspection.py](../../tests/test_geometry_inspection.py).

남은 검증: 원본과 같은 여러 CAD vendor/version 파일의 체적·면·edge·단위·assembly 비교; small/sliver/periodic/trimmed surface 및 import 실패 분류.

Inventory: INTERFACE-005, INTERFACE-016, CAD-001, CAD-004, CAD-016.

### BG017 · CAD cleanup·defeature·hole/blend 인식

Local 판정: `partial` · 원본 비교: `unverified_full_workflow`.

일정한 원통 hole와 원통/원뿔 blend 후보를 읽기 전용으로 인식한다.

- read-only 후보 인식은 형상 억제/수리/수정이 아니다.
- washer 및 fillet suppression criteria는 실행 시 unsupported로 거절한다. 일반 trim/heal/sew/boolean 편집은 없다.

Source: [src/caelab_prep/application/geometry_features.py:72](../../src/caelab_prep/application/geometry_features.py), [src/caelab_prep/application/meshing_criteria.py:103](../../src/caelab_prep/application/meshing_criteria.py), [src/caelab_prep/adapters/gmsh_worker.py:972](../../src/caelab_prep/adapters/gmsh_worker.py).

Test 근거: [tests/test_geometry_features.py](../../tests/test_geometry_features.py), [tests/test_meshing_criteria.py](../../tests/test_meshing_criteria.py).

남은 검증: 형상군 holdout의 인식 precision/recall, 수정 후 BREP validity/volume/face coverage; 근접 feature/슬롯/비정렬/부분 원통·junction 오류 처리.

Inventory: INTERFACE-016, CAD-002, CAD-003, CAD-010, CAD-011, CAD-012, CAD-013, CAD-014, CAD-015, CAD-019, CAD-020, CANDIDATE-022, CANDIDATE-025.

### BG018 · 자동 중립면·rib/boss/junction

Local 판정: `absent` · 원본 비교: `unverified_full_workflow`.

중립면 제품 생성 command/kernel은 baseline에 없다. 초기 REA는 wrapper-only였으나 후속 Disrobe로 원본 정적 계약을 읽을 기반을 확보했다. 이것은 baseline 제품 구현이 아니다.

- 중립면 face pairing, rib/boss 교차 연결, gap 처리, 가변 두께와 결과 수정의 전체 흐름이 없다.
- 모듈 파일명과 OCCT boolean 기능만으로 구현 완료를 주장할 수 없다.

Source: [docs/research/beidprep-rea-20261130/FEATURE_MAP_ko.md](../../docs/research/beidprep-rea-20261130/FEATURE_MAP_ko.md), [src/caelab_prep/application/geometry_features.py](../../src/caelab_prep/application/geometry_features.py).

Test 근거: .

남은 검증: 원제품 동일 CAD 출력의 coverage·두께오차·junction 연결·누락면 oracle; 일정/가변두께, rib/boss/fillet/cavity holdout와 실패영역 명시.

Inventory: CAD-005, CAD-006, CAD-007, CAD-009, CANDIDATE-021, CANDIDATE-025.

### BG019 · 두께 추출·분포·surface offset

Local 판정: `absent` · 원본 비교: `unverified_full_workflow`.

상수 shell property 두께 입력은 있지만 CAD에서 두께장을 계산하거나 중립면에 매핑하는 기능은 없다.

- 양면 correspondence·두께 측정/보간·offset surface·국부 최소 두께/분포 저장이 없다.

Source: [src/caelab_prep/radioss/modeling.py:70](../../src/caelab_prep/radioss/modeling.py), [src/caelab_prep/application/geometry_features.py](../../src/caelab_prep/application/geometry_features.py).

Test 근거: .

남은 검증: 원본 두께 결과와 analytic/CT/CAD ground truth의 위치별 오차; open/corner/rib junction 실패 영역, 보간 및 solver property 보존.

Inventory: CAD-008.

### BG020 · 일반 표면 Tri/Quad 메셔

Local 판정: `partial` · 원본 비교: `unverified_full_workflow`.

Gmsh tri3 후보와 별도 명시 planar structured quad recipe를 제공한다.

- 곡면 arbitrary quad-dominant/all-quad, seam/feature-preserving retopology와 원제품 독자 quad 알고리즘이 없다.
- 공개 Netgen patch SDK 실험의 생성 성공은 baseline Prep 제품 adapter 연결을 뜻하지 않는다.

Source: [src/caelab_prep/application/mesh_candidates.py](../../src/caelab_prep/application/mesh_candidates.py), [src/caelab_prep/application/structured_mesh.py](../../src/caelab_prep/application/structured_mesh.py), [docs/research/beidprep-rea-20261130/netgen-lab/comparison.json](../../docs/research/beidprep-rea-20261130/netgen-lab/comparison.json).

Test 근거: [tests/test_mesh_candidates.py](../../tests/test_mesh_candidates.py), [tests/test_structured_mesh.py](../../tests/test_structured_mesh.py).

남은 검증: 원본 동일 CAD/size/seed의 coverage·quad 비율·seam 공유·품질·시간·RSS 비교; trimmed/periodic/sliver/holes/접합면 holdout 및 실패 face 누락0.

Inventory: SURFACE-001, SURFACE-003, SURFACE-004, SURFACE-005, SURFACE-010, SURFACE-011, SURFACE-015, SURFACE-016, CANDIDATE-015, CANDIDATE-017, CANDIDATE-020.

### BG021 · Mapped/sweep/회전·multi-block 메시

Local 판정: `partial` · 원본 비교: `unverified_full_workflow`.

명시 planar quad/sweep hex recipe와 준비된 curved mapped blocks, 일부 revolved partition을 지원한다.

- 일반 complex solid 자동 block decomposition 또는 모든 topology의 hex mesh가 아니다.
- recipe 준비 필요성과 자동 분할 지원 형상군 밖 실패를 유지한다.

Source: [src/caelab_prep/application/structured_mesh.py](../../src/caelab_prep/application/structured_mesh.py), [src/caelab_prep/application/structured_geometry.py](../../src/caelab_prep/application/structured_geometry.py), [src/caelab_prep/adapters/gmsh_sweep.py](../../src/caelab_prep/adapters/gmsh_sweep.py), [src/caelab_prep/adapters/axisymmetric_blocks.py](../../src/caelab_prep/adapters/axisymmetric_blocks.py).

Test 근거: [tests/test_structured_multipatch_hex.py](../../tests/test_structured_multipatch_hex.py), [tests/test_cad_sweep_controls.py](../../tests/test_cad_sweep_controls.py), [tests/test_mesher_complex_3d_benchmarks.py](../../tests/test_mesher_complex_3d_benchmarks.py).

남은 검증: 원제품 동일 prepared/auto CAD의 cell topology·coverage·edge seed·volume 비교; twisted/tapered/revolved multi-block holdout, interface conformality·정상/실패 성능.

Inventory: SURFACE-006, SURFACE-007, SURFACE-008, SURFACE-009, CANDIDATE-018.

### BG022 · 메시 크기·곡률·성장률·criteria

Local 판정: `partial` · 원본 비교: `unverified_full_workflow`.

target/minimum size, 제한 curvature/gradient, mapped edge seed, minimum-edge output audit가 있다.

- SDK size clamp는 모든 실제 element edge가 요청 이상이라는 보장이 아니다.
- washer controls와 fillet suppression은 schema에는 저장되지만 실행 미지원이다. 원본 criteria 전체와 대응하지 않는다.

Source: [src/caelab_prep/application/meshing_criteria.py](../../src/caelab_prep/application/meshing_criteria.py), [src/caelab_prep/application/minimum_size_audit.py](../../src/caelab_prep/application/minimum_size_audit.py), [src/caelab_prep/adapters/cad_mesh_controls.py](../../src/caelab_prep/adapters/cad_mesh_controls.py).

Test 근거: [tests/test_meshing_criteria.py](../../tests/test_meshing_criteria.py), [tests/test_minimum_size_audit.py](../../tests/test_minimum_size_audit.py), [tests/test_gmsh_criteria.py](../../tests/test_gmsh_criteria.py).

남은 검증: 설정별 출력 edge/곡률 해상도/성장률 실제 분포 oracle; 경계/접합부 예외·불가능 criteria의 명시 실패와 원제품 비교.

Inventory: SURFACE-002, SURFACE-006, SURFACE-007, SURFACE-008, SURFACE-009.

### BG023 · Tetra fill·Tet10·표면 수리

Local 판정: `partial` · 원본 비교: `unverified_full_workflow`.

CAD tet4/일부 Tet10 및 closed-TRI에서 boundary-fixed smoothing과 Gmsh volume 생성 경로가 있다.

- 원본 fastfill 수치 leaf의 제한 CPU emulation oracle와 후속 Python 복원물은 확보됐지만 baseline fastfill 전체 알고리즘/자동 repair 제품 경로와의 동등성은 없다.
- 닫힌 표면의 제한 admission·solver-profile·예산이 있으며 임의 부정합 shell을 자동 복구하지 않는다.

Source: [src/caelab_prep/application/surface_tet.py](../../src/caelab_prep/application/surface_tet.py), [src/caelab_prep/adapters/gmsh_backend.py:285](../../src/caelab_prep/adapters/gmsh_backend.py), [src/caelab_prep/application/tet10_geometry.py](../../src/caelab_prep/application/tet10_geometry.py).

Test 근거: [tests/test_surface_tet.py](../../tests/test_surface_tet.py), [tests/test_surface_tet_backend.py](../../tests/test_surface_tet_backend.py), [tests/test_prepared_tet10.py](../../tests/test_prepared_tet10.py).

남은 검증: cavity/multiregion/open/intersecting/sliver 입력의 topology·volume·failure oracle; Tet10 곡면 중점·Jacobian·solver ordering과 시간/RSS/성공률.

Inventory: TETRA-001, TETRA-002, TETRA-003, TETRA-004, TETRA-005, TETRA-006, TETRA-007, TETRA-008, TETRA-009, TETRA-010, TETRA-011, TETRA-012, TETRA-013, TETRA-014, TETRA-015, TETRA-016, TETRA-017, TETRA-018, TETRA-019, TETRA-020, TETRA-021, TETRA-022, TETRA-023, TETRA-024, TETRA-025, CANDIDATE-016, CANDIDATE-020.

### BG024 · Hybrid hex-core·고차요소·native 수용

Local 판정: `partial` · 원본 비교: `unverified_full_workflow`.

제한 hex-core와 Pyramid/Tet 전이 및 neutral 후보/표시를 제공한다. solver별 explicit family gate가 있다.

- 생성·표시 가능한 모든 family를 OpenRadioss 문서에 채택/출력할 수 있는 것은 아니다.
- 일반 hex20/wedge/pyramid 전체 solver mapping과 완성 사용자 end-to-end가 없다.

Source: [src/caelab_prep/application/hybrid_hex_core.py](../../src/caelab_prep/application/hybrid_hex_core.py), [src/caelab_prep/application/mesher_solver_gate.py:15](../../src/caelab_prep/application/mesher_solver_gate.py), [src/caelab_prep/ui/mesh_workflow.py](../../src/caelab_prep/ui/mesh_workflow.py).

Test 근거: [tests/test_hybrid_hex_core.py](../../tests/test_hybrid_hex_core.py), [tests/test_mesher_complex_3d_benchmarks.py](../../tests/test_mesher_complex_3d_benchmarks.py), [tests/test_prep_hybrid_slice_gui.py](../../tests/test_prep_hybrid_slice_gui.py).

남은 검증: 각 solver/version/family의 geometry-order-property-load-result mapping; generated count가 아닌 실제 solver 입력·질량/에너지·변형 응답 비교.

Inventory: CANDIDATE-017, CANDIDATE-018, CANDIDATE-019, CANDIDATE-020.

### BG025 · 재메시·CAD/mesh 교체·조건 유지

Local 판정: `partial` · 원본 비교: `unverified_full_workflow`.

검토 candidate를 별도 준비하고 채택/교체 한 Undo 및 stale target 명시 재연결을 지원한다.

- 일반 CAD topology correspondence와 자동 조건 복원은 없다.
- 원제품 remesh 후 load/contact/constraint/field mapping accuracy와 failure policy가 미검증이다.

Source: [src/caelab_prep/application/mesh_relations.py](../../src/caelab_prep/application/mesh_relations.py), [src/caelab_prep/application/reconnection_review.py](../../src/caelab_prep/application/reconnection_review.py), [src/caelab_prep/application/recipe_archives.py](../../src/caelab_prep/application/recipe_archives.py).

Test 근거: [tests/test_cad_mesh_replacement.py](../../tests/test_cad_mesh_replacement.py), [tests/test_prepared_replacement.py](../../tests/test_prepared_replacement.py), [tests/test_recipe_archives.py](../../tests/test_recipe_archives.py).

남은 검증: 원본 같은 remesh에서 all-set/condition/curve/frame 대응 및 보존량 비교; topology 변경·split/merge·빈 target·unmapped region·취소/Undo/save.

Inventory: SURFACE-012, SURFACE-013, SURFACE-014.

### BG026 · 와셔·구멍 주변 mesh 단일/배치

Local 판정: `absent` · 원본 비교: `unverified_full_workflow`.

washer 옵션 storage와 미지원 거절만 있다. 원통 hole read-only 인식은 washer 생성이 아니다.

- 단일/배치 washer ring 폭·층·분할·hole 분류와 주변 접합을 생성하는 제품 command가 없다.

Source: [src/caelab_prep/application/meshing_criteria.py:113](../../src/caelab_prep/application/meshing_criteria.py), [src/caelab_prep/application/geometry_features.py:77](../../src/caelab_prep/application/geometry_features.py).

Test 근거: [tests/test_meshing_criteria.py](../../tests/test_meshing_criteria.py).

남은 검증: 원형/slot/chamfer/근접 hole/경계 hole의 전체 ring·transition·quality oracle; batch 성공/실패 분리, 부분 누락0, ID/Undo/save/시간 비교.

Inventory: CAD-017, CAD-018, CANDIDATE-026.

### BG027 · 볼트·리벳·rigid/connector/joint

Local 판정: `absent` · 원본 비교: `unverified_full_workflow`.

baseline 제품에서 자동 pairing 및 rigid/connector 생성 command는 확인되지 않는다.

- 관련 원제품 module 이름은 기능/물리 의미 oracle를 제공하지 않는다.
- 단순 mesh fixture가 bolted assembly인 사실은 bolt connector 모델링 기능이 아니다.

Source: [src/caelab_prep/radioss/modeling.py](../../src/caelab_prep/radioss/modeling.py), [src/caelab_prep/application/rad_provider.py](../../src/caelab_prep/application/rad_provider.py), [tests/test_mesher_complex_3d_benchmarks.py](../../tests/test_mesher_complex_3d_benchmarks.py).

Test 근거: .

남은 검증: 원제품 connector별 native card/DOF/파트 pairing·두께/강성/질량 의미; 잘못된 부품 연결·중복·극한/단일 connector 물리 test.

Inventory: CONNECTORS-001, CONNECTORS-002, CONNECTORS-004, CONNECTORS-005, CONNECTORS-006, CONNECTORS-007, CONNECTORS-008, CONNECTORS-009, CONNECTORS-010, AUTOMATION-018, CANDIDATE-026.

### BG028 · 하중·구속·접촉·초기조건

Local 판정: `partial` · 원본 비교: `unverified_full_workflow`.

BCS, CLOAD, INIVEL/TRA, 제한 non-curved TYPE7 및 고정 frame·curve를 생성/검토한다.

- 일반 pressure/thermal/센서/추가 contact family/rigid/joint 등 전체 조건 catalog와 옵션은 없다.
- 진단의 unevaluated curve multiplier는 시각별 force/moment 또는 작용점 모멘트 계산이 아니다.

Source: [src/caelab_prep/application/session.py:1208](../../src/caelab_prep/application/session.py), [src/caelab_prep/application/node_moves.py:189](../../src/caelab_prep/application/node_moves.py), [src/caelab_prep/radioss/assembly.py:158](../../src/caelab_prep/radioss/assembly.py).

Test 근거: [tests/test_condition_workflow.py](../../tests/test_condition_workflow.py), [tests/test_mixed_relations.py](../../tests/test_mixed_relations.py), [tests/test_node_moves.py](../../tests/test_node_moves.py).

남은 검증: 원본 condition family/version별 target/DOF/frame/curve default 비교; 실제 solver 하중·접촉 힘·운동량/에너지 및 mesh 변경후 보존.

Inventory: CANDIDATE-027.

### BG029 · 해석 케이스·solver 실행/모니터

Local 판정: `partial` · 원본 비교: `unverified_full_workflow`.

영속 해석 케이스와 제한 Starter/Engine 파일 export가 있다. solver 물리 tests는 외부 실행파일 opt-in이다.

- baseline 제품 안의 범용 solver job launcher/monitor/restart/result pipeline은 확인되지 않는다. 기존 Workbench 역할과 외부 tests를 독립 replica 기능으로 세지 않는다.
- solver binary 미설치 및 version별 실제 실행 미확인을 분리해야 한다.

Source: [src/caelab_prep/application/analysis_cases.py](../../src/caelab_prep/application/analysis_cases.py), [src/caelab_prep/radioss/modeling.py:203](../../src/caelab_prep/radioss/modeling.py), [src/caelab_prep/cli.py](../../src/caelab_prep/cli.py).

Test 근거: [tests/test_analysis_cases.py](../../tests/test_analysis_cases.py), [tests/test_analysis_cases_solver.py](../../tests/test_analysis_cases_solver.py), [tests/test_solver_generation.py](../../tests/test_solver_generation.py).

남은 검증: 원제품 동일 case 실행·중지·실패·재시작·stdout/error/잔여process oracle; version별 native deck reader 및 동일 응답·시간/메모리 비교.

Inventory: PLATFORM-002, PLATFORM-005, FILES-013, RUN-001, RUN-002, RUN-003, RUN-004, RUN-005, RUN-006, RUN-007, RUN-008, RUN-009, RUN-010, RUN-011, RUN-012, AUTOMATION-020, AUTOMATION-021.

### BG030 · 결과 contour·animation·field probe

Local 판정: `absent` · 원본 비교: `unverified_full_workflow`.

mesh 색상과 section slice가 있지만 시간별 solver 결과 reader/contour/변형 animation controller는 없다.

- element-family 색상을 물리 field contour로 세지 않는다.
- 원제품 results 패키지의 44개 pyc 존재는 기능 복제를 뜻하지 않는다.

Source: [src/caelab_prep/ui/viewport.py](../../src/caelab_prep/ui/viewport.py), [docs/research/beidprep-rea-20261130/FEATURE_MAP_ko.md](../../docs/research/beidprep-rea-20261130/FEATURE_MAP_ko.md).

Test 근거: .

남은 검증: 결과 format/변수/위치/시간/좌표계별 원제품 값 비교; nodal/elemental interpolation·peak·deformation scale·animation frame fidelity·large time series.

Inventory: RESULTS-001, RESULTS-002, RESULTS-003, RESULTS-004, RESULTS-005, RESULTS-006, RESULTS-007, RESULTS-008, RESULTS-009, RESULTS-010, RESULTS-011, RESULTS-012, RESULTS-013, RESULTS-014, RESULTS-015, RESULTS-016, RESULTS-017, RESULTS-018, RESULTS-019, RESULTS-020, RESULTS-021, RESULTS-022, AUTOMATION-022, AUTOMATION-023, CANDIDATE-006, CANDIDATE-007, CANDIDATE-008, CANDIDATE-009, CANDIDATE-023, CANDIDATE-024.

### BG031 · 시간이력·곡선 수학·보고서

Local 판정: `partial` · 원본 비교: `unverified_full_workflow`.

입력 FUNCT/neutral CSV 곡선 표 편집 및 plot은 있다. solver time-history postprocessing은 없다.

- 필터/FFT/적분/미분/여러결과 비교/시간축 정렬/원제품 report 생성은 구현되지 않았다.
- 입력 curve editor와 결과 th_tool은 다른 기능이다.

Source: [src/caelab_prep/application/curve_csv.py](../../src/caelab_prep/application/curve_csv.py), [src/caelab_prep/ui/widgets/curve.py](../../src/caelab_prep/ui/widgets/curve.py), [src/caelab_prep/application/neutral.py](../../src/caelab_prep/application/neutral.py).

Test 근거: [tests/test_curve_csv.py](../../tests/test_curve_csv.py), [tests/test_curve_workflow.py](../../tests/test_curve_workflow.py).

남은 검증: analytic signal 및 원본 결과의 필터·미분·적분·FFT tolerance; resampling/units/NaN·시간축/peak/보고서 export fidelity.

Inventory: CARDS-012, CARDS-013, CARDS-014, CARDS-015, HISTORY-001, HISTORY-002, HISTORY-003, HISTORY-004, HISTORY-005, HISTORY-006, HISTORY-007, HISTORY-008, HISTORY-009, HISTORY-010, HISTORY-011, HISTORY-012, HISTORY-013, HISTORY-014, HISTORY-015, HISTORY-016, HISTORY-017, HISTORY-018, HISTORY-019, HISTORY-020, HISTORY-021, AUTOMATION-024, AUTOMATION-025, CANDIDATE-010, CANDIDATE-014, CANDIDATE-023.

### BG032 · SPH 생성·설정·검증

Local 판정: `absent` · 원본 비교: `unverified_full_workflow`.

SPH product kernel/card/GUI 경로는 확인되지 않는다.

- 입자 생성/배치·boundary·mass/spacing·재료·solver workflow가 없다.

Source: [src/caelab_prep/radioss/modeling.py](../../src/caelab_prep/radioss/modeling.py), [src/caelab_prep/application/rad_provider.py](../../src/caelab_prep/application/rad_provider.py), [docs/research/beidprep-rea-20261130/FEATURE_MAP_ko.md](../../docs/research/beidprep-rea-20261130/FEATURE_MAP_ko.md).

Test 근거: .

남은 검증: 원본 입자 수/분포/질량/경계입자/solver cards와 analytic 비교; 충격/유동 응답 및 대규모 particle 시간/RSS.

Inventory: SPH-001, SPH-002, SPH-003, SPH-004, SPH-005, SPH-006, SPH-007, SPH-008, SPH-009, SPH-010, SPH-011, SPH-012, SPH-013, SPH-014, CANDIDATE-027.

### BG033 · Fibre orientation·Moldflow mapping·재료 보정/export

Local 판정: `absent` · 원본 비교: `unverified_full_workflow`.

fibre/moldflow/tensor material mapping 제품 모듈은 baseline에 없다.

- 텐서장 import/회전/보간·mesh mapping·orientation별 constitutive calibration·solver export가 없다.
- 일반 등방 LAW1 생성이나 source file inventory는 대체 구현이 아니다.

Source: [src/caelab_prep/radioss/modeling.py](../../src/caelab_prep/radioss/modeling.py), [docs/research/beidprep-rea-20261130/FEATURE_MAP_ko.md](../../docs/research/beidprep-rea-20261130/FEATURE_MAP_ko.md).

Test 근거: .

남은 검증: 원본 tensor eigenvalues/trace/orientation 및 위치별 mapping 오차; 방향별 실험곡선 보정·단위·전 solver field/solver 응답 검증.

Inventory: FIBRE-001, FIBRE-002, FIBRE-003, FIBRE-004, FIBRE-005, FIBRE-006, FIBRE-007, FIBRE-008, FIBRE-009, FIBRE-010, FIBRE-011, FIBRE-012, FIBRE-013, FIBRE-014, FIBRE-015, FIBRE-016, FIBRE-017, FIBRE-018, FIBRE-019, CANDIDATE-001, CANDIDATE-002, CANDIDATE-003, CANDIDATE-004, CANDIDATE-005.

### BG034 · API·CLI·live MCP·AI bridge

Local 판정: `partial` · 원본 비교: `unverified_full_workflow`.

같은 문서 owner에 연결하는 CLI/live IPC와 선택적 MCP의 제한 명령이 있다.

- 원제품 전체 기능을 호출하는 script API/agent bridge 및 전체 GUI 명령 parity는 없다.
- MCP는 scalar/selection/Undo/save/mesh job 등 제한 wrapper이며 모든 새 mesh edit를 노출하지 않는다.

Source: [src/caelab_prep/cli.py](../../src/caelab_prep/cli.py), [src/caelab_prep/application/live_transport.py](../../src/caelab_prep/application/live_transport.py), [src/caelab_prep/application/mcp_server.py](../../src/caelab_prep/application/mcp_server.py).

Test 근거: [tests/test_live_transport.py](../../tests/test_live_transport.py), [tests/test_mcp_client.py](../../tests/test_mcp_client.py), [tests/test_live_gui.py](../../tests/test_live_gui.py).

남은 검증: 원제품 API catalog 대비 command/argument/error/atomicity coverage; 동일 GUI/API 작업의 결과·Undo·cancel·stale/replay/reconnect·version 호환.

Inventory: AUTOMATION-001, AUTOMATION-002, AUTOMATION-003, AUTOMATION-004, AUTOMATION-005, AUTOMATION-006, AUTOMATION-007, AUTOMATION-008, AUTOMATION-009, AUTOMATION-010, AUTOMATION-011, AUTOMATION-012, AUTOMATION-013, AUTOMATION-014, AUTOMATION-015, AUTOMATION-016, AUTOMATION-017, AUTOMATION-018, AUTOMATION-019, AUTOMATION-020, AUTOMATION-021, AUTOMATION-022, AUTOMATION-023, AUTOMATION-024, AUTOMATION-025, AUTOMATION-026, CANDIDATE-014, CANDIDATE-025, CANDIDATE-026, CANDIDATE-027.

### BG035 · Undo·Redo·취소·저장복구

Local 판정: `implemented_narrow` · 원본 비교: `unverified_full_workflow`.

구현된 명령은 document revision/token과 command dispatcher·atomic storage를 사용한다.

- 존재하지 않는 원제품 명령의 Undo 동등성은 적용되지 않는다.
- 대규모 연속 작업의 Undo depth/RSS/crash recovery, 모든 dialog 취소 의미와 원본 project 호환은 미검증이다.

Source: [src/caelab_prep/cae_core/document.py](../../src/caelab_prep/cae_core/document.py), [src/caelab_prep/application/storage.py](../../src/caelab_prep/application/storage.py), [src/caelab_prep/application/session.py](../../src/caelab_prep/application/session.py).

Test 근거: [tests/test_project_roundtrip.py](../../tests/test_project_roundtrip.py), [tests/test_multiresource_commands.py](../../tests/test_multiresource_commands.py), [tests/test_node_morph.py](../../tests/test_node_morph.py).

남은 검증: command별 publish1/rollback/UndoRedo/save-reopen 모델 hash와 원제품 oracle; fault injection·disk-full·중단·장시간 세션·대규모 undo memory.

Inventory: PLATFORM-006, FILES-001, FILES-019, INTERFACE-002, INTERFACE-021, SURFACE-010, SURFACE-011.

### BG036 · Windows 설치·실제 GUI·플랫폼

Local 판정: `partial` · 원본 비교: `unverified_full_workflow`.

개발 설치 launcher/packaging 보호 검사와 Qt UI source가 있다.

- 이번 baseline 검사는 Linux offscreen이며 현재 Windows EXE 설치·GPU·OS drag·IME/DPI 검증이 아니다.
- 기존 다른 기능의 Windows 기록을 replica 전체 platform 합격으로 전용할 수 없다.

Source: [CAELab_Prep_Install_And_Run.bat](../../CAELab_Prep_Install_And_Run.bat), [tests/test_portable_packaging.py](../../tests/test_portable_packaging.py), [docs/native-windows-validation.md](../../docs/native-windows-validation.md).

Test 근거: [tests/test_portable_packaging.py](../../tests/test_portable_packaging.py), [tests/test_node_morph_ui.py](../../tests/test_node_morph_ui.py).

남은 검증: 원본 지원 OS/설치 방식/동일 장비의 fresh-install·launch·주요작업·uninstall; DPI/IME/경로·GPU/driver·권한·native dependency 누락 matrix.

Inventory: PLATFORM-001, PLATFORM-002, PLATFORM-003, PLATFORM-004, PLATFORM-005, PLATFORM-006, PLATFORM-007, PLATFORM-008, PLATFORM-009, PLATFORM-010, PLATFORM-012, PLATFORM-013.

### BG037 · 대규모·반응시간·메모리·성능 상한

Local 판정: `partial` · 원본 비교: `unverified_full_workflow`.

보관문서에 100만 요소 표시갱신 실측이 있고 이번 감사에서 순수 morph kernel 25만 quad까지 단발 계측했다.

- 원제품과 동일 입력·설정·장비·스레드·출력품질을 고정한 비교가 없다.
- 단일 operation sample은 최악지연/성능상한·p95/p99·장기 RSS·최대수용규모를 입증하지 않는다. 모핑 full session과 생성/후처리 성능이 없다.

Source: [src/caelab_prep/cae_core/morph.py](../../src/caelab_prep/cae_core/morph.py), [CURRENT_STATE.md:269](../../CURRENT_STATE.md), [src/caelab_prep/application/structured_geometry.py:13](../../src/caelab_prep/application/structured_geometry.py), [src/caelab_prep/application/surface_tet.py:16](../../src/caelab_prep/application/surface_tet.py).

Test 근거: [tests/test_viewport_scaling.py](../../tests/test_viewport_scaling.py), [tests/test_node_morph.py](../../tests/test_node_morph.py).

남은 검증: 1e3~1e6+ 규모별 import/viewport/select/edit/morph/remesh/save/reopen/results end-to-end benchmark; cold/warm 반복 p50/p95/p99/max·peak/steady RSS·취소지연·실패율·동일품질 원본 비교.

Inventory: FILES-005, CANDIDATE-028.

### BG038 · 전 기능 원본 비교 oracle·회귀 corpus

Local 판정: `unverified` · 원본 비교: `unverified_full_workflow`.

공식 문서·설치파일 hash, 후속 Disrobe 654개 payload/16,265 code object와 제한 morph/PE-leaf 수학 oracle가 있다. 정상 원본 GUI 전체 workflow/성능 oracle는 아직 없다.

- 제한 수학 oracle 확보와 전체 제품 동등성은 구분한다. baseline morph는 4개 직접 비교에서 이미 다르며 나머지 전체 workflow는 미검증이다.
- 원제품 전체 scope inventory도 기능/옵션/format/version 수준으로 계속 정밀화해야 하며 미확정 항목은 삭제하지 않는다.

Source: [docs/research/beidprep-rea-20261130/findings.json](../../docs/research/beidprep-rea-20261130/findings.json), [docs/research/beidprep-rea-20261130/FEATURE_MAP_ko.md](../../docs/research/beidprep-rea-20261130/FEATURE_MAP_ko.md).

Test 근거: .

남은 검증: 각 inventory 항목에 재생 가능한 원본 입력·버전·설정·출력·화면·timing/환경 hash; 독립 holdout corpus, 품질/정확도/실패/성능 합격기준을 구현 전 고정.

Inventory: CANDIDATE-001, CANDIDATE-002, CANDIDATE-003, CANDIDATE-004, CANDIDATE-005, CANDIDATE-006, CANDIDATE-007, CANDIDATE-008, CANDIDATE-009, CANDIDATE-010, CANDIDATE-011, CANDIDATE-012, CANDIDATE-013, CANDIDATE-014, CANDIDATE-015, CANDIDATE-016.

## 원본 347개 요구 항목의 전체 연결표

공통으로 전체 workflow 동등성은 미검증이다. EDIT-012/013은 위 제한 수학 비교에서 baseline 차이가 확인됐다. 원본 자체의 비활성/제한 기능 및 edition 정보는 원본 inventory를 그대로 보존한다.

### platform

| 원본 ID | 기능 | Local 판정 | 기능군 |
| --- | --- | --- | --- |
| PLATFORM-001 | Windows 설치·업데이트·제거 | partial_counterpart | BG036 |
| PLATFORM-002 | Solver 다운로드·기존 경로 지정 | no_product_counterpart | BG029, BG036 |
| PLATFORM-003 | Tutorial 다운로드·열기 | no_product_counterpart | BG036 |
| PLATFORM-004 | 최초 시작 동의·버전 변경 | independent_policy_required | BG036 |
| PLATFORM-005 | Solver 경로 검증·변경 | no_product_counterpart | BG029, BG036 |
| PLATFORM-006 | 사용자 설정 보존 | partial_counterpart | BG035, BG036 |
| PLATFORM-007 | 원본 edition UI 범위 | independent_policy_required | BG036 |
| PLATFORM-008 | 원본 beta·license·status 흐름 기록 | independent_policy_required | BG036 |
| PLATFORM-009 | About·third-party notices | partial_counterpart | BG036 |
| PLATFORM-010 | Manual·F1·없음 안내 | not_individually_verified | BG036 |
| PLATFORM-011 | Card support 목록 | partial_counterpart | BG003 |
| PLATFORM-012 | Known issues 목록 | no_product_counterpart | BG036 |
| PLATFORM-013 | 문제 보고 초안 | no_product_counterpart | BG036 |
| PLATFORM-014 | 모델 통계 | partial_counterpart | BG008 |
| PLATFORM-015 | 두 점 거리 측정 | no_product_counterpart | BG008 |
| PLATFORM-016 | 단축키 일관성 | partial_counterpart | BG008 |

### files

| 원본 ID | 기능 | Local 판정 | 기능군 |
| --- | --- | --- | --- |
| FILES-001 | 새 프로젝트·unsaved guard | limited_counterpart | BG035 |
| FILES-002 | RAD Starter·Engine 동시 import | partial_counterpart | BG001, BG002 |
| FILES-003 | Include 재귀·순서·누락 보고 | limited_counterpart | BG001, BG002 |
| FILES-004 | Solver initial-state 읽기전용 | no_product_counterpart | BG002 |
| FILES-005 | 대형 import 진행·오류 | partial_counterpart | BG037, BG001 |
| FILES-006 | Deck /BEGIN 버전 유지 | limited_counterpart | BG001, BG002 |
| FILES-007 | Append 자동 ID offset | partial_counterpart | BG006 |
| FILES-008 | Append 수동 offset | partial_counterpart | BG006 |
| FILES-009 | LS-DYNA 변환·import | no_product_counterpart | BG002 |
| FILES-010 | LS-DYNA 변환 후 단위 gate | no_product_counterpart | BG002 |
| FILES-011 | .beid save·Save As·open | no_product_counterpart | BG002 |
| FILES-012 | Open 파일형식 dispatch | partial_counterpart | BG001, BG002 |
| FILES-013 | Starter·Engine export 분리 | partial_counterpart | BG029 |
| FILES-014 | 미편집 파일 byte 보존 | limited_counterpart | BG001, BG002 |
| FILES-015 | 편집 include 위치 보존 | limited_counterpart | BG001, BG002 |
| FILES-016 | Export 참조 진단 | partial_counterpart | BG006 |
| FILES-017 | Export 미검증 text edit 보고 | partial_counterpart | BG003 |
| FILES-018 | 불완전 모델 quick fix | partial_counterpart | BG003 |
| FILES-019 | Export 원자성·실패 보존 | limited_counterpart | BG035 |

### interface

| 원본 ID | 기능 | Local 판정 | 기능군 |
| --- | --- | --- | --- |
| INTERFACE-001 | 리본·메뉴·상태바 구성 | partial_counterpart | BG008 |
| INTERFACE-002 | Undo·Redo·history clear | partial_counterpart | BG035 |
| INTERFACE-003 | 카메라 마우스·view cube | not_individually_verified | BG008 |
| INTERFACE-004 | 정방향·반전·Fit | partial_counterpart | BG008 |
| INTERFACE-005 | CAD 표시·topology edge 색 | partial_counterpart | BG008, BG016 |
| INTERFACE-006 | Mesh 표시·free edge·points | partial_counterpart | BG008 |
| INTERFACE-007 | Orthographic·Perspective | not_individually_verified | BG008 |
| INTERFACE-008 | 선택 entity 타입 | partial_counterpart | BG008 |
| INTERFACE-009 | 영역 선택·smooth face·part | not_individually_verified | BG008 |
| INTERFACE-010 | 선택 grow | no_product_counterpart | BG008 |
| INTERFACE-011 | 선택 filter | partial_counterpart | BG008 |
| INTERFACE-012 | Viewport hide·isolate·show all | limited_counterpart | BG008 |
| INTERFACE-013 | Move Elements to Part | limited_counterpart | BG012 |
| INTERFACE-014 | Translate·Rotate ghost preview | no_product_counterpart | BG009 |
| INTERFACE-015 | 선택 clipboard | not_individually_verified | BG008 |
| INTERFACE-016 | CAD context 메뉴 | partial_counterpart | BG016, BG017 |
| INTERFACE-017 | Background·theme·lighting | partial_counterpart | BG008 |
| INTERFACE-018 | Viewport·window screenshot | not_individually_verified | BG008 |
| INTERFACE-019 | Floating panel pin·float·minimize | not_individually_verified | BG008 |
| INTERFACE-020 | Notes·message suppression | no_product_counterpart | BG008 |
| INTERFACE-021 | Delete impact confirmation | partial_counterpart | BG012, BG035 |
| INTERFACE-022 | Model tree search·selection sync | partial_counterpart | BG008 |
| INTERFACE-023 | Tree visibility·styles·color | partial_counterpart | BG008 |
| INTERFACE-024 | Active part·component·connector tree | partial_counterpart | BG008 |
| INTERFACE-025 | Mesh Controls tree | not_individually_verified | BG008 |

### cards

| 원본 ID | 기능 | Local 판정 | 기능군 |
| --- | --- | --- | --- |
| CARDS-001 | 카드 신규 생성·version gate | partial_counterpart | BG003 |
| CARDS-002 | 검증된 form·원문 text 전환 | partial_counterpart | BG003 |
| CARDS-003 | Keyword line·scalar field 편집 | partial_counterpart | BG003 |
| CARDS-004 | Enum·blank default 구분 | partial_counterpart | BG003 |
| CARDS-005 | 동적 field·tooltip | partial_counterpart | BG003 |
| CARDS-006 | 참조 type filter·inline 열람 | partial_counterpart | BG003 |
| CARDS-007 | 반복 line 추가·삭제 | partial_counterpart | BG003 |
| CARDS-008 | 대형 data table·View All | partial_counterpart | BG003 |
| CARDS-009 | MAT/PROP type 변경 | no_product_counterpart | BG004, BG005 |
| CARDS-010 | Material failure/EOS 부착 | no_product_counterpart | BG004, BG005 |
| CARDS-011 | Item↔PART 전환 | partial_counterpart | BG003 |
| CARDS-012 | Function XY table·paste | partial_counterpart | BG031 |
| CARDS-013 | Function Excel import | no_product_counterpart | BG031 |
| CARDS-014 | Function plot·point drag | partial_counterpart | BG031 |
| CARDS-015 | 이미지 plot digitizer | no_product_counterpart | BG031 |
| CARDS-016 | 지원 카드/필드 전수 acceptance 확장 | original_contract_unresolved | BG003 |
| CARDS-017 | 공개 미지원 material law text 보존 | partial_counterpart | BG003 |

### groups

| 원본 ID | 기능 | Local 판정 | 기능군 |
| --- | --- | --- | --- |
| GROUPS-001 | GRNOD/NODE 명시목록 | limited_counterpart | BG007 |
| GROUPS-002 | GRNOD/PART 부분별 노드 | no_product_counterpart | BG007 |
| GROUPS-003 | GRSHEL/SHEL shell목록 | limited_counterpart | BG007 |
| GROUPS-004 | SURF/PART 부분별 surface | limited_counterpart | BG007 |
| GROUPS-005 | SURF/SEG 선택 faces | no_product_counterpart | BG007 |
| GROUPS-006 | 기타 group/LINE raw보존 | partial_counterpart | BG007 |
| GROUPS-007 | SUBSET assembly visibility | no_product_counterpart | BG006, BG007 |
| GROUPS-008 | Mesh 편집 뒤 group 정합 | limited_counterpart | BG007 |

### cad

| 원본 ID | 기능 | Local 판정 | 기능군 |
| --- | --- | --- | --- |
| CAD-001 | STEP·IGES 다중 import | partial_counterpart | BG016 |
| CAD-002 | Import Sewing·tolerance | no_product_counterpart | BG017 |
| CAD-003 | Import General Fuse imprint | partial_counterpart | BG017 |
| CAD-004 | Viewport quality CAD tessellation | partial_counterpart | BG016 |
| CAD-005 | Midsurface 평판·절곡·rib/boss | no_product_counterpart | BG018 |
| CAD-006 | Midsurface background·Stop | no_product_counterpart | BG018 |
| CAD-007 | Midsurface new/replace·undo | no_product_counterpart | BG018 |
| CAD-008 | 두께 측정·그룹·PART/PROP | no_product_counterpart | BG019 |
| CAD-009 | 중립면 미생성/미연결 region 보고 | no_product_counterpart | BG018 |
| CAD-010 | Trim plane 정의 | no_product_counterpart | BG017 |
| CAD-011 | Trim flat face 정의 | no_product_counterpart | BG017 |
| CAD-012 | Heal face-soup verdict | no_product_counterpart | BG017 |
| CAD-013 | Graduated sewing·overlap fragment | no_product_counterpart | BG017 |
| CAD-014 | Chamfer projected hole repair | no_product_counterpart | BG017 |
| CAD-015 | Hole fragment consolidation | no_product_counterpart | BG017 |
| CAD-016 | CAD properties·promote | partial_counterpart | BG016 |
| CAD-017 | Washer 단일 | no_product_counterpart | BG026 |
| CAD-018 | Washer 다중 scan·exclude·apply | no_product_counterpart | BG026 |
| CAD-019 | Defeature 단일 hole | no_product_counterpart | BG017 |
| CAD-020 | Defeature diameter 배치 | no_product_counterpart | BG017 |

### surface

| 원본 ID | 기능 | Local 판정 | 기능군 |
| --- | --- | --- | --- |
| SURFACE-001 | CAD face 선택·mesh recipe | partial_counterpart | BG020 |
| SURFACE-002 | Global size·growth | partial_counterpart | BG022 |
| SURFACE-003 | Tri-Only | partial_counterpart | BG020 |
| SURFACE-004 | Quad-Dom | no_product_counterpart | BG020 |
| SURFACE-005 | Quad-Only 명시적 잔여tri | no_product_counterpart | BG020 |
| SURFACE-006 | Structured face 처리 | partial_counterpart | BG021, BG022 |
| SURFACE-007 | Edge seed count 편집 | partial_counterpart | BG021, BG022 |
| SURFACE-008 | Edge bias grading | partial_counterpart | BG021, BG022 |
| SURFACE-009 | Seed clear 계약 | not_individually_verified | BG021, BG022 |
| SURFACE-010 | Preview·dirty setting·Cancel | partial_counterpart | BG020, BG035 |
| SURFACE-011 | Preview Stop·timeout prompt | partial_counterpart | BG020, BG035 |
| SURFACE-012 | 기존 mesh 교체 prompt | partial_counterpart | BG025 |
| SURFACE-013 | Remesh reference gate | partial_counterpart | BG025 |
| SURFACE-014 | Accept·Accept→Reselect | partial_counterpart | BG025 |
| SURFACE-015 | NO MESH·incomplete face 보고 | partial_counterpart | BG020 |
| SURFACE-016 | 메셔 unavailable 설명 | partial_counterpart | BG020 |

### quality

| 원본 ID | 기능 | Local 판정 | 기능군 |
| --- | --- | --- | --- |
| QUALITY-001 | 2D·3D scope와 preview 선택 | partial_counterpart | BG014 |
| QUALITY-002 | QI·PASS·STATUS·fail 집계 | partial_counterpart | BG014 |
| QUALITY-003 | Histogram·range filter | no_product_counterpart | BG014 |
| QUALITY-004 | 2D shortest edge | partial_counterpart | BG014 |
| QUALITY-005 | 2D material 기반 time step | no_product_counterpart | BG014 |
| QUALITY-006 | Time step fallback material | no_product_counterpart | BG014 |
| QUALITY-007 | 3D timestep target·mass estimate | no_product_counterpart | BG014 |
| QUALITY-008 | Worst·10 smallest 탐색 | no_product_counterpart | BG014 |
| QUALITY-009 | 2D 지표 Aspect Ratio | partial_counterpart | BG014 |
| QUALITY-010 | 2D 지표 Skew | partial_counterpart | BG014 |
| QUALITY-011 | 2D 지표 Warpage | partial_counterpart | BG014 |
| QUALITY-012 | 2D 지표 Taper | no_product_counterpart | BG014 |
| QUALITY-013 | 2D 지표 Quad Min Angle | no_product_counterpart | BG014 |
| QUALITY-014 | 2D 지표 Quad Max Angle | no_product_counterpart | BG014 |
| QUALITY-015 | 2D 지표 Tri Min Angle | no_product_counterpart | BG014 |
| QUALITY-016 | 2D 지표 Tri Max Angle | no_product_counterpart | BG014 |
| QUALITY-017 | 2D 지표 Jacobian Gauss | partial_counterpart | BG014 |
| QUALITY-018 | 2D 지표 Jacobian Corner | partial_counterpart | BG014 |
| QUALITY-019 | 3D 지표 Aspect Ratio | partial_counterpart | BG014 |
| QUALITY-020 | 3D 지표 Volume | partial_counterpart | BG014 |
| QUALITY-021 | 3D 지표 Min Dihedral | partial_counterpart | BG014 |
| QUALITY-022 | 3D 지표 Max Dihedral | no_product_counterpart | BG014 |
| QUALITY-023 | 3D 지표 Collapse | no_product_counterpart | BG014 |
| QUALITY-024 | 3D 지표 Time Step | no_product_counterpart | BG014 |

### tetra

| 원본 ID | 기능 | Local 판정 | 기능군 |
| --- | --- | --- | --- |
| TETRA-001 | Body·Elements fill selection | partial_counterpart | BG023, BG015 |
| TETRA-002 | Interior size·growth·coarsening | partial_counterpart | BG023, BG015 |
| TETRA-003 | Standard fill | partial_counterpart | BG023, BG015 |
| TETRA-004 | Fast fill eligibility·fallback | no_product_counterpart | BG023, BG015 |
| TETRA-005 | Inside improvement·reduced passes | partial_counterpart | BG023, BG015 |
| TETRA-006 | Shell 보존·제거 및 tetra part | partial_counterpart | BG023, BG015 |
| TETRA-007 | Shell 문제 목록 탐색 | partial_counterpart | BG023, BG015 |
| TETRA-008 | Shell inward body flip | partial_counterpart | BG012, BG023 |
| TETRA-009 | Poor quad split 수리 | no_product_counterpart | BG023, BG015 |
| TETRA-010 | T-junction split at node | no_product_counterpart | BG023, BG015 |
| TETRA-011 | Preview·3D quality·accept/cancel | partial_counterpart | BG023, BG015 |
| TETRA-012 | 혼합 part의 shell만 삭제 | partial_counterpart | BG012, BG023 |
| TETRA-013 | 사전 진단: Open edges | partial_counterpart | BG015, BG023 |
| TETRA-014 | 사전 진단: T-junctions | not_individually_verified | BG015, BG023 |
| TETRA-015 | 사전 진단: Crossing elements | partial_counterpart | BG015, BG023 |
| TETRA-016 | 사전 진단: Bodies crossing | not_individually_verified | BG015, BG023 |
| TETRA-017 | 사전 진단: Flaps (edge incidence>=3) | partial_counterpart | BG015, BG023 |
| TETRA-018 | 사전 진단: Unjoined coincident nodes | partial_counterpart | BG015, BG023 |
| TETRA-019 | 사전 진단: Flat elements | partial_counterpart | BG015, BG023 |
| TETRA-020 | 사전 진단: Repeated elements | partial_counterpart | BG015, BG023 |
| TETRA-021 | 사전 진단: Poor quads | no_product_counterpart | BG015, BG023 |
| TETRA-022 | 사전 진단: Empty body | partial_counterpart | BG015, BG023 |
| TETRA-023 | 사전 진단: No volume | partial_counterpart | BG015, BG023 |
| TETRA-024 | 사전 진단: Flipped normals | partial_counterpart | BG015, BG023 |
| TETRA-025 | 사전 진단: Poor surface elements | partial_counterpart | BG015, BG023 |

### edit

| 원본 ID | 기능 | Local 판정 | 기능군 |
| --- | --- | --- | --- |
| EDIT-001 | 편집 panel pick·needs·report 상태 | partial_counterpart | BG013 |
| EDIT-002 | Node XYZ 생성 | no_product_counterpart | BG009 |
| EDIT-003 | 3 nodes/points 원 중심 생성 | no_product_counterpart | BG009 |
| EDIT-004 | 2 nodes/points 사이 노드 생성 | no_product_counterpart | BG009 |
| EDIT-005 | Node Equivalence scope·preview | partial_counterpart | BG011 |
| EDIT-006 | Nearest-pair node merge | no_product_counterpart | BG011 |
| EDIT-007 | Thin-wall 보호 | no_product_counterpart | BG011 |
| EDIT-008 | Short-edge remove·cascade | no_product_counterpart | BG011 |
| EDIT-009 | Node drag 평면·normal | no_product_counterpart | BG009 |
| EDIT-010 | Edge-on drag 거부 | no_product_counterpart | BG009 |
| EDIT-011 | Merge-on-release·midpoint | no_product_counterpart | BG011 |
| EDIT-012 | Morph dome·cone | partial_counterpart | BG010 |
| EDIT-013 | Morph distance·rings | partial_counterpart | BG010 |
| EDIT-014 | Node align line | no_product_counterpart | BG009 |
| EDIT-015 | Node project plane | no_product_counterpart | BG009 |
| EDIT-016 | Node project CAD face | no_product_counterpart | BG009 |
| EDIT-017 | Combine two tris | no_product_counterpart | BG013 |
| EDIT-018 | Split quad diagonal | no_product_counterpart | BG013 |
| EDIT-019 | Element Fill ordered paths | no_product_counterpart | BG013 |
| EDIT-020 | Element Fill preview·seeds·flip | no_product_counterpart | BG013 |
| EDIT-021 | Element Fill accept·check | no_product_counterpart | BG013 |
| EDIT-022 | Shell normals propagation | partial_counterpart | BG012 |
| EDIT-023 | Shell backside 시각화 | not_individually_verified | BG012 |
| EDIT-024 | Delete·orphan·group cascade | limited_counterpart | BG012 |
| EDIT-025 | TETRA10 개별 편집 거부 | partial_counterpart | BG012 |

### connectors

| 원본 ID | 기능 | Local 판정 | 기능군 |
| --- | --- | --- | --- |
| CONNECTORS-001 | 1D Beam·Truss·Spring 생성 | no_product_counterpart | BG027 |
| CONNECTORS-002 | 1D 기존/new PART/PROP/MAT | no_product_counterpart | BG027 |
| CONNECTORS-003 | Beam·Truss section 값 | partial_counterpart | BG005 |
| CONNECTORS-004 | Axial·6DOF spring 값 | no_product_counterpart | BG027 |
| CONNECTORS-005 | RBE2 수동·평균 main node | no_product_counterpart | BG027 |
| CONNECTORS-006 | RBE3 weighted set | no_product_counterpart | BG027 |
| CONNECTORS-007 | Bolt/rivet hole discovery | no_product_counterpart | BG027 |
| CONNECTORS-008 | Bolt group 선택·UNMSH skip | no_product_counterpart | BG027 |
| CONNECTORS-009 | Bolt rigid spiders·shank | no_product_counterpart | BG027 |
| CONNECTORS-010 | Bolt 미지원 spring/beam/truss·RBE3spider | no_product_counterpart | BG027 |

### results

| 원본 ID | 기능 | Local 판정 | 기능군 |
| --- | --- | --- | --- |
| RESULTS-001 | OpenRadioss animation load | no_product_counterpart | BG030 |
| RESULTS-002 | Nastran OP2+FEM load | no_product_counterpart | BG030 |
| RESULTS-003 | Remove·Clear·panel Apply/Hide/Clear | no_product_counterpart | BG030 |
| RESULTS-004 | Time playback·cache | no_product_counterpart | BG030 |
| RESULTS-005 | Static/modal animation | no_product_counterpart | BG030 |
| RESULTS-006 | Envelope load cases | no_product_counterpart | BG030 |
| RESULTS-007 | Result family·component·shell fibre | no_product_counterpart | BG030 |
| RESULTS-008 | Nodal averaging derived 표시 | no_product_counterpart | BG030 |
| RESULTS-009 | Contour part mask·range | no_product_counterpart | BG030 |
| RESULTS-010 | Colormap·bands·legend | no_product_counterpart | BG030 |
| RESULTS-011 | Threshold inside/outside | no_product_counterpart | BG030 |
| RESULTS-012 | Material strengths 입력 | no_product_counterpart | BG030 |
| RESULTS-013 | Vector displacement·reaction | no_product_counterpart | BG030 |
| RESULTS-014 | Vector scale·labels | no_product_counterpart | BG030 |
| RESULTS-015 | Deform scale·axes·wireframe | no_product_counterpart | BG030 |
| RESULTS-016 | Section half-space·slab | no_product_counterpart | BG030 |
| RESULTS-017 | Erosion show/hide/ghost·counts | no_product_counterpart | BG030 |
| RESULTS-018 | Probe click·ID ambiguity | no_product_counterpart | BG030 |
| RESULTS-019 | Probe style·number format | no_product_counterpart | BG030 |
| RESULTS-020 | Info pin/unpin | no_product_counterpart | BG030 |
| RESULTS-021 | Legend typography·provenance | no_product_counterpart | BG030 |
| RESULTS-022 | Results tree isolation·material button | no_product_counterpart | BG030 |

### history

| 원본 ID | 기능 | Local 판정 | 기능군 |
| --- | --- | --- | --- |
| HISTORY-001 | T01/T02/T03 읽기·solver converter | no_product_counterpart | BG031 |
| HISTORY-002 | Curve tree·search·object checkbox | no_product_counterpart | BG031 |
| HISTORY-003 | 3D node/part picking | no_product_counterpart | BG031 |
| HISTORY-004 | Curve remove·legend toggle | no_product_counterpart | BG031 |
| HISTORY-005 | Derivative·integral | no_product_counterpart | BG031 |
| HISTORY-006 | Scale·offset·display units | no_product_counterpart | BG031 |
| HISTORY-007 | X-vs-Y·extensometer x difference | no_product_counterpart | BG031 |
| HISTORY-008 | My curves arithmetic | no_product_counterpart | BG031 |
| HISTORY-009 | Plot styling·titles·peak label | no_product_counterpart | BG031 |
| HISTORY-010 | Box zoom·pan·back·reset | no_product_counterpart | BG031 |
| HISTORY-011 | Typed ranges·Fit Y | no_product_counterpart | BG031 |
| HISTORY-012 | Log axes validation | no_product_counterpart | BG031 |
| HISTORY-013 | Legend placement·grid | no_product_counterpart | BG031 |
| HISTORY-014 | Frame marker·plot-to-frame | no_product_counterpart | BG031 |
| HISTORY-015 | Extrema·two cursor delta | no_product_counterpart | BG031 |
| HISTORY-016 | Point probe·clear | no_product_counterpart | BG031 |
| HISTORY-017 | Statistics·value-at-x | no_product_counterpart | BG031 |
| HISTORY-018 | Statistics clipboard | no_product_counterpart | BG031 |
| HISTORY-019 | Plot clipboard·PNG export | no_product_counterpart | BG031 |
| HISTORY-020 | Drawn curves CSV export | no_product_counterpart | BG031 |
| HISTORY-021 | Solver impulse→force 처리 | no_product_counterpart | BG031 |

### fibre

| 원본 ID | 기능 | Local 판정 | 기능군 |
| --- | --- | --- | --- |
| FIBRE-001 | Fibre step wizard·state | no_product_counterpart | BG033 |
| FIBRE-002 | 단일 fibre part 선택·solid gate | no_product_counterpart | BG033 |
| FIBRE-003 | Material library 공유·confidence | no_product_counterpart | BG033 |
| FIBRE-004 | 새 material 입력·metadata | no_product_counterpart | BG033 |
| FIBRE-005 | 0/45/90 curve import | no_product_counterpart | BG033 |
| FIBRE-006 | Specimen·strainmeasurement 보정 | no_product_counterpart | BG033 |
| FIBRE-007 | 재료 보정·추정곡선·confidence | no_product_counterpart | BG033 |
| FIBRE-008 | Moldflow mesh PAT import | no_product_counterpart | BG033 |
| FIBRE-009 | Orientation XML 3D·DD layers | no_product_counterpart | BG033 |
| FIBRE-010 | Analysis log·process metadata | no_product_counterpart | BG033 |
| FIBRE-011 | Map orientation onto target | no_product_counterpart | BG033 |
| FIBRE-012 | Mapping details·unmatched fallback | no_product_counterpart | BG033 |
| FIBRE-013 | Fibre line visualization | no_product_counterpart | BG033 |
| FIBRE-014 | Weld line visualization·limits | no_product_counterpart | BG033 |
| FIBRE-015 | Model-level fibre export | no_product_counterpart | BG033 |
| FIBRE-016 | Failure model export | no_product_counterpart | BG033 |
| FIBRE-017 | Fibre export TH 제약 | no_product_counterpart | BG033 |
| FIBRE-018 | Nonlinear design check 전체흐름 | no_product_counterpart | BG033 |
| FIBRE-019 | Fibre tutorial·검증 재현 | no_product_counterpart | BG033 |

### run

| 원본 ID | 기능 | Local 판정 | 기능군 |
| --- | --- | --- | --- |
| RUN-001 | Run 설정·persist | partial_counterpart | BG029 |
| RUN-002 | Export→Starter→Engine pipeline | no_product_counterpart | BG029 |
| RUN-003 | Progress·live engineering metrics | no_product_counterpart | BG029 |
| RUN-004 | Log·완료·결과 연결 | no_product_counterpart | BG029 |
| RUN-005 | Stop cleanly | no_product_counterpart | BG029 |
| RUN-006 | Kill | no_product_counterpart | BG029 |
| RUN-007 | Force end | no_product_counterpart | BG029 |
| RUN-008 | Animation now | no_product_counterpart | BG029 |
| RUN-009 | Restart file now | no_product_counterpart | BG029 |
| RUN-010 | Output file now | no_product_counterpart | BG029 |
| RUN-011 | Windows path encoding fallback | no_product_counterpart | BG029 |
| RUN-012 | Claude solver 권한·한도 | no_product_counterpart | BG029 |

### automation

| 원본 ID | 기능 | Local 판정 | 기능군 |
| --- | --- | --- | --- |
| AUTOMATION-001 | Connect·Disconnect·등록 | partial_counterpart | BG034 |
| AUTOMATION-002 | Read levels | no_product_counterpart | BG034 |
| AUTOMATION-003 | Write modes·approvalbar | no_product_counterpart | BG034 |
| AUTOMATION-004 | Working·template folder 경계 | no_product_counterpart | BG034 |
| AUTOMATION-005 | Auto-connect·session defaults | no_product_counterpart | BG034 |
| AUTOMATION-006 | Request validation·busy gate·log | partial_counterpart | BG034 |
| AUTOMATION-007 | Card value provenance·atomic readback | partial_counterpart | BG034 |
| AUTOMATION-008 | Describe model·list parts/cards | partial_counterpart | BG034 |
| AUTOMATION-009 | Read card·describe CAD | partial_counterpart | BG034 |
| AUTOMATION-010 | Visibility·camera actions | no_product_counterpart | BG034 |
| AUTOMATION-011 | Capture 3D picture | no_product_counterpart | BG034 |
| AUTOMATION-012 | Select nodes by place | no_product_counterpart | BG034 |
| AUTOMATION-013 | List allowed files | no_product_counterpart | BG034 |
| AUTOMATION-014 | Search·describe card types | no_product_counterpart | BG034 |
| AUTOMATION-015 | CAD import action | partial_counterpart | BG034 |
| AUTOMATION-016 | Mesh faces action | partial_counterpart | BG034 |
| AUTOMATION-017 | Create card batch action | no_product_counterpart | BG034 |
| AUTOMATION-018 | Assign MAT/PROP·RBE2·nodegroup action | partial_counterpart | BG004, BG005, BG027, BG034 |
| AUTOMATION-019 | Export deck action | partial_counterpart | BG034 |
| AUTOMATION-020 | Run·status·Engine commands API | no_product_counterpart | BG029, BG034 |
| AUTOMATION-021 | External run summary | no_product_counterpart | BG029, BG034 |
| AUTOMATION-022 | Result series·open·fields API | no_product_counterpart | BG030, BG034 |
| AUTOMATION-023 | Contour·frame·peak API | no_product_counterpart | BG030, BG034 |
| AUTOMATION-024 | History curves·values·plot API | no_product_counterpart | BG031, BG034 |
| AUTOMATION-025 | PPTX template list·deck generation | no_product_counterpart | BG031, BG034 |
| AUTOMATION-026 | Long action polling | partial_counterpart | BG034 |

### sph

| 원본 ID | 기능 | Local 판정 | 기능군 |
| --- | --- | --- | --- |
| SPH-001 | Box particle generation | no_product_counterpart | BG032 |
| SPH-002 | Sphere particle generation | no_product_counterpart | BG032 |
| SPH-003 | Cubic·Hexagonal packing·h | no_product_counterpart | BG032 |
| SPH-004 | Density·total mass 보존 | no_product_counterpart | BG032 |
| SPH-005 | SPH material·velocity cards | no_product_counterpart | BG032 |
| SPH-006 | Closed shell fill | no_product_counterpart | BG032 |
| SPH-007 | Solid CAD·closed CAD surface fill | no_product_counterpart | BG032 |
| SPH-008 | Fill fraction·mass·density 연동 | no_product_counterpart | BG032 |
| SPH-009 | Fill direction·flip·shellnodes | no_product_counterpart | BG032 |
| SPH-010 | TYPE7 contact generation | no_product_counterpart | BG032 |
| SPH-011 | Bird gelatin·chicken·mass·speed | no_product_counterpart | BG032 |
| SPH-012 | Bird target·direction·aim | no_product_counterpart | BG032 |
| SPH-013 | Bird advanced parameters·tested range | no_product_counterpart | BG032 |
| SPH-014 | 16 NASA test deck reproduction | no_product_counterpart | BG032 |

### candidate

| 원본 ID | 기능 | Local 판정 | 기능군 |
| --- | --- | --- | --- |
| CANDIDATE-001 | OptiStruct fibre export | original_contract_unresolved | BG033, BG038 |
| CANDIDATE-002 | Radioss/OptiStruct secant 반복 | original_contract_unresolved | BG033, BG038 |
| CANDIDATE-003 | Fibre calibration optimizer·stagedfit | original_contract_unresolved | BG033, BG038 |
| CANDIDATE-004 | Fibre failure·Hashin/maxstrain | original_contract_unresolved | BG033, BG038 |
| CANDIDATE-005 | Moldflow thickness layer mapping | original_contract_unresolved | BG033, BG038 |
| CANDIDATE-006 | VTKHDF 결과 cache/adapter | original_contract_unresolved | BG030, BG038 |
| CANDIDATE-007 | 응력·변형률·좌표계 파생결과 | original_contract_unresolved | BG030, BG038 |
| CANDIDATE-008 | Fibre safety/failure 결과 | original_contract_unresolved | BG030, BG038 |
| CANDIDATE-009 | 결과 surface extraction·element종류별 지원 | original_contract_unresolved | BG030, BG038 |
| CANDIDATE-010 | Time history reader 추가 object/format | original_contract_unresolved | BG031, BG038 |
| CANDIDATE-011 | 고급 selection·connected region·spatial query | original_contract_unresolved | BG008, BG038 |
| CANDIDATE-012 | 로드·BC·reference symbol rendering | original_contract_unresolved | BG008, BG038 |
| CANDIDATE-013 | Material/engine/element card families | original_contract_unresolved | BG003, BG038 |
| CANDIDATE-014 | Report PPTX template/layout/image pipeline | original_contract_unresolved | BG031, BG034, BG038 |
| CANDIDATE-015 | Native ownmesh의 세부 callable | original_contract_unresolved | BG020, BG038 |
| CANDIDATE-016 | Native fastfill의 세부 callable | original_contract_unresolved | BG023, BG038 |
| CANDIDATE-017 | Q8·quadratic surface seam/display | original_contract_unresolved | BG020, BG024 |
| CANDIDATE-018 | Thin solid·tiering | original_contract_unresolved | BG021, BG024 |
| CANDIDATE-019 | Pyramid transition·TETRA10 | original_contract_unresolved | BG024 |
| CANDIDATE-020 | Gmsh bridge·engine selector 잔존 경로 | original_contract_unresolved | BG020, BG023, BG024 |
| CANDIDATE-021 | Midsurface offset 방식 | original_contract_unresolved | BG018 |
| CANDIDATE-022 | CAD Boolean·face rebuild 별도흐름 | original_contract_unresolved | BG017 |
| CANDIDATE-023 | Random RMS·output coordinate systems | original_contract_unresolved | BG030, BG031 |
| CANDIDATE-024 | Rigid result warp·live result feed | original_contract_unresolved | BG030 |
| CANDIDATE-025 | Claude heal·midsurface actions | original_contract_unresolved | BG017, BG018, BG034 |
| CANDIDATE-026 | Claude washer·rivet actions | original_contract_unresolved | BG026, BG027, BG034 |
| CANDIDATE-027 | Claude bird·card edit actions | original_contract_unresolved | BG003, BG028, BG032, BG034 |
| CANDIDATE-028 | 대형모델 memory·worker·soak 회복 | original_contract_unresolved | BG037 |

## 완료 판단에 필요한 후속 증거

- 같은 입력/설정에서 원본과 독립 제품의 결과를 비교하는 case corpus. 좌표, topology, ID/참조, 단위, 그룹/카드, 결과 변수/frame/time의 의미를 모두 확인한다.
- 각 고급 경로가 실제 제품 UI/API로 연결되는지 검증한다. source 파일, 옵션 이름, reader inventory 또는 단일 계산 함수 존재만으로 완료 처리하지 않는다.
- 오류 입력·혼합/고차 요소·불완전 CAD·단위 변환·복수 part 경계·취소·실패 복구·저장 재열기와 export round-trip의 실패 사례를 포함한다.
- 대형 모델의 전체 workflow와 메모리/latency/soak를 원본과 같은 조건에서 측정한다. 샘플 성공을 성능 상한이나 모든 형상의 보증으로 표현하지 않는다.
- 원본 전체 실행 oracle가 확보되지 않은 항목은 미검증으로 남기고, 제한 bytecode/native leaf oracle가 있는 항목은 그 함수/입력 범위만 명시한다.
- 후속 구현이 추가되면 고정 commit과 evidence hash를 갖는 별도 audit로 갱신한다. vendor source 본문은 독립 제품에 복사하지 않는다.
