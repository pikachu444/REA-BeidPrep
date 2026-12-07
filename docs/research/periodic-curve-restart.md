# 곡선 보강 뒤 멈춘 주기 곡면 생성 재개

`gmsh_curve_order.py`는 원 CAD 곡선에 절점을 추가한 뒤 주기 곡면이 생성되지 않는 특정 원인을 고친다. 원 절점 좌표나 연결을 바꾸지 않고 곡선 내부의 등록 순서만 바로잡는다. 현재 POSIX 연구 CLI이며 전체 체적·혼합 메시나 GUI 기본 경로의 합격을 뜻하지 않는다.

## 재현한 원인

Gmsh 4.15.2의 `buildConsecutiveListOfVertices`는 `GEdge::mesh_vertices`의 저장 순서로 곡면 경계를 구성한다. 새 곡선 절점을 기존 절점 뒤에 덧붙이면 원 Line2 연결이 올바르더라도 UV 경계가 앞뒤로 돌아가는 순서가 된다. 절점·요소 조회 캐시를 다시 만드는 것만으로는 이 순서가 바뀌지 않는다.

실제 반원통의 +Z/−Z 축 방향에서 같은 CAD, 절점 ID·XYZ·parameter·유향 Line2를 사용해 비교했다. 뒤에 추가한 경우와 조회 캐시를 재구성한 경우는 주기 면 생성에 실패했고, 고유 parameter가 증가하는 순서로 재등록한 경우는 성공했다. 반대 방향 Line2는 그대로 유지했다. 이 결과는 해당 실패의 원인이며, 같은 최종 오류 메시지가 나는 모든 경우의 원인으로 일반화하지 않는다.

근거는 [공식 4.15.2 소스](https://gmsh.info/src/gmsh-4.15.2-source.tgz)의 `src/mesh/meshGFace.cpp`, `src/mesh/meshGEdge.cpp` 및 [공식 mesh API](https://gmsh.info/doc/texinfo/gmsh.html)다. 소스 압축본·직접 확인한 파일의 SHA와 실제 회귀 원값은 [검증 기록](../mesher-evidence/2026-12-07/periodic-curve-regressions.json)에 있다.

## 실행과 보존 조건

```bash
PYTHONPATH=src python scripts/research/gmsh_curve_order.py \
  source.step partial.msh producer.json ordered-candidate \
  --faces 383 384 387 --seconds 120
```

선택한 면은 아직 메시가 없어야 한다. 순서를 고칠 곡선에 연결된 모든 면도 비어 있어야 한다. 기존 면 아래의 곡선을 지우거나 체적 요소가 있는 입력을 수정하지 않는다. 전체 사전 검사 후 원 곡선의 절점 ID·XYZ·parameter와 Line2 ID·유향 연결을 저장하고, 원 parameter 순서로 곡선 내부점만 등록한다. 원 CAD 꼭짓점은 원 0D entity에 그대로 둔다. 유한하지 않은 값, 중복 parameter, 원 parameter 범위 밖의 값, 순서와 기존 Line2 사슬이 충돌하는 입력은 거절한다.

곡선 등록 중 예외가 나면 원 저장 순서를 복구한다. 후속 native가 요소 ID를 다시 부여하면 원 owner와 유향 연결을 먼저 완전히 대조한 뒤 ID를 되돌린다. 새 ID와 충돌하지 않는지도 검사한다. 원 0D/1D와 비대상 Tri·UV를 전량 대조하고, 저장 MSH를 새 CAD 모델에 실제로 다시 불러온 뒤 원자 저장한다. 단위 검사는 저장본을 별도 새 프로세스가 이어서 읽어 나머지 면을 완성하는 단계까지 실행한다.

출력은 `surface.msh`, `producer-binding.json`, `report.json`이다. 원 입력을 덮어쓰지 않으며 원 source/mesh/producer SHA, 이전 이력, 실제 옵션과 크기장을 기록한다. `--curve-plan`을 지정하면 동일 source와 partial MSH에 연결된 곡선 국소 크기장을 적용한다. 지정하지 않으면 producer의 전역 표면 설정을 사용한다. MSH만으로 과거의 모든 배경 크기장이 복원된다고 가정하지 않는다.

SDK를 읽기 전에 최대 3 GiB 주소 공간과 자체 실행 기한을 설정한다. 더 엄격한 상위 제한은 유지한다. 선택 면의 원 CAD 법선과 경계 완성 여부를 검사하지만 전체 비인접 표면 교차나 양질의 내부 Tet 존재를 증명하지는 않는다.

## 실제 모델과 남은 범위

일반 CLI를 Dust의 실제 실패 partial에 적용해 5곡선의 등록 순서만 고친 뒤 9면을 15.01초에 생성·재열기했다. 전체 837,934 Tri의 기존 원곡선·비대상 면·parameter·ID는 보존했다. 실제 큰 입력 실행본은 최종 standalone helper의 체적 입력 거절 guard 2줄을 추가하기 전 버전이며, CLI는 그때도 기존 입력 검사를 통해 체적을 거절했다. 실행 SHA와 최종 검사 SHA는 기록에서 구분한다. 이 단계에 남아 있던 다른 면의 미달14개는 별도 크기장·연결 수리로 줄이고 있으며, 이 도구의 전체 품질 합격으로 세지 않는다.

Mount에서도 같은 등록 순서 수정으로 이전에 실패한 주기 면과 그 이웃을 생성했다. 원 구간을 2분할한 후보의 전체1,578,142 Tri는 열린 edge0·winding 불일치0, 미달 facet55개였다. 추가 원 CAD 대조에서 면25와37에 법선 반대 Tri가 각각1개 남아 있으므로 채택 완료가 아니다. 이 입력은 원 STEP와 구분한 trim 표현 후보다. 소스가 유지됐다는 이유로 모든 삼각형의 곡면 근사까지 같다고 표시하지 않는다.

새 helper와 기존 표면 생성·원호·물리 길이 chart·worker 재개를 합친 **155개 검사**가 13.83초에 모두 통과했고 skip은0이다. 설치된 외부 anyio pytest plugin의 deprecated `CallSpec2` 경고1개가 있었다. 원값·소스 SHA·실제 모델 검증은 [회귀 기록](../mesher-evidence/2026-12-07/periodic-curve-regressions.json)을 따른다.
