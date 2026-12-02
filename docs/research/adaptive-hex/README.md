# 범용 헥사·헥사 혼합 메시의 기술 근거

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
