# 일반 CAD 수리·대형 메시·실제 데스크톱 연결

2026-12-07. 피라미드 없는 Hex8/Wedge6/Tet4 경로의 후속 결과다. 이전 Cartesian/HXT 54/63, 순수 Hex의 stricter 품질 기준, 별도 실무 CAD10종은 서로 다른 비교군이다.

## 새로 완료한 실제 입력

| 입력과 조건 | 최종 혼합 요소 | 최소 코너 SJ / Tet SICN | 원 CAD 체적 오차 | 실제 처리 |
|---|---:|---:|---:|---|
| Turbo1 원 CAD, maxh15.0430467744mm | 2,358,730 | 0.025625 / 0.0820000 | 0.550692% | 원 CAD 자동생성·저장·재검사149.424초/956.65MiB |
| DLR 원 CAD의 실제 single solid, maxh88.0342717683mm | 2,760,660 | 0.04805936 / 0.13348787 | 0.0333676% | 원 CAD 자동생성·저장·재검사134.016초 |
| 덕트의 명시적0.005mm 공차 후보 | 7,558,560 | 0.02561816 / 0.0824 | 0.1225264% | 불량 초기Tet→수리·저장·재검사160.738초/1,274.35MiB |

각 요소 전체의 native Jacobian/SICN, 코너 품질, 내부면 두 소유자와 반대 방향, 외피 방향, CAD 면·곡선 소유, 원본 파일 출처를 검사했다. 초기 Tet의 체적과 분할 결과 체적도 대조한다. 단순 파일 생성이나 정상 종료만으로 합격시키지 않는다.

Turbo1은 곡선의 첫 분할과 같은 CAD 면의 대각선 및 인접 내부 Tet를 함께 수리한다. 원 CAD 파일과 꼭짓점을 보존하지만 stock 표면 Tri의 좌표·연결은 바뀐다. 두 곡선의 표본 chord 편차가 약0.1221/0.4057mm까지 늘어나는 거래도 기록했다. 전역 CAD Hausdorff 오차라고 부르지 않는다. [자동 실행 원값](turbo1-automatic-report.json)

DLR 파일에는129면 solid와 별도로 그중 한 면과 겹치는 독립face가 있었다. single-solid3D 요청에서 실제 solid를 선택하며 원본파일과 제외context/mapping 기록을 보존한다. 원래130면 모두가 체적경계였다고 세지 않는다. 좁은면의2A/P 폭으로 국소크기상한을 만들고 사용자globalh는 유지한다. [자동 실행 원값](dlr-automatic-report.json)

별도 미통과 HexMe 9종 중 같은 목표 크기에서 M7/S5/bracket/Turbo1/DLR 5종, 25% 작은 목표 크기에서 screw 1종이 통과했다. S9/Turbo2/tire 3종은 계속 작업 중이다.

## 덕트 공차의 정확한 범위

공차 기능은 기본 0으로 꺼져 있다. 요청한 경우에도 원 CAD 꼭짓점 225개는 고정하고, 허용된 curve 소속 경계점과 실제 내부점만 공동 수리한다. 변경한 경계 10점의 최대 이동은 0.0023971472mm, 원 trimmed CAD curve 및 인접 face의 실제 거리 최대는 0.00239713895mm다. 이는 **변경점에서 측정한 거리**이며 전체 선형 외피의 CAD 곡면 근사 최대 오차가 아니다.

기존 선형 외피와 새 외피는 같은 Tri 연결을 쓰므로 추가 Hausdorff 변화 상한은 최대 경계 절점 이동량이다. 변경된 47Tri의 비인접 외피 교차도 최종 위치에서 검사했다. core의 최종 AABB/SAT 36쌍 검사와 별도 swept AABB/SAT 54쌍 검사를 구분하고 모두 검사 범위 내 교차 0이었다. 기존 선형 외피의 곡면 chord 근사 오차는 별도다. 실무 원 CAD 정확 합격 6/10에 이 공차 후보를 추가하지 않는다.

[자동 공차·분할·저장 원값](duct-tolerance-automatic-report.json) · [실행시간/메모리](duct-tolerance-automatic-run.json) · [독립 CAD 거리 검산](duct-tolerance-independent-audit.json) · [독립 외피 교차 검산](duct-tolerance-skin-intersections.json)

```sh
python -m caelab_prep.adapters.pyramid_free_worker unregularized-seed.msh output --reference-cad original.step --boundary-tolerance-mm 0.005
```

위 명령은 보관된 완료 Tet에서 이어간다. 원 CAD에서 매번 처음부터 생성했다는 측정으로 확대하지 않는다. 이동한 seed 안에도 공차 이력을 기록하고 재개/재열기에서 확인한다. 추가 수리는 보관된 수리 전 reference 좌표를 요구하며 같은 점들을 반복적으로 공차 밖까지 이동시키지 않는다.

## 큰 파일과 화면

예상 전체 모델 메모리가 설정된 예산의 70%를 넘으면 `--storage-mode auto`가 binary MSH 4.1 분할 경로를 선택한다. 전체 native 모델을 한꺼번에 만들지 않고 2만 셀 단위 native 품질 검사와 별도 전역 facet 검사를 수행한다. 저장본 재열기는 producer manifest에만 의존하지 않고 bound seed에서 기대 좌표 SHA·유향 skin/curve/CAD 소유를 다시 만든다. 메타데이터와 저장 좌표를 같이 바꾸는 회귀도 거부한다.

새 생성은 소유 worker가 검사를 마친 뒤 private 배열·파일 SHA·품질 결과를 전달해 동일한 대형 검사를 즉시 반복하지 않는다. 결과 폴더를 다시 열면 전량 재검사한다. 원 CAD/seed/단계 보고서는 원자 저장하고, 취소/시간 초과는 소유 프로세스 그룹에 전달한다. native 문서 적용과 전체 외피 표시 전에는 현재 메모리 여유를 확인한다.

| 실제 Qt/VTK 재열기와 전체 외피 표시 | 시간 | 호스트 최대 RSS | 검사 최대 RSS |
|---|---:|---:|---:|
| M7 831,530셀 | 19.438초 | 613.11MiB | 422.88MiB |
| Turbo1 2,358,730셀 | 65.629초 | 926.75MiB | 1,077.36MiB |
| 덕트 공차 후보7,558,560셀 | 173.196초 | 1,993.89MiB | 1,249.32MiB |

![전체 덕트 메시와 명시적 공차 결과를 표시한 실제 창](duct-tolerance-desktop.png)

편집 가능한 native 문서는 프리뷰보다 추가 메모리가 필요하다. 7.56M 요소를 native 문서에 전부 적용하고 해석했다는 측정은 아니다. 실제 채택/Undo/Redo/프로젝트 재열기/Starter·Engine 실행은 2,040셀의 연결된 혼합 모델로 확인했고, Wedge의 독립 물리 시험과 지원 범위는 [별도 기록](../../research/wedge6-native-20261207/README.md)을 따른다. CalculiX 2.24의 1,270셀/자유 내부 387절점 인장·전단도 실제 계산했다.

현재 묶음의 211회귀가 실제 Netgen·수정 Wedge 물리·GUI·기존 structured 채택을 포함해 전부 통과했다. 변경마다 같은 검사를 반복한 수치를 합산하지 않았다. 원자료 복원은 작업자가 관리하며 사용자에게 압축파일 다운로드나 수동 복구를 요구하지 않는다.

## 원본과 완료 결과 보관

DLR과 덕트의 원본, 수리 전 초기 Tet, 완성 MSH, 실제 데스크톱 결과, 독립 진단을 56개 파일로 보존했다. 모든 파일을 저장 묶음에서 다시 읽어 SHA256을 확인했다. [복원 식별자와 파일 묶음 해시](large-mesh-storage.json)에 검증한 코드 커밋과 함께 기록했으며, 사용자가 압축 파일을 내려받아 관리할 필요는 없다.
