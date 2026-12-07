# 국소 크기장을 보존하는 표면 계산 재개

MSH 파일은 원 CAD 위의 절점·요소·parameter를 보존하지만, 생성에 사용한 Gmsh background field를 저장하지 않는다. 이전 재개 경로에서는 같은 MSH와 전역 크기 옵션을 사용해도 국소 크기장이 사라져 이미 개선한 면이 다시 거칠어질 수 있었다.

`scripts/research/gmsh_size_fields.py`는 이 설정을 별도 JSON으로 보존한다. `rea.gmsh-size-fields.v1` 계획은 원 CAD SHA256, CAD domain 지문, 여섯 크기 옵션과 유한 개의 점/곡선 거리 규칙을 묶는다. 면별 배치, 원곡선 등록 순서 복구, 물리 길이 chart, 원호 재분할은 이 계획을 producer lineage와 함께 전달한다. 재개 프로세스는 전역 옵션을 먼저 복원하고 같은 규칙으로 native field를 다시 만든다.

## 검증과 제한

같은 원 CAD·저장 1D 입력·크기 옵션에서 field를 복원한 새 프로세스의 표면은 기준 184 Tri와 **전체 지문이 일치**했다. field를 명시적으로 제외한 비교는 48 Tri였다. 세 실행의 0D/1D는 같았다. 실제 batch export → 새 init/resume, curve-order → chart → batch, circle repartition → batch 경로를 검사했다. [원값과 실행 경로](../mesher-evidence/2026-12-07/size-field-continuation-regressions.json)를 따른다.

규칙은 `point_distance` 또는 `curve_distance`만 지원한다. 동일 ID의 교체는 `replace_ids`에 명시해야 하며, 나머지 기존 규칙은 남는다. 원 CAD·domain·크기 옵션·계획 digest가 다르거나 규칙이 누락되면 계산 전에 거절한다. 임의 native expression이나 숨은 전역 field 상태를 추측해서 가져오지 않는다. 설치는 새 model에서 실행하며 도중 오류가 나면 이번에 만든 모든 field를 정리한다.

`gmsh_curve_order.py --curve-plan`은 `rea.gmsh-size-field-update.v1`을 받아 규칙을 추가하거나 명시적으로 교체한다. 입력 MSH와 원 CAD의 SHA가 모두 맞아야 한다. 기존 곡선 계획의 `curve`, `limit_mm`, `new_intervals` 형식도 읽되, 정확한 계획 파일 SHA를 규칙 ID에 포함한다. 모든 재개 결과는 실제 적용 계획과 digest를 저장한다.

물리 길이 chart는 원 CAD model의 계획을 보존한다. 임시 평면 chart로 원 CAD의 거리장을 임의 변환하지 않는다. chart 자체의 크기 프로필은 별도로 기록한다. 곡선 거리 field의 sampling은 연속 거리 보증이 아니며, 요청한 최대 크기도 모든 생성 edge 길이의 엄격한 상한이라고 표시하지 않는다. 원래 계산의 숨은 native 난수 상태까지 복원한다는 주장도 하지 않는다. 재현 비교는 같은 저장 입력에서 시작한 새 프로세스끼리 수행했다.

큰 Dust 입력에서는 기존 61개 규칙을 동일하게 설치한 private 재개와 공통 CLI의 결과 MSH SHA가 같았다. 이는 설정 전달과 저장 재열기의 검증이며, Dust 전체 체적·혼합 메시의 품질 합격을 뜻하지 않는다.
