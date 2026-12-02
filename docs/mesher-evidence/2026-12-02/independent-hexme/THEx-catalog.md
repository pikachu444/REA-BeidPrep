# 공식 uniform Tet 63종의 순수 Hex 비교

2026-12-02T17:40:20+09:00 기준 공식 uniform VTK와 원 CAD 63쌍의 SHA-256을 확보했다. 양쪽 생산 변환과 저장 파일 재개방, VTK 독립 전수검산을 끝낸 형상은 50/63개였다. 같은 11,866,180개 Hex에서 scaled Jacobian 0.1 미만은 총 5,670개에서 3,709개로 줄었다. 모든 요소가 바닥을 충족한 형상은 21개에서 37개로 늘었다. [63개 공급처·원자료 해시·라이선스](../../../research/adaptive-hex/hexme-uniform-catalog.json) · [형상별 통과·비용·보류 원인](thex-catalog-benchmark.json)

| 공식 분류 | 모집단 | 양쪽 검산 완료 | 고정법 전체 SJ 충족 | 적응법 전체 SJ 충족 |
|---|---:|---:|---:|---:|
| 단순형 | 17 | 17 | 11 | 17 |
| 난형 | 15 | 15 | 8 | 12 |
| 산업형 | 31 | 18 | 2 | 8 |

각 형상에서 원저자 VTK를 다시 메싱하지 않고 원 번호·좌표·연결로 사용했다. 저자 GEO에 포함된 20개 OCC 모델은 동일 형상을 BREP로 함께 저장했다. 구면 극점처럼 CAD에 단일 끝점과 측정 해상도 이하의 길이를 가진 닫힌 모서리가 있고 VTK에 해당 선 셀이 없으면 그 원 CAD ID를 보존했다. 기준과 적응 변환의 Tet, Hex 연결, 소유 면·체 ID, 외부 절점 좌표 해시를 비교했다. 두 출력마다 VTK 형상함수의 16개 코너/가우스점 SJ와 모든 셀 면의 인접 수, 가우스 적분 부피를 다시 구했다.

작은 VTK부터 처리하고 32 MiB 이하 입력은 최대 3개, 더 큰 입출력은 한 개씩 실행했다. 128 MiB 초과 4종은 이 실행의 자원 한도로 제출하지 않았다. 17:40 측정에는 양쪽 검산 완료 50종, 제품 작업배열 메모리 보호 거절 3종, 하위 요소 체적의 좌표 정밀도 보호 거절 1종, 실행 대기·진행 5종, 128 MiB 초과 미제출 4종을 각각 기록했다. 원저자 63종 문서의 전체 분모에 모두 포함했다. 메모리·좌표 정밀도 보호로 변환이 거절된 형상과 시점상 아직 재개방을 끝내지 않은 형상은 품질 합계에 넣지 않았다. 6종 개발·독립 표본은 별도 사전 선정했고 이 전체 목록의 형상도 포함한다.

동일한 Gmsh·VTK·프로젝트 환경에서 원저자 저장소를 고정 revision으로 받은 뒤 다음 명령으로 실행한다. 수행 가능한 메모리에 맞추어 크기 한도·동시 프로세스 수를 지정할 수 있다. 결과마다 원 VTK 해시와 품질값이 나온다.

```bash
git clone https://github.com/cgg-bern/hex-me-if-you-can.git /tmp/hexme-data/upstream
git -C /tmp/hexme-data/upstream checkout 8f00f02579037cc893042f2ee2c910b20e3fb1b0
PYTHONPATH=src OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python scripts/reconstruction/benchmark_hexme_thex_catalog.py /tmp/hexme-data /tmp/hexme-results --fetch --max-vtk-mib 32 --jobs 3 --independent
```
