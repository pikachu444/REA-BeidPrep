"""Real CAD/connector work through the native live-owner approval boundary."""
from dataclasses import asdict
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication
from caelab_prep.application import PrepSession
from caelab_prep.cae_core import PrepError
from caelab_prep.reconstruction.adoption import adopt_generated_parts
from caelab_prep.reconstruction.cad.archive import load_document,materialize
from caelab_prep.ui.main_window import MainWindow
from caelab_prep.ui.reconstruction_cad_document import CadDocumentDialog

ROOT=Path(__file__).resolve().parents[3]


@pytest.fixture(scope='module')
def cad_runtime():
    executable=Path(os.environ.get('CAELAB_CAD_PYTHON',ROOT.parent/'beidprep-reconstruction/cad-oracle-runtime/env/bin/python'))
    if not executable.is_file():pytest.skip('OCCT worker runtime unavailable')
    return executable


def occ(runtime,code,*args):
    result=subprocess.run([str(runtime),'-c',code,*map(str,args)],env={**os.environ,'PYTHONPATH':str(ROOT/'src')},capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stderr
    return result


def plate(runtime,path,*,z=0,outer=10,x=0):
    occ(runtime,'''import sys
from OCC.Core.gp import gp_Ax2,gp_Pnt,gp_Dir,gp_Circ
from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeEdge,BRepBuilderAPI_MakeWire,BRepBuilderAPI_MakeFace
from caelab_prep.reconstruction.cad.io import write_brep
z=float(sys.argv[2]);outer=float(sys.argv[3]);x=float(sys.argv[4]);axis=gp_Ax2(gp_Pnt(x,0,z),gp_Dir(0,0,1))
def wire(r):return BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(gp_Circ(axis,r)).Edge()).Wire()
inside=wire(3);inside.Reverse();builder=BRepBuilderAPI_MakeFace(wire(outer));builder.Add(inside);write_brep(builder.Face(),sys.argv[1])
''',path,z,outer,x)
    return path


@pytest.fixture
def tooling_owner(tmp_path,cad_runtime,qt_widgets):
    app=QApplication.instance() or QApplication([]);session=PrepSession();session.new_document('Fastener automation',{'mass':'kg','length':'mm','time':'ms'})
    host=MainWindow(session,enable_viewport=False);host._allow_close=True
    dialog=CadDocumentDialog(host,enable_preview=False,worker=str(cad_runtime));host.reconstruction_cad_document_dialog=dialog
    host.start_live_ipc(tmp_path/'connection.json');owner=host._live_control;owner.policy.configure(read_level='full',write_mode='readonly')
    yield app,owner,dialog
    host._busy=False;host.stop_live_ipc();dialog.close();host.close();app.processEvents()


def call(owner,action,arguments=None,handle=None):
    return owner._request('automation.call',{'action':action,'arguments':arguments or {},'handle':owner._handle() if handle is None else handle})['result']


@contextmanager
def refuses(code):
    with pytest.raises(PrepError) as caught:yield
    assert caught.value.code==code


def wait(app,dialog):
    deadline=time.monotonic()+40
    while dialog.process is not None and time.monotonic()<deadline:app.processEvents();time.sleep(.005)
    assert dialog.process is None,dialog.status.text()


def imported(app,owner,dialog,paths):
    dialog.import_files(paths,brep_unit='mm');wait(app,dialog);assert dialog.job_status()['state']=='adopted',dialog.status.text()
    return load_document(owner.session)['data']['bodies']


def ready(app,owner,dialog,action,arguments):
    started=call(owner,action,arguments);wait(app,dialog)
    status=call(owner,'tooling.status',{'plan_id':started['plan_id']})
    assert status['state']=='candidate',status
    return started,status


def test_actual_washer_candidate_approval_exact_geometry_one_undo_save_reopen(tooling_owner,cad_runtime,tmp_path):
    app,owner,dialog=tooling_owner;s=owner.session;source=plate(cad_runtime,tmp_path/'plate.brep');original=source.read_bytes()
    body=imported(app,owner,dialog,[source])[0];before=s.document.tokens();revision=s.document.revision
    started,status=ready(app,owner,dialog,'tooling.prepare_washers',{'body':body['uid']})
    assert s.document.tokens()==before and status['counts']['rings']==1
    with refuses('read_only'):call(owner,'cad.make_washers',{'plan_id':started['plan_id']})
    owner.policy.configure(write_mode='ask')
    with refuses('approval_required'):call(owner,'cad.make_washers',{'plan_id':started['plan_id']})
    pending=next(iter(owner.policy.pending.values()));assert pending.params['arguments']['expected']==status['counts']
    owner.policy.decide(pending.id,True);result=owner._request(pending.action,pending.params)['result']
    assert result['state']=='applied' and result['one_undo'] and s.document.revision==revision+1
    assert load_document(s)['data']['bodies'][0]['topology']['face_count']==2
    body,path=materialize(s,tmp_path/'made')[0];measure=tmp_path/'measure.json'
    occ(cad_runtime,'''import sys,json
from OCC.Core.TopAbs import TopAbs_EDGE
from OCC.Core.TopoDS import topods
from OCC.Core.BRepAdaptor import BRepAdaptor_Curve
from OCC.Core.GeomAbs import GeomAbs_Circle
from caelab_prep.reconstruction.cad.io import read_shape
from caelab_prep.reconstruction.cad.operations import subshapes
from caelab_prep.reconstruction.cad.audit import surface_area
shape=read_shape(sys.argv[1]);radii=[]
for edge in subshapes(shape,TopAbs_EDGE):
 c=BRepAdaptor_Curve(topods.Edge(edge))
 if c.GetType()==GeomAbs_Circle:radii.append(c.Circle().Radius())
json.dump({'radii':radii,'area':surface_area(shape)},open(sys.argv[2],'w'))
''',path,measure)
    metric=json.loads(measure.read_text());assert any(abs(r-6)<1e-9 for r in metric['radii'])
    assert metric['area']==pytest.approx(np.pi*(100-9),rel=1e-10)
    after=s.document.tokens();s.undo();assert s.document.tokens()==before;s.redo();assert s.document.tokens()==after
    project=tmp_path/'washers.caeprep';s.save_project(project);reopened=PrepSession();reopened.open_project(project)
    assert load_document(reopened)['data']['bodies'][0]['topology']['face_count']==2 and source.read_bytes()==original
    owner.policy.configure(write_mode='free')
    with pytest.raises(PrepError):call(owner,'cad.make_washers',{'plan_id':started['plan_id']})
    assert s.document.tokens()==after


def add_rings(session,count=1):
    mat=session.create_material('Own steel',7.8e-6,210000,.3)['card_id'];prop=session.create_shell_property('Own plate',1)['card_id']
    points=[];parts=[];angles=np.arange(16)*2*np.pi/16
    for pair in range(count):
        for height in (0,10):
            start=len(points);points.extend([[30*pair+r*np.cos(a),r*np.sin(a),height] for r in (3,6) for a in angles])
            quads=[[start+k,start+16+k,start+16+(k+1)%16,start+(k+1)%16] for k in range(16)]
            parts.append({'name':f'Plate {pair} at {height}','blocks':{'quad':quads},'material_id':mat,'property_id':prop})
    return adopt_generated_parts(session,np.array(points),parts,length_unit='mm')


@pytest.mark.parametrize('count',[1,101])
def test_actual_mesh_rivets_all_groups_native_cards_and_single_undo(tooling_owner,count,tmp_path):
    app,owner,dialog=tooling_owner;s=owner.session;add_rings(s,count);before=s.document.tokens();revision=s.document.revision
    started,status=ready(app,owner,dialog,'tooling.prepare_rivets',{'discovery':'mesh'})
    assert s.document.tokens()==before and status['counts']['groups']==count
    assert status['counts']['rbe2_cards']==3*count and status['counts']['new_nodes']==2*count
    owner.policy.configure(write_mode='ask')
    with refuses('approval_required'):call(owner,'connectors.create_rivets',status['apply_arguments'])
    pending=next(iter(owner.policy.pending.values()));owner.policy.decide(pending.id,True)
    result=owner._request(pending.action,pending.params)['result'];assert result['state']=='applied'
    assert s.document.revision==revision+1
    assert sum(card['keyword'].startswith('/RBE2/') for card in s.list_cards())==3*count
    assert s.describe()['node_count']==64*count+2*count
    after=s.document.tokens();s.undo();assert s.document.tokens()==before;s.redo();assert s.document.tokens()==after
    target=tmp_path/'rivets_0000.rad';s.export_rad(target);other=PrepSession();other.open_rad(target)
    assert sum(card['keyword'].startswith('/RBE2/') for card in other.list_cards())==3*count


def test_changed_model_or_reviewed_counts_cannot_reuse_a_rivet_plan(tooling_owner):
    app,owner,dialog=tooling_owner;s=owner.session;add_rings(s)
    _,status=ready(app,owner,dialog,'tooling.prepare_rivets',{'discovery':'mesh'});owner.policy.configure(write_mode='free');before=s.document.tokens()
    wrong={**status['apply_arguments'],'expected':{**status['counts'],'groups':2}}
    with pytest.raises(PrepError):call(owner,'connectors.create_rivets',wrong)
    wrong={**status['apply_arguments'],'parameters':{**status['parameters'],'axis_tol_deg':20}}
    with pytest.raises(PrepError):call(owner,'connectors.create_rivets',wrong)
    assert s.document.tokens()==before
    s.create_material('Another material',1e-6,1000,.3);after=s.document.tokens()
    stale=call(owner,'tooling.status',{'plan_id':status['plan_id']})
    assert stale['state']=='stale' and 'apply_arguments' not in stale
    with pytest.raises(PrepError):call(owner,'connectors.create_rivets',status['apply_arguments'])
    assert s.document.tokens()==after


def test_candidate_asset_change_after_approval_is_atomic_and_spends_approval(tooling_owner,cad_runtime,tmp_path):
    app,owner,dialog=tooling_owner;s=owner.session;body=imported(app,owner,dialog,[plate(cad_runtime,tmp_path/'plate.brep')])[0]
    _,status=ready(app,owner,dialog,'tooling.prepare_washers',{'body':body['uid']});owner.policy.configure(write_mode='ask')
    with refuses('approval_required'):call(owner,'cad.make_washers',status['apply_arguments'])
    pending=next(iter(owner.policy.pending.values()));owner.policy.decide(pending.id,True)
    adapter=owner.automation.adapters['cad.make_washers'];plan=adapter.plans[status['plan_id']];asset=plan['folder']/next(iter(plan['assets']));raw=asset.read_bytes();asset.write_bytes(raw+b'changed')
    before=s.document.tokens()
    with pytest.raises(PrepError):owner._request(pending.action,pending.params)
    assert s.document.tokens()==before and not owner.policy._approved
    asset.write_bytes(raw)
    with refuses('approval_required'):call(owner,'cad.make_washers',status['apply_arguments'])


def test_actual_cad_rims_use_explicit_bindings_and_report_unmeshed_group(tooling_owner,cad_runtime,tmp_path):
    app,owner,dialog=tooling_owner;s=owner.session
    locations=[(0,0),(0,10),(30,0),(30,10)]
    bodies=imported(app,owner,dialog,[plate(cad_runtime,tmp_path/f'body-{i}.brep',x=x,z=z,outer=6) for i,(x,z) in enumerate(locations)])
    mat=s.create_material('Own steel',7.8e-6,210000,.3)['card_id'];prop=s.create_shell_property('Own shell',1)['card_id']
    points=[];parts=[];angles=np.arange(16)*2*np.pi/16
    for body,(x,z) in zip(bodies[:3],locations[:3]):
        _,source=materialize(s,tmp_path/'cad-input',body['uid'])[0];digest=hashlib.sha256(source.read_bytes()).hexdigest();start=len(points)
        points.extend([[x+r*np.cos(a),r*np.sin(a),z] for r in (3,6) for a in angles])
        quads=[[start+k,start+16+k,start+16+(k+1)%16,start+(k+1)%16] for k in range(16)]
        binding={'cad_uid':body['uid'],'shape_path':str(source),'shape_sha256':digest,'body_id':'face:0','body_ids':['face:0'],
            'face_ids':[0],'face_body_ids':{'0':['face:0']},'ownership':'occt-topology','length_unit':'mm'}
        parts.append({'name':'Bound annulus','blocks':{'quad':quads},'material_id':mat,'property_id':prop,'cad_binding':binding,'cad_face_ids':{'quad':[0]*16}})
    adopt_generated_parts(s,np.asarray(points),parts,length_unit='mm');before=s.document.tokens()
    _,status=ready(app,owner,dialog,'tooling.prepare_rivets',{})
    assert status['counts']['bodies']==[body['uid'] for body in bodies]
    assert status['counts']['holes']==4 and status['counts']['groups']==1 and status['counts']['skipped_unmeshed']==1
    assert status['skipped'][0]['unmeshed_bodies']==[bodies[3]['uid']]
    assert s.document.tokens()==before
    owner.policy.configure(write_mode='free');result=call(owner,'connectors.create_rivets',status['apply_arguments'])
    assert result['created']['rbe2_cards']==3 and len(result['skipped'])==1
    assert sum(card['keyword'].startswith('/RBE2/') for card in s.list_cards())==3
    s.undo();assert s.document.tokens()==before


def test_partial_body_bindings_keep_unmeshed_faces_and_join_split_part_rims(tooling_owner,cad_runtime,tmp_path):
    app,owner,dialog=tooling_owner;s=owner.session;paths=[]
    for index,z in enumerate((0,10)):
        first=plate(cad_runtime,tmp_path/f'left-{index}.brep',z=z,outer=6)
        second=plate(cad_runtime,tmp_path/f'right-{index}.brep',z=z,x=30,outer=6)
        compound=tmp_path/f'compound-{index}.brep'
        occ(cad_runtime,'''import sys
from OCC.Core.BRep import BRep_Builder
from OCC.Core.TopoDS import TopoDS_Compound
from caelab_prep.reconstruction.cad.io import read_shape,write_brep
shape=TopoDS_Compound();builder=BRep_Builder();builder.MakeCompound(shape)
for path in sys.argv[1:3]:builder.Add(shape,read_shape(path))
write_brep(shape,sys.argv[3])
''',first,second,compound);paths.append(compound)
    bodies=imported(app,owner,dialog,paths)
    mat=s.create_material('Own steel',7.8e-6,210000,.3)['card_id'];prop=s.create_shell_property('Own shell',1)['card_id']
    points=[];parts=[];angles=np.arange(16)*2*np.pi/16
    for body,z in zip(bodies,(0,10)):
        _,source=materialize(s,tmp_path/'bound-input',body['uid'])[0];digest=hashlib.sha256(source.read_bytes()).hexdigest();start=len(points)
        points.extend([[r*np.cos(a),r*np.sin(a),z] for r in (3,6) for a in angles])
        quads=[[start+k,start+16+k,start+16+(k+1)%16,start+(k+1)%16] for k in range(16)]
        binding={'cad_uid':body['uid'],'shape_path':str(source),'shape_sha256':digest,'body_id':'face:0','body_ids':['face:0'],
            'face_ids':[0],'face_body_ids':{'0':['face:0']},'ownership':'occt-topology','length_unit':'mm'}
        for segment in (quads[:8],quads[8:]):
            parts.append({'name':'Partial rim','blocks':{'quad':segment},'material_id':mat,'property_id':prop,
                'cad_binding':binding,'cad_face_ids':{'quad':[0]*8}})
    adopt_generated_parts(s,np.asarray(points),parts,length_unit='mm')
    _,status=ready(app,owner,dialog,'tooling.prepare_rivets',{})
    assert status['counts']['holes']==4 and status['counts']['groups']==1 and status['counts']['skipped_unmeshed']==1
    owner.policy.configure(write_mode='free');call(owner,'connectors.create_rivets',status['apply_arguments'])
    groups=[card for card in s.list_cards() if card['keyword'].startswith('/GRNOD/')]
    members=[s.group_members(card['id'])['member_ids'] for card in groups]
    assert sorted(len(row) for row in members)==[1,16,16]


def test_failed_washer_annulus_and_cancelled_candidate_never_change_geometry(tooling_owner,cad_runtime,tmp_path):
    app,owner,dialog=tooling_owner;s=owner.session;body=imported(app,owner,dialog,[plate(cad_runtime,tmp_path/'plate.brep')])[0]
    before=s.document.tokens();started=call(owner,'tooling.prepare_washers',{'body':body['uid'],'pad':9});wait(app,dialog)
    status=call(owner,'tooling.status',{'plan_id':started['plan_id']});assert status['state']=='failed' and 'boundary' in status['error']
    assert s.document.tokens()==before and not owner.policy.pending
    started=call(owner,'tooling.prepare_washers',{'body':body['uid']});owner.policy.configure(write_mode='free')
    assert call(owner,'cad.cancel',{'job_id':started['job_id'],'cancel_token':started['cancel_token']})['cancellation_requested']
    wait(app,dialog);status=call(owner,'tooling.status',{'plan_id':started['plan_id']})
    assert status['state']=='cancelled' and s.document.tokens()==before


def test_read_grant_busy_and_worker_allowlist_are_enforced_before_start(tooling_owner):
    app,owner,dialog=tooling_owner;add_rings(owner.session);before=owner.session.document.tokens()
    owner.policy.configure(read_level='structure')
    with refuses('read_permission'):call(owner,'tooling.prepare_rivets',{'discovery':'mesh'})
    owner.policy.configure(read_level='full');owner.host._busy=True
    with refuses('owner_busy'):call(owner,'tooling.prepare_rivets',{'discovery':'mesh'})
    owner.host._busy=False
    with pytest.raises(ValueError,match='Unknown isolated'):dialog.start_job({},worker_module='untrusted.code')
    assert dialog.process is None and owner.session.document.tokens()==before


@pytest.mark.parametrize('arguments',[{'discovery':'mesh','parts':[1,1]}, {'area_ratio':0}, {'rim_tolerance':0}, {'d_min':20,'d_max':2}, {'min_span':30,'max_span':20}, {'discovery':'mesh','worker_module':'arbitrary.code'}])
def test_invalid_tooling_parameters_do_not_launch_a_worker(tooling_owner,arguments):
    app,owner,dialog=tooling_owner;before=owner.session.document.tokens()
    with pytest.raises(PrepError):call(owner,'tooling.prepare_rivets',arguments)
    assert dialog.process is None and owner.session.document.tokens()==before
