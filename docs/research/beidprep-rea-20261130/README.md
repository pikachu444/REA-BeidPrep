# BeidPrep 실제 배포 파일 분석과 기능 재현 실행

2026-11-30 · 대상 BeidPrep 2.0.1-beta · Prep 출발 코드 `6e4f9e995f374434c05f73304019d7ffeec5488c`

사용자 요청은 REA(Reverse Engineer Anything)를 실제로 사용해 BeidPrep을 분석하고 유사한 전처리 기능을 구현하는 것이다. 이 기록은 홈페이지 조사만으로 작성한 가능성 평가가 아니다. 공식 설치파일을 내려받아 해시를 확인하고, 설치파일 추출과 REA 분석 명령을 실행했다. BeidPrep 자체의 Windows 프로세스는 실행하지 않았다.

## 실제로 확보한 결과

| 항목 | 관측 결과 |
|---|---|
| 공식 설치파일 | `BeidPrep_2.0.1-beta_Setup.exe`, 219,332,568 bytes |
| 공식 SHA-256 대조 | `dcb5b195b1b789f277701d454d5d1799128e322288de6875e17ebb89b5e0916f` 일치 |
| 설치파일 형식 | Inno Setup 6.7.0; innoextract 1.13.0으로 1,759개 파일 추출 |
| 본체 | 33,340,528 bytes; SHA-256 `d5bc241f5e11d7eebf67036d48b46627d9cb964c6eb9d2602d254a90304b283d` |
| REA 실행 환경 | REA 7.0.0, Node 24.22.3, Linux |
| 본체 패키징 | PyInstaller CArchive 2.1, Python 3.10, `python310.dll` |
| REA 내부 항목 검사 | 3,740개 해시 검증, 불일치 0; 3,749 occurrences는 metadata를 포함하는 별도 수치 |
| REA 추출 | 3,739개 regular files, 73,248,967 bytes. 3,740개 검사 수와 추출 파일 수를 혼동하지 않음 |
| 모핑 알고리즘 | `mesh_morph_field.pyc` 발견. 보이는 code object는 `__pyarmor__`를 호출하는 28-byte module wrapper 1개이며 중첩 함수 본문은 읽히지 않음 |
| 네이티브 메셔 | `_ownmesh.cp310-win_amd64.pyd`, `_fastfill.cp310-win_amd64.pyd` 존재 |
| 공개 코드 | 제작사의 Netgen 패치 8개 확보. 고정 upstream에 8/8 strict 적용·실제 빌드·설치·STEP 메싱 통과 |

정확한 식별자와 수치는 [findings.json](findings.json), 추가 모듈별 판정은 [기능별 분석](FEATURE_MAP_ko.md)에 둔다. REA의 `coverage: complete`는 해당 archive/래퍼 읽기의 범위이며 보호된 함수 원문이나 기능의 완전한 복원을 뜻하지 않는다. PyInstaller의 `encryption_marker_present: false`도 PyArmor 보호가 없다는 뜻이 아니다.

네이티브 `_ownmesh`도 추가 조사했다. REA의 Ghidra 준비 검사에는 통과했지만 실제 질의는 이 환경의 Unix 소켓 제한으로 실패했다. 소켓을 사용하지 않는 **Ghidra headless 정적 분석은 성공**해 함수 922개와 `quad_face`, `relax_edges` 등 문자열 8개의 참조 함수 후보를 확인했다. 등록 helper를 실제 계산 API로 단정하지 않으며 원본 수치 알고리즘 복원도 아니다. [정적 경계와 실행 증거](native/native_ANALYSIS_ko.md)에 성공·실패를 구분해 남겼다.

## 구현 경로

원본 분석에서 읽힌 사실과 자체 설계는 분리한다. 공개된 Netgen 수정은 해당 라이선스와 버전을 보존해 재사용 가능성을 검증하고, 보호된 제품 로직은 관찰 가능한 입출력과 공개 수치 방법을 기준으로 자체 구현한다. 업체의 카드 템플릿·아이콘·보호된 payload는 제품 코드나 이 저장소에 넣지 않는다.

첫 사용자 작업은 **선택한 쉘 절점 이동 → 연결된 주변 쉘의 점진적 모핑 → 품질·조건 영향 미리보기 → 적용 → Undo/Redo → 작업문서 저장·재열기**다. 기존 Prep의 절점 이동·명령·저장 경계를 재사용한다. 모핑의 기능·파일 확인은 전체 BeidPrep 재현, Windows 드래그 조작, 모든 요소·CAD 형상 검증과 별개다.

## 구현·검증된 첫 결과

Qt 메뉴 **Mesh → Move nodes / shell morph…**에서 기능을 실행한다. [사용법](../../usage.md#shell-node-morph)과 [코어](../../../src/caelab_prep/cae_core/morph.py)를 함께 제공한다. 관련 7개 테스트 파일은 작성자 **109 passed**, 별도 검토자 **109 passed**다. 동일 검사의 재실행이므로 두 수를 합산하지 않는다. 독립 수치 fixture 15건은 모핑의 quad 품질과 기존 정책 유지를 검증한다.

| 실제 입력/작업 | 확인한 결과 |
|---|---|
| 200×200 mm 판 400 quad + 같은 위치의 분리 quad 1개 | 445절점·401요소; 두 seed에 ΔZ=1 mm, Rings=5, Fade=1.25, Dome |
| 좌표 변경 | 81절점 이동, 100요소 품질검사; 최소 projected scaled Jacobian 0.9997594319 |
| 모델 경계 | 공유 PART 절점과 반대 PART, 분리된 겹침 요소 고정; BEAM 방향절점 고정은 별도 회귀 |
| 문서 수명주기 | Preview 무변경 → 한 Undo/Redo → 저장·새 Python 프로세스 재열기 좌표 일치 |
| native 출력 | stale 검토 상태에서 출력 차단 → 명시 재연결 → RAD 내보내기·재해석 좌표 일치 |
| GUI | 실제 PySide6 6.12.0 Linux offscreen 위젯 조작·캡처; Windows/드래그 비교 아님 |

![저장 후 다시 연 실제 좌표의 모핑 전후. Z방향 표시만 40배 확대](morph-before-after.png)

[입력 프로젝트](morph-demo/before.caeprep), [편집 후 프로젝트](morph-demo/after-reviewed.caeprep), [검토 전 출력 차단 프로젝트](morph-demo/after-stale.caeprep), [Qt 실제 화면](morph-demo/qt-morph-preview.png), [결과 요약](morph-demo/result.compact.json)을 저장했다. 그림은 두 프로젝트를 다시 열어 얻은 좌표이며 제품 스크린샷으로 대신 제시한 것이 아니다. 입력·출력 RAD도 같은 예제 폴더에 있다.

```text
python -m pytest tests/test_morph_field.py tests/test_morph_quad_quality.py tests/test_node_morph.py tests/test_node_morph_ui.py tests/test_mesh_edit_candidates.py tests/test_node_moves.py tests/test_node_moves_ui.py -q
python scripts/research/render_morph_evidence.py docs/research/beidprep-rea-20261130/morph-demo/before.caeprep docs/research/beidprep-rea-20261130/morph-demo/after-reviewed.caeprep <output.png>
```

그림 재생성은 별도 Matplotlib/NumPy가 필요하다. 제품 모핑 코어는 이 시각화 패키지에 의존하지 않는다.

## 공개 Netgen을 실제로 빌드한 결과

고정 upstream `96e5682f…`에 공개 패치 8개를 적용하고 독립 prefix로 빌드·설치했다. 동일한 STEP 두 개를 읽는 실제 실행은 아래와 같다. 외부 소스·바이너리 대신 [소스 lock, 재현 스크립트, 입력 STEP, 실제 mesh와 검사 결과](netgen-lab/README.md)를 보관한다.

| 실행 | 구멍 난 판 절점 / Tri3 | 상자 절점 / Tet4 |
|---|---:|---:|
| Netgen 6.2.2608 wheel baseline | 351 / 616 | 261 / 824 |
| 공개 8패치 직접 빌드, threads=1 | 350 / 614 | 242 / 714 |
| 공개 8패치 직접 빌드, threads=2 | 350 / 614 | 242 / 714 |

판의 닫힌 경계 2개·구멍 보존·양의 면적, 상자의 양의 체적·총 체적 1000 mm³·경계면 일치를 확인했다. 패치 빌드의 thread 1/2 출력은 이 두 형상에서 byte-identical이다. baseline과 patched 결과는 서로 다르며 패치 하나의 효과나 원제품 동등성으로 해석하지 않는다. 사용 OCC는 7.8.1로 제작사 공개 환경 7.7.2와 다르다. **Prep의 Netgen adapter·GUI 연결은 아직 구현하지 않았다.** 재실행 wrapper는 새 경로의 fetch·hash·baseline·configure까지 검증했고, 기존 성공 빌드와 중복되는 전체 재컴파일은 반복하지 않았다.

### 모핑에서 확인한 동작과 자체 결정

공식 설치파일에 동봉된 2.0.1-beta 매뉴얼 p65/p175를 직접 읽었다.

| 제어 | 매뉴얼에서 확인한 의미 | 이번 구현의 범위/차이 |
|---|---|---|
| Rings | 1–30, 기본 5; 1은 선택 절점만, 5는 주변 1–4층 이동 | 같은 쉘 요소의 절점 사이 최단 hop 수(quad 대각 포함); 경계에서 변위 0 |
| Fade | 기본 1.25, 1보다 크고 최대 10; 높으면 빠르게 감소 | 자체 감쇠식의 지수/감쇠 계수로 사용; 원제품 공식 복원 아님 |
| Shape | Dome은 부드러운 봉우리, Cone은 날카로운 봉우리 | 자체 수치식과 경계 조건을 사용; 정확한 원제품 수치 일치 미확인 |
| Measured by | Distance 또는 Rings | Distance는 명시 물리 반경과 연결 edge 길이를 사용. 원제품의 거리 정규화 정의는 미확보 |
| 선택 절점 | 선택한 절점이 함께 이동 | 동일 delta를 적용하며 다중 seed 최단거리 사용 |
| 모핑 중 merge | 원제품에서 merge/midpoint 꺼짐 | 모핑은 좌표만 변경; merge와 별개 |
| 실행 조작 | 원제품은 drag/release | Prep는 기존 좌표 편집의 preview/apply 경로에 연결; drag 동등성 미구현 |

## 전체 재현 순서와 완료 조건

이번 모핑 하나로 전체 요구를 닫지 않는다. 순서별 산출물은 실제 파일·동작·비교 결과다. 다른 원제품·Windows 비교에 대한 기존 N 행도 유지한다.

| 순서 | 범위 | 실행할 작업 | 다음 단계로 넘어갈 기준 |
|---|---|---|---|
| 0 | 원본 식별·REA 조사 | 고정 installer hash, archive 추출, 핵심 pyc/native 경계 확인 | 재실행 가능한 명령·증거와 읽히지 않은 로직 구분 — 수행 |
| 1 | 쉘 모핑 | 공용 감쇠 field, part/연결 경계, 단위, quality preview, Undo/save 연결 | 서로 다른 tri/quad 입력, 경계 고정, folded/invalid 거절, 파일 재열기 — 이번 구현 |
| 2 | 기본 Netgen 경로 | 고정 upstream + 공개 패치 빌드·독립 STEP→tri/tet 수행. 다음은 Prep 후보 계약 adapter | hole plate/box 실증 완료; 추가 형상·제품 연결·실무 판정은 남음 |
| 3 | 와셔·홀 처리 | 원통 홀 인식→명시 폭/층의 CAD ring 분할→quad/tri 연결, 단일/일괄 미리보기 | 홀 반경 유지, 공통 경계 node 일치, 실패 홀 목록, 취소/Undo/재열기 |
| 4 | 중립면 1차 | 일정 두께 평면·원통 쌍, 두께 측정, offset/trim/junction 연결 | 판금·리브·보스 fixture의 면적·두께·공유 edge·gap·메시 품질; 누락면을 성공으로 처리하지 않음 |
| 5 | 중립면 확장 | draft·fillet·다중 두께·곡면; 미지원 영역 명시 | 실제 생산 CAD군에서 동일 지표 측정; BeidPrep 수치 비교 전에는 동등성 미확인 유지 |
| 6 | quad/국부 수정 | structured faces, hole rings, unstructured tri→quad, 품질 개선·국부 재메시 | ID/조건 영향 보존, 실패 요소 진단, 자동화·GUI 동일 명령, 원제품 입력 비교 |
| 7 | 카드·솔버 입력 확대 | OpenCourant/OpenRadioss 공개 reader/schema로 필요한 카드부터 구현 | 필드별 echo, 미편집 원문 보존, Starter/Engine 실제 읽기; 보호된 템플릿을 추출해 배포하지 않음 |
| 8 | 실행·결과·자동화 | Prep 독립 편집 유지, Workbench 실행 소유 경계, 결과·곡선·명령 API | 같은 입력의 실행/시간/ID/필드/단위 비교와 실제 사용자 작업. 기존 결과 기능 중복 개발 금지 |
| 9 | 고급 모듈 | SPH 일반 형상·재료 방향 매핑·파손/조류 충돌 검증 | 공개 시험과 독립 물리 검증을 확보한 기능만 추가; 업체 생성 파라미터를 자체 제품 데이터로 재배포하지 않음 |

같은 전처리기 프로젝트 안의 후속 작업이며, 새로운 웹 UI나 별도 문서 정본을 만들지 않는다. 상용 API/구독은 실행의 선행으로 두지 않는다.

## 다른 PC에서 분석 재실행

공식 [다운로드 페이지](https://beidersim.com/beidprep.html)에서 해당 설치파일을 받고, [innoextract](https://github.com/crazy-max/innoextract/releases/tag/v1.13.0)와 Node/npm을 준비한다. 다음 스크립트는 기존 설치파일을 읽으며 프로그램을 설치/실행하거나 MCP 설정을 변경하지 않는다. 결과 폴더는 이 Git 저장소 밖의 새 경로여야 한다.

```text
python scripts/research/inspect_beidprep.py <installer-path> <new-output-path> --innoextract <innoextract-path>
```

REA CLI가 이미 있으면 `--rea <rea-executable-path>`를 지정할 수 있다. 없으면 고정 `rea-agents@7.0.0`을 npx로 실행한다. 다른 버전 installer는 기본 SHA 검사에서 거절하므로 실제 공식 SHA를 별도로 확인한 뒤 `--expected-sha256`와 `--application-name`을 함께 지정해야 한다. REA 명령 실패·시간초과는 해당 stdout/stderr와 `findings.json`의 `incomplete` 상태로 남긴다.

Windows에서 직접 BeidPrep을 실행한 비교는 수행하지 않았다. 현재 자료로는 원제품 중립면·메셔의 알고리즘 동등성, 모든 GUI 동작, 수십만 요소 성능을 판정할 수 없다.

## 출처

- [REA 공식 저장소](https://github.com/morluto/rea), [Python 패키지 분석 계약](https://github.com/morluto/rea/blob/main/docs/python-packaged-applications.md)
- [BeidPrep 공식 제품·다운로드](https://beidersim.com/beidprep.html), [중립면 검증](https://beidersim.com/validation-midsurface.html), [카드 검증](https://beidersim.com/validation-cards.html)
- [BeiderSim 공개 Netgen 패치](https://github.com/BeiderSim/beidprep-netgen-patches), upstream Netgen `96e5682f6ea43ba77ba3bb2ae4bb4bd1791f506e`
