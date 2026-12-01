# 메시 비교 작업을 중단 후 이어가기

코드만 푸시하면 실행 결과는 복구되지 않습니다. **코드·문서·진행 기록은 GitHub에, 원시 메시와 측정값은 복구 ZIP에 함께 보존합니다.** 로컬 ZIP을 만든 것만으로 백업이 끝난 것은 아닙니다. 새 세션에서 받을 수 있는 위치에 저장한 다음 그 위치를 인계 기록에 남깁니다.

앱 작업을 이어가려는 경우에는 [저장 CAD 메시 열기](saved-cad-mesh-recovery.md)를 먼저 보십시오. 완전한 후보 패키지를 **Open saved mesh…**로 열거나 보존된 `.caeprep`를 열면 됩니다. 아래는 비교 배치와 보고서를 복원하는 개발 작업 절차입니다.

## 작업 중 저장

비교 스크립트는 조건 하나가 끝날 때마다 결과 JSON을 저장합니다. 한 형상 또는 짧은 배치가 끝날 때 다음 작업을 합니다.

1. 코드·README·보고서와 현재 진행 기록을 커밋하고 기능 브랜치에 푸시합니다.
2. 아래 명령으로 원시 NPZ/MSH, 측정 JSON, 입력 목록, 실행 환경 기록을 묶습니다.
3. ZIP을 별도 지속 보관처에 저장하고, 이름·위치·완료한 형상·남은 조건을 인계 기록에 적습니다.

```bash
python scripts/reconstruction/mesh_checkpoint.py pack \
  --work surface=/path/to/surface-results \
  --work hex=/path/to/hex-results \
  --manifest /path/to/inputs/complex_inputs_v1.json \
  --catalog docs/complex-meshing-inputs.json \
  --report docs/images/complex-meshing \
  --report docs/complex-meshing-comparison.md \
  --include-inputs \
  --output /path/to/mesh-checkpoint.zip
```

아직 없는 보고서의 `--report`는 생략합니다. `--include-inputs`는 명시한 입력 CAD와 작업 폴더 안의 CAD 스냅샷도 포함합니다. 공개/사용 승인을 받은 형상에만 사용합니다. 입력을 제외해도 저장된 원형 표시·실제 요소 NPZ로 그림을 다시 만들 수 있지만, 새 계산에는 원래 CAD가 필요합니다. 공개 입력은 저장소의 `download_complex_mesh_inputs.py`와 입력 카탈로그로 다시 받습니다.

라이브러리·가상환경·실행 파일은 포함하지 않습니다. 기본 압축 전 한도는 1 GiB이며 필요할 때 `--max-mib`로 명시합니다. 같은 이름으로 다시 저장할 때도 작성 중 오류가 나면 이전 ZIP을 유지합니다. 실행 중인 파일이 변하면 저장을 중단하므로 해당 조건이 끝난 뒤 다시 묶습니다.

위 자동 비교용 `pack`의 범위와 별도로, `REA_complex_meshing_continuation_checkpoint_20261201.zip`에는 후속 개발의 완전한 후보 패키지·중립면 중간 결과·진단과 고정 실험 솔버를 보관했습니다. 현재 revision7·보관 버전6은 원시6,885파일과 원래 인덱스를 포함한6,886경로이며, v2 형식의 압축 크기는505,394,827B입니다. 원제품 실행 파일은 포함하지 않습니다. 실린더 헤드 대형 GUI/native10프레임, 브러시799,662Tet의 실제 앱검증·이전실패, 중립면 국소분할·partition02까지 포함합니다. 모든 논리 경로의 내용·권한·원인덱스를 원래 압축본과 전량 대조했고 소형 실제 복원도 확인했습니다. 큰 전체의 디스크 재복원은 하지 않았습니다. 논리 복원 용량은1.786GB이므로 기본1GiB 보호 한도를 유지한 채 이 압축본에는 `--max-mib 2048`을 명시합니다. 보관 링크는 [인계 기록](../HANDOFF.md#복구-파일)을 사용하고, v2는 아래 전용 복원 명령으로 풉니다.

후속 원자료는 별도 `REA_continuation_followup_01_20261201.zip`에 저장했습니다. 671논리파일·278.6MB를 새 폴더에 전량 복원해 내용·권한·독립 사본을 확인했으며, 압축 크기는120,898,563B입니다. 같은 v2 복원 명령을 쓰되 기본1GiB 한도 안이므로 추가 한도 옵션은 필요하지 않습니다. 내장 복구 안내에 이전 revision7의 원 CAD·완전 후보를 연결하는 상대경로 대응이 있습니다. 두 압축본은 서로 다른 새 폴더에 풀고 안내에 따라 연결하며, 기존 완료 결과를 재계산하지 않습니다.

`REA_continuation_followup_02_20261201.zip`에는 그 뒤의 섬유 제한해석·독립 검산, 중립면 경계 거리 진단과 별도 거리 기준의 저장점, Windows 복구 수정·실패/완료 기록을 보존했습니다. 압축25.23MB·389경로·복원120.2MB이며 새 폴더 전량복원과 독립 내용 대조를 마쳤습니다. 기본 한도 안에서 같은 명령으로 복원합니다. 선행v7/후속01의 입력을 내장 안내로 연결하고, 진행 중인 새 계산이나 현재 저장소 전체의 최신 사본으로 오인하지 않습니다. [각 복구 파일과 범위](../HANDOFF.md#복구-파일)에 보관 위치를 모았습니다.

## 새 세션에서 복원

```bash
python scripts/reconstruction/mesh_checkpoint.py inspect /path/to/mesh-checkpoint.zip
python scripts/reconstruction/mesh_checkpoint.py restore /path/to/mesh-checkpoint.zip \
  --destination /path/to/new-recovery
```

복원은 새 폴더에만 수행합니다.

같은 `inspect`/`restore` 명령이 **후속 개발용 continuation 압축본**도 구분해 읽습니다. 이 형식은 파일을 `original/`에 그대로 복원하고 각 파일의 크기·내용을 대조합니다. 비교용 `render/`를 만들거나 측정 당시 절대 경로·시간을 바꾸지 않습니다. 자동으로 메셔·솔버·보존 스크립트를 실행하지도 않습니다. `recovery.json`에서 형식·revision·주의사항을 확인한 뒤, `original/` 아래의 완전한 후보 폴더를 앱의 해당 열기 메뉴로 선택하거나 각 보고서의 배열 재표시 명령에 복원 위치를 지정하십시오. 과거 revision1–3의 동일한 인덱스 형식도 읽을 수 있습니다.

서로 다른 경로에 같은 바이트가 반복되는 continuation은 `compact`로 저장 형식 v2로 바꿀 수 있습니다. 파일을 삭제하거나 측정 기록을 갱신하지 않고, 동일 SHA-256의 내용만 한 번 저장합니다. 원래 `checkpoint.json`도 정확한 바이트로 보존하며 복원 시 `original/checkpoint.json`으로 나옵니다. 각 경로는 **독립된 일반 파일**로 복원되므로 한 사본을 편집해도 다른 경로는 바뀌지 않습니다. 입력 ZIP의 일반 권한 비트는 v2 인덱스와 복원된 `checkpoint.json`에 보존하며, 실제 파일에 적용하는 방식은 아래 운영체제별 계약을 따릅니다. 과거 ZIP이 보존하지 않은 원래 호스트의 실행 권한을 추정하지 않습니다.

```bash
python scripts/reconstruction/mesh_checkpoint.py compact /path/to/continuation-v1.zip \
  --output /path/to/continuation-v2.zip --max-mib 2048 --max-archive-mib 512
python scripts/reconstruction/mesh_checkpoint.py inspect /path/to/continuation-v2.zip --max-mib 2048
python scripts/reconstruction/mesh_checkpoint.py restore /path/to/continuation-v2.zip \
  --destination /path/to/new-continuation --max-mib 2048
```

`--max-mib` 기본값은 기존과 같은 1024이며, v2에서도 모든 경로를 펼친 **논리 복원 용량**에 적용합니다. 고유 내용만 합해 한도를 우회하지 않습니다. `--max-archive-mib`는 선택적인 압축 파일 크기 제한입니다. 변환은 중복 원본까지 전부 읽어 검사하고, 완성된 임시 ZIP의 모든 blob과 원래 인덱스를 다시 대조한 후 새 파일로 게시합니다. 기존 입력·출력을 덮어쓰지 않으며, 이미 v2인 입력은 검증한 뒤 바이트 그대로 새 경로에 복사합니다. 형식 v1의 기존 `pack`·`inspect`·`restore`도 계속 지원합니다. 로컬 변환 성공은 원격 보관 성공을 뜻하지 않습니다.

| 복원 환경 | 실제 파일에 적용하는 권한 |
|---|---|
| POSIX | ZIP에 기록된 일반 권한 9비트를 그대로 적용합니다. |
| Windows | 보관된 소유자 쓰기 비트가 없으면 읽기 전용 속성을 설정하고, 있으면 해제합니다. POSIX의 실행·그룹·기타 사용자 권한을 같은 의미로 적용하지 않습니다. |

v2의 `recovery.json`에는 적용한 권한 정책도 기록합니다. 소유자·ACL은 이 백업 형식에 포함되지 않습니다. Windows에서 장치 이름(`NUL`, `CON` 등), 끝의 점·공백, 대소문자 차이로 겹치는 경로는 이름을 바꾸거나 파일을 합치지 않고 복원 전에 거부합니다. 경로 길이 등 대상 파일시스템의 제한도 적용됩니다.

완성된 임시 ZIP은 쓰기 가능한 핸들로 동기화합니다. `compact`의 새 ZIP 게시에는 같은 출력 폴더 안의 하드링크가 사용되며, 이를 지원하지 않는 파일시스템에서는 오류로 끝나고 원본은 유지됩니다. 복원 중 실패하거나 취소되면, 이미 읽기 전용으로 만든 파일도 **이번 복원의 임시 폴더 안에서만** 해제·정리합니다. 기존 사용자 파일의 권한은 바꾸지 않습니다. 권한·동기화 동작은 Python의 [`chmod`](https://docs.python.org/3.12/library/os.html#os.chmod)·[`fsync`](https://docs.python.org/3.12/library/os.html#os.fsync) 및 Windows의 [파일 동기화 조건](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-flushfilebuffers)을 따릅니다.

Windows PowerShell에서도 각 명령을 한 줄로 실행할 수 있습니다.

```powershell
python scripts/reconstruction/mesh_checkpoint.py compact "C:\REA\continuation-v1.zip" --output "C:\REA\continuation-v2.zip" --max-mib 2048 --max-archive-mib 512
python scripts/reconstruction/mesh_checkpoint.py inspect "C:\REA\continuation-v2.zip" --max-mib 2048
python scripts/reconstruction/mesh_checkpoint.py restore "C:\REA\continuation-v2.zip" --destination "C:\REA\new-recovery" --max-mib 2048
```

Linux에서는 실제 파일의 변환·복원과 실패 정리를 확인했습니다. `prep-tests.yml`의 `document` 작업은 Linux/Windows 양쪽에서 소형 CLI 왕복, 원본·독립 사본 보존, 운영체제별 실제 권한, 쓰기 가능한 동기화 핸들과 실패 정리를 실행하고 `checkpoint-results-<OS>`에 결과를 보관하도록 구성했습니다. Windows 실행 결과는 해당 CI 기록으로 확인해야 하며, Linux 통과나 이 백업 검사만으로 Windows 전체 앱·CAD·솔버 검증을 완료 처리하지 않습니다. 기존 대형 v2 ZIP은 이번 호환 수정으로 다시 작성하지 않았습니다.

실제 revision4를 새 폴더에 복원해3,822개 파일을 전량 확인했습니다. 복원된 V6 Tet/Hex 배열만으로 절단 그림과 품질 분포를 다시 만들었고, 기존 두 PNG와 파일 내용이 같았습니다. 이 확인에서 CAD 메싱·Tet→Hex 변환·솔버 계산은 실행하지 않았습니다.

```bash
python scripts/reconstruction/mesh_checkpoint.py inspect /path/to/REA_complex_meshing_continuation_checkpoint_20261201.zip --max-mib 2048
python scripts/reconstruction/mesh_checkpoint.py restore \
  /path/to/REA_complex_meshing_continuation_checkpoint_20261201.zip \
  --destination /path/to/new-continuation --max-mib 2048
```

실험 솔버를 다시 선택할 때는 복원한 `opencourant-pyramid-native/exec`와 `hm_cfg_files`, `extlib/hm_reader/linux64`, `extlib/h3d/lib/linux64`, `experimental-solver-runtime/lib`를 사용합니다. 실행 권한과 라이브러리 검색 경로는 해당 OS에서 명시적으로 설정하며, 기존 설치 솔버를 덮어쓰지 않습니다. 소스·조건·제약은 [실험 솔버 재개 안내](research/pyramid5-native-20261201/README.md)를 따릅니다.

Linux에서 복원한 실험 바이너리를 사용할 때는 앱을 시작할 같은 터미널에서 다음과 같이 준비합니다. 첫 경로를 실제 복원 위치로 바꾸십시오.

```bash
REA_CHECKPOINT_ORIGINAL=/path/to/new-continuation/original
REA_CHECKPOINT_SOLVER="$REA_CHECKPOINT_ORIGINAL/opencourant-pyramid-native"
export LD_LIBRARY_PATH="$REA_CHECKPOINT_ORIGINAL/experimental-solver-runtime/lib:$REA_CHECKPOINT_SOLVER/extlib/hm_reader/linux64:$REA_CHECKPOINT_SOLVER/extlib/h3d/lib/linux64"
export OPENCOURANT_PATH="$REA_CHECKPOINT_SOLVER"
export RAD_CFG_PATH="$REA_CHECKPOINT_SOLVER/hm_cfg_files"
export RAD_H3D_PATH="$REA_CHECKPOINT_SOLVER/extlib/h3d/lib/linux64"
export OMP_NUM_THREADS=1
export OMP_STACKSIZE=400m
chmod u+x "$REA_CHECKPOINT_SOLVER/exec/starter_linux64_gf_db" \
  "$REA_CHECKPOINT_SOLVER/exec/engine_linux64_gf_db"
ldd "$REA_CHECKPOINT_SOLVER/exec/starter_linux64_gf_db"
ldd "$REA_CHECKPOINT_SOLVER/exec/engine_linux64_gf_db"
```

두 `ldd` 출력에서 누락된 라이브러리가 없어야 하며, 보존한 라이브러리가 복원 위치에서 읽히는지 확인합니다. 이 바이너리는 빌드 당시의 절대 `RPATH`를 포함하므로 **옛 빌드 폴더가 남아 있으면 `LD_LIBRARY_PATH`보다 먼저 읽힐 수 있습니다.** 복원본 확인을 위해 기존 폴더를 삭제하거나 바이너리를 고치지 마십시오. 실제 이식 확인은 별도 프로세스의 mount namespace에서 옛 solver·toolchain 경로만 가렸습니다. 호스트 파일과 바이너리 내용은 그대로 유지했습니다.

이 조건에서 복원된 Starter와 Engine으로 기존 Hex/Pyramid/Tet 혼합 3요소 입력을 그대로 실행해 둘 다 정상 종료했습니다(0.93초·0.17초). 이는 복원 실행 파일·설정·공유 라이브러리의 독립 실행 확인이며, 새 환경에서 모든 물리 검증을 다시 수행했다는 뜻은 아닙니다. 앱의 실험 프로필에는 위 `exec/` 안의 두 실행 파일을 함께 선택합니다.

다음 표의 `render/`와 자동 `render_command`는 일반 **비교용 pack 형식**에 해당합니다.

| 복원 내용 | 용도 |
|---|---|
| `original/` | 측정 당시 파일을 그대로 보존한 원본 |
| `render/` | 원시 배열·입력 경로만 현재 위치에 맞춘 재표시 사본 |
| `recovery.json` | 완료·중단·누락 조건과 바로 실행할 재렌더 명령 |
| `checkpoint.json` | 보관한 파일·원래 경로·내용 대응표 |

`recovery.json`의 `render_command`를 저장소 루트에서 실행하면 메시 계산 없이 그림과 보고서를 다시 만듭니다. 원래 측정 환경·실행 시각·소요 시간·실행 서명은 새 PC의 값으로 바꾸지 않습니다. `original/`과 `render/`에서 새 메시 계산을 실행하지 마십시오.

## 필요한 조건만 다시 실행

`missing_cases`에 있는 조건만 **새 작업 폴더**에 실행합니다. 표면/Tet 비교는 `--models`와 `--methods`, Hex 비교는 `--models`와 `--methods`로 대상을 고를 수 있습니다. 같은 형상에서 빠진 방법끼리 묶으면 됩니다.

새 계산 전에 선택한 Netgen 인터프리터에 `scripts/reconstruction/netgen-edge-parameters/requirements.txt`의 의존성을 설치하고 native reconstruction 라이브러리를 빌드합니다. 앱의 Python에만 SciPy가 있어서는 안 됩니다. 표면/Tet 비교는 실제 선택된 런타임의 `scipy.spatial`, Quad/Tet/Surface native 모듈·심볼, Netgen CAD 모듈을 먼저 확인하며 실패하면 해당 조건을 시작하지 않습니다. 실행 기록에는 실제 NumPy·SciPy·Netgen·OCCT 버전과 native 바이너리의 경로·내용 서명을 남깁니다.

```bash
python scripts/reconstruction/complex_mesh_comparison.py \
  --manifest /path/to/current-inputs/complex_inputs_v1.json \
  --work-directory /path/to/new-surface-batch \
  --models MODEL_ID --methods tri tet --no-render

python scripts/reconstruction/complex_hex_comparison.py \
  --manifest /path/to/current-inputs/complex_inputs_v1.json \
  --work-directory /path/to/new-hex-batch \
  --models MODEL_ID --methods prepared_hex revolved_hex hybrid_hex
```

**실패·시간초과·형상 조건 불충족은 완료된 관측입니다.** 중단된 조건이나 결과 배열이 없는 조건과 구분하고 무조건 재실행하지 않습니다. 기본 누락 목록은 입력 목록의 각 형상에 대해 원형 표시 1건, 표면/Tet 6조건, Hex 3조건을 확인합니다. 원형 표시를 메시 생성 성공 건수에 합산하지 않습니다. 최적화나 결함 수정 후의 재시험은 별도 배치로 남깁니다.

전체 조립체처럼 비교 옵션이 다른 경우에는 별도 압축본을 만들고 입력 목록의 각 모델에 `expected_methods`를 명시합니다. 예: `["source", "tri", "tet", "hybrid_assembly", "hybrid_assembly_tet_fallback"]`. 지정한 조건만 누락 여부를 확인하며, 일반 9옵션 보고서를 자동으로 적용하지 않습니다. 해당 비교 도구의 `--render-only` 명령으로 저장된 관측을 표시합니다.

마지막 보고서를 만들 때 기존 복원 폴더와 새 배치를 `--additional-work-directory`와 `--hex-results`로 함께 지정합니다. 수정 전후 비교는 `--supplemental-work-directory`를 사용합니다. 실행 환경이 다른 배치를 같은 반복 측정으로 합치지 않습니다. 현재 실행 스크립트가 입력·코드·실행 환경의 변경을 거절하면 원래 서명을 고쳐 우회하지 말고 새 배치를 만듭니다.

수정 후 추가 관측을 압축할 때는 `pack --supplemental-work fixed=/path/to/postfix-batch`로 지정합니다. 복원 명령에도 별도 추가 관측으로 남으므로 수정 전 90조건 표를 덮어쓰지 않습니다.
