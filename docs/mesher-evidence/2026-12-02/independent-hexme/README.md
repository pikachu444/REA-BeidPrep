# HexMe 원본 CAD와 공식 Tet에서 독립 검산한 결과

원저자 데이터의 단순형·난형·산업형에서 두 형상씩 사전에 선정했다. 각 분류의 한 형상은 개발에 사용했고, 나머지는 알고리즘과 옵션을 동결한 뒤 별도로 실행했다. 이 표본은 서로 다른 형상에서의 재현과 원 CAD 보존을 검증한다. 전체 63개 CAD의 빈도 추정에는 선정 편향이 있다. 입력 명세에 원 파일별 라이선스·해시·바이트 수·URL·원저자 Tet 수를 기록했다. [입력 명세](../../../research/adaptive-hex/hexme-samples.json) · [공식 데이터](https://hexme.algohex.eu/catalog/) · [원 자료와 이용 조건](https://github.com/cgg-bern/hex-me-if-you-can/tree/8f00f02579037cc893042f2ee2c910b20e3fb1b0) · [논문](https://doi.org/10.1111/cgf.14608)

전체 63종의 순수 Hex 변환 분모와 자원·좌표 정밀도 조건을 별도로 기록했다. 공식 FE 태그와 재구성 CAD 번호가 달라진 s08 및 면 위치가 차이 나는 n04의 투영 결과도 표시했다. [63종 일괄 실증](THEx-catalog.md)

## 같은 입력에서 얻은 요소 품질과 Hex 체적

순수 Hex는 저자가 배포한 동일 uniform VTK의 Tet 하나당 Hex 네 개를 생성했다. 표의 품질 건수는 8개 코너와 8개 가우스점 중 최저 scaled Jacobian이 0.1 미만인 요소 수다. 서로 다른 두 공정을 거친 혼합 메시는 정확한 CAD STEP에서 각각 새로 생성했다. Cartesian은 원본 OCC 외접상자 대각선을 D라 할 때 코어 간격 D/12, 외곽 간격 D/20, 120초, 단일 스레드, 최소 SJ 0.025, Tet SICN 0.08, 상대 체적 오차 한도 3%를 여섯 형상 모두에서 고정했다. Field/HXT 열은 별도 단독 벤치마크의 고정 크기 규칙과 실제 배포 MSH를 사용했다. 두 혼합 열은 동일 해상도 포트폴리오 순위가 아니다. 각 출력 파일의 실제 수치와 Field 단독 실행 설정·비용을 보관했다. [독립 검산](measurements.json) · [Field 제품 실행](../field-hxt-hexme.json)

| 분할 | 공식 형상 | 순수 Hex 수 | 순수 Hex 미달, 이전 → 적응 | 고정 Cartesian Hex 체적 | 적응 Cartesian Hex 체적 | 독립 검산한 Field/HXT Hex 체적 |
|---|---|---:|---:|---:|---:|---:|
| 개발 | s11 상자와 실린더 | 166,072 | 0 → 0 | 35.85% | 39.28% | 27.36% |
| 개발 | n10 관통 구멍이 있는 토러스 구간 | 181,128 | 0 → 0 | 채택 후보 없음 | 16.62% | 16.23% |
| 개발 | i11 MAMBO 자동차 부품 S1 | 621,064 | 36 → 27 | 채택 후보 없음 | 16.76% | 32.67% |
| 독립 | s09 아치형 교량 | 217,608 | 0 → 0 | 채택 후보 없음 | 44.38% | 30.18% |
| 독립 | n11 천공된 limit-cycle 압출체 | 80,416 | 0 → 0 | 채택 후보 없음 | 1.65% | 24.03% |
| 독립 | i01 MAMBO 자동차 부품 M1 | 298,700 | 5 → 0 | 채택 후보 없음 | 35.95% | 6.34% |

공식 VTK에서 동일 CAD 태그가 지시하는 모든 절점을 STEP의 점·선·면에 투영했다. 여섯 원본 전체에서 최대 차이는 약 4.92×10⁻⁸ mm였다. 선·면·체 ID는 차원별 원본 Gmsh tag를 archive의 0부터 시작하는 ID로 대응시켰다. 원본 tag 순서 및 점 tag의 절점 번호도 저장했다. 면적·부피·면의 솔리드 소유자는 원본 STEP으로부터 Open CASCADE가 계산했다.

순수 Hex 1,564,988개를 두 방법 각각에서 저장 파일로 열었다. VTK 9.3.1 형상함수 미분으로 모든 요소의 16개 지점에서 다시 계산한 SJ와 저장값의 최대 차이는 2.78×10⁻¹⁵였다. 모든 외부 사각면이 원래 CAD 경계와 일치했고 원 Tet 합산 체적과 Hex의 가우스 적분 체적이 일치했다. M1에서 최소 SJ는 0.08326335에서 0.10006596으로 올랐고, S1에는 임계값 미달 27개가 남았다. 적분점·코너 수치 확인과 전체 삼선형 요소에 대한 양성 증명은 서로 다른 검사다. [개발 사례와 고정 경계에 따른 상한](../adaptive-thex/README.md)

혼합 결과는 Gmsh 4.15.2에서 공개된 MSH 파일을 다시 열었다. 각 종류의 전체 요소 수·최소 determinant와 적분체적을 구하고, 각 삼각형·사각형 면의 인접 요소 수를 따로 세었다. 모든 내부 면은 두 요소가 공유했고, 외부 면은 STEP 솔리드의 해당 CAD 면에 태그된 요소와 일치했다. 볼륨 요소가 모든 출력 절점을 사용했다. Cartesian held-out 세 모델의 원 CAD 대비 체적오차는 0.0116~0.1867%였다. Field/HXT는 여섯 파일에서 원 솔리드 경계에 속한 점·선 entity 집합까지 보존했다. Cartesian은 MSH에 원 CAD의 면과 솔리드를 출력하고 STEP 원본과 중복 트림 대응표를 별도로 보존한다.

## 동일 크기에서의 실제 방법 선택

천공 압출체에 같은 D/12, D/20, 품질 조건과 120초를 주고 생산 포트폴리오를 별개 프로세스로 3회씩 두 차례 실행했다. Cartesian의 Hex 체적은 매번 1.6493%였다. HXT 후보는 최초 37.43%, 45.38%, 33.40%였고, 원본 스냅샷과 전체 시간 예산 검사를 보강한 후 34.79%, 37.33%, 37.34%였다. 여섯 번 모두 통합 게이트와 저장 파일 재개방을 통과해 HXT를 선택했다. 동일한 옵션에서 native HXT 결과의 요소 배치가 실행마다 달랐다. 고정한 여유거리 10에 Tet 대체를 허용하면 Cartesian 단독으로 Tet를 채택했고, 대체를 끄면 후보가 거절되었다. 독립 부가 점, 두 솔리드, 선취소, 짧은 시간 예산, 강한 품질 하한도 별도로 실행했다. [방법별 시도·결과·시간](portfolio-checks.json)

## 벽 두께 적응 크기장

두께법은 공식 표본과 별도의 BREP 구성에서 원 face ID와 사용자의 국소 크기·모서리 시드를 검증했다. 같은 입력을 layers 0 및 3으로 실행했다. 모든 비교에서 15개로 지정한 모서리 절점 수, 원 면 소유권, 양의 부피를 유지했다. .1 mm 공극 양쪽의 1 mm 판에서 최소 벽 거리는 1.0 mm였고 공극을 횡단한 Tet는 0개였다. 90° 회전한 인치 판과 동일한 물리 크기의 mm 판에서 h는 1/3 in와 8.46666654 mm였다. 바닥의 반만 높은 단차형 판은 명시적 면 크기를 다른 면에 주었다. 서로 다른 두 벽을 마주보는 바닥에는 적응형 균일 제한을 적용하지 않았다. [제약·요소 수·두께 원자료](wall-checks.json)

| BREP | 원 솔리드 / 면 | Tet 수, layers 0 → 3 |
|---|---:|---:|
| 0.1 mm 공극을 둔 두 판 | 2 / 12 | 183 → 3,238 |
| 90° 회전한 1 in 두께 판 | 1 / 6 | 123 → 2,037 |
| 같은 25.4 mm 두께 판 | 1 / 6 | 110 → 2,043 |
| 1 mm와 3 mm를 가진 단차형 판 | 1 / 8 | 159 → 1,437 |
| 원점 근처 1 mm 판 | 1 / 6 | 110 → 2,082 |
| 세 좌표에 10 km를 더한 동일 판 | 1 / 6 | 140 → 614 |

원점에서 10 km 떨어진 판에서는 세계 좌표를 float32로 테셀레이션할 때 1 mm 벽을 놓쳤다. 원 솔리드의 이중 정밀도 위치를 기준으로 국소 좌표에서 테셀레이션한 뒤 원래 좌표로 되돌리자 두 위치에서 두께 1.0 mm, 212개 크기 제약점, 동일 CAD 면별 제한값과 원래 15개 모서리 절점을 재현했다. Netgen이 출력한 Tet 총수는 위치에 따라 달랐다.

## 재현

저장소 루트에서 실행한다. 첫 스크립트는 각 원저자 URL과 해시를 검사한 뒤 평탄화 없이 실제 CAD archive를 작성한다. 보존한 CAD·VTK는 원 해시와 일치할 때 재사용할 수 있다. VTK·Gmsh·NumPy·psutil가 있는 프로젝트 환경과 Netgen 런타임을 사용한다. 각 출력 경로는 새 디렉터리로 지정한다.

```bash
export PYTHONPATH=src OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
python scripts/reconstruction/prepare_hexme_samples.py /tmp/hexme-data --prepare-archives
python scripts/benchmark_adaptive_hybrid.py --output /tmp/hexme-cart /tmp/hexme-data/upstream/original/*
for src in /tmp/hexme-data/cad-archives/*; do
    name=$(basename "$src")
    mkdir -p "/tmp/hexme-pure/$name"
    python scripts/reconstruction/benchmark_adaptive_tet_hex.py "$src" "/tmp/hexme-pure/$name" > "/tmp/hexme-pure/$name/result.json"
done
python scripts/reconstruction/audit_hexme_outputs.py --pure /tmp/hexme-pure --hybrid /tmp/hexme-cart --output /tmp/hexme-audit.json
python scripts/reconstruction/audit_hybrid_selection.py /tmp/hexme-data /tmp/hexme-portfolio
```

검증된 Netgen 인터프리터와 프로젝트의 native reconstruction 라이브러리를 선택한 후 아래의 동일 BREP 제어 사례를 실행한다.

```bash
python scripts/reconstruction/audit_wall_sizing_examples.py /tmp/hexme-wall
```
