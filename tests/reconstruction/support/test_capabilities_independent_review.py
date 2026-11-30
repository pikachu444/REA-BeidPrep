"""Independent capability facts and subprocess/Qt lifetime regression review."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
from caelab_prep.reconstruction.support import capabilities as core


def test_runtime_evidence_does_not_become_feature_entitlement_or_mutate_context():
    context={'document_loaded':True,'node_count':14,'busy':False,
             'automation':{'connected':False,'read_level':'local','write_mode':'blocked','run_enabled':False}}
    probes={key:{'state':'passed','detail':'Own observed probe'} for key in core.RUNTIMES}
    probes['solver']={'state':'configured','detail':'Paths inspected, not executed'}
    original=deepcopy((context,probes))
    records={r['id']:r for r in core.evaluate(context,probes)}
    assert all(r['eligible'] and r['implemented'] for r in records.values())
    assert all(not r['verified_equivalence'] for r in records.values())
    assert records['solver.manual']['availability']=='configuration_only'
    assert all(r['code']!='permission_required' for r in records['solver.manual']['reasons'])
    assert records['automation.run']['availability']!='available'
    assert records['quality']['availability']=='available'
    assert (context,probes)==original


@pytest.mark.parametrize('state',['not_checked','cancelled','failed','missing','configured'])
def test_unverified_runtime_is_never_described_as_available(state):
    rows=core.evaluate({'node_count':1},{'numerics':{'state':state,'detail':'Own probe state'}})
    entry=next(r for r in rows if r['id']=='quality')
    assert entry['availability']!='available'
    assert entry['eligible'] and entry['implemented']


def test_selected_solver_files_are_inspected_without_execution(tmp_path):
    marker=tmp_path/'must-not-exist'
    paths=[]
    for role in ('starter','engine'):
        file=tmp_path/role
        file.write_text('#!/bin/sh\nprintf launched > '+str(marker)+'\n')
        file.chmod(0o755);paths.append(str(file))
    result=core.run_probe('solver',dict(zip(('starter','engine'),paths)))
    assert result['state']=='configured' and not result['verified_equivalence']
    assert 'No executable was launched' in result['detail']
    assert not marker.exists()
    assert result['facts']['starter']['path']==paths[0]


def _header(target):
    if target.startswith('linux'):
        data=bytearray(64);data[:6]=b'\x7fELF\x02\x01'
        data[18:20]=(62 if target=='linux64' else 183).to_bytes(2,'little')
    else:
        data=bytearray(70);data[:2]=b'MZ';data[60:64]=(64).to_bytes(4,'little');data[64:70]=b'PE\0\0\x64\x86'
    return bytes(data)


def test_solver_root_must_not_replace_an_explicit_invalid_selected_executable(tmp_path):
    from caelab_prep.reconstruction.runtime_install import native_target
    root=tmp_path/'solver';(root/'exec').mkdir(parents=True);(root/'hm_cfg_files').mkdir()
    for role in ('starter','engine'):
        file=root/'exec'/f'{role}_own';file.write_bytes(_header(native_target()));file.chmod(0o755)
    result=core.run_probe('solver',{'solver_root':str(root),'starter':str(tmp_path/'missing-explicit-starter'),'engine':''})
    assert result['state'] in ('missing','failed','unconfigured'), result
    assert 'missing-explicit-starter' in result['detail'] or 'both' in result['detail'].lower()


def test_actual_worker_launch_is_pinned_and_does_not_load_cwd_impostor(tmp_path):
    package=tmp_path/'caelab_prep';package.mkdir()
    marker=tmp_path/'impostor-ran'
    (package/'__init__.py').write_text(f'from pathlib import Path\nPath({str(marker)!r}).write_text("bad")\nraise RuntimeError("wrong product")\n')
    command,environment=core.probe_command('numerics')
    output=subprocess.run(command,cwd=tmp_path,env=environment,text=True,capture_output=True,check=True,timeout=15)
    result=json.loads(output.stdout)
    assert result['key']=='numerics' and result['state']=='passed'
    assert not result['verified_equivalence'] and not marker.exists()
    assert environment['PYTHONNOUSERSITE']=='1'


@pytest.mark.parametrize('error,state',[(ImportError('own missing'), 'missing'),(RuntimeError('own failed'),'failed')])
def test_probe_failures_have_specific_evidence_and_never_pass(monkeypatch,error,state):
    def fail(*args):raise error
    monkeypatch.setattr(core,'_check',fail)
    result=core.run_probe('numerics')
    assert result['state']==state and str(error) in result['detail']
    assert not result['verified_equivalence']


def _pump(predicate,timeout=6):
    import time
    from PySide6.QtWidgets import QApplication
    from PySide6.QtTest import QTest
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        QApplication.processEvents()
        if predicate():return
        QTest.qWait(5)
    raise AssertionError('Capability child process did not settle')


def _own_command(tmp_path,*,wait=False,late_success=False,payload=None):
    marker=tmp_path/'probe-started';release=tmp_path/'probe-release'
    def command(key,config):
        record=payload or {'schema':1,'key':key,'state':'passed','detail':'Own finite smoke fixture','facts':{},'seconds':.01,'verified_equivalence':False}
        lines=['import json,signal,time,sys','from pathlib import Path',f'payload=json.loads({json.dumps(record)!r})']
        if late_success:
            lines += ['def stop(*args):',' print(json.dumps(payload),flush=True)',' sys.exit(0)','signal.signal(signal.SIGTERM,stop)']
        lines += [f'Path({str(marker)!r}).write_text("ready")']
        if wait:
            lines += [f'while not Path({str(release)!r}).exists(): time.sleep(.005)']
        lines += ['print(json.dumps(payload),flush=True)']
        return [sys.executable,'-c','\n'.join(lines)],dict(os.environ)
    return command,marker,release


def _dialog(tmp_path,monkeypatch,**kwargs):
    from PySide6.QtWidgets import QMainWindow
    from caelab_prep.ui import reconstruction_capabilities as ui
    config={'cad_python':'first interpreter','starter':'','engine':'','solver_root':''}
    monkeypatch.setattr(ui,'runtime_config',lambda host:dict(config))
    host=QMainWindow();host.show()
    dialog=ui.CapabilitiesDialog(host,**kwargs);dialog.show()
    dialog.finished.connect(dialog.deleteLater)
    return host,dialog,config


def _cleanup(host,dialog):
    from PySide6.QtCore import QCoreApplication,QEvent
    from shiboken6 import isValid
    if isValid(dialog):
        dialog.close()
        _pump(lambda:dialog.process is None)
    QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
    if isValid(host):host.close()


@pytest.mark.usefixtures('qt_widgets')
def test_refresh_invalidates_both_feature_and_visible_runtime_evidence(tmp_path,monkeypatch):
    from caelab_prep.reconstruction.support.capabilities import RUNTIMES
    command,_,_=_own_command(tmp_path)
    host,dialog,config=_dialog(tmp_path,monkeypatch,command_factory=command)
    try:
        dialog.refresh_checks(['cad']);_pump(lambda:dialog.process is None and not dialog._queue)
        index=tuple(RUNTIMES).index('cad')
        assert dialog.runtimes.item(index,1).text()=='passed'
        config['cad_python']='different interpreter'
        dialog.context_button.click()
        assert dialog.probes['cad']['state']=='not_checked'
        assert dialog.runtimes.item(index,1).text()=='not checked'
        feature=next(row for row in dialog.rows if row['id']=='cad')
        assert feature['availability']=='not_checked'
    finally:_cleanup(host,dialog)


@pytest.mark.usefixtures('qt_widgets')
def test_cancelled_process_success_is_not_accepted_and_queued_probe_never_starts(tmp_path,monkeypatch):
    command,marker,_=_own_command(tmp_path,wait=True,late_success=True)
    calls=[]
    def factory(key,config):calls.append(key);return command(key,config)
    host,dialog,_=_dialog(tmp_path,monkeypatch,command_factory=factory)
    try:
        dialog.refresh_checks(['numerics','vtk']);_pump(marker.exists)
        dialog.cancel_button.click();_pump(lambda:dialog.process is None and not dialog._queue)
        assert calls==['numerics']
        assert dialog.probes['numerics']['state']=='cancelled'
        assert dialog.probes['vtk']['state']=='cancelled'
        assert dialog.refresh_button.isEnabled() and not dialog.cancel_button.isEnabled()
    finally:_cleanup(host,dialog)


@pytest.mark.usefixtures('qt_widgets')
def test_changed_configuration_during_actual_process_does_not_publish_success(tmp_path,monkeypatch):
    command,marker,release=_own_command(tmp_path,wait=True)
    host,dialog,config=_dialog(tmp_path,monkeypatch,command_factory=command)
    try:
        dialog.refresh_checks(['cad']);_pump(marker.exists)
        config['cad_python']='changed while probing'
        release.touch();_pump(lambda:dialog.process is None and not dialog._queue)
        assert dialog.probes['cad']['state']=='not_checked'
        row=tuple(core.RUNTIMES).index('cad')
        assert dialog.runtimes.item(row,1).text()=='not checked'
    finally:_cleanup(host,dialog)


@pytest.mark.usefixtures('qt_widgets')
@pytest.mark.parametrize('change',[{'key':'vtk'},{'verified_equivalence':True},{'seconds':float('nan')},{'state':'available'}])
def test_actual_child_malformed_contract_is_not_runtime_success(tmp_path,monkeypatch,change):
    # json.dumps emits NaN for the nonfinite own payload, so the GUI must validate
    # the received numerical contract rather than trusting parse success.
    record={'schema':1,'key':'numerics','state':'passed','detail':'Own payload','facts':{},'seconds':.1,'verified_equivalence':False}|change
    command,_,_=_own_command(tmp_path,payload=record)
    host,dialog,_=_dialog(tmp_path,monkeypatch,command_factory=command)
    try:
        dialog.refresh_checks(['numerics']);_pump(lambda:dialog.process is None and not dialog._queue)
        assert dialog.probes['numerics']['state']=='failed'
    finally:_cleanup(host,dialog)


@pytest.mark.usefixtures('qt_widgets')
def test_cancel_and_restart_at_queued_boundary_cannot_start_two_children(tmp_path,monkeypatch):
    from PySide6.QtCore import QProcess
    command,marker,release=_own_command(tmp_path,wait=True)
    calls=[]
    def factory(key,config):
        calls.append(key)
        if key=='cad':raise ValueError('Own missing configuration')
        return command(key,config)
    host,dialog,_=_dialog(tmp_path,monkeypatch,command_factory=factory)
    try:
        dialog.refresh_checks(['cad','hdf5'])
        assert dialog.process is None  # next item is a queued Qt callback
        dialog.cancel()
        dialog.refresh_checks(['numerics','vtk'])
        first=dialog.process
        _pump(marker.exists)
        active=[p for p in dialog.findChildren(QProcess) if p.state()!=QProcess.ProcessState.NotRunning]
        assert len(active)==1
        assert dialog.process is first
        assert calls==['cad','numerics']
        release.touch();_pump(lambda:dialog.process is None and not dialog._queue)
    finally:
        # A failed regression must still reap every actual owned child.
        for process in dialog.findChildren(QProcess):
            if process.state()!=QProcess.ProcessState.NotRunning:
                process.kill();process.waitForFinished(2000)
        _cleanup(host,dialog)


@pytest.mark.usefixtures('qt_widgets')
def test_actual_mainwindow_close_reaps_probe_and_releases_parent_cycle(tmp_path,monkeypatch):
    import gc,weakref
    from PySide6.QtCore import QSettings,QCoreApplication,QEvent,QProcess
    from PySide6.QtGui import QAction
    from caelab_prep.application import PrepSession
    from caelab_prep.ui.main_window import MainWindow
    from caelab_prep.ui import reconstruction_capabilities as ui
    from caelab_prep.ui.native_lifecycle import _pending_deletions
    from shiboken6 import isValid
    command,marker,_=_own_command(tmp_path,wait=True,late_success=True)
    cls=ui.CapabilitiesDialog
    monkeypatch.setattr(ui,'CapabilitiesDialog',lambda host:cls(host,command_factory=command))
    monkeypatch.setattr(ui,'runtime_config',lambda host:{'cad_python':'','solver_root':'','starter':'','engine':''})
    session=PrepSession();session.new_document('Own capability lifecycle',{'mass':'kg','length':'mm','time':'s'})
    host=MainWindow(session,enable_viewport=False,settings=QSettings(str(tmp_path/'ui.ini'),QSettings.Format.IniFormat))
    host._allow_close=True;host.show();_pump(lambda:True)
    action=ui.install_capabilities_action(host);action.trigger();_pump(lambda:True)
    dialog=host.capabilities_dialog
    # Named product actions exclude transient internal text-edit context menus.
    actions={a:(a.isEnabled(),a.isChecked()) for a in host.findChildren(QAction) if a is not action and a.objectName()}
    before=session.document.tokens()
    try:
        dialog.refresh_checks(['numerics','vtk']);_pump(marker.exists)
        assert session.document.tokens()==before
        changed=[a.objectName() for a,state in actions.items() if (a.isEnabled(),a.isChecked())!=state]
        assert not changed,changed
        host.close()
        _pump(lambda:not host.isVisible() and dialog.process is None)
        assert dialog.probes['numerics']['state']=='cancelled'
        assert dialog.probes['vtk']['state']=='cancelled'
        assert session.document.tokens()==before
        key=id(dialog);host_ref=weakref.ref(host);dialog_ref=weakref.ref(dialog)
    finally:
        if isValid(dialog):
            for process in dialog.findChildren(QProcess):
                if process.state()!=QProcess.ProcessState.NotRunning:
                    process.kill();process.waitForFinished(2000)
            dialog.close()
        if isValid(host):host.close();host.deleteLater()
        QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
    del actions,action,dialog,host
    def released():
        gc.collect()
        return key not in _pending_deletions and host_ref() is None and dialog_ref() is None
    _pump(released)


@pytest.mark.usefixtures('qt_widgets')
def test_actual_process_timeout_is_failed_unknown_and_reaped(tmp_path,monkeypatch):
    command,_,_=_own_command(tmp_path,wait=True)
    host,dialog,_=_dialog(tmp_path,monkeypatch,command_factory=command,probe_timeout_ms=30)
    try:
        dialog.refresh_checks(['numerics'])
        _pump(lambda:dialog.process is None and dialog.probes['numerics']['state']=='failed')
        assert 'timed out' in dialog.probes['numerics']['detail']
        assert next(row for row in dialog.rows if row['id']=='quality')['availability']=='failed'
    finally:_cleanup(host,dialog)


@pytest.mark.usefixtures('qt_widgets')
def test_closed_pending_configuration_failure_does_not_leave_timer_receiver(tmp_path,monkeypatch):
    import gc,weakref
    from PySide6.QtCore import QCoreApplication,QEvent
    from caelab_prep.ui.native_lifecycle import _pending_deletions
    from shiboken6 import isValid
    calls=[]
    def fail(key,config):calls.append(key);raise ValueError('Own missing executable')
    host,dialog,_=_dialog(tmp_path,monkeypatch,command_factory=fail)
    dialog.refresh_checks(['cad','netgen','solver'])
    assert dialog.process is None and calls==['cad']
    key=id(dialog);reference=weakref.ref(dialog)
    dialog.close()
    QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
    assert not isValid(dialog)
    del dialog
    def collected():
        gc.collect()
        return reference() is None and key not in _pending_deletions
    _pump(collected)
    assert calls==['cad']
    host.close()
