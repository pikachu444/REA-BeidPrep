"""Native family-qualified IDs and anonymous rigid display cells stay distinct."""
from dataclasses import replace
import numpy as np
import pytest

from caelab_prep.reconstruction.results import ResultError, read_animation
from caelab_prep.reconstruction.results.animation_cache import update_animation_cache, AnimationCacheSource
from caelab_prep.reconstruction.results.probes import entity_row, read_entity


def animation(path, time=0.):
    import meshioplusplus as meshio
    points=np.array([[0,0,0],[1,0,0],[1,1,0],[0,1,0],[0,0,1],[1,0,1],[1,1,1],[0,1,1],[.5,.5,2.]])
    cells=[('line',[[8,0],[8,1],[2,3]]),('quad',[[0,1,2,3]]),('hexahedron',[[0,1,2,3,4,5,6,7]]),('vertex',[[4]])]
    sizes=[3,1,1,1]
    data={'radioss:element_id':[np.array([0,0,7]),np.array([7]),np.array([7]),np.array([7])],
          'radioss:part':[np.full(n,i+1,dtype=np.int64) for i,n in enumerate(sizes)],
          'radioss:alive':[np.ones(n,dtype=np.int8) for n in sizes],
          'radioss:material':[np.full(n,21+i,dtype=np.int64) for i,n in enumerate(sizes)],
          'radioss:property':[np.full(n,31+i,dtype=np.int64) for i,n in enumerate(sizes)],
          'Own scalar':[np.arange(n,dtype=float)+10*i+time for i,n in enumerate(sizes)]}
    mesh=meshio.Mesh(points,cells,point_data={'radioss:node_id':np.arange(11,20),'Displacement':np.full((9,3),time)},cell_data=data,field_data={'meshio:time':np.array([time])})
    meshio.write(path,mesh,file_format='radioss_anim')
    return read_animation(path,units={'length':'mm','time':'ms'})


def test_actual_native_file_preserves_raw_ids_all_cells_and_disambiguated_lookup(tmp_path):
    frame=animation(tmp_path/'ownA001')
    np.testing.assert_array_equal(frame.element_ids,[0,0,7,7,7,7])
    np.testing.assert_array_equal(frame.element_id_coverage,[False,False,True,True,True,True])
    assert len(frame.cells)==6
    assert frame.element_identity_keys()==(None,None,('radioss:1D',7),('radioss:2D',7),('radioss:3D',7),('radioss:SPH',7))
    with pytest.raises(ResultError,match='ambiguous'):entity_row(frame,'element',native_id=7)
    with pytest.raises(ResultError,match='absent'):entity_row(frame,'element',native_id=0)
    for name,row in [('radioss:1D',2),('radioss:2D',3),('radioss:3D',4),('radioss:SPH',5)]:
        assert entity_row(frame,'element',native_id=7,namespace=name)==row
    reading=read_entity(frame,'element',row=0)
    assert reading['native_id'] is None and reading['raw_native_id']==0 and reading['native_namespace']=='radioss:1D'
    assert reading['material_ids']==() and read_entity(frame,'element',row=4)['material_ids']==(23,)


def test_duplicate_within_one_native_namespace_still_refuses(tmp_path):
    frame=animation(tmp_path/'ownA001')
    ids=frame.element_ids.copy();ids[0]=7
    mask=frame.element_id_coverage.copy();mask[0]=True
    with pytest.raises(ResultError,match='unique'):replace(frame,element_ids=ids,element_id_coverage=mask)
    with pytest.raises(ResultError,match='namespace'):replace(frame,element_namespaces=np.array([4]*6))


def test_display_links_do_not_dilute_physical_nodal_average(tmp_path):
    from caelab_prep.reconstruction.results.postprocess import nodal_average
    frame=animation(tmp_path/'ownA001');field=frame.fields['Own scalar']
    result=nodal_average(frame,field)
    np.testing.assert_allclose(result.values[[0,1],0],[15.,15.])
    np.testing.assert_allclose(result.values[[2,3],0],[32./3,32./3])
    assert not result.coverage[8] and np.isnan(result.values[8,0])
    values=field.values.copy();values[2]=np.nan
    missing=nodal_average(frame,replace(field,values=values))
    assert np.isnan(missing.values[[2,3],0]).all()
    np.testing.assert_array_equal(frame.element_ids,[0,0,7,7,7,7])


def test_cache_preserves_qualified_identity_and_native_vtk_arrays(tmp_path):
    import vtk
    from vtk.util.numpy_support import vtk_to_numpy
    first=tmp_path/'ownA001';second=tmp_path/'ownA002'
    expected=[animation(first),animation(second,.1)];target=tmp_path/'own.vtkhdf'
    update_animation_cache([first],target,units={'length':'mm','time':'ms'})
    update_animation_cache([first,second],target,units={'length':'mm','time':'ms'})
    source=AnimationCacheSource(target)
    for index,wanted in enumerate(expected):
        frame=source.frame(index)
        for attr in ('points','node_ids','element_ids','element_namespaces','element_id_coverage'):
            np.testing.assert_array_equal(getattr(frame,attr),getattr(wanted,attr))
        assert frame.element_namespace_names==wanted.element_namespace_names and frame.cells==wanted.cells
        for key,value in wanted.fields.items():np.testing.assert_array_equal(frame.fields[key].values,value.values)
    native=vtk.vtkHDFReader();native.SetFileName(str(target));native.SetStep(1);native.Update()
    grid=native.GetOutput();assert grid.GetNumberOfCells()==6
    np.testing.assert_array_equal(vtk_to_numpy(grid.GetCellData().GetArray('NativeElementId')),[0,0,7,7,7,7])
    np.testing.assert_array_equal(vtk_to_numpy(grid.GetCellData().GetArray('NativeElementIdCoverage')),[0,0,1,1,1,1])


def test_native_qt_picks_anonymous_links_and_keeps_qualified_pins_across_frames(tmp_path,qt_widgets):
    from PySide6.QtWidgets import QApplication
    from caelab_prep.ui.reconstruction_results import ResultsDialog
    frame=animation(tmp_path/'ownA001');d=ResultsDialog();d.show()
    try:
        d.set_frame(frame);assert d._render_error is None
        from types import SimpleNamespace
        from caelab_prep.reconstruction.automation.policy import AutomationPolicy
        from caelab_prep.reconstruction.results.automation import ResultsAutomation
        policy=AutomationPolicy(working=tmp_path)
        adapter=ResultsAutomation(SimpleNamespace(reconstruction_results_dialog=d),policy)
        adapter._allowed[frame.provenance.path]=('ownA001',False)
        peak=adapter.dispatch('results.peak',{'field':'Own scalar','extreme':'minimum'})
        assert (peak['value'],peak['entity_id'],peak['entity_namespace'])==(2.,7,'radioss:1D')
        panel=d.probe_panel
        panel.add('element',row=0);panel.add('element',row=1)
        panel.add('element',native_id=7,namespace='radioss:3D')
        assert panel.pins==[('element',None,0),('element',None,1),('element',('radioss:3D',7),None)]
        assert 'radioss:3D 7' in panel.readout.text()
        d.rigid_visible.setChecked(False);assert d.visible_element_mask.tolist()==[False,False,False,True,True,True]
        d.rigid_visible.setChecked(True);assert d.visible_element_mask.all()
        d.set_frame(animation(tmp_path/'ownA002',.1))
        assert panel.pins==[('element',('radioss:3D',7),None)]
        assert panel._reading(panel.pins[0])['row']==4
        assert d.strengths_panel.scope.findData('material:23')>=0
    finally:d.close();QApplication.processEvents()
