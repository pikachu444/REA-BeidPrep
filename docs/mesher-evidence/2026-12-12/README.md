# 범용 Mesher · 2026-12-12

## 원 CAD 기반 Tet 수리

[HexMe 입력 목록과 SHA-256](../../research/adaptive-hex/hexme-uniform-catalog.json)의 공개 원본으로 실행했다. [단계별 측정값](cad.json)에 입력·출력 지문, 명령, 실행 시간, 최대 RSS, 재열기, 미달 수와 기각 이유를 담았다. Linux ARM64, Gmsh 4.15.2, 단일 스레드, 프로세스당 3 GiB, 전체 기한 240초다. 시간은 각 명령의 경과 시간이며 기존 MSH를 읽는 행은 최초 생성 시간을 제외한다.

|입력과 조건|초기 Tet|초기 미달 → 공동 이동 후 → 연결 변경 후|초|결과|
|---|---:|---|---:|---|
|S9 국소 1 mm|15,113|21 → 16 → 16|5.35|고정 외피로 해결 불가능한 삼각형 12개|
|S9 국소 4 mm|13,135|10 → 9 → 9|8.43|같은 제약 8개|
|M7 기본|45,594|0, 수리 생략|30.69|455,940개 혼합 요소 저장·독립 검사 통과|
|S25 기본|7,681|2 → 0, 연결 유지|6.74|76,810개 혼합 요소 저장·독립 검사 통과|
|Turbo1 기본 MSH|75,654|48 → 36 → 33|102.79|미달|
|DLR F6 기본 MSH|25,547|171 → 144 → 143|27.35|미달|
|9858 screw 기본 MSH|—|CAD 법선과 반대인 삼각형|0.95|초기 검사에서 거절|

기본 MSH는 기존 `cad_seed`로 생성한 후 매개변수를 포함한 binary MSH 4.1을 저장하고 `bind_gmsh_seed`로 CAD에 결합했다. 다른 Netgen 경로의 성공 기록과 별도로 관리한다. S9는 9차 보관본 v8을 확보하지 못해 새로 만들었다. v8의 101개에서 9개로 줄어든 것으로 해석할 수 없다. 최대 크기 25.17657130801904 mm를 유지했다. 1 mm 조건의 초기 5·5·5·5·1개 성분에 내부점만 이동하거나 연결 연산 셋을 각각 단독 적용하면 모두 21개가 남았다. 공동 이동으로 18개 절점 중 외피 16개가 움직였고, 재개 후에도 16개 Tet가 미달했다. 4 mm의 최저 SJ는 약 1.52e-8이다. 미달 개수만으로 후보의 우열을 정할 수 없다. 고정 삼각형의 달성 가능 SICN 상한이 0.08 미만인 곳은 외피를 다시 나눠야 한다.

S25는 CAD 꼭짓점 58개를 유지하고 내부 2개와 경계 2개를 이동했다. M7은 선 요소와 절점이 없는 극점 곡선에서 Gmsh가 빈 경계 상자를 반환했다. 동일 꼭짓점에 양끝이 연결되고 원 CAD에서 곡선 전체가 그 점의 허용 범위에 들어가는 경우만 원래 곡선 경계를 복원한다. 저장·검사 양쪽에서 재확인한다. 혼합 결과의 CAD 체적 상대 오차는 S25 0.01847%, M7 0.63226%이고 Hex 체적률은 각각 약 22.22%다. 전체 솔버 시험, 63종 자동 성공률, 실무 CAD 10종 통계는 갱신하지 않았다.

## 실행과 복구

단일 솔리드 STEP/BREP, mm 기준이다. 저장소 루트에서 설치된 패키지 또는 `PYTHONPATH=src`를 사용한다. 각 출력은 새 디렉터리다.

```sh
python -m caelab_prep.adapters.joint_tet_worker source.step default-run --mixed
python -m caelab_prep.adapters.joint_tet_worker source.step local-run --local-size-mm 1
python -m caelab_prep.adapters.joint_tet_worker source.step retry --seed local-run/joint_proposal.msh --mixed
```

마지막 예시는 공동 이동이 채택된 경우다. 중단 후에는 마지막으로 기록한 `report.json`의 `checkpoint.path`와 SHA-256을 확인해 해당 MSH에서 재개한다. 중단 전 진행 중이던 최적화 반복은 다시 실행한다. `--seconds`는 초기 생성·검사를 포함해 다음 수리를 시도하는 예산(기본 120초)이다. `--joint-only`는 연결 변경을 생략한다. `--local-size-mm`은 최대 크기 h(기본 대각선/20)의 1/4보다 짧은 모서리 양끝에서 max(2 × 길이, 지정값) + 0.37 × 거리의 최솟값을 크기장으로 쓴다. 128개 점을 초과하면 실패한다. 실제 요소 길이의 하한을 보장하지 않는다.

[Klingner와 Shewchuk의 국소 최적화·연결 변경 연구](https://people.eecs.berkeley.edu/~jrs/papers/aggress.pdf)와 [Gmsh API](https://gmsh.info/doc/texinfo/gmsh.html)를 참고했다. 절점 공유 성분과 주변 Tet를 함께 고려하고 곡선 매개변수, 면 UV, 내부 좌표를 함께 최적화한다. 원 CAD 꼭짓점을 고정하고 외피 선형 근사는 바뀔 수 있다. 네 코너 SJ ≥ 0.025와 자체 계산·Gmsh SICN 모두 ≥ 0.08, CAD 체적 오차 ≤ 3%를 유지한다. 새 미달 Tet가 생기면 변경을 폐기한다. 파일 재열기에서 좌표·매개변수·유향 접속·품질 지표가 달라지면 저장을 거절한다.

종료값 2와 `partial`은 미달, 0과 `seed_quality_passed`는 Tet 단계 통과다. Tet 보고서의 `accepted`는 항상 false다. `--mixed`를 지정한 경우만 제품 분할·저장과 별도 프로세스의 독립 재열기를 실행한다. `mixed_stage=verified`와 `independent/result.json`의 실제 승인 여부를 확인한다. 저장 완료 후 검사 중 중단은 [기존 검사 재개 절차](../../pyramid-free-audit-resume.md)를 따른다.
