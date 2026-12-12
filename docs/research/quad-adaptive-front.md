# P1 · CAD Quad-Only의 잔여 삼각형 감소

2026-12-12 · Linux aarch64, GCC C++20, Netgen v6.2.2602-0, 한 스레드. CAD 호환 변경 `69e07fc` 기준의 QMorph와 같은 입력에서 비교했다. 제품 API `mesh_cad`의 `surface_mode="quad-only", structured=False, threads=1` 경로를 사용했다. 구조화 옵션을 켜도 매핑이 불가능한 면에는 같은 자유 곡면 변환기가 적용된다. 네이티브 라이브러리는 `python scripts/reconstruction/build_native.py --if-needed`로 다시 빌드한다.

## 알고리즘

- 먼저 기존 투영 QMorph를 수행한다. 고정 경계에서 삼각형 개수와 경계 선분 개수의 홀짝은 일치하므로 삼각형이 한 개 이하면 종료한다.
- 원래 삼각망에서 독립적으로 최대 개수 매칭을 실행하고 투영 평활화 후 인접 삼각형의 병합 가능성을 다시 계산한다. 기존 결과보다 scaled Jacobian 또는 네이티브 품질이 낮은 사각형은 두 대각선을 평가해 유효한 쪽으로 되돌린다. [Blossom-Quad](https://doi.org/10.1002/nme.3279)의 그래프 매칭 접근을 참고했다. 현 구현은 각도 순서가 있는 최대 개수 매칭이며 최소 비용 완전 매칭은 보장하지 않는다.
- 대체 매칭이 채택되지 않으면 QMorph의 인접 삼각형 두 개가 공유하는 내부 변을 축약한다. 두 끝점 모두 고정되지 않고 면들이 각각 폐쇄된 고리를 이루며 두 고리가 반대편 두 꼭짓점만 공유해야 한다. [CGAL의 link condition 설명](https://doc.cgal.org/4.12.2/BGL/group__PkgBGLEulerOperations.html)을 참고해 사각형의 대각 꼭짓점까지 고리에 포함했다. 정확한 CAD 위의 중점을 구하고 인접 사각형 방향을 검사한다. 더 작은 국소 목표 크기를 유지하고 투영 평활화를 적용한다.
- 면별로 남은 삼각형 수가 감소하고 사각형 비율이 증가하는 경우에만 교체한다. 기존 최소 scaled Jacobian, 삼각형 최소각, 네이티브 최소 요소 품질 중 하나라도 낮아지면 원래 결과를 유지한다. 최종 CAD 경계 검사와 사용하지 않는 노드 정리 후 결과를 반환한다.

## 실측

두 입력은 [기존 옵션 비교 스크립트](../../scripts/reconstruction/mesh_option_comparison.py)의 `hole`과 `bend`다. 아래 scaled Jacobian과 삼각형 최소각은 같은 스크립트의 `MeshMeasurements.surface`를 사용했다. 과거 다른 Netgen 버전의 수치와 섞지 않았다.

| 입력 · 목표 크기 | 삼각형 전 → 후 | 사각형 전 → 후 | 최소 scaled Jacobian 전 → 후 | 삼각형 최소각 전 → 후 | 면 포함 |
|---|---:|---:|---:|---:|---:|
| [구멍 평판](beidprep-rea-20261130/netgen-lab/inputs/plate_with_hole.step) · 2.5 mm | 31 → 9 | 166 → 191 | 0.645444 → 0.648335 | 27.876° → 33.703° | 1/1 |
| [둥근 L 절곡면](../mesher-evidence/2026-11-02/midsurface/results/rounded_L/candidate.brep) · 5 mm | 14 → 0 | 85 → 94 | 0.631055 → 0.763750 | 27.673° → 없음 | 3/3 |

평판 69개, 절곡면 각 면 26·16·22개 경계 선분의 좌표쌍이 정확히 유지됐다. 삼각형과 사각형을 합쳐 면별 선분 사용 횟수가 2를 넘는 곳은 없었다. 같은 입력에서 Quad-Dom의 좌표·연결·면 ID 배열도 모두 변경 전과 같았다. 평판은 홀수 경계가 있어 전체 사각형이 불가능하며 잔여 9개 중 최소 1개를 제외한 추가 감소는 미해결이다. Quad-Dom은 이 평판에서 5개를 남기지만 최소 scaled Jacobian이 0.635895여서 그대로 채택할 수 없다.

`python -m pytest -q tests/reconstruction/native/test_quad*.py` 97개가 통과했다. 곡면 재투영, 잠금 변, 내부 변 축약 전후 면적과 방향, 기존 원제품 수치 비교를 포함한다. 별도 Netgen에서 `tests/reconstruction/test_cad_meshing.py -k 'quad or curved_quad or structured or surface_hole'` 12개가 통과했다. 최종 노드 정리 후 두 입력을 다시 생성하고 현재 사용 노드와 저장 노드 수가 각각 230개와 117개로 일치함을 확인했다. 대형 산업 CAD의 속도, 상용품 동등성, Windows 검증은 남아 있다.
