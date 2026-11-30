# Netgen/OCC 실제 실행 검증

Netgen의 고정 upstream 소스에 BeidPrep가 공개한 8개 패치를 적용해 **실제 컴파일·설치·STEP 메싱까지 성공**했다. 이 폴더는 그 실행 기록과 재현 스크립트다. 앱 adapter와 GUI 연결은 이번 범위에 없다.

## 확인한 결과

세 실행은 `inputs/`의 바이트까지 동일한 STEP 두 개를 읽었다. `maxh=2.0`, 선형 Tri3/Tet4만 검사했다.

| 실행 | 판 nodes / Tri3 | box nodes / Tet4 | box 외부 faces | box 최소 양의 체적 |
|---|---:|---:|---:|---:|
| PyPI Netgen 6.2.2608 baseline | 351 / 616 | 261 / 824 | 414 | 0.5985377833 |
| source + 8 patches, facethreads=1 | 350 / 614 | 242 / 714 | 410 | 0.5587889031 |
| source + 8 patches, facethreads=2 | 350 / 614 | 242 / 714 | 410 | 0.5587889031 |

- 판: 40×30, 중앙 구멍 반지름 5. Tri3 면적 양수, 평면성, manifold edge, 닫힌 경계 loop 2개, Euler characteristic 0, 구멍 내부 node 없음 검사를 통과했다.
- 판의 mesh 면적은 1123.4633135, 정확한 원호 CAD 면적은 1121.4601837이다. 직선 triangle 경계로 원호를 근사한 오차는 약 0.179%이며 설정한 0.5% 이하다.
- Box: 20×10×5. 모든 Tet4 체적 양수, 전체 체적 1000, manifold face, volume의 외곽 face와 surface mesh의 정확한 일치 검사를 통과했다.
- Netgen native Tet4 순서는 `det([b-a,c-a,d-a])/6` 정의로 모두 음수였다. 중립 JSON/VTK 내보내기에서 정점 순서를 `[0,2,1,3]`으로 일괄 변환했다. native 부호와 변환 후 부호를 모두 기록하며 절댓값으로 뒤집힌 요소를 숨기지 않았다.
- patched `facethreads=1`과 `2`의 mesh JSON은 두 입력 모두 byte-identical이다.
- baseline과 patched mesh는 서로 다르다. 패치의 동등성이나 동일 mesh를 주장하지 않는다. wheel과 local build의 빌드 설정도 달라서 차이를 패치 하나의 효과로 분리할 수 없다.

`comparison.json`에는 입력 SHA256, 출력 SHA256, 품질 수치, 모든 check, 비교 한계가 있다. `build-manifest.json`에는 실제 빌드 환경과 소스 diff hash가 있다.

## 재실행

Linux, Python 3.12, git, C/C++ compiler, zlib 개발 파일이 필요하다. Python 패키지와 CMake/Ninja, 외부 소스와 설치 결과는 새 출력 폴더 안에 둔다. 경로는 현재 컴퓨터에 고정하지 않았다.

```bash
PYTHON_BIN=python3.12 bash reproduce.sh /tmp/netgen-replay
```

출력 폴더는 아직 존재하지 않아야 한다. 스크립트는 고정 commit을 fetch하고 8개 patch 각각의 SHA256/Git blob SHA1을 검증한다. 이후 baseline 실행, patch 적용, CMake build/install, patched thread 1/2 실행과 비교를 수행한다. `comparison.json`의 `comparison_checks_passed`가 true여야 정상 종료한다.

**Wrapper 자체의 검증 범위:** 새 경로에서 dependency 설치, 고정 소스 fetch/hash 확인, baseline STEP 메싱, CMake configure까지 실제 재실행했다. 새 경로의 중복 컴파일은 기존 성공 결과가 확보되어 중단했다. 따라서 이 wrapper 전체가 처음부터 끝까지 완료됐다고 주장하지 않는다. 위 표의 patched 결과는 앞서 별도 prefix에 실제 빌드·설치한 라이브러리의 실행 결과다. 자세한 상태는 `wrapper-verification.json`에 기록했다.

첫 실증 빌드에서는 외부 CMake의 병렬 제한이 내부 superbuild에 전파되지 않아 compiler process 하나가 메모리 제한으로 종료됐다. `CMAKE_BUILD_PARALLEL_LEVEL=2`를 설정한 재시도에서 완료했다. 재현 스크립트에는 이 제한을 넣었다.

## 고정한 소스와 한계

- Netgen: `96e5682f6ea43ba77ba3bb2ae4bb4bd1791f506e` (`v6.2.2608`).
- 공개 패치: `https://github.com/BeiderSim/beidprep-netgen-patches`, commit `eedfacf1d8981c9c757e88e3d114807c34d997bc`.
- 시험한 OpenCASCADE는 `7.8.1`이다. 공개 patch README의 BeidPrep 빌드 환경은 `7.7.2`여서 원본과 동일한 dependency stack이 아니다.
- `facetimeout=10` 인자는 정상 수용됐다. 실제 timeout 유발/정리 동작, PyOCC wrapper 변환, 복잡한 CAD 입력은 시험하지 않았다.
- 시간은 단일 실행 진단값이다. 성능 우열을 입증한 benchmark가 아니다.
- 모든 패치가 컴파일된 것은 확인했다. 각 패치의 모든 동작을 검증하거나 BeidPrep 본체와 같다고 입증한 것은 아니다.
- Netgen/공개 패치의 외부 소스는 LGPL-2.1이다. 본 앱에 가져온 독자 구현 소스로 취급하지 않는다.

## 보관할 파일

재현 코드: `fetch_sources.py`, `run_baseline.py`, `compare_results.py`, `reproduce.sh`, `requirements.txt`, `source-lock.json`, `inputs/*.step`.

실행 증거: `build-manifest.json`, `patch-apply-result.json`, `fetch-verification.json`, `wrapper-verification.json`, `comparison.json`, `baseline-step/results.json`, `patched-step-1/results.json`, `patched-step-2/results.json`. 해당 결과 폴더에는 실제 `.mesh.json`, `.vtk`, `.vol`도 있다.

`.venv/`, `netgen-src/`, `fetched-sources/`, `build/`, `patched-install/`, `portable-replay/`는 내려받은 의존성 또는 다시 만들 수 있는 빌드 산출물이므로 제품 Git 저장소에 넣지 않는다.
