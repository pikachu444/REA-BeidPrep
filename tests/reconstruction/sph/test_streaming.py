"""Resource-dependent capacity and unchanged lattice order/coordinates."""
import numpy as np
import pytest
from caelab_prep.application import storage
from caelab_prep.reconstruction.sph import geometry, bird


def original_lattice(lo, hi, s, packing):
    steps=[s,s if packing==geometry.CUBIC else s*np.sqrt(3)/2,
           s if packing==geometry.CUBIC else s*np.sqrt(2/3)]
    axes=[np.arange(a-s,b+s+1e-9,d) for a,b,d in zip(lo,hi,steps)]
    if packing==geometry.CUBIC:
        return np.stack(np.meshgrid(*axes,indexing='ij'),axis=-1).reshape(-1,3)
    rows=[]
    for iz,z in enumerate(axes[2]):
        for iy,y in enumerate(axes[1]):
            xs=np.arange(lo[0]-s+(iy%2+iz%2)*s/2,hi[0]+s+1e-9,s)
            rows.append(np.column_stack([xs,np.full(len(xs),y+(iz%2)*steps[1]/3),np.full(len(xs),z)]))
    return np.concatenate(rows)


@pytest.mark.parametrize('packing',[geometry.CUBIC,geometry.HCP])
@pytest.mark.parametrize('block',[1,13,65536])
def test_streamed_lattice_keeps_exact_order_and_values(packing,block):
    lo=[-.3,.2,-.7];hi=[1.8,2.2,1.9];s=.19
    expected=original_lattice(lo,hi,s,packing)
    blocks=list(geometry.lattice_blocks(lo,hi,s,packing,block_points=block))
    assert max(map(len,blocks))<=block
    np.testing.assert_array_equal(np.concatenate(blocks),expected)


def test_more_than_two_million_candidates_are_not_a_model_limit():
    p=geometry.lattice([0]*3,[126]*3,1)
    assert len(p)==129**3>2_000_000
    np.testing.assert_array_equal(p[[0,-1]],[[-1]*3,[127]*3])


def test_memory_preflight_reports_machine_capacity(monkeypatch):
    monkeypatch.setattr(storage,'available_memory',lambda:1024)
    with pytest.raises(storage.ResourceCapacityError) as error:
        geometry.lattice([0]*3,[126]*3,1)
    assert error.value.details['required_bytes']==129**3*24
    assert error.value.details['available_bytes']==1024


def test_empty_slender_projectile_does_not_apply_a_length_count_cap():
    assert bird.validated_particles(.25,2_000_000,1).shape==(0,3)


def test_cancellation_runs_between_generation_blocks():
    calls=0
    def stop():
        nonlocal calls
        calls+=1
        if calls==3:raise RuntimeError('cancelled')
    with pytest.raises(RuntimeError,match='cancelled'):
        list(geometry.lattice_blocks([0]*3,[100]*3,1,block_points=13,check_cancelled=stop))
    assert calls==3


@pytest.mark.parametrize('generate',[lambda:geometry.lattice([0]*3,[1]*3,1e-320),lambda:bird.validated_particles(1,2,1e-320)])
def test_spacing_below_numeric_extent_is_explicit(generate):
    with pytest.raises(ValueError,match='not representable'):
        generate()
