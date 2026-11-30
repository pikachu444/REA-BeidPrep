"""The compiled broadphase rejection must never discard an exact intersection."""
import numpy as np
import pytest
from caelab_prep.reconstruction.native.surface import SeparationFilter
from caelab_prep.application.surface_tet import _fraction_point,_intersects_beyond_shared


@pytest.mark.parametrize('scale',[2.**-400,1.,2.**400])
def test_native_exact_rejection_matches_fraction_oracle(scale):
    rng=np.random.default_rng(792);points=[];triangles=[];pairs=[]
    for planar in (False,True):
        for shared in range(3):
            for _ in range(30):
                xyz=rng.normal(size=(6,3))*scale
                if planar:xyz[:,2]=0
                base=len(points);points.extend(xyz.tolist());left=(base,base+1,base+2)
                right=tuple([base+i if i<shared else base+3+i for i in range(3)])
                pairs.append((len(triangles),len(triangles)+1));triangles.extend((left,right))
    reject=SeparationFilter(points,triangles)(pairs)
    exact={i:_fraction_point(p) for i,p in enumerate(points)}
    actual=[_intersects_beyond_shared(triangles[a],triangles[b],exact) for a,b in pairs]
    assert np.count_nonzero(reject)>30 and np.count_nonzero(actual)>10
    assert not any(disjoint and crossing for disjoint,crossing in zip(reject,actual))


def test_coplanar_shared_edge_and_vertex_are_allowed_but_overlaps_are_not_rejected():
    points=[[0.,0,0],[1,0,0],[0,1,0],[0,-1,0],[1,1,0],[-1,-.2,0],[0,2,0]]
    triangles=[[0,1,2],[1,0,3],[0,5,3],[0,1,4],[0,1,6]]
    result=SeparationFilter(points,triangles)([[0,1],[0,2],[0,3],[0,4]])
    assert result.tolist()==[True,True,False,False]
