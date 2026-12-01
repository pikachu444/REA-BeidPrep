# 실제 얇은 벽 부품의 중립면 확인

Framework가 공개한 Desktop PSU duct의 전체 STEP을 사용했습니다. 표면 Tri/Quad 비교와 분리한 자동 중립면 추출 시험입니다. 형상 수리·부품 삭제·단순화·해석 메시 생성은 하지 않았습니다.

**메모리 제한으로 중단. 전체 중립면 완성이나 해석 적용 승인을 뜻하지 않습니다.** 추출 결과 파일을 얻지 못했으며 두께·연결·방향·저장 후 재열기는 미측정입니다. 원제품의 같은 CAD 결과도 확보하지 못했습니다.

![원본 CAD와 추출 중단 상태](images/complex-midsurface/framework-psu-duct.png)

| 확인 항목 | 실제 관측 |
|---|---|
| 입력 | 원형 유지, 115면·1솔리드, STEP 단위 mm |
| 추출된 면 / 탐지된 벽 | 미확인 / 미확인 |
| 짝을 찾은 원본 면 / 전체 감사 면 | 미측정 |
| 명시된 미해결 영역 | 미측정 |
| 공유 모서리 기준 연결 성분 | 미확인 |
| 동일 방향인 두 면 공유 모서리 | 미확인 |
| 분기 접합 모서리 | 미확인; 쉘 면 방향 규칙은 별도 확인 필요 |
| 후보 두께 범위 | 미확인 |
| BREP 저장 후 재열기 | 유효성 미확인, 면적 차이 미확인 mm² |
| 전체 작업 시간 / 최대 RSS | 59.91초 / 2581.3 MiB |

짝을 찾지 못한 면의 수를 그대로 누락된 중립면 수로 읽을 수 없습니다. 유한 두께의 측면·마감면이 포함되기 때문입니다. 반대로 일부 면을 추출했다고 전체 벽의 면적·연결·두께가 보존된 것도 아닙니다. 공유 모서리 방향은 실제 위상 기준의 국부 검사이고, 좌표가 가까운 별도 면을 임의로 연결하지 않았습니다.

## 한계와 적용 판단

이 시험의 확인 대상은 CAD 추출·두께 기록·실제 위상·BREP 저장/재열기입니다. 완료된 단계만 위 표에 표시했습니다. 원본 CAD 읽기와 표시용 테셀레이션은 완료됐지만 중립면은 반환되지 않았습니다. 이 결과로 쉘 해석 모델을 구성할 수 없습니다.


### 메모리 병목 진단

위 원본 결과를 보존하고 같은 입력·동일 알고리즘에 단계 진입/종료와 RSS 기록만 추가해 1회 진단했습니다. 진단 실행 시간은 최초 성능 값에 합치지 않았습니다.

진단도 55.39초, 최대 RSS 2578.0 MiB에서 종료됐습니다.

| 완료한 단계 | 경과 시간 s | 해당 시점 RSS MiB |
|---|---:|---:|
| 원본 CAD 표시 | 0.90 | 125.8 |
| 벽 두께 표본 수집 | 4.18 | 137.3 |
| 벽 그룹 분류 | 4.22 | 137.5 |
| 마지막으로 완료된 곡면 오프셋 | 4.63 | 168.0 |

벽면을 구성하는 도중 메모리가 증가했으며 최종 접합·imprint 단계에는 도달하지 않았습니다. 초기 읽기나 두께 표본 수집의 대규모 누적으로 보이지는 않습니다. 이 첫 진단에서는 가변 곡면 피팅과 원추면 생성 내부를 따로 계측하지 않아, 어느 native 연산이 증가를 일으켰는지는 확정하지 못했습니다. 입력 축소나 설정 완화로 성공 수를 바꾸지 않았습니다.

### 짧은 후속 진단과 중복 연산 제거

같은 전체 원형에 **15초·512 MiB 제한**을 적용한 별도 진단으로 호출 위치를 좁혔습니다. 15.03초에 시간 제한으로 종료했고 최대 RSS는 **208.7 MiB**였습니다. 이번에는 가변 곡면의 중립면 적합 경로에 진입한 것을 확인했습니다. 13×13 표본 적합·교집합·형상 확인을 진행한 뒤, 21×21 표본 적합 후 교집합 계산 중 종료했습니다.

한 가지 불필요한 계산은 확인해 수정했습니다. 두 형상을 받는 `BRepAlgoAPI_Common` 생성자가 이미 교집합을 계산하는데 직후 `Build()`로 다시 계산하고 있었습니다. 첫 표본 단계에서 생성자 호출은 2.354초, 중복 호출은 2.368초였습니다. [OCCT 공식 구현](https://github.com/Open-Cascade-SAS/OCCT/blob/master/src/ModelingAlgorithms/TKBO/BRepAlgoAPI/BRepAlgoAPI_Common.cxx)과 실제 설치된 7.7.2 런타임의 동작을 대조한 뒤 두 번째 호출만 제거했습니다. 원형, 표본 수, 허용오차, 자르기에 사용하는 전체 솔리드는 그대로입니다.

변경 후 기존 곡면 제어 사례에서 독립 표본의 양쪽 면 거리 차이, 가변 두께, 관통공과 입력 면적 보존을 확인했습니다. 취소·주기면 제한·투영기 재사용을 포함한 기존 5개 검사가 완료됐습니다. 이 확인 작업은 8.44초, 최대 RSS 143.3 MiB였습니다.

**PSU duct 전체 추출의 성공이나 메모리 문제 해결을 확인한 것은 아닙니다.** 짧은 진단은 이전 메모리 급증까지 도달하지 않았고 수정 후 전체 덕트 추출도 재실행하지 않았습니다. 계측 자체의 비용이 있어 위 시간으로 전체 성능 개선율을 계산하지 않습니다. 다음 원인 확인은 더 조밀한 적합과 전체 솔리드 교집합 내부를 대상으로 하며 기존 실패 관측은 유지합니다.

[원형·수정 전후 코드·환경·호출 로그·검사 결과](https://chatgpt.com/library?file_id=libfile_fde3_f-78a09dddaa7c8191b536e49e918dcc3f_a55d9dfdc8088191b0af2ce7a63d18f8&account_id=personal)를 함께 보존했습니다. 원제품과 대안도 다시 확인했습니다. [BeidPrep 자체 평가](https://beidersim.com/validation-midsurface.html)는 가변 두께 자유곡면의 누락 한계를 밝히고, [SALOME SHAPER 문서](https://docs.salome-platform.org/latest/gui/SHAPER/addons_Features/midSurfaceFeature.html)는 큰 두 면·정형 곡면 위주의 추출과 별도 접합을 설명합니다. 따라서 이들을 그대로 교체하거나 벽 두께를 하나로 고정하는 방법을 이번 실제 부품의 해결책으로 간주하지 않았습니다.


## 기존 두께 결과 재사용

과거 [혼합 두께 결과](reconstruction/mixed-thickness-mapping-evidence.json)와 [원본 fixture](../tests/reconstruction/fixtures/thickness_fields/)를 재사용했습니다. 아래는 이번 PSU 덕트를 다시 실행한 결과가 아닙니다.

| 기존 제어 형상 | Tri / Quad 요소 수 | 매핑 두께 범위 mm | 미정 두께 요소 |
|---|---:|---:|---:|
| worker-mixed-field · tri-only | 2253 / 0 | 1.867–6.000 | 0 |
| worker-mixed-field · quad-dom | 0 / 900 | 1.881–6.000 | 0 |
| worker-field-variable_plate · tri-only | 2790 / 0 | 2.012–3.987 | 0 |
| worker-field-variable_plate · quad-dom | 0 / 1200 | 2.025–3.974 | 0 |
| worker-field-drafted_rib · tri-only | 3420 / 0 | 1.218–3.000 | 0 |
| worker-field-drafted_rib · quad-dom | 0 / 1530 | 1.239–3.000 | 0 |

기존 436건의 비교는 별도의 입력과 기준을 가진 과거 감사입니다. CONTROL에 기록된 내역은 표본 형상 일치 159, 원본 형상은 있으나 차이/오류 234, 원본 출력 형상 없음 39, 외부 420초 제한 3, 원인 미확인 SIGKILL 1입니다. 일치 159건을 전체 중립면 완성 수로 표현하거나 이번 시험과 합산하지 않습니다.

## 재현

현재 제품의 공식 CAD 런타임 설치 기능의 고정 패키지는 Python 3.10/PythonOCC 7.7.2/NumPy 1.26.4/SciPy 1.11.4입니다. 표면/Tet의 패치 Netgen 환경과 다릅니다. 본 측정 1회이며 진단은 별도로 분리했습니다. 스레드 1개, 외부 180초/2.5 GiB 제한입니다. RSS는 작업 프로세스와 자식의 합을 50 ms 간격으로 관측하며, 공유 메모리를 중복 계산할 수 있습니다. 시간에는 반환 또는 중단까지 수행한 CAD 읽기·표시용 테셀레이션·추출·감사 작업이 포함됩니다. 완료 여부는 위 표와 진단에 구분했으며 보고서 그림과 FE 메싱은 제외합니다.

```bash
python scripts/reconstruction/complex_midsurface_check.py \
  --source /path/to/framework_desktop_psu_duct_original.step --cad-python /path/to/cad/python \
  --work /path/to/midsurface-check
```

`result.json`, 단계별 JSON, `extraction/`의 원본 BREP와 NPZ, 로그를 함께 보존했습니다. 최종 추출 결과가 없어 중립면 BREP는 만들어지지 않았습니다. 같은 폴더는 `--render-only`로 그림만 다시 만들고, 코드나 조건이 바뀌면 새 작업 폴더를 사용합니다.

[측정 수치](images/complex-midsurface/measurements.json) · [공개 원본](https://github.com/FrameworkComputer/Framework-Desktop/tree/75ee2c4395f34d5d98c56f81f4930fe44aed41d0/Case) · [입력 출처·배포 조건](complex-meshing-inputs.json)
