from pathlib import Path
import json
from dataclasses import replace
import numpy as np
import pytest
from caelab_prep.reconstruction.results.vectors import vector_auto_scale,vector_layers
from caelab_prep.reconstruction.results import ResultFrame,ResultField,Provenance,ResultError
CASES=json.loads(Path(__file__).with_name('fixtures').joinpath('vector-original.json').read_text())['fixtures']
@pytest.mark.parametrize('case',CASES)
def test_original_vector_reference_scale(case):
    b=case['bounds'];points=np.array([[b[0],b[2],b[4]],[b[1],b[3],b[5]]]);factor,reference=vector_auto_scale(points,np.asarray(case['values'],float),None if case['visible'] is None else np.asarray(case['visible'],bool))
    assert factor==case['factor'];assert reference==case['reference']

def test_arrow_lengths_cap_and_uniform_do_not_modify_true_values_or_native_input():
    n=102;points=np.c_[np.arange(n),np.zeros((n,2))];values=np.tile([1.,0,0],(n,1));values[-1]=[1000,0,0]
    f=ResultFrame(points,tuple((i,i+1) for i in range(n-1)),np.full(n-1,3),{},Provenance('independent','test','test','1'))
    field=ResultField('R','node',values,unit='N',quantity='force',basis='global')
    layers,meta=vector_layers(f,field,np.ones(n,bool));layer=layers[0]
    assert meta['reference_magnitude']==1 and meta['visual_cap_magnitude']==3
    assert layer.magnitudes[-1]==1000;np.testing.assert_allclose(np.linalg.norm(layer.directions[-1]),3*.03*(n-1))
    layers,meta=vector_layers(f,field,np.ones(n,bool),uniform=True);np.testing.assert_allclose(np.linalg.norm(layers[0].directions,axis=1),.03*(n-1))
    np.testing.assert_equal(field.values,values)
    with pytest.raises(ResultError):vector_layers(f,replace(field,basis='unknown'),np.ones(n,bool))
    with pytest.raises(ResultError):vector_layers(f,replace(field,value_form='component_phase'),np.ones(n,bool))

@pytest.mark.parametrize('value',[1e200,1e-200])
def test_finite_extreme_vectors_remain_visible_with_true_magnitude(value):
    f=ResultFrame(np.array([[0.,0,0],[1,0,0]]),((0,1),),np.array([3]),{},Provenance('independent','test','test','1'))
    field=ResultField('R','node',[[value,0,0],[0,0,0]],basis='global')
    layers,meta=vector_layers(f,field,np.ones(2,bool))
    assert layers[0].rows.tolist()==[0] and meta['missing_count']==0
    assert layers[0].magnitudes[0]==value
    np.testing.assert_allclose(layers[0].directions,[[.03,0,0]],rtol=1e-14)
