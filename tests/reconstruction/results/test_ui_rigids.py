from dataclasses import replace
from pathlib import Path
import os
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication
from vtk.util.numpy_support import vtk_to_numpy
from caelab_prep.reconstruction.results import ResultField
from caelab_prep.ui.reconstruction_results import ResultsDialog
from test_strengths import solid_fixture

@pytest.fixture
def app():return QApplication.instance() or QApplication([])
@pytest.fixture
def dialog(app):
    d=ResultsDialog();d.show();app.processEvents()
    yield d
    d.close();app.processEvents()


def test_native_rigid_actor_follows_every_frame_and_deformation_with_same_scalar_context(dialog,app):
    d=dialog;f,_,_=solid_fixture();u=ResultField('U','node',np.arange(15.).reshape(5,3),'mm','displacement','global',('x','y','z'))
    f=replace(f,fields={**f.fields,'U':u},metadata={'rigid_constraints':[{'kind':'RBE2','id':90,'independent':1,'dependents':[2,3]}]})
    d.set_frame(f);d.displacement.setCurrentIndex(d.displacement.findData('U'));d.warp.setValue(.5);d.render_frame();assert d._render_error is None
    links=d._rigid_links;actual=vtk_to_numpy(d._rigid_actor.GetMapper().GetInput().GetPoints().GetData());np.testing.assert_allclose(actual,(f.points+.5*u.values)[links.node_rows])
    newer=replace(f,fields={**f.fields,'U':replace(u,values=u.values+4)})
    d.set_frame(newer);actual=vtk_to_numpy(d._rigid_actor.GetMapper().GetInput().GetPoints().GetData());np.testing.assert_allclose(actual,(f.points+.5*(u.values+4))[d._rigid_links.node_rows])
    d.field.setCurrentIndex(d.field.findData('U'));d.component.setCurrentIndex(0);assert d._rigid_actor.GetMapper().GetScalarVisibility()
    np.testing.assert_equal(vtk_to_numpy(d._rigid_actor.GetMapper().GetInput().GetPointData().GetScalars()),newer.fields['U'].values[d._rigid_links.node_rows,0])
    d.rigid_visible.setChecked(False);assert d._rigid_actor is None
    d.rigid_visible.setChecked(True);assert d._rigid_actor is not None
    d.set_visibility(hidden_parts=[10,20]);assert d._rigid_actor is None
    d.set_visibility(hidden_parts=[]);assert d._rigid_actor is not None
    assert not d._rigid_actor.GetPickable()


def test_native_line_cells_toggle_without_changing_frame_or_fields(dialog,app):
    d=dialog;f,_,_=solid_fixture();f=replace(f,cells=((0,1,2),(2,3)),cell_types=np.array([5,3]))
    d.set_frame(f);assert d.visible_element_mask.tolist()==[True,True]
    d.rigid_visible.setChecked(False);assert d.visible_element_mask.tolist()==[True,False]
    d.rigid_visible.setChecked(True);assert d.visible_element_mask.tolist()==[True,True]
    assert d.frame is f


def test_public_paired_geometry_rbe2_preserves_source_ids_and_draws_actual_native_nodes(dialog,app,tmp_path):
    folder=os.environ.get('BEIDPREP_PUBLIC_RESULTS')
    if not folder:pytest.skip('public result fixture not configured')
    from pyNastran.bdf.bdf import read_bdf
    from cpylog import SimpleLogger
    from caelab_prep.reconstruction.results.op2 import OP2Source
    root=Path(folder);geometry=read_bdf(root/'solid_bending.bdf',xref=False,debug=False,log=SimpleLogger(level='error'));nodes=sorted(geometry.nodes);geometry.add_rbe2(999999,nodes[0],'123456',nodes[1:4]);bdf=tmp_path/'with-rigid.bdf';geometry.write_bdf(bdf)
    source=OP2Source(root/'solid_bending.op2',geometry_path=bdf);f=source.frame(0);constraint=f.metadata['rigid_constraints'][0]
    assert constraint['id']==999999 and constraint['independent']==nodes[0] and constraint['dependents']==tuple(nodes[1:4]);assert len(f.element_ids)==186
    d=dialog;d.set_frame(f);assert d._render_error is None and len(d._rigid_links.edges)==3
    links=d._rigid_links;np.testing.assert_equal(f.node_ids[links.node_rows[links.edges]],[[nodes[0],n] for n in nodes[1:4]])
    np.testing.assert_equal(vtk_to_numpy(d._rigid_actor.GetMapper().GetInput().GetPoints().GetData()),f.points[links.node_rows])
