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

제품 소형 회귀는 18개 통과했다. 실제 native star mesh에서 원래 `localH` 객체를 유지하면서 낮은 품질 3개가 0개로 줄었다. 고정 경계 이동·면 소유 변조·누락 Tet·역전·중복·같은 체적의 body 소유 교환·최소 품질 악화를 거부하며, 거부 시 원 배열·UV가 유지된다. 실제 얇은 CAD는 개선할 수 없으면 기존 경고를 유지한다.

## 원래 CAD에서 한 번 실행한 제품 결과

`1183f43`의 실제 `mesh_cad` API와 worker를 사용한 `whole-product-v1`이다. 원 STEP에서 메시를 새로 생성했고 기존 native 객체의 `localH`를 바꾸지 않았다. 최적화 전 NPZ는 과거 799,662 Tet 패키지의 NPZ와 **파일 전체 SHA-256이 같다**. 저장망 진단에서 크기장을 다시 구성한 것과 비교 조건이 다르다.

| 실제 제품 / 원 native 크기장 유지 | 최적화 전 | 최적화 후 |
|---|---:|---:|
| Tet 수 | 799,662 | 799,599 |
| `q<.2` | 31,794 | 31,630 |
| 최소 `q` | 0.00001729436 | 0.00001729436 |
| 품질 5백분위수 | 0.21570690 | 0.21596489 |
| 부족량 합 | 2467.83770 | 2454.26179 |

**실제 제품의 경고 감소는 164개, 0.52%에 그친다.** 앞선 저장망 진단의 45.16% 감소를 제품 개선률로 쓰지 않는다. 31,630개가 여전히 낮은 품질이며 이번 변경만으로 브러시 모델의 품질 문제가 해결되지 않았다. 이 형상의 더 큰 개선에는 크기장과 내부 품질 목적함수, 고정 경계의 재분할을 추가 검토해야 한다. 사용자 크기 제약을 제거하거나 품질 경고를 완화하지 않았다.

171,064 절점, 1,873 CAD 면·1 body, 173,316 외피 삼각형과 모든 edge·face 소유 ID를 유지했다. 고정 좌표·표면 배열은 전후뿐 아니라 과거 원 패키지와도 bitwise 같다. 모든 Tet가 양의 체적이고 중복·비다양체·내부 공유면 방향 충돌은 0이다. 전체 체적 138699.7886105117 mm³, CAD 대비 0.018933% 차이와 체적 중심도 유지된다. 최적화 전후 배열을 별도로 읽는 NumPy 검산은 10.20초·최대577.86 MiB이며 native mesher/optimizer를 호출하지 않았다.

API는 299.64초, 전체 감독 구간은 299.83초·최대1.194 GiB로 기존 API400초/전체420초/2.5GiB 한도 안에서 완료했다. 이 시간에는 진단용 최적화 전 배열 보존도 포함된다. 추가 최적화와 채택 검사는 18.04초였다. 원 STEP과 실행 제품 파일 해시는 전후 같다. 생성/최적화 모두 `facethreads=1`, `nthreads=1`, OMP/OpenBLAS/MKL=1을 요청했다. 20 ms 표본에서 native 프로세스의 main thread CPU는 296.08초이고 보조 8개 thread의 CPU 합은 0.41초다. 최대 9개 OS thread가 관측됐으므로 “프로세스 전체 thread가 1개였다”고 표현하지 않는다.

별도 실제 두-box control에서는 body0의 낮은 품질이112→41로 줄어도 body1의 최소 품질이 .25524→.25340으로 낮아져 후보 전체를 거부했다. 경고 개수만 좋아졌다는 이유로 다른 부품의 품질 악화를 채택하지 않는 동작도 실제 native 경로에서 확인했다.

![실제 제품 Tet 단면의 최적화 전후](images/brush-tet-quality/brush-tet-ms3-cut.png)

![낮은 품질 Tet만 같은 카메라와 단면에서 표시](images/brush-tet-quality/brush-tet-ms3-poor.png)

![실제 제품의 전후 품질 분포](images/brush-tet-quality/brush-tet-ms3-quality.png)

그림은 저장된 전량 배열을 읽어 만든 정투영이다. 표시할 요소는 중심의 y좌표로 같은 단면을 적용했고, 낮은 품질 그림은 `q<.2` 요소만 표시한다. 요소를 줄인 메시를 별도로 생성하거나 GUI 화면으로 제시한 것이 아니다. 렌더 스크립트는 `scripts/reconstruction/render_cad_volume_quality.py`, 공개 요약은 `docs/images/brush-tet-quality/measurements.json`이다.

작성자와 다른 검토자가 새 helper 10개 검사와 실제 전체 배열을 독립 재계산했다. q·체적·체적 중심·모든 면 incidence/방향·중복·외피·CAD 소유·원본 SHA·thread 관측이 일치했고, 이 범위의 열린 P1/P2는 없다. 독립 자료는 `brush-tet-product-independent-review-20261201/{check_product.py,result.json,review.json}`이다. 품질 경고가 해결됐다는 뜻은 아니다.

## 다음 수정 전에 확인한 native 수치 계약

고정 소스에서 `elsizeweight`는 2D mesh optimizer에 쓰인다. 3D `m`의 `PointFunctionValue/Grad`는 `CalcTetBadness(..., h=-1, mp)`를 호출하므로 size 항을 넣지 않는다. `localH`는 `par.typx=lh`로 BFGS 초기 Hessian 척도에 들어가고, `GradStopping=1e-3*f/lh`로 종료 조건에도 들어간다. 따라서 `elsizeweight=0`을 바꾸면 3D 문제가 해결된다고 추정해서는 안 된다. 재구성 native 크기장·metadata의 차이가 수치적 이동 척도와 종료 시점에 미치는 영향은 후속 가설이며, 이번 전체 모델에서 인과관계를 확정하지 않았다. 원 사용자 h나 내부 크기 제약을 버리는 방식은 채택하지 않았다.

현재 NPZ에는 native 크기장이 없다. `.vol`도 이를 복구하지 못함을 수동 1Tet fixture로 확인했다(메셔·optimizer 호출0). `LocalH` 자체는 Python에서 pickle할 수 없다. native `Mesh::DoArchive`에도 `localH`가 없으며, 이번 설치의 Mesh pickle 복구는 별도로 archive version 검사에서 실패했다. `localh-archive-v1/v2`에 원 실패와 최종 결과를 보존했다. 후속 반복 실험 전에는 `LocalH::DoArchive`의 tree와 native global/domain 크기, 관련 mesh metadata를 함께 보존하는 명시적 checkpoint 경로가 필요하다. 이 archive/binding 수정과 추가 큰 CAD 생성은 이번 변경에 포함하지 않았다.

## 재현과 원자료

`scripts/reconstruction/probe_cad_volume_quality.py`는 실제 `mesh_cad` API와 worker에 읽기 계측을 추가한다. 최적화 전 배열, 원래 `localH` 객체 유지, 요청·보고서·원본/제품 해시, 프로세스별 thread CPU 시간, 20 ms 간격의 트리 RSS를 보존한다. 새 폴더만 사용하며 실패를 덮어쓰지 않는다.

```bash
python scripts/reconstruction/probe_cad_volume_quality.py source.step new-output \
  --size 4 --api-timeout 400 --whole-timeout 420 --rss-gib 2.5
```

`CAELAB_NETGEN_ROOT`와 `CAELAB_RECONSTRUCTION_LIBRARY`는 설치된 runtime·자체 kernel을 가리켜야 한다. runtime이 반환한 `PYTHONPATH`는 worker source 경로를 앞에 추가하며 기존 경로를 지우지 않는다.

이번 원자료는 `brush-tet-quality-20261201/` 아래 `distribution.*`, `cavities-v1/`, `cavities-localh-v2/`, `whole-saved-ms3-v1/`, `exact-cad-features.json`, `small-tests-v2.log`, `thread-small-v1/`, `thread-small-v2/`, `whole-product-v1/`에 있다. 실제 제품의 최적화 전/후 NPZ, `package/report.json`, `quality.npz`, `audit.json`, `worker-phases.json`, `result.json`을 함께 보존했다. `cavities-localh-v1`의 API 인자 오류, CAD 진단 v1의 vector 변환 오류 및 v2의 잘못된 vertex.center 사용 결과는 실패/무효로 분리 보존했다. 정확 CAD 수치는 `vertex.p`와 endpoint 대조를 사용하는 최종 진단에만 근거한다. 원래 90조건과 과거 브러시 패키지는 수정하지 않았다.
