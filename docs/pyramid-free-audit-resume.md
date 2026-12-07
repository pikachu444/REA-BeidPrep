# 저장이 끝난 혼합 메시의 검사 재개

대형 피라미드 없는 혼합 메시의 MSH 저장은 끝났지만 전체 검사 중에 프로세스가
종료됐다면, 다음 명령으로 **같은 파일의 검사만 다시 수행**합니다.

```bash
python -m caelab_prep.adapters.pyramid_free_resume PACKAGE
```

`PACKAGE`는 생성기가 만든 결과 폴더입니다. CAD·메시 런타임이 설치된 Python과
`PYTHONPATH=src` 또는 설치된 패키지를 사용합니다. 새 Tet 생성이나 혼합 요소 분할을
반복하지 않으며, 큰 `mesh.npz` 미리보기도 만들지 않습니다.

## 재개할 수 있는 상태

폴더에는 `report.json`, `stream-write-complete.json`, 보고서에 기록된 원 CAD와
Tet seed, 그리고 완전히 저장된 `mesh-unverified.msh`가 있어야 합니다. 검사가 끝난
뒤 이름을 바꾸고 보고서를 쓰기 전에 종료된 경우에는, 같은 해시의 `mesh.msh`
하나만 있어도 복구합니다. 두 이름의 MSH가 동시에 있거나 writer의 `.pending`
파일이 남아 있으면 임의로 하나를 고르지 않습니다.

생성기는 writer가 파일 전체를 저장·동기화·해시 계산한 직후 완료 체크포인트를
저장합니다. 체크포인트와 새 보고서 사이에서 중단됐을 때는 기록된 **이전 보고서의
정확한 SHA와 형상·입력 정책이 함께 일치**해야 복구합니다. 완료 체크포인트가 생기기
전에 중단된 실행과 과거 버전의 체크포인트 없는 출력은 이 명령의 대상이 아닙니다.
그 경우 보존된 Tet seed를 [기존 생성 명령](pyramid-free-meshing.md)의 입력으로 써서
새 결과 폴더에서 이어갑니다.

이미 `report.json`의 `accepted`가 `true`인 완성 패키지에는 기존 재열기 명령을 사용합니다.

```bash
python -m caelab_prep.adapters.pyramid_free_archive PACKAGE NEW_AUDIT_DIR --audit-only
```

## 검사와 완료 처리

재개는 앞선 부분 검사 결과를 합격 근거로 사용하지 않고 저장 파일 전체를 다시 검사합니다.

- 원 CAD·Tet seed·완료 MSH의 해시와 크기, writer 당시 보고서 snapshot을 대조합니다.
  파일은 같은 폴더의 일반 파일이어야 하며 경로 탈출과 심볼릭 링크는 거절합니다.
- seed 자체의 원 CAD 연결 정보를 검사하고, 실제 저장 seed에서 기대 좌표·외피·CAD
  면과 곡선 소속을 다시 계산합니다. 외부 manifest만으로 메시를 승인하지 않습니다.
- 실제 MSH 바이트를 읽고 모든 Tet4·Hex8·Wedge6를 native Gmsh의 제한된 크기 묶음으로
  검사합니다. 전체 유향 면 접속과 외피·곡선 소속도 검사합니다. 대형 출력 전체를
  하나의 Gmsh 모델에 올리는 방식은 아닙니다.
- 모든 family의 corner scaled Jacobian `0.025`, Tet4 SICN `0.08`, 양의 native
  Jacobian 조건을 유지합니다. 원 CAD 및 기존 checkpoint CAD 체적에 대한 상대 오차
  `0.03` 이하, Tet 분할의 체적 상대 오차 `1e-9` 이하도 그대로 적용합니다.
- seed에 명시적 경계 공차 수리 이력이 있으면 보고서와 정확히 대조하고 보존합니다.
  재개가 그 후보를 원형 정확 후보로 바꾸지 않습니다. 좌표나 연결을 새로 수정하지도 않습니다.

모든 검사가 통과하고 자산 해시를 다시 확인한 뒤에만 MSH 이름을 승격하고
`report.json`을 `accepted=true`, `stage=complete`로 원자 저장합니다.
실패·취소 시 원 보고서와 메시를 유지합니다. 진행은 별도 `audit-resume.json`에 남기며,
최종 보고서가 완료된 뒤 보조 진행 기록만 저장되지 않은 경우에는 완료 판정을 뒤집지 않습니다.

## 중단과 자원 제한

동일 폴더의 동시 재개는 비차단 OS 파일 잠금으로 거절합니다. 프로세스가 강제로 종료돼도
잠금은 OS가 해제하므로, 남아 있는 lock 파일을 사용자가 지울 필요는 없습니다.
API `resume_package(folder, cancel=None, progress=None)`는 단계와 native 요소 묶음 사이에
취소를 전달합니다. 원 보고서는 합격 전에 갱신하지 않습니다.

CLI는 native SDK를 읽기 전에 한 스레드와 기본 240초 기한, 3GiB 주소 공간 상한을
설정합니다. 더 짧은 상속 기한과 더 낮은 메모리 상한을 유지합니다. 자체 POSIX timer와
주소 공간 제한은 POSIX 환경의 보장입니다. Windows의 강제 프로세스·메모리 회수는
기존 소유 프로세스의 job object 경로에 의존하며, 단독 CLI에 POSIX와 같은 보장을
주장하지 않습니다. API를 호스트에서 import하는 것만으로 호스트 제한을 바꾸거나
CAD SDK를 읽지는 않습니다.

작은 실제 CAD의 새 프로세스 재개, native 검사 중 강제 종료, writer 체크포인트와
보고서 사이 종료, rename 직후 종료, 동시 잠금, 입력·품질·공차 정책 변조,
완료 후 보조 기록 실패를 `tests/test_pyramid_free_resume.py`에서 검사합니다.
