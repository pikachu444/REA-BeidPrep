"""Qt process lifecycle tests use controlled executables, not a solver oracle."""
from pathlib import Path
import os
import sys
import time

import pytest
pytest.importorskip("PySide6")
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QMainWindow
from caelab_prep.ui.reconstruction_runner import RunnerDialog,install_runner_action


@pytest.fixture
def app():return QApplication.instance() or QApplication([])


def test_escape_terminates_owned_process_and_preserves_cancel_access(app,tmp_path):
    if os.name=="nt":pytest.skip("Native Windows executable required for Windows process test")
    source=tmp_path/"source";source.mkdir()
    (source/"case_0000.rad").write_text("/BEGIN\n/END\n")
    (source/"case_0001.rad").write_text("/RUN/case/1\n0.1\n/END/ENGINE\n")
    starter=tmp_path/"starter";starter.write_text(f"#!{sys.executable}\nfrom pathlib import Path\nPath('case_0000.out').write_text('0 ERROR(S)\\nNORMAL TERMINATION\\n')\nPath('case_0000_0001.rst').write_text('restart')\n")
    engine=tmp_path/"engine";engine.write_text(f"#!{sys.executable}\nfrom pathlib import Path\nimport time\nPath('running').write_text('yes')\nwhile True:time.sleep(.05)\n")
    for p in (starter,engine):p.chmod(0o755)
    d=RunnerDialog(run_root=tmp_path/"runs");d.show()
    try:
        d._units={"mass":"kg"};d.unit_fields["mass"].setCurrentText("kg")
        d.starter.setText(str(source/"case_0000.rad"));d.starter_exe.setText(str(starter));d.engine_exe.setText(str(engine))
        assert d._units=={} and d.unit_fields["mass"].currentText()=="unknown"
        QTest.mouseClick(d.start_button,Qt.MouseButton.LeftButton)
        deadline=time.monotonic()+5
        while time.monotonic()<deadline:
            app.processEvents();QTest.qWait(10)
            r=d.service.snapshot()
            if r and (Path(r["workdir"])/"running").exists():break
        assert (Path(r["workdir"])/"running").exists(),d.status.text()
        d.refresh();assert d.cancel_button.isEnabled() and not d.saved_runs.isEnabled()
        d.run_id=None;d.refresh()
        assert d.run_id==r["id"] and d.cancel_button.isEnabled()
        d.run_root.setText(str(tmp_path/"other"))
        with pytest.raises(RuntimeError,match="폴더"):d._service()
        assert d.service.snapshot()["state"]=="running"
        QTest.keyClick(d,Qt.Key.Key_Escape);app.processEvents()
        deadline=time.monotonic()+5
        while d.isVisible() and time.monotonic()<deadline:
            QTest.qWait(10);app.processEvents()
        assert d.service.snapshot()["state"]=="cancelled"
        assert not d.timer.isActive() and not d.isVisible()
    finally:d.close();app.processEvents()


def test_runner_action_has_native_dialog_and_escape_clears_owner(app,tmp_path,monkeypatch):
    monkeypatch.setattr("caelab_prep.ui.reconstruction_runner.data_directory",lambda *parts:tmp_path.joinpath(*parts))
    from PySide6.QtCore import QSettings
    monkeypatch.setattr("caelab_prep.ui.reconstruction_runner.QSettings",lambda *args:QSettings(str(tmp_path/"isolated.ini"),QSettings.Format.IniFormat))
    host=QMainWindow();host.command_menus={"Conditions":host.menuBar().addMenu("Conditions")}
    action=install_runner_action(host)
    try:
        action.trigger();app.processEvents();d=host.reconstruction_runner_dialog
        assert d.isVisible() and action.objectName()=="reconstruction.run"
        assert Path(d.run_root.text())==tmp_path/"runs"
        QTest.keyClick(d,Qt.Key.Key_Escape);app.processEvents()
        assert host.reconstruction_runner_dialog is None
    finally:host.close();app.processEvents()


def test_solver_configuration_reopens_but_unit_declarations_do_not_leak(app,tmp_path):
    root=tmp_path/"settings-runs";d=RunnerDialog(run_root=root)
    d.starter.setText("/inputs/selected_0000.rad");d.threads.setValue(8);d.processes.setValue(4);d.arguments.setText('-foo "two words"')
    d.unit_fields["mass"].setCurrentText("kg");d.close();app.processEvents()
    second=RunnerDialog(run_root=root)
    try:
        assert second.starter.text()=="/inputs/selected_0000.rad"
        assert (second.threads.value(),second.processes.value())==(8,4)
        assert second.arguments.text()=='-foo "two words"'
        assert second.unit_fields["mass"].currentText()=="unknown"
        assert second.command.findText("KILL")>=0
    finally:second.close();app.processEvents()


def test_actual_solver_qt_starter_engine_animation_and_history(app,tmp_path):
    """Optional physical run against pinned public outputs, not a process double."""
    solver=os.environ.get("BEIDPREP_SOLVER_ROOT");public=os.environ.get("BEIDPREP_PUBLIC_RESULTS")
    if not solver or not public:pytest.skip("Set BEIDPREP_SOLVER_ROOT and BEIDPREP_PUBLIC_RESULTS for actual solver acceptance")
    import numpy as np
    from caelab_prep.reconstruction.results import read_history
    solver,public=Path(solver),Path(public)
    d=RunnerDialog(run_root=tmp_path/"actual-runs");d.show()
    def wait_for(predicate,timeout=90):
        deadline=time.monotonic()+timeout
        while not predicate() and time.monotonic()<deadline:app.processEvents();QTest.qWait(10)
        assert predicate(),d.status.text()
    try:
        d.starter.setText(str(public/"column_0000.rad"));d.solver_root.setText(str(solver))
        d.starter_exe.setText(str(solver/"exec/starter_linux64_gf"));d.engine_exe.setText(str(solver/"exec/engine_linux64_gf"))
        for key,value in {"mass":"kg","length":"mm","time":"ms"}.items():d.unit_fields[key].setCurrentText(value)
        QTest.mouseClick(d.start_button,Qt.MouseButton.LeftButton)
        wait_for(lambda:d.service.snapshot() is not None and d.service.snapshot()["state"] in {"completed","failed"})
        row=d.service.snapshot();assert row["state"]=="completed",row["error"]
        assert row["progress"]["total_cycles"]==51
        assert row["results_file"]["state"]=="ready" and row["results_file"]["files"]>=2
        assert Path(row["results_file"]["vtkhdf"]).name in row["artifacts"]
        assert row["request"]["units"]["stress"]=="GPa"
        d.refresh();QTest.mouseClick(d.result_button,Qt.MouseButton.LeftButton)
        wait_for(lambda:d.result_dialog is not None and d.result_dialog.frame is not None)
        result=d.result_dialog;assert result._render_error is None
        from caelab_prep.reconstruction.results.animation_cache import AnimationCacheSource
        assert isinstance(result._series_source,AnimationCacheSource)
        assert (len(result.frame.points),len(result.frame.cells))==(12,2)
        result.field.setCurrentIndex(result.field.findData("Von Mises"));result.warp.setValue(3);result.render_frame()
        assert result._render_error is None
        QTest.mouseClick(d.history_button,Qt.MouseButton.LeftButton)
        wait_for(lambda:bool(result.curves))
        expected=read_history(public/"columnT01");actual={c.name:c for c in result.curves}
        assert set(c.name for c in expected.curves)<=set(actual)
        for c in expected.curves:
            np.testing.assert_allclose(actual[c.name].time,c.time,rtol=1e-6,atol=1e-12)
            np.testing.assert_allclose(actual[c.name].values,c.values,rtol=1e-6,atol=1e-12)
        assert result.curves[0].time_unit=="ms"
    finally:d.close();app.processEvents()


def test_actual_qt_engine_sequence_history_and_restart(app,tmp_path):
    solver=os.environ.get("BEIDPREP_SOLVER_ROOT");public=os.environ.get("BEIDPREP_PUBLIC_RESULTS")
    if not solver or not public:pytest.skip("Actual solver runtime and public input not configured")
    solver,public=Path(solver),Path(public);source=tmp_path/"input";source.mkdir()
    for name in ("column_0000.rad","column_0001.rad"):(source/name).write_bytes((public/name).read_bytes())
    (source/"column_0002.rad").write_text((source/"column_0001.rad").read_text().replace("/RUN/column/1","/RUN/column/2").replace("0.004","0.008"))
    d=RunnerDialog(run_root=tmp_path/"runs");d.show()
    def wait_for(predicate):
        deadline=time.monotonic()+60
        while not predicate() and time.monotonic()<deadline:app.processEvents();QTest.qWait(10)
        assert predicate(),d.status.text()
    try:
        d.starter.setText(str(source/"column_0000.rad"));d.solver_root.setText(str(solver))
        d.starter_exe.setText(str(solver/"exec/starter_linux64_gf"));d.engine_exe.setText(str(solver/"exec/engine_linux64_gf"))
        d.engine_files.setPlainText("\n".join(str(source/f"column_{n:04d}.rad") for n in (1,2)))
        d.sequence_controls.show()
        QTest.mouseClick(d.start_button,Qt.MouseButton.LeftButton)
        wait_for(lambda:d.service.snapshot() and d.service.snapshot()["state"] in {"completed","failed"})
        sequence=d.service.snapshot();assert sequence["state"]=="completed",sequence["error"]
        d.refresh();QTest.mouseClick(d.history_button,Qt.MouseButton.LeftButton)
        wait_for(lambda:d.result_dialog and bool(d.result_dialog.curves))
        assert len(d.result_dialog.curves[0].time)>8 and "2개 파일" in d.result_dialog.status.text()
        d.starter.setText(str(source/"column_0002.rad"));d.restart_folder.setText(sequence["workdir"])
        QTest.mouseClick(d.start_button,Qt.MouseButton.LeftButton)
        wait_for(lambda:d.service.snapshot()["state"] in {"completed","failed"})
        resumed=d.service.snapshot();assert resumed["state"]=="completed",resumed["error"]
        assert [s["run_number"] for s in resumed["stages"]]==[2]
    finally:d.close();app.processEvents()


def test_actual_fast_engine_live_cache_opens_in_qt_before_stop(app,tmp_path):
    """Real Engine keeps producing frames while native Qt opens a stable prefix."""
    solver=os.environ.get('BEIDPREP_SOLVER_ROOT');public=os.environ.get('BEIDPREP_PUBLIC_RESULTS')
    if not solver or not public:pytest.skip('Actual solver runtime and public input not configured')
    import json
    import numpy as np
    from caelab_prep.reconstruction.results import read_animation
    from caelab_prep.reconstruction.results.animation_cache import AnimationCacheSource
    solver,public=Path(solver),Path(public);source=tmp_path/'input';source.mkdir()
    (source/'column_0000.rad').write_bytes((public/'column_0000.rad').read_bytes())
    engine=(public/'column_0001.rad').read_text().replace('0.004','1000.0').replace('0.0005','1000.0').replace('0.0 0.002','0.0 1.0').replace('/PRINT/-100','/PRINT/-100000')
    (source/'column_0001.rad').write_text(engine)
    d=RunnerDialog(run_root=tmp_path/'runs');d.show();started=time.monotonic()
    def wait_for(predicate,timeout=30):
        deadline=time.monotonic()+timeout
        while not predicate() and time.monotonic()<deadline:app.processEvents();QTest.qWait(10)
        assert predicate(),d.status.text()
    try:
        d.starter.setText(str(source/'column_0000.rad'));d.solver_root.setText(str(solver))
        d.starter_exe.setText(str(solver/'exec/starter_linux64_gf'));d.engine_exe.setText(str(solver/'exec/engine_linux64_gf'));d.timeout.setValue(30)
        for key,value in {'mass':'kg','length':'mm','time':'ms'}.items():d.unit_fields[key].setCurrentText(value)
        QTest.mouseClick(d.start_button,Qt.MouseButton.LeftButton)
        wait_for(lambda:d.service.snapshot() and d.service.snapshot().get('results_file',{}).get('files',0)>=2)
        during=d.service.snapshot();assert during['state']=='running' and during['phase']=='engine'
        d.refresh();assert d.result_button.isEnabled()
        QTest.mouseClick(d.result_button,Qt.MouseButton.LeftButton)
        wait_for(lambda:d.result_dialog is not None and d.result_dialog.frame is not None)
        result=d.result_dialog;assert isinstance(result._series_source,AnimationCacheSource) and result._render_error is None
        assert d.service.snapshot()['state']=='running'
        result.select_frame(1);wait_for(lambda:not result._loading)
        native=read_animation(result._series_source.manifest[1]['path'],units=d.service.snapshot()['request']['units'])
        np.testing.assert_array_equal(result.frame.points,native.points)
        np.testing.assert_array_equal(result.frame.node_ids,native.node_ids)
        for name,field in native.fields.items():np.testing.assert_array_equal(result.frame.fields[name].values,field.values)
        result.field.setCurrentIndex(result.field.findData('Von Mises'));result.warp.setValue(3);result.render_frame()
        assert result._render_error is None
        initial_frames=len(result.paths);selected=result.frame
        wait_for(lambda:len(result.paths)>initial_frames)
        assert d.result_dialog is result and result.frame is selected and result.frame_index==1
        assert d.service.snapshot()['state']=='running'
        result.live_results.follow.setChecked(True)
        wait_for(lambda:result.frame_index==len(result.paths)-1 and result.frame_index>1)
        followed_frames=len(result.paths)
        wait_for(lambda:len(result.paths)>followed_frames and result.frame_index==len(result.paths)-1)
        assert result.field.currentData()=='Von Mises' and result.warp.value()==3 and result._render_error is None
        d.grab().save(str(tmp_path/'live-runner.png'));result.grab().save(str(tmp_path/'live-result.png'))
        QTest.mouseClick(d.stop_button,Qt.MouseButton.LeftButton)
        wait_for(lambda:d.service.snapshot()['state'] in {'user_stopped','completed','failed'})
        terminal=d.service.snapshot();assert terminal['state']=='user_stopped' and terminal['results_file']['state']=='ready'
        assert terminal['results_file']['files']>=during['results_file']['files']
        wait_for(lambda:len(result.paths)==terminal['results_file']['files'] and result.frame_index==len(result.paths)-1)
        final_native=read_animation(result._series_source.manifest[-1]['path'],units=terminal['request']['units'])
        np.testing.assert_array_equal(result.frame.points,final_native.points)
        for name,field in final_native.fields.items():np.testing.assert_array_equal(result.frame.fields[name].values,field.values)
        (tmp_path/'live-qt-receipt.json').write_text(json.dumps({'during':during['results_file'],'during_state':during['state'],'native_time':native.time,'initial_view_frames':initial_frames,'followed_while_running':followed_frames,'final_view_frames':len(result.paths),'same_open_dialog':d.result_dialog is result,'terminal':terminal['results_file'],'seconds':time.monotonic()-started},indent=2))
    finally:d.close();app.processEvents()
