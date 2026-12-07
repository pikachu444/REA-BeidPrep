# 계산 소유자가 사라져도 유지되는 worker 기한

별도 계산을 감시하는 부모의 timeout만으로는 부모가 강제 종료됐을 때 남은 native 계산을 제한할 수 없다. 생성·Netgen·저장 메시 검사 entry point가 SDK를 불러오기 전에 자기 한도를 설정하도록 보완했다.

## 동작

`worker_environment(timeout=...)`는 private 환경에 `REA_MESH_DEADLINE_MONOTONIC`을 기록한다. 이미 상위 기한이 있으면 새 예산과 비교해 더 이른 기한을 유지한다. Netgen 자동 재시도의 모든 시도도 같은 기한을 공유한다. 호스트의 환경 변수는 바꾸지 않는다.

각 POSIX worker는 `arm_worker_limits()`를 직접 호출한다. `REA_MESH_MEMORY_LIMIT_MIB`의 주소 공간 한도와 기본 SIGALRM/실시간 타이머를 SDK import 전에 설정한다. 기존 메모리 한도와 타이머가 더 엄격하면 그대로 유지한다. 타이머는 exec 뒤에도 남지만 fork로 새로 생긴 자식에는 상속되지 않으므로 Netgen을 포함한 각 entry point가 다시 설정한다. 외부 Python runtime을 선택할 때도 절대 기한을 지우지 않는다.

호스트에서 adapter 모듈을 import하는 동작은 한도를 설정하지 않는다. 일반 GUI subprocess에 Python `preexec_fn`을 추가하지 않는다. 이미 있던 부모의 취소·timeout과 프로세스 그룹 정리는 유지하며, 자식의 자체 SIGALRM 종료도 시간 초과로 분류한다.

Windows는 기존 job object 소유·종료 경로를 유지한다. 이 변경이 Windows에 POSIX 주소 공간 한도나 SIGALRM을 제공한다는 뜻은 아니다. 일반 CLI에서 시간 한도를 지정하지 않은 경우 새 기한을 임의로 만들지 않으며, GUI는 기존 계산 제한 시간을 계속 전달한다.

## 실제 검증

- 단독 worker가 새 Python 실행 파일로 exec한 뒤에도 자체 타이머로 종료된다.
- 생성·Netgen·재열기·호환 CLI 네 entry point에서 SDK import가 멈춰도 자기 기한이 적용된다.
- 같은 adapter를 호스트 모듈로 import할 때는 타이머와 메모리 제한이 변하지 않는다.
- 부모를 SIGKILL한 뒤 자식과 손자 계산이 동일한 절대 기한에 SIGALRM으로 종료된다. 별도 subreaper가 실제 종료 상태를 수집해 orphan을 남기지 않는다.
- 더 작은 기존 주소 공간 한도와 더 이른 타이머를 늘리지 않는다.
- 실제 Netgen CAD 체적 생성과 Gmsh 초기화 뒤에도 자기 제한이 유지된다. [28 Tet native 실행과 1.5초 종료 원값](../mesher-evidence/2026-12-07/worker-self-limit-native.json)을 보존했다.

새 제한·기존 process ownership·실제 Netgen·공차 boundary 재시도·생성/stream 재열기·실제 Qt 메뉴를 합친 76개 검사가 통과했다. Linux의 process 사례와 플랫폼 공통 환경 전달 검사는 `tests/reconstruction/test_worker_limits.py`에 있고 자동 검사에도 연결했다. 외부 anyio pytest 플러그인의 CallSpec2 경고 한 건은 별도로 남는다.

## 복구

계산이 끝나기 전에 종료되면 마지막 완료 CAD·표면·Tet 단계와 원자 저장 보고서를 사용한다. `.pending` 파일을 완료본으로 취급하지 않는다. 원 CAD SHA256, 설정, domain mapping, native bytes와 재시도 이력의 일치를 먼저 확인한다. 완료 파일 보존과 최종 전체 메시 합격은 계속 별도로 판정한다.
