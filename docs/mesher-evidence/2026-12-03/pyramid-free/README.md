# 실무 CAD 10종의 피라미드 없는 혼합 메시와 시간 제한 비교

최초 비교에서는 원 STEP/BREP에서 공개 Netgen으로 Tet4를 새로 만든 뒤 Hex8·Wedge6·Tet4로 변환하면 **4/10종**이 품질 기준을 통과했다. 기존 Cartesian/HXT/박판 자동 포트폴리오는 같은 열 개 파일에서 120초와 360초 모두 0/10종이었다. 720초를 준 전원 덕트와 V6 헤드도 0/2종이었다. 합격한 새 메시의 Hex 체적률은 22.22%, Pyramid5는 0개다. [알고리즘·실행 명령](../../../pyramid-free-meshing.md) · [공개 입력·크기·라이선스](../../../complex-meshing-inputs.json)

<a id="seed-diagnosis"></a>

## 같은 원 CAD에서 경계 오류를 복구한 결과

초기 표면 메시에서 명시적인 오류가 난 경우 CAD 표면 메셔에 구현돼 있던 좁은 경계 곡선 분할 보정을 연결했다. 메인보드 하부 커버, 캠 하우징, V6 실린더 헤드·배기 매니폴드의 합격을 재확인했고 래디얼 엔진 크랭크케이스가 추가됐다. 현재 **5/10종**의 원본 CAD에서 피라미드 없는 혼합 메시가 저장·재열기 검사를 통과했다.

크랭크케이스는 목표 크기 8 mm, 초기 Tet 전체 예산 240초를 유지했다. 기본 경로는 39.6초에 7개 면의 오류를 보고했다. 보정 경로는 다음 42.0초에 초기 Tet를 만들었다. CAD 읽기부터 최종 검사까지 137.1초가 걸렸다. **Hex8 144,945개, Wedge6 869,670개, Tet4 434,835개, Pyramid5 0개**다. 최소 코너 SJ는 0.03542, 최소 Tet SICN은 0.12121, CAD 체적 오차는 0.2232%였다. CAD 면 141개와 곡선 361개의 접속을 검사했다. 원 CAD는 Sivakumar Thirumurugan의 Radial-Engine(MIT) 자료다. [원본 형상과 이용 조건](../../../complex-meshing-inputs.json)

![래디얼 크랭크케이스 원본 좌표 Z=-70.5 mm의 실제 체적 메시 단면과 국부 확대](crankcase-section.webp)

원 MSH를 다시 열어 Z = −70.5 mm 평면과 교차하는 체적 요소 32,142개의 단면 다각형을 그렸다. 전체 MSH와 생성 로그는 `REA_radial_crankcase_pyramid_free.zip`에 보존했다.

### 원래 탈락한 여섯 건의 진단

최초 240초 시험과 같은 SHA-256인 원 CAD를 다시 사용했다. 원 형상과 합격 하한을 유지했다. 목표 요소 크기나 시간 제한을 바꾼 시험은 표에 표시했다. 아래의 면 번호는 명시한 경우 외에는 Netgen의 1부터 시작하는 로그 번호다. 경과 시간은 병렬로 실행한 다른 모델과 호스트 부하의 영향을 받으며, 이 표의 시간은 개별 실행 관측이다.

| 원 CAD | 재현한 병목 | 설정을 바꿔 확인한 결과 |
|---|---|---|
| 래디얼 크랭크케이스 | 기본 경로에서 7개 면의 경계 오류 | 같은 8 mm에서 곡선 보정을 재사용해 합격. 위 실제 단면 참조. |
| 로봇청소기 브러시 하우징 | 기본 경로가 36.7초에 7개 면 오류와 경계 겹침으로 종료 | 보정 후 356.2초에 초기 Tet 생성 완료. 799,591개 중 5,455개가 SICN 0.08 미달(최소 0.00004089). 피라미드 없는 분할의 합격은 여전히 불가능한 입력 품질이다. |
| V6 엔진 블록 | 새 부모 Tet 155,435개 중 5개가 SICN 0.08 미달(최소 0.05350) | 목표 12.5 mm에서 곡선 보정 후 0.05380, 6.25 mm 기본 크기장에서 0.05018. 두 조건 모두 부모 5개가 기준에 미달했다. |
| 로봇청소기 흡입 마운트 | 9.2초에 207번 면의 곡률 크기장용 OCCT 삼각화에서 종료. 독립 BRepCheck에서 솔리드와 207번 면은 유효 | 같은 면만 매번 새로 읽어 각도 허용오차 0.5 rad에서 선형 편차 0.5 / 0.05 / 0.005 mm로 시험. 각각 39 / 0 / 61개 삼각형. 전체 모델에서 국부 크기장을 끄면 이 단계를 넘지만 겹친 경계로 종료한다. |
| Framework 전원 덕트 | 780초 단일 설정 시험에서 64번 면이 실패한 뒤 마지막 출력은 65/115번 면의 평면 투영. 사용자 CPU 777.9초 | 같은 2 mm에서 곡선 보정 51개를 적용하면 9.8초에 64·65번 면 오류와 경계 겹침을 반환. 두 면은 CAD 모서리 세 개를 공유한다. |
| 로봇청소기 먼지통 | 기본 경로 780초에 610/890번째 면까지 진행 | 약 1,144초 시점에 890/890번째 면을 지나고 1,800초에도 명시적인 면 오류 없이 표면 최적화의 세 번째 패스에서 평활화 중이었다. 기본 설정의 최종 품질은 미확인이다. 별도 곡선 보정 시험에서는 외부 요소 제거 후 10,546,497개가 남았고 60분에 체적 최적화까지 진행했다. |

**시간과 품질을 가르는 기준.** 이 분할은 부모 사면체의 1/3 크기인 닮은 사면체 3개를 남긴다. 부모의 SICN은 크기와 무관해서 불량 부모 하나만 있어도 현재 Tet4 하한을 맞출 수 없다. 보관 엔진 블록을 실제로 1,555,180개 혼합 요소로 분할해 MSH를 다시 열었을 때 부모·자식 Tet의 최소 SICN은 모두 0.04992444432였다. 또한 초기 경계 삼각형의 모서리가 끼는 각을 θ라 하면 인접 Tet의 해당 코너 SJ는 sin(θ)보다 클 수 없다. 같은 선형 외피를 유지하는 한, 보관 엔진 블록의 경계 삼각형 60,968개 중 1개(최소 사인 0.024665, 0-based CAD 면 39), 새 브러시의 173,316개 중 1,358개(최소 0.000331)가 코너 SJ 하한 0.025를 가로막는다. 엔진 블록과 브러시는 불량 경계 삼각형을 다시 생성하거나 원 CAD 면을 보존하는 국부 재파라미터화·재분할까지 검토해야 한다.

**수정한 실행 경로.** 기존 곡선 보정을 표면 오류 뒤 한 번 재사용한다. 두 시도는 같은 초기 Tet 예산을 나눠 쓴다. 시간 초과·비정상 종료 시에도 원 로그와 마지막으로 보고한 면을 보존한다. 별도의 먼지통 곡선 보정 비교에서는 CAD 모서리 906(0-based)의 3D 곡선 매개변수 구간이 ±DBL_MAX였다. 이 모서리를 샘플링하면 native 프로세스가 SIGSEGV로 종료했다. 유한한 구간으로 샘플링할 수 없는 원 CAD 모서리는 그대로 보존하고 추가 현 오차 평가만 건너뛰도록 수정했다. 이 모델에서 그런 모서리는 127개였다. 이 충돌은 곡선 보정을 켠 실행에서 발견했다. 기본 경로의 780초 진행 기록과 분리했다.

**먼지통 장시간 비교.** 동일한 3 mm 목표에서 기본 설정은 30분에 표면 최적화 중이었다. 곡선 보정 설정은 CAD 모서리 950개에 크기를 지정했다. 이 실행은 40분 5초 관측에서 Delaunay 임시 요소 13,109,478개를 보고했고, 41분 27초 관측에서는 외부 요소를 제거한 뒤 점 2,018,554개와 요소 10,546,497개를 보고했다. 잘못된 체적 요소를 고치는 단계를 지나 약 58분에 체적 최적화에 들어갔다. 60분 관측 시점에도 요소 분할·교환 중이어서 이 비교 실행을 종료했다. 저장된 Tet4·혼합 MSH가 없어 최종 품질은 미확인이다. 시간 제한 자체의 효과는 설정이 동일한 기본 경로의 780초와 1,800초 관측에서 비교할 수 있다. 중간 요소 수가 유지될 경우 현 분할법은 혼합 요소 105,464,970개를 만든다. 후속 시험에서는 원 CAD 경계 해상도와 내부 요소 수를 함께 기록한다.

207번 면 단독 시험은 매번 STEP을 새로 읽고 OCCT의 면 인덱스 맵에서 같은 면을 선택했다. `BRepMesh_IncrementalMesh(face, deflection, False, 0.5, False)`의 완료 플래그와 `BRep_Tool.Triangulation`에서 반환된 삼각형 개수를 각각 기록했다. 0.05 mm에서는 완료 플래그가 참이어도 해당 면의 삼각형은 없었다.

같은 입력을 다시 시험할 때는 아래 명령에서 원본 경로와 출력 폴더를 지정한다. `--netgen-python`을 생략하면 현재 Python에 Netgen이 설치되어 있어야 한다.

```sh
python scripts/reconstruction/pyramid_free_hybrid.py 005-radial_16_crankcase.brep crank-out --netgen-size-mm 8 --seed-timeout 240
python scripts/reconstruction/pyramid_free_hybrid.py 003-oomwoo_dust_bin.step dust-out --netgen-size-mm 3 --netgen-sizing stock --seed-timeout 1800
python scripts/reconstruction/pyramid_free_hybrid.py 003-oomwoo_dust_bin.step dust-trim-out --netgen-size-mm 3 --netgen-sizing trim --seed-timeout 3600
python scripts/reconstruction/pyramid_free_hybrid.py 008-v6_engine_block.step block-out --netgen-size-mm 12.5 --seed-timeout 240 --audit-rejected-seed
```

[실제 10종 보고값·실행 조건·원본 해시·후속 대조](seed-diagnosis.json) · [Netgen 시도별 원 로그](netgen-diagnostic-logs.zip) · [재현 명령과 원래 검사 전체 실행 방법](../../../pyramid-free-meshing.md) · [Netgen 6.2.2608 곡률 크기장과 삼각화 검사](https://github.com/NGSolve/netgen/blob/v6.2.2608/libsrc/occ/occgenmesh.cpp) · [같은 버전의 3D 곡선 접근 코드](https://github.com/NGSolve/netgen/blob/v6.2.2608/libsrc/occ/python_occ_shapes.cpp)

<a id="external-mesh-evidence"></a>

## 10종 CAD의 출처와 외부 메싱 사례

2026년 12월 4일에 원작자 자료와 공개 사례를 대조했다. 시험에 쓴 10개 부품은 REA가 공개 설계 네 곳에서 선정했다. 원 STEP 경로와 조립체에서 고른 부품은 [입력 목록](../../../complex-meshing-inputs.json)에 있다.

| 원본 설계 | REA에서 시험한 부품 | 원작자가 공개한 자료 |
|---|---|---|
| Framework Computer (2개) | Desktop PSU 덕트, Laptop 13 메인보드 출력용 케이스의 오른쪽 하부 덮개 | 덕트의 설계 목적과 제품 CAD, 출력용 케이스 CAD가 공개돼 있다. [제조사 덕트 설명](https://frame.work/blog/framework-desktop-deep-dive-power-supply) · [Desktop 설계](https://github.com/FrameworkComputer/Framework-Desktop) · [Mainboard 케이스](https://github.com/FrameworkComputer/Framework-Laptop-13/tree/main/Mainboard) |
| MakersPet / OOMWOO (3개) | 브러시 하우징, 먼지통, 흡입 팬 마운트 | 오픈하드웨어 부품 라이브러리의 STEP이다. 이 세 파일에 대응하는 제3자 해석용 체적 메시와 품질표는 공개 자료에서 찾지 못했다. [원본 부품 디렉터리](https://github.com/makerspet/oomwoo-cad/tree/b249410b598bfa83a67eb3f8b328e2a9f3f7fbba/lib/dreame) |
| Pranjali Chauhan (3개) | V6 블록, 실린더 헤드, 배기 매니폴드 | 저자가 학습용 SolidWorks 조립체와 STEP을 공개했다. 세 부품의 해석 메시 결과는 확인되지 않았다. [저자 설명](https://www.pranjalichauhan.work/en/projects/v6-engine-cad/) |
| Sivakumar Thirumurugan (2개) | 래디얼 엔진 크랭크케이스, 캠 하우징 | 같은 조립체의 피스톤·실린더·커넥팅 로드·크랭크축에 ANSYS Workbench 2025 R2 사면체 해석 기록이 있다. 보고서 2쪽에 대상 목록이, 5·13·23·33쪽에 요소 형식이 있다. REA가 고른 두 하우징은 그 목록에 없다. [저자 원 보고서](https://github.com/SivakumarThirumurugan/Radial-Engine/blob/e7ef4673a68cfda8bdc55961d82e9dd1401c672a/Analysis%20-%20Document.pdf) |

**동일 파일을 사용한 비교.** 피라미드 없는 혼합 메시에서 미통과한 다섯 모델 중 네 개는 REA에서 Gmsh Delaunay로 실제 초기 Tet4를 생성했다. PSU 덕트 16,437개, 브러시 하우징 43,690개, 먼지통 264,485개, V6 블록 74,536개다. 네 입력 모두 혼합 분할 후의 품질 검사에서 탈락했다. 흡입 마운트의 같은 시험은 240초에 종료했다. Gmsh와 Netgen의 크기 설정은 달랐다. 동일한 10개 부품에 대해 상용 메셔가 만든 Hex8·Wedge6·Tet4와 CAD 경계 보존, 피라미드 0개, 최저 품질, 작업자의 형상 정리·분할 시간을 함께 비교한 자료는 이번 조사에서 확인하지 못했다. [모델별 Gmsh·Netgen 원자료](pyramid-free.json) · [후속 진단](seed-diagnosis.json)

**논문과의 관계.** *Hex Me If You Can*은 별도 CAD 63종에서 저자들이 Gmsh로 만든 초기 사면체 메시 189개와 특징선·면 정보를 배포한 벤치마크다. 피라미드 없는 1 Hex8·6 Wedge6·3 Tet4 분할은 REA 구현이며, 그 수학적 배경은 [분할법과 참고문헌](../../../pyramid-free-meshing.md)에 정리했다. 엔진 형상에서 외부 연구자가 실제 만든 Hex 사례로는 Sandia의 *Sheet-Based Hexahedral Mesh Generation*이 있다. ANSYS가 제공한 다른 엔진 형상에 SCIRun과 CUBIT으로 케이싱 224,496개와 내부 274,095개의 정합 Hex를 생성했다. 논문 3.1절과 그림 3~6에 스윕·시트 삽입 및 결과가 실려 있다. [HexMe 연구진과 공식 데이터](https://www.algohex.eu/publications/hex-me-if-you-can/) · [Sandia 연구 원문](https://www.osti.gov/servlets/purl/1145649#page=3)

## 최초 설정의 모델별 결과

기존 세 열은 모델당 총 시간 제한 아래 실제 경과한 초다. 세 열의 모든 실행이 탈락했다. 원본 10개의 SHA-256은 이전 시험과 모두 일치한다. 새 Netgen 열은 원 CAD의 읽기부터 MSH 재열기·검사까지의 시간이며 Tet 생성기만 240초로 제한했다. 보관 Tet4 열은 이전에 저장한 다섯 개의 검사여서 분모가 다르다. 기존 시간 비교는 모델·예산 조합마다 한 번 실행했으며 동시에 실행한 다른 작업과 CPU 부하에 따라 초 단위 결과는 변동한다.

| 실무 CAD | 기존 120초 | 기존 360초 | 기존 720초 | Netgen 목표 mm | 새 Netgen 원 CAD | 새 경로 · 보관 Tet4 |
|---|---:|---:|---:|---:|---|---|
| Framework 전원 덕트 | 117초 | 357초 | 665초 | 2 | 시간 초과 · 240초 | 저장본 없음 |
| Framework 메인보드 하부 커버 | 117초 | 357초 | — | 3 | 합격 · 77초 | 합격 |
| 로봇청소기 브러시 하우징 | 119초 | 165초 | — | 4 | Tet 생성 실패 · 36초 | 저장본 없음 |
| 로봇청소기 먼지통 | 118초 | 358초 | — | 3 | 시간 초과 · 241초 | 저장본 없음 |
| 로봇청소기 흡입 마운트 | 119초 | 359초 | — | 3 | 207번 CAD 면 삼각화 실패 · 6초 | 저장본 없음 |
| 래디얼 엔진 크랭크케이스 | 117초 | 179초 | — | 8 | Tet 생성 실패 · 20초 | 저장본 없음 |
| 래디얼 엔진 캠 하우징 | 117초 | 357초 | — | 8 | 합격 · 93초 | 합격 |
| V6 실린더 헤드 | 117초 | 284초 | 289초 | 8 | 합격 · 66초 | 합격 |
| V6 엔진 블록 | 69초 | 192초 | — | 12.5 | 품질 미달 · 72초 | 품질 미달 |
| V6 배기 매니폴드 | 43초 | 49초 | — | 6 | 합격 · 55초 | 합격 |

같은 신규 변환기에 Gmsh Delaunay로 생성한 Tet4를 넣었을 때는 0/10종이었다. D는 CAD 전체 경계 상자의 대각선 길이다. Gmsh 시도는 최대 크기 D/20, 최소 D/200, 곡률 분할 12를 사용했다. Netgen은 이전 제품 비교에 기록한 부품별 목표 크기, grading 0.3, curvature safety 2, 모서리당 최소 1구간을 사용했다. 입력 Tet 품질과 크기 설정도 바뀌므로 두 생성기의 일반적인 우열을 뜻하는 숫자로 쓸 수 없다.

같은 Netgen 조건에서 브러시 하우징은 겹치는 경계 메시로 중단됐다. 흡입 마운트는 CAD 207번 면을 삼각화할 수 없었다. 크랭크케이스는 7개 면의 표면 메시 오류 뒤 Geomsearch 단계에서 중단됐다.

## 시간을 늘렸을 때

360초에서 브러시 하우징은 165초에 코어·품질 검사로, 크랭크케이스는 179초에, V6 헤드는 284초에 주기면 오류를 포함한 실패로, 매니폴드는 49초에 경계·코어 오류로 종료했다. 네 모델의 어떤 후보도 360초 시험에서 시간 초과하지 않았다. 나머지 여섯 모델은 적어도 한 후보가 할당 시간을 소진했다. 엔진 블록은 총 192초에 종료했어도 Cartesian 후보의 약 179초 배분을 소진했다.

720초에서 V6 헤드는 289초에 종료했고 박판 후보는 다시 2번 주기면에서 실패했다. 전원 덕트는 665초에 종료했다. 덕트의 Cartesian은 배분받은 359초를 소진했지만, 박판 후보는 300초 동안 계산한 뒤 트리밍 후 연결 Hex 코어가 없다는 판정을 반환했다. [예산별 전체 후보·원본 이유·시간](timeouts.json)

새 Netgen 경로에서 전원 덕트와 먼지통은 초기 Tet 생성 한도를 240초에서 600초로 늘려도 둘 다 시간 초과였다.

## 원 CAD부터 새로 생성한 메시

Gmsh로 MSH를 다시 열어 각 요소의 품질, CAD 면 유향 접속과 모든 내부면 양쪽 소유자를 검사했다. 면 번호는 해당 생성기의 원 CAD 면 목록을 따른다. 원기둥·필렛의 정확도는 선형 Tet 외피의 영향을 받으므로 전체 체적 오차가 국부 곡면 편차를 대신하지 않는다. SJ는 코너 scaled Jacobian이다. 승인기준은 모든 셀의 SJ ≥ 0.025, Tet4의 SICN ≥ 0.08, CAD 체적 오차 ≤ 3%다. 이 표에 들어간 합격·미달 혼합 메시 모두 요소수의 10%가 Hex8이다.

| 모델 | 판정 | Hex8 | Wedge6 | Tet4 | 최소 SJ | 최소 Tet SICN | 원 CAD 체적 오차 | CAD 면 |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Framework 메인보드 하부 커버 | 합격 | 174,360 | 1,046,160 | 523,080 | 0.04944 | 0.12160 | 0.323% | 481 |
| 래디얼 엔진 캠 하우징 | 합격 | 242,848 | 1,457,088 | 728,544 | 0.04500 | 0.17198 | 0.145% | 223 |
| V6 실린더 헤드 | 합격 | 178,102 | 1,068,612 | 534,306 | 0.04452 | 0.11284 | 0.249% | 172 |
| V6 엔진 블록 | 미달 | 155,435 | 932,610 | 466,305 | 0.01537 | 0.05350 | 0.114% | 380 |
| V6 배기 매니폴드 | 합격 | 89,203 | 535,218 | 267,609 | 0.03381 | 0.15208 | 0.513% | 90 |

![네 실무 부품의 실제 체적 메시 단면과 같은 단면의 국부 확대. 녹색은 Hex8, 황색은 Wedge6, 회색은 Tet4.](sections.webp)

앱의 단면 계산 코드로 저장 MSH의 체적 요소와 평면의 실제 교차 다각형을 구했다. 위 그림의 왼쪽 사각형은 오른쪽 확대 위치다. [단면 평면과 파일별 MSH·원본 정보](sections.json)

## 보관 Tet4에서 재개

같은 다섯 개 Netgen Tet4 저장본을 다시 사용한 별도 시험은 4/5종 합격이다. 원본 CAD를 Gmsh OCC로 다시 읽은 체적에 대해 표의 오차를 계산했다. Netgen 저장본 자체의 CAD 체적과 비교한 수치도 JSON에 들어 있다. 저장본의 자식 수와 새 CAD 실행의 자식 수는 원래 Tet 메시가 다르므로 달라질 수 있다.

| 모델 | 판정 | Hex8 | Wedge6 | Tet4 | 최소 SJ | 최소 Tet SICN | 원 CAD 체적 오차 | CAD 면 |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Framework 메인보드 하부 커버 | 합격 | 174,448 | 1,046,688 | 523,344 | 0.04481 | 0.10922 | 0.323% | 481 |
| 래디얼 엔진 캠 하우징 | 합격 | 243,144 | 1,458,864 | 729,432 | 0.04161 | 0.15499 | 0.145% | 223 |
| V6 실린더 헤드 | 합격 | 173,233 | 1,039,398 | 519,699 | 0.03548 | 0.08385 | 0.250% | 172 |
| V6 엔진 블록 | 미달 | 155,518 | 933,108 | 466,554 | 0.01575 | 0.04992 | 0.113% | 380 |
| V6 배기 매니폴드 | 합격 | 88,849 | 533,094 | 266,547 | 0.03381 | 0.15208 | 0.513% | 90 |

## 솔버 확인과 재현

CalculiX 2.23에서 1 mm 정육면체를 Hex8 6개·Wedge6 36개·Tet4 18개로 구성했다. 바깥 절점에 X방향 0.001의 변형률과 푸아송 수축을 주고 내부 절점 8개는 세 방향 모두 자유로 두었다. E=210,000 MPa, ν=0.3에서 세 요소의 적분점 138개 모두 축응력 210 MPa를 출력했다. 나머지 응력성분 최대 절댓값은 2.35×10⁻¹² MPa 이내였다. 출력 정밀도 기준 내부 절점의 최대 변위 오차는 3.34×10⁻¹¹ mm 이내였다. 실행은 선형 정적 패치에 한정된다. [CalculiX 입력 덱](linear-patch.inp) · [솔버 원출력](linear-patch.dat) · [측정값](calculix-patch.json) · [CalculiX 공식 사이트](https://www.dhondt.de/)

```sh
(cd docs/mesher-evidence/2026-12-03/pyramid-free && ccx -i linear-patch)
python scripts/reconstruction/pyramid_free_hybrid.py v6_cylinder_head.step head-mixed --netgen-python netgen-env/bin/python --netgen-size-mm 8 --seed-timeout 240
mkdir -p trial-360
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 PYTHONPATH=src python scripts/reconstruction/benchmark_hexme_portfolio.py . "$PWD/trial-360" --timeout 360 --one "$PWD/v6_cylinder_head.step"
```

기존 포트폴리오는 `scripts/reconstruction/benchmark_hexme_portfolio.py`의 `run_one(source, timeout)`을 모델별 독립 프로세스에서 실행했다. 기준 코드는 `36c5e19`, Gmsh 4.15.2, Python 3.12.16, NumPy 2.5.5다. 열 개 모델에 D/12, D/20 크기 규칙과 같은 품질 하한을 적용하고 Tet 단독 대체를 껐다. 120초 및 360초 비교는 최대 4개 모델, 720초 재시험은 2개 모델을 동시에 실행했다. OpenBLAS와 OpenMP 스레드는 1개로 고정했다. 초기 CAD는 `scripts/reconstruction/download_complex_mesh_inputs.py`로 준비한다. [기존 시간 비교 전체 JSON](timeouts.json) · [신규 경로별 품질·체적·위상 결과 JSON](pyramid-free.json)

원 CAD 출처는 Framework Computer Inc. (CC BY 4.0), Sivakumar Thirumurugan (MIT), Pranjali Chauhan (CC BY-SA 4.0)이다. OOMWOO 자료는 입력 카탈로그에서 원 저작자를 확인할 수 있다. 네 부품에서 만든 합성 단면 그림은 CC BY-SA 4.0으로 제공한다. [저작자별 소스와 조건](../../../complex-meshing-inputs.json) · [그림 이용 조건](https://creativecommons.org/licenses/by-sa/4.0/)
