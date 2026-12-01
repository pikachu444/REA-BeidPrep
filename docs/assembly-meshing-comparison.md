# 전체 공개 조립체 메시 추가 검증

2026-12-01 · 기존 10종 × 9조건과 별도인 전체 조립체 2종 × 4경로

Framework 케이스 15부품과 방사형 엔진 266부품의 전체 원본을 사용했습니다. 부품을 빼거나 위치를 옮기지 않았고 작은 시험편으로 바꾸지 않았습니다. 같은 형상에 Tri, Tet, 조립체 Hex 혼합 메시와 Tet 대체 허용 옵션을 적용해 실제 생성 결과와 품질, 실패 원인을 비교합니다.

상태 집계(표시용 CAD 테셀레이션 제외): 실패 4건, 생성 2건, 메모리 제한 2건.

위 집계와 아래 첫 두 표는 최초 8조건의 관측을 보존합니다. 이후 Framework 전체 15부품에 구현한 저장 경계 재사용과 실제 앱 연결 결과는 이 문서 끝의 **후속 구현**에 구분해 기록했습니다.

각 경로는 스레드 요청값1, 1회, 전체 worker 180초·프로세스 트리 RSS 2.5 GiB 제한입니다. 당시 CAD Tri/Tet worker는 facethreads/OMP를1로 설정했지만 별도 volume nthreads는 명시하지 않았고 실제 native 스레드 수는 미관측입니다. 해당 행을 엄격한 단일 스레드 성능으로 해석하지 않습니다. Hybrid API 제한은 165초입니다. Tri/Tet RSS는 API 반환까지 20 ms 표본, Hybrid는 가져오기·추출/압축을 포함한 전체 worker의 100 ms 표본입니다. 공유 메모리는 중복 집계될 수 있고 짧은 peak는 놓칠 수 있습니다. 표의 시간은 가능한 경우 제품 API, 제한 종료는 관측 종료 시간입니다. 서로 다른 RSS/시간 범위와 병행 실행 환경 때문에 정밀 성능 순위나 원본 제품 대비 동등성을 주장하지 않습니다.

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

## 후속 구현: 저장 경계를 재사용한 Framework 전체 Tet과 앱 연결

2026-12-01 · **동일한 전체 Framework 원본의 15부품과 1,875면을 유지하고, 이미 완료된 183,552개 삼각형 경계를 이용해 336,930개 Tet을 생성했습니다.** 새 Mesh 메뉴에서 이 결과를 직접 열어 모든 부품을 검토·채택하고, Undo/Redo·프로젝트 저장·다른 프로세스의 재열기·RAD 내보내기까지 확인했습니다. Hex와 Pyramid는 각각 0개입니다. 이 결과는 명시적으로 허용한 순수 Tet 대체이며, 복잡 조립체의 Hex 성공으로 분류하지 않습니다.

### 원형과 경계를 재사용하는 방법

최초 Gmsh 공유 경계 정리는 원래 15솔리드를 나누는 작업이 필요해 원형 보존 검사에서 거부됐습니다. 독립 부품 정책을 추가해 원래 각 솔리드와 위치를 유지했지만, 전체 경계 생성에서는 원뿔의 퇴화 구간과 native 실패가 남았습니다. 이 실패 결과를 지우거나 원형 검사를 끄지 않았습니다.

후속 경로는 완료된 Netgen 경계와 그 원형을 **같은 Netgen CAD 커널의 실제 면·솔리드 소유 관계로 확인**한 뒤, Gmsh가 고정된 삼각형 경계 안쪽만 채우도록 연결했습니다. 가까운 좌표나 비슷한 ID를 원본 대응으로 추정하지 않았습니다. Netgen의 원래 0부터 시작하는 면·솔리드 인덱스와 새 discrete MSH 태그를 명시적으로 연결합니다. 이 경로에서 Gmsh CAD를 다시 가져오거나 XAO를 만든 것은 아닙니다.

원래 경계의 모든 삼각형과 면 소유, 원형 파일 바이트가 유지됐습니다. 125,935개 면–절점 대응 검사에서 원형 면까지의 최대 거리는 약 5.89×10⁻¹⁴ mm였습니다. 독립 검산에서도 모든 외곽 삼각형이 원자료와 일치했고, 경계 좌표 차이는 최대 4 ULP였습니다. 새 104,836개 절점은 모두 물리 요소에서 사용됩니다. 서로 다른 부품이 같은 위치를 차지해도 절점 ID를 공유하지 않습니다. **기존 접촉·중첩을 해소하거나 접촉 조건을 만든 결과는 아닙니다.**

새 코어 크기와 Tet 내부 크기장 상한은 각각 3 mm, 안전 여유는 0 mm로 두었습니다. 기존 삼각형의 분할은 바뀌지 않았으며 내부 크기 상한은 고정 경계의 모든 모서리 길이를 3 mm 이하로 다시 맞춘다는 뜻이 아닙니다. 저장된 경계 패키지에 원래의 전체 생성 설정이 없으므로 GUI는 이를 미기록으로 표시합니다. 새 생성용 입력값을 옛 표면의 설정으로 기록하지 않습니다.

### 중단과 재개를 포함한 실제 생성 관측

아래는 원형·경계를 다시 만들지 않은 별도 후속 관측입니다. 각 실행은 1 thread, API 400초·전체 420초·프로세스 트리 RSS 2.5 GiB 한도였습니다. 기존 180초 관측을 이 시간으로 덮어쓰지 않았습니다.

| 후속 관측 | 결과 | API 초 | 전체 worker 초 | RSS MiB | 재사용·남은 단계 |
|---|---|---:|---:|---:|---|
| 저장 경계 재사용 초기 구현 | 시간 제한 | 400.21 | 400.46 | 330.3 | 경계 검사는 완료했지만 전체 코어 인증 미완료 |
| 부품별 체크포인트·검사 순서 개선 | 시간 제한 | 400.20 | 400.45 | 801.1 | 15부품 경계·코어 인증 저장, 최종 전체 결과 게시 전 중단 |
| 완료 경계·코어를 재사용한 재개 | **Tet 생성** | **70.95** | **76.63** | **995.9** | 15부품 최종 체적 채움·품질·저장 MSH 재열기 완료 |

**76.63초는 완료된 경계·코어 인증을 재사용한 재개 비용입니다.** 처음 CAD를 읽고 표면을 만드는 전체 시간이나 기존 CAD Tet 78.19초와 같은 범위의 성능 수치가 아닙니다. 앞서 중단된 실행에서 완성한 경계·코어는 재사용했지만 부품별 Tet 채움 배열은 중간 캐시에 저장하지 않아 마지막 채움은 다시 수행했습니다.

모든 원래 부품에서 3 mm 코어가 들어가지 않는 이유가 기록돼 순수 Tet 대체가 적용됐습니다. 결과의 최소 corner scaled Jacobian은 **0.02637**(요구 0.025 이상), 최소 Tet SICN은 **0.08316**(요구 0.08 이상)이었습니다. 0 이하 determinant, 비다양체 체적 면, 내부 면의 뒤집힌 방향은 없었습니다. CAD 대비 전체 체적 오차는 약 **0.255%**, 부품별 최대 체적 오차는 **1.542%**로 3% 제한을 통과했습니다. 면·절점·요소·소유 관계를 모두 보존한 검사이며 해석 정확도나 수렴을 입증한 것은 아닙니다.

### 실제 앱에서 다시 열고 사용하는 순서

1. 모델과 재료·솔리드 속성을 준비한 뒤 **Mesh → Hybrid from saved CAD boundary…**를 엽니다.
2. 저장된 CAD 메시 패키지의 `archive.json` 또는 `report.json`을 선택합니다. 전체 원형과 삼각형 경계를 검사한 뒤 부품·면·삼각형 개수를 보여 줍니다.
3. 새로 생성할 때는 기존 공유 경계를 유지할지, 독립 부품으로 둘지 명시적으로 선택하고 코어 크기·Tet 내부 크기 상한·순수 Tet 대체 허용을 정합니다. 이미 완성한 결과는 **Open saved hybrid result…**에서 바로 엽니다. 이 경우 재메싱하지 않습니다. 예전 결과에 원본 선택 경로 기록이 없으면 앞에서 선택한 경계 패키지의 해시와 대조해 새 복구본을 만듭니다.
4. 부품별 하이라이트와 실제 요소 종류·품질을 확인하고 재료·솔리드 속성을 선택해 전체 후보를 채택합니다. 이번 Framework 검사는 15부품을 모두 한 Undo 명령으로 넣었습니다.
5. 분석 문서는 `.caeprep`로 저장합니다. 원형과 경계를 다시 이용하려면 **완성 결과 폴더도 함께 보관**합니다. 이 폴더에는 CAD·MSH·요청·보고서와 전체 `boundary-input` 패키지가 들어 있습니다. 현재 generated-solid 채택은 CAD 자산 자체를 프로젝트 안에 내장하지 않습니다.

![실제 메뉴에서 복구한 Framework 전체 후보와 요소·품질 표시](images/assembly-meshing/framework-boundary-reuse/candidate.png)

[실제 메뉴 화면](images/assembly-meshing/framework-boundary-reuse/mesh-menu.png)의 항목 클릭과 두 파일 선택창을 사용했습니다. 후보를 시험 코드로 직접 주입하거나 내부 완료 함수를 호출하지 않았습니다. VTK에 **336,930개 요소 전부**가 유지됐고 [15부품 각각의 선택](images/assembly-meshing/framework-boundary-reuse/selected-part.png)이 그 부품의 모든 요소와 일치했습니다. 채택 후 모든 절점 좌표·요소 연결·PART 소유를 native 문서와 전수 대조했습니다.

| 실제 GUI 관측 | 결과 | 전체 worker 초 | 최대 RSS MiB |
|---|---|---:|---:|
| 최초 전체 후보 채택 | 메모리 한도 종료 | 81.58 | 2,568.9 |
| 중복 데이터 수명 개선 후 메뉴·표시·전체 채택·Undo/Redo·저장 | **통과** | **104.88** | **2,501.2** |
| 새 프로세스: 프로젝트·이동한 완결 결과·경계 재열기, VTK, RAD와 재읽기 | **통과** | **40.01** | **1,992.3** |

처음에는 원래 GUI 후보와 재검사 중 만든 메시 사본들이 동시에 남아 2.5 GiB 한도를 넘었습니다. MSH에서 재구성한 모든 값이 후보와 같음을 먼저 확인한 다음 임시 사본을 해제하도록 고쳤습니다. 원형·소유·연결·품질 검사나 요소 수는 줄이지 않았습니다. 수정 후에도 한도와의 여유는 **58.82 MiB**이므로 더 큰 입력이나 다른 플랫폼의 메모리 사용을 보증하지 않습니다.

수정 후 세부 구간은 경계 선택·읽기 0.56초, 결과 선택·SDK 재검사·VTK 표시 33.56초, 15부품 검토 8.54초, 전체 채택과 native 대조 47.99초였습니다. 원자료의 메뉴 구간은 이 작업을 감싼 모달 창 전체 시간입니다. 메뉴 클릭만 90초가 걸렸다는 뜻이 아니며 내부 단계와 중복해서 합산하지 않습니다.

![다른 프로세스에서 저장 프로젝트를 다시 연 Framework 전체 메시](images/assembly-meshing/framework-boundary-reuse/reopened.png)

검사 중 선택했던 패키지 사본은 삭제하고 완성 결과 폴더는 이동한 뒤, 새 프로세스에서 프로젝트와 완성 후보·183,552개 삼각형 경계를 다시 읽었습니다. 원래 CAD 경로, 선택 패키지의 CAD, 최종 캡처 CAD와 경계 캡처 경로의 덮어쓰기 보호도 저장·재열기 후 유지됐습니다. 실패·취소·문서 변경·미리보기 오류는 기존 유효 후보나 문서를 손상시키지 않는 별도 소형 회귀로 확인했습니다.

### 중단 복구 범위와 남은 제한

완료 경계와 각 부품 코어는 따로 원자 저장합니다. 원형·경계 배열·소유·설정·코드·실제 native 런타임이 맞아야 재사용하며, 미완료 폴더는 완료 후보로 열지 않습니다. 경로만 달라지고 바이트가 같은 패키지는 새 작업공간에서도 완료 캐시를 재사용합니다. 접촉 2부품의 conformal/independent 두 조건에서 이 이동 재개도 실제 확인했습니다. 후보 복구본은 경계 패키지를 함께 보존하고 저장 해시가 달라지면 거부합니다.

[후속 수치와 내부 식별 기록](images/assembly-meshing/framework-boundary-reuse/measurements.json)에 생성·GUI 실패 및 성공을 함께 남겼습니다. 큰 원자료는 별도 복구 묶음에 포함하고, 저장된 완성 후보만으로 GUI 흐름을 확인하는 명령은 다음과 같습니다.

```bash
python scripts/reconstruction/netgen_hybrid_session_check.py \
  --boundary-package /path/to/original-saved-cad-mesh \
  --candidate /path/to/completed-hybrid/report.json \
  --output-directory /path/to/new-observation \
  --timeout 180 --memory-gib 2.5
```

이번 관측은 Linux의 실제 Qt/VTK 화면과 Gmsh SDK에서 수행했습니다. Windows 실행, 해석 실행·물리 응답, 더 큰 메시, 방사형 엔진 전체 조립체는 이 결과로 통과 처리하지 않습니다. 복잡 실제 부품의 Hex·Pyramid·Tet 혼합 메시 개선도 계속 필요한 별도 과제입니다. 기본 프로필의 Pyramid5 채택 차단은 유지합니다.
