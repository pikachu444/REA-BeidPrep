# REA-BeidPrep 개발 인계 · 2026년 12월 7일

## 2026년 12월 12일 · 범용 Mesher P0

현재 우선순위는 독립적인 범용 메시 알고리즘 개선이다. BeidPrep 전체 제품 개발과 구분한다.
기준은 PR #22 병합본 `66eea0b1`이다. Linux ARM64에서 Python 3.12와 Gmsh 4.15.2로 기존 9개 파일 162개 검사를 통과했다.
`repair_joint_stars`에 절점 공유 성분 탐색, 네 corner SJ와 SICN의 해석적 미분, CAD 매개변수와 내부점의 공동 최적화를 구현했다.
핵심 수리·외피 관련 7개 파일 120개 검사를 통과했다. 두 검사 집합은 중복된다.
9차 보관본의 S9 v8은 이 환경에서 확보하지 못했다. 공개 원본에서 새로 생성한 결과는 별도로 기록한다.
[실행과 결과](docs/mesher-evidence/2026-12-12/README.md)에 새 CLI와 체크포인트 복구 방법을 기록했다.
S25는 미달 2→0, M7은 극점 곡선의 원 CAD 검증 후 두 모델 모두 전체 혼합 메시 독립 검사를 통과했다.
S9 신규 1 mm는 21→16, 4 mm는 10→9로 미달이다. 다음 과제는 고정 외피의 SICN 제약을 해소하는 재분할이다.
연관 검사 298개 통과, 별도 Netgen 인터프리터 필요 항목 1개 생략이다. ARM64에서 구한 6.2.2602로는 해당 API가 누락돼 실패했고 CI는 6.2.2608을 사용한다.

CAD 수리 커밋 `25e06f3`은 [원격 검사 12개](https://github.com/pikachu444/REA-BeidPrep/actions/runs/48989374135)를 통과했다.
적응형 THex 제품 경로에 부모별 국소 공동 수리를 연결했다. [원저자 3종 실측과 HexMe 8종 검산](docs/mesher-evidence/2026-12-12/README.md)을 참조한다.
CAD1은 이전 적응형 미달 26→0, HexMe N13은 7→4다. Qt offscreen을 포함한 관련 52개 검사를 통과했다.
현재 머신 저장소 밖 `~/mesher-work/recovery/materials.tar.gz`에 실행 자료 152개를 저장하고 전부 다시 읽어 SHA-256을 확인했다.
압축본 SHA-256은 `b5edd9989e8526d084ec86403a10471110656cd1794d69ec1b97620bf29636e2`이다. 원격에는 코드·지표·단면이 있고 대형 계산 원본은 로컬에만 있다.

기본 Gmsh 생성에서 수리 가능한 품질 미달에 자동 재시도를 연결했다. [실행 명령과 S25 실측](docs/mesher-evidence/2026-12-12/README.md)을 따른다.
S25는 두 저장 방식, 독립 재열기, Linux Qt 저장본 표시, CalculiX 2.21 선형 인장·전단을 통과했다. Turbo1은 동일 최종 지문에서 경과 시간 102.79→83.50초로 미달 33개가 남았다.
최종 통합 검사 375개 통과, 별도 Netgen 6.2.2608 필요 항목 2개 생략이다. 앞의 검사와 중복된다.
추가 실물 52개도 같은 로컬 복구 디렉터리의 `extra.tar.gz`에서 재검산했다. SHA-256은 `dfd13e53d208f4a17d2f2390848131d3190cae69daaef2da2259af8c7e0a4b4b`이다.
원래 9차 S9 v8과 Mount·Brush·Dust의 중간본은 복원하지 못했다. 새 실험의 통과와 과거 중간본을 혼합하지 않는다.

Brush·Mount·Dust 공개 원 STEP을 다시 확보하고 [1D 생성과 빈 공유 면 공동 분할](docs/research/staged-gmsh-surfaces.md)을 구현했다.
[동일 면 대조 결과](docs/mesher-evidence/2026-12-12/README.md)에서 Brush 최초 2면의 고정 외피 상한 미달은 1→0이었다. 세 차례 누적 6면에는 1개가 남았다.
Mount와 Dust도 각 2면을 저장했다. 원 STEP의 부분 표면이며 9차 변경본의 재개나 전체 형상의 합격은 아니다. 관련 90개 검사를 통과했다.
복구용 `~/mesher-work/recovery/curves.tar.gz`의 68개 파일을 모두 다시 읽었다. SHA-256은 `8f2f7ea17ad9336af01c9e28c2a6e7bc1b17b9526e62f80e26bb7b69574b8e66`이다.

[S9 새 외피 27면/2,964 Tri의 체적 비교](docs/mesher-evidence/2026-12-12/README.md)에서 동일 경계를 보존했다. Delaunay 11→11, HXT 9→9, Frontal 13→10 미달이다.
고정 외피의 SICN 상한 미달 8개가 남아 전체 합격으로 집계하지 않았다. 관련 95개 검사를 통과했다. 앞선 90개와 중복된다.
`~/mesher-work/recovery/skin.tar.gz`에 원본·중간본·체적 시험 자료 50개를 저장하고 각각 다시 읽었다. SHA-256은 `59e91dd2b9e093c80aea45fb8fd4d48d3d897ba6970488c0ec6e4a9df20f007c`이다.

## 12월 7일 복구 기준 · 17:56 KST

**PR #21까지 main `48da6c2be9e041f8bf97ff96326d9e0e36e94aa0`에 병합 완료했고 자동 검사12개가 모두 통과했다.** 마지막 영속 저장본은 [9차 원자료](docs/mesher-evidence/2026-12-07/cad-incremental9-storage.json)다. 실행환경 단절 직전 로컬 결과와 이미 외부에 저장한 결과를 구분한 [복구 기록](docs/mesher-evidence/2026-12-07/interruption-recovery-20261207-1756.md)을 먼저 따른다. 복구와 재개는 작업자가 담당하며 사용자에게 새 세션·파일 이동을 요청하지 않는다. 아래17:13 기록은 이전 단계의 내용이다.

## 현재 기준과 진행 작업 · 17:13 KST

사용자는 알고리즘 개선과 저장소 반영을 계속하고, 중단 예방·중간 저장·복구를 작업자가 관리하도록 지시했다. 복구 파일 이동이나 새 세션 준비를 사용자에게 맡기지 않는다. **PR #20까지 main `9023cf10579a334e3d19f447044ee7b7b82e9e69`에 병합 완료**했다. 최종 head `255be6d9dda15d125c1a036d31ee8c4deff6f970`에서 자동 검사 12개가 모두 통과했다(Actions `47772118974`). 현재 후속은 `codex/audit-recovery-continuation-20261207`이며 아래 변경을 포함한다.

### 저장 완료 후 검사 재개와 모서리별 품질 개선

대형 MSH를 다 쓴 뒤 검사 중 종료돼도 같은 파일을 검사해 완료할 수 있는 제품 CLI `pyramid_free_resume`를 추가했다. 완료 writer가 원 CAD·seed·MSH와 보고서 정책의 정확한 지문을 먼저 저장한다. 새 프로세스는 실제 seed로 기대 좌표·외피를 다시 만들고, 전체 실제 요소의 품질·유향 접속·CAD 소속·체적을 검사한 뒤에만 완료한다. 원본 변경·불완전 writer·정책 변경은 거절한다. writer anchor 저장 직후, native 검사 도중, MSH 이름 변경 직후의 강제 종료와 재개를 확인했다. 완료 보고서 뒤 보조 진행 기록 실패가 완료 판정을 뒤집지 않도록 했다. [재개 범위](docs/pyramid-free-audit-resume.md)를 따른다.

사면체 개선 계산은 최솟값 하나 대신 네 corner SJ를 각각 제약하는 표현으로 바꿨다. 기존 최종 품질·체적·CAD 공차 기준은 유지한다. 실제 제품 adapter에서 Duct 755,856 Tet의 미달6→0(.005mm), Turbo2 폭 보강149,530 Tet의 미달69→0(.02mm)을 확인했다. 새 seed 결과이며 전체 혼합 결과를 다시 센 것이 아니다. [수정 이유와 원값](docs/research/tet-corner-constraints.md)을 따른다.

두 변경을 합친 생성·재개·소속·공차·worker 검사는 **서로 다른142개 PASS**다. 첫 실행141 PASS/1 skip 뒤, 미지정 Netgen 항목만 정확히 재실행해1 PASS를 확인했다. 남은 생략은0개다. 앞선43개·48개와 중복 합산하지 않는다. [통합 원값](docs/mesher-evidence/2026-12-07/smooth-audit-recovery-regressions.json)에 실행별 검사·시간·메모리·제품 파일 SHA가 있다. CI에도 새 재개 검사를 연결했다.

### 이미 완료된 Tire와 계산 자료 보존

**원 CAD Tire 875,503 Tet → 8,755,030 혼합 요소의 전체 저장 검사와 독립 제품 CLI 재열기가 통과했다.** PR #20은 마지막 자식 품질 문제를 해결한 전역 순위의 제한 교환, 전역 lookup 복사 병목 제거, 재개 시 CAD 크기장 보존을 포함한다. [Tire 완료 범위](docs/mesher-evidence/2026-12-07/tire-whole-mixed-completion.md)와 [설정 재개](docs/research/size-field-continuation.md)를 따른다. PR #20의 통합 검사는266 PASS/0 skip이었다.

Tire 최초240초 단계는 전체 파일을 다 쓰고 검사 도중 종료했다. 보존된 파일의 전체 검사를205.37초 단계에서 완료했고 독립 재열기219.29초도 통과했다. 각 단계는3 GiB/1 thread이며 하나의 무제한 실행으로 합산하지 않는다. 이 Tire 재개는 당시의 별도 검증 경로였고, 이번 일반 재개 CLI의 대형 실증이라고 소급 표시하지 않는다. 대형 GUI 문서 편집·솔버와 기본 자동 최적화 전체 연결은 후속이다.

원자료는 파일별 SHA 재검산 후 영속 보관했다. [5차](docs/mesher-evidence/2026-12-07/cad-incremental5-storage.json)는 Tire 완성 MSH·전체 검사·독립 재열기, [6차](docs/mesher-evidence/2026-12-07/cad-incremental6-storage.json)는 Dust bound0/joint0 외피와 Mount34, [7차](docs/mesher-evidence/2026-12-07/cad-incremental7-storage.json)는 Mount33·S9 전체 감사 및 열등한 재생성 비교·제품 최적화 seed 회귀, [8차](docs/mesher-evidence/2026-12-07/cad-incremental8-storage.json)는 Dust의 미승인 체적 원본·진단과 일반 검사 재개 실물·통합 검사다. 제품 코드는 Git에만 유지한다. 사용자가 압축 파일을 옮기거나 복구할 필요가 없다.

### 계속 수리할 입력

| 입력 | 현재 확인한 단계 | 다음 해결 과제 |
|---|---|---|
| S9 | 17,335 Tet 미달101, SICN 미달46. 원 CAD·trim·법선·외피 교차·양수 유향 체적·저장 재열기 통과. 모든 facet joint witness도 원 하한 이상 | 남은101개. 같은 외피의 HXT 재생성은473개, 후처리390개로 열등해 채택하지 않음. 공동 최적화 수치 미분 보강 중 |
| Dust | 원890면847,828 Tri의 fixed-facet 필요 상계 미달0, 검사한 낮은2,769 facet의 공동 품질 witness 확보. 고정 외피로2,845,929 Tet 생성·저장 | 실제 Tet 품질 미달190,216, 거의 평면인 내부/경계 요소와 유향 접속 수정 중. 외피의 국소 witness가 전체 양질 Tet망을 보증하지 않음 |
| Mount | 전체1,729면1,578,282 Tri, facet 미달39→34→33. face30의 반대 법선 Tri 제거, 나머지1,728면·기존 곡선·정점 보존 |25/37/211의 반대 법선과 CAD 경계/지지면 불일치. 현재33은 trim 표현 후보이며 원 STEP exact 성공이 아님.211의 명시 형상 후보는 별도 진행 중 |
| Brush | 명시 .02mm 후보에서3개 feature 면만 제거, 양수 단일 solid·저장 BREP 확인, 변경 patch 표본 거리 최대 .00788503mm | 원래 급각10개가 남음. 표본 공차 후보이며 전체 메시·연속 거리 보증 아님 |

제품 전체 범위의 자동 알고리즘 연결, 순수 Hex, 복잡 CAD 중립면, 대형 GUI/솔버·Windows 배포 후속도 남는다. 아래는 순차 개선 당시 기록이며 최신 수치와 혼동하지 않는다.

### 곡선 보강 뒤의 주기 곡면 오류 수정

Gmsh 4.15.2는 주기 곡면 경계를 만들 때 Line2 연결을 따라 정렬하지 않고 곡선에 등록된 절점 순서를 순회했다. 새 절점을 기존 절점 뒤에 덧붙이면, 같은 좌표·parameter·연결에서도 계산이 실패했다. 실제 반원통의 양쪽 축 방향에서 append/lookup-cache 재구성은 실패하고 원 parameter 순서로 재등록하면 성공하는 반례를 확인했다. 새 `gmsh_curve_order.py`는 원 0D/1D ID·좌표·parameter·유향 Line2와 비대상 면을 보존하고 실제 저장·새 프로세스 재개를 검증한다. 인접 면이 비어 있는 곡선만 처리하고 체적이 있는 입력은 거절한다.

새 helper와 기존 표면·worker 재개의 **155개 검사 PASS, skip 0, 13.83초**다. 실제 Dust의 실패 partial에서 5곡선을 정렬한 일반 CLI는 9면을 15.01초에 생성·재열기했다. 원 0D/1D와 비대상 Tri/UV 및 ID를 전량 대조했다. 아직 GUI 기본 자동 경로의 완료나 전체 체적 합격은 아니다. [구현·실제 결과·한계](docs/research/periodic-curve-restart.md), [회귀 원값](docs/mesher-evidence/2026-12-07/periodic-curve-regressions.json)을 따른다.

완료 원자료 **399개**의 추가 보관과 전 항목 SHA 대조를 마쳤다. [세 번째 증분 식별자](docs/mesher-evidence/2026-12-07/cad-incremental3-storage.json)는 Tire16/S9 103/Dust32/Mount84까지다. 그 이후 Tire12·Dust2·Mount55/법선2 문제의 최신 상태는 후속 보관분으로 구분한다. Tire16의 두 저장본에서 선형 경계 변경 여부가 false로 남던 메타데이터는 true로 바로잡고, 모든 다른 배열이 정확히 같음을 재검증했다. [정정 기록](docs/mesher-evidence/2026-12-07/tire-linear-boundary-metadata-correction.json)과 [정정본 식별자](docs/mesher-evidence/2026-12-07/tire-metadata-correction-storage.json)를 적용한다. 원 CAD는 변하지 않았다.

### 추가 중단 보호

GUI 부모의 timeout에만 의존하던 생성·Netgen·재열기 worker에 자체 POSIX 기한을 추가했다. SDK import 전에 3 GiB 등 지정 메모리와 SIGALRM을 설정하고, 하위 worker는 같은 절대 monotonic 기한과 자기 예산 중 더 이른 값을 받는다. 기존 더 엄격한 메모리/타이머를 늘리지 않는다. 호스트 import에는 적용하지 않으며 Qt의 subprocess preexec를 추가하지 않는다. Windows는 기존 job object 경로를 유지한다.

실제 SDK import 정지, exec, 부모 SIGKILL 뒤 자식·손자 종료를 포함한 76개 생성·취소·재열기·실제 메뉴 검사가 통과했다. Netgen 6.2.2608로 실제 CAD의 28 Tet를 만들고 Gmsh 4.15.2까지 초기화한 뒤에도 기본 SIGALRM과 3 GiB가 유지됐고, 부모의 5초 감시 제한보다 먼저 자체 1.5초 한도에 종료했다. [native 원값](docs/mesher-evidence/2026-12-07/worker-self-limit-native.json), [보호 범위와 재현 검사](docs/research/mesh-worker-lifetime.md)를 따른다. 이 자체 종료 보호는 PR #16의 원격 검사 12개까지 통과해 main에 반영했다.

연구 runner들도 이후 실행부터 자체 child alarm과 메모리 제한을 적용했다. 완료 로그와 source snapshot은 수정하지 않았고, 실제 exec 및 부모 SIGKILL/SIGTERM 검사를 각 연구자가 확인했다. S9/Tire/Brush는 저장된 완료 표면·체적에서 계속 수리하며 최종 전체 합격 이전의 개선 후보는 성공으로 세지 않는다.

### 면별 계산 재개 후속

`gmsh_surface_batches.py`는 16–32면 단위로 완료한 표면을 실제 새 CAD model에 다시 불러와 검산한 뒤 원자 저장한다. 원 0D/1D, 비대상 유향 삼각형, native parameter를 보존하며 동시에 같은 폴더에 쓰는 작업은 POSIX lock으로 막는다. Tri가 있다는 이유로 완료 처리하지 않고 실제 면적과 원 CAD wire 경계를 확인한다. 현재/직전 슬롯은 내부 재개용이고 후속 소비자는 별도 export를 사용한다. 초기 1D에만 명시 2D 프로필을 허용하며 producer/effective 설정을 모두 남긴다. 실제 cylinder 종단·중단·잠금·parameter·기존 Netgen 재개를 합친 **93개 검사 PASS, 10.50초**다. [실행과 범위](docs/research/staged-gmsh-surfaces.md), [원값](docs/mesher-evidence/2026-12-07/surface-batch-regressions.json)을 따른다. PR #17 최종 head의 원격 CI 12개가 모두 통과했고 main에 병합했다.

Mount에서 256면까지 저장한 뒤 같은 두 endpoint로 축약된 원호 2개 때문에 `[a,a,b]` 퇴화 Tri가 생긴 면을 검출했다. 원호의 원 CAD 중점 두 개만 추가하고 그 인접 3면을 다시 만들어 정상 면적·경계·저장재열기를 통과했다. 나머지 253면·원 CAD 꼭짓점과 parameter는 그대로였다. 이어지는 면도 같은 후보에서 계속 저장한다. Dust에서는 기존 MeshAdapt가 170초를 넘긴 면을 같은 1D의 Frontal 알고리즘으로 3.68초에 생성·재열기했으나 facet 품질 미달 457개는 남아 있어 성공으로 세지 않는다.

Tire96/S9 174/Brush v5/Mount 후보 1D 등 추가 완료 원자료 **256개**의 보관과 전 항목 SHA 검산도 완료했다. [복구 식별자](docs/mesher-evidence/2026-12-07/cad-incremental-storage.json)를 사용한다. 이후 Tire66/S9 130/새 면 배치 단계는 더 나중의 별도 상태이며 이 보관본에 포함됐다고 표시하지 않는다.

### 면별 재개 후 별도 후보의 진행 · 14:43 당시 기록

Tire는 원 CAD 곡선의 분할점을 곡선 위에서 이동하고 인접 내부점과 함께 최적화해 미달 **66→50→48→31→22→19→18개**까지 줄였다. 원 CAD 꼭짓점 5,070개, 원 curve/face 소속, 전체 유향 양수 Tet 복합체, 변경 외피 교차와 전체 체적을 재검산했다. 18개가 남아 전체 합격은 아니다. 기존 station을 이동하는 계산은 점·구간·Tet 수를 늘리지 않으므로 native 재생성의 4,096구간 예산을 이 탐색의 중단 조건으로 잘못 적용하지 않는다. 별도 이동점/공동/시간·메모리 예산을 유지한다.

Dust는 원 곡선 분할을 고정하고 CAD 면의 UV를 실제 길이에 맞춰 변환한 평면에서 삼각화한 뒤 원 CAD로 돌려놓는 방법으로, 면164의 facet 미달457개를0개로 줄였다(4,366 Tri, 최소 상계0.883435). 오래 멈추던 면575도3,868 Tri/미달0개로 생성했다. 원 solid에서의 면 방향을 그대로 저장해 후속 native가 기존 면의 winding을 바꾸지 않게 했다. 두 patch의 원 경계 XYZ 이동0, 실제 저장·재열기와 교차 검사를 통과했다. 전체890/890면·832,550 Tri는 생성/폐합을 완료했지만, 다른17면에 facet 미달46개가 남아 수리 중이다. 아직 체적/혼합 합격은 아니다.

Mount는 변경된 trim 표현 후보의 원 Circle3023(길이0.407968 mm)가4,788구간인 것을 확인했다. 인접1109/1110면이 모두 미완료인 상태에서 이 원 곡선만32구간으로 재분할했다. 기존1,088면의 XYZ/UV/유향 연결과 모든 원 CAD 꼭짓점은 보존했다. 새 두 면 native 생성0.0574초, 저장·재열기까지13.53초로 정체를 해소했다. 최대 chord0.0127468 mm, 중간점의 chord 표본 오차0.000101577 mm, 새 절점 CAD 거리0이다. 후속 면을 작은 묶음으로 이어 전체1,729면/1,578,088 Tri를 저장했다. 전역 열린 edge0이지만 facet49개와 면37의6개 rim winding 문제가 남아 국소 수리 중이다. 원 STEP의 exact 성공으로 세지 않는다.

원곡선 분할점 및 면/내부점을 함께 조정한 S9는 실제 MSH 전체 감사를 통과한111개 미달 저장본에서 외피 고정 수리로108개까지 줄었다. 새 원호/physical chart 두 연구 CLI와 기존 재개·worker 보호를 합친142개 검사가 통과했다. 이후 원호 최종 입력 hash 재확인 보강의 해당21개도 다시 통과했다. 실제 큰 입력·범위·검사 원값은 [국소 CAD 수리](docs/research/local-cad-surface-repair.md), [회귀 원값](docs/mesher-evidence/2026-12-07/local-cad-surface-regressions.json)을 따른다.

추가 원자료189개(완료 Tire66/S9 130/Dust544/Mount1088 및 재현 입력)의 영속 저장과 전 항목 SHA 재검산을 마쳤다. [보관 식별자](docs/mesher-evidence/2026-12-07/cad-incremental2-storage.json)에서 이전 보관본 의존성까지 복원한다. 이후 Tire22·Dust890·Mount1090 등의 더 최신 상태는 이 보관본에 포함됐다고 표시하지 않는다.

### 이번 후속에서 완료한 것

**Turbo2 원 CAD → 일반 자동 경로 → 명시적 0.02 mm 공차 수리 → 2,004,090개 혼합 요소 저장·재열기가 통과**했다. 사용자 최대 크기 12.984804285119072 mm를 유지했다. 최종 부모 Tet 200,409개, Hex8 200,409개·Wedge6 1,202,454개·Tet4 601,227개다. 전체 최소 corner SJ 0.02575, Tet SICN 0.08016633, 원 CAD 체적 오차 0.647552%, 113.62초·최대 823.3MiB다. 같은 원본 좌표를 기준으로 4라운드 수리하여 미달 64→45→22→3→0개가 됐다. 원 CAD 꼭짓점 107개는 그대로이고 경계 곡선 절점 54개의 최대 이동은 0.019724862 mm, 실제 원 trimmed curve/인접 face 거리는 0.019712541 mm다. 전체 곡선 근사 오차가 0.02 mm 이하라는 뜻은 아니다. [원값·독립 검산·재현 조건](docs/mesher-evidence/2026-12-07/turbo2-tolerance-continuation.md)을 따른다.

일반 경계 공차 수리는 최대 4라운드가 하나의 원본 좌표와 시간 예산을 공유하도록 바꿨다. 부분적으로 좋아진 후보를 원본에 적용하지 않으며 최종 전역 품질·CAD 거리·변경 외피 검사까지 합격한 뒤 적용한다. native setter가 수정 후 예외를 내거나 readback/parameter 설정이 실패해도 전체 좌표와 parameter를 복구한다. 덕트의 첫 라운드 결과는 기존 검증본과 전체 좌표가 bitwise 동일하다.

양의 공차를 명시한 boundary 재시도에서만 제한된 불량 표면을 체적 생성까지 진행시킬 수 있다. 양의 유한 품질 상한·미달 면 128개 이하·폐합 및 유향 외피를 확인하며, 이 단계의 저장은 합격이 아니다. 기본 공차 0의 사전 거절과 최종 전체 검사는 유지한다. 내부 수리에는 좌표·외피·체적을 보존하는 2→3 face 교환과 4–7 degree edge-ring 교환을 추가했다. 두 helper는 단일 재료이며 보호할 내부 인터페이스가 없는 입력용이고, 아직 모든 자동 경로에서 호출되는 것은 아니다.

관련 구현·중단 보호·실제 Netgen·대형 stream·실제 메뉴 통합 검사 **154개가 모두 통과**했다(14.58초, skip 0). 수치퇴화 교환 후보 하나 때문에 전체 탐색이 중단하던 예외 처리도 고쳤으며 유효하지 않은 입력과 최종 전역 검증 오류는 그대로 전파한다. 이 알고리즘 후속은 PR #15로 main에 병합됐다. 최초 원격 체크포인트는 `fad438c4578a8de7286d49afc534e47536c66422`다. 첫 원격 검사에서는 실제 S9 반례의 특정 반올림 분기를 요구한 테스트가 Linux BLAS 차이로 실패했다. 물리 보존 계약과 명시적 예외 주입 검사를 분리해 고쳤고 관련 136개 검사가 통과했다(5.49초). 제품 품질 기준은 바꾸지 않았다. 수정본 `3276704`의 원격 CI 12개가 모두 통과했다.

### 현재 남은 형상 · 15:30 KST

- **Tire:** 원곡선과 면 위에서 경계점·내부점을 함께 조정하고 연결을 수리해 미달 66→18→16→12개까지 줄였다. 현재 875,503 Tet, SJ 미달12개·SICN 미달7개, 합집합12개다. 마지막 단계는 원곡선점을 고정하고 원 CAD 면의 10절점을 이동했다. 원 CAD·trim·법선·변경 외피 교차·전체 양수 유향 복합체·Tet/외피 체적·CAD 체적오차 비증가·저장 배열 재열기를 통과했다. 전체 합격은 아니며 원곡선/면을 함께 조정하는 후속을 진행한다.
- **S9:** 원 CAD 꼭짓점50개·75곡선·27면을 유지한 곡선/면/내부 공동 수리로 현재 17,335 Tet 중 미달103개다. 실제 native parameter 저장·재열기, 원 CAD 거리·법선·trim·외피 교차를 전량 확인했다. CAD 체적 오차는0.3434561%로 줄었지만 일부 변경 표면의 근사 표본 거리는 증가했다. 전체 합격으로 세지 않는다. 국소 연결·내부점 제거의 큰 입력용 CSR 구현도 별도 검증했으나 Tire에서 품질 수는 줄지 않았으므로 개선 성공으로 집계하지 않는다.
- **Dust:** 원 CAD 890면을 모두 생성했다. 좁은 면의 실제 길이 좌표, 곡선 간격 조정, 올바른 절점 등록 순서, 국소 크기장과 대각선 교환·선택 면 MeshAdapt로 미달46→32→14→8→2개까지 줄였다. 최신846,984 Tri의 원곡선/비대상 면·UV·원 CAD 법선·실제 재열기를 확인했다. 마지막2개와 전체 체적·혼합 생성 검증이 남았다. 재생성 때 MSH에 저장되지 않는 국소 크기장 계획을 같이 유지해야 한다.
- **Mount:** 변경된 trim 표현 후보에서 전체1,729면을 생성했다. 주기 면의 등록 순서 수정 후 원곡선 분할을 최소한으로 늘린 후보는1,578,142 Tri/미달55개, 열린 edge0·전역 winding 불일치0이다. 그러나 추가 원 CAD 법선 대조에서 면25와37에 각각1개씩 반대 방향 Tri가 확인됐다. 이2개와 나머지 미달55개가 남으므로 합격이 아니다. 입력 원 STEP의 exact 성공으로 세지 않는다. 후보 원본과 모든 중간 상태를 보존하고 해당 국소 면부터 수리한다.
- **Brush:** 원 CAD의12개 평면·직선 볼록 모서리에서 각도0.0870895°–0.2257442°와 SJ 상한0.001520–0.003940을 독립 재현했다. 동일한 원 분할을 따르는 선형 Tri/Tet와 SJ 하한0.025가 충돌한다. 품질 하한을 내리지 않고 원형과 구분한 명시적 형상 준비 후보를 만들기 위해 실제 길이·인접 위상을 확인 중이다. 원형 또는 별도 후보의 전체 성공으로 아직 세지 않는다.

원 CAD 정확 성공, 명시 공차 후보, trim 표현 후보, 표면만 완료한 상태를 서로 바꿔 쓰지 않는다. 완료한 main의 CI 성공을 새 변경의 CI 성공으로 표시하지 않는다. 큰 원자료는 저장소의 SHA·식별자와 연결돼 있고 작업자가 복원한다. 이전 보관분은 [기존 보관](docs/mesher-evidence/2026-12-07/remaining-cad-storage.json), [첫 번째](docs/mesher-evidence/2026-12-07/cad-incremental-storage.json), [두 번째](docs/mesher-evidence/2026-12-07/cad-incremental2-storage.json), [세 번째](docs/mesher-evidence/2026-12-07/cad-incremental3-storage.json)의 의존성을 따른다.

## 이전 진행 기록

### 이전 후속 중간 저장 · 11:24 KST

새 일반 수리·stream·공차·실제 GUI·솔버·기존 structured 채택을 합친 **211개 검사가 모두 통과**했다(31.83초, 실제 Netgen 및 수정 Wedge 물리 포함). stream 통합 및 공차 adapter/core/외피 교차 검사는 별도 독립 검토에서 차단 지적이 없다. `d2219dc`의 CAD-worker CI 실패2개는 취소값이None인데도 기존restore hook에 새keyword를 주던 호환성 문제였으며 기존 호출을 유지하도록 고쳐 두 회귀를 통과했다. 해당 SHA의 Windows Netgen 설치는 성공했다. 새 묶음의 최종 CI는 다음 push 후 확인한다.

**DLR 원 CAD 자동 경로가 전체 합격**했다:234,410→276,066 Tet, 2,760,660 혼합 요소,133.619초(상위134.016초), 원CAD체적오차0.0333676071%, 최소SJ0.04805935697/Tet SICN0.13348786737. 단일solid에 속하지 않고 기존면과 겹치던 독립face1개를 원본파일에 그대로 두고 실제solid129면/354곡선을 대상으로 삼았다. 좁은면폭의4배 이하를 국소크기상한으로 주되 globalh88.0342717683mm는 유지했다. 일반 domain/width5파일은 동결·검토·90회귀 통과다.

**덕트 제품 경로도 실제 완료**했다. 원래 불량이 남은 source-bound Tet MSH에서 `--boundary-tolerance-mm .005`를 주면 일반 CAD curve mapping·원vertex보호·14절점공동수리(경계10/내부4)·실제CAD거리·변경외피교차검사 후전체7,558,560 혼합 요소를저장하고전량검사한다.160.738초/최대1,274.35MiB, 기존검증된완성mesh와바이트SHA가같다. 실제Qt/VTK재열기·전체외피표시는173.196초/호스트1,993.89MiB/검사1,249.32MiB이며 [실제화면](docs/mesher-evidence/2026-12-07/duct-tolerance-desktop.png)에공차후보임을표시한다. 공차메타를seed안에저장해이동·재개로exact승격되지않는다. 원CAD정확합격수는바꾸지않는다.

대형검사는producer보고서대신실제savedseed에서좌표·유향외피·곡선·CAD소유기대값을재구성하고모든nativecell을chunk로검사한다. fresh생성에서는소유worker가검증한private배열을전달해같은검사를즉시두번반복하지않으며나중재열기는전량재검사한다. 프리뷰·native문서적용에는OS/cgroup/주소공간메모리확인과취소를적용한다. [현재결과와명령](docs/mesher-evidence/2026-12-07/large-mesh-continuation.md)

남은산업3모델은별도작업중이다:Turbo2는좁은면/끝점정합표면연결,S9는503mm모델안4e-7mm곡선의periodic표면수치처리,tire는CAD읽기/2D/3D를분리해완료단계부터재개한다. 마지막폐곡면/초기Tet와ACTIVE.json을보존한다. 추가실무mount/brush/dust,기존strict순수Hex/Windows기타범위는완료로바꾸지않는다.

### 이전 후속 중간 저장 · 10:43 KST

[PR #14](https://github.com/pikachu444/REA-BeidPrep/pull/14)에 일반 경계 수리·배열 기반 데스크톱·수정 Wedge 솔버를 반영했다. `1d039e6`의 일반 CI 12개와 별도 Full public solver Windows workflow가 통과했으며 Patched Netgen Windows installation은 진행 중이다. 이후 원 CAD 출처 연결과 대형 적용 메모리·취소 보완도 독립 검토와 실제 회귀를 마쳤다. 현재 수행 중인 추가 변경의 CI 통과로 확대하지 않는다.

출처 보완은 새 NPZ/MSH의 원 CAD fingerprint를 강제 대조하고, 과거 완전 패키지만 원 CAD 직접 생성 record의 두 파일 해시를 확인해 legacy로 복원한다. 실제 같은 체적의 평행이동 CAD 반례를 거부하며 새 Netgen 생성·재개도 통과했다. native 적용은 OS/cgroup/주소 공간 여유 사전확인, 장시간 반복 취소, 최종 게시 전 private 문서 원자성, 중복 검증/파싱 제거를 적용했다. 관련 새13개를 포함한 기존 회귀83개와 실제 바이너리 선택 Qt/프로필35개가 각각 통과했다(서로 중복되므로 합산하지 않는다).

Turbo1 2,358,730셀의 실제 Qt/VTK 창 재열기·전체 외피 표시도65.629초/호스트926.75MiB/검사1,077.36MiB에 완료했다. [실제 화면](docs/mesher-evidence/2026-12-07/turbo1-desktop.png), [M7 화면](docs/mesher-evidence/2026-12-07/m7-desktop.png)과 [원자료 복원 식별자](docs/mesher-evidence/2026-12-07/turbo1-desktop-storage.json)를 저장했다.

덕트의 별도 공차 후보는 **7,558,560개 전체 혼합 요소의 binary MSH 저장·바이트 재열기·전 요소 native chunk 품질·전역 면 접속·CAD 소유·전체 좌표 일치가 합격**했다. 저장581,362,094바이트, 단계별 최고RSS1,138.9MiB이며 기존3GiB 상한을 올리지 않았다. Tet SICN0.0824, 코너SJ0.02561816, 원CAD체적오차0.1225264%다. 원 CAD225꼭짓점은 고정, 이동한 경계10점의 원 trimmed CAD 최대거리는2.397139µm다. 기존 선형 외피에서 추가로 변한 Hausdorff 상한은2.397147µm이며 전체 CAD 곡면의 전역 근사오차라고 부르지 않는다. 이 공차 helper와 큰 파일 처리의 제품 생성/재열기 연결을 진행한다. 원 CAD 정확 합격 수에 더하지 않는다. Turbo2 좁은띠 표면 및 DLR surface 겹침 복구도 계속한다.

### 이전 후속 중간 저장 · 10:27 KST

일반 CAD 경계 수리와 인접 내부 Tet 공동 최적화로 Turbo1 235,873 Tet가 두 품질 하한을 모두 만족했다. 독립 실행에서도 원 CAD→stock→boundary 자동 재시도→전체 2,358,730 혼합 요소 저장·재열기까지 합격했다. 전체 149.424초, 최대 956.65MiB이며 최소 코너 SJ 0.025625, Tet SICN 0.0820000, 원 CAD 체적 오차 0.550692%다. [실행 원값](docs/mesher-evidence/2026-12-07/turbo1-automatic-report.json)을 보존했다. CAD 곡선의 새 분할과 면 대각선 교환을 사용하므로 기존 표면 삼각화 자체가 같다는 주장은 하지 않는다.

Wedge6 질량 적분을 실제 OpenCourant 소스에서 수정했다. 별도 `opencourant-solid-wedge6-law1-20261207-linux64-dp` 프로필에 한해 LAW1/Isolid17/Ismstr4의 Hex/Wedge/Tet를 허용한다. 6개 인장·전단 조건과 자유 3절점 진동, 기존 Pyramid/Hex/Tet 회귀, runtime 재배치 및 bundled library 실행이 통과했다. 실제 GUI에서 2,040셀 채택·Undo/Redo·프로젝트 재열기·native 내보내기 및 RunService Starter/Engine 완료를 확인했다. M7 831,530셀의 실제 3D 창 재열기는 19.44초, 호스트 최대 613.11MiB였다. 별도 CalculiX 2.24는 1,270 혼합 요소의 자유 내부 387절점 인장·전단을 실제 해석해 검증했다.

위 변경의 통합 검사 104개가 통과했고, solver converter 경로를 명시한 실제 물리 검사 7개도 추가 통과했다. 독립 검토에서 찾은 대형 native 채택의 호스트 메모리 사전검사/취소, seed와 원 CAD의 출처 연결 검증을 후속 보완 중이다. 덕트는 원 CAD 꼭짓점을 고정한 별도 5µm 공차 후보에서 755,856 Tet 전량 합격했고 원 CAD 이탈 최대 2.397139µm를 독립 측정했다. 원형 정확 합격에 합산하지 않으며 전체 혼합 저장을 메모리 상한 아래에서 처리 중이다.

수정 solver의 실행 파일·전체 대응 소스·패치·라이선스·원시 물리 결과는 작업자가 영속 보관했다. [복원 식별자와 해시](docs/research/wedge6-native-20261207/storage.json)를 따른다. 새 세션을 만들거나 파일을 내려받아 복구하는 일을 사용자에게 요구하지 않는다.

### 이전 후속 중간 저장 · 09:59 KST

피라미드 없는 생성기를 설치 패키지의 `adapters.pyramid_free_worker`로 옮겼고 기존 scripts 명령은 그대로 동작한다. 새 `application.pyramid_free`는 SDK를 별도 소유 프로세스에서 실행하고 NumPy 배열로 후보를 읽는다. 실제 원 CAD·보관 Tet에서 경계를 다시 구성해 완성 MSH의 유향 면·곡선·경계 좌표·전체 요소 품질·체적을 검사한다. 생성은 완료 Tet/원 CAD/단계 보고서를 보존하며 시간·메모리 한도와 프로세스 그룹 취소를 적용한다.

**Mesh → 피라미드 없는 CAD 혼합 메시**에서 생성·저장본 재열기·전체 외피 표시·다른 폴더 저장·CalculiX C3D4/C3D8/C3D6 내보내기를 연결했다. 실제 Qt 메뉴/파일 선택·취소·실패 뒤 이전 후보 유지와 API/이동 복구/변조 검사를 포함한 관련 14개 검사가 통과했다. 1,270셀 생성부터 재열기까지 1.06초; 기존 M7의 831,530셀 재열기는 18.51초, 호스트 최대 62.50MiB·검사 프로세스 최대 411.50MiB였다. 실제 3D 렌더와 새 Wedge 솔버 프로필 채택은 이어서 확인한다.

stock OpenCourant의 degenerate BRICK Wedge는 Isolid 1/14/17/24에서 질량중심이 틀렸다. 지원을 열지 않고 기존 솔버 패치 기반에서 질량 적분을 수정·빌드 중이다. 새 프로필의 실제 응답 검증과 registry/UI/문서 연결이 남아 있으므로 아직 RAD 채택 완료로 세지 않는다. 터보는 CAD 면 대각선 교환과 최대4개 내부 절점의 공동 최적화로 초기 Tet235,873개 전량 하한을 충족했고, 전체 혼합2,358,730개 저장·재열기와 일반 알고리즘 제품 연결을 진행 중이다. 덕트의 Hex 공동 수리도 병행한다.

아래 이전 완료 결과와 구분하며, 이 후속 작업을 종료한 상태가 아니다.

## 12월 7일 작업 재개

원격 `main`의 12월 4일 비교 기록에서 작업을 재개했다. 새 피라미드 없는 경로는 완료한 초기 Tet와 원 CAD를 결과 폴더에 보존하고, 생성·분할·재열기 상태를 단계마다 원자적으로 기록한다. 결과 폴더를 옮겨 새 Python 프로세스에서 초기 Tet만으로 동일한 혼합 메시를 재생성하는 실제 Netgen/Gmsh 검사를 통과했다. 명령과 파일은 [중단 뒤 초기 Tet부터 이어가기](docs/pyramid-free-meshing.md#중단-뒤-초기-tet부터-이어가기)에 있다.

V6 블록은 접선 경계의 품질 상한을 진단하고 곡선 분할 간격을 자동으로 재배치해 통과했다. 원 CAD→자동 재시도→154만 8,900개 혼합 요소 저장·재열기까지 84.517초·최대 723.89MiB이며 초기 Tet 불량 5개가 0개가 됐다. 원 CAD 꼭짓점 615개·380면·942개 비퇴화 곡선과 유향 위상은 독립 검산했다. 기존 외피 방향 검사 누락과 재개 시 원본 경로를 다시 읽던 문제도 수정했다. 실제 native를 포함한 관련 검사 39개가 통과했다. [실제 그림·원값·재현](docs/mesher-evidence/2026-12-07/README.md)

기존 Cartesian/HXT 54/63과 별도로, 피라미드 없는 새 경로에서 HexMe의 미통과 산업형 9종을 비교했다. 같은 크기 규칙에서 **M7·S5·브래킷 3종**, 목표 크기를 25% 줄인 별도 스크류가 통과했다. M7은 좌표·외피를 고정한 일반 degree 3 내부 모서리의 3→2 교환으로 83,156→83,153Tet, 불량3→0이 됐다. 원 CAD부터 831,530개 혼합 요소 재열기까지 **25.083초·399.95MiB**다. 고정 외피 상한에 따라 접선 재분할과 연결 수리를 자동 선택하며 실제 M7과 독립 재구성의 셀 집합이 같았다. 현재 관련 검사 **64개 통과**, 별도 코드 검토에서도 차단 지적은 없다.

V6·재개·외피 방향 수정은 [PR #12](https://github.com/pikachu444/REA-BeidPrep/pull/12)로 `main`의 `d8539ee411f2ae0657e2deac623baebe85395b70`에 병합했고 당시 push/PR CI 각각12개가 통과했다. 이번 M7 후속은 이 병합을 기준으로 진행했다. 소스와 사용법은 Git에, 대형 원 CAD·완료 메시·실패 seed와 재개 절차는 [12월7일 결과와 복구 링크](docs/mesher-evidence/2026-12-07/README.md)에 연결했다.

덕트의 최선 보존 seed는 755,856Tet이며 SICN 미달5개, 코너 SJ 미달6개(합집합6개)가 남는다. 원 CAD 225꼭짓점·336곡선·115면, 유향 외피와 체적은 확인했지만 품질 미달이다. 기존 표면을 MSH로 다시 읽는 경로는 수정 외피를 재생성해 버렸고, 한 프로세스에서 이어간 연구 실행은 외피를 실제 보존했다. 다음 단계는 두 품질하한을 동시에 만족하는 경계 삼각화다. 마운트의 단순 pcurve 재투영 후보는 얇은 면의 면적이 음수가 되어 거절했다. 브러시·먼지통, 순수 Hex·GUI·솔버·Windows 후속도 계속 미완료다. [실제 산업 입력·문헌과 미구현 경로](docs/research/adaptive-hex/industrial-reproduction.md)

## 이전에 완료한 기능과 미완료 범위

**새 세션은 `main`에서 시작합니다.** 목표는 상용 BeidPrep이 지원하는 CAD 전처리, 메시, 모델 편집, 해석 실행 및 결과 검토를 독립적인 Qt 데스크톱 제품에서 재현하는 것입니다. 첫 솔버는 OpenRadioss와 OpenCourant입니다. 전체 범위와 우선순위는 [회수한 사용자 지시](docs/recovered-user-instructions.md), [구현 목표](RECONSTRUCTION.md), [사용자 작업별 제품 상태](docs/reconstruction/PRODUCT_STATUS.md)에 있습니다.

| 작업 | 확인한 상태 | 다음 작업과 자료 |
|---|---|---|
| 원 CAD의 Hex 혼합 메시 | HexMe 54/63. 기본 17/17, 난형 15/15, 산업형 22/31. 별도 실무 CAD 0/10 | M8·S6 곡면 편차, 실패 CAD의 첫 불량 경계와 재시도 예산을 조사합니다. [63종 표·실제 단면](docs/mesher-evidence/2026-12-02/cavity-repair/README.md) · [남은 모델·재현 명령](docs/hex-meshing-next-session.md) |
| 피라미드 없는 실무 혼합 메시 | 원 CAD 누적6/10. 12월7일 V6 블록이 자동 경계 분할로 추가 합격. 이전5종 전체를 이번에 재계산한 것은 아님. 보관 Tet4 최초 비교4/5, 기존 CalculiX2.23 선형 패치 통과 | 브러시는 초기Tet 품질 미달, 덕트는 전체115면 Tet생성 이후 국부품질, 흡입마운트는 원CAD 경계곡선 불일치 수리가 남는다. 먼지통의 이전30/60분실행은 완성메시가 없고 중간10,546,497Tet를 품질합격으로 세지 않는다. [새 V6·산업형 결과](docs/mesher-evidence/2026-12-07/README.md) · [이전10종 관측](docs/mesher-evidence/2026-12-03/pyramid-free/README.md#seed-diagnosis) · [실행·재개](docs/pyramid-free-meshing.md) |
| 공식 Tet의 순수 Hex 변환 | 63종 중 55종 저장·독립 검산, 그중 40종은 모든 셀이 scaled Jacobian 0.1 이상 | 남은 8종의 메모리·정밀도와 공식 curvature/box 입력을 확인합니다. [형상별 결과](docs/mesher-evidence/2026-12-02/independent-hexme/thex-catalog-addendum.json) |
| 덕트 중립면 | 115면 중 82번 한 면. 최종 거리 보정으로 1,402패치 BREP의 8,412점 중 202점이 목표 0.0001 mm 초과. 최대 0.0005658 mm | 샘플과 원본을 고정하고 벽 지지면 전환부를 처리합니다. 649패치 후보는 다음 분할에서 동일 좌표의 법선 근 찾기가 중단됩니다. [전체 수치·CAD·저장 결과](docs/adaptive-medial-research.md) |
| Tet 최적화·해석·배포 | Linux 직렬 Tet 최적화 재개와 Qt 저장·재열기 검증. Windows 소형 모델 검증. 복잡 형상의 자동 중립면, 섬유 응답 일치, Windows 대형 모델·전체 설치 수명주기는 미완료 | [플랫폼별 실측과 미달 항목](docs/mesh-closure-20261202.md) · [검증 범위](docs/validation-coverage.md) |

**코드와 문헌.** 단일 솔리드 Hex 알고리즘은 `HybridMeshingStrategy` 객체를 `HybridMeshPortfolio`에 전달해서 추가합니다. 요청·선택·검증은 Qt와 분리되어 있고, 기본 Cartesian/HXT와 박판 재시도도 같은 계약을 사용합니다. 중립면의 `AdaptiveMidmesh`와 `CubicMedialPatches`는 점·오차 계산을 교체할 수 있습니다. 새 요소군이나 파일 형식에는 별도 판독·검증 구현이 필요합니다. [외부 Python 호스트 예제](docs/meshing-design.md) · [Hex Me If You Can 원문·공식 코드·DOI·라이선스](docs/research/adaptive-hex/README.md) · [문헌별로 실제 적용한 부분](docs/research/adaptive-hex/cavity-repair.md)

**통합과 재현.** [PR #9](https://github.com/pikachu444/REA-BeidPrep/pull/9)의 실제 CAD·MSH 패키지와 [PR #10](https://github.com/pikachu444/REA-BeidPrep/pull/10)의 덕트·중립면 13개 연구 커밋이 같은 이력에 있습니다. 원래 CAD 지지면과 접선 보존, 거리 영점의 구간 탐색을 함께 사용합니다. 세 종류의 이전 계산점 캐시를 당시 코드로 생성해 재계산 없이 읽었습니다. 별도 Python 프로그램이 S6 두 패키지를 열었을 때 품질 하한 0.025에서 Hex8 3,631개, 0.03에서 22개 후보를 선택했습니다. [재실행 가능한 검증](tests/test_hybrid_mesh_portfolio.py) · [단일 솔리드 CAD·MSH·옵션 원본](docs/mesher-evidence/2026-12-02/cavity-repair/meshes/REA_M8_S6_S26_meshes.zip)

새 checkout에서 `git switch main`과 `git pull --ff-only` 후 `git status --short --branch`로 시작점을 확인합니다. Hex 검증은 `python -m pip install -e '.[cad,dev]'`와 `python -m pytest -q tests/test_hybrid_mesh_portfolio.py`로 실행합니다. Linux에서는 Gmsh의 시스템 OpenGL/GLU 라이브러리가 필요합니다. 중립면은 [고정 PythonOCC 설치와 검사 명령](.github/workflows/prep-tests.yml), 원형·계산점·세 후보의 BREP는 [저장소 내 덕트 재개 패키지](docs/research/adaptive-medial-checkpoints/duct-face82-restart.zip), 압축을 푼 뒤 실행할 명령은 [덕트 연구 기록](docs/adaptive-medial-research.md)에 있습니다. 아래는 당시 환경·시각과 작업 경위를 보존한 기록입니다.

## 덕트 연구의 12월 2일 기록

## 12월 2일 최종 판정

이 연구를 마감했습니다. 82번 전체 면의 0.0001 mm 정밀 목표는 미달입니다. 가장 정밀한 후보는 1,402개 연결 패치였고, 저장 BREP 8,412점의 최대 양측 거리 차는 기존 검사 0.0007154 mm, 같은 표본·같은 형상에 최종 거리 보정 적용 시 **0.0005658 mm**였습니다. 0.001 mm 초과 0점, 0.0001 mm 초과 202점입니다. 면 꼭짓점에서의 대표 두께는 1.22 mm입니다.

세 후보의 실제 재열기 최대 잔차는 기존 분할 0.0007154 mm(1,402패치), 경계 분할선 추가 0.0022540 mm(649패치), 빈 극점을 보정하고 처음부터 적합한 경우 0.0120295 mm(312패치)였습니다. 국소 비교는 동일한 12패치·72개 독립 점에서 0.00080008 → 0.00020168 mm였습니다. 실제 경계 468점의 거리 차이도 1e-7 mm 초과 257 → 5 → 0건으로 줄었습니다. 가장 마지막 보정은 기존 완성 형상의 재측정과 국소 시험에 사용했으며 새 형상을 처음부터 다시 생성하지 않았습니다.

[전체 결과와 시간·품질 수치](docs/mesh-closure-20261202.md) · [기하학 실측](docs/research/adaptive-medial-checkpoints/duct-dec02-full-results.json) · [원본 CAD·세 후보 BREP·독립 검증 원자료](https://chatgpt.com/library?file_id=libfile_fde3_f-4aa38c0884948191a65260a5e7eb1d54_a55d9dfdc8088191b0af2ce7a63d18f8&account_id=personal)

## 이전 작업 기록

## 12월 2일 재개

14:22 KST에 원래 PSU 덕트 82번 면, 목표 0.0001 mm, 저장 BREP 재열기와 독립 검사를 확정했습니다. 계산 제한은 15:10, 종결은 15:25입니다. 이전 측정의 최악 12개 패치를 대조하니 차트 내부의 세로 좌표 0.9450~0.9528에 모였습니다. 그 주변 세 줄의 측정 분할을 추가한 경우와 기존 방식을 같은 원형에서 비교합니다. 완전히 검사한 마지막 분할까지 저장해 제한 시간 뒤에도 CAD 형상을 평가할 수 있습니다. 원래 거리 계산이 실패하는 좌표도 별도로 확인합니다.

복구 파일의 원형·기준 BREP와 23,646점은 Python 3.10.22, PythonOCC 7.7.2, NumPy 1.26.4, SciPy 1.11.4에서 읽었습니다. 단일 면을 검증합니다. 대조 방법과 통합 결과는 [이번 작업의 판정 기준](docs/mesh-closure-20261202.md)에 모읍니다.

당시 적응형 중립면 연구의 마지막 상태는 [보존 커밋](https://github.com/pikachu444/REA-BeidPrep/commit/cfdbf8e693302caed0d562e34b17faa52193053c)에서 열 수 있다.

## 현재 결과와 다음 작업

- 실제 원형의 중립점 탐색을 끊던 두 거리 오류를 수정했다. 원형 surface의 pcurve를 경계로 사용한 구간은 잔차 **2.92e-10 mm**, Grad+Tree 후보를 합친 구간은 **8.67e-8 mm**다. 후자의 최단거리는 독립 UV 격자·16개 시작점 최적화와 **1.77e-14 mm** 차이로 일치했다.
- 거리 함수의 표현 변경은 **`--parametric-boundaries` 명시 옵션**이다. 기존 native 값은 별도로 기록한다. 원본을 변경하거나 기존 native 값과 동일하다고 보고하지 않는다.
- 현재 전체 선택 면 계산은 `/workspace/scratch/6b904b1c966e/midmesh-duct-cubic-09`다. face82 전체 chart, 주요 면 전환 정렬, 좁은 경계 초기 분할, 원래 pcurve 연결점을 사용한다. 4차 분할은 1,622패치·최대 복합 오차 0.000355572 mm였고, 5차 분할은 1,979패치·0.00141112 mm로 새 경계 구간의 오차를 발견했다. 해당 구간을 추가 확인 중이며 최종 합격 BREP는 아직 없다. 끝나면 `verify_medial_patches.py`와 `render_medial_improvement.py`로 저장 곡면·법선·인접·독립 표본을 확인한다.
- Native 검사 **5개**를 재실행해 통과했다. 복구·불량 캐시 거부를 포함한 관련 순수 수치 검사 **21개**도 통과했다. 이 수를 제품 기능 완료율로 사용하지 않는다.
- 이전 native 거리 실행 `-06`은 1,869패치·218미달·최대0.00138354 mm에서 다른 거리 불연속으로 끝났다. 새 거리 모드 `-08`은 계산점을 보존하고 경계 집중 분할을 쓰는 `-09`로 이어갔다. 과거 344패치 BREP의 연결·방향은 정상이나 정확도는 미달이다.

## 중단 후 복구

현재 코드에는 `--resume-mesh 이전결과폴더`가 추가되었다. 점뿐 아니라 분할 단계, 패치 계수, 이미 측정한 오차, 전환선 좌표를 `mesh-state.npz`에 60초마다 원자적으로 저장한다. 재개할 때 `--resume-points`도 같은 이전 폴더로 지정한다. 입력·옵션·계산 코드·Python/PythonOCC/NumPy/SciPy 버전이 다르면 자동 재사용을 거부한다. 출력은 새 폴더를 지정하고 시간·분할 예산은 늘릴 수 있다.

복구 검증: 곡면 수치 사례는 단계 종료·오차 측정 도중 중단 후 좌표/연결/두께/오차가 연속 실행과 완전히 같았다. 실제 CAD 시험편은 6개 배열과 저장 BREP 바이트가 모두 같았고 양쪽 최종 검사를 통과했다. NaN 오차가 합격으로 처리되지 않도록 불량 캐시 검사도 추가했다. 정점 추가·분할 단계 전환 도중 SIGINT를 주입한 두 경우도 수정 후 재개 결과가 동일했다. 파일 기록 중 중단 시 직전 정상 파일 보존도 독립 검토자가 확인했다. [원시 CAD 재개 결과](docs/research/adaptive-medial-checkpoints/native-mesh-state-restart.json).

**당시 실행 중이던 `-09`는 이 기능을 읽기 전에 시작되어 점 저장만 한다.** 계산을 강제로 재시작하지 않았다. 기존 점 지문의 보조 함수·실행 환경 범위를 확장했으므로 이전 점은 새 코드에서 그대로 재사용하지 않는다. 이번에 점 계산 모듈이 전혀 바뀌지 않았음을 확인하고 `parametric-cache-schema2`로 옮긴 기록은 [지문 확장 기록](docs/research/adaptive-medial-checkpoints/point-schema2-migration.json)에 있다. 아직 보존 압축본 revision1은 이전 코드 `b65fd134`와 호환되며 새 복구 파일은 다음 압축본 갱신에 포함한다.


[REA_adaptive_medial_checkpoint.zip](https://chatgpt.com/library?file_id=libfile_fde3_f-0568565217008191bb7fdca8f6366e36_a55d9dfdc8088191b0af2ce7a63d18f8&account_id=personal) **revision1 / 저장 버전1**을 확인했다. 원형, 비교 baseline, 새 거리 모드의 완료점과 지문, 실행 조건, 재개 명령, 수정 전후 그림을 포함한다. 이전 native 계산 자료는 `legacy-native` 아래에 유지했다. ZIP 전체 항목 읽기 검사를 통과했다.

코드 기준은 원격 `b65fd134`이며 이후 보고서 변경은 점 계산을 바꾸지 않는다. 계산 중 점은 60초마다 원자적으로 갱신한다. 지문이 다른 점은 자동 재사용하지 않는다. 원의 축상점 예외 회복만 추가된 변경은 이전에 반환된 성공점 경로를 바꾸지 않는다는 근거와 지문 비교를 남겨 제한적으로 이어갔다.

직접 Git HTTPS 연결 대신 연결된 GitHub API로 동일 tree를 게시했다. 로컬 commit ID와 원격 commit ID는 다르므로 새 세션은 원격 브랜치에서 시작한다. 기존 원격 이력을 강제 덮어쓰지 않는다. 자세한 변경·출처·원시 수치는 [연구 기록](docs/adaptive-medial-research.md), 그림은 [거리 오류 수정 비교](https://chatgpt.com/library?file_id=libfile_fde3_f-bd4a9e3fd7d48191a7257f4487a12b16_a55d9dfdc8088191b0af2ce7a63d18f8&account_id=personal)에 있다.

---

아래는 이 독립 브랜치를 시작한 시점의 기반 작업 기록이다. 현재 시작점은 이 문서 맨 위의 표와 통합 기록에 있다.

## 12월 3일 통합 전 복구 기록

**PR #8 시점의 복구 기준입니다.** HexMe 원 CAD 63종에서 혼합 메시를 생성한 형상이 51종에서 54종으로 늘었습니다. 추가 통과는 M8·S6·S26이고 기존 통과 형상은 모두 유지됐습니다. 별도 엔진·가전·전자제품 CAD 10종은 같은 자동 설정에서 모두 탈락했습니다. 12월 2일 23시 41분(한국시간)에 병합된 제품 커밋의 GitHub 검사 13개가 모두 통과했습니다. [제품 변경과 병합](https://github.com/pikachu444/REA-BeidPrep/pull/8) · [Linux·Windows 제품 검사](https://github.com/pikachu444/REA-BeidPrep/actions/runs/46905578278) · [Windows Netgen 검사](https://github.com/pikachu444/REA-BeidPrep/actions/runs/46905578467) · [63종 모델별 결과와 외부 10종](docs/mesher-evidence/2026-12-02/cavity-repair/README.md)

**기존 결과 열기** — 아래 ZIP을 풀고 원하는 모델 폴더의 `report.json`을 REA에서 열면 됩니다. M8과 S26은 한 가지씩, S6은 Cartesian과 HXT 두 가지가 들어 있습니다. 네 패키지 모두 새 폴더에서 REA의 저장 메시 판독기로 읽었고, Gmsh 4.15.2에서 체적 요소 수를 대조했습니다. 다음 개발은 M8·S6의 곡면 오차와 남은 산업 형상의 실패 위치에서 이어갑니다. [원 STEP·메시·생성 설정·측정 보고서 ZIP](docs/mesher-evidence/2026-12-02/cavity-repair/meshes/REA_M8_S6_S26_meshes.zip) · [다음 작업과 재현 명령](docs/hex-meshing-next-session.md)

## 12월 2일 적응형 Hex 후속

순수 Hex 변환은 같은 V6의 기준 미달 요소를 3,748 → 43개로 줄였다. 새 CAD의 혼합 메시는 Cartesian과 방향장/HXT를 같은 품질 조건으로 평가한다. HexMe 63종 시험과 형상별 후보, 브래킷·V6 측정값, 검증한 솔버 프로필, 재현 명령은 [알고리즘·전체 결과](docs/adaptive-hex-meshing.md)에 있다. [원저자 자료와 구현 근거](docs/research/adaptive-hex/README.md)도 저장했다. [PR #6](https://github.com/pikachu444/REA-BeidPrep/pull/6)에 코드와 검증 자료가 있다.

## 12월 2일 마감

Linux Tet 최적화 저장·재개와 프로젝트 복구는 통과했습니다. 덕트 82번 면의 전체 저장 BREP는 연결·법선이 정상이고 가장 정밀한 후보의 최대 잔차는 같은 8,412점에서 기존 거리 측정 0.0007154 mm, 보정 측정 0.0005658 mm였습니다. 0.0001 mm 정밀 목표는 미달로 종결했습니다. 각 후보의 실무적 해석, 혼합·순수 Hex, Windows·섬유의 현재 판정은 [최종 보고](docs/mesh-closure-20261202.md)를 따릅니다.

## 12월 1일 당시 이어서 구현 중이던 변경

검토한 복구·복잡 CAD 후속 구현은 [PR #4](https://github.com/pikachu444/REA-BeidPrep/pull/4)로 기본 브랜치에 반영했습니다. 당시 작업 브랜치는 `codex/meshing-resume-and-windows-20261201`였습니다. 새 작업은 Windows의 작은 화면에서 CAD 조작에 도달하도록 수정하고, 중단된 native 최적화의 실제 worker·GUI 재개를 연결하며, 섬유 파단 차이와 중립면 왼쪽 영역을 좁혀 검증합니다. 전체 기능 구현은 계속 진행 중입니다.

새 세션은 먼저 [원래 지시](docs/recovered-user-instructions.md)를 읽고 최신 `main`과 로컬 변경 상태를 확인하십시오. 아래 상세 관측을 다시 실행하기 전에 [복구 파일](#복구-파일)과 [복원 명령](docs/mesh-recovery.md)에서 완료 자료를 회수합니다.

최신 기본 브랜치 확인: 검토본 `0235a7b`의 일반 CI11개가 모두 통과했고 `820f5e1`로 병합했습니다. 실제 Windows 백업55검사가 통과했으며 설치된 한국어 글꼴 선택을 보강한 보고서 렌더의 한글 glyph 경고도0건입니다. 별도 Netgen 설치·실제 GUI·저장 경계75검사는 앞선 `87b8707`에서 통과했습니다. 이 Windows 결과는 새 작은 화면 수정이나 새 native 재개 기능의 통과를 뜻하지 않습니다. 원시 로그·최종 CI·병합 기록은 `continuation-ci-checkpoint14`에 보존합니다.

- **현재 후속 PR:** [PR #5](https://github.com/pikachu444/REA-BeidPrep/pull/5)의 첫 원격 체크포인트5a2cf92는 일반CI10성공·native-render1실패입니다. 실패는 새 화면검사에서 XCB Tab 포커스를 얻지 못한4조건입니다. 활성창을 확인하지 않고 입력을 보내던 시험을 수정했고, 비활성창0개/활성화 뒤8개 위젯 방문 반례와 offscreen6검사를 통과했습니다. 제품 코드는 이 수정에서 바꾸지 않았으며 XCB 재실행으로 종결해야 합니다. 별도 실제 Windows 설치/GUI는5a2cf92에서 통과했습니다. 같은23면 CAD의1,886 Tri/5,057 Tet, 작업영역1024×728/frame984×688에서 보이는 Adopt 클릭·Undo·패키지/native 재열기를 확인했고 관련81검사도36.57초에 통과했습니다. 그림·로그는 `continuation-ci-checkpoint15`에 보존합니다. 로컬 offscreen6검사 통과를 XCB/Windows 통과로 확대하지 않습니다.
- **정확 최적화 저장:** Linux 직렬 Tet `ms` 호출 경계에서 원래 native Mesh·LocalH 레이어/alias·크기 제한·고정점을 저장합니다. 소형3사례 새 프로세스의 배열/질의 exact와 기본 CAD/일반최적화 잠금 회귀를 독립 검토했습니다. 통합83검사도 실제 native 포함 전부 통과했습니다. worker·GUI 재개 연결은 후속 개발 중이며 [지원 범위](docs/native-volume-checkpoint.md)를 따릅니다. `.ngopt`에는 원래 실제 runtime/CPU·ABI가 필요하므로 소스만 재빌드한 환경의 정확 재개를 보장하지 않습니다.
- **완료 결과 재사용:** 실린더 헤드 혼합123,059요소는 생성·정상 메뉴 채택·제한된 native 해석까지 확인했습니다. 브러시799,662Tet는 메시 재계산 없이 실제 앱 작업을 확인했습니다. 완전 후보 폴더와 프로젝트를 모두 보존합니다.
- **현재 구현:** 중립면 오른쪽42.02mm² 영역의 거리·접선 검토는 통과했고 왼쪽·전체 덕트는 미완료입니다. 원래 support ray를 쓰는 별도 선택 내부판정은 모호한 관통공 교차 누락을 수정해 독립 검토를 마쳤습니다. 기존native schema3/4는 그대로이고 새schema5만 사용합니다. 작은 왼쪽영역은70점→153점으로 보강해 내부오차가0.002086→0.000443mm로 줄었지만 경계0.001181mm로 미수용입니다. 브러시의 실제 원래크기장 최적화는 저품질31,794→31,630개(0.52%)만 줄었으며 큰 품질 개선은 계속 열려 있습니다.
- **섬유 후속:** 공개 FAIL 카드에서 역추정한 기준을 쓴 별도 실험의 하중 RMSE는0.51018%입니다. 원래 기록의 배열 해시와 정확히 같은 float32 매핑을 재구성해 축 값만 바꾼 공식 솔버1회(80.15초·272.06MiB)에서도0.51002%로 거의 같았습니다. 원시TH/11개A를 독립 검산했으며 이전 실험 대비 삭제105245→105093과 공통103572의15.1µs 지연은 구분합니다. 원본 대비 후반59개 대54개/공통52개 차이는 남습니다. 기본값의 과거34.17%와 원래 calibration profile 미회수는 계속 열려 있습니다. 새 축 실험은 제품 기본값 변경이 아니며 [보고서](docs/reconstruction/FIBRE_TUTORIAL_VALIDATION.md)에 입력·그림·차이를 정리했습니다.
- **새 백업 저장 완료:** revision7 원자료6,885파일과 후속01을 유지하고, 섬유 제한실험·새 중립면 거리 진단·Windows 복구 기록을 후속02에 추가 보관했습니다. 후속02는25.23MB 압축본이며389경로·120.2MB를 실제 새 폴더에 복원하고 작성자와 통합 담당이 내용·권한·독립 사본을 대조했습니다. 진행 중인 새2D 계산·네이티브 최적화 재개·Windows 화면 수정은 이 컷오프에 들어 있지 않습니다.
- **이어갈 때:** 중립면의 완료 point checkpoint를 그대로 재사용하고 변경된 원형·알고리즘에는 재사용하지 않습니다. 이미지 재표시는 원시 배열만 읽습니다. 기존90조건·실패 관측을 일괄 재실행하지 않습니다.
- **기타 열린 요구:** 섬유 재료 하중/파단 응답, Windows의 대형 GUI·설치/업데이트/제거, 원제품 동일 조건 비교는 완료하지 않았습니다.


| 작업 | 현재 확인 | 다음 동작 |
|---|---|---|
| 구조화 곡면 경계 | native 1D 분할 보존과 CAD 투영을 통합한 같은 원본 재측정: V6 380면/캠 하우징223면 유지, 열린 경계·비다양체·중복 요소0. 20.848/29.140초, 343.0/286.4MiB. 최소 Quad scaled J는0.403/0.305입니다 | 통합 확인 완료. 10° 미만 Tri 87/30개와 촘촘한 메시 비용은 남습니다. 이전 native-sizing만의22.118/25.626초와 다른 배치입니다 |
| 독립 Hybrid 조립체 | 동일 Netgen CAD·저장183,552Tri를 재사용하고 완료15부품core 판정에서 재개해 Framework 전체336,930Tet/104,836절점을70.95초에 생성했습니다. 실제 메뉴·표시·전체채택·Undo/Redo·저장104.88초/2,501.2MiB, 새프로세스복구·RAD40.01초/1,992.3MiB | Hex/Pyramid0인 명시 Tet fallback 성공입니다. 원본·선택·캡처경계 보호와 이동패키지 재개도 확인했습니다. 메모리 여유58.82MiB로 다른 대형 입력의 보장은 아니며 원래 native crash·첫GUI 제한종료를 보존합니다 |
| 조립체 계산 재개 | 완료1D/2D를 source/settings/Gmsh/원형 소유와 원자 저장합니다. 실제 Framework1D 57,858절점·59,646선을 새 프로세스에서 읽고 좌표·매개좌표를 독립 대조했습니다. 짧은 Unknown 곡선 판정도 전체 곡선이 원래 vertex 허용영역 안에 있는 실제 퇴화만 허용하도록 보강·재검토했습니다 | `.hybrid-recovery` 전체를 보존합니다. 수치하한 변경 뒤 새1D도 별도 캐시에 보관합니다. 1D는2D/체적 후보가 아닙니다 |
| Quad의 CAD 투영 | V6/Framework 덮개의 Quad-Only28.91/34.13초, Quad-Dom25.10/21.61초. 네 조건 모두 전체380/481면 보존·열린 경계0·뒤집힌 Quad0입니다. callback 인터럽트도 수정·재검토했습니다 | 잔여 Tri와 기존 Netgen 고정경계의 CAD 미세오차를 별도로 보고합니다. Framework Quad-Only 및 V6 Quad-Dom에는 scaled J<0.1 Quad가 각각1개 남습니다 |
| 자동 중립면 | cubic 적응 적합으로 전체 PSU duct가81.95초·290.7MiB에24면의 partial BREP를 반환했습니다. 새 cell 내부/3D 경계 검사로 기존 후보의 기준 초과를 거부합니다. V방향 검사 누락과 projection pruning은 수정·독립 재검토했습니다 | 2개 연결성분·일대다 벽 대응·표시 누락2면이 남습니다. 더 촘촘한 벽쌍은 저장 pre-trim BREP로 native crash 뒤 재개했으나 독립 내부1표본이1e-4mm를 초과했습니다. 새14,448점 checkpoint를 재사용해136.83초 작업을41.21초에 재개, 신규중앙점풀이0·동일BREP를 확인했습니다. 재개계약의 동시쓰기 P2도 수정·독립 종결했습니다. 단일벽 내부9,656/경계1,206표본은 통과했으나 전체 재개102.49초·328.6MiB는 접합경계 초과로 두께unavailable·partial입니다 |
| CAD 실패 위치 | OCCT 삼각분할 실패의 정확한 원래 face ID·상태를 worker에서 GUI로 전달합니다. 실제 흡입 팬 마운트의 face206은 SelfIntersectingWire로 실패하며 원형을 수정하거나 부분 메시로 성공 처리하지 않습니다 | bbox Locate를 실제 Qt/VTK에서 확인·통합했습니다. 저장프로젝트+실패기록으로 재임포트/재메싱 없이11.47초에 재개했고 stale표시/렌더실패 P2도 수정·독립 재확인했습니다. CAD 수리 성공은 아닙니다 |
| 명시적 Tet→Hex | V6 저장155,518Tet→622,072Hex, 변환6.812초·187.5MiB. 공유면/체적 유지·Jacobian양수. 빈 CAD 창의 정상 메뉴에서 완전한 백업패키지를11.875초에 다시 표시, 전체869.3MiB | 기본J하한0.1 미달3,622개로V6채택불가. ULP·공유CAD내부면·화면실패복구 P2 수정·독립종결. 작은2부품8Hex/23절점만 native 채택·저장 확인. 원래9옵션 성공수에 합산하지 않음 |

최신 표면 배치는 `structured-integrated-cad-projection-20261201`, `cad-quad-constrained-v1-20261201`, `cad-quad-constrained-dom-v1-20261201`입니다. 중립면은 `midsurface-duct-verified-checkpoint-full-02`가 최신 기본 경로의 전체 partial이며, 조립체는 별도 worktree의 `evaluation-output/assembly-continuation`에 있습니다. 장시간 계산 전에 기존 배열·완료 단계와 각 배치의 실제 코드 기준을 먼저 읽습니다. 아래는 PR #4 병합 전의 변경별 기록입니다. 원격 체크포인트c2c43e6의 CI11개가 모두 통과했습니다(Linux/Windows document와 실제 PythonOCC·대표native 해석 포함). 이후 검토종결 통합본은 생성 혼합 채택169검사, 면그룹92검사, 고정경계/annulus16검사, 새 Engine/프로필52검사, 법선/부분캐시30검사를 통과했습니다. native 결과판독은11통과·공개 corpus 미설정4건 skip이며, 별도 실제10프레임/Qt 검토는 완료했습니다. 좁은feature 통합의 실제 Netgen/GUI 모듈33검사도45.05초에 통과했습니다. 직사각형의기존coarse8개 기대값은변경전에도native최소경계보존으로10개였으며,제품하한을바꾸지않고local1mm격자200개·원형면적·변길이상한을검증하는fixture로바꿨습니다. 서로 겹치는 검사 수를 합산한 기능 완료율은 만들지 않습니다. 원격 c30315c의 새CI는7성공·3실패·Windows matrix1취소입니다. 실패한기존QUAD 속성변경guard는제품회귀로수정했고독립검토와통합105검사를통과했습니다. 빈/주석-only 요소헤더의기존누락도같은계약으로보완했습니다. 원래Engine대조는추가3output카드만별도로허용하고시간/물리bytes를보존하는수정으로독립검토33검사·실제prepare18.38초를통과했습니다. 원형보호검사mock의새선택인자호환24검사도통과했습니다. 수정한a2df0cb7에서전체CI11개가모두통과했습니다. 이전실패와취소기록은별도로보존합니다. 내부Tet품질경고의통합21검사와Tet→Hex 저장/재열기17검사도통과했고저장CAD체적재열기를검사하는CI에기존native품질라이브러리빌드를명시했습니다.

후속 Netgen 경계 재사용 API는 원형 31개 native library·CAD 소유·설정에 묶인 경계 및 부품별 core checkpoint를 구현했습니다. Framework `framework-netgen-boundary-hybrid-v2`는400.45초·801.1MiB에15부품 판정과 prepared checkpoint를 완료한 뒤 최종 집계에서 제한 종료했고, v3가 이를 재사용해 완결 후보를 만들었습니다. 최종 실제GUI 원자료는 `rea-netgen-hybrid-ui/evaluation-output/framework-netgen-hybrid-gui-v2`이며 `.caeprep`·RAD·`portable-completed-result` 전체를 보존합니다. 최초GUI 메모리실패 v1은 별도입니다. 동등한 임시 메시 객체만 일찍 해제한 변경은 원본·품질 검사와 독립 검토를 통과했습니다. 같은 내용의 경계 패키지는 경로만 옮겨도 완료 캐시를 재사용합니다.

Tet 변환의 최초 실제 V6 패키지·파일선택·전체 외피 표시는24.673초·846.2MiB에 완료했습니다. 두 P2를 수정·독립 종결했고 통합검사60개가 통과했습니다. 이어 빈 CAD 창에서 바로 여는 정상메뉴를 연결해 복원백업만으로 재열기11.875초/전체15.559초·869.3MiB를 확인했습니다. 새 측정은 `tet-hex-menu-recovery-v6-20261201`, 이전 배치는 `tet-hex-package-v6-20261201`이며 낮은 품질 때문에 native 생성/채택은 계속 차단됩니다.

Pyramid의 별도 소스 수정본은 기존6아핀 조건, 자유 apex 진동, 순수 Hex/Tet 회귀와 실제 Fortran 모듈96조건을 통과했습니다. [소스·격리 빌드·측정·한계](docs/research/pyramid5-native-20261201/README.md)를 보존했습니다. LAW1·Isolid17·Ismstr4·한 process/thread의 실증이며 기존 배포본 차단을 해제하지 않습니다. 검증된 실제 실행파일 쌍만 선택하는 제품 Runner 프로필과 단계 사이 입력/RST 재검사를 통합했고, 실제3요소 혼합모델의 재시작117곡선이 연속실행과 같았습니다. 생성후보 채택·저장·내보내기를 연결했고 실제1,108요소/376절점 혼합의 정상 GUI·Undo/Redo·새프로세스 재열기·제한된 강체병진을 확인했습니다. 모델 단위 requirement 없이 주석만으로 Pyramid를 승인하지 않습니다. native Tet animation 판독·캐시 호환을 수정했고 실제10프레임 원자료에서 후처리를 복구했습니다. 새 Engine은 DISP/VEL/VONM을 출력하며 한 번 실행한3요소 아핀 모델의 실제10프레임·TH·Qt 선택을 독립 검토했습니다. 전체 TH 응력 오차는1.11e-4 미만으로2e-4 기준을 유지했습니다.

곡면 중립면의 국소 접합 helper와 원래 UV 영역 밖 조각만 제외하는 진단을 통합했습니다. 두면 국소의 연결·거리 검사는 통과했지만 fresh 전체29면/2연결성분/branch14가 남아 자동 추출의 기본 hook에는 넣지 않았습니다. 후속 면그룹 최소거리의25개 점과2,205점 재개자료는 보존됐으나 자유XYZ 풀이의 branch 점프 때문에 source82 patch 적합은 실패했습니다. 선택형 원형 법선/최초 내부구간 풀이와 원래 pcurve Coons 영역으로 분기 점프를 줄였습니다. 169점의 inside·균형, 초기구간 판정과5초/예외시 부분캐시를 독립 검토했습니다. 후속 source82 fit은135.22초/172.8MiB에서 native SIGSEGV로 종료했고 47×37 적합 최대오차0.03812mm로기준미달입니다. 저장1,961점을 보존해15.31초에100개만 추가하는 재개를 확인했고, 다음127.14초/171.6MiB 작업은2,061점 재사용·1,662점만 추가해3,723점 격자를 완료했습니다. 오차0.02219mm로여전히적합미달이며더큰균일격자대신최근접면전환과오차위치를진단합니다. 종료 근본원인과 전체곡면 적합·덕트 연결은 미해결입니다. 후속은 최근접 원형 면이 바뀌는 선을 따라 나누는 `MedialTransitionSampler`로 구현했습니다. 원래82면의 국소4.71482mm²는 실제2면·공유edge1·한성분과 독립거리검사를 통과했으나, 오른쪽 전체영역의 cell 검사에서는 최대1.98945e-4mm가 남아 미수용입니다. 원형/면쌍/group/domain/bracket이 다른 저장점은 거부하고 검증 중 취소에도 완료점만 보존합니다. 이 선택형 helper와 진단 코드는 독립 검토와 통합33검사를5.65초에 통과했고, CI의 실제 PythonOCC 작업에도 추가했습니다. 기본 자동 추출/전체 덕트 GUI 성공으로 연결하지 않았습니다. 현재보존5,179점과 새로운 실패구간만 이어 계산하며 [실제 그림·재개법](docs/complex-midsurface-check.md)을 따릅니다.

추가 V6 저장경계 기반 Hex 실험은 원래380면·60,968Tri와 Hex376/Pyramid1,058 코어를 유지했지만 최종Tet품질이 미달해 후보 게시를 거부했습니다. 원래 face39의 고정 삼각형은 어떤 인접Tet도 현재 품질하한을 넘을 수 없는 상계를 갖습니다. 첫 API346.36초 결과와 준비자료를 보존했고 첫 peakRSS는 supervisor 기록 오류로 미측정입니다. 후속 fill 진단만33.81초/855.1MiB로 재개했습니다. 이제 제품은 긴 core 계산 전에 고정 외피의 Tet 품질 필요조건을 검사합니다. 실린더 헤드의 기존172면/39,780Tri를 재사용한 최종제품 API는164.08초/665.96MiB에 Hex4,059/Pyramid3,906/Tet115,094를 생성했습니다. 원 경계/core와 모든 요소의 품질을 유지했고 독립 검토를 마쳤습니다. 해당 대형후보의 실제 Mesh메뉴/4개파일선택/전량채택·저장·새process·제한된강체병진·10A/cache/실제결과버튼을102.44초/1.287GiB에통과했고독립검토를마쳤습니다. 변형응력검증으로확대하지않으며 caeprep에는native와출처/보호경로만,원CAD/면mapping은외부완전후보에보존됩니다. 브러시 하우징 좁은 CAD 경계 보강으로 전체1,873면의173,316Tri 및799,662Tet를 얻었지만 저품질 요소가 남습니다. 원형의 얇은 면·근접곡선만 보강하는 변경과 보고서/이미지를 독립 검토 뒤 통합했습니다. 내부Tet품질31,794개경고도제품에연결했습니다. 큰GUI는처음표시/경고12.03초에통과했으나채택중메모리제한종료,preview수명개선뒤전체채택/전량대조/Undo는통과했으나Redo에서2.5GiB를초과했습니다. 닫힌 대화창·작업·VTK 참조수명을 수정한 뒤 같은 예산의 전체 GUI를106.02초/2,293.79MiB에 통과했습니다. 독립 검토와 통합21검사를 종결했고 정상 메뉴·파일선택·채택, QAction Undo/Redo, 제품 API 저장·새process·RAD 재읽기를 확인했습니다. 원자료는 `rea-brush-housing-gui/evaluation-output/brush-session/gui-v4`와 이전v1~v3, 독립 검토는 `brush-gui-lifetime-independent-review-20261201`이며 Tet 품질은 계속 주의입니다.

별도 push-only Windows Netgen 검사에서는 `c2c43e6`의 기존 source 복구2조건과 새 native optimizer 시험1조건이 실패했습니다(실제 설치·표면/체적 생성 단계는 통과). 이는 위 PR 연결 CI11개 성공과 구분합니다. 로그는 `continuation-ci-checkpoint11/netgen-windows.log`이며, Windows에서 과거 POSIX 절대경로를 판정하는 제품 코드와 test의 DLL 초기화 순서를 수정했습니다. 통합40개 경로 보호 검사와 실제 native 품질10개 검사를 통과했고, 이후 `87b8707`의 실제 Windows 재실행75검사에서 수정 확인했습니다. 원본 보호 조건을 삭제하거나 실패를 skip하지 않습니다.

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
| [REA_complex_meshing_continuation_checkpoint_20261201.zip](https://chatgpt.com/library?file_id=libfile_fde3_f-63a45f9dc6788191be0ae38d07214480_a55d9dfdc8088191b0af2ce7a63d18f8&account_id=personal) | revision7·보관 버전6, 원시6,885파일과 원래 인덱스를 포함한6,886경로·505,394,827B입니다. 기존 자료 전량에 실린더 헤드의 대형 GUI/native10프레임, 브러시799,662Tet의 앱검증·초기실패, 중립면 국소분할과 partition02까지 추가했습니다. 동일한 내용만 공유하는 v2 형식이며 모든 경로의 내용·권한과 원래 인덱스를 전량 대조했습니다. 논리 복원 용량1.786GB이므로 최신 스크립트와 `--max-mib 2048`을 사용합니다. 큰 전체를 디스크에 다시 푸는 검사는 하지 않았고 소형 실제 복원과 전량 스트리밍 대조를 구분합니다. 이후 right-strip/left·Tet 최적화·섬유 재회수 자료는 별도 후속 묶음 대상입니다 |
| [REA_continuation_followup_01_20261201.zip](https://chatgpt.com/library?file_id=libfile_fde3_f-b3ab4fbd1cb08191b095a31ea77f4ec8_a55d9dfdc8088191b0af2ce7a63d18f8&account_id=personal) | revision7 뒤의 고정 원자료664개와 복구 안내·인덱스를 포함한671파일, 압축120,898,563B·복원278.6MB입니다. 중립면partition03/04·오른쪽strip01/02·왼쪽01, 실제제품Tet 최적화와 저장망 진단, 섬유 원자료 재회수와 카드 비교, 각 독립검토를 보존했습니다. 새 폴더 전량복원으로 모든 바이트·권한·독립 사본을 확인했습니다. 메셔·솔버 재실행은 하지 않았습니다. 동일한 원 CAD 등 선행 자산은 위 revision7을 함께 받고, 내장 복구 안내의 상대경로 대응을 따릅니다. 이후 섬유 제한해석·새중립면 경계 metric·정확native 크기장 저장 개발은 포함하지 않습니다 |
| [REA_continuation_followup_02_20261201.zip](https://chatgpt.com/library?file_id=libfile_fde3_f-73f69c9e6e64819199caa86a6f9a117d_a55d9dfdc8088191b0af2ce7a63d18f8&account_id=personal) | 섬유 파단 기준 실험의 실패/완료 두 실행과 독립 원시TH 검산, 새 중립면 경계 거리의 원형 진단·별도16점·독립검토, Windows 복구 수정과cp11/12 기록을 보관했습니다. 389경로·복원120.2MB·압축25,229,564B입니다. 새 폴더 전량복원과 별도 독립 바이트 대조를 통과했습니다. 원래 CAD·섬유 입력은v7/후속01에 있으므로 내장 복구 안내의 상대경로 대응을 따릅니다. cp13 CI와 이후 새2D/Windows화면/native 재개 개발은 제외했습니다 |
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
- Linux799,662Tet의 실제 전체 GUI 작업은 위 후속에서 완료했습니다. 100만 요소, Windows의 같은 규모·DPI·실제 데스크톱 입력, 원제품과의 동일 CAD/동일 옵션 비교는 아직 미완료입니다. 이 범위를 이전476,248개나 현재799,662개로 대체하지 않습니다.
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
