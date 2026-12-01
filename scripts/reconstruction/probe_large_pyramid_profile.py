#!/usr/bin/env python3
"""Bounded saved Head GUI -> fresh-process export/run -> native-field review.

No CAD or mesh generation. All existing inputs remain byte-identical. Each
phase has its own process, while one wall/RSS supervisor covers the complete
operation. A failed phase is retained and stops all following phases.
"""
from __future__ import annotations
import argparse
from collections import Counter
import gc
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback

import numpy as np

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'src'),str(ROOT/'tests')]
from complex_mesh_session_check import Stages,capture,digest,session_snapshot,write_json
from netgen_hybrid_session_check import select_file,wait_task

EXPECTED_COUNTS={4:115094,5:4059,7:3906}
FAMILY={4:'tetra',5:'hexahedron',7:'pyramid'}


def load_config(folder):return json.loads((folder/'config.json').read_text())


def original_files(config):
    report=Path(config['candidate']);data=json.loads(report.read_text())
    paths={p for p in report.parent.rglob('*') if p.is_file()}
    paths.update(p for p in Path(config['boundary']).rglob('*') if p.is_file())
    paths.add(Path(data['source_original_path']))
    return {str(p):digest(p) for p in sorted(paths)}


def source_files():
    helpers=[ROOT/'scripts/reconstruction'/name for name in
             ('complex_mesh_session_check.py','netgen_hybrid_session_check.py')]
    helpers.extend(ROOT/'tests'/name for name in ('test_generated_solid_adoption.py','test_generated_mixed_solver.py'))
    return {str(p.relative_to(ROOT)):digest(p) for p in sorted([Path(__file__),*helpers,*(ROOT/'src/caelab_prep').rglob('*.py')])}


def app_instance():
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs)
    return QApplication.instance() or QApplication([])


def selection(config):
    from caelab_prep.application.solver_capabilities import EXPERIMENTAL_PYRAMID_PROFILE_ID,select_solver_profile
    runtime=Path(config['solver'])
    return select_solver_profile(EXPERIMENTAL_PYRAMID_PROFILE_ID,
        runtime/'exec/starter_linux64_gf_db',runtime/'exec/engine_linux64_gf_db')


def expected_native(folder,candidate,adopted,archive,session):
    """Preserve all native identities and the source CAD triangle/face mapping."""
    from caelab_prep.radioss.modeling import real
    native=candidate.native;node_map=adopted['node_id_map'];element_map=adopted['element_id_map']
    ids=np.array([node_map[node.id] for node in native.nodes],np.int64)
    points=np.array([[float(real(v)) for v in node.xyz] for node in native.nodes])
    original=np.array([node.xyz for node in native.nodes])
    order=np.argsort(ids);ids,points,original=ids[order],points[order],original[order]
    rows=np.full((len(native.elements),11),-1,np.int64)
    assert len(native.parts)==1
    cards={card['id']:card for card in session.list_cards()}
    part_ids={key:int(cards[value]['keyword'].split('/')[2]) for key,value in adopted['part_id_map'].items()}
    for i,cell in enumerate(native.elements):
        conn=[node_map[n] for n in cell.node_ids]
        rows[i,:3]=[element_map[cell.id],cell.element_type,part_ids[cell.part_uuid]]
        rows[i,3:3+len(conn)]=conn
    rows=rows[np.argsort(rows[:,0])]
    report=candidate.report
    source_map=dict(report['preparation']['source_volume_map'][0]['source_node_map'])
    source_indices=np.array(sorted(source_map),np.int64)
    mapped=np.array([node_map[source_map[int(i)]] for i in source_indices],np.int64)
    source_coordinates=archive.mesh.points[source_indices]
    stored=original[np.searchsorted(ids,mapped)]
    delta=np.abs(stored-source_coordinates)
    ulp=np.abs(np.spacing(source_coordinates));ulp[ulp==0]=np.nextafter(0.,1.)
    assert np.all(delta<=8*ulp)
    boundary=np.array([[node_map[source_map[int(n)]] for n in tri] for tri in archive.mesh.triangles],np.int64)
    faces=np.asarray(archive.mesh.face_ids,np.int64)
    assert len(boundary)==39780 and set(map(int,faces))==set(range(172))
    np.savez_compressed(folder/'expected-native.npz',node_ids=ids,points=points,source_points=original,
        elements=rows,boundary_triangles=boundary,boundary_face_ids=faces,
        source_boundary_indices=source_indices,source_boundary_native_ids=mapped,
        source_boundary_points=source_coordinates)
    return {'nodes':len(ids),'cells':len(rows),'counts':dict(Counter(map(int,rows[:,1]))),
        'parts':1,'cad_faces':172,'fixed_triangles':39780,'source_boundary_max_component_error':float(delta.max()),
        'source_boundary_max_ulps':float((delta/ulp).max()),
        'native_field_rounding_max_mm':float(np.max(np.abs(points-original))),
        'candidate_report':str(candidate.report_path),'expected_arrays_sha256':digest(folder/'expected-native.npz')}


def gui(folder,config,stages):
    from PySide6.QtCore import QSettings,QTimer,Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QPushButton,QScrollArea
    from caelab_prep.application import PrepSession
    from caelab_prep.application.solver_capabilities import EXPERIMENTAL_PYRAMID_PROFILE_ID
    from caelab_prep.ui.main_window import MainWindow
    app=app_instance();session=PrepSession()
    with stages.step('gui_startup'):
        session.new_document('V6 Head mixed rigid translation',{'mass':'Mg','length':'mm','time':'s'})
        material=session.create_material('Steel',7.8e-9,210000.,.3)['card_id']
        host=MainWindow(session=session,settings=QSettings(str(folder/'main.ini'),QSettings.IniFormat),ui_language='ko',theme_mode='light')
        host.resize(1440,960);host.show();app.processEvents()
    failures=[];observed={}
    def interact():
        dialog=host.mesh_workflow.dialog
        try:
            dialog.resize(1440,960);dialog.output.setText(str(folder/'recovered'))
            with stages.step('actual_boundary_file_picker') as row:
                select_file(dialog._browse_buttons[0],Path(config['boundary'])/'archive.json',folder/'boundary-picker.png',app)
                wait_task(dialog,180000)
                assert dialog.archive is not None,dialog.error.text()
                mesh=dialog.archive.mesh
                assert mesh.report['face_count']==172 and len(mesh.triangles)==39780
                row.update(faces=172,triangles=39780,solids=mesh.report['solid_count'])
            with stages.step('actual_candidate_file_picker_and_vtk') as row:
                select_file(dialog.open_button,Path(config['candidate']),folder/'candidate-picker.png',app)
                wait_task(dialog,180000)
                candidate=dialog.candidate
                assert candidate is not None,dialog.error.text()
                assert Counter(cell.element_type for cell in candidate.native.elements)==EXPECTED_COUNTS
                assert len(candidate.native.nodes)==35675
                assert dialog.viewport._grid.GetNumberOfCells()==123059
                row.update(nodes=35675,cells=123059,vtk_cells=123059)
            with stages.step('actual_executable_choice_and_explicit_profile'):
                selector=dialog.solver_selection
                selector.selector.profile.setCurrentIndex(selector.selector.profile.findData(EXPERIMENTAL_PYRAMID_PROFILE_ID))
                buttons=selector.paths.findChildren(QPushButton)
                assert len(buttons)==2
                runtime=Path(config['solver'])/'exec'
                select_file(buttons[0],runtime/'starter_linux64_gf_db',folder/'starter-picker.png',app)
                select_file(buttons[1],runtime/'engine_linux64_gf_db',folder/'engine-picker.png',app)
                QTest.mouseClick(selector.selector.verify_button,Qt.MouseButton.LeftButton)
                assert selector.selection()==selection(config)
                assert '확인했습니다' in selector.selector.note.text()
                QTest.mouseClick(dialog.experimental_property_button,Qt.MouseButton.LeftButton)
                assert dialog.section.currentData(),dialog.error.text()
                dialog.material.setCurrentIndex(dialog.material.findData(material))
                dialog.inspection_bar.color_buttons['element_family'].click()
                dialog.inspection_bar.axis_buttons['y'].click();dialog.inspection_bar.slice_slider.setValue(50)
                for scroll in dialog.findChildren(QScrollArea):
                    if scroll.widget().isAncestorOf(selector):scroll.ensureWidgetVisible(selector)
                capture(dialog,dialog.viewport,folder/'head-candidate.png',app)
                assert dialog.viewport.section_slice()['axis']=='y'
            with stages.step('actual_whole_candidate_adopt') as row:
                assert dialog.adopt_button.isEnabled(),dialog.error.text()
                revision=session.describe()['revision']
                QTest.mouseClick(dialog.adopt_button,Qt.MouseButton.LeftButton);wait_task(dialog,180000)
                assert dialog.result is not None,dialog.error.text()
                assert session.describe()['revision']==revision+1
                row.update(expected_native(folder,candidate,dialog.result,dialog.archive,session))
                observed.update(adopted=dialog.result,candidate=dialog.candidate)
        except BaseException as error:
            failures.append(error);dialog.reject()
    with stages.step('actual_mesh_menu_entry') as row:
        action=host.mesh_workflow.netgen_boundary_action
        entries=[a for a in host.menuBar().actions() if a.menu() and action in a.menu().actions()]
        assert len(entries)==1
        menu=entries[0].menu()
        QTest.mouseClick(host.menuBar(),Qt.MouseButton.LeftButton,pos=host.menuBar().actionGeometry(entries[0]).center())
        assert menu.grab().save(str(folder/'mesh-menu.png'))
        QTimer.singleShot(0,interact)
        QTest.mouseClick(menu,Qt.MouseButton.LeftButton,pos=menu.actionGeometry(action).center())
        if failures:raise failures[0]
        row.update(menu=entries[0].text(),action=action.text(),entry='real Mesh menu and Qt file pickers')
    with stages.step('rigid_condition_and_project_save') as row:
        assert host.viewport._grid.GetNumberOfCells()==123059
        adopted=observed['adopted'];candidate=observed['candidate']
        assert all(session._protected(Path(p)) for p in candidate.report['original_input_paths'])
        group=session.create_node_group('All original Head nodes',tuple(adopted['node_id_map'].values()))['card_id']
        session.create_initial_velocity('Rigid translation X',group,(config['velocity'],0.,0.))
        project=folder/'head.caeprep';session.save_project(project)
        write_json(folder/'expected-session.json',session_snapshot(session))
        row.update(project=str(project),project_sha256=digest(project),bytes=project.stat().st_size,
            original_protected_paths=candidate.report['original_input_paths'])
    host._allow_close=True;host.close();app.processEvents()


def geometry_oracle(folder):
    from itertools import product
    arrays=np.load(folder/'expected-native.npz',allow_pickle=False)
    points=arrays['points'];ids=arrays['node_ids'];elements=arrays['elements']
    volumes=np.empty(len(elements));moments=np.empty((len(elements),3));minimum={}
    corners=np.array([[-1,-1,-1],[1,-1,-1],[1,1,-1],[-1,1,-1],[-1,-1,1],[1,-1,1],[1,1,1],[-1,1,1]])
    gp,weights=np.polynomial.legendre.leggauss(3)
    for typ,width in ((4,4),(5,8),(7,5)):
        mask=elements[:,1]==typ;conn=elements[mask,3:3+width]
        xyz=points[np.searchsorted(ids,conn)]
        if typ==4:
            v=np.linalg.det(np.swapaxes(xyz[:,1:]-xyz[:,:1],1,2))/6
            first=xyz.mean(axis=1)*v[:,None]
        else:
            if typ==7:xyz=xyz[:,[0,1,2,3,4,4,4,4]]
            local=xyz-xyz[:,:1];v=np.zeros(len(xyz));first=np.zeros((len(xyz),3))
            for ii in product(range(3),repeat=3):
                r=gp[list(ii)];shape=np.prod(1+corners*r,axis=1)/8
                grad=np.column_stack([corners[:,j]*np.prod(1+corners[:,[k for k in range(3) if k!=j]]*r[[k for k in range(3) if k!=j]],axis=1)/8 for j in range(3)])
                det=np.linalg.det(np.einsum('eni,nj->eij',local,grad));assert np.all(det>0)
                dv=det*np.prod(weights[list(ii)])
                v+=dv;first+=(np.einsum('n,eni->ei',shape,local)+xyz[:,0])*dv[:,None]
        assert np.all(v>0);volumes[mask]=v;moments[mask]=first;minimum[str(typ)]=float(v.min())
    volume=math.fsum(map(float,volumes));center=np.sum(moments,axis=0)/volume
    np.savez_compressed(folder/'geometry-oracle.npz',element_ids=elements[:,0],families=elements[:,1],volumes=volumes,first_moments=moments)
    return {'volume':volume,'center':center.tolist(),'minimum_cell_volume':minimum,
        'method':'analytic Tet4 and independent vectorized 3x3x3 Q1/collapsed Pyramid integration'}


def verify_export(folder,path):
    from test_generated_solid_adoption import _native
    expected=np.load(folder/'expected-native.npz',allow_pickle=False)
    nodes,cells,parts=_native(Path(path).read_bytes())
    assert len(nodes)==35675 and len(cells)==123059 and len(parts)==1
    for nid,point in zip(expected['node_ids'],expected['points']):assert nodes[int(nid)]==tuple(point)
    for row in expected['elements']:
        eid,typ,part=map(int,row[:3]);width={4:4,5:8,7:5}[typ];conn=tuple(map(int,row[3:3+width]))
        if typ==7:conn=(*conn[:4],*(conn[4],)*4)
        assert cells[eid]==(part,conn)
    return {'every_node_coordinate_and_cell_connection_checked':True,'nodes':len(nodes),'cells':len(cells),'parts':len(parts)}


def reopen_run(folder,config,stages):
    from PySide6.QtCore import QSettings
    from caelab_prep.application import PrepSession
    from caelab_prep.ui.main_window import MainWindow
    from caelab_prep.ui.mesh_workflow import SolverExportDialog
    from caelab_prep.ui.reconstruction_runner import RunnerDialog
    from test_generated_mixed_solver import _starter_mass_center
    app=app_instance();session=PrepSession();selected=selection(config)
    with stages.step('fresh_process_project_reopen_and_render') as row:
        session.open_project(folder/'head.caeprep')
        assert session_snapshot(session)==json.loads((folder/'expected-session.json').read_text())
        host=MainWindow(session=session,settings=QSettings(str(folder/'reopened.ini'),QSettings.IniFormat),ui_language='ko',theme_mode='light')
        host.resize(1440,960);host.show();app.processEvents()
        capture(host,host.viewport,folder/'head-reopened.png',app)
        assert host.viewport._grid.GetNumberOfCells()==123059
        row.update(pid=os.getpid(),native_content_equal=True,vtk_cells=123059)
    with stages.step('solver_export_and_all_native_readback') as row:
        dialog=SolverExportDialog(session,host,solver_selection=selected)
        dialog.path.setText(str(folder/'native/head_0000.rad'))
        dialog.end.setText(str(config['end_time']));dialog.interval.setText(str(config['output_interval']))
        assert dialog.apply(),dialog.error.text()
        exported=dialog.result
        row.update(verify_export(folder,exported['starter_path']))
        write_json(folder/'export.json',exported)
    with stages.step('independent_native_geometry_integrals') as row:
        oracle=geometry_oracle(folder);row.update(oracle);write_json(folder/'geometry-oracle.json',oracle)
        report=json.loads(Path(config['candidate']).read_text())
        np.testing.assert_allclose(oracle['volume'],sum(p['mesh_volume'] for p in report['parts'].values()),rtol=1e-9)
    with stages.step('actual_runner_native_and_cache') as row:
        host.reconstruction_runner_action.trigger();runner=host.reconstruction_runner_dialog
        runner.run_root.setText(str(folder/'runs'));runner.starter.setText(exported['starter_path'])
        runner.solver_root.setText(config['solver']);runner.starter_exe.setText(selected.starter_executable)
        runner.engine_exe.setText(selected.engine_executable);runner.solver_profile.set_profile_id(selected.profile_id)
        for key,field in runner.unit_fields.items():field.setCurrentText(exported['units'][key])
        runner.timeout.setValue(config['native_timeout']);runner.threads.setValue(1);runner.processes.setValue(1)
        runner.start_button.click()
        assert runner.service is not None and runner.service.snapshot() is not None,runner.status.text()
        terminal={'completed','failed','cancelled','interrupted','user_stopped'}
        while runner.service.snapshot()['state'] not in terminal:app.processEvents();time.sleep(.02)
        record=runner.service.wait(5);write_json(folder/'run-receipt.json',record)
        app.processEvents();runner.refresh();runner.grab().save(str(folder/'head-completed-run.png'))
        assert record['state']=='completed',record.get('error')
        assert record['results_file']['state']=='ready',record['results_file']
        mass_center=_starter_mass_center((Path(record['workdir'])/'head_0000.out').read_text())
        np.testing.assert_allclose(mass_center,[7.8e-9*oracle['volume'],*oracle['center']],rtol=2e-4,atol=1e-12)
        row.update(run=record['workdir'],starter_mass_center=mass_center,results=record['results_file'])
        runner.close();app.processEvents()
    host._allow_close=True;host.close();app.processEvents()


def results(folder,config,stages):
    from caelab_prep.reconstruction.results import read_animation,read_history
    from caelab_prep.reconstruction.results.animation_cache import AnimationCacheSource
    from caelab_prep.ui.reconstruction_runner import RunnerDialog
    app=app_instance();record=json.loads((folder/'run-receipt.json').read_text());run=Path(record['workdir'])
    before={str(p):digest(p) for p in run.iterdir() if p.is_file()}
    expected=np.load(folder/'expected-native.npz',allow_pickle=False);elements=expected['elements'];node_ids=expected['node_ids']
    oracle=json.loads((folder/'geometry-oracle.json').read_text());mass=7.8e-9*oracle['volume'];speed=config['velocity']
    with stages.step('all_history_rigid_translation_oracle') as row:
        history=read_history(run/'headT01',units=record['request']['units']);curves={c.name:c for c in history.curves}
        wanted={'mass':mass,'x_momentum':mass*speed,'kinetic_energy':.5*mass*speed**2};errors={}
        for key,value in wanted.items():
            actual=curves['radioss_th:global:'+key].values
            errors[key]=float(np.max(np.abs(actual/value-1)));assert errors[key]<2e-4
        ie=curves['radioss_th:global:internal_energy'].values
        errors['spurious_internal_energy_over_initial_ke']=float(np.max(np.abs(ie)) / wanted['kinetic_energy'])
        assert errors['spurious_internal_energy_over_initial_ke']<2e-4
        row.update(errors=errors,expected=wanted,curves=len(curves))
        np.savez_compressed(folder/'rigid-translation.npz',names=np.array(list(curves)),times=np.stack([c.time for c in history.curves]),values=np.stack([c.values for c in history.curves]))
    paths=sorted(run.glob('headA[0-9][0-9][0-9]'));assert paths
    source=AnimationCacheSource(record['results_file']['vtkhdf']);assert len(source)==len(paths)
    observations=[];array_folder=folder/'frame-arrays';array_folder.mkdir()
    with stages.step('all_native_animation_fields_and_cache') as row:
        for index,path in enumerate(paths):
            frame=read_animation(path,units=record['request']['units']);cached=source.frame(index)
            assert len(frame.points)==35675 and len(frame.cells)==123059
            assert Counter(map(int,frame.cell_types))=={10:115094,12:4059,14:3906}
            assert frame.cells==cached.cells and frame.time==cached.time
            for key in ('points','node_ids','element_ids','part_ids','cell_types','element_namespaces','element_id_coverage'):
                np.testing.assert_array_equal(getattr(frame,key),getattr(cached,key))
            assert set(frame.fields)==set(cached.fields)
            for key,field in frame.fields.items():
                other=cached.fields[key]
                np.testing.assert_array_equal(field.values,other.values)
                np.testing.assert_array_equal(field.coverage,other.coverage)
                assert (field.association,field.unit,field.quantity,field.basis,field.components)==(
                    other.association,other.unit,other.quantity,other.basis,other.components)
            assert {'Displacement','Velocity','Von Mises'} <= set(frame.fields)
            order=np.argsort(frame.element_ids)
            np.testing.assert_array_equal(frame.element_ids[order],elements[:,0])
            for position,native in zip(order,elements):
                width={4:4,5:8,7:5}[int(native[1])]
                assert tuple(map(int,frame.node_ids[list(frame.cells[position])]))==tuple(native[3:3+width])
                assert frame.part_ids[position]==native[2]
            np.testing.assert_array_equal(np.sort(frame.node_ids),node_ids)
            displacement=frame.fields['Displacement'].values;velocity=frame.fields['Velocity'].values
            desired=np.zeros_like(displacement);desired[:,0]=speed*frame.time
            du=float(np.max(np.abs(displacement-desired)));dv=float(np.max(np.abs(velocity-np.array([speed,0,0]))))
            vm=float(np.max(np.abs(frame.fields['Von Mises'].values)))
            # Absolute near-zero bounds for this rigid motion; no stress/strain
            # response or general deformed-geometry accuracy is inferred.
            assert du<1e-9 and dv<1e-6 and vm<1e-6,(du,dv,vm)
            np.savez_compressed(array_folder/f'frame-{index:03d}.npz',points=frame.points,node_ids=frame.node_ids,
                element_ids=frame.element_ids,part_ids=frame.part_ids,cell_types=frame.cell_types,
                displacement=displacement,velocity=velocity,von_mises=frame.fields['Von Mises'].values)
            observations.append({'path':str(path),'sha256':digest(path),'time':frame.time,'nodes':35675,'cells':123059,
                'displacement_max_abs_mm':du,'velocity_max_abs_mm_s':dv,'von_mises_max_abs_MPa':vm,
                'all_native_connectivity_and_cache_fields_equal':True})
            del frame,cached;gc.collect()
        row.update(frames=len(paths),observations=observations)
        write_json(folder/'frame-audit.json',observations)
    with stages.step('actual_saved_runner_result_button_and_native_field_selection') as row:
        runner=RunnerDialog(run_root=folder/'runs');runner.show();runner.load_records();runner.refresh()
        assert runner.result_button.isEnabled();runner.result_button.click()
        dialog=runner.result_dialog;assert dialog is not None
        while dialog._loading:app.processEvents();time.sleep(.01)
        assert dialog.frame is not None,dialog.status.text()
        dialog.select_frame(len(paths)-1)
        while dialog._loading:app.processEvents();time.sleep(.01)
        fields=[]
        for key,upper in (('Displacement',speed*config['end_time']),('Velocity',speed),('Von Mises',1e-6)):
            dialog.field.setCurrentIndex(dialog.field.findData(key));dialog.component.setCurrentIndex(dialog.component.findData(0))
            dialog.auto_range.setChecked(False);dialog.clim_low.setValue(0);dialog.clim_high.setValue(upper)
            dialog.edges.setChecked(False);dialog.render_frame();app.processEvents()
            assert dialog.field.currentData()==key and dialog._render_error is None,dialog._render_error
            assert dialog._grid.GetNumberOfCells()==123059
            name={'Displacement':'head-displacement','Velocity':'head-velocity','Von Mises':'head-von-mises'}[key]
            assert dialog.grab().save(str(folder/(name+'.png')))
            fields.append({'name':key,'association':dialog.frame.fields[key].association,'unit':dialog.frame.fields[key].unit,
                'fixed_range':list(dialog._pick_actors[0].GetMapper().GetScalarRange())})
        row.update(fields=fields,frames=len(dialog.paths),last_frame=dialog.frame_label.text(),qt_platform=app.platformName(),dpr=dialog.devicePixelRatioF())
        runner.close();app.processEvents()
    assert before=={str(p):digest(p) for p in run.iterdir() if p.is_file()}
    write_json(folder/'result-inspection-run-hashes.json',before)


def supervise(folder,worker,deadline,memory_bytes):
    import psutil
    start=time.monotonic();peak=0;reason=None;stage_peaks={};samples=0
    env=dict(os.environ,QT_QPA_PLATFORM='offscreen',OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1',PYTHONFAULTHANDLER='1',
             XDG_CONFIG_HOME=str(folder/'settings'),CAELAB_NETGEN_ROOT=load_config(folder)['netgen_root'])
    with (folder/(worker+'.log')).open('w') as log:
        process=subprocess.Popen([sys.executable,str(Path(__file__).resolve()),'--worker',worker,'--output',str(folder)],env=env,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
        root=psutil.Process(process.pid)
        while process.poll() is None:
            try:tree=[root,*root.children(recursive=True)]
            except psutil.NoSuchProcess:tree=[]
            rss=0
            for child in tree:
                try:rss+=child.memory_info().rss
                except psutil.NoSuchProcess:pass
            samples+=1;peak=max(peak,rss)
            active=folder/'active-stage.json'
            if active.exists():
                stage=json.loads(active.read_text())
                if stage['pid']==process.pid:stage_peaks[stage['name']]=max(stage_peaks.get(stage['name'],0),rss)
            if time.monotonic()>deadline:reason='whole_wall_timeout'
            if rss>memory_bytes:reason='process_tree_rss_limit'
            if reason:
                for child in reversed(tree):
                    try:child.kill()
                    except psutil.NoSuchProcess:pass
                break
            time.sleep(.02)
        process.wait()
    path=folder/(worker+'.json');result=json.loads(path.read_text()) if path.exists() else {'status':'failed','stages':[]}
    result.update(wall_seconds=time.monotonic()-start,peak_tree_rss_bytes=peak,samples=samples,exit_code=process.returncode,stop_reason=reason)
    if process.returncode or reason:result['status']='failed'
    for row in result['stages']:
        row['peak_tree_rss_bytes']=stage_peaks.get(row['name'])
        if row['status']=='running':row['status']='interrupted'
    write_json(path,result);return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True);parser.add_argument('--candidate',type=Path);parser.add_argument('--boundary',type=Path)
    parser.add_argument('--solver',type=Path);parser.add_argument('--netgen-root',type=Path)
    parser.add_argument('--whole-timeout',type=float,default=420);parser.add_argument('--native-timeout',type=float,default=120)
    parser.add_argument('--memory-gib',type=float,default=2.5);parser.add_argument('--worker',choices=('gui','reopen_run','results'))
    args=parser.parse_args();folder=args.output.resolve()
    if args.worker:
        stages=Stages(folder,args.worker)
        try:
            globals()[args.worker](folder,load_config(folder),stages);stages.result['status']='passed'
        except BaseException as error:stages.result.update(status='failed',error=f'{type(error).__name__}: {error}',traceback=traceback.format_exc())
        stages.save();return 0 if stages.result['status']=='passed' else 1
    if any(p is None for p in (args.candidate,args.boundary,args.solver,args.netgen_root)):parser.error('All existing input/runtime paths are required')
    folder.mkdir(parents=True,exist_ok=False)
    config={key:str(getattr(args,key).resolve()) for key in ('candidate','boundary','solver','netgen_root')}
    config.update(native_timeout=args.native_timeout,velocity=100.,end_time=1e-6,output_interval=1e-7)
    write_json(folder/'config.json',config)
    from importlib.metadata import version
    before=source_files();inputs=original_files(config);start=time.monotonic()
    result={'status':'running','product_base':'4c916ab1b92f7c46e95596ce58695403ee5df7ad',
        'probe_head':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        'source_before':before,'input_before':inputs,'whole_timeout_seconds':args.whole_timeout,
        'native_stage_timeout_seconds':args.native_timeout,'tree_rss_limit_bytes':int(args.memory_gib*1024**3),
        'rss_definition':'20 ms sampled sum of one phase process and descendants; shared pages may be counted twice',
        'threads':1,'python':sys.executable,'packages':{key:version(key) for key in ('numpy','PySide6','vtk','h5py','meshioplusplus')},'workers':[],
        'scope':'saved real Head GUI/fresh-process recovery/native rigid translation/U,V,VM; no meshing or deformed response claim'}
    for worker in ('gui','reopen_run','results'):
        observed=supervise(folder,worker,start+args.whole_timeout,result['tree_rss_limit_bytes'])
        result['workers'].append(observed);write_json(folder/'summary.json',result)
        if observed['status']!='passed':break
    result.update(wall_seconds=time.monotonic()-start,source_unchanged=source_files()==before,input_unchanged=original_files(config)==inputs)
    result['peak_tree_rss_bytes']=max(w['peak_tree_rss_bytes'] for w in result['workers'])
    result['status']='passed' if len(result['workers'])==3 and all(w['status']=='passed' for w in result['workers']) and result['source_unchanged'] and result['input_unchanged'] else 'failed'
    write_json(folder/'summary.json',result)
    print(json.dumps({k:result[k] for k in ('status','wall_seconds','peak_tree_rss_bytes','source_unchanged','input_unchanged')}))
    return 0 if result['status']=='passed' else 1


if __name__=='__main__':raise SystemExit(main())
