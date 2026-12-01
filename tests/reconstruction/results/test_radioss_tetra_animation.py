"""Radioss' exact eight-slot tetra pattern keeps every native result row."""
import numpy as np
import pytest
from dataclasses import replace

meshio = pytest.importorskip("meshioplusplus")

from caelab_prep.reconstruction.results import read_animation
from caelab_prep.reconstruction.results.animation_cache import AnimationCacheSource, update_animation_cache


def test_exact_radioss_tetra_pattern_preserves_identity_fields_and_generic_hex(tmp_path):
    # a,b,c,d is a positive tetra. Native Radioss animation writes a,a,d,d,b,c,c,b.
    points=np.array(((0.,0.,0.),(1.,0.,0.),(0.,1.,0.),(0.,0.,1.),
                     (1.,1.,0.),(1.,0.,1.),(1.,1.,1.),(0.,1.,1.)))
    rows=np.array(((0,0,3,3,1,2,2,1), (0,1,4,2,3,5,6,7),
                   (0,1,2,3,0,1,2,3), (0,0,3,3,1,2,1,2)))
    ids=np.array([103,201,305,410]);parts=np.array([7,8,9,10])
    velocity=np.arange(24,dtype=float).reshape(8,3)/4
    stress=np.arange(24,dtype=float).reshape(4,6)/8
    fields={'radioss:element_id':[ids], 'radioss:part':[parts],
            'radioss:alive':[np.array([1,1,0,1])], 'Measured':[np.array([.3,.7,.9,1.4])], 'Stress':[stress]}
    source=tmp_path/'mixedA001'
    meshio.write(source,meshio.Mesh(points,[('hexahedron',rows)],
        point_data={'radioss:node_id':np.arange(101,109),'Velocity':velocity},cell_data=fields,
        field_data={'meshio:time':np.array([.125])}),file_format='radioss_anim')
    original=source.read_bytes()
    frame=read_animation(source,units={'length':'mm','time':'s'})
    assert frame.time==.125 and len(frame.cells)==4
    assert tuple(frame.cell_types)==(10,12,12,12)
    assert frame.cells[0]==(0,1,2,3)
    assert frame.cells[1:]==tuple(map(tuple,rows[1:]))
    np.testing.assert_array_equal(frame.points,points)
    np.testing.assert_array_equal(frame.element_ids,ids)
    np.testing.assert_array_equal(frame.part_ids,parts)
    np.testing.assert_allclose(frame.fields['Measured'].values.ravel(),[.3,.7,.9,1.4])
    np.testing.assert_array_equal(frame.fields['Velocity'].values,velocity)
    np.testing.assert_array_equal(frame.fields['Stress'].values,stress)
    assert frame.metadata['radioss_tetra4_animation_collapses']==1
    assert source.read_bytes()==original
    cache=tmp_path/'mixed.vtkhdf'
    update_animation_cache([source],cache,units={'length':'mm','time':'s'})
    restored=AnimationCacheSource(cache).frame(0)
    assert restored.cells==frame.cells and restored.time==frame.time
    np.testing.assert_array_equal(restored.cell_types,frame.cell_types)
    np.testing.assert_array_equal(restored.element_ids,frame.element_ids)
    np.testing.assert_array_equal(restored.part_ids,frame.part_ids)
    for name,field in frame.fields.items():
        np.testing.assert_array_equal(restored.fields[name].values,field.values)

    # Simulate a delivered pre-fix cache. Reading it repairs only the native
    # Radioss topology, without rewriting the delivered file or its receipt.
    legacy=tmp_path/'legacy.vtkhdf'
    old_metadata={key:value for key,value in frame.metadata.items()
                  if key not in {'radioss_tetra4_animation_collapses','radioss_animation_topology_version'}}
    old_frame=replace(frame,cells=tuple(map(tuple,rows)),cell_types=np.full(4,12),metadata=old_metadata)
    update_animation_cache([source],legacy,units={'length':'mm','time':'s'},reader=lambda *a,**k:old_frame)
    original_cache=legacy.read_bytes()
    recovered=AnimationCacheSource(legacy).frame(0)
    assert recovered.cells==frame.cells
    np.testing.assert_array_equal(recovered.cell_types,frame.cell_types)
    np.testing.assert_array_equal(recovered.element_ids,ids)
    np.testing.assert_array_equal(recovered.fields['Measured'].values,frame.fields['Measured'].values)
    assert legacy.read_bytes()==original_cache
    # A native update must rebuild the old interpretation even when raw source
    # size/time/hash are unchanged; the next update can append/reuse normally.
    assert update_animation_cache([source],legacy,units={'length':'mm','time':'s'})['rebuilt']
    assert not update_animation_cache([source],legacy,units={'length':'mm','time':'s'})['rebuilt']
    assert AnimationCacheSource(legacy).frame(0).cells==frame.cells

    # The same eight slots in a generic mesh cache have no Radioss contract.
    generic=tmp_path/'generic.vtkhdf'
    generic_frame=replace(old_frame,provenance=replace(old_frame.provenance,reader='replica-vtu/workbench'))
    update_animation_cache([source],generic,reader=lambda *a,**k:generic_frame)
    unchanged=AnimationCacheSource(generic).frame(0)
    assert unchanged.cells==old_frame.cells
    np.testing.assert_array_equal(unchanged.cell_types,old_frame.cell_types)
