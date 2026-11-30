"""Native runner automation, including a real public column solve when configured."""
import json
import os
from pathlib import Path
import shutil
import time
import numpy as np
import pytest
pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication,QMainWindow
from PySide6.QtTest import QTest
from caelab_prep.cae_core import PrepError
from caelab_prep.reconstruction.automation.policy import AutomationPolicy
from caelab_prep.reconstruction.results import ResultError,read_history
from caelab_prep.reconstruction.runner.automation import RunnerAutomation
from caelab_prep.ui.reconstruction_runner import RunnerDialog


@pytest.fixture
def context(tmp_path):
    app=QApplication.instance() or QApplication([]);host=QMainWindow()
    d=RunnerDialog(host,run_root=tmp_path/"ui-runs");host.reconstruction_runner_dialog=d
    policy=AutomationPolicy(working=tmp_path);policy.configure(read_level="full",write_mode="free")
    policy.run_enabled=True;policy.max_threads=2;policy.max_run_seconds=60
    adapter=RunnerAutomation(host,policy)
    yield app,host,policy,adapter
    d.close();host.close();app.processEvents()


def invoke(adapter,policy,action,params):
    metadata=adapter.actions[action];policy.require_read(metadata["read_level"])
    if metadata["write"]:policy.require_write(action,params)
    return adapter.dispatch(action,params)


def configured(context,tmp_path):
    app,host,policy,adapter=context;d=host.reconstruction_runner_dialog
    (tmp_path/"case_0000.rad").write_text("/BEGIN\n/END\n")
    (tmp_path/"case_0001.rad").write_text("/RUN/case/1\n.1\n/END/ENGINE\n")
    executable=tmp_path/"locally-configured";executable.write_text("unused")
    d.starter_exe.setText(str(executable));d.engine_exe.setText(str(executable))
    d.starter.setText("/existing/selected_0000.rad");d.threads.setValue(2)
    d.unit_fields["mass"].setCurrentText("Mg")
    return {"input":"case_0000.rad","threads":1,"processes":1,"timeout":30}


def state(d):
    return (d.starter.text(),d.run_root.text(),d.engine_files.toPlainText(),d.restart_folder.text(),
            d.threads.value(),d.processes.value(),d.timeout.value(),tuple(w.currentText() for w in d.unit_fields.values()))


def test_permissions_resources_and_invalid_requests_preserve_native_configuration(context,tmp_path):
    app,host,p,a=context;request=configured(context,tmp_path);d=host.reconstruction_runner_dialog;before=state(d)
    p.write_mode="readonly"
    with pytest.raises(PrepError):invoke(a,p,"runner.start",request)
    p.write_mode="free";p.run_enabled=False
    with pytest.raises(ResultError,match="RUN_PERMISSION"):invoke(a,p,"runner.start",request)
    p.run_enabled=True;p.max_run_seconds=None
    with pytest.raises(ResultError,match="RUN_PERMISSION"):invoke(a,p,"runner.start",request)
    p.max_run_seconds=60
    bad=({"threads":2,"processes":2},{"timeout":61},{"timeout":.101},{"extra_arguments":"-evil"},{"engine_executable":"arbitrary"},
         {"units":{"mass":"invalid"}},{"input":"../escape_0000.rad"},{"restart_from":"."},{"engine_inputs":["case_0000.rad"]})
    for update in bad:
        with pytest.raises((ResultError,PrepError)):invoke(a,p,"runner.start",{**request,**update})
        assert state(d)==before and a._latest is None
    d.arguments.setText("-foo")
    with pytest.raises(ResultError,match="ARGS"):invoke(a,p,"runner.start",request)
    assert state(d)==before and not (tmp_path/"runs").exists()


def test_summary_structure_gate_and_full_details_redaction_preserve_unknown_exit(context,tmp_path):
    app,host,p,a=context
    path=tmp_path/"native.out";path.write_text("File /secret/private/model.rad\nWARNING /secret/worker/file.rad\n0 ERROR(S)\n2 WARNING(S)\nNORMAL TERMINATION\n")
    p.read_level="structure"
    result=invoke(a,p,"runner.summary",{"files":["native.out"]})
    assert "messages" not in result["files"][0]
    with pytest.raises(PrepError):invoke(a,p,"runner.details",{"files":["native.out"]})
    p.read_level="full"
    result=p.redact(invoke(a,p,"runner.details",{"files":["native.out"]}))
    assert result["process_exit_observed"] is False and result["recorded_state"] is None
    assert result["files"][0]["normal_termination"] and result["files"][0]["errors"]==0 and result["files"][0]["warnings"]==2
    assert "/secret/" not in json.dumps(result)
    with pytest.raises(PrepError):invoke(a,p,"runner.summary",{"files":["../native.out"]})


def test_actual_solver_through_native_adapter_and_result_receipt(context,tmp_path):
    runtime=os.environ.get("BEIDPREP_SOLVER_ROOT");public=os.environ.get("BEIDPREP_PUBLIC_RESULTS")
    if not runtime or not public:pytest.skip("Actual solver runtime and public input not configured")
    runtime,public=Path(runtime),Path(public);app,host,p,a=context;d=host.reconstruction_runner_dialog
    for name in ("column_0000.rad","column_0001.rad"):shutil.copyfile(public/name,tmp_path/name)
    d.solver_root.setText(str(runtime));d.starter_exe.setText(str(runtime/"exec/starter_linux64_gf"));d.engine_exe.setText(str(runtime/"exec/engine_linux64_gf"))
    request={"input":"column_0000.rad","threads":1,"processes":1,"timeout":30,"units":{"mass":"kg","length":"mm","time":"ms"}}
    started=invoke(a,p,"runner.start",request);assert started["asynchronous"]
    deadline=time.monotonic()+35
    while time.monotonic()<deadline:
        app.processEvents();QTest.qWait(10);result=invoke(a,p,"runner.status",{"run_id":started["run_id"]})
        if result["state"] in {"completed","failed","cancelled"}:break
    assert result["state"]=="completed",d.status.text()
    assert result['results_cache']['state']=='ready' and result['results_cache']['files']>=2
    assert result['results_cache']['available'] and result['results_cache']['final']
    assert set(result['results_cache'])=={'state','files','available','final'}  # no paths, diagnostics or field values at structure level
    assert result["progress"]["total_cycles"]==51 and [s["returncode"] for s in result["stages"]]==[0,0]
    summary=invoke(a,p,"runner.summary",{"run_id":started["run_id"]})
    assert summary["process_exit_observed"] and all(row["normal_termination"] for row in summary["files"] if row["file"].endswith(".out"))
    assert str(tmp_path) not in json.dumps(p.redact(summary)) and str(runtime) not in json.dumps(result)
    work=tmp_path/"runs"/started["run_id"]
    expected=read_history(public/"columnT01");actual={c.name:c for c in read_history(work/"columnT01").curves}
    for curve in expected.curves:np.testing.assert_allclose(actual[curve.name].values,curve.values,rtol=1e-6,atol=1e-12)
    assert d.service.snapshot()["request"]["units"]["stress"]=="GPa"
    with pytest.raises((ResultError,PrepError)):invoke(a,p,"runner.command",{"run_id":"0"*32,"command":"CANCEL"})
    (work/"column_0001.out").write_text("tampered\n")
    with pytest.raises(ResultError,match="SOURCE_CHANGED"):invoke(a,p,"runner.summary",{"run_id":started["run_id"]})
    elsewhere=tmp_path/"other";elsewhere.mkdir();p.configure(working=elsewhere)
    with pytest.raises(PrepError):invoke(a,p,"runner.status",{"run_id":started["run_id"]})
