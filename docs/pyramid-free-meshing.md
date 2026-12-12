# 피라미드 없는 Hex8·Wedge6·Tet4 메시

2026-12-12 · 기본 Gmsh 생성에서 품질 미달 Tet에 대해 원 CAD 제약 공동 수리를 자동으로 시도합니다. [수리 조건과 S25의 실제 Qt·CalculiX 검사](mesher-evidence/2026-12-12/README.md)를 참조하세요. GUI에서 새로 생성할 때 사용하는 Netgen과 기존 체크포인트 재생 동작은 유지합니다.

절점과 면을 공유하는 단일 솔리드용 1차 혼합 메시를 만듭니다. 곡면 근사는 입력 Tet4 메시의 선형 외피를 그대로 따릅니다. 기존 Cartesian/HXT 자동 선택과 독립적으로 실행할 수 있는 Python API와 명령행 경로입니다.

[실무 원 CAD와 보관 Tet4의 결과·단면·CalculiX 입력 덱](mesher-evidence/2026-12-03/pyramid-free/README.md)

## 프로그램에서 생성·재열기

**Mesh → 피라미드 없는 CAD 혼합 메시…**에서 단일 STEP/BREP, 최대 요소 크기(mm), 계산 제한 시간을 지정한다. 기존 CAD·메시 runtime 설정의 Netgen을 사용한다. 생성과 재열기 검사는 별도 프로세스로 실행되고, 완료한 Tet와 원 CAD는 결과 폴더에 남는다. Linux 작업자는 기본 주소 공간 3GiB와 1개 계산 스레드를 사용하며 취소·시간 초과에는 소유한 자식 프로세스도 정리한다. Windows 프로세스 그룹 정리 경로는 기존 구현을 사용하며 메모리 한도·실제 화면 검증은 별도 확인이 필요하다.

**저장된 혼합 메시 열기**는 같은 폴더의 원 CAD·완료 Tet·`mesh.msh`·`report.json`을 함께 읽는다. 실제 경계 좌표와 방향, 모든 요소의 품질·체적을 다시 검사한다. 전체 외피를 미리보기로 표시하면서 체적 요소는 배열에 보존해, 화면을 열 때 수백만 개 Python 객체를 먼저 만들지 않는다. **메시와 원본 함께 저장**으로 이동한 폴더에서도 다시 열 수 있다.

**CalculiX 메시 내보내기**는 모든 Tet4/Hex8/Wedge6를 C3D4/C3D8/C3D6로 저장한다. 메시 include이므로 재료·조건·해석 단계는 사용하는 CalculiX 모델에서 지정한다. 출력할 좌표 정밀도를 다시 검사하며 기존 파일을 덮어쓰지 않는다. CalculiX 2.24의 실제 1,270셀 인장·전단에서 자유 내부 절점 387개를 풀었고 변위 최대 오차는 5.0e-10mm, 응력 최대 상대 오차는 2.39e-7 미만이었다.

RAD 모델에는 **실제 Wedge 질량·응답을 검증한 별도 Linux DP 솔버 프로필** `opencourant-solid-wedge6-law1-20261207-linux64-dp`를 선택하고 해당 속성을 만든 뒤 적용한다. LAW1/Isolid17/Ismstr4의 소변형 구조 시험 범위다. 모든 Hex8·solid Wedge6·Tet4의 채택·Undo/Redo·프로젝트 재열기와 실제 Starter/Engine 실행을 확인했다. [소스 패치와 물리 검증 범위](research/wedge6-native-20261207/README.md)를 따른다. `/PENTA6` thick shell이나 질량이 잘못 분배되는 기본 배포본의 퇴화 BRICK을 이 솔리드 Wedge 경로에 사용하지 않는다.

새 초기 Tet에는 원 CAD의 SHA256을 기록하고 재개·재열기에서 반드시 대조한다. Gmsh 초기 MSH에도 같은 출처 연결을 기록한다. 과거 완전 패키지는 원 CAD 직접 생성 보고서의 CAD·초기 메시 해시가 모두 일치할 때만 `legacy_generation_record`로 구분해 복원한다. 출처가 없는 단독 초기 메시를 같은 체적의 다른 CAD와 결합해 승인하지 않는다.

POSIX의 별도 생성·Netgen·재열기 프로세스는 SDK를 불러오기 전에 자기 메모리 한도와 종료 기한을 설정한다. 하위 계산은 상위의 절대 기한과 자기 예산 중 더 이른 값을 물려받는다. 상위 감시 프로세스가 갑자기 종료돼도 각 계산의 타이머가 남으며, 실제 부모 SIGKILL 뒤 두 세대의 계산이 모두 기한에 종료되는 검사를 포함한다. 호스트에서 모듈을 import하는 동작에는 타이머나 메모리 제한을 적용하지 않는다. Windows는 기존 job object 소유·정리 경로를 유지한다. [실제 native 호출 뒤 한도 유지 검사](mesher-evidence/2026-12-07/worker-self-limit-native.json)

설치 패키지 API는 `caelab_prep.application.pyramid_free.generate_pyramid_free_candidate`, `load_pyramid_free_candidate`, `write_calculix_include`이다. CLI도 설치 패키지에서 `python -m caelab_prep.adapters.pyramid_free_worker ...`로 실행할 수 있으며 아래 기존 scripts 경로도 유지한다.

### 대형 메시와 명시적 경계 공차

대형 결과는 예상 메모리에 따라 자동으로 나누어 저장하고 검사한다. `--storage-mode stream`으로 같은 경로를 명시할 수도 있다. 저장된 MSH의 모든 요소를 작은 묶음으로 읽어 native 품질을 검사하며, 전체 면 접속·CAD 소속·좌표와 체적도 검사한다. 화면에 외피만 보이더라도 체적 요소를 생략한 결과는 아니다. 새 생성 결과는 소유한 검사 프로세스가 확인한 배열을 전달하므로 같은 파일을 즉시 두 번 검사하지 않는다. 이후 저장 폴더를 다시 열 때는 원 CAD와 초기 Tet를 대조하고 전체 검사를 다시 수행한다.

생성 창의 **경계 수리 공차(mm)** 기본값은 `0`이다. 양수를 명시하면 원 CAD 꼭짓점을 고정한 채 일부 경계 절점을 이동하는 별도 후보를 시도한다. 이동량뿐 아니라 변경한 점과 원 CAD 곡선·면 사이 거리, 변경 외피의 비인접 교차를 검사한다. 이 결과는 원형 정확 메시로 표시하지 않는다. 공차 이력은 초기 메시 자체에도 기록되므로 폴더를 옮기거나 그 초기 메시에서 재개해도 사라지지 않는다. 더 작은 공차가 필요하면 수리 전 초기 메시에서 다시 시작한다.

```sh
python -m caelab_prep.adapters.pyramid_free_worker previous-output/seed-stock.npz output-stream --reference-cad previous-output/source.step --storage-mode stream
python -m caelab_prep.adapters.pyramid_free_worker previous-output/seed-input.msh output-tolerance --reference-cad previous-output/source.step --boundary-tolerance-mm 0.005
```

두 명령의 입력은 원 CAD와 출처가 연결된 완료 Tet여야 한다. 두 번째 명령의 0.005 mm는 별도 덕트 검증에서 사용한 값이며 모든 모델의 권장 공차를 뜻하지 않는다. 덕트에서는 경계 절점 10개가 최대 0.00239715 mm 이동한 후보로 7,558,560개 혼합 요소의 저장·전량 검사가 통과했고 실제 프로그램 재열기와 전체 외피 표시도 완료했다. 이 측정은 변경한 점의 CAD 거리와 기존 선형 외피에서 추가된 변화에 대한 것이며, 전체 곡면 CAD와 메시 사이의 최대 오차를 인증한 것은 아니다.

원 CAD에서 시작할 때도 양의 공차를 명시할 수 있다. 경계 재시도의 닫힌 유향 외피에 제한된 품질 미달이 남으면 완료 Tet까지 보존한 뒤, 처음 좌표와 하나의 시간 예산을 기준으로 최대 네 차례 수리한다. 전체 미달이 없어지고 원 CAD 거리·변경 외피 검사까지 통과한 후보만 적용한다. Turbo2는 같은 최대 크기에서 `--boundary-tolerance-mm 0.02`로 2,004,090개 혼합 요소 저장·재열기를 113.62초/823.3MiB에 통과했다. 원 CAD 꼭짓점 107개는 고정했고 변경 경계 절점의 원 trimmed CAD 최대 거리는 0.019712541 mm였다. 이 결과도 원형 그대로의 성공과 구분한다. [실제 수치와 공차 범위](mesher-evidence/2026-12-07/turbo2-tolerance-continuation.md)를 따른다.

DLR은 별도 공차 없이 원본 compound의 실제 단일 solid를 선택하고 좁은 면의 폭에 따라 국소 크기를 정해 2,760,660개 혼합 요소를 완성했다. 원본 파일에 있던 solid 밖의 겹치는 독립 면은 삭제하지 않고 선택 영역의 이력으로 남긴다. 사용자 최대 크기는 유지한다. [DLR·덕트의 실제 처리 시간, 메모리, 검증 범위](mesher-evidence/2026-12-07/large-mesh-continuation.md)를 참고한다.

### 일반 경계 수리와 Turbo1

초기 Tet의 SICN과 코너 Jacobian을 함께 검사한다. 고정 표면 삼각형이 이미 품질 한계를 만들면 CAD 곡선의 첫 간격과 연결된 분할을 함께 바꾸고, 필요한 경우 같은 CAD 면에서 UV와 실제 평면 투영의 볼록성을 확인한 대각선만 교환한다. 내부 수리는 영향을 받는 모든 Tet를 함께 검사한다. 특정 모델명·면 번호를 조건으로 사용하지 않는다.

원본 Turbo1의 `maxh=15.043046774444452mm`에서 235,873 Tet 모두 두 하한을 만족했고 2,358,730개 혼합 요소 저장·재열기가 149.424초/956.65MiB에 합격했다. 실제 데스크톱의 전체 외피 재열기·표시는 65.629초, 호스트 926.75MiB/별도 검사 1,077.36MiB였다. 초기 표면 분할을 바꾸므로 기존 stock Tri와 좌표가 동일하다는 뜻은 아니다. 두 수리 곡선의 표본 chord 편차는 각각 최대 약0.1221mm, 0.4057mm이며 인증된 전역 Hausdorff 상한은 아니다. 원 CAD 파일과 꼭짓점 및 면·곡선 소속을 보존한다. 최종 체적 오차0.550692%, 최소 코너 Jacobian0.025625, Tet SICN0.0820000을 실제 저장 MSH에서 다시 측정했다. [자동 처리 원값](mesher-evidence/2026-12-07/turbo1-automatic-report.json)과 [실제 창 측정](mesher-evidence/2026-12-07/turbo1-desktop-report.json)을 보존한다.

![Turbo1의 실제 Qt/VTK 전체 외피와 품질 표시](mesher-evidence/2026-12-07/turbo1-desktop.png)

메시 적용 전에는 Python 요소 객체·ID 지도·native 문서·별도 검사 프로세스의 추가 메모리를 추산하고 OS/cgroup/주소 공간의 실제 여유와 대조한다. 생성·미리보기·배열 기반 내보내기와 달리 편집 가능한 native 문서에는 더 많은 메모리가 필요하다. 여유가 부족하면 객체를 대량 생성하기 전에 중단하며 기존 프로젝트를 보존한다. ID 변환·좌표 쓰기·요소 쓰기·문서 파싱·프로필 검사에도 취소를 전달하고 마지막 게시 이전에는 private 문서만 변경한다. 검증 및 문서를 두 번 읽던 경로는 각각 한 번으로 줄였다.

## 실행

프로젝트 루트에서 CAD 의존성을 설치한 뒤 실행합니다. 출력 폴더는 새 경로로 지정하십시오.

```sh
python -m pip install -e '.[cad]'
python scripts/reconstruction/pyramid_free_hybrid.py original.step output-from-cad
python scripts/reconstruction/pyramid_free_hybrid.py original--tet.npz output-from-tet --reference-cad original.step
```

첫 명령행 경로는 단일 STEP·BREP에서 Gmsh로 Tet4를 먼저 생성합니다. 두 번째 경로는 REA 복잡 형상 시험에서 저장한 Tet4 NPZ를 읽습니다. NPZ에는 전체 노드·요소, CAD 면별 삼각형, CAD 체적이 필요합니다. 원 CAD를 같이 주면 저장본과 원 CAD 양쪽에 대해 체적 오차를 검사합니다. 입력 NPZ의 CAD 면 번호 0부터를 MSH의 면 태그 1부터로 대응시킵니다. 기존 실무 5종 NPZ에는 경계선별 CAD 곡선 번호가 없어 CAD 면 그룹까지 보존합니다. 새 Netgen 경로에서는 경계선별 곡선 번호도 계승해 저장·재열기 후 방향을 포함한 선 요소 연결을 확인합니다.

원 CAD에서 새 Netgen Tet4를 만든 뒤 한 번에 변환하려면 아래처럼 실행합니다. 외부 Python에는 공개 Netgen 패키지를 설치합니다. 예시의 8 mm는 V6 헤드 비교에 쓴 목표 크기입니다. 단일 솔리드의 원본 크기·형상은 mm 단위로 해석합니다. Netgen은 별도 프로세스에서 실행합니다. 이 경로도 원 CAD의 면 수·체적을 Gmsh로 다시 읽고, Netgen 경계면 그룹과 유향 접속을 보존합니다.

```sh
python -m venv netgen-env
netgen-env/bin/python -m pip install netgen-mesher==6.2.2608 numpy scipy
python scripts/reconstruction/pyramid_free_hybrid.py original.step output-netgen --netgen-python netgen-env/bin/python --netgen-size-mm 8 --seed-timeout 240
```

Windows에서는 외부 인터프리터 경로로 `netgen-env/Scripts/python.exe`를 사용합니다. `--seed-timeout`은 Netgen의 모든 초기 Tet 생성 시도가 나눠 쓰는 초 단위 시간입니다.

기본값 `--netgen-sizing auto`는 기본 Netgen에서 경계 겹침이나 면 생성 오류로 종료하면 남은 시간에 기존 CAD 메셔의 곡선 분할 보정을 한 번 적용합니다. `stock`은 기본 설정만 재현하며, `trim`은 첫 시도부터 보정합니다. 시간 초과나 프로세스 충돌은 별도로 기록합니다. 시도별 원문은 출력 폴더의 `netgen-stock.log`와 `netgen-trim.log`에 남습니다. `report.json`의 `last_reported_face`는 마지막으로 출력한 면이며, 명시적인 면 오류는 `surface_error_faces`에서 확인합니다. 이 번호들은 Netgen 로그의 1부터 시작하는 면 번호입니다.

초기 Tet가 완성됐지만 SICN 0.08을 넘지 못하면 `auto`는 경계 삼각형의 품질 상한도 계산합니다. 같은 방향으로 접하는 원 CAD 곡선 때문에 현재 삼각형으로는 하한을 달성할 수 없는 경우, 사용자 크기 이내에서 해당 곡선의 호 길이 간격을 탐색하고 한 번 재생성합니다. 고정 외피에 이 상한 장애가 없으면 원 좌표·외피를 유지하는 내부 모서리의 3→2 공동 교환을 시도합니다. 한 내부 모서리 주변의 Tet 세 개를 두 개로 바꾸되 공동의 유향 외곽과 체적이 같고 새 요소의 품질이 엄격히 좋아야 합니다. 이 국부 연결 변경은 최대 32곳이며 새로운 CAD 메싱을 호출하지 않습니다.

두 방식 모두 CAD 자체는 수정하지 않습니다. 새 메시가 이전 것보다 좋아야 선택하며 이후 전체 혼합 메시 검사를 그대로 통과해야 합니다. 재시도도 같은 `--seed-timeout` 예산을 사용합니다. 전역 재분할, 64개를 넘는 불량 경계의 접선 재시도, 잠긴 공유 곡선의 변경은 이 국부 방식의 범위가 아닙니다. 3→2 교환은 단일 솔리드 Tet의 외피를 제약으로 사용하며 별도 내부 인터페이스가 있는 다중 재료 메시용 API가 아닙니다.

진단과 실제 변경 곡선·간격·표본 현 오차는 `seed-tangent.plan.json`, 내부 연결 변경은 `seed-cavity.plan.json`에 남습니다. `report.json`의 `retry_plan`에서도 같은 내용을 읽을 수 있습니다. 보고서의 `selected_seed_policy`가 선택된 결과입니다. `stock`·`trim` 명시 실행에는 이 자동 품질 재시도가 없습니다. 곡선 호 길이 적분에 SciPy를 쓰므로 별도 Netgen 환경에도 위 설치 명령의 SciPy가 필요합니다. [V6·M7 실제 재시도·독립 검산과 산업 CAD 비교](mesher-evidence/2026-12-07/README.md)

원래 Tet4의 세 축소 복사본이 자식 요소에 남으므로, 원 Tet의 SICN이 품질 하한에 미달하면 이 분할로는 회복할 수 없습니다. `seed_quality`에는 최솟값, 기준 미달 부모 수, 최악 요소의 번호와 중심 좌표(mm)를 저장합니다. 명백한 미달이면 10배 요소를 할당하기 전에 종료합니다. 예전과 같이 탈락 모델까지 실제로 분할·저장·재열기 검사하려면 `--audit-rejected-seed`를 지정하십시오. 경계값 근처에서는 재열기 결과로 판정합니다.

합격하면 `mesh.msh`(Gmsh 4.1 binary)와 `report.json`이 생깁니다. 품질 또는 위상 검사에 탈락하면 최종 혼합 MSH를 게시하지 않고 종료 코드 1을 반환합니다. 완료한 초기 Tet, 원 CAD 사본과 진단 로그는 보존합니다. MSH에서 솔버의 재료·경계 조건과 요소 카드를 구성하는 단계는 별도입니다.

### 중단 뒤 초기 Tet부터 이어가기

Netgen이 초기 사면체를 완성하면 `seed-stock.npz`, `seed-trim.npz`, `seed-tangent.npz` 또는 `seed-cavity.npz`를 결과 폴더에 보존합니다. 이후 분할·품질 검사에서 탈락해도 초기 Tet와 로그는 지우지 않습니다. `report.json`의 `seed_checkpoint`가 실제 완료 파일 이름이며 `source_cad`는 함께 저장한 원 CAD입니다. 보고서는 단계마다 원자적으로 갱신하고, 초기 Tet도 전체 기록이 끝난 뒤에만 최종 이름으로 바꿉니다. `stage`가 `seed_running`이면 초기 Tet 생성 자체는 끝나지 않았을 수 있습니다.

폴더를 옮긴 뒤에도 같은 초기 Tet에서 새 결과를 만들 수 있습니다. 아래 입력 파일 이름은 이전 보고서의 `seed_checkpoint`에 맞춥니다.

```sh
python scripts/reconstruction/pyramid_free_hybrid.py previous-output/seed-stock.npz new-output --reference-cad previous-output/source.step
```

이 재개는 완료한 초기 Tet를 재사용하며, 완료하지 못한 Netgen 내부 계산 중간 단계의 재개는 아닙니다. 초기 Tet 보관과 최종 혼합 메시의 합격은 각각 보고합니다.

## 구성과 비용

모든 사면체가 같은 전역 절점 순서를 사용합니다. 정렬된 기준 사면체의 세 좌표를 3등분하면 각 Tet4에서 Hex8 1개, 삼각기둥 Wedge6 6개, Tet4 3개가 생깁니다. 원래 삼각면은 양쪽에서 같은 삼각형 3개와 사각형 3개로 나뉩니다. 이산 절점 번호와 정수 가중치로 접속하므로 좌표 근접 병합이나 타이 제약이 필요하지 않습니다. 사면체의 1/3 축소 복사도 남아서 원래 Tet의 나쁜 형상은 그대로 품질 제한이 될 수 있습니다.

- 체적 비율은 Hex8 2/9, Wedge6 2/3, Tet4 1/9입니다. 요소 수는 원래의 10배이며 Hex8 개수 비율은 10%입니다.
- 모든 자식 모서리는 원래 Tet 모서리에 평행합니다. 가장 긴 세 모서리로 계산한 하한이 품질 기준에 미달할 수 있는 Tet만 검사합니다. 원 절점 순서, X·Y·Z 정렬 순으로 전체에 같은 순서를 적용해 처음 통과하는 순서를 사용합니다. 모두 미달이면 검사한 순서 중 최저 품질이 가장 높은 순서를 사용하며 최종 판정은 실제 MSH 재열기 결과로 합니다.
- 허용 기준은 모든 체적 요소의 최소 코너 scaled Jacobian 0.025, 모든 Tet4의 최소 SICN 0.08, CAD 체적 상대오차 3%입니다. 모든 체적 요소의 Gmsh 최소 Jacobian determinant·SDK scaled Jacobian·SICN도 양수여야 합니다. 이는 이 프로젝트의 비교 기준입니다.
- 저장 후 가족별 요소 수, CAD 면별 유향 Tri3/Quad4 접속, 모든 내부면의 소유자 두 개·반대 방향, 외부면의 소유자 한 개를 검사합니다. CAD 곡면으로 재투영하거나 원래 외피의 곡률 정확도를 높이지 않습니다.

## 다른 프로그램에서 사용

```python
from caelab_prep.reconstruction.pyramid_free import PyramidFreeSubdivision

mesh = PyramidFreeSubdivision.from_tetrahedra(points, tetrahedra)
hex8, wedge6, tet4 = mesh.hex8, mesh.wedge6, mesh.tet4
tri3, quad4 = mesh.refine_triangles(oriented_skin)
```

배열 API는 NumPy만 사용하며 연결 번호는 0부터 시작합니다. 전제는 면이 일치하는 완전한 선형 Tet4 입력입니다. 각 가족에서 자식은 부모 요소 순으로 연속 배치되어 호출자가 재료/파트 속성을 이어 붙일 수 있습니다. CAD 입출력, 품질을 고려한 전역 순서 선택, 재열기 검사는 Gmsh 어댑터와 명령행 경로에서 수행합니다.

## 참고문헌

Edelsbrunner와 Grayson의 *Edgewise Subdivision of a Simplex* (2000)는 순서가 있는 simplex를 인접 면과 일관되게 세분화하는 이론을 설명합니다. 여기서는 격자 셀과 simplex의 교집합을 Hex·Wedge·Tet로 유지하는 구성을 구현했습니다. 논문에서 실무 CAD의 성공률을 인용한 값은 없습니다. [논문 PDF](https://www.graysonfamily.org/dan/Papers/p24-edelsbrunner.pdf)

Coreform Cubit의 HTet/Sculpt는 Hex/Tet 전이에서 피라미드를 쓰거나 hanging node가 생기는 조건을 설명합니다. Gmsh는 conformal mesh를 단일 면·모서리·절점에서 만나도록 정의합니다. [Coreform 전이 설명](https://coreform.com/cubit_help/latest/mesh_generation/meshing_schemes/parallel/sculpt_mesh_types.htm) · [Gmsh 문서](https://gmsh.info/doc/texinfo/gmsh.html#Mesh-module)
