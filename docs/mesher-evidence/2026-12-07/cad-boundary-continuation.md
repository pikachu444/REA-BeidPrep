# 남은 CAD의 경계 수리와 계산 재개

이 기록은 12월 7일 후속 연구의 실제 완료 단계를 구분한다. 아래 부분 후보를 전체 혼합 메시 합격이나 제품의 기본 자동 동작으로 표시하지 않는다. 완성된 Turbo1·DLR·덕트는 [전체 메시 확인](large-mesh-continuation.md), 명시 공차 Turbo2는 [자동 수리 결과](turbo2-tolerance-continuation.md)를 따른다.

## 최신 완료 단계 · 12월 7일 17:13 KST

| 입력 | 추가 개선 | 현재 판정 |
|---|---|---|
| Tire | 원 CAD 위 수리875,503 Tet 미달0, 전체8,755,030 혼합 요소 검사 및 독립 제품 재열기 통과 | 전체 혼합 합격. 원형 변경 없음, 선형 근사 변경. GUI 기본 자동 최적화 전체와 대형 솔버는 후속 |
| S9 | 원곡선·면 공동 이동과 내부 연결 수리130→103→101.17,335 Tet의 전체 원 CAD·저장 감사 통과, SICN 미달46 | 품질 미달101. 새 내부 연결 후보473/후처리390은 열등해 채택하지 않음 |
| Dust | 전체890면847,828 Tri의 고정 facet 필요 상계와 낮은 facet 공동 품질 탐색 통과. 같은 외피를 유지한2,845,929 Tet 생성·저장 | 실제 품질 미달190,216. 거의 평면인 경계 공동과 유향 접속 수정 중. 전체 Tet·혼합 미승인 |
| Mount | 폭 기반 원곡선 분할과 face30 trim 재투영.1,578,282 Tri의 facet 미달39→34→33, face30 반대 법선 제거 |25/37/211 반대 법선과 경계/지지면 문제 남음. trim 표현 후보이며 원 STEP exact 합격 아님 |
| Brush | 명시 .02mm 후보에서3개 면 제거, 단일 valid solid·BREP 재열기, 변경 patch 표본 최대 .00788503mm |10개 급각이 남음. 전체 메시 합격 아님 |

[Tire 전체 결과](tire-whole-mixed-completion.md)와 [PR #20의266개 통합 검사](cad-quality-completion-regressions.json)는 이미 완료됐다. 후속은 [완료 파일 검사 재개](../../pyramid-free-audit-resume.md)와 [모서리별 품질 조건](../../research/tet-corner-constraints.md)이며, [142개 고유 검사와 실제 seed 원값](smooth-audit-recovery-regressions.json)을 확인했다. Duct6→0·Turbo2 69→0의 새 seed 회귀는 명시 공차를 사용했고 전체 혼합 메시를 다시 생성하지 않았다.

완료 자료는 [6차](cad-incremental6-storage.json)의 Dust joint0 외피·Mount34, [7차](cad-incremental7-storage.json)의 Mount33·S9 감사/대안 비교·최적화 회귀, [8차](cad-incremental8-storage.json)의 Dust 미승인 원 체적·진단·일반 검사 재개 및 통합 검사에 보존했다. [5차](cad-incremental5-storage.json)에 저장한 Tire 완성 파일도 유지한다. 각 보관본 이후 진행 중인 후보를 이미 보관한 것으로 표시하지 않는다.

[곡선 등록 순서의 재현과 수정](../../research/periodic-curve-restart.md), [155개 통합 검사와 실제 모델 원값](periodic-curve-regressions.json)을 함께 따른다. 원곡선 분할을 보강한 뒤 새 점을 뒤에 덧붙이는 방식은 같은 좌표·연결에서도 주기 면 생성에 실패했다. 고유 parameter 순서로 등록하고 원곡선·비대상 면·저장 재열기를 대조해 해소했다.

Tire의 station 이동은 원곡선에서 벗어나는 이동이 아니다. 예를 들어66→50 후보의 원curve/trimmed-face 거리는2.01e-13mm 이하였지만, 바뀐 선분·삼각형의 곡면 근사는 달라진다. 이후 원 CAD 체적 기준은 원본 analytic surface의 적응 Gauss 적분(Eps1e-10)으로 다시 대조했고 Netgen 값과 상대7.9e-12만 달랐다. 큰 coarse 적분 차이를 원본 변경으로 오인하지 않았다.

S9의111개 저장본에서는 원 CAD 체적 오차가174개 기준0.3529435%에서0.3448769%로 줄었다. 반면 변경421 Tri의 CAD 표본 최대거리는1.40997→2.20726mm, RMS는0.14657→0.16109mm로 증가했다. 전체 coarse 표면의 기존 최대2.56203mm는 같았다. 모든 지표가 개선됐다고 표시하지 않는다. parameter 저장 때의0.4ULP 덧셈 오차는 산술 범위에서만 처리했고, 원 CAD 공차나 Tet의0.025/0.08 품질 기준은 바꾸지 않았다.

PR #18로 main에 반영된 [원호 분할·물리 길이 chart 연구 도구](../../research/local-cad-surface-repair.md)는 복구 가능한 입력/출력과 명시 프로필로 실행한다. 제품의 기본 자동 경로나 Windows 실증으로 확대하지 않는다. 앞선 면별 저장·재개 도구는 PR #17 최종 head의 원격 검사12개를 통과해 main에 반영됐다.

[세 번째 증분 보관](cad-incremental3-storage.json)은399개 파일의 Tire16/S9 103/Dust32/Mount84 및 앞선 의존성을 보존한다. 최신 Tire12/Dust2/Mount55 후보는 다음 저장분으로 구분한다. Tire16의 선형 경계 변경 메타데이터는 [정정 기록](tire-linear-boundary-metadata-correction.json)과 [별도 정정본](tire-metadata-correction-storage.json)을 적용한다. 원본 CAD와 수치 배열은 바뀌지 않았다.

## 이전 완료 단계: 타이어와 S9

| 입력 | 완료한 변경 | 실제 체적 결과 | 남은 일 |
|---|---|---|---|
| Tire | 원 CAD 72곡선의 분할점을 공동 조정. 원래 2,734면·7,688곡선·5,070꼭짓점 유지. 265,108 Tri의 고정 facet 상한 미달 0, 낮은 133개 facet에서 SJ/SICN 동시 apex 수치 검사 통과 | Netgen 874,149 Tet의 미달 164개를 내부 이동·ring·face 교환으로 96개까지 감소 | 실제 곡선 간격이 만드는 남은 all-boundary Tet를 원 CAD 위에서 국소 분할. 수치 apex 존재는 전체 양질 Tet망의 존재 증명이 아님 |
| S9 | 원 CAD 27면·75곡선·50꼭짓점, 2,642 Tri 유지. 원 면 위의 UV 조정과 내부 이동·교환·내부점 제거 | 17,372 Tet의 미달을 174개까지 감소. 1,267개 곡선/면 parameter를 실제 MSH 저장·재열기로 보존 | 이후 원 면의 66개 절점과 내부점을 공동 조정해 137개까지 감소. 원 vertex·곡선점 고정, 전체 CAD 소속·법선·trimmed 거리·정확 float 외피 교차 검사를 다시 통과. 전체 체적 합격은 아직 아님 |

Tire의 새 곡선점은 원 CAD 평가값과 최대 2.07e-13 mm 잔차로 일치한다. 고정한 외피에 HXT를 적용한 별도 후보는 541,271 Tet/미달 399개로, 요소 수가 작다는 이유로 품질이 더 좋은 Netgen 후보를 대체하지 않았다. 내부 부분 교환은 cavity 밖을 보존하고 cavity의 미달 수 비증가·최소 정규화 품질 증가·양의 체적·유향 경계·중복/소속 검사를 요구한다. 일부 교환은 cavity 안의 기존 합격 Tet도 다시 연결하므로 모든 옛 합격 Tet를 개별적으로 유지했다고 표현하지 않는다.

S9의 174개 재개본은 원 curve/vertex 좌표 이동 0, 원 trimmed face 거리 최대 4.399e-8 mm로 원 CAD 공차 1e-7 mm 이하다. 137개 후보의 선형 메시 체적 변화는 -0.00011617 mm³, 약 -4.995e-11 상대값으로 명시 수치 예산 5e-11 안이다. 완전 동일 체적이라고 표시하지 않는다. 두 상태는 다른 경로에 저장했다.

[증분 보관 식별자](cad-incremental-storage.json)는 Tire 96개와 S9 174개 완료 상태, 재현 코드·원 CAD 감사·대안 실패 기록을 포함한다. 이 보관본에 나중의 S9 137개 상태가 포함됐다고 해석하지 않는다. 원 CAD와 이전 입력 중 중복은 [앞선 보관본](remaining-cad-storage.json)에 SHA로 연결했다. 전체 256개 항목과 압축본을 다시 읽어 SHA256을 검산했다. 제품 코드 사본은 보관본에 복제하지 않고 Git에 유지한다.

## Brush: 원래 경계와 품질 기준의 충돌

원 STEP만 다시 읽는 독립 검사에서 평면의 두 직선이 이루는 볼록 모서리 **12곳**을 확인했다. 면에 실제로 속한 두 incident curve, 동일 원 CAD vertex, Line의 일정 미분, Plane의 affine UV 역변환, 세 반경의 안/밖 표본을 함께 확인했다. 원각은 0.0870895178°–0.2257442032°이고 삼각형의 corner SJ 상한은 0.00151999824–0.00393996942로, 유지한 하한 0.025보다 작다.

원래 평면과 두 직선 경계를 보존하는 삼각형이 그 볼록 꼭짓점에서 이루는 각을 θ, 원각을 α라 하면 0 < θ ≤ α < 90°다. 그 Tri에 인접한 Tet의 세 모서리 벡터 e₁, e₂, e₃에 대해

\[
SJ = \frac{|\det(e_1,e_2,e_3)|}{\|e_1\|\|e_2\|\|e_3\|}
\le \sin\theta \le \sin\alpha < 0.025.
\]

따라서 원래 CAD 면/직선 분할을 그대로 따르는 conforming Tri3/Tet4 seed와 이 품질 하한은 해당 모서리에서 동시에 만족하지 못한다. 정확한 같은 직선의 분할 수를 늘려도 α는 변하지 않는다. 이것은 이 경계 계약의 제약이며 모든 메시 표현이 불가능하다는 뜻은 아니다. 명시 형상 공차나 별도 virtual topology는 다른 표현/소속 계약과 전체 검산이 필요하다. 원형 성공 수를 늘리거나 품질 하한을 낮추지 않았다.

원래 curve 양쪽 면의 중간점 법선도 별도로 조사했다. 관측한 작은 법선 각은 83.680969°–90°여서 같은 평면의 불필요한 분할선을 간단히 지우는 경우가 아니었다. 이 관측만으로 가능한 모든 형상 준비 방법을 배제하지 않는다.

검사는 부동소수점 CAD 연산을 사용하며 symbolic interval proof가 아니다. Plane의 affine UV에서 표본 XYZ를 다시 평가한 최대 잔차는 5.74e-13 mm 이하다. 이전 역투영 API가 trim 바깥 점을 경계 쪽으로 제한해 보수적으로 9개만 확인했던 기록을 v5의 12개 검사로 대체했다. 원 CAD·standalone 재현 코드·후보 ID·12개 전체 감사는 증분 보관본의 `brush-original-corner`에 있다. 원본에서의 독립 재현은 약 2.13초·121.6MiB였다.

## Mount: trim 표현을 고친 별도 후보

원 CAD의 pcurve 재투영만으로는 음의 면적과 유효성 문제가 남았다. 그 후보에 공유 context의 wire/face ShapeFix를 적용하자 1,729면의 면적이 모두 양수이고 BRep 유효성이 통과했다. 원 CAD 꼭짓점 좌표는 모두 같고, 같은 surface UV의 9개 표본 및 비퇴화 curve의 정규화 parameter 17개 표본도 각각 최대 2.93e-14 mm, 5.69e-14 mm 차이였다. 표본 검사이며 연속 최대 거리 보증은 아니다.

edge는 4,133→4,134개다. 추가된 한 개는 face 37의 퇴화 pole edge이며, 퇴화 edge가 155→156개로 바뀌었다. 비퇴화 curve의 endpoint/type 그룹·개수와 모든 비교 표본은 유지됐다. trim 표현과 체적이 달라졌으므로 `representation_candidate`로 보존하며 원형 합격으로 처리하지 않는다. face 226의 엄격한 wire closure와 일부 pcurve 간격도 추가 확인 대상이다.

h=3 mm, curvature=6, 2D algorithm=2에서 완성한 1D MSH를 저장했다. 전체 2D 호출은 약 1,110/1,729면을 진행한 뒤 자기 180초 alarm으로 종료했다. 그때까지의 전체 2D는 완성 파일로 저장되지 않았으므로 완료했다고 세지 않는다. 보존한 1D부터 작은 면 묶음으로 다시 진행하며, 같은 긴 전체 2D 호출을 반복하지 않는다.

## 중단 보호와 후속 코드

PR #16의 생성/Netgen/재열기 worker 자체 시간·메모리 보호는 기본 브랜치에 반영됐고 최종 원격 12개 검사가 통과했다. 실제 SDK 초기화 후 기한 종료와 부모 SIGKILL 뒤 자식·손자 종료의 범위는 [worker 보호 검증](../../research/mesh-worker-lifetime.md)을 따른다.

[작은 면 묶음으로 재개하는 연구 CLI](../../research/staged-gmsh-surfaces.md)는 별도 후속 구현이다. 원 CAD/입력 MSH/설정/domain을 연결하고, 원 0D/1D와 비대상 유향 삼각형을 보존한 단계만 저장한다. 큰 회전 체크포인트를 소비 입력으로 직접 쓰지 않으며 별도 export로 고정한다. 실제 cylinder CAD 종단과 중단/재개를 합친 93개 검사가 통과했다. Dust의 160면 저장 뒤 느린 164면에서 자체 기한 종료와 다른 면 선택 재개, Mount의 256면 저장과 퇴화 곡선 분할 후 국소 3면 복구도 확인했다. 최종 head `257d6e5`에서 원격 검사12개가 통과했고 PR #17로 main에 반영됐다. 단계 재개 기능은 전체 표면의 폐합이나 체적 품질 합격을 대신하지 않는다.
