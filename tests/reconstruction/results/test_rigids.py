from dataclasses import replace
from types import SimpleNamespace
import numpy as np
import pytest
from caelab_prep.reconstruction.results import ResultError
from caelab_prep.reconstruction.results.rigids import rigid_links,snapshot_nastran_rigids,update_mapper_points
from test_strengths import solid_fixture


def test_snapshot_native_identity_and_no_unsupported_constraint_guess():
    constraints,errors=snapshot_nastran_rigids(SimpleNamespace(rigid_elements={7:SimpleNamespace(type='RBE2',gn=1,Gmi=[2,3],cm='123'),9:SimpleNamespace(type='RBE3')}))
    assert dict(constraints[0])==dict(kind='RBE2',id=7,independent=1,dependents=(2,3),components='123')
    assert errors==('RBE3 9: constraint topology is not mapped',)
    with pytest.raises(TypeError):constraints[0]['id']=100


def test_actual_frame_positions_not_last_frame_or_fitted_rigid_transform():
    frame,_,_=solid_fixture();record={'kind':'RBE2','id':9,'independent':1,'dependents':[2,3]}
    frame=replace(frame,metadata={'rigid_constraints':[record]})
    moved=frame.points+np.arange(15.).reshape(5,3)
    a=rigid_links(frame,moved);np.testing.assert_equal(a.points,moved[a.node_rows]);assert a.native_constraint_ids==(9,9)
    np.testing.assert_equal(a.node_rows[a.edges],[[0,1],[0,2]])
    b=rigid_links(frame,moved+1);np.testing.assert_equal(b.points,a.points+1);np.testing.assert_equal(frame.points,solid_fixture()[0].points)
    visible=np.array([False,True,False,False,False]);a=rigid_links(frame,moved,visible_nodes=visible);assert len(a.edges)==1
    np.testing.assert_equal(a.node_rows[a.edges],[[0,1]])


def test_large_ids_missing_nodes_and_source_without_ids_are_explicit():
    frame,_,_=solid_fixture();large=2**63+3;frame=replace(frame,node_ids=np.arange(large,large+5,dtype=np.uint64),metadata={'rigid_constraints':[{'kind':'RBE2','id':large+5,'independent':large,'dependents':[large+1,999]}]})
    result=rigid_links(frame);assert len(result.edges)==1 and result.native_constraint_ids==(large+5,);assert '999' in result.diagnostics[0]
    result=rigid_links(replace(frame,node_ids=None));assert not len(result.edges) and 'unavailable' in result.diagnostics[0]
    with pytest.raises(ResultError,match='RIGID_ID'):rigid_links(replace(frame,metadata={'rigid_constraints':[{'id':1,'independent':float(large),'dependents':[2]}]}))


def test_actual_vtk_mapper_copy_updates_without_mutating_input_copy():
    import vtk
    from vtk.util.numpy_support import vtk_to_numpy
    points=vtk.vtkPoints();points.SetDataTypeToDouble();points.InsertNextPoint(0,0,0);points.InsertNextPoint(1,0,0)
    stored=vtk.vtkPolyData();stored.SetPoints(points);shown=vtk.vtkPolyData();shown.DeepCopy(stored);mapper=vtk.vtkPolyDataMapper();mapper.SetInputData(shown)
    update_mapper_points(mapper,[[0,0,5],[2,3,8]])
    np.testing.assert_equal(vtk_to_numpy(mapper.GetInput().GetPoints().GetData()),[[0,0,5],[2,3,8]])
    np.testing.assert_equal(vtk_to_numpy(stored.GetPoints().GetData()),[[0,0,0],[1,0,0]])
    with pytest.raises(ResultError,match='RIGID_TOPOLOGY'):update_mapper_points(mapper,[[0,0,0]])
    with pytest.raises(ResultError,match='PRECISION'):update_mapper_points(mapper,[[0,0,0],[np.inf,0,0]])
