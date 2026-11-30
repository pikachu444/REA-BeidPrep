"""Exact-admission broadphase regressions beyond the former fixed pair budget."""
import itertools
import tracemalloc
import numpy as np
import pytest
from caelab_prep.application.surface_tet import _aabb_pairs,_check_intersections,_fraction_point


@pytest.mark.parametrize('flat_axis', [None,0,1,2])
def test_bvh_matches_inclusive_bruteforce_boxes(flat_axis):
    rng=np.random.default_rng(903);lo=rng.uniform(-5,5,(100,3));hi=lo+rng.uniform(0,3,(100,3))
    if flat_axis is not None:lo[:,flat_axis]=hi[:,flat_axis]=0
    # Include exact boundary touches, duplicate boxes, and a point box.
    lo[1]=hi[0];hi[1]=lo[1]+1;lo[2]=lo[0];hi[2]=hi[0];lo[3]=hi[3]=lo[0]
    boxes=[(tuple(a),tuple(b)) for a,b in zip(lo,hi)]
    wanted={(i,j) for i,j in itertools.combinations(range(len(boxes)),2)
            if np.all(lo[i]<=hi[j]) and np.all(lo[j]<=hi[i])}
    result=list(_aabb_pairs(boxes))
    assert len(result)==len(set(result)) and set(result)==wanted


def test_dense_pair_stream_has_no_global_materialization_or_fixed_cap():
    n=720;boxes=[((0.,0.,0.),(1.,1.,1.))]*n
    tracemalloc.start()
    count=sum(1 for _ in _aabb_pairs(boxes))
    _,peak=tracemalloc.get_traced_memory();tracemalloc.stop()
    assert count==n*(n-1)//2 and count>250000
    assert peak<8*1024*1024  # A full tuple pair array alone would exceed this.


def test_x_overlapping_disjoint_triangles_do_not_exhaust_a_pair_budget():
    coordinates={};triangles=[]
    for i in range(1000):
        ids=(3*i+1,3*i+2,3*i+3);triangles.append(ids)
        coordinates.update(zip(ids,[(0.,3.*i,0.),(1.,3.*i,0.),(0.,3.*i+1.,0.)]))
    exact={i:_fraction_point(p) for i,p in coordinates.items()}
    _check_intersections(triangles,coordinates,exact,list(range(len(triangles))))


def test_missing_native_filter_retains_exact_crossing_rejection(monkeypatch):
    from caelab_prep.reconstruction.native import surface
    from caelab_prep.cae_core.errors import PrepError
    def unavailable(*args,**kwargs):raise RuntimeError('No native build in this environment')
    monkeypatch.setattr(surface,'SeparationFilter',unavailable)
    coordinates=dict(enumerate([(0.,0.,0.),(2.,0.,0.),(0.,2.,0.),(.5,.5,-1.),(.5,.5,1.),(1.,.5,0.)]))
    exact={i:_fraction_point(p) for i,p in coordinates.items()}
    with pytest.raises(PrepError) as error:
        _check_intersections([(0,1,2),(3,4,5)],coordinates,exact,[17,29])
    assert error.value.code=='surface_self_intersection' and set(error.value.details['triangle_ids'])=={17,29}
