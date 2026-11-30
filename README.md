# REA-BeidPrep

BeidPrep의 전체 작업 범위를 목표로 개발하는 독립 **Qt 데스크톱 CAE 프로그램**입니다. 기존 CAELab Prep을 기반으로 CAD·메시·솔버 입력·해석 실행·결과 표시를 연결하고 있습니다. 웹 화면으로 감싼 프로그램이 아닙니다.

**현재는 개발 중입니다. 상용 BeidPrep과 동일한 완성도·정확도·성능을 확보한 배포판으로 표시하지 않습니다.** 원본 실행 파일이나 복원한 원문은 이 저장소에 포함하지 않습니다.

실제로 실행한 모델·Windows 작업과 미해결 문제는 [현재 개발 상태](docs/reconstruction/PRODUCT_STATUS.md)에 정리합니다. 검사 개수는 제품 완성률로 사용하지 않습니다.

## 실행

Windows에서는 저장소를 내려받아 `BeidPrep_Replica_Install_And_Run.bat`를 실행합니다. Python 3.11~3.13 또는 uv와 Git이 필요하며, 첫 실행에는 공개 의존성을 내려받을 인터넷 연결이 필요합니다. 이후에는 별도 `.venv-beidprep-replica` 환경에서 실행합니다.

수동 설치:

```powershell
python -I -m venv .venv-beidprep-replica
.\.venv-beidprep-replica\Scripts\python.exe -I -m pip install -e ".[gui,cad,reconstruction,native-build,nastran]"
.\.venv-beidprep-replica\Scripts\beidprep-replica.exe gui
```

Linux에서는 Python 3.11~3.13과 Git을 설치한 뒤 다음 명령으로 앱을 설치하고 CAD 실행 환경 설정을 엽니다.

```bash
bash BeidPrep_Replica_Install_And_Run.sh --setup-geometry
```

원본 CAELab Prep과 Python 환경을 공유하지 마십시오. 실행 파일·설정·사용자 데이터 경로는 분리되어 있습니다.

솔버는 실행 창의 **OpenCourant 다운로드 / 기존 설치 선택**에서 설정합니다. CAD 및 고급 메시 작업은 **Tools → CAD and meshing runtime setup**에서 PythonOCC와 패치된 Netgen을 설치하거나 기존 환경을 선택합니다. 선택한 경로는 다음 실행에도 유지됩니다. Netgen 소스 빌드에는 Linux의 C++ 컴파일러·zlib 개발 파일 또는 Windows의 Visual Studio 2022 C++ Build Tools가 필요합니다. **Help → Capabilities and runtime status**에서 실제 설치 상태를 확인할 수 있습니다.

## 작업 흐름

| 작업 | 프로그램에서 연결된 기능 |
|---|---|
| 모델 열기·저장 | Radioss 원문과 INCLUDE 관리, `.caeprep` 저장·재열기, Starter/Engine 내보내기 |
| CAD와 메시 | CAD 형상·중립면·두께 처리, 표면·체적 메시, 곡선 경계를 유지하는 부분 재메시, 기존 PART를 유지하는 삭제 면·빈 PART 복구, 품질 확인과 편집 |
| 재료와 조건 | native 카드 편집, MAT/PROP 타입 변경과 필드 손실 확인, failure/EOS 부착, 곡선·집합·하중·접촉 |
| 해석 실행 | OpenCourant 설치 선택, Starter/Engine 실행, 연속 Engine·재시작, 진행 상태와 중단 |
| 결과 | 변형·등고선·벡터·단면·시간이력·프로브, 강체 연결 표시, 실행 중 생성되는 결과 열기 |
| 섬유 배향 | 배향 가져오기·매핑, 재료 보정, 모델 내 적용과 native 입력 내보내기 |
| 작업 편의 | Undo/Redo, 선택과 가시성, 측정·주석, 로컬 자동화 |

기능별 사용법은 [재현 기능 문서](docs/reconstruction), 기반 문서 편집과 메시 흐름은 [사용 안내](docs/usage.md)에 있습니다. 과거 기반 프로젝트의 문서와 수치 기록은 당시 범위를 나타냅니다.

## 현재 해결 중인 주요 문제

- 복잡한 CAD의 중립면·두께 추출에서 원본과 다른 형상이 남아 있습니다.
- 섬유 배향의 실제 튜토리얼은 매핑과 해석 실행까지 연결했지만 하중·파단 응답이 원본과 일치하지 않습니다.
- Windows 소스 설치, 실제 6,080개 요소의 매핑·내보내기·저장·재열기, PythonOCC 및 패치된 Netgen 신규 설치와 CAD 메시 생성은 실행했습니다. 포터블 EXE와 전체 해석 작업은 별도 Windows 실행으로 확인 중입니다.
- 대형 실무 모델의 속도·메모리와 모든 기능의 Windows 작업 흐름은 아직 충분히 확인되지 않았습니다.

작은 예제나 개별 검사 성공을 전체 제품 완성으로 간주하지 않습니다. 개발의 기준은 실제 모델에서 작업을 끝까지 수행할 수 있는지입니다.

## 소스와 의존성

Python/PySide6/VTK 기반 앱과 자체 C++ 수치 모듈을 사용합니다. native 모듈은 `scripts/reconstruction/build_native.py`로 빌드합니다. 선택한 외부 CAD·메셔·솔버의 배포 조건은 [THIRD_PARTY.md](THIRD_PARTY.md)를 확인하십시오.

이 저장소는 `pikachu444/REA-BeidPrep` 전용 개발본이며 기존 `pikachu444/caelab-prep` 저장소와 분리합니다.
