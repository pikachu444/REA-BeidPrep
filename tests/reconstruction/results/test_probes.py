from dataclasses import replace
import numpy as np
import pytest
from caelab_prep.reconstruction.results import ResultError,ResultField
from caelab_prep.reconstruction.results.probes import ProbeStyle,read_entity,format_value,validate_number_format
from test_strengths import solid_fixture


def test_native_uint64_identity_value_units_phase_and_partial_coverage_are_not_coerced():
    frame,_,_=solid_fixture();value=2**63+19
    frame=replace(frame,node_ids=np.array([value+i for i in range(5)],dtype=np.uint64),fields={
        'integer':ResultField('integer','node',np.array([value+i for i in range(5)],dtype=np.uint64),'unknown'),
        'phase':ResultField('phase','element',[45,np.nan],'deg','stress','unknown',value_form='component_phase'),
        'uncovered':ResultField('uncovered','node',[1,2,3,4,5],'N','force',coverage=np.array([True,False,True,True,True]))})
    result=read_entity(frame,'node',native_id=value+1)
    assert result['native_id']==value+1 and result['values'][0]['value']==value+1
    assert format_value(result['values'][0]['value'])==str(value+1)
    assert result['values'][1]['value'] is None and result['values'][1]['native_value']==2
    phase=read_entity(frame,'element',native_id=100)['values'][0];assert phase['representation']=='component_phase' and phase['unit']=='deg' and phase['value']==45
    with pytest.raises(ResultError,match='IDS'):read_entity(frame,'node',native_id=999)
    noids=replace(frame,node_ids=None);assert read_entity(noids,'node',row=2)['native_id'] is None
    with pytest.raises(ResultError,match='IDS'):read_entity(noids,'node',native_id=2)


@pytest.mark.parametrize('text',['bad','{} {}','{.__class__}','{0[0]}','{:.999999999f}','{:.4q}','{!r}'])
def test_invalid_format_cannot_silently_change_values(text):
    with pytest.raises(ResultError,match='FORMAT'):validate_number_format(text)


def test_probe_style_defaults_and_actual_deformed_centroid():
    style=ProbeStyle();assert style.font_size==13 and style.box and not style.filled
    assert format_value(123.456,'{:.3e}')=='1.235e+02';assert format_value(np.nan)=='NaN'
    frame,_,_=solid_fixture();reading=read_entity(frame,'element',native_id=100,display_points=frame.points+[0,0,4])
    np.testing.assert_equal(reading['coordinates'],[.25,.25,.25]);np.testing.assert_equal(reading['display_coordinates'],[.25,.25,4.25])
    with pytest.raises(ResultError,match='STYLE'):ProbeStyle(font_size=41)


def test_native_signed_unsigned_boundary_does_not_match_via_float_promotion():
    frame,_,_=solid_fixture();frame=replace(frame,node_ids=np.array([2**63-1-i for i in range(5)],dtype=np.int64))
    with pytest.raises(ResultError,match='IDS'):read_entity(frame,'node',native_id=2**63)
    frame=replace(frame,node_ids=np.array([2**64-1-i for i in range(5)],dtype=np.uint64))
    assert read_entity(frame,'node',native_id=2**64-1)['row']==0
    with pytest.raises(ResultError,match='IDS'):read_entity(frame,'node',native_id=-1)
