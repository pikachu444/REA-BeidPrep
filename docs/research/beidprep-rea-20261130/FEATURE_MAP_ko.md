# BeidPrep 기능 후보맵과 REA 실측 결과

확인일: 2026-11-30

## 결론

실제 배포파일에서 기능별 모듈 구성과 Python/native 경계를 확인했습니다. 다만 추가로 조사한 중립면·와셔·품질·tetra UI 5개 Python 모듈은 모두 PyArmor wrapper였습니다. 앞서 조사한 모핑까지 6개 표본에서 보이는 것은 28-byte wrapper이며 내부 알고리즘은 확보되지 않았습니다.

따라서 아래 표는 공개 기능을 구현하기 위한 후보맵입니다. 모듈 이름·공식 설명·표본 정적 분석을 근거로 작성했으며, 전체 3,721개 모듈의 내부를 복원하거나 모든 기능을 실행 검증한 결과가 아닙니다.

## 실제 실행 범위

REA 7.0.0으로 inspect-python-pyc 5회, inspect-native-exports 2회, inspect-pe-imports 2회를 추가 실행하여 총 9개 JSON 증거를 저장했습니다. 모핑 JSON 1개는 같은 작업에서 이미 생성된 증거를 함께 요약했습니다. 대상 프로그램·보호된 코드·native DLL은 실행하지 않았습니다. 보호해제·라이선스 변경·우회는 수행하지 않았습니다.

| Python 모듈 | 파일 크기 | Python | 읽힌 code object | wrapper bytecode | 내부 함수 |
|---|---:|---|---:|---:|---|
| cad_midsurface | 73,549 B | 3.10 | 1 | 28 B | 읽히지 않음 |
| editing_panel_washer | 16,406 B | 3.10 | 1 | 28 B | 읽히지 않음 |
| editing_panel_washer_batch | 16,718 B | 3.10 | 1 | 28 B | 읽히지 않음 |
| mesh_quality_check | 13,321 B | 3.10 | 1 | 28 B | 읽히지 않음 |
| tetra_fastfill_ui | 8,267 B | 3.10 | 1 | 28 B | 읽히지 않음 |
| mesh_morph_field | 17,160 B | 3.10 | 1 | 28 B | 읽히지 않음 |

모든 표본에서 `pyarmor_runtime_015536`, `__pyarmor__` 이름과 단일 module code object, nested code 없음이 관찰됐습니다. **REA의 coverage=complete는 wrapper의 marshal 구조를 전부 읽었다는 뜻이며, 보호된 payload의 알고리즘을 읽었다는 뜻이 아닙니다.** 보고서와 compact JSON에는 보호 payload나 원본 코드가 포함되지 않습니다.

| Native 모듈 | 크기 | PE 아키텍처 | Export | Import |
|---|---:|---|---|---|
| _ownmesh | 410,624 B | amd64 | PyInit__ownmesh 1개 | 9 DLL / 199 함수 |
| _fastfill | 355,840 B | amd64 | PyInit__fastfill 1개 | 10 DLL / 196 함수 |

두 native 모듈은 python310.dll과 Microsoft C/C++ runtime 등을 import합니다. 공개 export가 Python 초기화 함수 하나뿐이라는 사실은 내부 기능이 하나라는 뜻이 아닙니다. Python method registration, 호출 관계, 메시 수식은 이 표로 알 수 없습니다. 이 표의 import/export 검사에서 내부 함수는 분석하지 않았습니다. 이후 Ghidra headless로 수행한 문자열 참조·등록 경계 정적 분석은 [별도 기록](native/native_ANALYSIS_ko.md)에 있습니다. 수치 알고리즘을 복원한 결과는 아닙니다.

## 기능별 구현 후보와 필요한 검증

우선순위는 P0=모든 기능이 의존하는 데이터·검증·편집 기반, P1=일상 전처리 흐름, P2=추가 알고리즘 개발과 교정이 필요한 기능입니다. 한 분야에 P1/P2가 있으면 기본 흐름부터 구현하고 고급 자동화를 후속으로 둡니다.

| 기능·우선순위 | 읽힌 사실 | 모르는 내부 | 공개 기반·독립 구현안 | 필요한 비교시험 |
|---|---|---|---|---|
| 모델·카드·해석 실행 (P0) | 이름에 해당하는 배포 모듈 존재; 기능 구현은 미열람 | 카드별 실제 직렬화·참조 무결성·버전 처리·실행 상태기계 | 공개 OpenCourant reader·예제와 자체 solver-neutral model/command 계층 | node/element/card ID 보존, 무편집 round-trip, Starter 필드 readback, 짧은 Engine 실행 |
| 메시 편집·모핑 (P0) | 모핑 pyc의 PyArmor wrapper 관찰; 나머지는 모듈 존재 확인 | 원본 영향 반경·감쇠식·이웃 선정·품질 거부 규칙·undo 세부 계약 | 공개 UI 명세 기반 영향장과 독립 mesh command/undo 구현 | 선택점 이동, 경계 고정, 거리/인접-ring 영향, 부품 간 전파 금지, inversion·undo·ID 보존 |
| 메시 품질·연결 검사 (P0) | quality pyc의 PyArmor wrapper 관찰; 품질·연결 관련 파일 존재 | 각 품질 지표의 수식·좌표계·임계값·시간간격 추정식 | VTK/Verdict 지표 + 별도 edge incidence/연결 검사; 지표 정의를 명시 | 정사각형·정삼각형·뒤틀림·퇴화·역전 요소 손계산, 경계·비다양체 edge·중복·미연결 집합 |
| CAD 처리·중립면·두께 (P1/P2) | cad_midsurface의 PyArmor wrapper 관찰; ribmid2/ribmid2_beid 패키지 존재 | 면 pairing·rib/boss 교차 연결·가변 두께 및 실패부 판정 알고리즘 | OCCT 기본 기하연산 기반 독립 구현; 평판/일정 두께부터 확대; 범용 자동 중립면은 별도 개발 | coverage·두께오차·junction·gap·STEP round-trip, rib/boss/fillet·가변두께 holdout CAD |
| 표면·quad·structured 메시 (P1) | 메셔 패키지 40 pyc; _ownmesh는 AMD64 Python extension이며 export 1개 확인 | 독자 quad 생성·분할 선택·seam 처리·실패 fallback; export 표로 알고리즘을 알 수 없음 | 확보한 공개 Netgen+8 patches로 baseline 구성; 독립 structured/quad 생성과 patch 0004 결합 | face coverage, quad 비율, seam node 공유, seed 반영, quality·시간·메모리·실패 face 보고 |
| 와셔·구멍·볼트·리벳 (P1) | 와셔 단일/배치 panel pyc 2개 모두 PyArmor wrapper 관찰; connector 모듈 존재 | 구멍 분류·ring 폭/분할·짝짓기·connector 생성 및 실패 처리 규칙 | OCCT 원/edge 분석 + 독립 annular structured mesh + 공개 solver의 rigid/connector 카드 | 단일/다수 구멍, 가까운 구멍, chamfer·slot·원통, 부품 오연결 방지, ID/질량/카드 검증 |
| Tetra 생성·수리 (P2) | tetra UI wrapper 관찰; _fastfill AMD64 Python extension export 1개 확인 | fill 알고리즘·내부 growth·shell repair·품질/성공 판정 | 공개 Netgen tetra + 폐곡면/자기교차 입력 검사 + 독립 품질 검증 | 폐곡면·hole·self-intersection, 체적/재료영역 보존, signed volume·sliver·최소 길이·성장률 |
| 후처리·자동화·SPH/Fibre (P1/P2) | results 44·th_tool 13 pyc 및 Claude/SPH/Fibre 관련 패키지 존재; 실행/수식은 미검증 | 결과 보간·필드 의미·곡선 처리·agent API·SPH 파라미터·섬유 재료 보정식 | OpenCourant 공개 결과 변환기+VTK/PyVista; 자체 command API; 공개 물성식·실험으로 별도 모델 교정 | 컨투어/peak·노드요소 매핑·시간축 일치, API와 GUI 동등성·undo, SPH 질량·충격력, 방향별 인장 곡선 |

## 구현 순서

1. node/element/card ID와 참조 무결성, undo, 품질 지표를 먼저 고정합니다. 모핑은 공개 명세를 기반으로 독립 구현하고 원본 공식 알고리즘을 복원했다고 표시하지 않습니다.
2. CAD import → 기본 표면 mesh → 편집/washer → 카드 export → solver → 결과 읽기의 작은 실행 가능한 경로를 연결합니다.
3. 확보한 Netgen 패치 8개를 고정 upstream에서 빌드·비교하고, caller-prefilled face를 유지하는 0004를 자체 structured/quad 생성과 결합합니다. 이후 실제 빌드·STEP 메싱을 수행한 [실행 결과](netgen-lab/README.md)를 확보했습니다. 두 합성 입력의 SDK 실행과 제품 연결·원제품 동등성은 구분합니다.
4. 중립면 rib/boss 접합·가변두께, 고급 tetra, SPH/Fibre 교정은 각기 독립된 benchmark를 둡니다. 기능 버튼이 있다는 사실만으로 완료 처리하지 않습니다.
5. 동일한 공개/자체 CAD와 mesh를 정상 BeidPrep 환경에서 처리한 결과를 비교 기준으로 확보합니다. 실제 앱 출력과의 비교가 아직 없으므로 현재 대체 구현의 원제품 동등성을 주장하지 않습니다.

## 발견한 구성 범위

PYZ에서 `.pyc` 3,721개와 최상위 `.pyc` 523개를 확인했습니다. 표준 라이브러리·외부 패키지가 포함된 수이며 BeidPrep 고유 기능 개수가 아닙니다.

| 패키지 | 발견한 pyc 수 |
|---|---:|
| mesher | 40 |
| ribmid2 | 15 |
| ribmid2_beid | 11 |
| results | 44 |
| th_tool | 13 |
| beid_fibre | 6 |
| moldflow | 16 |
| fibre_material | 23 |
| fibre_export | 9 |
| report_deck | 5 |

각 분야 대표 파일의 존재는 분석 시 요약 생성 스크립트에서 모두 재확인했습니다. 그 파일들의 모든 구현을 읽었다는 뜻은 아닙니다.

## 증거와 재현

[feature_map.compact.json](feature_map.compact.json)은 모듈 hash·wrapper 관찰·PE import/export와 기능맵을 담습니다. JSON의 `evidence/...`는 분석 당시 로컬 증거 경로이며 이 저장소에 업체 파일이나 전체 추출물을 포함하지 않습니다.

[분석 재실행 스크립트](../../../scripts/research/inspect_beidprep.py)는 공식 설치파일 hash 검증 → 설치파일 추출 → REA inventory/extraction → 핵심 Python 6개 검사를 다시 실행합니다. 2026-11-30에 별도 새 출력 경로에서 끝까지 재실행해 동일 installer/app/Python hash와 3,740개 검증·불일치 0을 확인했습니다. Native import/export는 REA 7.0.0의 `inspect-native-exports`와 `inspect-pe-imports`를 사용했습니다. Python method registration/내부 native 함수는 이 단계에서 판정하지 않았습니다.

## 공개 1차 자료

- [BeidPrep 공개 기능](https://beidersim.com/beidprep.html)
- [BeidPrep 중립면 검증](https://beidersim.com/validation-midsurface.html)
- [BeidPrep 카드 검증](https://beidersim.com/validation-cards.html)
- [공개 Netgen 패치](https://github.com/BeiderSim/beidprep-netgen-patches)
- [Netgen](https://github.com/NGSolve/netgen)
- [OCCT 기하 알고리즘](https://dev.opencascade.org/doc/overview/html/occt_user_guides__modeling_algos.html): 기하 기반 구성요소이며 범용 자동 중립면 완성품으로 간주하지 않습니다.
- [VTK Mesh Quality](https://vtk.org/doc/nightly/html/classvtkMeshQuality.html): 지표별 정의와 적용 가능한 요소 유형을 확인해야 하며 원제품 지표와의 자동 동등성을 보장하지 않습니다.
- [PyVista](https://docs.pyvista.org/)
- [OpenCourant](https://github.com/OpenCourant/OpenCourant): 공개 solver와 결과 변환 기반.
- [REA pyc 검사](https://github.com/morluto/rea/blob/main/docs/python-pyc.md)
- [REA Python 패키지 검사](https://github.com/morluto/rea/blob/main/docs/python-packaged-applications.md)
