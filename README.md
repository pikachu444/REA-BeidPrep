# REA-BeidPrep

CAD에서 메시를 만들고, 재료·하중·접촉을 지정해 OpenRadioss/OpenCourant 해석과 결과 확인까지 이어가는 **Qt 데스크톱 CAE 프로그램**입니다. STEP·IGES·BREP와 Radioss 모델을 다루며, 작업을 `.caeprep` 프로젝트로 저장합니다.

**개발 중인 프로그램입니다.** CAD 메시 생성·편집·저장과 해석 실행을 사용할 수 있지만, 복잡한 부품의 자동 중립면과 섬유 재료 응답에는 해결할 문제가 남아 있습니다. 상용 BeidPrep과 동일한 제품으로 보시면 안 됩니다.

**적응형 Hex 메시**는 원 CAD에 맞는 Cartesian 코어와 방향장 기반 사면체 재조합을 비교합니다. 같은 조건에서 HexMe 63종의 혼합 메시 생성이 51종에서 54종으로 늘었습니다. 추가된 산업 M8·S6·S26의 Hex 체적률은 2.75%·4.20%·22.92%였고 별도 실무 CAD 10종은 같은 자동 설정에서 모두 탈락했습니다. [수정 전후 63종·새 단면·곡면 정밀도](docs/mesher-evidence/2026-12-02/cavity-repair/README.md) 공식 Tet 55종에서는 순수 Hex 변환의 모든 셀이 품질 하한을 충족한 모델이 21개에서 40개로 늘었습니다. [63종 전체 단면 갤러리](docs/mesher-evidence/2026-12-02/hexme-gallery/README.md) · [모델군별 결과·엔진 블록·사용법](docs/adaptive-hex-meshing.md) · [논문·공식 코드·재현 자료](docs/research/adaptive-hex/README.md)

**피라미드 없는 혼합 메시**는 Netgen Tet4를 면이 일치하는 Hex8·Wedge6·Tet4로 나눕니다. 실무 CAD 10종의 누적 합격은 6종입니다. 기존 메인보드 커버·캠 하우징·V6 헤드·매니폴드·래디얼 크랭크케이스에 이어, V6 엔진 블록도 CAD 접선의 분할 간격을 자동 조정해 통과했습니다. V6는 원 CAD부터 154만 8,900요소 저장·재열기까지 84.5초·최대 724MiB였고 원 CAD는 수정하지 않았습니다. 완료한 초기 Tet와 원 CAD·진단도 보존해 중단 뒤 이어갈 수 있습니다. [수정 전후 그림·품질·산업형 추가 비교](docs/mesher-evidence/2026-12-07/README.md) · [API·실행·재개 방법](docs/pyramid-free-meshing.md)

별도 HexMe 산업형에서는 M7의 내부 Tet 연결을 자동 수리해 **83만 1,530개 혼합 요소를 25.1초·최대 400MiB**에 저장·재열기했습니다. 같은 목표 크기에서 **M7·S5·브래킷·Turbo1·DLR 5종**, 더 작은 목표 크기의 스크류가 통과했습니다. Turbo1은 일반 경계 분할과 내부 Tet 공동 수리로 235만 8,730요소/149초, DLR은 실제 solid 선택과 좁은 면의 국소 크기 제한으로 276만 660요소/134초입니다. S9·Turbo2·tire는 계속 개선 중입니다. [원값·재현·실제 프로그램 화면](docs/mesher-evidence/2026-12-07/large-mesh-continuation.md)

덕트는 별도 **0.005mm 공차 수리 후보**에서 755만 8,560개 혼합 요소가 전량 합격했습니다. 원 CAD 꼭짓점은 고정하고 경계점 10개를 최대 0.00239715mm 옮겼으며, 이동한 점의 원 CAD 거리를 따로 검사했습니다. 수리 전 초기 Tet부터 저장 검사까지 161초/최대 1,274MiB, 실제 데스크톱 재열기·전체 외피 표시는 173초/호스트 1,994MiB입니다. 기본 공차는 0이며 이 결과를 원형 정확 합격 6/10에 더하지 않습니다. 대형 파일은 분할 저장·전량 재검사하고, native 적용 전 메모리 여유와 취소를 확인합니다. 원본·완료 단계·진단은 작업자가 복구할 수 있게 보존합니다.

**Mesh → 피라미드 없는 CAD 혼합 메시**에서 생성·재열기·저장·CalculiX 내보내기를 제공합니다. Wedge6의 실제 질량 오류를 수정한 별도 Linux DP LAW1 프로필은 전체 Hex/Wedge/Tet 채택·Undo/Redo·프로젝트 재열기와 실제 해석으로 검증했습니다. [지원 범위와 물리 시험](docs/research/wedge6-native-20261207/README.md)을 따릅니다.

![엔진·전자제품·로봇청소기의 공개 CAD 비교 입력](docs/images/complex-meshing/overview.png)

엔진 블록·헤드·배기 매니폴드·하우징, 컴퓨터 케이스·덕트, 로봇청소기 부품에 Tri/Quad/Tet/Hex 경로를 적용했습니다. [복잡 CAD 10종의 실제 이미지·품질·시간](docs/complex-meshing-comparison.md)과 [전체 조립체 2종의 별도 결과](docs/assembly-meshing-comparison.md)를 확인하십시오. 위 그림은 원본 CAD이며 생성 메시와 구분합니다. 실패·시간 초과도 결과에 남깁니다.

**12월 2일 판정** — Linux Tet의 저장·재개와 실제 앱 재열기를 검증했습니다. 덕트는 82번 한 면의 서브마이크론 잔차, 엔진 헤드는 체적의 48.68%가 Hex인 혼합 메시까지 확인했습니다. [형상별 수치·사진·미달 항목](docs/mesh-closure-20261202.md)

## 먼저 볼 문서

| 궁금한 내용 | 안내 |
|---|---|
| 어떤 메시 옵션을 골라야 하나요? | [실제 메시 이미지와 성능 비교](docs/meshing-options.md) |
| 엔진·가전·전자제품처럼 복잡한 CAD도 비교했나요? | [10종 × 9경로의 실제 비교](docs/complex-meshing-comparison.md), [전체 조립체 비교](docs/assembly-meshing-comparison.md) |
| 큰 모델에서 속도·메모리는 어떤가요? | [실측 성능과 남은 최적화](docs/meshing-performance.md) |
| 저장한 CAD 메시를 어떻게 다시 여나요? | [Netgen 저장 패키지 열기·교체와 실제 메뉴 경로 검증](docs/saved-cad-mesh-recovery.md) |
| 저장된 삼각형 경계로 체적만 다시 만들 수 있나요? | [전체 Framework 15부품의 경계 재사용·새 Mesh 메뉴·복구](docs/assembly-meshing-comparison.md#후속-구현-저장-경계를-재사용한-framework-전체-tet과-앱-연결) |
| 큰 메시의 앱 작업 비용은 측정했나요? | [엔진 블록·전체 케이스의 기존 실측](docs/complex-mesh-session-check.md): 저장 배열을 후보 창에 복원한 경로 |
| 복잡한 중립면은 어디까지 되나요? | [공개 덕트의 중립면·두께 확인](docs/complex-midsurface-check.md) |
| 복잡한 형상에서 메시가 안 만들어지면? | [형상별 설정과 실패 해결 방법](docs/meshing-guidance.md) |
| 프로그램에서 어떻게 작업하나요? | [모델 편집·메시·저장 사용법](docs/usage.md) |
| 어디까지 사용할 수 있나요? | [현재 기능과 남은 문제](docs/reconstruction/PRODUCT_STATUS.md) |
| 코드를 확장하려면 어디를 고치나요? | [메시 코드의 객체와 역할](docs/meshing-design.md) |
| 원래 요청한 작업 범위는 무엇인가요? | [원래 대화에서 회수한 지시와 적용 기준](docs/recovered-user-instructions.md), [현재 이행 범위와 남은 작업](docs/validation-coverage.md) |
| 세션이 끊겨도 작업을 이어갈 수 있나요? | [현재 인계 기록](HANDOFF.md), [결과 백업·복원 절차](docs/mesh-recovery.md) |

## 설치와 실행

Python 3.11~3.13과 Git이 필요합니다. 첫 설치에는 공개 의존성을 내려받을 인터넷 연결이 필요합니다.

```bash
git clone https://github.com/pikachu444/REA-BeidPrep.git
cd REA-BeidPrep
```

**Windows:** `BeidPrep_Replica_Install_And_Run.bat`를 실행합니다. 설치 도구가 전용 Python 환경을 만들고 필요한 패키지와 자체 수치 모듈을 준비합니다.

**Linux:** 저장소 폴더에서 다음 명령을 실행합니다.

```bash
bash BeidPrep_Replica_Install_And_Run.sh
```

CAD·메시 엔진은 **Tools → CAD and meshing runtime setup**에서 설치하거나 기존 설치 경로를 선택합니다. PythonOCC는 형상 편집에, 패치된 Netgen은 CAD 메시와 경계 분할 제어에 사용합니다. Netgen 소스 빌드에는 Windows의 Visual Studio 2022 C++ Build Tools 또는 Linux의 C++ 컴파일러와 zlib 개발 패키지가 필요합니다. 현재 설치 상태는 **Help → Capabilities and runtime status**에서 확인할 수 있습니다.

해석 솔버는 실행 창의 **OpenCourant 다운로드 / 기존 설치 선택**에서 준비합니다. 기존 CAELab Prep과는 Python 환경을 분리해서 사용합니다.

## CAD에서 메시 만들기

1. **Mesh → CAD analysis mesh · surface / solid…**를 엽니다.
2. CAD 파일과 요소 크기를 지정합니다. STEP/IGES는 mm로 읽으며, 단위가 없는 BREP는 좌표 단위를 직접 선택합니다.
3. 얇은 부품의 준비된 중립면은 **Surface mesh**, 두께를 포함한 솔리드는 **Solid tetrahedra**를 선택합니다. 솔리드 외피를 그대로 쉘로 만드는 것과 중립면을 추출하는 것은 서로 다른 작업입니다.
4. 생성 결과의 형상·요소 수·남은 삼각형·품질을 확인합니다. 필요하면 곡률이나 특정 면의 크기를 조절해 다시 생성합니다.
5. 각 영역에 재료와 속성을 지정하고 **Adopt all regions**로 모델에 적용합니다. 적용은 Undo/Redo가 가능하며, 프로젝트로 저장한 뒤 다시 열 수 있습니다.

작은 화면에서는 오른쪽 설정 영역을 스크롤해 품질 경고와 채택·저장 버튼에 접근합니다. 창은 현재 화면의 작업 영역에 맞춰 열립니다. [화면 크기·배율별 확인과 Windows 후속 상태](docs/windows-cad-dialog-layout.md)를 참고하십시오.

생성 결과에는 **Warn·Poor·Fail 요소 수와 해당 CAD 면 ID**가 표시됩니다. 최소각이 매우 작거나 Jacobian 비율이 낮은 요소가 있으면 Tri-Only·Quad-Dom으로 바꾸거나 표시된 면을 국부 세분화해 비교하십시오. 이 경고는 기존 품질 검사 기준이며 해석 적합성을 보장하는 합격 판정은 아닙니다.

| 옵션 | 선택할 때 | 확인할 점 |
|---|---|---|
| Tri-Only | 복잡한 표면의 기본 메시, 먼저 형상과 경계를 확인할 때 | 요소 수와 곡률부 해상도 |
| Quad-Dom | 사각형 위주의 쉘 메시가 필요할 때 | 삼각형이 함께 남을 수 있습니다. |
| Quad-Only | 사각형 전면 생성까지 시도할 때 | 이름과 달리 모든 면의 100% 사각형을 보장하지 않습니다. 남은 삼각형 수를 확인합니다. |
| Structured mapping | 맞은편 경계가 대응하는 면을 규칙적으로 나눌 때 | 호환되는 면에만 적용됩니다. |
| Solid tetrahedra | CAD 솔리드의 체적 메시가 필요할 때 | 닫힌 솔리드가 필요하며 모든 경계면을 사용합니다. |

생성시간·품질·요소 배치는 형상과 설정에 따라 달라집니다. [비교 문서](docs/meshing-options.md)에서 같은 입력을 사용한 그림과 수치를 함께 보실 수 있습니다.

구조화 면의 자동 분할은 곡률에 필요한 원래 경계 해상도를 보존하도록 보강했습니다. 실제 V6 엔진 블록과 캠 하우징에서 이전에 열린 경계가 생기던 문제가 없어졌으며, 모든 CAD 면을 유지했습니다. 분할이 촘촘해지면서 요소 수와 계산 시간도 늘었습니다. [복잡 CAD의 수정 전후 이미지·품질·시간](docs/complex-meshing-comparison.md)에서 남은 작은 각도 요소까지 함께 확인할 수 있습니다.

Quad 변환 중 새 절점을 CAD 곡면에 투영하고 뒤집힘을 검사하도록 개선했습니다. 실제 V6 블록과 Framework 덮개의 Quad-Dom·Quad-Only 네 조건에서 모든 면을 유지하고 열린 경계와 뒤집힌 사각형이 없음을 확인했습니다. 삼각형과 일부 낮은 품질의 사각형은 남아 있으며, Quad-Only도 100% 사각형을 보장하지 않습니다.

로봇청소기 브러시 하우징도 좁은 CAD 경계의 분할을 보강해 원래1,873면을 유지한 Tri/Tet를 생성했습니다. 전체799,662 Tet는 뒤집힘0·체적오차0.0189%였으나 매우 얇은 부분의 낮은 품질 요소가 남아 있습니다. 실제 메뉴에서 저장 메시를 열고 품질 경고 확인·전체 채택·Undo/Redo·저장·새 프로세스 재열기까지106.02초·최대2,293.79MiB에 확인했습니다. 닫힌 창이 메시 메모리를 붙잡던 문제도 수정했습니다. [수정 전후 이미지·시간·품질](docs/complex-meshing-comparison.md#brush-housing-trim-update)을 확인하십시오.

사면체 생성 뒤에는 원래 경계와 크기장을 유지한 내부 최적화를 한 번 더 시도합니다. 실제 브러시 하우징에서 저품질 요소는31,794→31,630개로0.52%만 줄었고, 전체 생성은299.64초·최대1.194GiB였습니다. [실제 전후 절단 그림·품질 분포](docs/brush-tet-quality.md)에서 개선이 작은 구간과 남은 경고를 확인하십시오. 다른 부품의 최소 품질이 나빠지는 후보는 전체를 거부하고 원래 메시를 유지합니다.

경계 삼각분할 실패 시 원래 면 번호와 원인을 표시합니다. **Locate failed CAD faces**로 같은 CAD 화면에서 문제 영역을 찾을 수 있습니다. [실제 실패면 위치와 사용법](docs/meshing-guidance.md#실패한-cad-면의-위치-찾기)을 참고하십시오.

### 저장한 Netgen CAD 메시 다시 열기

CAD 메시 창의 **Save mesh and source…**는 선택한 폴더 아래에 새 패키지 폴더를 만듭니다. `archive.json`, `report.json`, `mesh.npz`, `source.*`를 함께 보관하십시오. **Mesh → CAD analysis mesh · surface / solid… → Open saved mesh…**에서 `archive.json` 또는 `report.json`을 선택하면 폴더를 옮겼어도 저장된 좌표·요소·CAD 소유 관계를 읽으며, 메시를 다시 생성하지 않습니다.

`archive.json`이 없는 구버전 패키지도 `report.json`·`mesh.npz`·`source.*`가 있으면 열 수 있습니다. 이 경우 원래 생성 옵션은 알 수 없다고 표시합니다. 화면의 설정값은 새로 생성할 때 사용할 값이며 과거 옵션을 복원한 것으로 보시면 안 됩니다.

같은 CAD 범위에 이미 메시가 있으면 교체 대상과 참조를 확인하고 **Use saved mesh to replace**를 선택한 뒤 **Adopt all regions**로 적용합니다. 취소하면 기존 모델을 유지하며, 중복 메시를 자동으로 추가하지 않습니다. 원본 CAD는 덮어쓰지 않습니다. [저장 패키지 사용법과 검증 범위](docs/saved-cad-mesh-recovery.md)에서 실제 메뉴 진입과 파일 선택, 이동한 패키지, 프로젝트 재열기를 확인할 수 있습니다.

## Hex 생성과 저장 후보 열기

메시 생성 창의 **스윕 Hex8**와 **회전 다중 블록 스윕**은 준비된 블록 또는 축대칭 형상 조건이 필요합니다. 임의의 엔진·가전 CAD를 자동으로 순수 Hex로 바꾸는 기능은 아닙니다. 조건을 만족하는 순수 Hex8는 재료와 SOLID 속성을 선택해 채택하고 Undo/Redo·프로젝트 저장·재열기·내보내기를 할 수 있습니다.

**Hybrid Hex-Core**는 Hex/Pyramid/Tet 혼합 경로입니다. **코어 배치 불가 시 순수 Tet4 대체 허용**을 직접 선택해 생성한 순수 Tet4도 채택할 수 있습니다. 기본 배포 솔버에서는 Pyramid5의 물리 응답 문제로 혼합 메시의 native 채택을 차단합니다. **실험 Pyramid5 · 검증된 Linux solver** 프로필에서 수정된 실행파일 쌍을 직접 지정하고 검증을 통과한 경우에만 생성 혼합 메시를 채택·저장·내보낼 수 있습니다. [선택 방법·실제 화면·수치와 지원 조건](docs/pyramid-native-solver-findings.md)을 확인하십시오.

실험 솔버는 Pyramid의 적분체적과 절점 질량 배분을 수정해 작은 인장·전단·자유진동 사례를 통과했습니다. 자유진동 주기 오차는0.00530%입니다. 실제 생성 혼합 메시 1,108요소의 GUI 채택·Undo/Redo·저장·새 프로세스 재열기·강체병진 해석을 확인했습니다. 새 Engine 출력에는 변위·속도·von Mises가 포함되며, 별도의 3요소 아핀 변형 사례에서 실제 결과 10프레임과 화면의 세 필드를 확인했습니다. 지원은 검증된 Linux 실행파일 쌍, LAW1·Isolid17·Ismstr4의 작은 변형, 한 process/thread에 한정합니다. 큰 변형·소성·접촉·MPI·Windows는 아직 확인하지 않았습니다.

실제 V6 실린더 헤드의 저장 경계로 **Hex 4,059개·Pyramid 3,906개·Tet 115,094개**를 생성했습니다. 원래172면과39,780개 경계 삼각형을 유지했고, 전체 체적 중 Hex가48.68%를 차지합니다. 내부 Tet만 필요한 경우 최적화하며 모든 요소에 기존 품질 기준을 적용합니다. API 생성164.08초·최대665.96MiB입니다. 저장 후보의 실제 메뉴·채택·프로젝트 재열기·제한된 강체병진 해석과 결과 표시도102.44초·최대1.287GiB에 확인했습니다. [실제 화면과 해석 범위](docs/pyramid-native-solver-findings.md)를 참고하십시오. Hybrid 프로젝트는 native 모델을 보존하며 원 CAD와 면 mapping은 완전 후보 폴더도 함께 보관해야 합니다. 다른 V6 엔진 블록은 고정 경계의 매우 작은 각 때문에 같은 기준을 만족하지 못했습니다. [복잡 형상별 이미지·품질·실측](docs/complex-meshing-comparison.md)을 함께 확인하십시오.

여러 부품을 별도 영역으로 유지하려면 **하이브리드 위상 → 다중 솔리드 독립 어셈블리**를 직접 선택합니다. 부품별 절점을 분리하고 원래 면·체적 소유 관계를 검사합니다. 부품의 겹침을 제거하거나 접촉 조건을 자동으로 만들지는 않습니다. 기본 자동 모드는 기존 정합 방식을 유지합니다.

이미 저장한 Netgen 삼각형 경계는 **Mesh → Hybrid from saved CAD boundary…**에서 그대로 재사용할 수 있습니다. 전체 Framework 15부품·1,875면의 경계로336,930 Tet를 생성하고, 실제 메뉴·부품 선택·전체 채택·Undo/Redo·저장·새 프로세스 재열기·RAD까지 확인했습니다. 이 사례는 Hex/Pyramid가0개인 명시 Tet 대체입니다. GUI 전체104.88초·최대2,501.2MiB로 메모리 부담이 크며, [실제 화면·생성/복구 비용과 한계](docs/assembly-meshing-comparison.md#후속-구현-저장-경계를-재사용한-framework-전체-tet과-앱-연결)를 함께 확인하십시오. 완성 결과 폴더의 `boundary-input`도 보존하면 다른 작업공간에서 경계와 완료 캐시를 이어 쓸 수 있습니다.

조립체의 경계 곡선·표면 메시를 단계별로 완료하면 후보 자산 폴더에 재개 자료도 저장합니다. 다음 단계가 중단된 뒤 같은 폴더와 CAD·경계 설정으로 다시 실행하면 검사를 통과한 완료 단계를 재사용합니다. 완성된 체적 후보와 경계 중간 결과는 구분하며, 입력·설정·메셔 버전이 바뀌거나 자료가 손상되면 재사용하지 않습니다.

Hex/Gmsh 생성 창에서는 **저장된 후보 열기… / Open saved candidate…**로 해당 후보의 `metadata.json` 또는 `report.json`을 엽니다. 함께 생성된 CAD·MSH·XAO 등 후보 파일을 한 폴더로 보존하면 메싱을 반복하지 않고 다른 경로에서도 불러올 수 있습니다. 이 패키지는 위 Netgen CAD 메시 창의 패키지와 형식·열기 경로가 다릅니다. 원본 경로가 없는 과거 Hybrid 기록은 원본 CAD를 지정한 뒤 다시 여십시오. 적용 전 전체 요소와 원본 일치를 확인하고 원본 CAD 덮어쓰기를 막습니다.

CAD 메시 창의 **Tet4 → Hex8 subdivision…**은 저장된 사면체 하나를 네 Hex8로 나누는 명시적 변환입니다. 빈 CAD 창에서도 **Open saved Tet-to-Hex package…**로 원본 CAD·Tet·Hex를 포함한 패키지를 바로 열 수 있습니다. V6 블록은622,072 Hex의 전체 외피를 백업에서11.875초에 다시 표시했지만, 낮은 품질 요소가 남아 기본 채택 기준에는 미달합니다. [실제 절단 이미지·품질 분포·사용법·비용](docs/tet-to-hex-conversion.md)을 확인하십시오.

## 주요 기능

| 작업 | 제공 기능 |
|---|---|
| CAD·메시 | 형상 가져오기·편집, 중립면·두께 처리, 삼각형/사각형 표면과 사면체 체적 메시, 경계 분할·국부 크기, 부분 재메시·삭제 면 복구 |
| 모델 구성 | 재료·단면·파트, 곡선·집합·하중·구속·접촉, native 카드 편집 |
| 저장·내보내기 | `.caeprep` 프로젝트, Radioss 원문·INCLUDE 관리, Starter/Engine 입력 |
| 해석·후처리 | 솔버 실행·중단·재시작, 변형·등고선·단면·벡터·시간이력·프로브 |
| 섬유 배향 | 배향 가져오기·매핑, 재료 보정, 모델 적용·해석 입력 내보내기 |
| 작업 편의 | Undo/Redo, 선택·가시성, 측정·주석, 로컬 자동화 |

섬유 재료 창의 **Use a separate failure-reference orientation**에서 출처가 있는 세 주배향 값을 입력하고 **Apply failure reference to current material**을 누르면 탄성 보정과 기존 배향 매핑을 유지한 채 파단 변환 기준만 바꿉니다. 수정한 값을 적용하기 전에는 저장·내보내기를 막으며, 옵션을 끄고 적용하면 기존 기준으로 돌아갑니다.

공개 섬유 예제의 파단 카드에서 역추정한 기준값을 적용한 별도 실험에서는 처음3ms 하중 오차가 원본 최대값 대비0.51018%였습니다. 이 값은 예제에서 추정한 입력을 사용한 결과이며 기본 재료의 과거34.17% 오차를 해결한 것으로 처리하지 않습니다. 파단 위치도 완전히 같지 않습니다. [하중 곡선·원인 분리 실험과 남은 파단 차이](docs/reconstruction/FIBRE_TUTORIAL_VALIDATION.md#controlled-reference-spectrum-experiment--2026-12-01)에 입력·결과·적용 한계를 함께 정리했습니다.

복잡한 CAD의 중립면 연결·방향, 섬유 모델의 하중·파단 응답, 설치·업데이트·제거와 대형 모델 성능은 계속 보완 중입니다. 중립면은 원형 벽 전환을 나누고 경계 접선을 유지해 오른쪽42.02mm² 영역의 거리·접합 검사를 통과했습니다. 왼쪽과 전체 덕트 자동 추출은 아직 미완성입니다. [실제 중립면 그림과 적용 범위](docs/complex-midsurface-check.md)에 구분했습니다. Windows 포터블에서는 모델 열기·저장과 원본 파일 삭제 후 프로젝트 재열기를 확인했습니다. 기능별 구체적인 한계는 [현재 상태](docs/reconstruction/PRODUCT_STATUS.md)에 있습니다.

## 개발

Python/PySide6/VTK와 자체 C++ 수치 모듈을 사용합니다. 메시 요청·작업 실행·생성 전략·모델 적용을 분리하고, GUI와 자동화가 같은 서비스를 호출합니다. 자세한 변경 지점은 [메시 설계](docs/meshing-design.md)를 참고하십시오.

```bash
python scripts/reconstruction/build_native.py --if-needed
```

외부 CAD·메셔·솔버의 배포 조건은 [THIRD_PARTY.md](THIRD_PARTY.md)에 정리되어 있습니다. 원제품 실행 파일과 복원 원문은 이 저장소에 포함하지 않습니다. 개발 대상은 `pikachu444/REA-BeidPrep`이며 기존 `pikachu444/caelab-prep`와 분리되어 있습니다.
