# 검증 요청과 확보된 증거의 대조

2026-12-01 · 기존 요구사항과 자료를 읽은 독립 범위 감사. 이 문서는 새 메시 실행이나 제품 전체 합격 판정이 아니다.

**공개 CAD 10종 × 메시 옵션 9종만으로 기존 요청 전체를 재현했다고 말할 수 없다.** 10종은 모두 단일 솔리드이고, 이 비교는 주로 생성 API를 확인한다. 다중 부품 조립체, 중립면·두께, 실제 GUI 채택부터 저장·해석까지의 흐름, 대형 모델과 원본 대비 성능은 별도 증거가 필요하다.

이번 대조의 근거는 [프로젝트 지침](../AGENTS.md), [재구현 범위](../RECONSTRUCTION.md), [CONTROL](reconstruction/CONTROL.json), [FULL_SCOPE](reconstruction/FULL_SCOPE.json), 저장소의 구현·입력 목록·측정 자료와 복구된 요청 문맥이다. **이전 세션 대화 전체 원문을 확보해 모든 발화를 대조한 상태는 아니다.** 복구된 요청에는 엔진·하우징·가전·전자·자동차의 복잡 형상, Hex, 옵션별 이미지·성능, 객체별 책임 분리, 큰 모델의 속도·메모리와 Free/Pro/Pro+ 전체 범위가 포함된다. 원문에서 별도 지정했을 수 있는 예제명·정확한 개수는 확인되지 않았다. 따라서 임의의 예제 개수를 전체 요청의 완료 기준으로 삼지 않는다.

## 요구사항별 증거와 빈칸

| 요구 | 확보된 근거 | 현재 비교가 채우지 못하는 부분 | 다음 완료 판단에 필요한 증거 |
|---|---|---|---|
| Free/Pro/Pro+ 전체 기능, 범위·성능 축소 금지 | `FULL_SCOPE`의 18범주·347검수 항목·18작업 흐름과 `CONTROL`의 후속 구현/실행 기록 | 메시 비교는 전체 제품 검증의 일부다. 최초 목록의 `NOT_RUN`과 항목 수는 이후 구현 상태를 그대로 나타내지 않는다. | 항목별 구현·원본 비교·실제 입력·미해결 사항을 연결하고 WF01–18의 설치본 작업 흐름을 확인 |
| 다양한 실제 복잡 부품 | [10종 입력 목록](complex-meshing-inputs.json): 엔진 5, 전자 2, 로봇청소기 3; 90–1,873면, 원형 보존 | 전부 단일 솔리드. 엔진은 공개 교육/설계 모델이며 자동차 양산 부품 검증으로 일반화할 수 없다. 부분 추출을 조립체 전체로 세면 안 된다. | 아래 전체 조립체 원본을 별도군으로 측정하고 부품·배치·누락 여부 확인 |
| Tri/Quad/Tet/Hex 옵션별 비교 | 6개 표면/Tet 옵션과 3개 Hex 경로의 실행 도구; [기존 23면·구멍판·절곡 비교](meshing-options.md) | 모델마다 목표 크기 한 개만 비교하면 곡률·국부 크기·정확한 seed·얇은 벽·수렴·Fast/Standard 동일 경계 비교를 대표하지 않는다. | 같은 입력·설정을 고정한 옵션별 실제 생성물, 요소 가족, 실패 원인, 품질, 시간/RSS. 옵션 변화에 영향받는 대표 조건만 추가 |
| 복잡 중립면과 두께 | `CONTROL`: 과거 공개 436건 감사, 별도 방향 감사; [혼합 두께 자료](reconstruction/mixed-thickness-mapping-evidence.json)와 실제 BREP fixture | CAD 외피의 Tri/Quad는 중립면이 아니다. 436건 중 159는 표본 형상 일치이며 전체 추출 합격 수가 아니다. 최근 실제 부품 8건의 형상·연결·방향 차이가 남는다. | 실제 얇은 벽 부품에서 추출 면·두께·접합·법선→shell PART/PROP→저장·내보내기 확인 |
| GUI에서 쓸 수 있는 결과 | [제품 상태](reconstruction/PRODUCT_STATUS.md): Windows 공개 23면 CAD 생성·채택·Undo·재열기, 공개 6,080 Hex8 모델 저장·해석·결과 | 새 복잡 부품의 API 생성 성공은 GUI 채택 성공이 아니다. 혼합 Hex/Pyramid/Tet의 채택·프로젝트 재시작·솔버 허용은 각각 확인 필요 | 새 실제 CAD의 성공 메시를 재사용해 표시→채택→Undo/Redo→저장→새 프로세스 재열기→내보내기 |
| 좋은 메시와 수치 정확도 | [B1/B2/B3 감사](mesher-debate-and-qa-log.md)의 셀 체적·Jacobian·경계·계면 검사; 새 도구의 가족별 지표 | 생성 종료, 높은 Hex 비율, 이미지, 테스트 통과 수만으로 해석 적합성을 판단할 수 없다. | 부품별 CAD/메시 체적, 뒤집힘·퇴화, free/hanging/nonmanifold 경계, 공유면 방향·절점, 최소 품질과 불합격 수 |
| 실제 해석으로 이어지는 입력 | B3 Tet4의 실제 CCX 반력 1,000 N 제어 사례; 공개 Tutorial12 6,080 Hex8의 20 ms 실행·결과 기록 | B3 혼합 Pyramid5는 해당 솔버에서 거부됨. 별도 Hex8 성공은 Pyramid5의 native 지원이나 재료 응답 일치를 증명하지 않는다. | 생성물의 모든 실제 요소 가족을 지원하는 native 경로와 readback/질량/체적/하중·반력 검사. 미지원 가족을 지우거나 퇴화 다른 가족으로 몰래 치환하지 않음 |
| 큰 모델의 속도·메모리 | [성능 측정](meshing-performance.md): 실제 CAD 표면 62,430요소; 250,500 구조화 Quad API 기록; 50만 Quad 프리뷰 객체·100만 요소 품질 계산의 별도 측정 | 객체 구성이나 품질 계산은 그 크기의 실제 CAD 생성·표시·채택·저장 성능이 아니다. 원본과 동일 환경의 전체 비교도 미완료 | 실제 CAD의 단계별 시간·작업트리 RSS·응답성·취소·저장/복구. 10만→50만→100만 조건의 시도/한계 기록과 원본 baseline |
| 객체별 책임 분리와 유지보수 | [메시 설계](meshing-design.md): 입력·worker 수명·전략·위상·경계 제약 분리 | 클래스가 존재하는 것만으로 속도 개선이 입증되지 않는다. Python 요소별 객체·중복 복사 비용이 남음 | 새 경로가 같은 서비스·검증·취소를 사용하는지 코드 검토하고 실제 전체 흐름 메모리 측정 |
| 이미지·보고서·README, 중단 후 재개 | 기존 Git의 옵션 이미지·측정 JSON·Round5 이미지/감사 자료, 입력 URL·SHA·준비 스크립트 | 과거 측정과 새 코드의 결과, CAD 표시와 메시 표시, 로컬 존재와 원격 백업은 다르다. | 결과별 입력/코드/설정 식별자와 상태·로그·실제 배열/이미지 저장, 원격 checkpoint 확인, 복원 명령 및 미실행 작업 명시 |

`FULL_SCOPE`의 성능 축은 deck IO, CAD/중립면, 2D/3D 메시, 편집/품질, 결과/시간이력, fibre/SPH, 반복·오류 안정성까지 포함한다. 이 표에서 좁은 사례를 검증해도 나머지 요구는 남는다. 특히 436건 중립면 비교, 90조건 메시 비교, 68개 외부 도구 검토, 테스트 개수는 서로 다른 분모이며 합산한 성공률을 만들지 않는다.

## 현재 10종의 정확한 입력 범위

| 묶음 | 사례 | 면 수 | 범위 |
|---|---|---:|---|
| V6 엔진 | block / cylinder head / exhaust manifold | 380 / 172 / 90 | 각 공개 STEP 단일 솔리드 전체; 교육·설계 자료 |
| 방사형 엔진 | `16-Crankcase` / `33-Came Housing` | 141 / 223 | 전체 엔진에서 지정한 부품 정의 2개; 전체 조립체 아님 |
| Framework | 메인보드 케이스 오른쪽 하부 덮개 / Desktop PSU duct | 481 / 115 | 전자는 전체 출력용 케이스의 한 부품, 후자는 공개 단일 솔리드 전체 |
| Oomwoo 로봇청소기 | brush housing / dust bin / suction mount | 1,873 / 890 / 1,729 | 각 공개 STEP 단일 솔리드 전체 |

각 입력의 원본 출처·라이선스·선택 방식·단위·해시는 [카탈로그](complex-meshing-inputs.json)에 있다. 비교 도구의 CAD 원본 그림은 표시용 테셀레이션이고, 생성 메시나 중립면으로 표기하지 않는다. `prepared_hex`, `revolved_hex`, `hybrid_hex`에는 서로 다른 형상 전제가 있으며 조건 불충족을 성공으로 바꾸지 않는다. 조립체와 명시적 Tet fallback 옵션은 [Hex 실행 도구](../scripts/reconstruction/complex_hex_comparison.py)에 별도로 있다.

## 다운로드 없이 추가할 수 있는 전체 조립체

2026-12-01에 캐시된 아래 두 STEP을 `STEPControl_Reader`로 읽고 `TransferRoots()` 후 `OneShape()`의 **위치가 포함된 고유 TopAbs_SOLID/TopAbs_FACE**를 `TopExp.MapShapes`로 셌다. 둘 다 1개 root 전체 transfer에 성공했다. 메시 생성·형상 수리·부품 제거·재배치를 하지 않은 입력 inventory다. 읽기 성공 자체는 CAD 유효성·접촉 적합성·메시 성공 판정이 아니다.

| 원본 파일 | 크기 | 솔리드 | 면 | 추가하는 검증 범위 |
|---|---:|---:|---:|---|
| `source-cache/framework_mainboard_printable_case_full_original.step` | 2,506,868 B | 15 | 1,875 | 실제 다중 부품 케이스의 배치·부품 유지, 표면/Tet, 조립체 hybrid와 명시적 fallback |
| `source-cache/radial_engine_assembly.step` | 13,389,913 B | 266 | 10,330 | 전체 엔진 규모의 원형·계층/부품 inventory, 제한 내 생성·진행·취소와 실패 보존 |

- Framework SHA-256: `5b2a62f7a61d026548a2581c44e2f52adf5792c2d7d00796d73b4ee5aadbb1c8`
- Radial engine SHA-256: `50e2d7946e1ebed4848549798cdaefddb5c3e8fb7f4f625c06358f4a8c0aebc0`

파일명은 [다운로드 도구](../scripts/reconstruction/download_complex_mesh_inputs.py)가 사용하는 입력 디렉터리 기준이다. 두 원본은 기존 카탈로그의 `sources`에 이미 등록되어 있다. 이 추가군의 결과는 기존 10×9 비교와 별도 표에 기록한다. 266솔리드 작업의 시간·메모리 제한 도달은 실제 관측 결과로 남기며 작은 부품 추출 성공으로 대체하지 않는다.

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

1. **전체 조립체:** 위 Framework 15솔리드를 우선 사용해 Tri/Tet/조립체 hybrid와 fallback을 구분한다. 부품 수뿐 아니라 위치·누락·각 부품 체적·공유 또는 분리된 계면을 검사한다. Radial 266솔리드는 별도 규모 시험으로 유지한다.
2. **실제 메시의 전체 GUI 흐름:** 새 비교에서 성공한 복잡 공개 CAD 메시 하나를 재생성하지 않고 재사용한다. native 요소 가족·PART/MAT/PROP를 보존한 채 채택·Undo/Redo·저장·새 프로세스 재열기·내보내기를 확인한다. 혼합 가족의 미지원 solver 경로는 거부 이유까지 확인한다.
3. **중립면·가변 두께:** 현재 복잡 입력 중 얇은 벽 케이스 하나와 저장된 drafted-rib/variable-plate 제어군을 연결한다. 외피 메시 비교와 분리하고 중립면 추출 실패도 그대로 남긴다. 과거 436건을 단지 숫자를 늘리려고 전부 다시 돌리지 않는다.
4. **실제 큰 모델의 전체 비용:** 성공한 실제 CAD 하나의 해상도를 바꿔 10만부터 측정한다. 50만·100만을 향한 단계별 시간/RSS와 중단·복구 결과를 별도로 남긴다. 예산을 넘으면 그 한계가 결과이며 해당 규모를 검증 완료로 처리하지 않는다. 전 입력×전 옵션×전 크기 무차별 실행은 필요하지 않다.
5. **누락만 재실행:** 입력·설정·코드 식별자가 같은 완결 결과와 이미지/배열은 재사용한다. 새 코드의 영향을 받은 조건, 누락·손상 결과, 위에서 드러난 검증 축에만 추가 실행을 배정한다. 원본 성능 비교와 전체 기능의 미해결 항목은 계속 열어 둔다.

이 감사에서 직접 수행한 일은 문서·코드·기존 증거 검토와 두 조립체의 읽기/개수/해시 확인이다. 새 메시 benchmark, GUI 조작, 솔버 실행은 수행하지 않았다. 현재 실행 결과의 판정은 각 실행 보고서와 원시 결과가 추가될 때 갱신한다.
