# 전체 공개 조립체 메시 추가 검증

2026-12-01 · 기존 10종 × 9조건과 별도인 전체 조립체 2종 × 4경로

Framework 케이스 15부품과 방사형 엔진 266부품의 전체 원본을 사용했습니다. 부품을 빼거나 위치를 옮기지 않았고 작은 시험편으로 바꾸지 않았습니다. 같은 형상에 Tri, Tet, 조립체 Hex 혼합 메시와 Tet 대체 허용 옵션을 적용해 실제 생성 결과와 품질, 실패 원인을 비교합니다.

상태 집계(표시용 CAD 테셀레이션 제외): 실패 4건, 생성 2건, 메모리 제한 2건.

각 경로는 1 thread, 1회, 전체 worker 180초·프로세스 트리 RSS 2.5 GiB 제한입니다. Hybrid API 제한은 165초입니다. Tri/Tet RSS는 API 반환까지 20 ms 표본, Hybrid는 가져오기·추출/압축을 포함한 전체 worker의 100 ms 표본입니다. 공유 메모리는 중복 집계될 수 있고 짧은 peak는 놓칠 수 있습니다. 표의 시간은 가능한 경우 제품 API, 제한 종료는 관측 종료 시간입니다. 서로 다른 RSS/시간 범위와 병행 실행 환경 때문에 정밀 성능 순위나 원본 제품 대비 동등성을 주장하지 않습니다.

## Framework 메인보드 출력용 케이스 전체 조립체

원본 15솔리드·1,875면, 합산 CAD 체적 239,024 mm³, 목표 크기 3 mm. 모든 경로에서 같은 파일과 목표 크기를 사용했습니다. 크기는 해석 정확도·수렴을 보증하지 않습니다.

출처: [Framework Computer Inc.](https://github.com/FrameworkComputer/Framework-Laptop-13) · [CC BY 4.0](https://github.com/FrameworkComputer/Framework-Laptop-13/blob/main/LICENSE).

원본 CAD 그림은 표시용 테셀레이션입니다. 성공 메시가 있을 때만 실제 요소를 표시하며, 체적 요소는 내부를 보기 위한 동일 좌표 절단 표시입니다. 메시가 생성됐다고 native solver 지원·GUI 채택·해석 정확도까지 통과한 것은 아닙니다.

![Framework 메인보드 출력용 케이스 전체 조립체 원형과 경로별 결과](images/assembly-meshing/framework_mainboard_case_assembly-assembly.png)

| 경로 | 상태 | API/종료 초 | 전체 worker 초 | RSS MiB | 요소 가족·개수 | 생성 body/원본 |
|---|---|---:|---:|---:|---|---:|
| Tri-Only | 생성 | 35.722 | 36.601 | 489.2 | Tri 183,552 | —/15 |
| CAD Tet | 생성 | 76.039 | 78.191 | 758 | Tri 183,552, Tet 476,248 | 15/15 |
| 조립체 Hex-Core · 혼합 Hex/Pyramid/Tet | 실패 | 7.563 | 7.689 | 160.8 | — | —/15 |
| 조립체 Hex-Core · Tet fallback 허용 | 실패 | 7.831 | 7.923 | 160.8 | — | —/15 |

- **Tri-Only 관측:** 원본 면 1,875/1,875개에 메시 생성; 열린 모서리 0개, 3개 이상 요소가 공유하는 모서리 0개; 삼각형 최소각 2.904°, 10° 미만 192개; 면적합 오차 0.223%, 면별 최대 상대 오차 25.452%.
- **좌표 확인:** 실제 사용된 절점 91,422개가 원본의 전체 좌표 범위 안에 있습니다(허용 0.0001 mm). 각 부품의 원본 ID 대응과 접촉 전체는 별도 확인이 필요합니다.
- **CAD Tet 관측:** 원본 면 1,875/1,875개에 메시 생성; 열린 모서리 0개, 3개 이상 요소가 공유하는 모서리 0개; 삼각형 최소각 2.904°, 10° 미만 192개; 면적합 오차 0.223%, 면별 최대 상대 오차 25.452%; 체적이 0 이하인 Tet 0개; Tet 최소 높이/최장 모서리의 정규화 품질 최솟값 0.05, 0.2 미만 783개; CAD 대비 체적합 오차 0.255%; 부품별 최대 체적 오차 1.542%.
- **좌표 확인:** 실제 사용된 절점 129,546개가 원본의 전체 좌표 범위 안에 있습니다(허용 0.0001 mm). 각 부품의 원본 ID 대응과 접촉 전체는 별도 확인이 필요합니다.
- **조립체 Hex-Core · 혼합 Hex/Pyramid/Tet:** 공유 경계를 맞추는 과정에서 원본 부품을 나누거나 없앨 수 있어 결과를 거부했습니다. Tet 대체 옵션도 이 원본 보존 검사를 우회하지 않습니다.
- **조립체 Hex-Core · Tet fallback 허용:** 공유 경계를 맞추는 과정에서 원본 부품을 나누거나 없앨 수 있어 결과를 거부했습니다. Tet 대체 옵션도 이 원본 보존 검사를 우회하지 않습니다.

## 방사형 엔진 전체 조립체

원본 266솔리드·10,330면, 합산 CAD 체적 3.46713e+07 mm³, 목표 크기 8 mm. 모든 경로에서 같은 파일과 목표 크기를 사용했습니다. 크기는 해석 정확도·수렴을 보증하지 않습니다.

출처: [Sivakumar Thirumurugan](https://github.com/SivakumarThirumurugan/Radial-Engine) · [MIT](https://github.com/SivakumarThirumurugan/Radial-Engine/blob/e7ef4673a68cfda8bdc55961d82e9dd1401c672a/LICENSE).

원본 CAD 그림은 표시용 테셀레이션입니다. 성공 메시가 있을 때만 실제 요소를 표시하며, 체적 요소는 내부를 보기 위한 동일 좌표 절단 표시입니다. 메시가 생성됐다고 native solver 지원·GUI 채택·해석 정확도까지 통과한 것은 아닙니다.

원본 입력 진단: OCCT가 읽은 솔리드 중 20개의 체적이 0.001 mm³ 미만이며 최소 2.13081e-06 mm³입니다. 이 수치는 작은/거의 퇴화한 원본 조각이 포함됨을 보여 줍니다. 자동 삭제·수리하지 않았으며 원본 CAD 품질과 생성 알고리즘의 실패를 구분해 해석해야 합니다.

![방사형 엔진 전체 조립체 원형과 경로별 결과](images/assembly-meshing/radial_engine_assembly-assembly.png)

| 경로 | 상태 | API/종료 초 | 전체 worker 초 | RSS MiB | 요소 가족·개수 | 생성 body/원본 |
|---|---|---:|---:|---:|---|---:|
| Tri-Only | 실패 | 18.672 | 18.775 | 530 | — | —/266 |
| CAD Tet | 실패 | 18.619 | 18.824 | 545.4 | — | —/266 |
| 조립체 Hex-Core · 혼합 Hex/Pyramid/Tet | 메모리 제한 | 118.013 | 118.013 | 2,563.9 | — | —/266 |
| 조립체 Hex-Core · Tet fallback 허용 | 메모리 제한 | 123.278 | 123.278 | 2,562.5 | — | —/266 |

- **Tri-Only:** 원본 CAD의 1584번 면을 삼각분할하지 못해 메시 생성이 중단됐습니다.
- **CAD Tet:** 원본 CAD의 1584번 면을 삼각분할하지 못해 메시 생성이 중단됐습니다.
- **조립체 Hex-Core · 혼합 Hex/Pyramid/Tet:** 프로세스 트리 메모리 제한 도달
- **조립체 Hex-Core · Tet fallback 허용:** 프로세스 트리 메모리 제한 도달
- **원형 표시:** 원본 CAD 읽기는 완료했으나 1개 면의 표시용 삼각분할 실패 (면 ID [1583])

## 검사 범위와 재현

[입력 카탈로그](assembly-meshing-inputs.json)에는 URL·라이선스·해시·원본 범위가, [수치 JSON](images/assembly-meshing/measurements.json)에는 원본 각 솔리드의 세계 좌표 bounding box·질량중심·위치 변환·체적과 경로별 결과가 있습니다. 원본 SHA와 위치 inventory는 비교가 같은 배치에서 시작했음을 확인합니다. 메시가 반환된 경우에만 원본 면/body 개수·체적과 mesh 보고를 비교합니다. 부품 개수 일치만으로 모든 계면·간극·참조 일치를 증명하지 않습니다. 실패/시간 초과에서는 생성 후 부품·경계·품질을 검사할 결과가 없습니다.

작업 폴더에는 `inventory/`, `surface/`, `hybrid/`, `results.json`, `state.json`, `assembly-inputs-local.json`을 보존합니다. 각 case JSON/로그는 완료 즉시 저장되며, 기존 완료 결과는 입력·코드·런타임 식별값이 같은 경우만 재사용합니다. 중단된 Hybrid 폴더는 `interrupted/`에 남긴 뒤 해당 조건만 다시 시도합니다. 원시 배열이 없으면 실제 메시 그림을 임의로 복원하지 않습니다.

```bash
# 입력 파일은 기존 pinned 다운로드 도구의 source-cache 두 원본을 사용
CAELAB_NETGEN_ROOT=/path/to/netgen-runtime .venv/bin/python scripts/reconstruction/assembly_mesh_comparison.py \
  --product-root /path/to/frozen-product-checkout \
  --input-directory /path/to/complex-inputs \
  --work-directory /path/to/assembly-results

# 이미 저장된 결과와 실제 배열만으로 표/그림 재생성
# 위 명령에 --render-only 추가
```

원본 제품과 같은 환경의 비교, GUI 전체 흐름, 중립면·두께, native solver, 10만/50만/100만 규모의 전체 비용은 [요청 대비 검증 범위](validation-coverage.md)에 별도로 남겨 두었습니다.

## 중단 후 자료 복원

이 조립체 묶음은 `assembly-checkpoint-20261201.zip`으로 따로 보관합니다. 메시 8조건과 원형 표시 2건을 구분하며, 실패·메모리 제한도 완료된 관측입니다. [복원 확인 기록](images/assembly-meshing/recovery-verification.json)은 새 폴더에 복원한 배열만으로 두 그림을 똑같이 다시 만들었음을 기록합니다. 복원 확인 중 CAD를 다시 읽거나 메시를 다시 계산하지 않았습니다.

원시 배열과 입력·측정 기록을 묶는 방법은 [복구 안내](mesh-recovery.md)를 따릅니다. 조립체 묶음은 `assembly_surface`, `assembly_hybrid` 두 작업 폴더, `assembly-inputs-local.json`, `inventory/`, `state.json`과 보고서를 함께 포함합니다. 이 별도군을 기본 9옵션 보고서로 바꾸지 않습니다.

```bash
python scripts/reconstruction/mesh_checkpoint.py restore /path/to/assembly-checkpoint-20261201.zip \
  --destination /path/to/restored

python scripts/reconstruction/assembly_mesh_comparison.py --render-only \
  --product-root /path/to/repo --work-directory /path/to/restored/render \
  --catalog /path/to/restored/render/catalog/input-catalog.json \
  --manifest /path/to/restored/render/manifests/000-assembly-inputs-local.json \
  --surface-directory /path/to/restored/render/work/assembly_surface \
  --hybrid-directory /path/to/restored/render/work/assembly_hybrid \
  --inventory-directory /path/to/restored/render/reports/000-inventory \
  --output-directory /path/to/restored/reports/images \
  --document /path/to/restored/reports/assembly-comparison.md
```

그림은 저장된 모든 표시 면과 실제 메시 요소를 사용합니다. 무작위로 면을 줄이거나 원시 배열을 바꾸지 않습니다. 체적 그림의 절단은 내부 요소를 보여 주는 표시 방식이며 저장된 메시 전체는 그대로 남습니다.
