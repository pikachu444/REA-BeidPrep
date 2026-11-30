from pathlib import Path
import json
import numpy as np
import pytest

from caelab_prep.reconstruction.equivalence import (
    nearest_clusters, collapse_short_edges, ThinWallGuard, node_normals, reduce_shells, equivalence, snap_target,local_node_size,
)

DATA=json.loads(Path(__file__).with_name('observations.json').read_text())
SAMPLES=json.loads(Path(__file__).with_name('collapse_samples.json').read_text())
DRAG=json.loads(Path(__file__).with_name('drag_observations.json').read_text())


def coords(values): return {int(k):tuple(v) for k,v in values.items()}


@pytest.mark.parametrize('case',[c for c in DATA['cases'] if c['kind']!='combined'],ids=lambda c:c['name'])
def test_original_numeric_decisions(case):
    arguments=dict(case['arguments']); expected=case['output']
    if 'elements' in arguments:
        arguments['elements']={int(k):tuple(v) for k,v in arguments['elements'].items()}
    forbidden={tuple(sorted(pair)) for pair in case['blocked']}
    if forbidden: arguments['forbid']=lambda a,b:tuple(sorted((a,b))) in forbidden
    if case['kind']=='merge':
        arguments['tolerance']=arguments.pop('tol')
        result=nearest_clusters(coords(case['coords']),**arguments)
        assert [list(c) for c in result.clusters]==expected['clusters']
        assert result.rejected_pairs==expected['rejected_pairs']
    else:
        result=collapse_short_edges(coords(case['coords']),**arguments)
        assert [list(c) for c in result.order]==expected['order']
        assert result.refused_travel==expected['refused_travel']
        assert result.refused_thin==expected['refused_thin']
        assert result.cascaded==expected['cascaded']
    assert result.remap=={int(k):v for k,v in expected['nid_to_new'].items()}
    assert set(result.positions)=={int(k) for k in expected['positions']}
    for key,value in result.positions.items():
        np.testing.assert_allclose(value,expected['positions'][str(key)],atol=1e-15,rtol=1e-14)


@pytest.mark.parametrize('case',DATA['thin_cases'],ids=lambda c:f"gap{c['gap']}_angle{c['angle']}")
def test_original_thickness_gap_decision(case):
    guard=ThinWallGuard(coords(case['coords']),{int(k):v for k,v in case['elements'].items()},case['tolerance'])
    assert guard.alignment(1,4)==pytest.approx(case['alignment'],abs=1e-15)
    assert guard.forbids(1,4)==case['forbidden']


@pytest.mark.parametrize('case',DATA['normal_cases'],ids=lambda c:c['name'])
def test_original_averaged_normal_contract(case):
    result=node_normals(coords(case['coords']),{int(k):v for k,v in case['elements'].items()})
    assert set(result)=={int(n) for n in case['normals']}
    for n,normal in result.items():
        np.testing.assert_allclose(normal,case['normals'][str(n)],atol=1e-15,rtol=1e-14)


@pytest.mark.parametrize('case',DATA['classification'])
def test_original_shell_reduction_keeps_native_family(case):
    updated,removed=reduce_shells({7:(case['family'],case['connectivity'])},{int(k):v for k,v in case['remap'].items()})
    assert {k:[f,list(v)] for k,(f,v) in updated.items()}=={int(k):v for k,v in case['updated'].items()}
    assert list(removed)==case['removed']


@pytest.mark.parametrize('case',SAMPLES)
def test_retargeted_queue_entries_and_cascade_match_original(case):
    result=collapse_short_edges(coords(case['coords']),{int(k):v for k,v in case['elements'].items()},case['threshold'],cascade=True)
    assert [list(p) for p in result.order]==case['order']
    assert result.remap=={int(k):v for k,v in case['remap'].items()}
    assert result.cascaded==case['cascaded']
    for n,p in result.positions.items():np.testing.assert_allclose(p,case['positions'][str(n)],rtol=1e-14,atol=1e-15)


@pytest.mark.parametrize('case',[c for c in DATA['cases'] if c['kind']=='combined'],ids=lambda c:c['name'])
def test_complete_wall_protection_pipeline(case):
    p=case['arguments'];result=equivalence(coords(case['coords']),{int(k):v for k,v in p['elements'].items()},p['tol'],thin_wall=p['thin_solid'])
    assert result.remap=={int(k):v for k,v in case['output']['remap'].items()}
    assert result.thin_refused==case['output']['thin_refused']
    for n,p in result.positions.items():np.testing.assert_allclose(p,case['output']['positions'][str(n)],rtol=1e-14,atol=1e-15)


@pytest.mark.parametrize('case',DRAG['cases'])
def test_original_snap_pixel_limits_depth_filter_and_local_scaling(case):
    project=lambda p:np.asarray(p[:2])/case['world_per_pixel'] if p[2]>=0 else None
    target,pixels=snap_target(coords(case['points']),case['position'],project,case['world_per_pixel'],case['size'],excluded=case['excluded'])
    assert target==case['target']
    assert pixels==pytest.approx(case['pixels']) if pixels is not None else case['pixels'] is None


def test_original_local_size_includes_quad_diagonal():
    assert local_node_size({1:(0,0,0),2:(3,0,0),3:(3,4,0),4:(0,4,0)},{7:(1,2,3,4)},1)==DRAG['quad_local_size']==5.


def test_empty_scope_does_not_expand_to_all_nodes():
    result=nearest_clusters({},1.)
    assert result.clusters==() and not result.remap


@pytest.mark.parametrize('bad',[0.,-1.,float('nan'),float('inf'),True])
def test_invalid_tolerance_rejected(bad):
    with pytest.raises(ValueError):nearest_clusters({1:(0.,0.,0.)},bad)


def test_complete_linkage_bounds_every_cluster_and_preserves_inputs():
    rng=np.random.default_rng(712)
    source={i+1:tuple(p) for i,p in enumerate(rng.uniform(size=(250,3)))}
    before=dict(source);result=nearest_clusters(source,.22)
    assert source==before
    for cluster in result.clusters:
        assert len(cluster)<=16
        p=np.array([source[n] for n in cluster])
        assert np.max(np.linalg.norm(p[:,None]-p[None,:],axis=2))<=.22
        assert all(result.remap[n]==min(cluster) for n in cluster[1:])


COMBINED = json.loads(Path(__file__).with_name('combined_observations.json').read_text())['cases']
@pytest.mark.parametrize('case', COMBINED, ids=lambda c:c['name'])
def test_sequential_native_connectivity_and_thickness_observations(case):
    expected=case['expected']
    result=equivalence(coords(case['coords']),{int(k):tuple(v) for k,v in case['elements'].items()},
                       case['tolerance'],short_threshold=case['short_threshold'],
                       thin_wall=case['thin_wall'],cascade=case['cascade'])
    assert result.remap=={int(k):v for k,v in expected['remap'].items()}
    assert result.positions=={int(k):tuple(v) for k,v in expected['positions'].items()}
    assert result.collapsed==tuple(tuple(v) for v in expected['collapsed'])
    assert result.clusters==tuple(tuple(v) for v in expected['clusters'])
    assert result.thin_refused==expected['thin_refused']
    assert result.thinnest_wall==expected['thinnest_wall']
    assert bool(result.refusal)==expected['refusal_present']
