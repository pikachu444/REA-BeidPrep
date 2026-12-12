# 저장한 1D에서 CAD 표면을 나누어 재개하기

> 이 도구는 Linux/POSIX의 연구용 CAD 표면 재개 CLI다. 일반 GUI 자동 생성의 완료나 전체 Tet 품질 합격을 뜻하지 않는다.

## 목적과 현재 범위

복잡한 CAD를 한 번의 `generate(2)` 호출로 만들면 기한 종료 전에 끝난 면도 파일로 남지 않을 수 있다. `scripts/research/gmsh_surface_batches.py`는 저장된 1D 또는 부분 표면에서 최대 32개 면씩 계산하고, 검증한 배치를 저장한다. 초기 파일과 소비자가 이미 사용한 고정 파일은 덮어쓰지 않는다. 기본값은 16면·1배치·180초다. 한 호출은 최대 240초·3GiB·1 thread로 제한하고, 상위 프로세스의 더 이른 기한이나 더 작은 메모리 한도는 유지한다.

현재 한 개의 CAD solid와 Point1/Line2/Tri3, Gmsh 4.15.2에서 실제 확인했다. 기존 체적 요소가 있는 입력, 다른 원본·설정·domain, native parameter가 빠진 옛 XYZ 전용 checkpoint는 자동으로 이어 쓰지 않는다. POSIX `flock`으로 동일 작업 폴더의 동시 생성·내보내기를 막는다. 이 잠금은 프로세스가 강제 종료되면 OS가 해제한다. Windows의 이 연구 CLI 실행은 아직 지원하지 않으며 제품의 기존 Windows worker 보호와 혼동하지 않는다.

## 실행

저장소에서 `PYTHONPATH=src`와 Gmsh/NumPy가 설치된 Python을 사용한다. `producer.json`은 CAD SHA256, 실제 MSH SHA256, geometry policy와 실제 생성 설정을 연결해야 한다. 기존 staged Gmsh의 생성 보고서도 지원한다.

```bash
PYTHONPATH=src python scripts/research/gmsh_surface_batches.py init \
  source.brep curves.msh new-work --record producer.json \
  --batch-size 16 --max-batches 4 --seconds 170

PYTHONPATH=src python scripts/research/gmsh_surface_batches.py resume \
  new-work --batch-size 32 --max-batches 8 --seconds 170

PYTHONPATH=src python scripts/research/gmsh_surface_batches.py resume \
  new-work --faces 165 166 167 --seconds 170

PYTHONPATH=src python scripts/research/gmsh_surface_batches.py export \
  new-work new-consumer-snapshot
```

`--faces`는 현재 domain에 속한 미완료 면만 최대 32개 지정한다. 느린 면을 건너뛰어 다른 면을 먼저 저장할 수 있지만 건너뛴 면은 미완료로 남는다. 일부 삼각형만 있는 면도 미완료로 판단하며, 그 면을 명시적으로 다시 계산할 때 그 면만 지운다. 다른 저장본을 사용하는 후속 작업은 회전하는 내부 슬롯을 직접 소비하지 않고 `export`로 만든 별도 snapshot을 사용한다. 경로를 옮긴 동일 CAD는 `resume --source 다른경로`로 바이트 SHA를 대조한 후 사용할 수 있다.

생성 기록의 `settings`에는 다음 여섯 항목이 필요하다. `Mesh.MeshSizeMax`, `Mesh.MeshSizeMin`, `Mesh.MeshSizeFromCurvature`, `Mesh.MeshSizeFromPoints`, `Mesh.MeshSizeExtendFromBoundary`, `Mesh.Algorithm`. `source_policy`는 `original_geometry`, `representation_candidate`, `explicit_geometry_candidate` 중 실제 입력에 맞는 값을 유지한다. 기존 CAD 후보를 원형으로 바꾸어 표시하거나 다른 2D 설정을 같은 session에 몰래 섞지 않는다. 초기 `init --surface-settings surface.json`으로 2D Algorithm/Extend 두 옵션만 명시적으로 바꿀 수 있다. 이때는 Tri가 없는 1D 입력만 허용하고 원 producer 설정, 요청 override, 실제 적용 설정을 모두 SESSION에 남긴다. 재개 중에는 이 옵션을 받지 않는다. Dust의 같은 원 1D에서 Algorithm2가 170초를 넘긴 face 164를 Algorithm6로 3.68초에 생성·저장·재열기했지만, 낮은 facet 품질 457개는 그대로 보고해 전체 합격과 구분했다.

## 완료 배치의 조건

각 native 호출의 앞뒤에서 원 CAD entity와 유향 경계, 모든 0D/1D 좌표·소속·연결·parameter, 비대상 면의 좌표·유향 Tri·parameter가 유지돼야 한다. 절점/요소 번호 변경은 허용하지만 같은 소속·좌표를 가진 별개 절점의 모호한 identity는 거절한다. 실제 native parameter가 없는 경우도 값이 있는 경우와 구분해 저장한다.

선택 면에 삼각형이 하나라도 있다는 이유로 완료 처리하지 않는다. 세 절점이 서로 다르고 실제 3D 면적이 양수인 Tri만 허용하며, 중복 Tri·내부 edge의 불일치·원 1D CAD wire와 맞지 않는 외곽 경계는 거절한다. 주기 seam의 반대 incidence는 상쇄한다. 극미세하지만 유효한 삼각형을 전역 bbox epsilon으로 버리지 않는다. 이 검사는 면의 위상 경계 완료를 확인하며, 전체 외향성·자기 교차·CAD 거리·최종 체적 품질은 별도 전수 검사가 필요하다.

새 MSH는 별도의 native CAD model에 실제로 다시 불러와 좌표·소속·유향 연결·곡선/면 parameter를 대조한 뒤에만 게시한다. 현재와 직전 두 슬롯만 보유하고 마지막 `CURRENT.json` 포인터를 원자 교체한다. 기록 중 중단되면 기존 현재 슬롯이 남는다. 직전 슬롯은 다음 쓰기에 쓰일 수 있으므로 별도 장기 소비본으로 사용하지 않는다. 실행 소스와 작은 이력도 함께 남긴다.

## 실제 확인

[통합 93개 검사](../mesher-evidence/2026-12-07/surface-batch-regressions.json)는 실제 cylinder의 주기 seam·CAD 생성·1D 저장·부분 면 생성·새 CLI 재개·고정 export, 부모 SIGKILL 뒤 작업 자식 자체 종료, 잠금 해제, 기록 중단, parameter 손실과 퇴화 면 거절을 포함한다. 기존 worker 기한 및 Netgen 단계 재개 회귀도 함께 통과했다.

실제 Dust는 강화한 저장·재열기 경로에서 80면을 21.15초·214.75MiB에 만들었다. 이후 face 164가 자체 170초 기한을 넘었을 때 직전 160면은 남았고 다른 면을 선택해 재개했다. 실제 Mount는 처음 64면 25.07초, 다음 실행에서 256면까지 저장했다. source의 두 다른 원호가 같은 한 선분으로 축약돼 face 226에 `[a,a,b]` 퇴화 Tri가 생긴 문제도 검출했다. 원호당 원 CAD 중점 한 개를 추가하고 인접 면 3개만 다시 만들어 정상 면적·경계·저장재열기를 확인했다. 이 Mount는 고친 trim 표현 후보이며 원형이나 전체 메시의 성공으로 세지 않는다. [모델별 범위](../mesher-evidence/2026-12-07/cad-boundary-continuation.md)를 따른다.

Gmsh의 `MeshOnlyVisible`은 공식 문서상 experimental 옵션이므로 그 옵션 자체를 보존 증명으로 쓰지 않는다. 위 독립 비교를 통과한 배치만 저장한다. [Gmsh mesh 옵션](https://gmsh.info/doc/texinfo/#Mesh-options)

## 원 CAD에서 새로 시작하고 현 오차가 큰 구간을 나누기

2026-12-12 · 기존 checkpoint가 없을 때 단일 원본 STEP/BREP에서 1D를 생성하고 별도 CAD 모델에 다시 불러온 뒤 `producer.json`을 기록한다. 기존 1D나 부분 표면이 있으면 첫 단계는 생략한다. 각 단계는 새 출력 폴더에서 실행한다.

```sh
export PYTHONPATH=src
python scripts/research/prepare_curve_checkpoint.py source.step initial --size-mm 4
python scripts/research/gmsh_curve_order.py source.step initial/curves.msh initial/producer.json first --refine-chord-mm .02
python scripts/research/gmsh_curve_order.py source.step first/surface.msh first/producer-binding.json second --refine-chord-mm .02
```

`--refine-chord-mm`과 수동 `--faces`는 한 번에 하나만 선택한다. 모든 인접 면이 비어 있는 곡선 중 각 Line2의 매개변수 1/4·1/2·3/4 위치에서 평가한 CAD 점과 유한 선분 사이의 최대 거리가 가장 큰 곡선 하나를 고른다. 목표를 넘는 구간만 매개변수 중간에서 이분한다. 해당 곡선의 모든 표본이 목표에 들어와야 진행한다. 12회 또는 새 절점 256개를 넘겨야 하는 경우와 적합한 곡선이 없는 경우는 게시하지 않는다. 표본 거리는 연속 곡선의 최대 거리나 전체 표면 편차를 보장하지 않는다.

원래 꼭짓점과 곡선 절점의 ID·좌표·매개변수를 유지한다. 분할된 Line2의 ID는 첫 자식이 이어받고 나머지 자식은 새 ID를 얻는다. 대상 곡선을 공유하는 모든 면을 같은 작업에서 생성한다. 이미 삼각형이 있는 면을 지우지 않는다. 부분 표면의 다른 절점과 요소·UV가 달라지거나 선택 면의 외곽선, 내부 방향, CAD 법선 또는 저장본의 재열기 검사가 실패하면 결과를 기각한다. 중단되면 이전 단계의 원본 입력과 producer 기록이 그대로 남는다. [원본 3종의 동일 면 대조 시험](../mesher-evidence/2026-12-12/README.md)을 참조한다.

전체 표면을 내보낸 후 `scripts/research/fill_gmsh_surface.py`로 선형 경계를 유지한 Tet4 체크포인트를 생성할 수 있다. [동일 외피에서 세 방법을 비교한 S9 실행 절차](../mesher-evidence/2026-12-12/README.md)를 따른다. 체적 생성과 Tet 품질 합격, 혼합 메시 승인은 별도 판정이다.
