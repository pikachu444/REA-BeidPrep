"""Independent mathematical boundary tests; product sources stay unchanged."""
import math
import numpy as np
import pytest

from caelab_prep.reconstruction.results import ResultError, ResultField
from caelab_prep.reconstruction.results.coordinate_frames import CoordinateFrame, transform_vectors, transform_tensors, transform_field


@pytest.mark.parametrize("kind", ["C", "S"])
@pytest.mark.parametrize("z", [1e200, -1e200])
def test_near_polar_nonzero_azimuth_is_not_the_polar_axis(kind, z):
    frame = CoordinateFrame(kind, [0, 0, 0], np.eye(3))
    c = math.sqrt(.5)
    expected = [[c, c, 0], [-c, c, 0], [0, 0, 1]] if kind == "C" else [[0, 0, math.copysign(1, z)], [math.copysign(c, z), math.copysign(c, z), 0], [-c, c, 0]]
    np.testing.assert_allclose(frame.basis_at([[1e-200, 1e-200, z]])[0], expected, rtol=1e-14, atol=1e-14)


def test_engineering_shear_postconversion_cannot_publish_infinity():
    c = math.sqrt(.5)
    frame = CoordinateFrame("R", [0, 0, 0], [[c, c, 0], [-c, c, 0], [0, 0, 1]])
    with pytest.raises(ResultError, match="PRECISION"):
        transform_tensors([[1e308, -1e308, 0, 0, 0, 0]], [1], [[0, 0, 0]], {1: frame}, shear_convention="engineering")


def test_partial_nan_six_vector_keeps_known_triplet_and_complex_phase():
    frame = CoordinateFrame("R", [2, 3, 4], [[0, 0, 1], [1, 0, 0], [0, 1, 0]])
    values = np.array([[complex(1, 2), complex(3, -5), complex(-4, 7), np.nan, 8, 9], [np.nan, 1, 2, complex(2, 5), complex(4, -3), complex(-8, 1)]])
    output = transform_vectors(values, [1, 1], [[9, 8, 7], [6, 5, 4]], {1: frame})
    np.testing.assert_allclose(output[0, :3], [3-5j, -4+7j, 1+2j])
    assert np.isnan(output[0, 3:]).all() and np.isnan(output[1, :3]).all()
    np.testing.assert_allclose(output[1, 3:], [4-3j, -8+1j, 2+5j])
    with pytest.raises(ValueError): output.setflags(write=True)


@pytest.mark.parametrize("shear", ["tensor", "engineering"])
def test_stress_shear_order_matches_explicit_tensor_basis(shear):
    frame = CoordinateFrame("R", [0, 0, 0], [[0, 0, 1], [1, 0, 0], [0, 1, 0]])
    values = np.array([[11., 22, 33, 44, 55, 66]])
    # Cyclic x->z, y->x, z->y, so xy<-yz, yz<-zx, zx<-xy.
    np.testing.assert_allclose(transform_tensors(values, [1], [[1, 2, 3]], {1: frame}, shear_convention=shear), [[22, 33, 11, 55, 66, 44]])


@pytest.mark.parametrize("form", ["rms", "power_spectral_density", "component_magnitude", "component_phase"])
def test_statistical_tensor_representations_are_not_rotated(form):
    field = ResultField("S", "element", [[1, 2, 3, 4, 5, 6]], "MPa", "stress", "declared-local-coordinate", ("xx", "yy", "zz", "xy", "yz", "zx"), value_form=form)
    with pytest.raises(ResultError, match="not physical"):
        transform_field(field, [0], [[0, 0, 0]], {0: CoordinateFrame("R", [0, 0, 0], np.eye(3))})

@pytest.mark.parametrize('component_count', [3, 6])
def test_missing_result_rows_keep_ids_and_do_not_require_a_singular_basis(component_count):
    frames={1:CoordinateFrame('C',[0,0,0],np.eye(3))}
    values=np.array([[1.,2,3],[4,5,6]]) if component_count==3 else np.array([[1.,2,3,4,5,6],[7,8,9,10,11,12]])
    field=ResultField('U','node',values,'mm','displacement' if component_count==3 else 'stress',
        'nastran-output-coordinate',('x','y','z') if component_count==3 else ('xx','yy','zz','xy','yz','zx'),coverage=np.array([True,False]))
    result=transform_field(field,[1,1],[[1,0,0],[0,0,3]],frames)
    np.testing.assert_array_equal(result.values[0],values[0]);assert np.isnan(result.values[1]).all()
    np.testing.assert_array_equal(result.coverage,[True,False]);np.testing.assert_array_equal(field.values,values)
    known=ResultField('U','node',values,field.unit,field.quantity,field.basis,field.components)
    with pytest.raises(ResultError,match='SINGULAR'):transform_field(known,[1,1],[[1,0,0],[0,0,3]],frames)


def test_native_element_tensor_contract_keeps_eids_and_rejects_unknown_curved_evaluation_point():
    from dataclasses import replace
    from caelab_prep.reconstruction.results import ResultFrame,Provenance
    from caelab_prep.reconstruction.results.coordinate_frames import element_field_to_basic
    coords={'schema':1,'axis_convention':'rows: local Cartesian axes expressed in basic','node_ids':np.array([1,2,3]),'cd':np.zeros(3,dtype=int),'systems':{4:{'kind':'R','origin':(0,0,0),'axes':((0,1,0),(-1,0,0),(0,0,1))}},'errors':{}}
    field=ResultField('S','element',[[1,2,3,4,5,6]],'MPa','stress','nastran-output-coordinate',('xx','yy','zz','xy','yz','zx'))
    contract={'element_ids':np.array([87]),'coordinate_ids':np.array([4]),'evaluation_points':np.array([[0.,0,0]])}
    frame=ResultFrame([[0,0,0],[1,0,0],[0,1,0]],((0,1,2),),np.array([5]),{'S':field},Provenance('own','own','own','1'),node_ids=np.array([1,2,3]),element_ids=np.array([87]),metadata={'nastran_output_coordinates':coords,'field_output_coordinates':{'S':contract}})
    result=element_field_to_basic(frame,'S');np.testing.assert_array_equal(result.element_ids,[87]);np.testing.assert_allclose(result.fields['S · basic'].values,[[2,1,3,-4,6,-5]])
    changed={**contract,'evaluation_points':np.full((1,3),np.nan)}
    with pytest.raises(ResultError,match='COORDINATE_POINT'):element_field_to_basic(replace(frame,metadata={**frame.metadata,'field_output_coordinates':{'S':changed}}),'S')
    changed={**contract,'element_ids':np.array([999])}
    with pytest.raises(ResultError,match='every native element'):element_field_to_basic(replace(frame,metadata={**frame.metadata,'field_output_coordinates':{'S':changed}}),'S')


def test_complex_pair_is_rotated_before_component_magnitudes_and_phases_are_derived():
    from dataclasses import replace
    from caelab_prep.reconstruction.results import ResultFrame,Provenance
    from caelab_prep.reconstruction.results.coordinate_frames import field_to_basic
    c=np.sqrt(.5);axes=np.array([[c,c,0],[-c,c,0],[0,0,1]])
    raw=np.array([[1+2j,3-4j,5+6j],[2+3j,4+5j,6+7j],[8+1j,9+2j,10+3j]])
    group={'real':'U real','imaginary':'U imaginary','component_magnitude':'U magnitude','component_phase':'U phase'}
    fields={name:ResultField(name,'node',{'real':raw.real,'imaginary':raw.imag,'component_magnitude':abs(raw),'component_phase':np.angle(raw,deg=True)}[form],'deg' if form=='component_phase' else 'mm','displacement','nastran-output-coordinate',('x','y','z'),value_form=form) for form,name in group.items()}
    meta={'schema':1,'axis_convention':'rows: local Cartesian axes expressed in basic','node_ids':np.array([1,2,3]),'cd':np.array([1,1,1]),'systems':{1:{'kind':'R','origin':(0,0,0),'axes':axes}},'errors':{}}
    frame=ResultFrame([[0,0,0],[1,0,0],[0,1,0]],((0,1,2),),np.array([5]),fields,Provenance('own','own','own','1'),node_ids=np.array([1,2,3]),element_ids=np.array([87]),metadata={'nastran_output_coordinates':meta,'complex_field_groups':{'U':group}})
    result=field_to_basic(frame,'U real');expected=raw@axes
    for form,name in group.items():
        values={'real':expected.real,'imaginary':expected.imag,'component_magnitude':abs(expected),'component_phase':np.angle(expected,deg=True)}[form]
        np.testing.assert_allclose(result.fields[name+' · basic'].values,values)
        assert result.fields[name] is fields[name]
    assert result.fields['U phase · basic'].unit=='deg'
