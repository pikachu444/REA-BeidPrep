from pathlib import Path
import json
import numpy as np
import pytest
from caelab_prep.reconstruction.symbols import NativeCard, ModelGeometry, GroupIndex, read_symbols
from caelab_prep.reconstruction.symbols.geometry import batches,gravity_vectors,wall_wire

RECEIPT=json.loads(Path(__file__).with_name('fixtures').joinpath('reader_oracle.json').read_text())


def source_card(data):
    values=dict(data.get('values',{}))
    if data['keyword']=='/FUNCT':values['points']=[[v['X'],v['Y']] for v in values.pop('rows')]
    return NativeCard(data['keyword'],data['id'],values,tuple(data.get('lines',[])))


def model():
    mesh=RECEIPT['source_mesh'];parts={int(k):v for k,v in RECEIPT['source_parts'].items()}
    return ModelGeometry([int(k) for k in mesh],list(mesh.values()),parts)


@pytest.mark.parametrize('fixture',RECEIPT['fixtures'],ids=lambda f:f['name'])
def test_original_own_input_reader_and_glyph_placement(fixture):
    cards=[source_card(v) for v in RECEIPT['base_cards']]+[source_card(fixture['input'])]
    symbol=read_symbols(cards,model())[-1];expected=fixture['spec']
    assert symbol.kind==expected['kind']
    assert bool(symbol.diagnostic)==bool(expected['refusal'])
    assert symbol.missing_nodes.__len__()==expected['missing']
    for actual,key in ((symbol.node_ids,'nodes'),(symbol.positions,'xyz'),(symbol.translation,'tra'),(symbol.rotation_axes,'rot'),(symbol.pressure_centres,'seg_centres'),(symbol.pressure_directions,'seg_push'),(symbol.segments,'seg_quads')):
        if np.asarray(actual).size or np.asarray(expected[key]).size:np.testing.assert_allclose(actual,expected[key],atol=1e-14)
    if expected['direction'] is not None:np.testing.assert_allclose(symbol.direction,expected['direction'],atol=1e-14)
    assert symbol.initial_magnitude==pytest.approx(expected['magnitude'])
    assert symbol.changes_sign==expected['reverses']
    for key,value in expected['wall'].items():
        if isinstance(value,str):assert symbol.wall[key]==value
        else:np.testing.assert_allclose(symbol.wall[key],value)
    generated,_=batches([symbol]);original=fixture['instances'][0]
    # Multi-axis BCS deliberately preserves all active directions; the original
    # shape-key overwrite retained only the last axis of each kind.
    if fixture['name']=='bcs_101010':assert [b.shape for b in generated]==['cone','cone','arcstop'];return
    # Walls add their complete support-node dot set as a documented extension.
    generated=[b for b in generated if b.shape!='dot']
    assert set(b.shape for b in generated)==set(original)
    for batch in generated:
        np.testing.assert_allclose(batch.positions,original[batch.shape]['pos'])
        np.testing.assert_allclose(batch.directions,original[batch.shape]['dir'])


def test_group_cycles_ambiguous_ids_and_negative_removal():
    cards=[NativeCard('/GRNOD/GRNOD',1,lines=(f'{2:10d}',)),NativeCard('/GRNOD/GRNOD',2,lines=(f'{1:10d}',))]
    with pytest.raises(ValueError,match='cycle'):GroupIndex(cards,model()).nodes(1)
    with pytest.raises(ValueError,match='ambiguous'):GroupIndex([cards[0],cards[0]],model()).nodes(1)


def test_full_display_has_no_entity_limit_and_compact_keeps_all_targets():
    n=5101;ids=np.arange(1,n+1);g=ModelGeometry(ids,np.column_stack([ids,np.zeros((n,2))]))
    group=NativeCard('/GRNOD/GENE',1,lines=(f'{1:10d}{n:10d}',));load=NativeCard('/CLOAD',1,{'Dir':'Z','grnd_ID':1})
    symbols=read_symbols([group,load],g)
    assert sum(len(b.positions) for b in batches(symbols)[0])==n
    compact=batches(symbols,compact=True)[0]
    assert len(next(b for b in compact if b.shape=='dot').positions)==n
    assert len(next(b for b in compact if b.shape=='arrow').positions)==1


def test_gravity_sums_only_identical_target_sets_and_wall_diameter_is_physical():
    cards=[source_card(v) for v in RECEIPT['base_cards']]
    cards += [NativeCard('/GRAV',1,{'Dir':'X','grnd_ID':1,'FscaleY':3}),NativeCard('/GRAV',2,{'Dir':'Y','grnd_ID':1,'FscaleY':4}),NativeCard('/GRAV',3,{'Dir':'X','grnd_ID':2})]
    values=gravity_vectors(read_symbols(cards,model()));assert len(values)==2
    np.testing.assert_allclose(values[0]['vector'],[3,4,0])
    rings=wall_wire({'type':'SPHER','M':[2,3,4],'diameter':6},100)
    for ring in rings:np.testing.assert_allclose(np.linalg.norm(ring-[2,3,4],axis=1),3)


def test_valid_pressure_survives_a_degenerate_segment_with_explicit_warning():
    cards=[NativeCard('/SURF/SEG',1,lines=(''.join(f'{i:10d}' for i in [1,1,2,3,4]),''.join(f'{i:10d}' for i in [2,1,1,1,1]))),NativeCard('/PLOAD',1,{'surf_ID':1})]
    symbol=read_symbols(cards,model())[0]
    assert not symbol.diagnostic and symbol.warnings and len(symbol.pressure_centres)==1


def test_actual_memory_capacity_is_checked_before_full_glyph_allocation(monkeypatch):
    from caelab_prep.application import storage
    calls=[]
    def reject(size,**kwargs):calls.append(size);raise storage.ResourceCapacityError('resource_capacity','own capacity refusal')
    symbols=read_symbols([source_card(v) for v in RECEIPT['base_cards']]+[source_card(RECEIPT['fixtures'][5]['input'])],model())
    monkeypatch.setattr(storage,'require_memory',reject)
    with pytest.raises(storage.ResourceCapacityError):batches(symbols)
    assert calls and calls[0]>=len(symbols[0].positions)*48


@pytest.mark.parametrize('factor',[1e-300,1e300])
def test_finite_native_velocity_scale_does_not_underflow_or_overflow_direction(factor):
    group=NativeCard('/GRNOD/NODE',1,lines=(f'{1:10d}',))
    value=NativeCard('/INIVEL/TRA',1,{'grnd_ID':1,'V_X':3*factor,'V_Y':4*factor})
    symbol=read_symbols([group,value],model())[0]
    assert not symbol.diagnostic
    np.testing.assert_allclose(symbol.direction,[.6,.8,0])
    assert symbol.initial_magnitude/factor==pytest.approx(5)


@pytest.mark.parametrize('kind',['PLANE','PARAL','CYL'])
@pytest.mark.parametrize('scale',[1e-200,1e200])
def test_wall_normal_axis_and_cross_product_are_scale_safe(kind,scale):
    card=NativeCard('/RWALL/'+kind,1,{'X_M1':3*scale,'Y_M1':4*scale,'Z_M2':scale,'phi':4})
    symbol=read_symbols([card],model())[0]
    assert not symbol.diagnostic
    expected=[.8,-.6,0] if kind=='PARAL' else [.6,.8,0]
    np.testing.assert_allclose(symbol.wall['axis' if kind=='CYL' else 'normal'],expected)


@pytest.mark.parametrize('kind',['PLANE','PARAL','CYL'])
def test_wall_unrepresentable_coordinate_difference_is_an_explicit_refusal(kind):
    card=NativeCard('/RWALL/'+kind,1,{'X_M':-1e308,'X_M1':1e308,'Z_M2':1.,'phi':4})
    symbol=read_symbols([card],model())[0]
    assert 'finite coordinate-difference' in symbol.diagnostic
