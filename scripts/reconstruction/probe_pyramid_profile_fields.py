#!/usr/bin/env python3
"""One native affine mixed run through the default Engine exporter and Qt.

The authored Hex/Pyramid/Tet fixture has an independent affine oracle. Existing
recordings can be inspected again without solver execution. Never overwrite an
output directory or substitute generated fields for missing native arrays.
"""
from __future__ import annotations
import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import time

import numpy as np

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'src'),str(ROOT/'tests')]
from caelab_prep.application import PrepSession
from caelab_prep.application.solver_capabilities import (
    EXPERIMENTAL_PYRAMID_PROFILE_ID,requirement_comment,requirement_for_selection,select_solver_profile)
from caelab_prep.reconstruction.results import read_animation,read_history
from test_generated_mixed_solver import _deck,_geometry,_mass_center,_starter_mass_center


def digest(path): return sha256(Path(path).read_bytes()).hexdigest()


def inspect(output,record,app):
    from caelab_prep.ui.reconstruction_runner import RunnerDialog
    from caelab_prep.reconstruction.results.animation_cache import AnimationCacheSource
    run=Path(record['workdir']);before={str(p):digest(p) for p in run.iterdir() if p.is_file()}
    paths=sorted(run.glob('patchA[0-9][0-9][0-9]'))
    assert paths and record['results_file']['state']=='ready',record['results_file']
    units=record['request']['units'];frames=[read_animation(path,units=units) for path in paths]
    native_nodes,native_bricks,native_tetra,_=_geometry('mixed')
    reference=np.array(native_nodes);rate=10.;young=210000.;poisson=.3
    native_connections={eid:conn[:5] if len(set(conn))==5 else conn for eid,conn in native_bricks+native_tetra}
    c11=young*(1-poisson)/((1+poisson)*(1-2*poisson));vm_rate=young/(1+poisson)*rate
    volume=1+1/3+1/8;expected_mass=7.8e-9*volume
    data={};native_fields=[];comparisons=[]
    for index,frame in enumerate(frames):
        assert Counter(map(int,frame.cell_types))=={10:1,12:1,14:1}
        assert {'Displacement','Velocity','Von Mises'} <= set(frame.fields),tuple(frame.fields)
        assert frame.fields['Displacement'].association==frame.fields['Velocity'].association=='node'
        assert frame.fields['Von Mises'].association=='element'
        np.testing.assert_array_equal(np.sort(frame.node_ids),np.arange(1,len(reference)+1))
        assert set(map(int,frame.element_ids))==set(native_connections)
        for eid,conn,part in zip(frame.element_ids,frame.cells,frame.part_ids):
            assert tuple(map(int,frame.node_ids[list(conn)]))==tuple(native_connections[int(eid)]) and part==1
        points=reference[frame.node_ids-1]
        expected_displacement=np.zeros_like(points);expected_displacement[:,0]=points[:,0]*rate*frame.time
        expected_velocity=np.zeros_like(points);expected_velocity[:,0]=points[:,0]*rate
        if frame.time==0:expected_velocity[:]=0  # no initial velocity card; pre-step state
        displacement=frame.fields['Displacement'].values;velocity=frame.fields['Velocity'].values
        von_mises=frame.fields['Von Mises'].values.ravel()
        data[f'frame_{index:02d}_points']=frame.points
        data[f'frame_{index:02d}_displacement']=displacement
        data[f'frame_{index:02d}_velocity']=velocity
        data[f'frame_{index:02d}_von_mises']=von_mises
        data[f'frame_{index:02d}_expected_displacement']=expected_displacement
        data[f'frame_{index:02d}_expected_velocity']=expected_velocity
        native_fields.append({'file':str(paths[index]),'sha256':digest(paths[index]),'time':frame.time,
            'fields':{key:{'association':field.association,'components':field.components,'unit':field.unit}
                      for key,field in frame.fields.items()}})
        comparisons.append({'time':frame.time,'displacement_max_abs':float(np.max(np.abs(displacement-expected_displacement))),
            'velocity_max_abs':float(np.max(np.abs(velocity-expected_velocity))),
            'von_mises_expected':vm_rate*frame.time,'von_mises_actual':von_mises.tolist(),
            'von_mises_relative_errors':None if frame.time==0 else (von_mises/(vm_rate*frame.time)-1).tolist()})
        np.testing.assert_allclose(displacement,expected_displacement,rtol=2e-4,atol=1e-10)
        np.testing.assert_allclose(velocity,expected_velocity,rtol=2e-4,atol=1e-10)
        np.testing.assert_allclose(von_mises,vm_rate*frame.time,rtol=2e-4,atol=1e-9)
    data['times']=np.array([f.time for f in frames]);data['node_ids']=frames[0].node_ids
    data['element_ids']=frames[0].element_ids;data['part_ids']=frames[0].part_ids;data['cell_types']=frames[0].cell_types
    data['offsets']=np.r_[0,np.cumsum([len(c) for c in frames[0].cells])]
    data['connectivity']=np.array([node for conn in frames[0].cells for node in conn])
    np.savez_compressed(output/'animation-oracle.npz',**data)
    (output/'animation-oracle.json').write_text(json.dumps({'native_fields':native_fields,'comparisons':comparisons},indent=2)+'\n')
    # Retain the final-state checks explicitly as the fixed physical gate.
    last=frames[-1];last_row=comparisons[-1]
    assert last.time>0
    np.testing.assert_allclose(last.fields['Displacement'].values,data[f'frame_{len(frames)-1:02d}_expected_displacement'],rtol=2e-4,atol=1e-10)
    np.testing.assert_allclose(last.fields['Velocity'].values,data[f'frame_{len(frames)-1:02d}_expected_velocity'],rtol=2e-4,atol=1e-10)
    np.testing.assert_allclose(last.fields['Von Mises'].values,vm_rate*last.time,rtol=2e-4,atol=1e-9)
    history=read_history(run/'patchT01',units=units);curves={c.name:c for c in history.curves}
    expected={'radioss_th:global:mass':expected_mass}
    t=float(curves['radioss_th:global:internal_energy'].time[-1]);strain=rate*t
    expected['radioss_th:global:internal_energy']=.5*c11*strain**2*volume
    for eid,vol in ((1,1.),(2,1/3),(3,1/8)):
        expected[f'radioss_th:brick:1:{eid}:SX']=c11*strain
        expected[f'radioss_th:brick:1:{eid}:var11']=vol*(1+strain)
    physics={}
    for name,wanted in expected.items():
        actual=float(curves[name].values[-1]);error=actual/wanted-1
        assert abs(error)<2e-4,(name,error)
        physics[name]={'actual':actual,'expected':wanted,'relative_error':error}
    np.testing.assert_allclose(_starter_mass_center((run/'patch_0000.out').read_text()),
        [expected_mass,*_mass_center('mixed')],rtol=2e-4,atol=1e-12)
    np.savez_compressed(output/'history-oracle.npz',names=np.array(list(curves)),
        times=np.stack([c.time for c in history.curves]),values=np.stack([c.values for c in history.curves]))
    source=AnimationCacheSource(record['results_file']['vtkhdf'])
    assert len(source)==len(frames)
    for index,frame in enumerate(frames):
        cached=source.frame(index)
        assert cached.cells==frame.cells and cached.time==frame.time
        for name,field in frame.fields.items():np.testing.assert_array_equal(cached.fields[name].values,field.values)
        for name in ('points','node_ids','element_ids','part_ids','cell_types'):
            np.testing.assert_array_equal(getattr(cached,name),getattr(frame,name))
    runner=RunnerDialog(run_root=run.parent);runner.show();runner.load_records();runner.refresh()
    def wait(predicate):
        deadline=time.monotonic()+30
        while not predicate():
            app.processEvents();time.sleep(.01)
            if time.monotonic()>deadline:raise TimeoutError('Qt result did not settle')
        app.processEvents()
    try:
        assert runner.run_id==run.name and runner.result_button.isEnabled()
        runner.result_button.click();wait(lambda:runner.result_dialog is not None)
        dialog=runner.result_dialog;wait(lambda:dialog.frame is not None and not dialog._loading)
        dialog.select_frame(len(frames)-1);wait(lambda:not dialog._loading)
        for name,filename in (('Displacement','displacement'),('Velocity','velocity'),('Von Mises','von-mises')):
            dialog.field.setCurrentIndex(dialog.field.findData(name))
            dialog.component.setCurrentIndex(dialog.component.findData(0))
            dialog.auto_range.setChecked(False);dialog.clim_low.setValue(0)
            dialog.clim_high.setValue({'Displacement':rate*1e-5,'Velocity':rate,'Von Mises':vm_rate*1e-5}[name])
            dialog.edges.setChecked(True);dialog.render_frame();app.processEvents()
            assert dialog.field.currentData()==name and dialog._render_error is None,dialog._render_error
            np.testing.assert_array_equal(dialog.frame.fields[name].values,last.fields[name].values)
            assert dialog._grid.GetNumberOfCells()==3
            dialog.grab().save(str(output/(filename+'.png')))
    finally:runner.close();app.processEvents()
    assert before=={str(p):digest(p) for p in run.iterdir() if p.is_file()}
    summary={'scope':'one authored 3-cell affine model; actual default Engine exporter/Runner/native fields/cache/Qt',
        'run':str(run),'native_run_count':1,'mesher_run_count':0,'nodes':len(reference),'cells':3,
        'animation_frames':len(frames),'final_animation':last_row,'physics':physics,
        'all_frame_affine_fields_within_2e_4':True,
        'all_frame_displacement_max_abs':max(row['displacement_max_abs'] for row in comparisons),
        'all_frame_velocity_max_abs':max(row['velocity_max_abs'] for row in comparisons),
        'cache':record['results_file'],'all_native_fields_equal_in_cache':True,'qt_selected_native_fields':['Displacement','Velocity','Von Mises'],
        'original_run_hashes':before,'run_files_unchanged_by_inspection':True,'qt_platform':app.platformName(),
        'source_starter_sha256':digest(output/'input/patch_0000.rad'),'exported_engine_sha256':digest(output/'native/patch_0001.rad')}
    (output/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
    print(json.dumps({key:value for key,value in summary.items() if key!='original_run_hashes'},indent=2))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True);parser.add_argument('--solver',type=Path)
    parser.add_argument('--inspect-existing',action='store_true');args=parser.parse_args()
    output=args.output.resolve()
    if not args.inspect_existing:output.mkdir(parents=True,exist_ok=False)
    os.environ['XDG_CONFIG_HOME']=str(output/'settings')
    from PySide6.QtWidgets import QApplication
    from caelab_prep.ui.mesh_workflow import SolverExportDialog
    from caelab_prep.ui.reconstruction_runner import RunnerDialog
    app=QApplication.instance() or QApplication([])
    if args.inspect_existing:
        record=json.loads((output/'run-receipt.json').read_text())
    else:
        if args.solver is None:parser.error('--solver is required for one new actual run')
        runtime=args.solver.resolve()
        selection=select_solver_profile(EXPERIMENTAL_PYRAMID_PROFILE_ID,
            runtime/'exec/starter_linux64_gf_db',runtime/'exec/engine_linux64_gf_db')
        deck,_,bricks=_deck('mixed','extension',17)
        comment=requirement_comment(requirement_for_selection(selection))
        for eid,conn in bricks:
            if len(set(conn))==5:comment+=f'\n# REA Pyramid5 element {eid}'
        deck=deck.replace('#RADIOSS STARTER\n','#RADIOSS STARTER\n'+comment+'\n',1)
        source=output/'input/patch_0000.rad';source.parent.mkdir();source.write_text(deck)
        session=PrepSession();session.open_rad(str(source))
        exporter=SolverExportDialog(session,solver_selection=selection)
        exporter.path.setText(str(output/'native/patch_0000.rad'))
        exporter.end.setText('1e-5');exporter.interval.setText('1e-6')
        assert exporter.apply(),exporter.error.text()
        assert {'/ANIM/VECT/DISP','/ANIM/VECT/VEL','/ANIM/ELEM/VONM'} <= set(Path(exporter.result['engine_path']).read_text().splitlines())
        runner=RunnerDialog(run_root=output/'runs')
        runner.starter.setText(exporter.result['starter_path']);runner.solver_root.setText(str(runtime))
        runner.starter_exe.setText(selection.starter_executable);runner.engine_exe.setText(selection.engine_executable)
        runner.solver_profile.set_profile_id(selection.profile_id)
        for key,widget in runner.unit_fields.items():widget.setCurrentText(exporter.result['units'][key])
        runner.timeout.setValue(60);runner.show();runner.start_button.click()
        assert runner.service is not None and runner.service.snapshot() is not None,runner.status.text()
        record=runner.service.wait(70)
        (output/'run-receipt.json').write_text(json.dumps(record,indent=2)+'\n')
        assert record['state']=='completed',record['error']
        runner.close();app.processEvents()
    inspect(output,record,app)


if __name__=='__main__':main()
