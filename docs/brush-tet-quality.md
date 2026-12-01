# 고정 CAD 경계를 유지하는 Tet 품질 개선

2026-12-01, 제품 코드 `aedc48e`. 원래 CAD 면이나 요소를 버리지 않고 Netgen의 내부 절점 이동·면 교환을 한 차례 더 수행한다. 기존 검사 지표와 경고 기준 `q < 0.2`는 그대로다. 양의 체적이나 경고 수 감소는 해석 적합성의 인증이 아니다.

## 구현과 근거

Netgen `96e5682f6ea43ba77ba3bb2ae4bb4bd1791f506e`의 `OptimizeVolumeMesh`를 `optimize3d="ms", optsteps3d=3`으로 호출한다. `m`은 내부 절점을 움직이고 `s`는 내부 면을 교환한다. 같은 native 호출은 먼저 badness가 큰 요소에 제한된 면 교환을 수행하므로 “3회”는 전체 native 호출을 세 번 반복한다는 뜻이 아니다. 신규 전체 메싱이나 `c/d/D/t` 분할·병합 전략은 추가하지 않는다.

- [공식 개발자 설명](https://forum.ngsolve.org/t/mesh-smoothing/2650): Python API와 내부 최적화, 고정 표면의 취급.
- [고정 소스의 연산 선택·실행](https://github.com/NGSolve/netgen/blob/96e5682f6ea43ba77ba3bb2ae4bb4bd1791f506e/libsrc/meshing/meshfunc.cpp#L695): `OptimizeVolume`, `m/s`, `RegionTaskManager(mp.nthreads)`.
- [내부 절점과 localH 사용](https://github.com/NGSolve/netgen/blob/96e5682f6ea43ba77ba3bb2ae4bb4bd1791f506e/libsrc/meshing/smoothing3.cpp#L1195).
- [Mesh 복사 구현](https://github.com/NGSolve/netgen/blob/96e5682f6ea43ba77ba3bb2ae4bb4bd1791f506e/libsrc/meshing/meshclass.cpp#L344): `localH`를 복사하지 않으므로 제품은 **원래 생성된 native 객체**에서 최적화한다. 원본 NumPy 배열·UV를 따로 보존한다.

후보는 고정 표면·CAD edge의 연결과 소유 ID, 모든 고정 절점 좌표, 절점 수, CAD body 수를 유지해야 한다. 각 body의 모든 Tet가 양의 체적이어야 하며, 내부 공유면 방향이 반대이고 비다양체 면이 없어야 한다. body별 원래 oriented skin과 체적도 대조한다. body별 최저 `q`, 경고 수, 부족량 `sum(max(0, .2-q))`가 어느 하나라도 악화되면 **원래 배열과 UV를 반환**한다. 아무 개선도 없거나 native 예외가 발생한 경우도 동일하다. 표면 행 순서·방향·UV·경계 seed는 원래 값을 출력한다.

호출은 기존 작업 프로세스·취소·시간·메모리 한도 안에서 수행한다. CAD 생성과 추가 최적화에 요청 `threads`를 `facethreads`와 `nthreads` 모두에 전달한다. 이전 CAD worker는 `facethreads`만 지정했다. 과거 측정의 요청값 1을 실제 volume thread 수 관측으로 해석하지 않는다.

## 고정 외피의 한계와 내부 배치의 구분

검사 지표는 정규 Tet에서 1이 되는

\[
q=\sqrt{3/2}\,h_{\min}/L_{\max}
\]

이다. 고정 삼각 facet의 면적이 \(A_f\), 최장변이 \(L_f\)이면, 이를 유지하는 모든 incident Tet에 다음 필요 상한이 성립한다.

\[
q \leq \sqrt{3/2}\,2A_f/L_f^2.
\]

facet의 최장변에 마주 보는 꼭짓점의 Tet 높이는 그 변을 포함하는 반대편 Tet 평면까지의 거리다. 이는 같은 변까지의 삼각형 높이보다 클 수 없고, Tet 최장변은 facet 최장변보다 작을 수 없다. **현재 facet을 그대로 유지할 때의 상한이며, CAD 자체가 다른 삼각분할에서도 개선 불가능하다는 증명은 아니다.**

저장된 브러시 하우징은 1,873 CAD 면·1 body·171,064 절점·799,662 Tet·173,316 외피 삼각형이다. `q<.2` 31,794개 중 7,541개가 위 상한이 .2보다 작은 고정 facet에 접한다. 고정 surface node가 하나도 없는 내부 Tet도 4,653개가 낮은 품질이다. 두 원인을 같은 문제로 취급하면 안 된다.

원본 OCC 형상 읽기에서도 얇은 특징을 확인했다. 제한 facet이 있는 384 CAD 면 중 313면은 `2*area/perimeter < .5 mm`다. 예를 들어 면1190의 평균폭은 .008997 mm이고 실제 비인접 경계 edge 사이는 .009 mm다. 면1655는 평균폭이 2.077 mm여도 국부 edge 간격 .010 mm가 있다. 이 값들은 국부 크기나 경계 재분할의 필요성을 보여주지만, 현재 추가 최적화는 이 고정 경계를 바꾸지 않는다. CAD tangent 각도만으로 내각·불가피한 요소 품질을 단정하지 않았다.

## 저장 배열로 한 진단과 실제 제품 검증의 구분

원래 native `localH`는 저장 패키지에 없다. 아래 **저장망 진단**은 `CalcLocalH(.3,1)`로 외피에서 크기장을 다시 만들었으며, 원 generation 직후의 제품 경로와 같다고 주장하지 않는다. CAD와 표면·체적 메시를 다시 만들지 않았다.

| 진단 | 이전 | 내부 `ms` 추가 후 |
|---|---:|---:|
| 최악 내부 영역 cavity / `q<.2` | 264 | 219 |
| 경계 절점1개 seed cavity / `q<.2` | 328 | 261 |
| 경계 절점4개·facet상한 비제한 seed cavity / `q<.2` | 40 | 37 |
| 고정 facet상한 제한 seed cavity / `q<.2` | 71 | 45 |
| 저장 전체망 Tet 수 | 799,662 | 746,328 |
| 저장 전체망 `q<.2` | 31,794 | 17,437 |
| 저장 전체망 최소 `q` | 0.00001729436 | 0.00005178062 |

cavity는 seed 주변 세 겹의 원래 Tet를 추출하고 절단 외피까지 고정했다. 전체망은 171,064 절점, 173,316 외피 facet·원 CAD 소유 ID·모든 외피 좌표를 정확히 유지했다. 양의 체적 전량, 중복 Tet·내부 공유면 방향충돌·비다양체 면은 0이며, 체적 합 138699.78861051172 mm³는 전후 같다. 요소 수 감소는 체적을 유지하는 내부 위상 교환 결과다.

저장 전체망 native 진단·배열 보존은 24.93초·최대359.76 MiB였다. 이후 품질 집계에서 진단 환경의 자체 라이브러리 경로가 빠져 프로세스는 실패 종료했다. 이미 저장된 후보를 재사용해 9.52초·최대565.23 MiB의 수치 검사만 재개했으며 optimizer는 다시 실행하지 않았다. 실패 로그와 수정한 검사 스크립트를 함께 보존했다.

제품 소형 회귀는 18개 통과했다. 실제 native star mesh에서 원래 `localH` 객체를 유지하면서 낮은 품질 3개가 0개로 줄었다. 고정 경계 이동·면 소유 변조·누락 Tet·역전·중복·같은 체적의 body 소유 교환·최소 품질 악화를 거부하며, 거부 시 원 배열·UV가 유지된다. 실제 얇은 CAD는 개선할 수 없으면 기존 경고를 유지한다. 큰 원 CAD에서의 제품 실행은 이 저장망 진단과 별도 배치로 기록한다.

## 재현과 원자료

`scripts/reconstruction/probe_cad_volume_quality.py`는 실제 `mesh_cad` API와 worker에 읽기 계측을 추가한다. 최적화 전 배열, 원래 `localH` 객체 유지, 요청·보고서·원본/제품 해시, 프로세스별 thread CPU 시간, 20 ms 간격의 트리 RSS를 보존한다. 새 폴더만 사용하며 실패를 덮어쓰지 않는다.

```bash
python scripts/reconstruction/probe_cad_volume_quality.py source.step new-output \
  --size 4 --api-timeout 400 --whole-timeout 420 --rss-gib 2.5
```

`CAELAB_NETGEN_ROOT`와 `CAELAB_RECONSTRUCTION_LIBRARY`는 설치된 runtime·자체 kernel을 가리켜야 한다. runtime이 반환한 `PYTHONPATH`는 worker source 경로를 앞에 추가하며 기존 경로를 지우지 않는다.

이번 원자료는 `brush-tet-quality-20261201/` 아래 `distribution.*`, `cavities-v1/`, `cavities-localh-v2/`, `whole-saved-ms3-v1/`, `exact-cad-features.json`, `small-tests-v2.log`, `thread-small-v1/`에 있다. `cavities-localh-v1`의 API 인자 오류, CAD 진단 v1의 vector 변환 오류 및 v2의 잘못된 vertex.center 사용 결과는 실패/무효로 분리 보존했다. 정확 CAD 수치는 `vertex.p`와 endpoint 대조를 사용하는 최종 진단에만 근거한다. 원래 90조건과 과거 브러시 패키지는 수정하지 않았다.
