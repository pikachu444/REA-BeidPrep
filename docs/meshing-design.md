# 메시 코드의 객체와 역할

메시 기능은 **설정 읽기 → 입력 고정 → 생성 → 품질 확인 → 모델 적용**으로 나눕니다. 창은 사용자의 입력과 화면을 담당하고, 메시 서비스는 GUI 없이 실행할 수 있습니다. 모델의 변경과 Undo는 기존 세션이 담당합니다.

## 다른 Python 프로그램에서 단일 솔리드 Hex 생성하기

Python 3.11 이상에서 이 저장소의 `python -m pip install '.[cad]'` 또는 빌드한 wheel의 `[cad]` 추가 의존성을 설치합니다. Linux에는 Gmsh를 위한 GL/GLU 런타임이 필요합니다. 아래 코드는 Qt 창이나 솔버 세션을 생성하지 않습니다.

```python
from caelab_prep.application.adaptive_hybrid_selection import HybridMeshPortfolio, HybridMeshingRequest

request = HybridMeshingRequest(length_unit="mm", core_size=5.0, min_scaled_jacobian=0.03)
mesh = HybridMeshPortfolio().generate("part.step", "results", request)
print(mesh.mesh_path, mesh.quality["hex8"]["count"])
```

| 객체 | 책임 |
|---|---|
| `HybridMeshingRequest` | 길이 단위, 셀 크기, 품질 하한, 시간, Tet 대체 허용 여부를 고정합니다. |
| `HybridMeshingStrategy` | `name`, `supports(request)`, `generate(...)`를 제공합니다. 각 전략이 자신의 실행 경로와 취소·시간 제한을 처리합니다. |
| `HybridMeshPortfolio` | 지원되는 기본 후보들을 비교하고 모두 탈락하면 복구 전략을 시도합니다. 원본 CAD와 각 MSH를 다시 열어 좌표 단위·소유·요소 연결·Jacobian·Tet SICN·체적을 검사합니다. 승인한 후보 중 Hex 체적률, 최저 scaled Jacobian, 소요 시간 순으로 선택합니다. |
| `CartesianHybridStrategy` / `HxtHybridStrategy` | 기본 생성기입니다. 고정 Cartesian 여유 거리를 지정하면 기본 HXT와 박판 재시도를 제외합니다. GUI의 기존 생성 함수도 같은 포트폴리오를 사용합니다. |

아래 예제는 호스트가 보유한 메셔의 저장 패키지를 기본 Cartesian 후보와 함께 평가합니다. 실제 외부 메셔는 `generate`에서 해당 메셔를 호출하고 생성한 패키지의 `report.json`을 반환하면 됩니다. 제품 코드의 분기를 수정하거나 상속 클래스를 추가할 필요가 없습니다.

```python
from pathlib import Path
from shutil import copytree
from caelab_prep.application.adaptive_hybrid_selection import CartesianHybridStrategy, HybridMeshPortfolio

class SavedMeshStrategy:
    name = "host_saved_mesh"

    def __init__(self, package):
        self.package = Path(package)

    def supports(self, request):
        return request.safety_margin == 0

    def generate(self, source, directory, request, *, timeout, cancel_event):
        package = directory / "host-mesh"
        copytree(self.package, package)
        return package / "report.json"

methods = (SavedMeshStrategy("my_saved_package"), CartesianHybridStrategy())
mesh = HybridMeshPortfolio(primary=methods, recovery=()).generate("part.step", "results", request)
print(mesh.core_audit["method_selection"])
```

저장 후보의 요청 크기(Cartesian 코어·표면 또는 HXT 표면 크기)는 호스트가 요청한 값과 일치해야 합니다. 예제의 보관 S6를 시험할 때는 코어 14.4529889534618 mm, 표면 8.67179337207708 mm를 사용합니다. 각 패키지에는 원본 STEP/BREP 사본, `request.json`, 원 CAD 소유 관계를 갖는 MSH 4.1, `report.json`이 필요합니다. 백엔드는 전달받은 폴더의 새 하위 디렉터리에 패키지를 완성합니다. [S6 예제 패키지](mesher-evidence/2026-12-02/cavity-repair/meshes/REA_M8_S6_S26_meshes.zip), [저장 패키지 판독 계약](../src/caelab_prep/application/generated_mesh_adoption.py), [호스트 전략 실행 테스트](../tests/test_hybrid_mesh_portfolio.py)를 함께 볼 수 있습니다. 같은 S6 입력에서 최저 scaled Jacobian 0.025는 HXT의 Hex 3,631개(체적 29.98%), 0.03은 Cartesian의 22개(4.20%)를 선택합니다.

이 API의 범위는 단일 CAD 솔리드와 기존 검증기가 지원하는 표준 Hex8·Pyramid5·Tet4입니다. 기존 Netgen 고정 경계 패키지는 별도의 조립체·경계 재사용 진입점에서 엽니다. 새 요소군·조립체 접촉·별도 솔버 카드까지 지원하려면 해당 판독기와 어댑터를 구현해야 합니다. 다른 언어에서 MSH와 STEP은 파일로 교환할 수 있습니다. C++ 바인딩은 제공하지 않습니다. 중립면은 `AdaptiveMidmesh`와 `CubicMedialPatches`에 점과 오차 평가 함수를 주입하고, CAD 조회와 BREP 생성에 PythonOCC를 사용합니다. [중립면 구현과 결과](adaptive-medial-research.md)

## 이번에 바꾼 구조

기존 문서·세션·Undo는 이미 객체로 분리되어 있었습니다. 문제가 된 부분은 CAD 메시 함수가 옵션 검증과 임시 파일·프로세스·결과 처리를 모두 수행하고, Native 메시 창 안에 생성 알고리즘 분기가 들어 있던 점입니다. 이 두 흐름을 다음 책임으로 나눴습니다.

| 객체 | 담당하는 일 | 수정할 때 |
|---|---|---|
| `CadMeshRequest` | CAD 파일·단위·크기·면 선택·경계 분할을 검증하고 호출자의 설정을 복사 | CAD 메시 입력 옵션을 추가할 때 |
| `CadMeshJob` | 입력 사본 준비, 외부 작업 실행, 결과 읽기·검사·출력 | 파일과 실행 흐름을 바꿀 때 |
| `CadMeshArchive` | Netgen 메시 배열·CAD 소유 관계·원본 사본·생성 옵션의 저장과 복원; 이동한 패키지 검사 | 메시를 다시 생성하지 않고 저장 후보를 회수할 때 |
| `CadTopology` | 원래 CAD 면·변·솔리드의 대응과 소유 관계 | 선택 면이나 복수 부품을 다룰 때 |
| `CadSurfacePlan` | 공유 경계 분할, 정확한 seed, 기존 경계 유지, 구조화 가능 면 | 구조화/부분 재메시 제약을 추가할 때 |
| `CadSurfaceConverter` | 구조화 면과 자유 Quad 생성의 조합 | 표면 메시 전략을 바꿀 때 |
| `MeshGenerationRequest` | 기존 메시와 선택 조건의 작업 시작 시점 사본 | 기존 메시 편집 입력을 추가할 때 |
| `MeshGenerationService` | Quad·평활화·Tet 전략 선택, 취소 확인, 품질 계산 | 공통 생성 흐름을 바꿀 때 |
| `QuadSurfaceStrategy` / `SmoothSurfaceStrategy` / `TetraVolumeStrategy` | 각 알고리즘 호출과 해당 제약 | 새로운 생성 방법을 추가할 때 |
| `OwnedMeshingProcess` | 자식 프로세스·로그·취소·시간 제한·종료 회수 | 실행 안정성을 고칠 때 |
| `CadMeshQualitySummary` | 기존 품질 기준으로 경고 개수와 문제 CAD 면을 요약 | 생성 후 품질 안내를 바꿀 때 |
| `RevolvedSweepCandidate` | 회전 분할의 원시 결과·부품·경계·실제 Hex8를 GUI와 독립적으로 표현 | 회전체 결과와 파일 회수를 확장할 때 |
| `GeneratedSolidAdmission` | 생성 자산·요소 소유권·폐경계·솔버 가족과 native 좌표 반올림 후 품질을 재확인 | 생성된 Hex/Tet의 모델 적용을 확장할 때 |

계산식과 배열 연산은 작은 함수로 유지합니다. 수치 함수를 모두 클래스로 감싸거나 알고리즘마다 새 문서·Undo 이력을 만들지 않습니다.

## 실행과 모델 변경의 경계

```mermaid
flowchart TD
    UI["Qt 창"] --> Request["입력 사본"]
    Batch["배치·자동화"] --> Request
    Request --> Service["메시 서비스"]
    Service --> CAD["CAD 작업·외부 프로세스"]
    Service --> Surface["표면·Tet 생성 전략"]
    CAD --> Candidate["결과·품질 확인"]
    Surface --> Candidate
    Candidate --> Session["기존 세션에 적용·Undo"]
```

- 생성 도중 입력이나 문서가 바뀌면 오래된 결과를 현재 모델에 적용하지 않습니다.
- 외부 메시 작업을 취소하면 작업 프로세스를 종료·회수합니다. Fast 작업을 취소한 뒤 Standard 작업을 새로 시작하지 않습니다.
- 같은 프로세스에서 실행하는 표면 C++ 계산은 호출이 반환된 다음 취소를 처리합니다. 반환 전 즉시 중단되는 기능으로 표시하지 않습니다.
- 실패하거나 취소된 결과는 모델에 적용하지 않습니다. 기존 재료·속성·부분 재메시 참조와 Undo 흐름을 사용합니다.
- 품질 계산은 작업 스레드에서 나눠 처리합니다. 기존 품질 화면의 지표와 기준을 재사용하며, 경고를 위해 메시 좌표나 요소를 바꾸지 않습니다.
- `mesh_cad()`와 `generate_candidate()` 호출은 호환 진입점으로 유지합니다. 기존 호출부를 한꺼번에 바꿀 필요가 없습니다.

## 저장 후보와 모델 적용의 경계

Netgen CAD 창의 **Open saved mesh…**는 `report.json` 또는 `archive.json`을 선택하고 작업 스레드에서 `CadMeshArchive.load()`를 호출합니다. 이 경로는 메셔를 실행하지 않습니다. 배열과 CAD 면·부품 소유 관계를 검사하고 패키지의 `source.*`에 경로를 다시 연결한 뒤 기존 품질 표시와 영역별 채택 흐름을 사용합니다. 파일 열기 자체는 현재 모델을 변경하지 않습니다.

저장은 `archive.json`·`report.json`·`mesh.npz`·원본 CAD 사본을 새 하위 폴더로 함께 발행하며 기존 패키지나 원본 CAD를 덮어쓰지 않습니다. 원래 CAD 경로는 별도로 유지해 모델 저장·내보내기의 원본 보호에도 연결합니다. 구버전 패키지에 생성 옵션이 없으면 `options=None`으로 유지하고 화면에 미기록 상태를 표시합니다. 부분적인 진단값이나 현재 창의 기본값으로 과거 생성 옵션을 만들어 내지 않습니다.

같은 CAD 범위에 이미 채택한 메시가 있으면 기존 PART와 참조 영향을 검토하고 **Use saved mesh to replace**의 명시적 확인을 받습니다. 이후 **Adopt all regions**에서 저장 배열을 기존 세션의 교체·Undo 경로에 적용합니다. 확인 이후 문서나 원본이 바뀌면 다시 검토하며, 저장 후보를 열었다는 이유로 중복 메시를 추가하지 않습니다.

이 객체는 Hex/Gmsh 생성 창의 `metadata.json`·MSH·XAO 후보를 읽는 객체와 별개입니다. 두 창 모두 기존 채택 경계를 사용하지만 파일 형식을 섞지 않습니다. 사용법과 정상 메뉴·파일 선택 경로의 검증은 [저장 CAD 메시 복구](saved-cad-mesh-recovery.md)에 연결합니다. 기존 [대형 메시 앱 실측](complex-mesh-session-check.md)은 내부 `_finished` 경계로 저장 배열을 복원한 기록으로 유지하며 새 메뉴 경로의 측정으로 바꾸어 해석하지 않습니다.

## 파일 위치

| 파일 | 내용 |
|---|---|
| [`cad_mesh_job.py`](../src/caelab_prep/reconstruction/cad_mesh_job.py) | CAD 요청과 작업 객체 |
| [`cad_mesh_archive.py`](../src/caelab_prep/reconstruction/cad_mesh_archive.py) | Netgen 저장 패키지의 검사·복원·새 폴더 저장 |
| [`cad_mesh_pipeline.py`](../src/caelab_prep/reconstruction/cad_mesh_pipeline.py) | CAD 위상·경계 제약·표면 변환 |
| [`cad_meshing.py`](../src/caelab_prep/reconstruction/cad_meshing.py) | 공개 호환 API, 결과 검사, worker 진입점 |
| [`mesh_generation.py`](../src/caelab_prep/reconstruction/mesh_generation.py) | GUI와 독립된 메시 생성 서비스·전략 |
| [`meshing_process.py`](../src/caelab_prep/reconstruction/meshing_process.py) | 공통 프로세스 수명 관리 |
| [`cad_mesh_quality.py`](../src/caelab_prep/reconstruction/cad_mesh_quality.py) | 생성 후보의 품질 경고와 문제 면 요약 |
| [`reconstruction_meshing.py`](../src/caelab_prep/ui/reconstruction_meshing.py) | Native 메시 창과 작업 상태 표시 |
| [`reconstruction_cad_mesh.py`](../src/caelab_prep/ui/reconstruction_cad_mesh.py) | CAD 메시 창·영역별 재료/속성·적용 |
| [`revolved_mesh.py`](../src/caelab_prep/application/revolved_mesh.py) | GUI에서 분리한 회전체 후보와 이동한 자산 재결합 |
| [`generated_mesh_adoption.py`](../src/caelab_prep/application/generated_mesh_adoption.py) | 생성된 솔리드의 회수·검증·native 적용 경계 |

회전체 후보 구성 코드를 창 파일에서 이동했습니다. 창은 후보 열기·선택·표시를, 생성물 검증 객체는 파일과 전체 요소 대조를, 기존 세션은 재료·속성·ID 배정과 단일 Undo 명령을 담당합니다. 파일만 옮겼다는 이유로 원래 CAD나 MSH 검사를 생략하지 않습니다. 순수 Hex8·명시적 Tet fallback은 채택할 수 있습니다. Pyramid5는 기본 배포 솔버에서 계속 차단하며, 독립 검증한 실행파일 쌍을 명시적으로 선택한 실험 프로필에서만 제한된 LAW1·작은 변형 모델의 native 채택을 허용합니다. [실제 지원 조건](pyramid-native-solver-findings.md)을 따릅니다.

이 구조 정리는 메시 알고리즘의 정확도나 상용 프로그램과의 동등성을 새로 보장하지 않습니다. 결과의 실제 차이는 [같은 입력의 옵션 비교](meshing-options.md), 어려운 형상의 처리 방법은 [설정·실패 해결 안내](meshing-guidance.md)에서 확인할 수 있습니다.

주요 생성기는 C++이지만 Python 변환·표시와 일부 알고리즘의 대형 모델 비용은 남아 있습니다. [실제 시간·메모리와 최적화 대상](meshing-performance.md)을 확인하십시오.

## 대형 CAD 창의 메모리 수명

메시 후보의 원래 typed 배열과 품질 검사는 채택이 끝날 때까지 유지합니다. 채택을 시작하면 후보의 화면용 연결 목록·VTK 데이터만 먼저 해제하고, 성공하면 세션의 native 화면 데이터를 함께 사용합니다. 채택 전 오류에는 후보·선택·카메라·재료 선택을 복구합니다. 모델 변경 이후 표시 오류는 채택 실패로 바꾸지 않습니다.

완료된 worker의 Qt signal 연결과 닫힌 VTK 창의 선택 observer도 해제합니다. offscreen interactor가 부모를 강하게 참조하지 않게 하되, Qt 자식 소멸 다음 이벤트까지 Python 객체를 유지하는 기존 보호는 보존합니다. 실제 메뉴에서 만든 창의 worker·dialog·viewport·grid가 함께 해제되는 소형 검사와 전체799,662Tet GUI 흐름에서 확인했습니다. [실제 비용과 실패 기록](complex-meshing-comparison.md#brush-housing-trim-update)을 참고하십시오.
