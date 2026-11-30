# Native 분석 provider 실측

확인일: 2026-11-30

## 결과

**Ghidra 12.2 정적 분석은 실제 실행에 성공했습니다. REA의 Ghidra 연결은 이 환경의 Unix-domain socket 제한으로 질의에 실패했습니다.** 준비 상태 검사 성공과 실제 질의 성공을 구분합니다.

공식 Ghidra 12.2와 Temurin JDK 25.0.5.1+2를 task 디렉터리에 설치하고 배포처의 SHA-256과 일치 확인했습니다. 시스템 기본 Java나 사용자 MCP 등록은 변경하지 않았습니다.

| 단계 | 실측 |
|---|---|
| 초기 REA inspect | provider_unavailable: Ghidra 미설정 |
| 설치 후 REA doctor --provider ghidra | healthy=true; Linux x64, native decompiler, full JDK 확인 |
| REA native search | 39.58초 후 실패. Ghidra PE import/auto-analysis는 성공했으나 bridge socket 생성 거부 |
| Ghidra headless 파일 출력 대안 | 33.38초, 반환 0, metadata JSON 생성 성공 |
| 입력 파일 | SHA-256 불변; 실행·수정 없음 |

REA 실패 로그에는 `java.net.SocketException: Operation not permitted`가 있으며 위치는 `ReaGhidraBridge.serveUnixSocket`입니다. 동일 요청 재시도나 권한 상승을 하지 않고, 네트워크·socket 연결 없이 파일로 metadata를 쓰는 제한적인 정적 분석으로 전환했습니다.

## 실제 확인한 경계

대상은 `_ownmesh.cp310-win_amd64.pyd` 410,624 B, SHA-256 `3629567a93ecbf7306ef04ff9bd64efa4473a48e4cc753507a5f4d5802ad5b7f`입니다.

Ghidra가 922개 함수와 검색 조건에 맞는 식별자 문자열 41개를 관찰했습니다. 922는 pybind/runtime 보조 함수를 포함하며 사용자 기능 수가 아닙니다. 41개는 정규식으로 제한한 목록으로 전체 문자열 목록이 아닙니다.

`PyInit__ownmesh`(0x18002fb70)는 내부 함수 0x18002fce0와 `PyModule_Create2` 등을 호출합니다. 0x18002fce0에서 여러 등록 후보 함수로 이어지는 호출이 관찰됐고 pybind11 관련 식별자도 존재합니다. 따라서 Python/C++ binding 등록 지점의 후보를 좁혔습니다. 아직 실제 Python method signature와 각 등록 포인터를 완전히 증명한 것은 아닙니다.

| 관찰된 문자열 | 문자열 주소 | 문자열을 참조하는 함수 후보 |
|---|---|---|
| relax_edges | 0x180056fb8 | 0x180012750 |
| lattice_points | 0x1800575e8 | 0x18001d3e0 |
| lattice_inside | 0x180057648 | 0x18001d5f0 |
| quad_face | 0x180057b08 | 0x180030740 |
| tet_face_check | 0x180057c68 | 0x180042910 |
| tri_area2 | 0x180057cb0 | 0x180042ac0 |
| tri_vol6 | 0x180057d18 | 0x180042c70 |
| tri_pairs | 0x180057e18 | 0x180042e30 |

위 이름은 동작·호출 가능성을 확정한 API 목록이 아닙니다. 문자열 참조 함수는 실제 계산 함수가 아니라 pybind 등록 helper일 수 있습니다. `make_quads`, `smooth_iters`, `recut_smooth`, `relax_floor` 등의 문자열도 초기화 helper에서 관찰됐지만 옵션·인자 이름일 가능성이 있어 함수 목록에 넣지 않았습니다.

## 범위와 한계

- 실행한 것은 분석기입니다. BeidPrep EXE, DLL entry point, Python 모듈과 mesh 함수는 실행하지 않았습니다.
- 보호해제·라이선스 우회는 수행하지 않았습니다. 함수 의사코드와 명령어 본문은 보고서나 수집 JSON에 넣지 않았습니다.
- 정적 호출 및 참조는 간접 호출·실행 시 등록·전처리 조건을 놓칠 수 있습니다.
- 메싱 수식, 입력/출력 계약, 원본 품질과 동등성은 여전히 미확인입니다.
- 다음 분석은 후보 등록 helper의 argument metadata를 제한적으로 확인하고, 실제 모델 비교는 정상 앱 실행 환경에서 수행하는 것이 타당합니다.

## 증거와 재현 파일

이 폴더의 `native_summary.json`과 `native-ownmesh-boundary.json`에 요약과 정적 참조 경계를 저장했습니다. `native-ghidra-doctor.json`은 준비 상태, `native-direct-headless.status.json`은 실제 대안 실행 argv·종료 상태·시간을 보존합니다. 명령의 절대 경로는 분석 당시 환경으로, 재실행 시 본인 경로로 바꿔야 합니다. `NativeBoundaryInventory.java`는 직접 작성한 Ghidra 수집 스크립트이며 의사코드·명령어 출력은 하지 않습니다. `native-ghidra-download.json`, `native-jdk-download.json`은 공식 다운로드와 SHA-256 검증 기록입니다.

도구 설치파일·임시 분석 DB·원본 DLL은 이 Git 저장소에 넣지 않았습니다.

## 공식 배포 출처

- https://github.com/NationalSecurityAgency/ghidra/releases/tag/Ghidra_12.2_build
- https://github.com/adoptium/temurin25-binaries/releases/tag/jdk-25.0.5.1%2B2
- https://github.com/morluto/rea
