# BeidPrep Replica와 원본 CAELab Prep의 공존

이 제품은 원본 저장소나 설치 폴더에 덮어쓰지 않습니다. 별도 소스 폴더의 전용 Python 환경 또는 독립 portable 폴더에서 실행합니다. 원본 설정·재료 라이브러리·솔버 경로를 자동으로 읽거나 이전하지 않습니다. 기존 프로젝트 열기, 재료 가져오기, 솔버 폴더 선택은 사용자가 명시한 경로만 사용합니다.

| 구분 | BeidPrep Replica |
|---|---|
| Python 배포물 / 명령 | `beidprep-replica` |
| Windows EXE / portable 폴더 | `beidprep-replica.exe` / `BeidPrep-Replica` |
| 소스 설치 환경 / 바탕 화면 바로가기 | `.venv-beidprep-replica` / `BeidPrep Replica.lnk` |
| Windows AppUserModelID / desktop ID | `CAELab.BeidPrepReplica` / `beidprep-replica` |
| Qt 설정 | 조직 `CAELab`, 앱 `BeidPrepReplica-main`, `-gallery`, `-cad`, `-runtime`; UI profile은 뒤에 추가 |
| 사용자 데이터 | Qt `GenericDataLocation` 아래 `CAELab/BeidPrepReplica/` |
| 솔버 / 실행 폴더 / 재료 DB | 사용자 데이터 아래 `solvers/`, `runs/`, `fibre-materials/` |
| 복원 CAD 캐시 / 후보 미리보기 | 시스템 임시 폴더 아래 `beidprep-replica/` |
| 테마 / 언어 환경변수 | `BEIDPREP_REPLICA_THEME_MODE`, `BEIDPREP_REPLICA_UI_LANGUAGE` |

충돌할 수 있던 고정 임시 경로만 분리했습니다. 다른 작업의 `TemporaryDirectory`는 기존처럼 매번 고유한 임시 폴더를 만듭니다.

Qt 설정은 조직 공통 설정으로의 fallback도 끕니다. Linux에서는 보통 설정이 `~/.config/CAELab/BeidPrepReplica-*.conf`, 데이터가 `~/.local/share/CAELab/BeidPrepReplica/`에 위치합니다. 실제 OS 경로는 Qt가 결정합니다. 명시적 `--settings-file`, 실행 폴더·재료 DB 경로 지정은 그대로 지원합니다.

내부 Python import 이름은 `caelab_prep`를 유지했습니다. 따라서 원본 `caelab-prep`와 새 `beidprep-replica`를 **같은 Python 환경에 pip 설치하면 안 됩니다**. 배포물 이름만 바꿔도 공유 namespace의 파일 충돌은 사라지지 않습니다. 고유 bootstrap은 앱 import 전에 원본 배포물을 탐지하면 실행을 거절하며, console 실행기는 `-I`로 다시 시작하여 `PYTHONPATH`와 user-site의 원본 모듈을 가져오지 않습니다. 자식 Python worker가 이 경로를 다시 물려받지 않도록 현재 프로세스에서만 Python 경로 환경변수를 정리하고 safe-path/user-site 차단을 적용합니다. `python -m caelab_prep`는 내부 namespace를 직접 선택하므로 공식 공존 실행 경로가 아닙니다. 외부 PYTHONPATH나 현재 폴더가 원본을 가리키면 원본이 먼저 선택될 수 있습니다. 고유 실행기를 사용하세요. 외부 CAD Python 3.10 worker도 정확한 제품 source root를 먼저 고정하여 원본 namespace를 가져오지 않으며, 상대 입력 경로를 위한 현재 폴더는 유지합니다.

원본 환경에 이미 함께 설치했다면 그 환경을 이 설치기로 고치거나 삭제하지 말고 새 전용 환경을 만드세요.

공식 소스 설치기는 소유권 marker, checkout 경로, venv 설정을 검사합니다. 기존 `.venv`는 건드리지 않으며, 전용 경로라도 소유권을 확인할 수 없거나 원본 배포물이 들어 있거나 배포 metadata/인터프리터가 손상되어 검증할 수 없으면 `-ForceReinstall`에서도 보존하고 중단합니다. Portable 빌더도 원본 배포물이 있는 의존성 환경을 거절합니다. 기본 파일 연결을 등록하거나 기존 바로가기를 바꾸지 않습니다.

`.caeprep`, `.beid`, RAD 문서와 `caelab-prep-live` 프로토콜 이름은 호환성을 위해 유지합니다. 파일은 명시적으로 고르고 live 연결은 고유 token과 임의 포트를 사용합니다. 기본 연결 설명 파일 이름만 `beidprep-replica-connection.json`으로 분리했습니다. reconstruction 전용 worker 및 solver 검증 환경변수는 원본에서 쓰이지 않으므로 변경하지 않았습니다.

Linux의 실제 별도 환경·wheel·Qt 설정·UI 데이터 경로 검증과 Windows용 설치기/portable 구조 검사를 구분합니다. Windows 바탕 화면·레지스트리·EXE를 실제로 두 제품과 함께 설치해 실행하는 검증은 별도 Windows 수락 작업입니다.

검증 수치와 원본 동시 실행·설정 sentinel·live 인증·독립 종료의 요약은 [검증 기록](product-identity-validation.json)에 있습니다. 원본을 같은 임시 HOME에 띄운 실제 두 Qt 프로세스가 서로 다른 설정과 포트로 동작했고, 한쪽 종료가 다른 창이나 원본 설정 파일을 바꾸지 않았습니다.
