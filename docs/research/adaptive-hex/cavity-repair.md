# HexMe 평가와 혼합 메시 복구에 사용한 문헌

| 문헌과 읽은 부분 | REA에 적용한 내용 | 구현·평가 범위 |
|---|---|---|
| Beaufort 외, *Hex Me If You Can* (2022), §3–5 및 저자 워크플로 | 저자 CAD 63종과 형상군 분류, 원래의 점·곡선·면 보존을 살피는 평가 관점 | 원 CAD에서 혼합 메시를 생성했다. 저자 Tet 189개 중 uniform 입력에서 수행한 기존 순수 Hex 변환은 별도 시험이다. 저자 논문에 나온 피처 성공률과 REA의 혼합 생성 성공률은 서로 다른 측정이다. [저자 자료·카탈로그](https://www.algohex.eu/publications/hex-me-if-you-can/) · [저장한 발행 원문](publications/hexme-2022.xml) · [저자 태그별 보충 표](publications/hexme-2022-feature-counts.csv) |
| Ray·Sokolov·Lévy, *Practical 3D Frame Field Generation* (2016), Nieser·Reitebuch·Polthier, *CubeCover* (2011), Lyon·Bommes·Kobbelt, *HexEx* (2016) | HexMe §5에서 사용한 방향장 → 정수 격자 매핑 → Hex 추출 단계와 REA의 기술 범위를 대조했다. | 이번 제품 경로는 정수 격자 매핑이나 HexEx를 호출하지 않는다. 이들 논문의 결과를 REA의 구현 실적으로 집계하지 않는다. [HexMe §5](https://doi.org/10.1111/cgf.14608) · [HexEx 저자 페이지](https://cgg.unibe.ch/publications/hexex/) |
| Carrier Baudouin 외, *A frontal approach to hex-dominant mesh generation* (2014), Pellerin 외, *Identifying combinations of tetrahedra into hexahedra* (2018) | 기존 방향장/HXT 후보에서 원생 Hex 후보를 생성·조합하는 근거다. 이번 비교에서도 기존 후보와 전이 요소의 품질 조건을 유지했다. | REA의 중심 Hex와 Pyramid/Tet 전이 분할은 제품 구현이다. [프런트 생성 발행 원문](publications/frontal-2014.txt) · [사면체 재조합 논문](https://arxiv.org/abs/1705.02451) · [실제 Gmsh 분기와 REA 구현](field-hxt.md) |
| Freitag·Knupp, *Tetrahedral mesh improvement via optimization of the element condition number* (2002), 자유 절점 주변의 요소와 최악 품질 목적함수 | 이미 생성된 Tet 중 하한 미달 요소에 닿은 내부 절점만 움직인다. 각 절점과 면을 공유하는 영역이 아니라 **그 절점을 사용하는 모든 Tet**의 scaled Jacobian과 정사면체 기준 SICN을 함께 제약한다. | 두 품질의 정규화된 최소 여유를 SLSQP로 높이는 식, 5% 여유 목표와 시도 수 제한은 REA에서 정했다. 이동 뒤 실제 좌표로 모든 인접 Tet을 다시 평가한다. [발행 논문](https://doi.org/10.1002/nme.341) · [저자 기술보고서](https://digital.library.unt.edu/ark:/67531/metadc712094/) |
| Marot·Remacle, *Quality tetrahedral mesh generation with HXT* (2020), 국소 위상 변경과 정점 이동, Growing SPR | 원생 Tet 두 개가 공유하는 면에서 2→3 연결 변경이 도움이 되는지 시험했다. 공동의 외피와 체적을 맞춘 뒤 새 세 요소가 모두 하한을 넘는지를 확인했다. | 단일 2→3 변경 시험이며 Growing SPR의 여러 셀 공동 탐색 전체를 구현하지 않았다. 최종 S26 제품 개선은 내부 절점 이동에서 나왔다. [저자 논문](https://arxiv.org/abs/2008.08508) · [재현 코드](../../../scripts/reconstruction/experiments/native_tet_cavities.py) |
| CGAL *Side of Triangle Mesh*와 Gmsh 4.15.2 문서 | 닫힌 삼각 경계에서 광선 교차 횟수의 홀짝으로 격자 후보를 거른다. 모서리·꼭짓점 교차와 수치상 모호한 열은 보류하고 OCC 안팎·거리와 선형 외피 여유를 검사한다. | CGAL 라이브러리 자체는 호출하지 않는다. CAD 곡률 분할 수 24→12를 시도하는 것, 체적/표면적에서 구한 길이와 부품 폭에서 구한 길이의 기하평균을 사용하는 것, 두 후보가 모두 실패했을 때 남은 시간만 쓰는 것은 REA에서 정한 재시도 규칙이다. 실제 CAD 면별 메시·체적·품질·재열기를 최종 판정에 사용한다. [CGAL 공식 설명](https://doc.cgal.org/latest/Polygon_mesh_processing/#PMPInsideTest) · [Gmsh 매뉴얼](https://gmsh.info/doc/texinfo/gmsh.html) |

실험에는 모든 CAD에 같은 길이 규칙과 품질 하한을 적용한다. 모델 이름이나 CAD 면 번호에 따른 분기는 없다. 형상군별 성공과 탈락, 낮은 Hex 체적률, 단면에서 실제 보이는 요소 수는 [전체 재측정](../../mesher-evidence/2026-12-02/cavity-repair/README.md)에서 확인할 수 있다.


## 같은 형상에서 원 논문이 측정한 값

저자 보충표의 uniform Tet 행에서 정수 격자 매핑과 Hex 추출을 거친 저자의 결과를 읽으면 아래와 같다. 분자는 저자가 추출한 Hex에 보존된 피처 수이고 분모는 입력 Tet의 태그 수다. REA 혼합 메시에서 삼각형 외피까지 포함해 원 CAD의 피처를 추적한 수치는 [별도 CAD 검산](../../mesher-evidence/2026-12-02/cavity-repair/README.md#cad-피처와-곡면-정밀도)에 있다. 두 측정은 출력에서 허용하는 셀 종류와 피처 판정 기준이 다르다. [저자 보충표 원자료](publications/hexme-2022-feature-counts.csv) · [논문 §5와 표의 변수 정의](https://www.algohex.eu/publications/hex-me-if-you-can/hexmeifyoucan.pdf)

| 공식 uniform Tet | 저자 Hex의 점 | 저자 Hex의 곡선 | 저자 Hex의 면 패치 |
|---|---:|---:|---:|
| M8 | 71/100 | 48/148 | 7/52 |
| S6 | 63/99 | 57/146 | 10/51 |
| S26 | 58/71 | 69/107 | 16/38 |
