# Netgen 계산의 단계별 저장과 제한 실행

`scripts/research/staged_netgen_seed.py`는 Linux/POSIX 연구 실행에서 원 CAD의 곡선, 표면, 체적 생성과 체적 최적화를 분리한다. 각 호출은 한 계산 스레드, 최대 3 GiB 주소 공간, 최대 240초를 사용한다. 이 명령은 완성된 혼합 메시의 품질 승인을 대신하지 않는다.

## 재개 절차

Netgen 6.2.2608, NumPy, SciPy와 이 저장소의 설치 패키지를 사용한다. 모든 출력 디렉터리는 새 경로여야 한다.

```sh
python scripts/research/staged_netgen_seed.py original.step surface-run --size 10 --phase surface
python scripts/research/staged_netgen_seed.py original.step volume-run --size 10 --phase volume --resume surface-run/surface.vol.gz
python scripts/research/staged_netgen_seed.py original.step optimized-run --size 10 --phase optimize --resume volume-run/volume.vol.gz
```

`surface` 호출은 곡선, 초기 표면, 추가 표면 최적화 뒤에 각각 완료 파일을 남긴다. 한 단계가 끝난 `*.vol.gz`와 같은 이름의 `*.vol.gz.json`, 숫자 배열 `*.npz`를 보존한다. 다음 단계가 중단돼도 앞선 완료 파일은 유지된다. 예를 들어 초기 표면에서 중단됐다면 저장된 `surface-initial.vol.gz`를 새 `surface` 호출의 `--resume`에 지정해 추가 표면 최적화부터 재개한다. `report.json`은 native 단계의 완료 여부와 초기 Tet의 품질 수치를 별도로 기록하며 `full_mesh_accepted`는 항상 거짓이다.

재개 전에는 원 CAD의 SHA256, native 저장 파일의 실제 SHA256, 원래 최대 요소 크기와 설정, 마지막 완료 단계, 원 CAD 면·곡선의 대응을 확인한다. 단순히 파일 이름이나 보고서의 성공 표시만 믿지 않는다. 저장 native 파일을 다시 읽은 뒤의 국소 크기장은 공개 `CalcLocalH`로 재구성하며, 이 사실을 보고서에 남긴다. 처음부터 실행한 native 내부 상태와 바이트 단위로 같다는 주장은 하지 않는다.

Netgen의 표면 생성 단계는 내부에서 최적화를 수행할 수 있다. 저장한 표면에 추가 최적화를 할 때는 실제 공개 `OptimizeMesh2d`를 호출한다. `GenerateMesh(start=4,end=4)`의 사실상 빈 호출을 완료된 최적화로 표시하지 않는다.

## 중단과 결과 보호

상위 관리 프로세스는 제한 시간, 출력 디렉터리의 `STOP` 파일, 사용자 취소를 확인한다. 중단 시 자신이 시작한 계산 프로세스 그룹을 정리하고 `ACTIVE.json`과 `run.json`에 마지막 상태를 기록한다. 외부 `SIGTERM`도 같은 정리 경로를 사용한다.

계산 프로세스는 무거운 라이브러리를 읽기 전에 자체 주소 공간 제한과 운영체제의 실제 시간 타이머를 설정한다. 따라서 관리 프로세스가 사라져도 제한 시간이 지나면 종료된다. 타이머는 Python이 native 계산에서 돌아오기를 기다리는 방식이 아니다. 종료 도중 쓰던 임시 파일과 완료 파일은 이름으로 구분하며, 완료 파일은 전체 기록 뒤에 원자적으로 게시한다.

기존 로그만 남은 출력 디렉터리도 새 실행으로 덮어쓰지 않는다. 원 CAD나 완료 단계가 손상되거나 서로 다른 입력을 섞으면 재개를 거부한다. 이 거부는 앞선 완료 결과를 삭제하지 않는다.

## 실제 타이어 확인 범위

원 CAD의 2,734면·7,688곡선과 최대 요소 크기 141.38610660552052 mm를 유지한 별도 단계 실행에서 초기 표면과 추가 표면 최적화, 체적 생성, 체적 최적화를 완료했다. 추가 표면 최적화는 20.15초, 체적 생성 native 계산은 58.57초, 최종 체적 최적화 native 계산은 30.07초였다. CAD 재열기·저장까지 포함한 각 체적 호출도 240초·3 GiB 안에서 끝났다.

마지막 초기 메시의 716,560 Tet 중 두 품질 기준의 합집합 183개가 여전히 미달이고, 고정 표면의 품질 상한에 걸리는 삼각형도 16개다. 따라서 이 기록은 타이어 메시의 최종 합격이 아니다. 완료 단계를 다시 만들지 않고 남은 경계와 체적 품질 수리를 계속할 수 있다는 실증이다. 이전의 한 번짜리 실행이 내부에서 왜 지연됐는지까지 확정하지 않는다.

재개 출처·설정·단계 검사, 완료물 덮어쓰기 거부, 부모 없이 실행한 계산의 자체 타이머, 실제 외부 종료 뒤 자식 프로세스 정리를 `tests/reconstruction/test_staged_netgen_research.py`에서 검사한다.
