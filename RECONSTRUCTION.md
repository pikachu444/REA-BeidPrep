# BeidPrep 기능 전체 재현 작업

사용자의 원래 발언 12건은 [회수한 지시와 적용 기준](docs/recovered-user-instructions.md)에 연결했다. 아래 버전·에디션·기능 목록은 전체 기능 요청을 상세화한 조사 기준이며 사용자 원문의 직접 인용이 아니다. 현재 사용자 지시와 원문이 과거 계획보다 우선한다.

대상은 BeidPrep 2.0.1-beta의 Free/Pro/Pro+ 전체 문서화 기능이다. 현재 상태는 **진행 중, 전체 완료 아님**이다. 일부 구현·도구 실행·복원된 코드 목록·단순 예제 성공을 전체 완료로 처리하지 않는다.

기존 CAELab Prep에서 사용자의 다른 작업과 섞이지 않도록 복사한 독립 로컬 저장소이며 현재 사용자가 지정한 `pikachu444/REA-BeidPrep` 저장소에 반영한다. 기존 CAELab Prep 저장소 main과 다른 브랜치는 변경하지 않는다.

- 요구 및 판정 규칙: `docs/reconstruction/CONTROL.json`
- 기존 저장소 영향 감사: `docs/reconstruction/original-repository-audit.json`
- 원본 알고리즘 분석 자료와 복원 원문은 별도 비공개 분석 작업 경로에 둔다. 제품 코드에는 원문을 그대로 복사하지 않는다.
- 재현 구현은 기능·알고리즘 계약을 바탕으로 작성하고 기존 기능·성능 상한을 임의로 줄이지 않는다.
- Wine/Windows UI와 원제품 성능은 실제 실행 성공 전까지 미검증이다.
