# 국소 CAD 표면을 고친 뒤 이어서 생성하기

이 연구 CLI들은 완료한 면을 보존하면서 표면 생성의 정체와 불량 삼각형을 고친다. 입력 CAD와 저장 MSH를 producer record의 SHA 및 설정에 대조하고 별도 프로세스에서 실행한다. 현재 Linux/POSIX 연구 경로이며 일반 GUI의 자동 기본 동작은 아니다.

## 과도하게 나뉜 원호

짧은 원호에 불필요하게 많은 구간이 생기면 인접 면의 계산량이 커진다. `repartition_unmeshed_circle.py`는 **인접 면이 모두 미완료인 열린 Circle 원호**에 한해 분할 수를 명시적으로 줄인다. 원 CAD 꼭짓점 두 개와 나머지 모든 곡선·완료 면의 좌표, 연결, native parameter는 유지한다. 기존 체적 요소가 있는 입력은 거절한다.

```bash
PYTHONPATH=src python scripts/research/repartition_unmeshed_circle.py \
  source.brep partial.msh producer.json circle-candidate \
  --curve 3023 --intervals 32 --seconds 90
```

구간 수는 기존보다 작아야 한다. 원 Circle의 각도 간격은 기록된 곡률 해상도를 만족하고, 실제 3D chord는 기록된 최대 크기를 넘지 않아야 한다. 새 절점은 원 곡선의 parameter 평가값으로 만든다. 원 곡선 자체는 변하지 않지만 선분으로 근사한 경계는 달라지므로 최대 chord와 중간점에서의 근사 오차를 따로 기록한다. 이 표본값을 전체 CAD의 연속 거리 상한으로 표시하지 않는다.

후속 입력은 `circle-candidate/partial.msh`와 `producer-binding.json`이다. 원 1D나 완료한 전체 표면을 덮어쓰지 않는다. 실제 새 CAD 모델에 저장 파일을 다시 불러와 모든 보존 항목을 대조한 뒤 파일을 동기화하고 게시한다.

실제 Mount의 변경된 trim 표현 후보에서는 길이 0.407968 mm 원호의 4,788구간을 32구간으로 줄였다. 나머지 1,088면과 원 CAD 꼭짓점을 유지했고 새 절점의 곡선 평가 오차는 0이다. 최대 chord는 0.0127468 mm, 중간점의 chord 표본 오차는 0.000101577 mm다. 시간 제한에 걸리던 두 면의 native 생성은 0.0574초, 저장·재열기까지 13.53초에 끝났다. 이어 전체 1,729면의 생성과 저장을 마쳤다. 이는 원 STEP의 정확한 전체 체적 합격 판정이 아니다.

## 길이 비율이 크게 다른 CAD 면

CAD의 UV 좌표 간격은 실제 길이와 다를 수 있다. 매우 길고 좁은 면에서 UV만으로 만든 큰 삼각형은 실제 3D에서 극단적으로 가늘어질 수 있다. `physical_surface_chart.py`는 한 면의 원 pcurve로 경계를 얻고, 국소 surface Jacobian의 길이 비율에 맞춰 평면 좌표로 변환한다. 이 임시 평면에서 원 경계 구간을 그대로 사용해 삼각화한 뒤 새 내부점을 원 CAD 면으로 돌려놓는다.

```bash
PYTHONPATH=src python scripts/research/physical_surface_chart.py \
  source.step partial.msh producer.json chart-candidate \
  --faces 164 575 --seconds 120
```

출력의 `surface.msh`와 `producer-binding.json`을 다음 면별 재개 입력으로 사용한다. record에는 이전 이력과 이번 대상 면의 실제 설정이 남는다.

단일하고 모호하지 않은 UV loop만 지원한다. 주기 점프, 여러 loop, 자기교차, 원 곡선의 분할 자체를 바꿔야 하는 경우에는 이 방법을 적용하지 않는다. 같은 원 CAD 꼭짓점에서 두 기존 pcurve의 UV가 조금 다르면 실제 원 꼭짓점의 tolerance 안인지 확인하고 원 XYZ에 더 가까운 기존 UV를 고른다. 꼭짓점 좌표나 원 CAD tolerance를 바꾸지 않는다.

임시 평면의 길이 비율이 전체 곡면의 길이를 정확하게 표현하는 것은 아니다. 따라서 최종 3D 삼각형의 실제 모서리 길이, 원 CAD 법선, trim 포함 여부, 원 solid에서의 면 방향을 검사한다. 원 curve XYZ·분할·parameter와 비대상 면의 유향 연결·UV를 유지하고, 저장 파일을 실제 새 CAD 모델에 다시 불러와 확인한다. 이 파일에는 facet 품질 미달 수가 명시되며 전체 체적 또는 혼합 메시의 합격을 뜻하지 않는다.

Dust에서는 같은 원 경계 2,182절점을 유지한 면164의 미달 facet이 457개에서 0개로 줄었다. 새 표면은 4,366 Tri, 최소 고정 facet SICN 상계는 0.883435였다. 80–230초 동안 끝나지 않던 면575도 원 경계 2,002절점을 유지한 3,868 Tri/미달0개로 생성됐다. 두 면을 고친 뒤 다른 면을 이어 만들어 전체 890면을 저장했다. 다른 면의 품질 수리와 전체 체적 생성은 별도 작업이다.

## 시간 제한과 재개

두 도구는 SDK를 읽기 전에 자체 시간 제한과 최대 3 GiB 주소 공간 제한을 설정한다. 더 짧은 상위 기한이나 더 작은 메모리 제한을 늘리지 않는다. 대상 면·원호만 바꾼 새 후보를 만들며, 실패한 실행은 입력 저장본을 수정하지 않는다.

이어지는 일반 면 생성은 [작은 면 묶음으로 재개](staged-gmsh-surfaces.md)를 따른다. 원호 조정, 특정 면의 별도 삼각화, 나머지 면의 native 설정을 각각 기록한다. 이미 일부 면을 만든 뒤 생성 알고리즘 설정을 일괄 변경해 동일한 프로필인 것처럼 처리하지 않는다. 소비자는 회전하는 내부 슬롯 대신 `export`한 고정 snapshot을 사용한다.

표면 생성의 완료, 닫힌 유향 외피, 원 CAD 근사 오차, 양질의 전체 체적 요소, 실제 혼합 요소 저장·재열기는 서로 다른 단계다. [현재 형상별 결과](../mesher-evidence/2026-12-07/cad-boundary-continuation.md)와 [최신 인계](../../HANDOFF.md)를 함께 따른다.

두 새 CLI와 기존 재개·worker 보호의 실제 native 회귀142개가 통과했다. 이후 원호 입력 hash 재확인 보강은 해당21개를 다시 실행했다. 중복 집계하지 않으며 [환경과 원값](../mesher-evidence/2026-12-07/local-cad-surface-regressions.json)을 따른다.
