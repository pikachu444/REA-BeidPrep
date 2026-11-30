from pathlib import Path
from dataclasses import replace
import json
import numpy as np
import pytest
from caelab_prep.reconstruction.results import ResultFrame,ResultField,Provenance,ResultError
from caelab_prep.reconstruction.results.coordinate_frames import (CoordinateFrame,transform_vectors,transform_tensors,transform_field,
    snapshot_output_coordinates,frames_from_metadata,nodal_field_to_basic)

FIXTURES=json.loads(Path(__file__).with_name('fixtures').joinpath('coordinate_oracle.json').read_text())['fixtures']


@pytest.mark.parametrize('item',FIXTURES,ids=lambda f:f['name'])
def test_original_regular_point_output_vectors_and_exact_inverse(item):
    frame=CoordinateFrame(item['system_kind'],item['origin'],item['axes']);ids=np.full(len(item['vectors']),item['cid']);frames={item['cid']:frame}
    result=transform_vectors(item['vectors'],ids,item['points'],frames)
    np.testing.assert_allclose(result,item['expected'],rtol=1e-13,atol=2e-14)
    np.testing.assert_allclose(transform_vectors(result,ids,item['points'],frames,to_basic=False),item['vectors'],rtol=1e-13,atol=2e-14)
    with pytest.raises(ValueError):result.setflags(write=True)


@pytest.mark.parametrize('kind',['R','C','S'])
def test_basis_matches_public_pynastran_coordinate_point_derivatives(kind):
    from pyNastran.bdf.bdf import BDF
    model=BDF(debug=False);model.add_cord2r(1,[10,-2,3],[10,-2,4],[10,-1,3])
    coordinate=getattr(model,'add_cord2'+kind.lower())(2,[1,2,3],[1,2,4],[2,2,3],rid=1)
    local=np.array([2.,35.,60.]) if kind=='S' else np.array([2.,35.,3.]) if kind=='C' else np.array([2.,4.,3.])
    model.add_grid(101,local,cp=2,cd=2);model.cross_reference();point=model.nodes[101].get_position()
    snapshot=snapshot_output_coordinates(model,np.array([101]));frame=frames_from_metadata(snapshot)[2]
    h=1e-3;derivatives=[]
    for i in range(3):
        shift=np.eye(3)[i]*h
        vector=coordinate.transform_node_to_global(local+shift)-coordinate.transform_node_to_global(local-shift)
        derivatives.append(vector/np.linalg.norm(vector))
    np.testing.assert_allclose(frame.basis_at(point[None])[0],derivatives,atol=3e-10)


@pytest.mark.parametrize('kind',['C','S'])
@pytest.mark.parametrize('scale',[1e-250,1e250])
def test_curvilinear_bases_are_stable_for_extreme_finite_position_units(kind,scale):
    frame=CoordinateFrame(kind,[0,0,0],np.eye(3))
    np.testing.assert_allclose(frame.basis_at([[2*scale,3*scale,4*scale]]),frame.basis_at([[2,3,4]]),atol=1e-14)


@pytest.mark.parametrize('kind',['C','S'])
@pytest.mark.parametrize('point',[[0,0,0],[0,0,3],[0,0,-4]])
def test_polar_axis_does_not_invent_local_angular_directions(kind,point):
    with pytest.raises(ResultError,match='ambiguous'):CoordinateFrame(kind,[0,0,0],np.eye(3)).basis_at([point])


def test_complex_vector_and_rotation_triplets_preserve_phases_and_component_signs():
    frames={1:CoordinateFrame('R',[0,0,0],[[0,1,0],[-1,0,0],[0,0,1]])}
    value=np.array([[1+2j,3-4j,5j,6-2j,-4+7j,8.]])
    result=transform_vectors(value,[1],[[0,0,0]],frames)
    np.testing.assert_allclose(result,[[-3+4j,1+2j,5j,4-7j,6-2j,8.]])
    np.testing.assert_equal(value,[[1+2j,3-4j,5j,6-2j,-4+7j,8.]])


@pytest.mark.parametrize('shear',['tensor','engineering'])
def test_tensor_rotation_trace_principal_values_and_inverse(shear):
    angle=.42;axes=np.array([[np.cos(angle),np.sin(angle),0],[-np.sin(angle),np.cos(angle),0],[0,0,1]])
    frames={1:CoordinateFrame('R',[0,0,0],axes)};source=np.array([[10.,2.,4.,3.,-2.,1.]])
    result=transform_tensors(source,[1],[[0,0,0]],frames,shear_convention=shear)
    np.testing.assert_allclose(transform_tensors(result,[1],[[0,0,0]],frames,to_basic=False,shear_convention=shear),source,atol=1e-14)
    assert result[0,:3].sum()==pytest.approx(16.)
    factor=.5 if shear=='engineering' else 1.
    def matrix(v):
        a,b,c,d,e,f=v;return np.array([[a,d*factor,f*factor],[d*factor,b,e*factor],[f*factor,e*factor,c]])
    np.testing.assert_allclose(np.linalg.eigvalsh(matrix(source[0])),np.linalg.eigvalsh(matrix(result[0])),atol=1e-13)


def test_missing_triplet_is_retained_as_unknown_without_dropping_rows():
    frames={0:CoordinateFrame('R',[0,0,0],np.eye(3))};values=np.array([[1,np.nan,2],[3,4,5.]])
    result=transform_vectors(values,[0,0],[[0,0,0],[1,1,1]],frames)
    assert result.shape==values.shape and np.isnan(result[0]).all()
    np.testing.assert_equal(result[1],values[1]);assert values[0,0]==1


@pytest.mark.parametrize('form',['rms','power_spectral_density','component_magnitude','component_phase'])
def test_statistics_and_component_polar_forms_are_not_rotatable_vectors(form):
    field=ResultField('local','node',[[1,2,3]],'mm','displacement','nastran-output-coordinate',('x','y','z'),value_form=form)
    with pytest.raises(ResultError,match='not physical'):transform_field(field,[1],[[1,2,3]],{1:CoordinateFrame('R',[0,0,0],np.eye(3))})


def test_unknown_basis_and_missing_coordinate_are_never_assumed_global():
    field=ResultField('unknown','node',[[1,2,3]],basis='unknown',components=('x','y','z'))
    with pytest.raises(ResultError,match='basis is unknown'):transform_field(field,[0],[[0,0,0]],{})
    with pytest.raises(ResultError,match='undefined'):transform_vectors([[1.,2.,3.]],[9],[[1,2,3]],{})


def test_nodal_frame_conversion_preserves_all_native_ids_source_fields_and_units():
    frames={0:CoordinateFrame('R',[0,0,0],np.eye(3)),1:CoordinateFrame('C',[0,0,0],np.eye(3))}
    metadata={'schema':1,'axis_convention':'rows: local Cartesian axes expressed in basic','node_ids':np.array([90,3,72]),'cd':np.array([1,0,1]),
              'systems':{k:{'kind':v.kind,'origin':v.origin,'axes':v.axes} for k,v in frames.items()},'errors':{}}
    field=ResultField('U','node',[[1,2,3],[4,5,6],[7,8,9]],'mm','displacement','nastran-output-coordinate',('x','y','z'))
    source=ResultFrame([[0,2,0],[1,0,0],[-2,0,1]],((0,1,2),),np.array([5]),{'U':field},Provenance('own','own','own','1'),
        node_ids=np.array([90,3,72]),element_ids=np.array([871]),length_unit='mm',geometry_state='reference',metadata={'nastran_output_coordinates':metadata})
    result=nodal_field_to_basic(source,'U')
    np.testing.assert_equal(result.node_ids,source.node_ids);np.testing.assert_equal(result.element_ids,source.element_ids)
    np.testing.assert_allclose(result.fields['U · basic'].values,[[-2,1,3],[4,5,6],[-7,-8,9]])
    assert result.fields['U'] is field and result.fields['U · basic'].unit=='mm' and 'U · basic' not in source.fields
    reordered={**metadata,'node_ids':np.array([3,90,72])}
    with pytest.raises(ResultError,match='every native node'):nodal_field_to_basic(replace(source,metadata={'nastran_output_coordinates':reordered}),'U')


def test_invalid_axes_and_capacity_failure_are_explicit(monkeypatch):
    from caelab_prep.application.storage import ResourceCapacityError
    with pytest.raises(ResultError,match='right-handed'):CoordinateFrame('R',[0,0,0],np.diag([1,1,-1]))
    from caelab_prep.reconstruction.results import coordinate_frames as module
    def fail(*args,**kwargs):raise ResourceCapacityError('insufficient_memory','own memory failure')
    monkeypatch.setattr(module,'require_memory',fail)
    with pytest.raises(ResourceCapacityError):transform_vectors([[1.,2.,3.]],[0],[[0,0,0]],{0:CoordinateFrame('R',[0,0,0],np.eye(3))})
