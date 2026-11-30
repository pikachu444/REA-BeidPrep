# BeidPrep 전체 범위 수용 목록

대상: 설치본 BeidPrep 2.0.1-beta. 확인일: 2026-11-30. 원본 Windows UI 전체 실행 미검증. 완전한 기능/사용자흐름 동등성 PASS는 0건이며, 소수 수학 함수의 oracle 성공은 아래 별도로 기록한다.

범위는 전체 원제품을 유지한다. 이 문서는 설치본 매뉴얼·메뉴·파일구성으로 확인할 수 있는 전 기능 수용목록과 미확정 후보를 포함한다. UI를 실행하지 않았으므로 미공개/동적 기능까지 완전열거했다고 보장하지 않는다. 항목수는 분석자가 분해한 acceptance 단위이며 원제품 고유기능수·지원카드수와 다르다.

## 수량과 근거

| 구분 | 수 | 의미 |
|---|---:|---|
| 수용 항목 | 347 | 명세 기반 319개 + 모듈 후보 28개; 버튼 수나 원제품 기능 총수가 아님 |
| 매뉴얼 | 219쪽 / 242 목차 항목 | 설치본 PDF의 실제 page/outline 집계 |
| 메뉴·리본·context 항목 | 109 | 중복 진입점 포함; JSON menu_manifest 원문 이름 대조 |
| Reference 번호/대시 control 행 | 481 | R3–R19 표 좌표에서 control label 추출; 비번호 공통행/메뉴는 별도 항목으로 추적 |
| 알려진 제한 | 55 | 매뉴얼 102–106쪽의 고유 P번호 전수 대조 |
| 전체 사용자 흐름 | 18 | 설치부터 해석·섬유·SPH·자동화까지; 모두 원본 비교 미실행 |
| PYZ 파일 | 3721 / 최상위 523 | stdlib/vendor 포함. 파일명은 구현·노출 기능의 증명이 아님 |
| 지원 카드/필드 총수 | 미확정 | BCARDS. 이 숫자를 기능 항목 수로 대신하지 않음 |

## 읽힌 사실과 미확인 상태

- PYZ 3721pyc 및 최상위523은 vendor/stdlib를 포함하며 고유기능 수가 아니다.
- 초기 cad_midsurface, editing_panel_washer, editing_panel_washer_batch, mesh_quality_check, tetra_fastfill_ui, mesh_morph_field 6개 REA 표본은 단일28byte PyArmor wrapper만 읽혔다. 이는 초기 도구 한계이며 후속 Disrobe 결과와 구분한다.
- 후속 Disrobe 요약에서 protected payload 654개 중 strict unpack 654개, source AST parse 613개를 확인했다. 정적 구조 복원 성공이며 전체 실행 가능 소스/제품 동등성 증명은 아니다.
- 수치 oracle는 별도로 일부 성공했다: native unchanged-PE leaf 12case 및 Python morph 순수수학 fixture. Windows 앱 전체·각 기능 통합 동작 검증과 분리하며 원본 코드 본문은 이 산출물에 넣지 않는다.
- _ownmesh의 Ghidra 직접 정적분석은 922함수·조건에맞는41식별자·8등록참조후보를 확보했다. 922개 제품기능이나 알고리즘 복원 결과가 아니다.
- REA provider doctor는 통과했지만 native query bridge는 Unix socket Operation not permitted로 실패했다. 별도 headless metadata 분석 성공과 구분한다.
- 공개 Netgen8패치는 별도재사용 가능한 기반이다. 독자quad/midsurface/fastfill/fibre의 전체 구현이 공개됐다는 뜻은 아니다.
- card_proofs/templates_library/sph_bird_set 등의 .bdat는 이번 inventory에서는 파일 존재와 해시만 확인했다. 각 카드·필드·버전·preset의 실제 계약 수집을 남겨 두었다.
- 원본 Windows 앱 전체 UI는 아직 실행 검증하지 않았다. 이 inventory는 독립 제품 구현 코드 audit도 아니므로 다른 agent의 prototype/leaf oracle 성공을 기능 전체 완료로 집계하지 않는다.

현재 목록은 전체 범위를 관리하기 위한 계약이다. 독립 prototype들의 구현 상태는 이번 작업에서 검사하지 않았으며 전부 `NOT_ASSESSED_BY_THIS_INVENTORY`로 두었다. 원본 출력이 없어 비교하지 못한 것과 원본 자체가 비활성으로 문서화한 기능을 별도 필드로 분리했다.

## 구현 의존성

| 코드 | 구현에 필요한 기반 |
|---|---|
| platform | 독립 Windows x64 패키징, Qt/PySide6 또는 동등 desktop shell, 설정·작업 저장소 |
| model | solver-neutral node/element/card graph, ID allocator, 참조 인덱스, units, atomic command/undo |
| deck | OpenRadioss/OpenCourant versioned parser/writer, include provenance, raw text 보존, LS-DYNA converter |
| cards | 공개 solver keyword/field schema, 버전 gate, 동적 field rule, Starter readback 검증 레코드 |
| cad | OCCT STEP/IGES/BREP, shape identity/history, sewing/boolean/face classification |
| mid | 독립 wall pairing·thickness·rib/boss junction 알고리즘, invalid/unmade region provenance |
| surface | Netgen 고정 upstream+공개 8 patches, 독립 quad/structured mesher, seed/face graph, worker cancellation |
| tetra | Netgen tetra backend, closed-shell intersection/orientation checker, 독립 fast-fill 연구 |
| quality | 명시된 shell/tetra metric formula와 band, material/unit-aware explicit timestep, incremental invalidation |
| view | VTK/PyVista 또는 동등 3D renderer, topology picking, actor visibility, camera/overlay state |
| history | 공개 T01/T02/T03 converter, quantity/units registry, curve algebra/interpolation, plotting/export |
| results | OpenRadioss animation reader/converter, OP2+FEM reader, ID/frame/field mapping, derived-field provenance |
| fibre | 실험 curve 데이터, 독립 calibration/closure/nonlinear 모델, Moldflow PAT/XML mapper, LAW93 axes exporter |
| sph | shape containment·packing·mass conservation, LAW6/EOS/SPH property/contact writer, bird benchmark |
| solver | 정상 OpenCourant/OpenRadioss Starter+Engine, process lifecycle, MPI optional, log/parser/command files |
| automation | localhost-only authenticated API, schema checks, read/write policy, approval/undo integration, action log |
| report | 독립 image/CSV/Excel/PPTX IO 및 사용자 template 처리 |

## 검증 차단 사유

| 코드 | 의미 |
|---|---|
| BWIN | 원본 Windows 프로그램의 정상 UI 실행 및 동일 입력/출력 baseline을 아직 확보하지 않았다. 모든 동등성 판정이 미확인이다. |
| BSOURCE | 초기 REA 6개 표본은 wrapper만 읽혔다. 후속 Disrobe 정적 복원은 성공했으나 해당 기능의 모든 분기·상태전이·의존성·원본 runtime 계약을 전수 검증하지 않았다. 세부 분석/독립 구현/비교가 남아 있다는 뜻이며 전체 코드가 읽히지 않는다는 뜻이 아니다. |
| BCARDS | templates_library.bdat / card_proofs.bdat가 배포되어 있지만 내용·개별 카드/필드/버전 레코드를 복원하거나 전수 열람하지 않았다. 카드 단위 inventory는 추가 수집 필요. |
| BBEID | .beid의 원본 serialization schema·호환 버전·실제 round-trip fixture가 없다. |
| BNUMERIC | 공개 설명만으로 수식/임계값/타이브레이크를 확정할 수 없다. analytic fixture와 원본·공개 solver 출력 비교가 필요하다. |
| BFIXTURE | 해당 실제 solver/CAD/result/curve/reference fixture를 독립제품 acceptance suite에 아직 연결하지 않았다. |
| BUNDOC | 모듈명만 확인한 후보이다. 공개 UI 노출·지원 형식·실제 동작 계약은 미확정이며 범위에서 제거하지 않고 추가 조사 대상으로 유지한다. |
| BUPSTREAM | 원본 자체가 비활성·거부·알려진 제한으로 문서화했다. 지원되는 기능과 구분하고 원본 동작을 비교 기록한다. |
| BIDENTITY | 원제품 서명키·상표·고유 license/status 서비스·개인 지원주소는 독립 제품 구현에 재사용하지 않는다. 자체 identity와 정상 배포정책으로 설계해야 한다. |

## 기능별 수용 기준

원본 입력/출력은 매뉴얼에 서술된 계약이며 실측 결과가 아니다. 모든 행은 BWIN이며, 표에는 추가 차단 사유만 표시한다. 공통 재현 방법과 원본 PDF 시작 쪽은 JSON에 들어 있다. 각 category의 의존성은 해당 표 바로 아래에 적었다.

### 설치·시작·설정·도움말 (16)

의존성: platform. 깨끗한 Windows 사용자 프로필에서 설치→최초 시작→설정→재시작/제거를 수행하고 파일·화면·설정을 비교한다.

| ID / 기능 | 원본 입력 → 문서상 출력 | 비교·수용 기준 | 설정·제한 / 추가 차단 | 매뉴얼 |
|---|---|---|---|---|
| PLATFORM-001 Windows 설치·업데이트·제거 | Windows x64 설치 파일·기존 설치 → 앱·바로가기 설치, 기존 버전 교체, 사용자 설정/모델 보존 | 새 설치/업데이트/제거 후 사용자 데이터 비교 | 관리자 설치; 바탕화면 아이콘;  | 2.1, 2.2, 2.6 |
| PLATFORM-002 Solver 다운로드·기존 경로 지정 | 공식 OpenCourant 다운로드 또는 기존 solver 폴더 → 검사된 별도 solver 설치 또는 오류 후 앱만 설치 | 다운로드 실패/해시불일치/오프라인 처리; 제거 시 solver 유지 | 독립 destination; 기존 Starter/Engine;  | 2.2 |
| PLATFORM-003 Tutorial 다운로드·열기 | 튜토리얼 archive·사용자 Documents 경로 → 검사 후 tutorial 파일; 미설치 안내 | 정상/실패/오프라인에서 앱 설치 유지; Help에서 실제 경로 열림 | ;  | 2.2, R3.1 |
| PLATFORM-004 최초 시작 동의·버전 변경 | 자체 공지/약관·accept/reject → 수락 저장 또는 종료; 약관 변경 후 재동의 | 수락/거절/재시작/공지 버전 변경 | 원본 문구·identity 재사용 없이 독립 제품 정책; BIDENTITY | 2.3, R3.9 |
| PLATFORM-005 Solver 경로 검증·변경 | root 또는 exec 폴더 → Starter/Engine 발견·선택; 잘못된/삭제된 경로 사유 | 복수 precision 중 기본 x64 선택; 이동 후 invalidation | 파일 존재 검사와 실행 성공 분리;  | 2.4, R3.1 |
| PLATFORM-006 사용자 설정 보존 | solver·UI·동의 상태 → 재시작/업데이트 후 설정 복원 | 서로 다른 사용자 격리; 손상/읽기불가 설정 처리 | ;  | 2.5 |
| PLATFORM-007 원본 edition UI 범위 | Free/Pro/Pro+ capability state → 버튼 badge·disabled 이유; SPH 숨김; Fibre 열람 | 3개 tier×메뉴행렬; 기존 고급 모델의 open/run/export 보존 | 독립 제품 capability policy로 구현, 보호 해제 아님; BIDENTITY | 1.3, 15.1 |
| PLATFORM-008 원본 beta·license·status 흐름 기록 | 정상 원본 license/status·날짜 상태 → 만료/알림/오프라인/unsaved close 계약 | 원본 정상 환경 관찰만; 독립 license 서비스 정책 별도 결정 | 원본 서명키·날짜 우회 불가; 자체 identity; BIDENTITY | 15.1, R3.1 |
| PLATFORM-009 About·third-party notices | 설치 버전·dependency licenses → 버전·credits·license 안내 | 실제 배포 dependency와 notice 대조 | ;  | 15.2, R3.9 |
| PLATFORM-010 Manual·F1·없음 안내 | 설치 PDF 또는 없음 → 외부 PDF viewer 또는 다운로드 안내 | Help/Info/F1 동작 일치 | ;  | 15.6, R3.1, A.1 |
| PLATFORM-011 Card support 목록 | 카드 검증 레코드·deck version → 카드별 Form/Text·검증필드수 표시 | 레코드와 UI/생성가능 카드 일치 | 개별 카드 전수 목록 미수집; BCARDS | 1.2, 15.3, R3.2 |
| PLATFORM-012 Known issues 목록 | 설치된 issue record → 영역별 issue·참조번호·대응법 | 오프라인 열람; manual 55개 issue 매핑 | ;  | 15.5, R3.2 |
| PLATFORM-013 문제 보고 초안 | 버전·재현 단계 → 사용자 mail client 초안 또는 주소 안내 | 자동 발송 없음; mail client 미설치 fallback | 자체 지원주소 사용; BIDENTITY | 15.4, R3.2 |
| PLATFORM-014 모델 통계 | 현재 model graph → 파일명·node/element종류별·card category 수 | graph의 독립 집계와 일치 | ;  | R3.8 |
| PLATFORM-015 두 점 거리 측정 | 두 viewport point → 거리·status 표시 | 3-4-5 fixture; clear; unit 계약 | ;  | R3.10 |
| PLATFORM-016 단축키 일관성 | 파일/편집/drag shortcut → 메뉴와 같은 동작·상태 | CtrlN/O/S/I/E/ShiftS/ShiftO/Z/Y/ShiftZ,Delete,Tab/ShiftTab,Esc,M/C/N 전수 | ;  | A.1, A.2, A.3, A.4 |

### 프로젝트·모델 입출력 (19)

의존성: platform, model, deck. 동일 deck/CAD/session fixture를 원본과 독립 구현에서 처리하고 모델 graph·파일 byte/provenance·오류 후 무변경을 비교한다.

| ID / 기능 | 원본 입력 → 문서상 출력 | 비교·수용 기준 | 설정·제한 / 추가 차단 | 매뉴얼 |
|---|---|---|---|---|
| FILES-001 새 프로젝트·unsaved guard | 현재 수정상태·New → 빈 모델 또는 save/cancel 유지 | save/discard/cancel 세 경로; cancel 무변경 | ;  | 4.2, R3.2 |
| FILES-002 RAD Starter·Engine 동시 import | name_0000.rad·이웃 name_0001.rad → 둘의 카드와 mesh가 한 모델 | Engine없음/존재; card origin 보존 | ;  | 4.2, R4.1 |
| FILES-003 Include 재귀·순서·누락 보고 | 중첩 #include graph → 읽은 파일수·누락 목록·원본 출처 | 중첩/중복/순환/누락 fixture; 순서 보존 | ;  | 4.2 |
| FILES-004 Solver initial-state 읽기전용 | include된 .sta → 읽기전용 관찰·재작성 거부 | 편집/export 시 원본 .sta byte 불변 | ;  | 4.2, 4.6 |
| FILES-005 대형 import 진행·오류 | 큰 deck·손상 file → 진행 표시 또는 명확한 실패 | 부분 실패의 모델 상태 원자성; responsive UI | ;  | 4.2 |
| FILES-006 Deck /BEGIN 버전 유지 | 2019/140/2026 등 /BEGIN → 버전별 카드/field 가시성·원시값 보존 | Starter+Engine 함께 열어도 version 유지 | 원본 P537 제한 회귀 포함; BCARDS | 4.3 |
| FILES-007 Append 자동 ID offset | 기존 deck·추가 deck → 충돌 회피한 node/element IDs와 참조 | 동일 ID·고ID·empty existing·그룹/카드 참조 일관성 | ;  | 4.4, R4.1 |
| FILES-008 Append 수동 offset | 사용자 offset → 지정 offset 모델 병합 또는 오류 | 충돌/음수/범위초과 입력 처리; 원본과 비교 | ;  | 4.4, R4.1 |
| FILES-009 LS-DYNA 변환·import | .k/.key/.dyn → 옆의 .rad·/BEGIN version2026·단위 미지정 | 지원 keyword 매핑·좌표/연결/물성/ID; 미지원 카드 보고 | units 추정 금지; BCARDS,BFIXTURE | 4.4, R4.1 |
| FILES-010 LS-DYNA 변환 후 단위 gate | blank /BEGIN units → 단위 입력 전 save 거부 | 누락필드 이름; 지정 후 저장 | ;  | 4.4 |
| FILES-011 .beid save·Save As·open | cards/CAD/mesh/recipe/colors/session → 세션 저장·재개 | exact CAD shape·ID·recipe·colors round-trip; 다른 버전 fixture | ; BBEID | 4.5 |
| FILES-012 Open 파일형식 dispatch | .beid/.rad/.k/기타 → 해당 import 또는 거부 | 확장자·손상file·cancel 상태 | ;  | 4.5, R3.2 |
| FILES-013 Starter·Engine export 분리 | model·base name → _0000.rad와 필요시 _0001.rad | 카드 targetfile 일치; new card 올바른 파일 | 원본 비교와 Starter readback;  | 4.6, 12.1 |
| FILES-014 미편집 파일 byte 보존 | 여러 include의 원본 raw deck → 미편집 파일 그대로 | BOM/CRLF/주석/공백/unknown field byte 비교 | ;  | 4.6 |
| FILES-015 편집 include 위치 보존 | 한 include의 한 카드 edit → 그 파일만 변경; #include line 보존 | 신규/편집/삭제 혼합; 읽기전용 위반은 write전 거부 | ;  | 4.6 |
| FILES-016 Export 참조 진단 | dangling ID·필수 empty group·누락 include → 오류/경고/UNPROVEN 출처 목록 | 종류/ID/cardfamily 정확; Cancel 기본; Export anyway 선택 | ;  | 12.2, 12.3 |
| FILES-017 Export 미검증 text edit 보고 | unproven field 편집 → 해당 card 목록·명시적 review | 변경하지 않은 rawcard는 falsepositive 없음 | ; BCARDS | 6.3, 12.2 |
| FILES-018 불완전 모델 quick fix | 없는 /BEGIN,/PART·material·0 thickness → 카드 생성/form 열기 또는 warning | required card 생성·재export; material/thickness warning 분리 | ;  | R3.12, 12.2 |
| FILES-019 Export 원자성·실패 보존 | 쓰기실패·Cancel·include위반 → 부분파일/현재model 변경 없음 | 권한실패·기존target·cancel·잘못된 경로 fixture | ;  | 4.6, 12.3 |

### 화면·선택·트리·공통 조작 (25)

의존성: platform, model, view. 동일 모델/카메라/선택을 만들고 각 메뉴·키보드·마우스 흐름의 상태와 geometry를 비교한다.

| ID / 기능 | 원본 입력 → 문서상 출력 | 비교·수용 기준 | 설정·제한 / 추가 차단 | 매뉴얼 |
|---|---|---|---|---|
| INTERFACE-001 리본·메뉴·상태바 구성 | 탭/메뉴 선택 → File,1D/MPC,Geometry,Mesh,Model,Info,Results | 각 tile이 해당 작업/disabled 사유로 연결 | menu_manifest 전 항목 대조;  | 3.1, 3.2, 3.3, 3.7, R3.1, R3.2 |
| INTERFACE-002 Undo·Redo·history clear | model edit history → 한 작업 복구/재적용·history 삭제 | compound operation·undo후redo branch·disabled state | ;  | 6.5, R3.1 |
| INTERFACE-003 카메라 마우스·view cube | Shift left/right/middle drag·wheel·cube → 회전·이동·zoom·정방향 | 현재 pick mode와 충돌 없음 | ;  | 3.6, A.4 |
| INTERFACE-004 정방향·반전·Fit | XY/YZ/XZ/Iso/180도·zoom → 정확한 camera transform | 각축 view·empty/bigmodel fit | ;  | R3.4 |
| INTERFACE-005 CAD 표시·topology edge 색 | body topology·style → solid+edge/solid/wireframe·classic/glossy; open/shared/nonmanifold 색 | edge incidence1/2/3+ fixture; style 순환 | ;  | R3.3 |
| INTERFACE-006 Mesh 표시·free edge·points | shell mesh·CAD points → solid/ghost·open shell edge 표시·points show | solid는 shellfreeedge검사 제외; actor state 보존 | ;  | R3.3 |
| INTERFACE-007 Orthographic·Perspective | projection choice → 투영 전환 | 동일 model/center 보존 | ;  | R3.3 |
| INTERFACE-008 선택 entity 타입 | Element/Node/Part/Face/Point/Surface/Edge/Solid → 타입에 맞는 selection | 각 entity ID와 pick 위치·hiddenentity case | ;  | R3.4 |
| INTERFACE-009 영역 선택·smooth face·part | rectangle/circle/lasso/PickbyFace/ByPart → 선택집합 | 35도 default·0..89 경계; face adjacency | ;  | R3.4 |
| INTERFACE-010 선택 grow | element selection → 인접 element 추가 | 분리part/edge boundary; 반복 grow | ;  | R3.4 |
| INTERFACE-011 선택 filter | face selection·washer/meshed/unmeshed filter → 조건에 맞는 faces | washer ring/hole area ratio4 및12..20; 상태변경 invalidation | ;  | R3.4 |
| INTERFACE-012 Viewport hide·isolate·show all | selection → 가시성 변경 | export/model 데이터 불변 | ;  | R3.5 |
| INTERFACE-013 Move Elements to Part | element selection·targetpart → part ownership 변경 | source/target cardblocks·groups·undo·TETRA10 거부 | ;  | R3.5 |
| INTERFACE-014 Translate·Rotate ghost preview | selection·axis·magnitude·center → preview 또는 좌표변경 | nodeID/pick center; mm/degree; cancel·undo | ;  | R3.5 |
| INTERFACE-015 선택 clipboard | face/node/element/part selection → /SURF/SEG text 또는 ID목록 | 순서·중복·face connectivity 정확 | ;  | R3.5 |
| INTERFACE-016 CAD context 메뉴 | body/face selection → properties/show/promote/delete/isolate | body 삭제·card 전환·참조 영향 비교 | ;  | R3.5, R7.4 |
| INTERFACE-017 Background·theme·lighting | 색·Dark/Light·key/fill/shininess → scene와window style | default복귀·범위; SPH size/opacity/fastpoints | ;  | R3.6, R3.7, R3.1 |
| INTERFACE-018 Viewport·window screenshot | 현재 view/window → clipboard image | 3Donly와fullwindow 구분; dpi/overlay | ;  | R3.1 |
| INTERFACE-019 Floating panel pin·float·minimize | panel상태 → 고정/부동/접힘/닫힘 | 복원·다중panel·settings유지 | ;  | 3.8, R3.11 |
| INTERFACE-020 Notes·message suppression | status·실패·질문·hiddenmessage → 시간/출처 포함 최신300notes·unread수 | 301개 ringbuffer; suppressed답 기록; 모두재표시 | ;  | R3.12 |
| INTERFACE-021 Delete impact confirmation | part/element/node 삭제 → 영향목록·기본No·details | 연결 nodes orphan만제거; group유지; 위험참조 보고 | ;  | 5.4, R3.12 |
| INTERFACE-022 Model tree search·selection sync | title/keyword/ID query → case-insensitive 필터·categoryexpand·card editor | clear복원·tree/editor 일치 | ;  | 5.1, 5.3, R5.1 |
| INTERFACE-023 Tree visibility·styles·color | part/group/body row controls → eye/colour/mesh/CAD style | group/subset cascade·rigid 전체눈; hidden자료 export | ;  | 5.2, R5.1, R5.2 |
| INTERFACE-024 Active part·component·connector tree | activepart·AddComponent·rename → 새 element 귀속·빈item·connector이름 | active bold; type/part ownership; showallconnectors | ;  | R5.2 |
| INTERFACE-025 Mesh Controls tree | new/edit/delete/doubleclick recipe → face recipe와설정복원 | recipe selection·삭제·save/reopen | ; BBEID | 5.5, R5.2 |

### 카드 편집·참조·함수 곡선 (17)

의존성: model, deck, cards, report. 카드별 baseline→한 필드 변경→export→Starter readback→undo/redo를 수행한다. 원본의 미검증 필드는 따로 표시한다.

| ID / 기능 | 원본 입력 → 문서상 출력 | 비교·수용 기준 | 설정·제한 / 추가 차단 | 매뉴얼 |
|---|---|---|---|---|
| CARDS-001 카드 신규 생성·version gate | category·keyword·deck version → 허용 카드·고유ID·/BEGIN2026 default | 중복ID/없는keyword/구버전 field; 전체 카드 목록 수집 | ; BCARDS | 6.4, R5.2 |
| CARDS-002 검증된 form·원문 text 전환 | 완전/부분/미검증 card → 검증필드form·rulertext·unproven색 | 부분 text edit byte 보존; Form이 unproven값 훼손안함 | ; BCARDS | 6.3, R6.1 |
| CARDS-003 Keyword line·scalar field 편집 | ID·numeric·string → 카드값·serialized 위치 | 공백/음수/지수/overflow; Starter가 같은값읽음 | ; BCARDS | 6.2, R6.2 |
| CARDS-004 Enum·blank default 구분 | 선택형field·blank원문 → wordedchoices·원래blank유지 | 단순열람시 첫 choice가 저장되지 않음; /IMPVEL explicit choice | ; BCARDS | 6.2, R6.2 |
| CARDS-005 동적 field·tooltip | Sflag/N_funct 등 조건·fieldhover → 조건별 field 가시성·뜻/단위 | 숨긴field 원본보존; schema/version 조건행렬 | ; BCARDS | 6.2, 6.6, R6.2 |
| CARDS-006 참조 type filter·inline 열람 | 참조field·모델card목록 → 해당 타입 ID/title 목록·참조card 펼침 | 0/500/501건 fallback; node/element는 typedID | ;  | 6.2, R6.2 |
| CARDS-007 반복 line 추가·삭제 | curve/list row → 행추가/삭제 | 순서·Undo·반복count동기 | ;  | R6.2 |
| CARDS-008 대형 data table·View All | nodes/elements/group의 >500행 → 처음500·전체 read-only searchable창 | 전체count·search·읽기전용 | ;  | R6.2 |
| CARDS-009 MAT/PROP type 변경 | 같은family새type → 유지/유실 preview·ID/title 보존 | cancel무변경; loss사유; oneUndo | ; BCARDS | R6.1, R6.4 |
| CARDS-010 Material failure/EOS 부착 | material·FAIL/EOS type → 연관 추가card | materialID link·supportedcard gate | ; BCARDS | R6.1 |
| CARDS-011 Item↔PART 전환 | CAD item·/PART → part 생성/원item복귀 | 기존part중복방지; geometry/ID/title참조 | ;  | R6.2, R7.4 |
| CARDS-012 Function XY table·paste | /FUNCT·Excel 두column clipboard → 수정 curve points | 순서·숫자format·invalidrow 처리 | ;  | R6.3 |
| CARDS-013 Function Excel import | Excelfile → XYpoints·plot | sheet/column/blank/type 오류; unit임의변환없음 | ;  | R6.3 |
| CARDS-014 Function plot·point drag | XY table·drag → refreshplot·movedpoints | Done/SaveClose·Undo·interpolation fixture | ;  | R6.3 |
| CARDS-015 이미지 plot digitizer | plotimage·축별2calibrationpoints·curveclicks → data좌표 points | 선형axis계산·UndoLastPoint·Done전card무변경 | ;  | R6.3 |
| CARDS-016 지원 카드/필드 전수 acceptance 확장 | 원본 Card support 전체목록·version·fieldcount → keyword×version×field 검증matrix | 정상원본에서목록확보; scalar/list/conditional/blank round-trip 전수 | 현시점 정확한 카드수·field수 미확정; BCARDS | 1.2, 15.3 |
| CARDS-017 공개 미지원 material law text 보존 | LAW19/25/28/5/JWL/46/62/69/79/121/XIA 등 기존deck → text로open; 신규form 목록에서제외 | unknowncard byte보존; older-version LAW2 gate | 원본 P547; 누락기능으로 은폐하지 않음; BCARDS,BUPSTREAM | 15.5 |

### 그룹·세트·서브셋 (8)

의존성: model, deck, cards, view. 작은 node/element/part fixture로 membership·참조·삭제/merge 전후와 exported group을 비교한다.

| ID / 기능 | 원본 입력 → 문서상 출력 | 비교·수용 기준 | 설정·제한 / 추가 차단 | 매뉴얼 |
|---|---|---|---|---|
| GROUPS-001 GRNOD/NODE 명시목록 | nodeIDs·3D node selection → nodegroup membership | 없는ID거부·AddSelection·ClearAll | ;  | 11.1, 11.2 |
| GROUPS-002 GRNOD/PART 부분별 노드 | partIDs → part-based nodegroup | 타입필터·없는part거부 | ;  | 11.1 |
| GROUPS-003 GRSHEL/SHEL shell목록 | shellIDs → shellgroup | 잘못된elementkind·ID거부 | ;  | 11.1 |
| GROUPS-004 SURF/PART 부분별 surface | partIDs → partsurfacecard | 실제part 참조·export | ;  | 11.1 |
| GROUPS-005 SURF/SEG 선택 faces | elementface nodes·3Dfaces → 명시segment surface | nodeorder·duplicate·clear/undo | ;  | 11.1, 11.2 |
| GROUPS-006 기타 group/LINE raw보존 | GRBRIC/LINE/기타 deckgroups → text열람·보존 | 미지원form을값추정안함 | ; BCARDS | 11.1 |
| GROUPS-007 SUBSET assembly visibility | PART subsetIDs → assembly별 hide/show/isolate | 전체member와 export불변 | ;  | 11.3 |
| GROUPS-008 Mesh 편집 뒤 group 정합 | node merge·elementdelete → 대체node참조·삭제member제거·빈group유지 | contact필수empty 경고·undo복구 | ;  | 11.4 |

### CAD 준비·중립면·위상 (20)

의존성: model, cad, mid, view. 평판·절곡·rib/boss·draft·가변두께·hole CAD 집합에 각 작업을 적용하여 shape validity·면적·두께·연결·미생성 영역을 비교한다.

| ID / 기능 | 원본 입력 → 문서상 출력 | 비교·수용 기준 | 설정·제한 / 추가 차단 | 매뉴얼 |
|---|---|---|---|---|
| CAD-001 STEP·IGES 다중 import | 여러 STEP/IGES files → body/item·CAD tessellation | 단위/assembly/body/face identity; mixed 실패 | ;  | 7.1, R4.2 |
| CAD-002 Import Sewing·tolerance | loosefaces·sew on/off → 연결shell·한body 유지 | 0.00001 default; gap범위 안/밖; solidvalidity | ;  | 7.1, R4.2 |
| CAD-003 Import General Fuse imprint | 서로접촉body → 공유경계 imprint geometry | 접촉 line/face에 공통node mesh; cancel/error | ;  | 7.1, R4.2 |
| CAD-004 Viewport quality CAD tessellation | Fast/Balanced/Fine → 0.5/0.2/0.05mm 표시정밀도 | 수치 CAD·exportgeometry는동일; 곡률오차 | ;  | R4.2 |
| CAD-005 Midsurface 평판·절곡·rib/boss | thin-wall solid → shell용 mid geometry | flat/bend/rib/boss/draft/stepthickness coverage·distance·junction | ; BSOURCE,BNUMERIC | 7.2, R7.1 |
| CAD-006 Midsurface background·Stop | body·Extract/Stop → 진행상태·result 또는중단 | UI응답·Stop후부분model무변경; 재실행 | ;  | R7.1 |
| CAD-007 Midsurface new/replace·undo | 생성mode·sourcebody → 새item 또는source대체 | solid유지모드·oneUndo·opacity5..50% | ;  | R7.1 |
| CAD-008 두께 측정·그룹·PART/PROP | wall thickness·step → rounded median별PART+shellPROP·bodySUBSET | 0.10mm default; unknownthickness0·materialblank; group별face귀속 | ; BSOURCE,BNUMERIC | 7.2, R7.1 |
| CAD-009 중립면 미생성/미연결 region 보고 | partial/invalid extraction → leftout orange·notjoined magenta·name/reason/area/location | row선택camera·showtoggle; 실패영역 coverage 숨기지않음 | ;  | R7.1 |
| CAD-010 Trim plane 정의 | origin/normal 또는3HUDpoints → 절단plane·trimmedbody | collinear/zeronormal거부; All/singlebody | ;  | 7.3, R7.2 |
| CAD-011 Trim flat face 정의 | picked planarface → faceplane과cut | 곡면거부·previewplane·cancel | ;  | 7.3, R7.2 |
| CAD-012 Heal face-soup verdict | imported topology → adjustedfreeedge비율·gate·log | threshold0.01..0.50/default0.10; 이미healed/mid 입력경로 | ;  | 7.4, R7.3 |
| CAD-013 Graduated sewing·overlap fragment | loosefaces·advancedoptions → 치유body 또는failurelog | 세밀tolerance부터시도·BOPAlgo overlap option·Proceed/Cancel | ;  | R7.3 |
| CAD-014 Chamfer projected hole repair | mid의거친holeoutline → 정확한circle hole | diameter·center·원주·인접face 영향 | ; BSOURCE,BNUMERIC | R7.3 |
| CAD-015 Hole fragment consolidation | hole주변fragmentfaces → hole크기유지·smallface정리 | 면적·holecount·washer전후 topology | ; BSOURCE,BNUMERIC | R7.3 |
| CAD-016 CAD properties·promote | ID/name/color/visibility/style → body설정·/PART 연계 | IDread-only·기존part 재사용; no duplicate | ;  | R7.4 |
| CAD-017 Washer 단일 | holeedgeclick·offset → annularface partition | width0.01..500/default3; hole크기유지·actualmeshring | ; BSOURCE,BNUMERIC | R9.10 |
| CAD-018 Washer 다중 scan·exclude·apply | body·diameter4..10·padding3 → hole목록·선택적annularfaces | CtrlL/R exclusion·loosefragment거부·인접washer 충돌 | ; BSOURCE,BNUMERIC | R9.10 |
| CAD-019 Defeature 단일 hole | body·diameterrange·onehole → hole없는재구성face | exactlyone선택·원래외곽유지·Undo | ; BSOURCE | R9.11 |
| CAD-020 Defeature diameter 배치 | body·range0.5..12·excludedholes → 선택hole제거 | range/body변경시scan무효화·CtrlL/R inclusion | ; BSOURCE | R9.11 |

### 표면 메시·시드·레시피 (16)

의존성: model, cad, surface, quality, view. 동일 STEP/face selection/size/seed를 처리하고 coverage·연결·요소종류·품질·ID·취소/undo를 비교한다.

| ID / 기능 | 원본 입력 → 문서상 출력 | 비교·수용 기준 | 설정·제한 / 추가 차단 | 매뉴얼 |
|---|---|---|---|---|
| SURFACE-001 CAD face 선택·mesh recipe | faces·globalsettings → 재사용가능recipe·preview대상 | body/face identity·기존recipe edit | ; BBEID | 8.1, R8.1 |
| SURFACE-002 Global size·growth | size5·growth1.25 → targetsize/growth 반영 mesh | growth1.05..2.0; 작은edge/곡률case | ; BNUMERIC | 8.2, R8.1 |
| SURFACE-003 Tri-Only | CADfaces·tri선택 → 삼각shell mesh | face coverage·sharednodes·signedarea | ; BSOURCE,BNUMERIC | 8.2, R8.1 |
| SURFACE-004 Quad-Dom | CADfaces·quad-dominant → quad+필요tri mesh | quad비율·seam·quality·structuredeligiblefaces | ; BSOURCE,BNUMERIC | 8.2, 8.6, R8.1 |
| SURFACE-005 Quad-Only 명시적 잔여tri | CADfaces·quad-only → 가능한quad·불가위치일부tri | tri잔여count 공개·incompleteface·품질 | ; BSOURCE,BNUMERIC | 8.2, 8.6, R8.1 |
| SURFACE-006 Structured face 처리 | seed된 3/4-sided/washer/strip surfaces → structured/quad mesh후공유경계 | oppositeedgecount·bias·transition·매끄러운연결 | ; BSOURCE,BNUMERIC | 8.6 |
| SURFACE-007 Edge seed count 편집 | previewedge·N → nodecount변경·remesh | click/rightclick/drag·sharededge전파·acceptedneighbor | ;  | 8.3, R8.1 |
| SURFACE-008 Edge bias grading | 선택edge·bias0.05..20 → 편향node spacing | 1 균등·방향reverse·극단bias 실패보고 | ; BNUMERIC | R8.1 |
| SURFACE-009 Seed clear 계약 | seedlist·Clear → 목록clear; 원본은edgecount유지 | P422 기록; 목록과수치mesh 분리 | 원본 제한을 개선할지는 명시적 호환결정; BUPSTREAM | R8.1, 15.5 |
| SURFACE-010 Preview·dirty setting·Cancel | faces+settings → 임시mesh·repreview필요표시 | modelgraph불변; 설정변경stalepreview accept방지 | ;  | 8.3, R8.1 |
| SURFACE-011 Preview Stop·timeout prompt | 장시간worker → unfinisheddiscard·worker재생성 | Keepwaiting/Stop/suppress; 다음preview정상 | ;  | R8.1, R3.12 |
| SURFACE-012 기존 mesh 교체 prompt | reopened/다른toolmesh body → replace consent·preview·accept후교체 | oldnodes unused만삭제·Cancel유지·Undo전체복구 | ;  | R8.1 |
| SURFACE-013 Remesh reference gate | 직접node/elementrefs·sharedbody nodes → 구체거부사유·무변경 | RBE2/BCgroup/accelerometer/elementgroup·partref 허용 | P642;  | 15.5, R8.1 |
| SURFACE-014 Accept·Accept→Reselect | validpreview → shellcards·part귀속·후검사 | 원자적commit·계속선택·Undo/redo·group/ID | ;  | 8.4, R8.1 |
| SURFACE-015 NO MESH·incomplete face 보고 | 미생성faces·invalid/sliver → namedfaces·warnings·viewmarkers | zeroareaface 분리; silentdrop없음 | ;  | 8.4, 15.5 |
| SURFACE-016 메셔 unavailable 설명 | backendloadfail → 원인표시·mesh불가 | 다른mesher 결과를 원본으로 위장하지않음 | ;  | R8.1 |

### 메시 품질·시간간격 (24)

의존성: model, quality, view. 정형·왜곡·퇴화·역전 shell/tetra를 손계산·공개 solver·원본에 대조하고 bands/시간단위/화면 필터를 확인한다.

| ID / 기능 | 원본 입력 → 문서상 출력 | 비교·수용 기준 | 설정·제한 / 추가 차단 | 매뉴얼 |
|---|---|---|---|---|
| QUALITY-001 2D·3D scope와 preview 선택 | model shells/tetras·openpreview → 선택tab의metric·3Dpreview 우선 | 2D edit자동갱신·3D수동Refresh; CADhide/close복원 | ;  | R8.2 |
| QUALITY-002 QI·PASS·STATUS·fail 집계 | 각element의각metric → worstbandscore평균·passshare·failcount | 100/85/65/45/25/0 band; QI90/75/60/45 threshold; fail있으면Cleanup이하 | ; BNUMERIC | R8.2 |
| QUALITY-003 Histogram·range filter | metric·range → bandcount/share·범위밖hide | 경계값·NaN/degenerate·3Douterface 렌더 | ;  | R8.2 |
| QUALITY-004 2D shortest edge | shellmesh → 최단edge(mm) | 실제edge최소; pass/fail에영향없음 | ;  | R8.2 |
| QUALITY-005 2D material 기반 time step | 각partmaterial·shellgeometry·units → elementdt·LAW1/2외 estimate표시 | Starter readback·PROP/VOID gray·단위행렬 | ; BNUMERIC,BFIXTURE | R8.2 |
| QUALITY-006 Time step fallback material | 미할당part·rho/E/nu/thickness → 패널물성에의한계산; card생성없음 | 양수·nu[0,0.5) validation; invalid은oldvalue; unitunknown표시 | ;  | R8.2 |
| QUALITY-007 3D timestep target·mass estimate | tetra·targetdt → belowtargetcount·추가mass추정·minID | Solver massscaling 대조; targetunset/invalid | ; BNUMERIC | R8.2 |
| QUALITY-008 Worst·10 smallest 탐색 | 선택metric·dt → 최악tetra/10개dt camera·highlight | ties·10미만·empty | ;  | R8.2 |
| QUALITY-009 2D 지표 Aspect Ratio | 정형/왜곡/퇴화 shell fixture → element별 Aspect Ratio와 qualityband | 명시수식 손계산·원본값·threshold 비교; tri/quad 적용범위 | metric별 별도 fixture; BNUMERIC | R8.2 |
| QUALITY-010 2D 지표 Skew | 정형/왜곡/퇴화 shell fixture → element별 Skew와 qualityband | 명시수식 손계산·원본값·threshold 비교; tri/quad 적용범위 | metric별 별도 fixture; BNUMERIC | R8.2 |
| QUALITY-011 2D 지표 Warpage | 정형/왜곡/퇴화 shell fixture → element별 Warpage와 qualityband | 명시수식 손계산·원본값·threshold 비교; tri/quad 적용범위 | metric별 별도 fixture; BNUMERIC | R8.2 |
| QUALITY-012 2D 지표 Taper | 정형/왜곡/퇴화 shell fixture → element별 Taper와 qualityband | 명시수식 손계산·원본값·threshold 비교; tri/quad 적용범위 | metric별 별도 fixture; BNUMERIC | R8.2 |
| QUALITY-013 2D 지표 Quad Min Angle | 정형/왜곡/퇴화 shell fixture → element별 Quad Min Angle와 qualityband | 명시수식 손계산·원본값·threshold 비교; tri/quad 적용범위 | metric별 별도 fixture; BNUMERIC | R8.2 |
| QUALITY-014 2D 지표 Quad Max Angle | 정형/왜곡/퇴화 shell fixture → element별 Quad Max Angle와 qualityband | 명시수식 손계산·원본값·threshold 비교; tri/quad 적용범위 | metric별 별도 fixture; BNUMERIC | R8.2 |
| QUALITY-015 2D 지표 Tri Min Angle | 정형/왜곡/퇴화 shell fixture → element별 Tri Min Angle와 qualityband | 명시수식 손계산·원본값·threshold 비교; tri/quad 적용범위 | metric별 별도 fixture; BNUMERIC | R8.2 |
| QUALITY-016 2D 지표 Tri Max Angle | 정형/왜곡/퇴화 shell fixture → element별 Tri Max Angle와 qualityband | 명시수식 손계산·원본값·threshold 비교; tri/quad 적용범위 | metric별 별도 fixture; BNUMERIC | R8.2 |
| QUALITY-017 2D 지표 Jacobian Gauss | 정형/왜곡/퇴화 shell fixture → element별 Jacobian Gauss와 qualityband | 명시수식 손계산·원본값·threshold 비교; tri/quad 적용범위 | metric별 별도 fixture; BNUMERIC | R8.2 |
| QUALITY-018 2D 지표 Jacobian Corner | 정형/왜곡/퇴화 shell fixture → element별 Jacobian Corner와 qualityband | 명시수식 손계산·원본값·threshold 비교; tri/quad 적용범위 | metric별 별도 fixture; BNUMERIC | R8.2 |
| QUALITY-019 3D 지표 Aspect Ratio | 정형/왜곡/역전 tetra fixture → element별 Aspect Ratio와 qualityband | 명시수식 손계산·원본값·threshold 비교; signed volume/units | metric별 별도 fixture; BNUMERIC | R8.2 |
| QUALITY-020 3D 지표 Volume | 정형/왜곡/역전 tetra fixture → element별 Volume와 qualityband | 명시수식 손계산·원본값·threshold 비교; signed volume/units | metric별 별도 fixture; BNUMERIC | R8.2 |
| QUALITY-021 3D 지표 Min Dihedral | 정형/왜곡/역전 tetra fixture → element별 Min Dihedral와 qualityband | 명시수식 손계산·원본값·threshold 비교; signed volume/units | metric별 별도 fixture; BNUMERIC | R8.2 |
| QUALITY-022 3D 지표 Max Dihedral | 정형/왜곡/역전 tetra fixture → element별 Max Dihedral와 qualityband | 명시수식 손계산·원본값·threshold 비교; signed volume/units | metric별 별도 fixture; BNUMERIC | R8.2 |
| QUALITY-023 3D 지표 Collapse | 정형/왜곡/역전 tetra fixture → element별 Collapse와 qualityband | 명시수식 손계산·원본값·threshold 비교; signed volume/units | metric별 별도 fixture; BNUMERIC | R8.2 |
| QUALITY-024 3D 지표 Time Step | 정형/왜곡/역전 tetra fixture → element별 Time Step와 qualityband | 명시수식 손계산·원본값·threshold 비교; signed volume/units | metric별 별도 fixture; BNUMERIC | R8.2 |

### 체적 메시·문제 진단·수리 (25)

의존성: model, tetra, quality, view. 닫힌/열린/교차/중복/얇은 shell fixture로 사전검사→수리→preview→accept/undo를 비교한다.

| ID / 기능 | 원본 입력 → 문서상 출력 | 비교·수용 기준 | 설정·제한 / 추가 차단 | 매뉴얼 |
|---|---|---|---|---|
| TETRA-001 Body·Elements fill selection | body 또는 shellselection → closedsolid별대상목록 | single Free·multibody Pro; 선택/신규size reset | ;  | 8.7, R8.3 |
| TETRA-002 Interior size·growth·coarsening | mean/typedsize·growth1.05..2 → fine 또는coarser interior mesh | typedsize가전영역고정; thinpart finefallback명시 | ; BNUMERIC | 8.7, R8.3 |
| TETRA-003 Standard fill | closedtri/quad shell·settings → TETRA4 preview | surfaceconformity·volume·regions·positivevolume | ; BNUMERIC | R8.3 |
| TETRA-004 Fast fill eligibility·fallback | triangularfine/no-typed-size shell → fastfill 또는이유있는standardfallback | coarser/typedsize시disable·선호복귀·part별fallback | ; BSOURCE,BNUMERIC | R8.3 |
| TETRA-005 Inside improvement·reduced passes | standardtetra·improve toggle → 품질개선mesh | off일때passesdisable; boundary고정·시간/품질실측 | ; BNUMERIC | R8.3 |
| TETRA-006 Shell 보존·제거 및 tetra part | keep-shell·Active/Own/New → mixedpart 또는shell삭제·new3d_mesh_N | 각solid1part·mat/propblank·node/ID참조 | ;  | R8.3 |
| TETRA-007 Shell 문제 목록 탐색 | 오류shell → 종류별count·location·Prev/Next/Zoom | 수리후갱신·fullrecheck·진행차단의정확성 | ;  | 8.7, R8.3 |
| TETRA-008 Shell inward body flip | flippedbody·Flip → 전체shell orientation반전 | 자동원본변경없음·explicitundo | ;  | R8.3 |
| TETRA-009 Poor quad split 수리 | 문제quad → 2tri | 문제위치별수리·Undo·동일surface | ;  | R8.3 |
| TETRA-010 T-junction split at node | edge상node·element → conforming subdivision | 연결/면적/ID·Undo | ;  | R8.3 |
| TETRA-011 Preview·3D quality·accept/cancel | successfulfill → temporarytetra→commit 또는discard | oneUndo; preview중model변경시무효; outerfaces | ;  | R8.3 |
| TETRA-012 혼합 part의 shell만 삭제 | shell+solidpart → 그partshell만제거 | 다른part/tetra보존·save/reopen동작; tri/quad undo단위 | 원본P673;  | 8.7, 15.5 |
| TETRA-013 사전 진단: Open edges | 단일오류를심은 shell fixture → Open edges 위치·count·block | 오류없는대조군 falsepositive없음; block은mesh생성없음; warn은이유와예상dt | 각진단 독립 fixture; BNUMERIC | 8.7 |
| TETRA-014 사전 진단: T-junctions | 단일오류를심은 shell fixture → T-junctions 위치·count·block | 오류없는대조군 falsepositive없음; block은mesh생성없음; warn은이유와예상dt | 각진단 독립 fixture; BNUMERIC | 8.7 |
| TETRA-015 사전 진단: Crossing elements | 단일오류를심은 shell fixture → Crossing elements 위치·count·block | 오류없는대조군 falsepositive없음; block은mesh생성없음; warn은이유와예상dt | 각진단 독립 fixture; BNUMERIC | 8.7 |
| TETRA-016 사전 진단: Bodies crossing | 단일오류를심은 shell fixture → Bodies crossing 위치·count·block | 오류없는대조군 falsepositive없음; block은mesh생성없음; warn은이유와예상dt | 각진단 독립 fixture; BNUMERIC | 8.7 |
| TETRA-017 사전 진단: Flaps (edge incidence>=3) | 단일오류를심은 shell fixture → Flaps (edge incidence>=3) 위치·count·block | 오류없는대조군 falsepositive없음; block은mesh생성없음; warn은이유와예상dt | 각진단 독립 fixture; BNUMERIC | 8.7 |
| TETRA-018 사전 진단: Unjoined coincident nodes | 단일오류를심은 shell fixture → Unjoined coincident nodes 위치·count·block | 오류없는대조군 falsepositive없음; block은mesh생성없음; warn은이유와예상dt | 각진단 독립 fixture; BNUMERIC | 8.7 |
| TETRA-019 사전 진단: Flat elements | 단일오류를심은 shell fixture → Flat elements 위치·count·block | 오류없는대조군 falsepositive없음; block은mesh생성없음; warn은이유와예상dt | 각진단 독립 fixture; BNUMERIC | 8.7 |
| TETRA-020 사전 진단: Repeated elements | 단일오류를심은 shell fixture → Repeated elements 위치·count·block | 오류없는대조군 falsepositive없음; block은mesh생성없음; warn은이유와예상dt | 각진단 독립 fixture; BNUMERIC | 8.7 |
| TETRA-021 사전 진단: Poor quads | 단일오류를심은 shell fixture → Poor quads 위치·count·block | 오류없는대조군 falsepositive없음; block은mesh생성없음; warn은이유와예상dt | 각진단 독립 fixture; BNUMERIC | 8.7 |
| TETRA-022 사전 진단: Empty body | 단일오류를심은 shell fixture → Empty body 위치·count·block | 오류없는대조군 falsepositive없음; block은mesh생성없음; warn은이유와예상dt | 각진단 독립 fixture; BNUMERIC | 8.7 |
| TETRA-023 사전 진단: No volume | 단일오류를심은 shell fixture → No volume 위치·count·block | 오류없는대조군 falsepositive없음; block은mesh생성없음; warn은이유와예상dt | 각진단 독립 fixture; BNUMERIC | 8.7 |
| TETRA-024 사전 진단: Flipped normals | 단일오류를심은 shell fixture → Flipped normals 위치·count·warn | 오류없는대조군 falsepositive없음; block은mesh생성없음; warn은이유와예상dt | 각진단 독립 fixture; BNUMERIC | 8.7 |
| TETRA-025 사전 진단: Poor surface elements | 단일오류를심은 shell fixture → Poor surface elements 위치·count·warn | 오류없는대조군 falsepositive없음; block은mesh생성없음; warn은이유와예상dt | 각진단 독립 fixture; BNUMERIC | 8.7 |

### 노드·요소 편집·모핑 (25)

의존성: model, cad, surface, quality, view. 작은 명시적 mesh와 degenerate case에 작업 후 좌표/연결/그룹·ID·undo·pick 상태를 비교한다.

| ID / 기능 | 원본 입력 → 문서상 출력 | 비교·수용 기준 | 설정·제한 / 추가 차단 | 매뉴얼 |
|---|---|---|---|---|
| EDIT-001 편집 panel pick·needs·report 상태 | mode·pickrows·Tab/Esc → 활성row·Applygate·reporthistory | mode별picktype; 이전panel숨겨도설정유지; Escclear | ;  | R9.0 |
| EDIT-002 Node XYZ 생성 | xyz → loosenode | 좌표/ID·기존node중복 tolerance0.001·allowduplicates | ;  | R9.1 |
| EDIT-003 3 nodes/points 원 중심 생성 | 세node 또는세point → circumcenternode | 비공선해석값·collinear거부·duplicateguard | ;  | R9.1 |
| EDIT-004 2 nodes/points 사이 노드 생성 | 두endpoint·N1..999 → 양끝제외균등nodes | n/(N+1) 위치·N경계·zero-length | ;  | R9.1 |
| EDIT-005 Node Equivalence scope·preview | checkedparts·tolerance → merge후보표시 | 다른part 제외·left/right/box selection·preview무변경 | ;  | R9.2 |
| EDIT-006 Nearest-pair node merge | tolerance이내nodes → nearest-first 병합·element/group참조갱신 | 3개cluster·ties·survivorID·Undo | ; BSOURCE,BNUMERIC | R9.2 |
| EDIT-007 Thin-wall 보호 | 가까운oppositesurfaces → 두께방향nodes병합방지 | wallthickness<tolerance case·off명시적비교 | ; BSOURCE,BNUMERIC | R9.2 |
| EDIT-008 Short-edge remove·cascade | threshold·collapsedmesh → flat요소제거·cascadecollapse | 10%size default·이동2×threshold상한·connectivity | ; BSOURCE,BNUMERIC | R9.2 |
| EDIT-009 Node drag 평면·normal | selectednodes·mouse·holdN → plane/normal motion·releasecommit | drag중model불변·oneUndo·다중node변위 | ;  | R9.3, A.3 |
| EDIT-010 Edge-on drag 거부 | ill-conditionedcamera → 이동중지·이유표시 | view전환후계속; extremejump없음 | ;  | R9.3 |
| EDIT-011 Merge-on-release·midpoint | dragtarget·M/C → targetID 유지merge 또는midpoint | local size약30%·zoom독립·groupreferences | ;  | R9.3, A.3 |
| EDIT-012 Morph dome·cone | drag·shape·fade1..10 → 주변meshfade field | anchor/movednode·boundary continuity·part분리·Undo | ; BSOURCE,BNUMERIC | R9.3 |
| EDIT-013 Morph distance·rings | rings1..30·measuremode → 거리/adjacency기반변위 | Rings1 anchoronly·Rings5 ring1..4; meshsize invariance 비교 | merge/midpoint off; BSOURCE,BNUMERIC | R9.3 |
| EDIT-014 Node align line | 2node/pointline·targetnodes·skipwithin → 수직투영된좌표 | 선상좌표보존·균등화안함·degenerateline | ;  | R9.4 |
| EDIT-015 Node project plane | 3node/pointplane·targets → projectednodes·skipcount | Shortest/Normal/Direction·평행miss·Undo | ;  | R9.5 |
| EDIT-016 Node project CAD face | CADface·targets·margin·direction → face상좌표·outsidecount | finiteface hit·margin경계·후속move에서binding없음 | ;  | R9.5 |
| EDIT-017 Combine two tris | edge공유2tri → onequad | 비tri/미공유거부·area/winding/part·Undo | ;  | R9.6 |
| EDIT-018 Split quad diagonal | quad·pickedcorner → two triangles | 반대corner동일diagonal·비quad거부·groups·Undo | ;  | R9.7 |
| EDIT-019 Element Fill ordered paths | 두node runs·pathmode → 경계node그대로gap mesh | mesh-edge path확장·single-nodefan·twistedinput | ;  | R9.8 |
| EDIT-020 Element Fill preview·seeds·flip | size·joiningN2..9999·flipset2 → preview count·worstangle·recomputedmesh | click/rightclick/drag seeds·orientation·cancelpicks유지 | ; BSOURCE,BNUMERIC | R9.8 |
| EDIT-021 Element Fill accept·check | validpreview → newmesh·후검사 | boundarynodeexact·oneUndo·ID/groups | ;  | R9.8 |
| EDIT-022 Shell normals propagation | seed shell → 연결shell을seed방향정렬 | component한정·nonorientablecase·flippedcount·Undo | ;  | R9.9 |
| EDIT-023 Shell backside 시각화 | normals panel open → backyellow/frontpartcolor | 곡면여러시점·close시복원 | ;  | R9.9 |
| EDIT-024 Delete·orphan·group cascade | selectedpart/element/node → 일관된model graph | unusednodes만삭제·emptygroup존속·referencerepair·Undo | ;  | 9.1, 5.4 |
| EDIT-025 TETRA10 개별 편집 거부 | TETRA10 delete/split/merge/move-to-part → 거부·무변경 | wholecard handling과구분; node-ref검사P184기록 | 원본P243/P184; BUPSTREAM | 15.5 |

### 1D·MPC·볼트·리벳 (10)

의존성: model, cards, cad, view, solver. 노드·단일/다중 plate hole fixture로 생성 card graph와 DOF·물성·부품 연결을 검증하고 Starter로 읽는다.

| ID / 기능 | 원본 입력 → 문서상 출력 | 비교·수용 기준 | 설정·제한 / 추가 차단 | 매뉴얼 |
|---|---|---|---|---|
| CONNECTORS-001 1D Beam·Truss·Spring 생성 | 2nodes·optionalorientationnode·type → BEAM/TRUSS/SPRING element | 중복/없는node·orientation·oneUndo | ;  | R10.0, R10.1 |
| CONNECTORS-002 1D 기존/new PART/PROP/MAT | compatiblepart/property·newLAW1 → 참조완결cardgraph | 타입필터·blank필수값은Create불가 | ;  | R10.1 |
| CONNECTORS-003 Beam·Truss section 값 | Area/Iyy/Izz/Ixx·rho/E/nu → TYPE3/TYPE2·LAW1 | 단위·양수·Starterreadback | ; BCARDS | R10.1 |
| CONNECTORS-004 Axial·6DOF spring 값 | TYPE4/TYPE13·mass/inertia/Ks → springproperty | 음수stiffness거부·zero-default설명·6DOF성분 | ; BCARDS | R10.1 |
| CONNECTORS-005 RBE2 수동·평균 main node | independent 또는dependent평균·DOF → 새node(optional)+group+/RBE2 | mean좌표·TX..RZ·dependent명단·rigid요소 | ;  | R10.2 |
| CONNECTORS-006 RBE3 weighted set | reference·independentset·DOF·weight → /RBE3와groups | weight>=0.001·missinginputgate·Starterreadback | ;  | R10.3 |
| CONNECTORS-007 Bolt/rivet hole discovery | 2+parts·diam/circularity/area/axis/span → collinearholegroups·bin·span·state | Ø2..30,circ0.30,A/A15,axis10°,span0..20; falsebridge | ; BSOURCE,BNUMERIC | R10.4 |
| CONNECTORS-008 Bolt group 선택·UNMSH skip | discoveredgroups·checkbox → 선택group별연결·unmeshedwarning | 일부hole미mesh·all/none·빈결과 | ;  | R10.4 |
| CONNECTORS-009 Bolt rigid spiders·shank | RBE2spider·RBE2/RBE3rigidshank → holecenter와spider·센터연결 | holeedge node귀속·part이름{bin}·대량confirmation | ;  | R10.4 |
| CONNECTORS-010 Bolt 미지원 spring/beam/truss·RBE3spider | 비활성spider/unsupportedshank → disable 또는Apply사유거부 | 누락material/property로silentfallback없음 | 원본 자체 미구현 선택지; BUPSTREAM | R10.4 |

### 결과 읽기·컨투어·애니메이션 (22)

의존성: model, results, view. 공개 solver 결과와 계산값이 알려진 OP2/FEM fixture로 ID·field·시간·표시값·필터·callout을 비교한다.

| ID / 기능 | 원본 입력 → 문서상 출력 | 비교·수용 기준 | 설정·제한 / 추가 차단 | 매뉴얼 |
|---|---|---|---|---|
| RESULTS-001 OpenRadioss animation load | A001/A002… series → timeframes·mesh·fields | frame순서/누락·node/elementID·unit | ; BFIXTURE | 13.1, R13.0 |
| RESULTS-002 Nastran OP2+FEM load | .op2와.fem → static/modal/PSD cases·fields | modal/PSD단일case·missingFEM·종류별field | ; BFIXTURE | 13.1, R13.0 |
| RESULTS-003 Remove·Clear·panel Apply/Hide/Clear | 현재results/panelstate → removeclose·clearcolours/filters/arrows·deform유지 | Hide설정유지·Cleardefault·model불변 | ;  | R13.0 |
| RESULTS-004 Time playback·cache | multi-frame·FPS1..99 → step/play/pause/reverse/loop/slider | frameindex/time일치·cacheon/off값동일·memory | ;  | R13.0 |
| RESULTS-005 Static/modal animation | loadcase·steps2..100 → 가상frame animation | 실제runframes와구분·phase·선택 | ;  | R13.0 |
| RESULTS-006 Envelope load cases | 여러staticcases → 최악값조합 | modal/PSD는단일; extrema정의·provenance | ; BNUMERIC | R5.1 |
| RESULTS-007 Result family·component·shell fibre | availablefield·component·top/bottom/mid/max → 선택값field | TopZ2/BottomZ1/Mid·Max 계산·missingcomponent | ; BNUMERIC | R13.0 |
| RESULTS-008 Nodal averaging derived 표시 | elementresult·toggle → averagednodalfield·DERIVED label | 불연속material/part경계·원본value와분리 | ; BNUMERIC | R13.0 |
| RESULTS-009 Contour part mask·range | parts·auto/manualminmax → chosenfieldcolours·unchosen灰/partcolor | min/maxoutlier·clamp·all/none/pick | ;  | R13.1 |
| RESULTS-010 Colormap·bands·legend | Shaevich/Rainbow/Turbo/Viridis/CoolWarm/Gray/Safety → continuous/discrete bands | default9·Safety낮음빨강·colorbar범위 | ;  | R13.1 |
| RESULTS-011 Threshold inside/outside | keepminmax·outside toggle → elementmask | range경계·fullrange·contour조합 | ;  | R13.2 |
| RESULTS-012 Material strengths 입력 | isotropic/orthotropictension/compression/shear·mappedfield → material별strength 저장·safetyfactorfield | 필수강도gate·compression0=tension·45/shear변환 | ; BNUMERIC | R13.3 |
| RESULTS-013 Vector displacement·reaction | vectorfield·axis/resultant → 방향별/합벡터arrows | XYZ·nodeID·원값legend·componentcolours | ;  | R13.4 |
| RESULTS-014 Vector scale·labels | 1/10/100/auto·uniform·largestN → arrows/labels/context | 5%modelnormal·N<=200·labelsize·scale가원값변경안함 | ;  | R13.4 |
| RESULTS-015 Deform scale·axes·wireframe | displacement·axis/scalefactor → warpedshape·undeformedoutline | normal5%model; true-displacement숫자와구분 | ;  | R13.5 |
| RESULTS-016 Section half-space·slab | normal·position·flip·width → clipview/plane | X/Y/Z/임의vector·middle·width10%·modeldata불변 | ;  | R13.6 |
| RESULTS-017 Erosion show/hide/ghost·counts | elementfailureoverframes → visibility·firsttime/countperpart | 0/first/lastframe·ghost색·IDmapping | ;  | R13.7 |
| RESULTS-018 Probe click·ID ambiguity | Node/Element click 또는ID → calloutposition/values | kind별동일ID선택·remove·hidekeeps/clearremoves | ;  | R13.8 |
| RESULTS-019 Probe style·number format | fontsize8..40·format·color/background/frame → formattedcallouts | invalidformat 처리·value정확·movingframe갱신 | ;  | R13.8 |
| RESULTS-020 Info pin/unpin | model/selection → viewportsummary | selection변경·pin/close·counts | ;  | R13.9 |
| RESULTS-021 Legend typography·provenance | font/style/title/ticks/notation → legend·HUD | ticks2..15·decimals0..8·titleoverride/reset·provenancehide | ;  | R13.10 |
| RESULTS-022 Results tree isolation·material button | resultspart → isolate toggles·strengthpanel | 결과part와material ID일치 | ;  | R5.1 |

### 시간이력·수학·통계·내보내기 (21)

의존성: history, results, view, report. 상수/선형/사인·불균일 time grid fixture와 실제 T01을 이용해 값/단위/보간/연산/PNG/CSV를 비교한다.

| ID / 기능 | 원본 입력 → 문서상 출력 | 비교·수용 기준 | 설정·제한 / 추가 차단 | 매뉴얼 |
|---|---|---|---|---|
| HISTORY-001 T01/T02/T03 읽기·solver converter | animation인접 또는chosenTHfile → curvecollection 또는읽기실패사유 | converter없음/거부·solverfolder변경후retry | ; BFIXTURE | 17.1, R17.1 |
| HISTORY-002 Curve tree·search·object checkbox | rigid/section/node/part/global/other curves → 그룹count·선택plot | 객체전체선택·namefilter·unlabelledTHINTER 명시 | ;  | 17.2, R17.1 |
| HISTORY-003 3D node/part picking | node/part click → Picked-in-3D curves·defaultDX | 해당 ID만·중복selection·3D↔plot | ;  | 17.3, R17.1 |
| HISTORY-004 Curve remove·legend toggle | selectedcurve·legendclick → plot제외/숨김 | 원자료불변·색/legendstate | ;  | R17.1, R17.2 |
| HISTORY-005 Derivative·integral | curve·d/dt/∫dt → derivedcurve | 상수/선형/사인·불균일grid·경계값 | ; BNUMERIC | 17.6, R17.1 |
| HISTORY-006 Scale·offset·display units | factor/offset·time/length/force/energy units → 표시변환curve | file불변·compoundoperation순서·CSV와plot일치 | ;  | R17.1 |
| HISTORY-007 X-vs-Y·extensometer x difference | time/curve/curve-minus-curve x → parametricplot | timealign·delta nodes·x가curve면framejump없음 | ; BNUMERIC | 17.6, R17.1 |
| HISTORY-008 My curves arithmetic | A+B/A-B/A×B/A×number → namedderivedcurve | add/sub 같은quantity만·timegrid 보간·units | ; BNUMERIC | 17.7, R17.2 |
| HISTORY-009 Plot styling·titles·peak label | legendname/color/linewidth/style/markers/titles → configuredplot | 0.5..6·maxlabeltime/value·reset | ;  | R17.2 |
| HISTORY-010 Box zoom·pan·back·reset | mouse/navigation → axislimits/history | resettypedrangeclear·zoomhistory | ;  | R17.2 |
| HISTORY-011 Typed ranges·Fit Y | xmin<xmax,ymin<ymax → visiblewindow·yfit | invalidorder거부·visiblex내points만 | ;  | R17.2 |
| HISTORY-012 Log axes validation | logx/logy → logplot 또는사유거부 | visiblezero/negative거부 | ;  | R17.2 |
| HISTORY-013 Legend placement·grid | 4corner/outside/hidden·grid → plotlayout | 클립/overlap·그림export | ;  | R17.2 |
| HISTORY-014 Frame marker·plot-to-frame | timeclick·3Dframe → nearestframejump·verticalmarker | zoom/pan/cursor/probe mode면jump없음 | ;  | 17.4, R17.2 |
| HISTORY-015 Extrema·two cursor delta | curves·two times → max/min과차이 | 불균일samples·range경계·tie | ;  | 17.4, R17.2 |
| HISTORY-016 Point probe·clear | curvepointclick → nearestrecorded x/y/name label | 선형보간statistics와구분; clearall | ;  | 17.5, R17.2 |
| HISTORY-017 Statistics·value-at-x | visiblecurvewindow·queryx → extrema/location·linearvalue·timeweightedmean | 부분구간적분/평균 손계산·visible첫끝sample | ; BNUMERIC | 17.8, R17.2 |
| HISTORY-018 Statistics clipboard | statistics table → copiedtable | 표시값·행/열·단위 | ;  | R17.2 |
| HISTORY-019 Plot clipboard·PNG export | picture size → image | shown/1200×800/1920×1080/3000×2000·labels/legend | ;  | 17.9, R17.2 |
| HISTORY-020 Drawn curves CSV export | 현재plot transformedcurves → 숫자CSV | 연산·단위·scale·offset 모두반영·actualdisplay값 | ;  | 17.9, R17.2 |
| HISTORY-021 Solver impulse→force 처리 | force-history의solver저장quantity → 실제force곡선 | T01 converter·timebase로 impulse변환·수치fixture | ; BNUMERIC | 16.4 |

### 섬유 재료·배향·비선형·solver export (19)

의존성: model, fibre, cards, solver, view. 0/45/90도 시험곡선과 3D/Dual Domain Moldflow fixture로 보정·매핑·axes·LAW93/파손카드·방향별 solver 곡선을 비교한다.

| ID / 기능 | 원본 입력 → 문서상 출력 | 비교·수용 기준 | 설정·제한 / 추가 차단 | 매뉴얼 |
|---|---|---|---|---|
| FIBRE-001 Fibre step wizard·state | Part→Material→Orientation→Export → required/recommended/optional·completionstars | nextgate·cancel·minimize/reopen보존 | ;  | 14.2, R14.0 |
| FIBRE-002 단일 fibre part 선택·solid gate | TETRA4/TETRA10/BRICK part → 선택part작업·다른partghost | mixedshell/PENTA6거부·하나만선택 | ;  | 14.3, R14.1, 15.5 |
| FIBRE-003 Material library 공유·confidence | calibratedmaterial선택 → part연계·Usedby·confidence | 여러part공유·edit영향·librarypersistence | ; BSOURCE | 14.4, R14.2 |
| FIBRE-004 새 material 입력·metadata | matrixfamily·glass/carbon·wt%·moisture/temp → calibrationinput | 12matrix종류·wt10..50·moisture기본없음·temprequired | ;  | R14.2 |
| FIBRE-005 0/45/90 curve import | engineering strain-stressfiles → 측정curve·calibrationinput | 0필수·45shear·90crossflow; percent/fraction명시·TRUEinput오류위험표시 | ; BNUMERIC,BFIXTURE | R14.2 |
| FIBRE-006 Specimen·strainmeasurement 보정 | plate/dogbone·extensometer/crosshead·Eref → 보정strain·calibration | 측정법unknown·Eref유무·단위·기준fixture | ; BSOURCE,BNUMERIC | R14.2 |
| FIBRE-007 재료 보정·추정곡선·confidence | 1/2/3curves·matrixE·offaxisyield·alignmentlimit → fittedmaterial·measured/predictedcurves | holdout0/45/90·nonlinearity·onecurve과대예측경고 | ; BSOURCE,BNUMERIC,BFIXTURE | R14.2 |
| FIBRE-008 Moldflow mesh PAT import | partstudy .pat → mapping source mesh | 좌표/unit/topology·solid/DD구분 | ; BFIXTURE | R14.3 |
| FIBRE-009 Orientation XML 3D·DD layers | tensor 또는layer XML → orientationfield | 대칭·trace·positive tensor·layeraxis·잘못된ID | ; BSOURCE,BNUMERIC | R14.3 |
| FIBRE-010 Analysis log·process metadata | Moldflow log → fibre studysettings | 없음허용·parse오류·공정조건source | ;  | R14.3 |
| FIBRE-011 Map orientation onto target | sourcefield·targetsolidmesh → element별orientation·matchedshare | 정확matching/neighbourfill/unmatched분리·nearest오할당 | ; BSOURCE,BNUMERIC | R14.3 |
| FIBRE-012 Mapping details·unmatched fallback | partialcoverage → matched/flaggedfill/deckmaterial counts | 전체합=targetcount·fallbackprovenance | ;  | R14.3 |
| FIBRE-013 Fibre line visualization | mappedtensor·length/density → principalorientationlines·alignmentcolor | signambiguity·1..8×·1/20..1faces | ; BNUMERIC | R14.3, R14.5 |
| FIBRE-014 Weld line visualization·limits | weldresult → meetinganglecolour·strengthfactor표시 | 135°이상meldgray·없으면disable·export에factor미반영 | 원본display-only; BUPSTREAM | R14.3 |
| FIBRE-015 Model-level fibre export | 모든fibreparts·folder → 별도solverdeck·원model불변 | LAW93/group·elementaxes·최저confidence전파 | ; BSOURCE,BNUMERIC,BCARDS | R14.4 |
| FIBRE-016 Failure model export | failurecalibratedmaterial → /FAIL/ORTHBIQUAD | materialref·방향/축·값Starterreadback | ; BSOURCE,BNUMERIC,BCARDS | R14.4 |
| FIBRE-017 Fibre export TH 제약 | /TH/NODE 또는/TH/RBODY 포함 → 원본export거부 | reason·무변경·다른TH종류경계 | 원본P612; BUPSTREAM | 15.5 |
| FIBRE-018 Nonlinear design check 전체흐름 | calibratedmaterial·mappedpart·solverloads → 비선형check결과 | 정확UI/API·solver과정 관찰필요; secant module후보와대조 | reference에세부control없음; BUNDOC,BSOURCE,BNUMERIC | 1.3, 14.10 |
| FIBRE-019 Fibre tutorial·검증 재현 | one/twogateplate·tensilebars·측정값 → orientation별stressstrain·failurecomparison | 원본claim재주장아님; fixture별오차/단위/설정기록 | ; BFIXTURE,BNUMERIC | 14.8, 14.9 |

### 해석 실행·감시·제어 (12)

의존성: deck, solver, platform. 짧은 정상/Starter 실패/Engine 실패/중단 fixture를 실제 solver로 실행하고 상태·로그·command·출력·시간제한을 비교한다.

| ID / 기능 | 원본 입력 → 문서상 출력 | 비교·수용 기준 | 설정·제한 / 추가 차단 | 매뉴얼 |
|---|---|---|---|---|
| RUN-001 Run 설정·persist | folder·threads·np·extraargs → 다음run기억·유효실행설정 | threads1..cores/defaulthalf·MPI없으면np1 | ;  | 18.1, R18.1 |
| RUN-002 Export→Starter→Engine pipeline | 현재model·Run → exportcheck후Starter,성공시에Engine | Starter오류면Engine미실행·workingdir·exactargs | ; BFIXTURE | 18.1, R18.1 |
| RUN-003 Progress·live engineering metrics | solverlogs → phase/progress·dtlimiter·energy/mass·work | Engine실제값·표시갱신·아직없으면dash | ; BFIXTURE | 18.2, R18.1 |
| RUN-004 Log·완료·결과 연결 | runstdout/listings·resultfiles → 로그·종료상태·resultloading흐름 | normal/error/emptyoutput·filepartial·재시작 | ; BFIXTURE | 18.2 |
| RUN-005 Stop cleanly | 진행Engine·STOP → 다음check종료·restartfile | 최대10cycle계약비교·runstate | ; BFIXTURE | 18.3, R18.1 |
| RUN-006 Kill | 진행Engine·KILL → restart없이종료 | Forceend와구분·cancelstate | ; BFIXTURE | 18.3, R18.1 |
| RUN-007 Force end | 무응답solver → process tree즉시종료 | child MPIprocess 정리·UI복구 | ; BFIXTURE | 18.3, R18.1 |
| RUN-008 Animation now | ANIMcommand → 진행중새animation | 다음checkfile·run계속 | ; BFIXTURE | 18.3, R18.1 |
| RUN-009 Restart file now | RFILEcommand → 진행중restartfile | 완료쓰기·filetimestamp·run계속 | ; BFIXTURE | 18.3, R18.1 |
| RUN-010 Output file now | OUTPcommand → 진행중outputfile | 다음check·run계속 | ; BFIXTURE | 18.3, R18.1 |
| RUN-011 Windows path encoding fallback | old-codepage불가run/folder/name → 사유·safe-run-folder 버튼 | 공백/accent허용·CJK/키릴/히브리경로; 원model위치보존 | 원본C:\BeidPrep_runs 대응 독립경로;  | R18.1, 15.5 |
| RUN-012 Claude solver 권한·한도 | enable·maxthreads·maxminutes → 선택한도내run | 기본off/30min·초과time중단·np/extraargsuseronly | ;  | 18.4, R18.2 |

### Claude 연동·명령·승인·보고서 (26)

의존성: automation, model, cards, solver, results, history, report. 동일 request를 read level×write mode×busy/idle 조합으로 보내고 응답·변경·undo·파일 경계·로그를 확인한다.

| ID / 기능 | 원본 입력 → 문서상 출력 | 비교·수용 기준 | 설정·제한 / 추가 차단 | 매뉴얼 |
|---|---|---|---|---|
| AUTOMATION-001 Connect·Disconnect·등록 | localclient·Connect/AddtoClaudeCode → localhostsession·새key·등록command/log | disconnectkey삭제·클라이언트설정확인·copyline | ;  | 16.1, R16.1 |
| AUTOMATION-002 Read levels | KeepLocal/Structure/Full → 모드별redactedresponses | title/names도Structure에서만·Full값/screenshot; path/code/trace마스킹 | ;  | 16.2, R16.1 |
| AUTOMATION-003 Write modes·approvalbar | readonly/ask/free·mutationrequest → 거부/approve/reject/즉시change | 매startreadonly·approveoneUndo·reject무변경 | ;  | 16.3, R16.2 |
| AUTOMATION-004 Working·template folder 경계 | userchosenfolders → 허용files·read-onlytemplates | folder미지정/하위경로 traversal/외부path거부; 자동folder전환없음 | ;  | R16.1, 16.5 |
| AUTOMATION-005 Auto-connect·session defaults | startoption·persistedsettings → 연결복원·권한상태 | readonly시작과autoconnect문구충돌 원본확인필요 | ;  | R16.1 |
| AUTOMATION-006 Request validation·busy gate·log | unknown/outofrange/busyrequests → 사전거부·매requestlog | modal/mousedrag/job중queue안함·onechangeatonce | ;  | 16.5 |
| AUTOMATION-007 Card value provenance·atomic readback | fieldvalues+document/user출처 → 검증후card·값readback | source없는값거부·누락valueblank·부분실패전체undo | ;  | 16.3, 16.4 |
| AUTOMATION-008 Describe model·list parts/cards | filters·pagination → filename/count/ID/title·parts200page | Structuregate·전체pagination·folder비공개 | ;  | 16.4 |
| AUTOMATION-009 Read card·describe CAD | card/body/faceID → cardvalues 또는body/face metadata | Fullcard·StructureCAD·invalidID | ;  | 16.4 |
| AUTOMATION-010 Visibility·camera actions | show/hide/onlyparts·namedview/fit → viewstate변경 | KeepLocal가능·model무변경 | ;  | 16.4 |
| AUTOMATION-011 Capture 3D picture | 현재scene → app자체렌더image | Full만·다른window/desktop포함안함 | ;  | 16.4 |
| AUTOMATION-012 Select nodes by place | spatialcondition → node selection/highlight | axisrange·tolerance·Structurelevel | ;  | 16.4 |
| AUTOMATION-013 List allowed files | chosenfolder → filename/size/type | KeepLocal·folder경로은닉·경계 | ;  | 16.4 |
| AUTOMATION-014 Search·describe card types | query/keyword → top5설명·fieldmeaning/unit/choices/defaultknowledge | 세션100검색/100types한도·rawlayout비공개 | ; BCARDS | 16.4 |
| AUTOMATION-015 CAD import action | chosenfolder STEP/IGES → GUI와같은CADimport | filewrite/compute nonundo 안내·samevalidation | ;  | 16.4 |
| AUTOMATION-016 Mesh faces action | bodyfaces·settings → preview→accept·meshcheck | quality green아니면멈춤·sameGUIpath | ;  | 16.4 |
| AUTOMATION-017 Create card batch action | provenkeywords·sourcedvalues → 검증cardbatch·tree표시 | firstallvalidate·readback·oneundo·unsupported거부 | ; BCARDS | 16.4 |
| AUTOMATION-018 Assign MAT/PROP·RBE2·nodegroup action | part/selectednodes·IDs → GUI와같은graph mutation | 참조검사·DOF·source·undo | ;  | 16.4 |
| AUTOMATION-019 Export deck action | chosenfilename·model → allowedfolderdeck | requiredblank거부·regularchecks·nonundo | ;  | 16.4 |
| AUTOMATION-020 Run·status·Engine commands API | authorizedrun/command/cycle → runstate·STOP/KILL/ANIM/RFILE/OUTP | enable/thread/timecap·scheduledcycle·userargs불가 | ;  | 16.4, R18.2 |
| AUTOMATION-021 External run summary | allowedrunlistings → termination/errors/warnings/energy/masssummary | sourcevalues·missinglistings·Structuregate | ;  | 16.4 |
| AUTOMATION-022 Result series·open·fields API | seriesID/fieldquery → series metadata·loadedframes·fieldnames | Structuregate·ownfolder+modelfolder 제한 | ;  | 16.4 |
| AUTOMATION-023 Contour·frame·peak API | field/frame/time → view변경·peakvalue/unit/ID | KeepLocalview·Fullpeak·visiblemask영향 | ;  | 16.4 |
| AUTOMATION-024 History curves·values·plot API | curveIDs≤8 → names/units·values/CSV·plotimage | Structurelist/Fullvalues·THtool동일변환·8cap | ;  | 16.4 |
| AUTOMATION-025 PPTX template list·deck generation | 사용자template·titles/points/images/tables → allowedfolder.pptx | template읽기전용·changepermission·imageprovenance·PowerPoint열기검증 | ;  | 16.4 |
| AUTOMATION-026 Long action polling | CADimport/largeTH 등 → 즉시jobID·상태조회·결과 | 취소/실패/완료·중복poll·UIbusy gate | ;  | 16.4 |

### SPH 기본형상·충전·조류충돌 (14)

의존성: model, sph, cad, solver, view. 해석적 체적과 질량 fixture, 빈/열린 shape, 공개 bird 실험을 사용해 particle 위치·질량·카드·충격력/시간이력을 비교한다.

| ID / 기능 | 원본 입력 → 문서상 출력 | 비교·수용 기준 | 설정·제한 / 추가 차단 | 매뉴얼 |
|---|---|---|---|---|
| SPH-001 Box particle generation | cornernodes·edgedirection·spacing → orientedbox particles | 직교boxvolume·boundary·selectedaxis | ;  | R19.1 |
| SPH-002 Sphere particle generation | centernode·radius·spacing → sphereparticles | radius50default·containment·spacing변화수렴 | ;  | R19.1 |
| SPH-003 Cubic·Hexagonal packing·h | packing·spacing·smoothing0auto → particlelattice·h | nearestspacing·orientation·h자동정의 | ; BNUMERIC | R19.1 |
| SPH-004 Density·total mass 보존 | density 또는mass → particlemass·상대값계산 | N×mass=target; kg/mm/modelunits; emptygeneration거부 | ; BNUMERIC | R19.1 |
| SPH-005 SPH material·velocity cards | NewLAW6/existing·vXYZ → SPHproperty/material/initialvelocity | 새cardref·existingmaterial·단위/Starter | ; BCARDS | R19.1 |
| SPH-006 Closed shell fill | closedshellmesh → volume·filledparticles | open/nonmanifold거부·insidecontainment | ;  | R19.2 |
| SPH-007 Solid CAD·closed CAD surface fill | solid 또는closedCADsurface → volume·filledparticles | CADclosure·얇은부분·cavity보존 | ;  | R19.2 |
| SPH-008 Fill fraction·mass·density 연동 | 세변수중둘 → 나머지값·partialfill | 100%default·mass/volume계산·unit | ; BNUMERIC | R19.2 |
| SPH-009 Fill direction·flip·shellnodes | 2nodevector/3nodeplane·flip → 낮은끝부터fill·선택shellnode입자 | directiondegenerate·partiallevel·duplicateparticles | ;  | R19.2 |
| SPH-010 TYPE7 contact generation | impactedparts·particlepart·spacing → secondary자동contact·gap | partslist가source·3Dtoggle·missingtarget·surfacecards | ; BCARDS,BNUMERIC | R19.1 |
| SPH-011 Bird gelatin·chicken·mass·speed | birdtype·1.8kg/other·speed310 → projectileparticles·material·velocity | 종류/질량별shape·mass·speed·parameterprovenance | ; BSOURCE,BNUMERIC | R19.3 |
| SPH-012 Bird target·direction·aim | part·axis/view/flatnormal·aimnode → 첫충돌위치·angle·preview설명 | 곡면normal거부·6axis·vectorflip·occludedfirsthit | ; BNUMERIC | R19.3 |
| SPH-013 Bird advanced parameters·tested range | spacing/startgap/contactgap override → override 또는speed/mass/type변경후defaults | 방향외변경시Outside-tested-range; 숫자검증 | ; BSOURCE,BNUMERIC | R19.3 |
| SPH-014 16 NASA test deck reproduction | 빈kg-mm-msmodel·testcase → bird+rigidwall+forceoutput+runtime deck | 16case별입력/출력/force-time 비교; 모델이있으면거부 | 정확한16parameter table 추가확보; BSOURCE,BFIXTURE,BNUMERIC | R19.3, 19.6 |

### 매뉴얼 밖 모듈 후보·명세 수집 (28)

의존성: model. 모듈 존재만 근거로 후보를 유지한다. 정상 원본의 메뉴/API/입출력과 공개 명세를 먼저 관찰하고 검증 fixture를 정한다.

| ID / 기능 | 원본 입력 → 문서상 출력 | 비교·수용 기준 | 설정·제한 / 추가 차단 | 매뉴얼 |
|---|---|---|---|---|
| CANDIDATE-001 OptiStruct fibre export | mesh+fibre material → OptiStruct deck 후보 | solver 형식·UI/API 노출·카드범위 관찰 | module family: fibre_export; BUNDOC | 모듈 후보 |
| CANDIDATE-002 Radioss/OptiStruct secant 반복 | nonlinear material+loads → iterative solver/convergence 후보 | iteration/stop/convergence·unit·solver deck baseline | module family: secant_loop; BUNDOC | 모듈 후보 |
| CANDIDATE-003 Fibre calibration optimizer·stagedfit | material curves → parameterfit 후보 | 공개 수식·cost/constraints·stage별holdout | module family: fibre_material; BUNDOC | 모듈 후보 |
| CANDIDATE-004 Fibre failure·Hashin/maxstrain | orthotropic stress/strain·strength → failure index 후보 | criterion별손계산·axis회전·응력/변형률 의미 | module family: failure; BUNDOC | 모듈 후보 |
| CANDIDATE-005 Moldflow thickness layer mapping | 3D/DD/layer tensors → layer별mapped field 후보 | layerorder·weight·thickness integration | module family: moldflow; BUNDOC | 모듈 후보 |
| CANDIDATE-006 VTKHDF 결과 cache/adapter | VTK HDF data → result adapter/cache 후보 | 실제 load메뉴노출·fileversion·필드매핑 | module family: results; BUNDOC | 모듈 후보 |
| CANDIDATE-007 응력·변형률·좌표계 파생결과 | raw tensor/local axes → derived tensor field 후보 | principal/vonMises/rotation·shelllayer | module family: results; BUNDOC | 모듈 후보 |
| CANDIDATE-008 Fibre safety/failure 결과 | mappedaxes·strength·results → anisotropic failure/safety 후보 | 공식 수식·압축/인장·weld 처리 | module family: results; BUNDOC | 모듈 후보 |
| CANDIDATE-009 결과 surface extraction·element종류별 지원 | mixed solver elements → surface render/ID map 후보 | TETRA10/BRICK/PENTA/SPH/beam mapping | module family: results; BUNDOC | 모듈 후보 |
| CANDIDATE-010 Time history reader 추가 object/format | 다양한 TH object → quantity registry 후보 | 각 object의변수명/단위/impulse 규약 | module family: th_tool; BUNDOC | 모듈 후보 |
| CANDIDATE-011 고급 selection·connected region·spatial query | geometry/mesh selection → 추가 pick candidate | 실제 UI노출·occlusion·adjacency 경계 | module family: selection; BUNDOC | 모듈 후보 |
| CANDIDATE-012 로드·BC·reference symbol rendering | load/boundary/constraint cards → 3D glyph 후보 | cardtype별방향·scale·visibility·units | module family: symbols; BUNDOC | 모듈 후보 |
| CANDIDATE-013 Material/engine/element card families | templates/proof records → 전수 keyword/field/version inventory | 정상 Card support/export로 증거 수집; 카드수 현재 미정 | module family: card schema; BUNDOC | 모듈 후보 |
| CANDIDATE-014 Report PPTX template/layout/image pipeline | template·slidecontent → presentation pipeline 후보 | paragraph/table/image placement·overflow·PowerPoint readback | module family: report_deck; BUNDOC | 모듈 후보 |
| CANDIDATE-015 Native ownmesh의 세부 callable | quad_face/relax_edges/lattice 등명칭 → registration boundary만 확인 | signature/입출력/오류계약 정상원본 호출관찰; 이름만으로 알고리즘 추정금지 | module family: mesher/_ownmesh; BUNDOC | 모듈 후보 |
| CANDIDATE-016 Native fastfill의 세부 callable | closed tetra boundary → PyInit export만 확인 | 정상 API·수치계약·fallback fixture 추가 | module family: mesher/_fastfill; BUNDOC | 모듈 후보 |
| CANDIDATE-017 Q8·quadratic surface seam/display | 고차shell mesh → 고차노드경계/표시 후보 | 실제 생성/읽기/표시/편집지원 구분·중간node참조 | module family: mesh_q8_seam/mesh_quadratic_display; BUNDOC | 모듈 후보 |
| CANDIDATE-018 Thin solid·tiering | thin shell/solid·tier settings → 층상solid 처리 후보 | 노출panel/생성종류·두께/층수·방향 | module family: mesh_thin_solid/editing_panel_tiering; BUNDOC | 모듈 후보 |
| CANDIDATE-019 Pyramid transition·TETRA10 | quad shell/선형tetra → pyramid/tetra10 관련 내부기능 후보 | R8.3의공개TETRA4와분리; 실제UI/solveroutput 지원확인 | module family: mesher/tetra; BUNDOC | 모듈 후보 |
| CANDIDATE-020 Gmsh bridge·engine selector 잔존 경로 | mesh engine state → legacy/internal adapter 후보 | R8.1은BeidPrep단일engine명시; module만으로선택메뉴주장금지 | module family: gmsh_bridge/mesh_engine_select/mesh_mesher_selector; BUNDOC | 모듈 후보 |
| CANDIDATE-021 Midsurface offset 방식 | solid·offset parameters → offset-mid 경로 후보 | 자동mid와분리된UI존재/범위·형상/두께검증 | module family: cad_midsurface_offset; BUNDOC | 모듈 후보 |
| CANDIDATE-022 CAD Boolean·face rebuild 별도흐름 | body/faces → boolean/rebuilt shape 후보 | Trim/Heal내부인지독립명령인지확인; validity·facehistory | module family: cad_boolean_ops/cad_face_rebuild; BUNDOC | 모듈 후보 |
| CANDIDATE-023 Random RMS·output coordinate systems | PSD/tensor·coordinate system → RMS/좌표변환field 후보 | PSDintegration·local/global frame·units | module family: results_random_rms/results_output_systems; BUNDOC | 모듈 후보 |
| CANDIDATE-024 Rigid result warp·live result feed | rigidmotion·growingresultfiles → rigid/증분result 후보 | 완료전partialframe 처리·rigid transform·cachelock | module family: results_rigid_warp/results_live_feed; BUNDOC | 모듈 후보 |
| CANDIDATE-025 Claude heal·midsurface actions | CAD body/actionrequest → 문서밖geometry command 후보 | 정상endpoint노출·read/write gate·cancellation·sameGUIpath | module family: claude_actions_heal/claude_actions_midsurface; BUNDOC | 모듈 후보 |
| CANDIDATE-026 Claude washer·rivet actions | hole/connection request → 문서밖connector command 후보 | endpoint/parameters·approval·group/undo·실패사유 | module family: claude_actions_washers/claude_actions_rivets; BUNDOC | 모듈 후보 |
| CANDIDATE-027 Claude bird·card edit actions | bird 또는existingcard request → 문서밖build/edit command 후보 | sourcedvalues·requiredargs·atomicrollback·run권한 | module family: claude_actions_bird/claude_actions_edit_card; BUNDOC | 모듈 후보 |
| CANDIDATE-028 대형모델 memory·worker·soak 회복 | 대형CAD/mesh/result·cancel·workercrash → resource/response/회복 계약 후보 | peakRAM/time·cancel후orphanprocess·실패후재작업·장시간leak | module family: mesh_memory_guard/mesh_process_pool/soak; BUNDOC | 모듈 후보 |

## 전체 사용자 흐름

| ID | 흐름 | 단계 | 상태 |
|---|---|---|---|
| WF01 | 설치부터 첫 deck | installer→solver설정→동의→RAD+Engine+include→tree/card→.beid→export | 원본 비교 미실행 |
| WF02 | CAD부터 crash 결과 | STEP→mid필요판정→2Dmesh→PART/MAT/FAIL/PROP→BC/RBE2/contact/adaptivity→Engine→export→run→animation→TH | 원본 비교 미실행 |
| WF03 | 기존 CAD mesh 재작업 | open .beid→recipe→attachedref 검사→replace preview→accept→undo | 원본 비교 미실행 |
| WF04 | 중립면 품질·두께 관리 | thinwall→mid→leftout/notjoined검사→두께PART/PROP→mesh→unknownthickness수정→export | 원본 비교 미실행 |
| WF05 | Hole와 connector assembly | CADheal/consolidate→washers→mesh→holegroups→RBE2spider/shank→Starter | 원본 비교 미실행 |
| WF06 | 결함 shell부터 solid | shell→13종check→flip/split/Tjunction/fill수리→standard/fast tetra→3Dquality→accept | 원본 비교 미실행 |
| WF07 | 수동 mesh 개선 | qualitypanel→move/morph/equivalence/align/project/split/combine→incrementalquality→undo/redo | 원본 비교 미실행 |
| WF08 | 참조 무결성 편집 | groups/contact/BC작성→node merge/elementdelete→group갱신→exportdiagnostic→fix | 원본 비교 미실행 |
| WF09 | 타solver 모델 전환 | LS-DYNA→RADconversion→units설정→cardreview→solvercheck→results | 원본 비교 미실행 |
| WF10 | 함수 digitizing | image/Excel→calibratedXY→drag/table→FUNCT→loadcard→Starterreadback | 원본 비교 미실행 |
| WF11 | 결과 복합 탐색 | A01/OP2→case/frame→contour/threshold/deform/vectors/section/erosion→probe/screenshot | 원본 비교 미실행 |
| WF12 | 시간이력 분석·보고 | T01→object/3Dcurves→units/derivative/integral/curvearithmetic→statistics→CSV/PNG | 원본 비교 미실행 |
| WF13 | 섬유 완전 workflow | solidpart→0/45/90 calibration→PAT/XML/log mapping→fibrelines/weld→LAW93/FAILexport→directionalvalidation | 원본 비교 미실행 |
| WF14 | 섬유 비선형 design check | material/mapping→nonlinear/secant solverloop→convergence→failure/safetyreport | 원본 비교 미실행 |
| WF15 | SPH impact | shape/fill/bird→mass/material/velocity→TYPE7→run→force/energycheck | 원본 비교 미실행 |
| WF16 | 16개 bird benchmark | emptykg-mm-ms→NASAcase→generateddeck→Starter/Engine→forcehistorymetrics | 원본 비교 미실행 |
| WF17 | Claude model build | connectpolicy→folderdoc→sourcedcards/CAD/mesh→approval/readback→export→boundedrun→results→PPTX | 원본 비교 미실행 |
| WF18 | 배포/재시작/고급모델 유지 | savedadvancedmodel→다른capabilitystate→open/run/export→설정보존→uninstall | 원본 비교 미실행 |

## 성능·대규모·회복 수용 기준

Free/Pro/Pro+ 모두 범위 유지. 고난도기능·대형입력·성능·부분실패 동작을 제외한 채 전체완료로 판정하지 않는다.

- 정상입력·빈입력·잘못된타입/범위·취소·부분실패·undo/redo·재시작/저장후 재개를 해당 기능에 맞게 확인한다.
- node/element/card ID와 참조·단위·원본file provenance·선택/가시성 상태를 검사한다.
- 진행/완료/실패/취소 상태를 분리하고 결과가 없으면 성공으로 표시하지 않는다.
- 동일한 하드웨어·버전·threads·input·settings로 원본과 복제본 latency/CPU/peakRAM/outputquality를 비교한다. 기본설정이나품질을낮춰속도를맞추지않는다.
- 성능허용비율은 아직정하지않았다. 원본baseline없이동등/개선주장하지않으며 사용자요구에따른전체성능목표를미해결상태로유지한다.

| 분야 | 제안 fixture 규모 | 측정값 |
|---|---|---|
| deck IO | 1만/10만/100만 node; 중첩include 1/10/100 files | open/save/export seconds; peakRSS; byte preservation; IDs/references |
| CAD/midsurface | 1/10/100 bodies; 10/100/1000 faces; thin rib/boss/fillet/stepped/warped holdout | seconds; peakRSS; coverage; thickness/junction error; invalid/unmade counts |
| 2D mesh/seed/washer | 1만/10만/100만 elements; single/many-face sharededges; 1/10/100 holes | preview/seed latency; peakRSS; quad ratio; quality; free/hanging edges; unmeshed facecount |
| 3D mesh | 1만/10만/100만 tetra; thinwall/cavity/multiplebodies; fast/standard identicalshell | fill/improve seconds; peakRSS; volume conformity; quality/dt distribution |
| edit/quality | 1/100/10000 picked nodes; 1만/10만/100만 elements | drag FPS/input latency; releasecommit latency; incrementalquality seconds; undo bytes; unchanged unrelated parts |
| results/history | 10/100/1000 frames; 1만/10만/100만 elements; 1/8/100 curves; 1만/100만 samples | load seconds; playback FPS; cache/peakRSS; frame/field exactness; plot/CSV values |
| fibre/SPH | 1만/10만/100만 targetelements/particles; 3D/DDlayers; 1/3calibrationcurves | fit/map/generate seconds; peakRSS; coverage; mass; directionalcurve residuals; impact impulse/peak |
| stability | 100 repetitive edit/undo cycles; 10 repeated import/preview/cancel cycles; workercrash/resourceexhaustion | memorytrend; orphanprocesses; responsive cancel; save integrity; restart recovery |

위 규모는 원본 제한값이나 실측치가 아니라 비교시험 설계다. 성능 동등성은 모두 미측정이다.

## 매뉴얼·메뉴·모듈 대조

JSON의 `manual_outline_crosswalk`에는 PDF 목차 242개를 빠짐없이 넣었다. `exact_section`은 해당 절을 직접 분석한 항목, `chapter_family`는 중복 가이드/장 요약을 해당 기능군에 연결한 항목이다. 인사말·읽는 법·Part 구분·튜토리얼 설명은 기능으로 부풀리지 않았다.

R3 ribbon 그림의 Mesh에는 2D Mesh/Quality만, Model 그림에는 Fibre가 빠지지만 R3.2 설명표와 R8.3/R14는 3D Mesh/Fibre를 명시한다. 양쪽 기능을 inventory에 포함하고 실제 UI에서 확인한다.

JSON의 `module_inventory`는 별도 파일명 전수 조사와 분류 결과다. 문서에 없는 모듈 후보는 위 CANDIDATE 행으로 유지한다. 모듈 이름을 callable API나 노출 UI의 증거로 해석하지 않는다.

## 원본의 알려진 제한: 비교 fixture로 보존

원본 결함을 개선하면 호환 차이로 기록한다. 결함을 그대로 만들어야만 완료라는 뜻은 아니다. 아래는 원본 매뉴얼의 진술이며 이번에 해당 현상을 실행 재현하지 않았다.

| 원본 참조 | 요약 | PDF 쪽 |
|---|---|---|
| P15 | 최초 mesh의 collapsed/thin 요소 | 102 |
| P82 | blank enum의 화면 첫값과 실제 solver blank 의미 차이 | 104 |
| P184 | TETRA10 전용 node 참조 삭제 경고 누락 | 104 |
| P243 | TETRA10 개별 편집 거부 | 104 |
| P270 | Windows150% panel 잘림 | 106 |
| P320 | solver의 penalty/kinematic rigidwall 혼합 참조 문제 | 105 |
| P386 | 짧은 CAD edge의 needle triangle | 102 |
| P406 | Engine card 중간 blank field 직렬화 위치 오류 | 105 |
| P422 | Clear Seeds가 기존 edgecount를 되돌리지 않음 | 103 |
| P456 | 일부 dropdown의 hovered항목만 읽힘 | 102 |
| P482 | curved midsurface quad의 inverted/poor 요소 | 103 |
| P511 | washer 설정 save/reopen 미보존 | 103 |
| P519 | 중립면 추출 속도 저하 | 102 |
| P521 | 일부 faces preview 누락 | 103 |
| P526 | sharp corner collapsed 요소 | 103 |
| P537 | Starter+Engine import시 구버전 정보 유실 | 104 |
| P545 | Move to Part 별도 block 및 material 경고 누락 | 104 |
| P546 | 대형model Element Fill 지연 | 104 |
| P547 | 일부 material law 신규 form 미지원 | 104 |
| P553 | TH/INTER 변수명 var1..var6 | 105 |
| P556 | one-curve fibre calibration의 off-axis 과대예측 | 105 |
| P560 | washer 생성 보고와 실제 mesh ring 불일치 | 103 |
| P564 | acceptedmesh 인접 Quad-Only seed편집 후 collapsed 요소 | 103 |
| P569 | 중립면 invalid faces | 102 |
| P571 | 좁은 bend strip sliver | 103 |
| P574 | 공유edge 없는 CAD 접촉선 hanging nodes | 103 |
| P586 | boss내 별도 얇은 metal tube 중립면 누락 | 102 |
| P587 | 일부 stepped-thickness 형태 미검증 | 102 |
| P605 | model edge 근처 hidden node 오선택 | 104 |
| P608 | 새 IMPVEL 표시X가 명시선택 전 저장되지 않음 | 104 |
| P609 | 외부 accessibility/UI automation 연결시 응답정지 | 106 |
| P610 | material없음 export경고 중복 | 105 |
| P611 | 재open시 숨긴CAD 재표시 | 106 |
| P612 | fibre export TH/NODE·TH/RBODY 거부 | 105 |
| P613 | Element Split 후 node pick 유지 | 104 |
| P615 | fibre engineering stress 입력계약과 true stress 오입력 | 105 |
| P617 | fibre solid-only 및 mixed-element part 거부 | 105 |
| P620 | card TEXT 횡스크롤 필요 | 104 |
| P621 | rounded pocket/collar 중립면 일부 누락 | 102 |
| P623 | triangle foldover가 quality를 통과하는 사례 | 104 |
| P624 | midsurface face간 shell normal 불일치 | 104 |
| P626 | gearhousing 일부face mesh누락·seamcollapse | 102 |
| P627 | 미mesh 두께part eye가 CADface에 미적용 | 102 |
| P628 | loosenode가 앞surface에 가려짐 | 104 |
| P642 | node/element 직접참조 또는body공유nodes가 있으면remesh거부 | 103, 163 |
| P644 | solver Windows codepage 경로제약과 safe-folderfallback | 105 |
| P645 | washer옆미생성face·washer가외곽에닿는경우 | 103 |
| P646 | 복수resultoverlay playback속도 저하 | 105 |
| P650 | 강한edgebias시미생성face | 103 |
| P671 | draftedrib/boss 중립면 convention 위치편차 | 102 |
| P673 | 혼합part에서shell만삭제하는별도흐름 | 103 |
| P675 | 극박midface mesher누락 | 102 |
| P676 | fibrepanel이viewcube가림 | 106 |
| P680 | Fastfill tet수예측은standard추정 | 104 |
| P681 | Fastfill 최소dt가standard보다낮을수있음 | 103 |

## 전체 완료 판정

1. 정상 Windows 원본을 실행해 버전/edition·각 메뉴/대화상자/키보드·자동화 action 계약과 .beid fixture를 확보한다.
2. Card support 전체 keyword×version×field 목록 및 .bdat에만 존재하는 bird testcase·template 자료의 명세를 정상 UI/export 또는 공개 자료로 확보한다.
3. 모듈 후보마다 exposed / internal / legacy / vendor 분류를 실제 증거로 확정한다. filename만으로 삭제하거나 지원 기능으로 확정하지 않는다.
4. 모든 documented acceptance와 추가확정 후보의 구현·fixture·원본 비교 결과를 기록한다. 부분 prototype나 메뉴만 있는 상태는 PASS가 아니다.
5. 모든 WF01..WF18을 설치본에서 수행하고 CAD/mesh/solver/result 수치·참조·파일 호환을 비교한다.
6. 성능·품질 claim은 fixture별 hardware/version/settings/time/memory/quality를 실측한 뒤 한정한다.
7. 독립제품의 코드·UI자산·상표·license서비스를 관리하고 공개 기반 license 의무를 충족한다. 원제품의 보호 payload를 제품에 넣지 않는다.

## 산출물과 재생성

- `FULL_SCOPE.json`: 기능별 입력/출력·재현·의존성·검증 상태, 전체 목차 crosswalk, 메뉴, 제한, workflow, module inventory.
- `FULL_SCOPE.module-map.json`: 별도 조사한 배포 모듈 목록과 분류.
- `FULL_SCOPE.controls.json`: 실제 PDF의 번호/대시 control 행 label·쪽·절·연결 acceptance ID.
- `FULL_SCOPE.build.py`: PDF 텍스트/목차, 파일명 및 기존 정적 분석 요약만 사용해 보고서 생성. 원본 앱·보호 코드 실행 없음.

`python3 analysis/FULL_SCOPE.build.py`로 재생성한다. 원본 manual과 메타데이터의 SHA256은 JSON source_artifacts에 기록했다.
