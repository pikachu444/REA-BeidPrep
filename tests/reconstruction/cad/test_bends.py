import json
from pathlib import Path
import numpy as np
import pytest

pytest.importorskip('OCC.Core.BRepPrimAPI',reason='pythonocc-core CAD runtime required')
from fixture_geometry import box,cylinder,cut,fuse
from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_Transform,BRepBuilderAPI_MakeFace
from OCC.Core.BRepCheck import BRepCheck_Analyzer
from OCC.Core.gp import gp_Ax1,gp_Pnt,gp_Dir,gp_Trsf,gp_Vec,gp_Pln
from caelab_prep.reconstruction.cad import extract_midsurface
from caelab_prep.reconstruction.cad.audit import surface_area,topology_summary
from caelab_prep.reconstruction.cad.midsurface import _measure,_faces,_imprint

ORACLE=json.loads((Path(__file__).parent/'bend_oracle.json').read_text())


def make_bend(case):
    radius,thickness,length,height,moved=case['parameters'];inner=radius-thickness/2
    source=fuse(cut(cylinder(radius+thickness/2,height),cylinder(inner,height+2,(0,0,-1))),box(length,thickness,height,(0,inner,0)))
    if moved:
        transform=gp_Trsf();transform.SetRotation(gp_Ax1(gp_Pnt(),gp_Dir(1,2,3)),.57)
        transform.SetTranslationPart(gp_Vec(170,-80,45))
        source=BRepBuilderAPI_Transform(source,transform,True).Shape()
    return source


@pytest.mark.parametrize('case',ORACLE['cases'],ids=lambda case:case['name'])
def test_authored_original_bend_geometry_normals_thickness_and_source_ownership(case):
    result=extract_midsurface(make_bend(case))
    assert result.status=='candidate' and not result.regions and len(result.faces)==len(case['faces'])
    assert BRepCheck_Analyzer(result.shape).IsValid()
    assert surface_area(result.shape)==pytest.approx(case['area'],abs=1e-6)
    topology=topology_summary(result.shape)
    for key in ('face_count','unique_edge_count','edge_counts','components_by_shared_edges'):
        assert topology[key]==case['topology'][key]
    assert topology['edge_lengths']==pytest.approx(case['topology']['edge_lengths'],abs=1e-6)
    remaining=list(case['faces'])
    for face in result.faces:
        actual=_measure(face.shape,0)
        expected=min(remaining,key=lambda item:np.linalg.norm(actual.centre-item['centre']));remaining.remove(expected)
        assert actual.centre==pytest.approx(expected['centre'],abs=1e-6)
        assert actual.normal==pytest.approx(expected['normal'],abs=1e-7)
        assert actual.area==pytest.approx(expected['area'],abs=1e-6)
        assert face.thickness==pytest.approx(expected['thickness'],abs=1e-7)
        assert set(face.source_faces)==set(expected['source_pair'])
    assert not remaining and not result.coverage_verified


def test_imprint_history_retains_each_split_face_source():
    horizontal=BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(),gp_Dir(0,0,1)),-1,1,-1,1).Face()
    vertical=BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(),gp_Dir(1,0,0)),-1,1,-1,1).Face()
    history=[];shape=_imprint([horizontal,vertical],1e-7,history)
    faces=_faces(shape);assert len(faces)==4
    assignments=[]
    for face in faces:
        indices={index for child,index in history if child.IsSame(face)}
        assert len(indices)==1
        index=indices.pop();assignments.append(index)
        centre=_measure(face,0).centre
        assert centre[2 if index==0 else 0]==pytest.approx(0,abs=1e-12)
    assert sorted(assignments)==[0,0,1,1]


def test_bend_worker_writes_owned_faces_groups_and_reopenable_geometry(tmp_path):
    from caelab_prep.reconstruction.cad.io import write_brep,read_shape
    from caelab_prep.reconstruction.cad.__main__ import run
    case=ORACLE['cases'][0];source=tmp_path/'own-bend.brep';write_brep(make_bend(case),source)
    report=run(source,tmp_path/'out');assert report['status']=='candidate'
    entry=report['solids'][0]
    assert entry['output_face_count']==5 and not entry['regions']
    assert entry['thickness_groups']==[{'thickness':2.,'face_indices':[0,1,2,3,4]}]
    assert sorted(tuple(sorted(face['source_faces'])) for face in entry['face_properties'])==[(3,5),(3,5),(6,9),(7,8),(7,8)]
    restored=read_shape(tmp_path/'out'/entry['output_brep'])
    assert BRepCheck_Analyzer(restored).IsValid()
    assert surface_area(restored)==pytest.approx(case['area'],abs=1e-6)
    assert not report['full_feature_equivalence_verified']


def test_partition_does_not_drop_uncovered_members():
    from types import SimpleNamespace
    from caelab_prep.reconstruction.cad.bends import partition_mixed_wall
    # A mixed group without a complete constant analytic partition must still
    # go through the existing fitting/explicit unresolved-region path.
    plane=SimpleNamespace(index=0,kind=0,hits=[(1,2.)],normal=np.array([0.,0.,1.]))
    cylinder_skin=SimpleNamespace(index=1,kind=1,hits=[(0,2.)])
    assert partition_mixed_wall([plane,cylinder_skin],[0,1]) is None


def test_cancellation_during_bend_construction_stops_the_actual_extraction(monkeypatch):
    from caelab_prep.reconstruction.cad import bends
    from caelab_prep.reconstruction.cad.midsurface import ExtractionCancelled
    entered=False;original=bends.bend_bridges
    def enter_bend_phase(*args,**kwargs):
        nonlocal entered
        entered=True
        return original(*args,**kwargs)
    monkeypatch.setattr(bends,'bend_bridges',enter_bend_phase)
    source=make_bend(ORACLE['cases'][0]);before=surface_area(source)
    with pytest.raises(ExtractionCancelled):extract_midsurface(source,cancel=lambda:entered)
    assert entered and surface_area(source)==pytest.approx(before,abs=1e-9)
