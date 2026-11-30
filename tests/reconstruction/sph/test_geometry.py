import json
from pathlib import Path
import numpy as np
import pytest
from caelab_prep.reconstruction.sph import geometry,bird

FIXTURES=json.loads(Path(__file__).with_name('oracle.json').read_text())['rows']

def close(a,b):
    if isinstance(b,dict):
        for k,v in b.items():close(a[k],v)
    elif b is None:assert a is None
    elif np.asarray(a).size==0 and np.asarray(b).size==0:return
    else:np.testing.assert_allclose(a,b,rtol=2e-12,atol=2e-12)

@pytest.mark.parametrize('row',FIXTURES,ids=lambda r:r['function'])
def test_private_numeric_reference(row):
    fn=getattr(geometry,row['function'],None) or getattr(bird,row['function'])
    if 'error'in row:
        with pytest.raises(ValueError):fn(*row['args'],**row['kwargs'])
    else:
        value=fn(*row['args'],**row['kwargs'])
        if row['function']=='closed_check':value=value[:2]
        if isinstance(value,tuple) and not all(np.isscalar(v) for v in value):
            for a,b in zip(value,row['output']):close(a,b)
        else:close(value,row['output'])


def test_rejects_invalid_spacing_before_allocating():
    for s in (0,-1,float('nan'),float('inf')):
        with pytest.raises(ValueError):geometry.box([0,0,0],[1,1,1],[1,0,0],s)
    with pytest.raises(ValueError,match='needs at least'):geometry.lattice([0,0,0],[100,100,100],.01)


def test_hcp_nearest_neighbor_and_density():
    p,_=geometry.box([0,0,0],[1,1,1],[1,0,0],.2,geometry.HCP)
    distance=np.linalg.norm(p[:,None,:]-p[None,:,:],axis=2)
    np.fill_diagonal(distance,np.inf);d=distance.min(axis=1)
    np.testing.assert_allclose(d,.2,atol=1e-14)
    assert geometry.cell_volume(.2,geometry.HCP)==pytest.approx(.2**3/np.sqrt(2))


def test_oversize_sphere_spacing_is_empty():
    p,_=geometry.sphere([0,0,0],1,3)
    assert p.shape==(0,3)
