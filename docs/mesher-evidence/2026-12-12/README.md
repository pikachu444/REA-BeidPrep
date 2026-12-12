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

## 순수 Hex8 · 같은 Tet 입력에서 원저자 실행과 비교

[MarchingHex 기술 보고서](https://inria.hal.science/hal-04913435v1)와 [고정한 원저자 구현](https://github.com/fprotais/marchinghex/tree/3cb2f3f82bfc15510bf6441604fe9e08c96c978d)을 대조했다. 원저자 C++ 코드로 격자와 Hex를 생성한 뒤 동일한 Medit Tet 입력에서 저장소의 THex를 실행했다. 격자에서 경계를 근사하는 방법과 기존 선형 외피를 분할하는 방법은 요소 수, 경계 자유도, 계산 범위가 다르다. 외부 코드는 설치·배포 대상에 포함하지 않았다.

|입력|원저자 Hex 수 / 최저 corner SJ|THex 수|SJ 0.1 미달 수, 기본 → 기존 적응형 → 공동 수리|수리 후 최저 corner·Gauss SJ|원저자 격자 제외 시간 / 최대 RSS|
|---|---:|---:|---:|---:|---:|
|[CAD0](CAD0.json) · [단면](CAD0.png)|6,808 / 0.165854|3,448|0 → 0 → 0|0.121059|3.53초 / 34,528 KiB|
|[CAD1](CAD1.json) · [단면](CAD1.png)|39,808 / 0.162825|165,048|1,209 → 26 → 0|0.100098|87.25초 / 225,016 KiB|
|[CAD2](CAD2.json) · [단면](CAD2.png)|24,144 / 0.159440|91,384|2 → 0 → 0|0.106786|43.27초 / 141,656 KiB|

원저자 출력 세 건의 corner SJ 미달은 0개다. 원저자 프로그램의 표본 Hausdorff 거리/대각선 비율은 순서대로 3.5172%, 1.158%, 1.71143%였다. 원 Tet 합산 체적과의 차이는 각각 0.30675%, 0.01350%, 0.29617%다. 양의 Bernstein 하한으로 인증하지 못한 Hex는 각각 0개, 3개, 7개다. 하한만으로 반전 여부를 단정할 수 없다. 공동 수리 후 THex는 세 입력 모두 미인증 0개, Tet 대비 체적 상대 오차 4e-16 이하였다. 이 비교는 기하 검사에 한정한다.

CAD1에서 개별 Hex의 공유 절점만 다루면 미달이 12개 남았다. 부모 Tet별 네 자식의 공유 절점과 해당 절점을 쓰는 모든 이웃을 함께 모아 9개 구역에서 기준을 충족했다. 추가 최적화만 0.415초가 걸렸다. 후보당 512개 Hex와 부모 64개, 추가 탐색 10초를 한도로 둔다. 큰 구역은 일부만 잘라서 적용하지 않는다. 두 고정 단위 모서리의 외적 크기와 세 고정 모서리의 스칼라 삼중곱으로 SJ 상한을 계산해 불가능한 구역을 거른다. 이동은 CAD 태그가 없는 내부 모서리·면 절점에 한정한다. 각 구역의 모든 요소가 요청한 하한, 양의 Bernstein 하한, 상대 체적 오차 1e-10 이내를 충족해야 채택한다.

제품의 적응형 Tet4 → Hex8 변환에 연결했다. SciPy가 없으면 기존 NumPy 단계까지 실행한다. 재열기와 기존 저장 형식은 유지한다. 새 GUI 조작이나 대형 솔버 실증은 이 측정에 포함되지 않는다.

![CAD1 동일 평면의 원저자·기본·수리 후 결과](CAD1.png)

위는 전체 단면, 아래는 기본 THex 최저 SJ 요소 중심 주변 확대다. 선형 Hex 모서리와 평면의 교점을 연결한 그림이므로 휜 면의 절단 곡선은 직선으로 근사한다. 색은 교차 요소의 최소 corner SJ, 제목의 미달 개수는 전체 메시 기준이다.

원저자 저장소에서 하위 모듈까지 받은 뒤 Release로 빌드하고 예제마다 새 디렉터리에서 다음과 같이 실행했다. MH는 외부 원저자 checkout, REPO는 이 저장소의 절대 경로다. CAD0은 scale 2, CAD1과 CAD2는 1을 사용했다.

```sh
cmake -S "$MH" -B "$MH/build" -DCMAKE_BUILD_TYPE=Release
cmake --build "$MH/build" --target gridgenerator marchinghex_hexmeshing -j1
"$MH/build/gridgenerator" "$MH/meshes/CAD1.mesh" grid.mesh 1
"$MH/build/marchinghex_hexmeshing" grid.mesh "$MH/meshes/CAD1.mesh" hex.mesh
PYTHONPATH="$REPO/src" python "$REPO/scripts/research/compare_hex_outputs.py" hex.mesh CAD1.json --domain "$MH/meshes/CAD1.mesh" --section CAD1.png
```

## HexDom 품질 단계의 재현 차이

[CMU HexDom의 원저자 예제](https://github.com/CMU-CBML/HexDom/tree/9f76c4d7ba74c7d4ef714396166a972b61d3dc1d/6-QUALITY/example)를 검사했다. [rockerarm](rockerarm.json)의 제공된 개선본은 3,840 Hex에 최저 corner SJ 0.301346이다. Linux ARM64에서 원저자 6-QUALITY를 빌드하고 제공된 code.txt의 세 명령을 순서대로 실행했다. 입력 디렉터리에 sharp.txt와 같은 파일로 연결되는 역슬래시 접두 파일명을 두어 Windows식 경로를 맞췄다. 재실행은 3회 모두 종료값 0이었지만 같은 연결의 최종 VTK에서 최저 SJ −0.036560, 미달 33개, 비양수 2개를 확인해 기각했다. 원저자 로그도 비양수 2개를 보고했다. 제공본 대비 절점별 최대 변위는 모델 단위 0.026435였다. 불일치의 원인은 확인하지 못했다. [mountwithhole](mountwithhole.json)은 제공 개선본만 측정해 3,712 Hex, 최저 SJ 0.344292였다. 전체 polycube 생성은 실행하지 않았다.

```sh
g++ -O2 -std=c++17 -include filesystem -I/usr/include/eigen3 -fopenmp src/cpp/*.cpp -o quality
# 다음 명령들은 rockerarm 예제 디렉터리에서 실행한다.
ln -s sharp.txt '\sharp.txt'
../../quality -I rockerarm.vtk --method 0 --number 1 --sharp 2
../../quality -I rockerarm_lap.vtk --method 2 --parameter 0.1 --number 150 --sharp 2
../../quality -I rockerarm_lap_smooth.vtk --method 2 --parameter 0.1 --number 23 --sharp 2
PYTHONPATH="$REPO/src" python "$REPO/scripts/research/compare_hex_outputs.py" rockerarm_improve.vtk replay.json --replay rockerarm_lap_smooth_smooth.vtk
```

## 공식 HexMe uniform 입력 8종의 제품 경로 재검산

[공식 VTK와 CAD 지문, 전체 측정값](hexme.json)은 [12월 2일 동일 입력 기록](../2026-12-02/independent-hexme/thex-catalog-benchmark.json)과 구분한다. 과거 미달 6종과 통과 2종을 골랐다. 각 입력을 SHA-256으로 확인하고 `scripts/reconstruction/benchmark_hexme_thex_catalog.py`의 `--independent`로 기본·적응형을 저장하고 다시 열었다. 별도 VTK 9.7.2 계산으로 전체 요소의 8개 코너·8개 Gauss 지점, 외피, 태그와 체적을 검사했다. 양쪽 변환의 연결, 부품, CAD 사각형·좌표·태그 지문이 일치했다.

|입력|Hex 수|기본 미달|이전 적응형 미달|현재 미달|그중 CAD 고정 절점만으로 상한 미달 확인|
|---|---:|---:|---:|---:|---:|
|M9|152,636|25|1|1|1|
|S5|248,920|199|142|142|40|
|S22|349,756|30|24|24|12|
|S24|175,492|116|99|99|51|
|N03|39,120|24|6|6|4|
|N06|1,600|0|0|0|0|
|N13|6,104|20|7|4|4|
|S06|3,600|5|0|0|0|

검산 완료 8건 중 품질 합격 2건이다. 고정 모서리가 한계인 경우 현재 선형 CAD 사각형과 연결을 모두 유지한 내부 절점 수리로는 해결할 수 없다. CAD를 재분할하는 별도 생성 과제와 구분한다. 이전 성공 2종을 유지했고 전체 63종 성공 수를 변경하지 않았다. Linux ARM64에서 네이티브 라이브러리 빌드 후 Qt offscreen, 변환·재열기·RAD 내보내기·선형 탄성 패치 등 관련 52개 검사를 통과했다.

## 기존 Gmsh 자동 생성과 실제 S25 솔버 검증

기존 `pyramid_free_worker`에서 새로 생성한 Gmsh Tet가 기존 사전 품질 검사에서 탈락할 때 공동 최적화와 국소 연결 수리를 자동으로 시도한다. 성공한 입력, 사용자가 지정한 MSH/NPZ, 명시적 공차, 불량 입력 감사와 기존 Netgen 경로는 유지했다. 원 CAD에서만 이동하고 변경된 선형 외피에 대한 검사를 수행한다. 원본 CAD, 최초 Tet와 마지막 채택본은 생성 폴더에 남기며 `report.json`의 `joint_repair`와 `seed_checkpoint`에서 진행 상태와 마지막 파일을 찾을 수 있다.

[측정값과 지문](production.json) · [실제 Qt 화면](s25.png)

```sh
export PYTHONPATH=src OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
export REA_MESH_MEMORY_LIMIT_MIB=3072
timeout 240 python -m caelab_prep.adapters.pyramid_free_worker source.step paired-auto
timeout 240 python -m caelab_prep.adapters.pyramid_free_archive paired-auto paired-auto-audit --audit-only
xvfb-run -a -s '-screen 0 1600x1000x24' python scripts/reconstruction/render_pyramid_free_workflow.py paired-auto visible
python scripts/reconstruction/probe_calculix_mixed.py paired-auto /usr/bin/ccx ccx
```

S25는 최초 최저 SJ 0.022428에서 수리 후 0.028866으로 개선됐다. 자동 저장 5.97초와 독립 재열기 3.17초, 별도 `--storage-mode stream` 6.66초와 재열기 3.15초로 두 경우 모두 전체 76,810개를 승인했다. Linux ARM64의 Xvfb에서 Qt 6.12.1과 VTK 9.7.2로 자동 저장본을 열어 표시했다. 처음에는 QWidget 캡처가 별도 OpenGL 표면을 담지 못해 실제 창 캡처로 수정하고 다시 확인했다. 화면의 5 mm는 새 요청의 입력란 값이며 열린 모델의 생성 설정을 나타내지 않는다. GUI의 신규 생성은 기존 Netgen 경로다.

제품의 CalculiX 내보내기에서 다시 검증한 C3D4·C3D8·C3D6 전체를 사용했다. CalculiX 2.21에 선형 탄성 E=210000, ν=0.3을 적용하고 경계에 균일 인장 및 전단에 해당하는 변위를 주었다. 42,350개 절점 중 27,270개는 자유 내부 절점이다. 두 경우 각각 전 절점 변위와 176,663개 적분점 응력을 확인했다. 최대 변위 오차는 두 경우 모두 5e-9 mm 이하, 최대 상대 응력 오차는 인장 2.79e-13, 전단 2.39e-7 이하였다. 사용한 기존 허용값은 2e-8 mm와 2e-4다. 전체 검사 명령은 32.17초, 최대 RSS 487,056 KiB였다. 이 시험은 선형 균일 변형 패치 범위다.

Turbo1의 병목은 CAD 매개변수 유효성 확인과 삼각형 법선 평가를 위한 투영이었다. 한 번 불러온 CAD 안에서만 동일 엔티티의 매개변수 및 방향을 포함한 삼각형 좌표의 지문이 같을 때 해당 평가를 재사용한다. 매번 CAD를 다시 열 때 기록을 비우며 저장본은 전수 검사한다. 같은 원 CAD·입력 MSH로 최종 MSH SHA-256과 전체 감사 지표가 일치했다. 경과 시간 102.79→83.50초, 사용자 CPU 시간 97.76→70.20초, 최대 RSS 355,052→356,108 KiB였다. 다른 검사와 병행한 단회 비교이며 여전히 미달 33개다.

## Brush·Mount·Dust 원 STEP의 1D 재생성과 국소 분할

[원본 목록](../../complex-meshing-inputs.json)의 고정 SHA-256 세 건을 검사했다. 9차 중간 결과를 확보하지 못해 원 STEP에서 새로 실행했다. 변경 CAD 기반의 과거 수치와 직접 합산하지 않는다. [곡선 생성·재개 명령](../../research/staged-gmsh-surfaces.md)과 [단계별 지문·법선 및 고정 삼각형의 SICN 상한](curves.json)을 함께 기록한다. 기본 1D 입력은 최대 크기 4/3/3 mm, 최소 크기 0, 곡률 옵션 12, 알고리즘 6이다. 세 모델 모두 새 CLI로 재생성한 MSH 지문이 최초 1D와 일치했다.

|원 CAD|비교한 최소 크기|공유 면|최대 표본 현 오차 mm|추가 절점|같은 면의 삼각형 수 변화|고정 외피 상한 미달 변화|
|---|---:|---|---:|---:|---:|---:|
|Brush|0|1437, 1635|0.223833 → 0.014065|9|69 → 127|1 → 0|
|Mount|0.3 mm|792, 837|0.122643 → 0.016654|5|660 → 822|0 → 0|
|Dust|0.3 mm|42, 887|0.085185 → 0.005353|9|206,866 → 207,948|0 → 0|

각 행에서 동일한 원 CAD와 1D 파일로 분할 없이 `--faces`를 적용한 대조군과 `--refine-chord-mm .02`를 비교했다. 면 번호는 결과를 대조할 때만 사용했다. 0.02 mm는 해당 곡선의 세 구간 표본에 대한 분할 목표이며 CAD를 이동시키는 공차와 무관하다. 재분할이 요소 수와 계산 시간을 늘릴 수 있고 Mount·Dust의 대조군도 이미 고정 삼각형 상한 검사를 통과했다.

- Brush는 1,873면 원본에서 세 번 연속 재개해 6면 319개 삼각형을 저장했다. 3회차에 상한 미달 1개가 있어 전체 외피 합격으로 취급하지 않는다.
- Mount의 STEP을 읽을 때 OCCT가 미해결 참조 한 건을 보고했다. 읽힌 1개 솔리드와 1,729면에서 시험했다. 최소 크기 0의 별도 실행도 두 면 3,817개를 재열기했다. STEP 참조의 의미와 전체 형상 건전성은 미확인이다.
- Dust의 최소 크기 0 실행은 120초에 SIGALRM으로 종료돼 결과를 게시하지 않았다. 초기 1D를 보존하고 새 폴더에서 `--min-mm .3`을 지정해 두 면을 28.36초에 생성·저장·재열기했다.

이 결과는 미완성 면에서의 곡선 재분할과 저장 검증 범위다. 이미 삼각형이 있는 면의 교체, 전체 외피의 교차·폐합, Tet 및 혼합 요소 검사는 남아 있다. 면을 제거하거나 기각 결과를 통과로 집계하지 않았다.

## S9 동일 외피에서 세 가지 체적 생성 비교

[면별 검사와 Tet 저장·수리 측정값](s9-surface.json)은 위의 Gmsh 국소 크기장 실행과 별도다. 원본 STEP에서 새 1D를 생성하고 표본 현 오차가 가장 큰 곡선에 절점 90개를 추가해 1.499264 → 0.005890 mm로 줄였다. 두 공유 면을 먼저 저장하고 나머지를 나누어 재개했다. 27면의 삼각형 2,964개에서 원 CAD 법선을 확인했다. 18·19·20·25번 면에 각각 2개씩 고정 외피 SICN 상한 미달이 남았다.

최초 체적 생성 시도는 경계 삼각형이 2,954개로 바뀌어 기각했다. 새 `fill_gmsh_surface.py`는 솔리드만 표시하고 보이는 영역에 대해서만 체적을 생성한다. Gmsh가 바꾼 요소 번호는 소속과 유향 접속을 대조한 뒤 복원한다. 입력의 모든 0D·1D·2D 절점 번호, 좌표, 매개변수, 요소 번호·연결·소속이 체적 생성 후와 저장본 재열기에서 모두 일치해야 한다.

|방법|초기 Tet|초기 미달|공동 이동 후|3→2 후|모서리 연결 변경 후|2→3 후|생성 / 수리 시간|
|---|---:|---:|---:|---:|---:|---:|---:|
|Delaunay|4,827|11|11|11|11|11|0.91 / 1.28초|
|HXT|4,397|9|9|9|9|9|0.76 / 1.24초|
|Frontal|8,329|13|13|11|10|10|6.21 / 2.16초|

모두 체적 오차 약 0.3935%이며 후속 수리에서 실제 이동한 경계 절점은 0개다. 세 방법 모두 미달이 남아 혼합 분할을 진행하지 않았다. HXT도 최저 SJ 약 9.09e-9다. 이후에는 현 오차가 작은 짧은 모서리 주변에서 길이 차를 줄이는 분할과 국소 면 재삼각화가 필요하다.

```sh
export PYTHONPATH=src
python scripts/research/prepare_curve_checkpoint.py source.step curves --size-mm 25.17657130801904
python scripts/research/gmsh_curve_order.py source.step curves/curves.msh curves/producer.json incident --refine-chord-mm .02
python scripts/research/gmsh_surface_batches.py init source.step incident/surface.msh surface --record incident/producer-binding.json --batch-size 10 --max-batches 5 --seconds 90
python scripts/research/gmsh_surface_batches.py export surface exported
python scripts/research/fill_gmsh_surface.py source.step exported/surface.msh exported/producer-binding.json hxt --algorithm hxt
python -m caelab_prep.adapters.joint_tet_worker source.step repair --seed hxt/seed.msh --mixed
```

체적 단계의 종료값 2는 저장 완료·품질 미달이다. 이때 수리 단계에서 입력할 `seed.msh`가 남는다. 생성 방법은 `delaunay`, `hxt`, `frontal`이다. 원본 형상 정책의 완성된 표면만 받는다. 실제 원통 회귀 시험에서는 부분 표면 거절과 완성 외피의 Tet 변환, 독립 worker 재개 및 전체 혼합 저장 검증까지 통과했다.

## 원본 STEP의 전체 체적 재생성

`PYTHONPATH=src python scripts/research/industrial_tet.py source.step work --size 4` 명령으로 단일 솔리드를 처리한다. 중단 시 같은 입력과 옵션에 `--resume`을 붙인다. 원 STEP, 설정, Gmsh 버전과 MSH 해시를 대조하고 curve, surface, raw 중 마지막으로 기록한 단계에서 이어간다. Gmsh 4.15.2, ARM64에서 2D 알고리즘과 원호 최소 분할을 바꾸고 3D Delaunay로 채웠다. 표의 시간은 재열기까지 포함한다.

|원본|옵션|면|Tri3|Tet4|미달 / 고정 외피로 불가능한 삼각형|체적 오차|초 / 최대 RSS KiB|
|---|---|---:|---:|---:|---:|---:|---:|
|Brush|`--size 4`|1873|47,594|85,791|5,187 / 1,503|0.07672%|29.97 / 289884|
|Dust|`--size 3 --circle-points 14 --algorithm 6 --retries 6`|890|50,880|80,225|9,339 / 2,486|0.02095%|27.41 / 261344|

전체 CAD 둘레, 체적 접속, 경계 방향과 CAD 법선, 절점 매개변수, 저장 후 재열기를 확인한 수리용 입력이다. 종료값 0도 제품 품질 승인을 뜻하지 않는다. 과거 대형 메시의 수정 전후 통계와 구별한다. 원본 SHA-256과 수치 요약은 [실측 파일](original-solids.json)에 기록했다.

### CAD 표면 생성 호환성

Linux ARM64의 Netgen 6.2.2602에서 이전 geominfo와 edgenr 형식의 면 UV와 곡선 소속을 읽는다. facethreads만 인자 해석 단계에서 거절되면 nthreads로 재시도한다. OCCT의 호 길이 분할 API가 없는 경우 기존 수치 적분을 쓰고 적용한 방법을 edge_seed_backends에 남긴다. API가 있는 빌드와 같은 절점 좌표를 보장하지 않는다. 홀과 굽힘 시편으로 면 생성을 확인했다.
