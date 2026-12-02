# 범용 헥사·헥사 혼합 메시의 기술 근거

[서지·공식 구현 목록](sources.json)에 논문별 저자, DOI, 출판사·저자 자료 URL과 외부 코드의 고정 버전·라이선스를 담았다. HexMe 발행 원문과 보충 표를 원본 바이트로 보관했다. 발행 원문 XML에는 본문·표·그림 설명·참고문헌이 들어 있고 그림은 [저자 PDF](https://www.algohex.eu/publications/hex-me-if-you-can/hexmeifyoucan.pdf)에서 볼 수 있다.

**원문 출처와 이용 조건**  
Pierre-Alexandre Beaufort, Maxence Reberol, Denis Kalmykov, Heng Liu, Franck Ledoux, David Bommes. *Hex Me If You Can*, Computer Graphics Forum 41(5), 125–134 (2022). © 2022 The Authors. Eurographics 및 John Wiley & Sons 발행. PMC의 발행본 XML에 명시된 CC BY 4.0에 따라 배포한다. [본문 XML](publications/hexme-2022.xml) · [보충 통계 CSV](publications/hexme-2022-feature-counts.csv) · [DOI](https://doi.org/10.1111/cgf.14608) · [라이선스](https://creativecommons.org/licenses/by/4.0/) · [공식 아카이브 메타데이터](https://pmc-oa-opendata.s3.amazonaws.com/PMC9828569.1/PMC9828569.1.json)

보충 자료는 PMC에서 확장자 `.zip`으로 제공하는 CSV다. 파일 내용은 그대로 보존하고 확장자만 맞췄다. 공식 논문에 보고한 19/189는 이 표에서 `FV`(특징점), `FC`(특징 곡선), `FP`(특징 면 패치)의 세 열 모두 사면체 입력과 헥사 출력의 개수가 같은 행을 세면 다시 나온다. s11에서 균일 입력은 10/10개 점·15/15개 곡선·8/8개 면을, 곡률 입력은 9/10개 점·12/15개 곡선·5/8개 면을 재현했다. 같은 CAD에서도 입력 크기장이 특징 보존 결과를 바꾼 실제 사례다. [원본 CSV 다운로드](https://pmc-oa-opendata.s3.amazonaws.com/PMC9828569.1/CGF-41-125-s001.zip)

## HexMe 입력과 재현

Hex Me If You Can은 CAD 형상 63개에서 만든 사면체 입력 189개를 제공한다. 각 입력은 점·곡선·표면·체적의 CAD 소속 정보를 보존한다. 동일한 CAD에 균일 크기장 `u`, 곡률 적응 크기장 `c`, 형상을 외부 상자에 넣은 `b`를 적용한다. `b`의 평가 체적에는 상자와 부품 사이 영역이 추가된다. REA 부품 단독 체적과 비교할 때는 평가할 물리 영역을 먼저 일치시킨다. [논문](https://doi.org/10.1111/cgf.14608) · [저자 공개 PDF](https://www.algohex.eu/publications/hex-me-if-you-can/hexmeifyoucan.pdf) · [데이터 카탈로그](https://hexme.algohex.eu/catalog/)

[hexme-workflow](hexme-workflow/)에 저자가 공개한 Snakemake 규칙, Gmsh 입력 생성기, 한 CAD에 대응하는 메타데이터 네 파일을 원본 그대로 보관했다. 규칙은 메타데이터로 옵션을 설정한 후 CAD 점·곡선·면·체적마다 물리 그룹을 부여하고 1D → 2D → 3D 순서로 메시를 만든다. 샘플 `s11`은 평면 위의 작은 원통 형상이다. `u`는 길이 0.75를 지정하고 `c`는 최대 2.5와 원주당 6개 기준을 지정한다. 이 숫자는 해당 원본 데이터를 재생성할 때만 사용한다. [업스트림 고정본](https://github.com/cgg-bern/hex-me-if-you-can/tree/8f00f02579037cc893042f2ee2c910b20e3fb1b0) · [원본 라이선스](hexme-workflow/LICENSE) · [설정 파일](hexme-workflow/meta/)

Python 환경에 Gmsh와 PyYAML이 있으면 다음 명령으로 저자 입력을 재생성할 수 있다. CAD 원본은 업스트림 checkout에서 읽는다. upstream은 데이터셋과 워크플로에 MIT를 명시하며 각 CAD의 이용 조건은 해당 `o` 메타데이터에서 별도로 정한다.

```sh
git clone https://github.com/cgg-bern/hex-me-if-you-can.git hexme-upstream
cd hexme-upstream
git checkout --detach 8f00f02579037cc893042f2ee2c910b20e3fb1b0
mkdir -p meshes
python3 scripts/tetme.py meta/s11u_cube_cyl.yaml meshes/s11u_cube_cyl.vtk u
python3 scripts/tetme.py meta/s11c_cube_cyl.yaml meshes/s11c_cube_cyl.vtk c
python3 scripts/tetme.py meta/s11b_cube_cyl.yaml meshes/s11b_cube_cyl.vtk b
```

Gmsh 버전은 VTK 헤더에 기록된다. 버전 차이가 연결성에 영향을 줄 수 있으므로 엄밀한 비교에는 카탈로그의 배포 VTK와 해당 로그를 사용한다. CAD, 균일/적응 입력, 특징 보존 요구가 같은 상태에서 순수 HEX8, 혼합 HEX8/PYR5/TET4, TET4 경로를 각각 비교한다. [원본 형식과 라이선스](https://github.com/cgg-bern/hex-me-if-you-can/blob/8f00f02579037cc893042f2ee2c910b20e3fb1b0/README.md)

2026-12-02에 보관한 스크립트와 s11 YAML을 Gmsh 4.15.2, PyYAML 6.0.3으로 위 세 입력에서 실제 실행하고 VTK의 요소 종류를 재계수했다. 다음 값은 사면체 **입력 생성** 결과다. 공식 균일본은 Gmsh 4.9.3-git-ac3fcda9f로 생성했다. [공식 균일 VTK](https://hexme.algohex.eu/catalog/meshes/s11u_cube_cyl.vtk) · [저자 빌드 환경](https://github.com/cgg-bern/hex-me-if-you-can/blob/8f00f02579037cc893042f2ee2c910b20e3fb1b0/Dockerfile)

| s11 입력 | 절점 | 선분 | 삼각형 | 사면체 |
|---|---:|---:|---:|---:|
| 공식 배포 균일 `u` | 8,663 | 338 | 7,602 | 41,518 |
| 재생성 균일 `u` | 8,655 | 338 | 7,602 | 41,466 |
| 재생성 곡률 `c` | 447 | 102 | 734 | 1,484 |
| 재생성 외부 상자 `b` | 5,217 | 314 | 4,762 | 30,351 |

## 어떤 알고리즘이 어떤 실패를 줄이는가

| 문제가 생기는 지점 | 문헌에서 사용하는 방법 | REA에 해당하는 코드 또는 적용 조건 |
|---|---|---|
| 얇은 벽이나 틈에 놓이는 요소가 너무 적음 | Bawin 등은 표면 곡률과 마주 보는 경계 사이의 근접도를 독립적으로 추정한다. 작은 크기를 주변 체적으로 점진적으로 전파한다. | [CAD 국부 크기](../../../src/caelab_prep/reconstruction/cad_feature_sizing.py)에서 국부 크기를 결정한다. 원 논문의 Voronoi 극점과 적응 팔진트리까지 구현했다는 의미는 아니다. |
| 부품을 돌렸을 때 직교 헥사 코어가 사라짐 | Bernard 등은 위치마다 정규직교 프레임을 계산하고, 프레임 변화가 작은 곳부터 점을 채운 뒤 사면체를 조합한다. | [혼합 코어 프레임 탐색](../../../src/caelab_prep/adapters/hybrid_core_frames.py)은 표면 삼각형의 면적과 법선으로 부품 전체의 후보 좌표계를 만든다. 곡선 덕트처럼 진행 방향이 위치마다 바뀌면 단일 프레임의 한계가 생긴다. |
| 비정렬 사면체에서 합칠 수 있는 헥사를 빠뜨림 | Pellerin 등은 사면체 모서리·면의 인접 관계에서 여덟 꼭짓점 후보를 열거하고, 품질 하한과 내부 사면체 구성을 확인한다. | 기존 사면체를 *합치는* 선택지다. [REA의 사면체 분할](../../../src/caelab_prep/reconstruction/tet_hex.py)은 한 사면체 *안에* 헥사 네 개를 만든다. 두 경로의 결과 개수와 계산량을 같은 통계로 취급하면 안 된다. |
| 모서리에서 프레임이 서로 맞아 보이지만 정수 격자로 연결되지 않음 | Liu·Bommes는 인접 사면체 사이 프레임의 대응과 특이선 그래프를 고쳐 국부적으로 메시 가능한 프레임장을 만든다. | 국부 메시 가능성은 정수 격자 사상의 필요조건이다. 외부 생성기 비교에서는 프로그램 종료, 유효 사상 생성, 유효 HEX8 추출, CAD 특징 보존을 각각 기록한다. |
| 최소 품질이 낮은 헥사 소수가 전체 메시 사용을 막음 | Knupp는 Jacobian 조건에 기반한 형상 목적함수를, Xu 등은 불량 요소 주변의 모서리 각도 최적화·경계 복귀를 연구했다. | [REA 국부 최적화](../../../src/caelab_prep/reconstruction/tet_hex_optimization.py)는 경계와 부품 접합면을 고정하고 인접 사면체의 자식 품질이 개선되는 방향을 찾는다. 원 논문의 경계 변형이나 같은 에너지 함수를 사용하지 않는다. |
| 코너 품질이 양수인데 뒤집힌 요소가 통과함 | Johnen 등은 삼선형 HEX8의 Jacobian 행렬식을 Bernstein 다항식으로 표현하고 양의 하한을 검사한다. | 위 최적화의 `jacobian_lower_bounds`는 정규 격자 27점에서 Bernstein 계수 27개를 계산한다. 논문은 20개 값과 구간 세분으로 판정한다. REA 보수 하한이 양수이면 전체 셀 양수가 보장되지만, 하한이 0 이하라는 이유만으로 실제 뒤집혔다고 단정할 수 없다. |

### 크기 선택과 품질 판정

Bawin 등의 크기장에는 곡률 목표 $h_c$, 틈·벽 두께 목표 $h_f$, 사용자 지정 $h_u$, 원거리 크기 $h_b$, 최소 크기 $h_{\min}$이 들어간다. 표면과 교차하는 팔진트리 셀에서 $\max(h_{\min},\min(h_c,h_f,h_u,h_b))$로 목표 상한을 정한다. 표면 샘플로 만든 Delaunay/Voronoi 구조에서 극점까지의 거리로 국부 특징 크기를 근사한다. 이후 $\lVert\nabla h\rVert\leq\alpha-1$을 만족하도록 인접 셀로 작은 크기를 전파한다. Fig. 6의 핀은 곡률만 썼을 때 두께당 한두 개, 근접도를 함께 썼을 때 네 층이었다. Gmsh의 `AutomaticMeshSizeField`도 `nPointsPerGap`과 `gradation`을 구별한다. [Bawin 원문 §§2–4](https://onlinelibrary.wiley.com/doi/pdfdirect/10.1002/nme.6747) · [Gmsh 크기장 레퍼런스](https://gmsh.info/doc/texinfo/gmsh.html#Gmsh-mesh-size-fields)

HEX8의 한 코너에서 같은 방향 규약으로 세 모서리 벡터 $a,b,c$를 잡으면 scaled Jacobian은 $\det[a,b,c]/(\lVert a\rVert\lVert b\rVert\lVert c\rVert)$이다. 값이 작으면 세 방향이 거의 한 평면에 있다. 삼선형 HEX8의 $\det J(\xi,\eta,\zeta)$는 변수별 차수가 최대 2인 다항식이다. Bernstein 기저는 음이 아니고 합이 1이어서, 기준 셀 전체의 값이 최소 계수와 최대 계수 사이에 있다. 코너 지표, 체적 적분, 셀 내부의 부호 판정을 분리하면 요소의 찌그러짐과 뒤집힘을 구별할 수 있다. [Johnen 원문 §§4–6](https://arxiv.org/pdf/1706.01613) · [Knupp](https://doi.org/10.1002/nme.768) · [Xu 원문](https://gaoxifeng.github.io/papers/2017/AngleBased_HexOpt.pdf)

### 원 저자의 결과와 비교할 때

| 원 논문의 입력·지표 | 저자 결과 | 재현할 때 통제할 조건 |
|---|---|---|
| Beaufort 등의 HexMe 189개, 실험한 프레임장 파이프라인에서 모든 특징점·곡선·면을 재현한 입력 | 19/189 | CAD의 태그마다 대응을 검사한다. 전체 체적 오차만으로는 사라진 작은 홈을 찾을 수 없다. [논문 §5](https://www.algohex.eu/publications/hex-me-if-you-can/hexmeifyoucan.pdf) · [출판사 보충 통계 ZIP](https://onlinelibrary.wiley.com/action/downloadSupplement?doi=10.1111%2Fcgf.14608&file=cgf14608-sup-0001-S1.zip) |
| Bernard 등의 Table 2, 최근접 프레임·일반 전진 방식에서 평활 프레임·프레임 기반 삽입으로 변경 | 토끼의 헥사 체적률 60.7% → 79.1%, 중공 터빈 블레이드 80% → 85% | 동일 표의 토끼 총 시간은 272.5초 → 327.2초다. 헥사 체적률과 경과 시간을 함께 비교한다. [원문 Table 2](https://orbi.uliege.be/bitstream/2268/208909/1/paper_cad.pdf) |
| Pellerin 등의 기존 사면체 인접 그래프에서 조합 후보 생성 | 저자 설명에서 약 10초에 헥사 *후보* 약 300만 개 | 최종 채택 헥사 수와 별도로 기록한다. 후보들이 사면체를 공유할 수 있으므로 겹침·면 정합성을 해소해야 한다. [저자 설명](https://www.hextreme.eu/first-paper/) · [논문](https://arxiv.org/pdf/1705.02451) |
| Liu·Bommes의 HexMe 비교, 유효한 정수 격자 사상을 생성한 비율 | 이전 파이프라인 2%, 국부 메시 가능성 보정 후 58% | HEX8의 최소 품질·경계 오차·해석 정확도는 각각 추가로 측정해야 한다. [저자 자료](https://www.algohex.eu/publications/locally-meshable-frame-fields/) · [실험 데이터](https://doi.org/10.5281/zenodo.8211557) |

### REA 비교값 산출

1. 동일 입력 CAD의 부품별 기준 체적, 경계 면·곡선 태그, 단위와 요청 크기를 보존한다. 회전 시험에서는 입력 좌표만 강체 변환한 후 결과를 원래 좌표계로 되돌려 비교한다. 모델 이름이나 파일명은 파라미터 선택에 쓰지 않는다.
2. 헥사 요소 수와 체적률 $\sum V_{\mathrm{hex}}/\sum V_{\mathrm{all}}$을 따로 구한다. 혼합 셀의 부호·퇴화 여부, 두 셀이 공유해야 할 면의 소속 수, 서로 다른 부품의 접합, 외피와 CAD의 대응도 검사한다. 부품을 합한 체적 오차가 한 부품의 누락을 가릴 수 있다.
3. 최소·하위 1%·중앙 scaled Jacobian, CAD의 표면 편차, 부품별 체적 오차, 소요 시간과 재시도 횟수를 같은 입력별로 기록한다. 해석 비교에는 메시에서 옮긴 경계조건과 하중, 재료, 요소 정식화, 해석기 버전까지 맞춘다. 시간이나 품질 집계에는 실패한 형상의 수와 실패 단계를 같이 표시한다.
