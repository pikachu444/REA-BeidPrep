from pathlib import Path
from threading import Event
import time
import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QMainWindow
from caelab_prep.ui.reconstruction_runtime import RuntimeDialog, install_runtime_action
from caelab_prep.reconstruction.runtime_install import native_target, install_package
from test_runtime_install import archive_fixture

pytestmark=pytest.mark.usefixtures('qt_widgets')


def settle(dialog,seconds=5):
    end=time.monotonic()+seconds
    while dialog._jobs and time.monotonic()<end:
        QApplication.processEvents();time.sleep(.002)
    QApplication.processEvents();assert not dialog._jobs


def test_native_existing_path_uses_same_runner_settings(tmp_path):
    package,archive=archive_fixture(tmp_path,target=native_target())
    result=install_package(package,tmp_path/'solvers',archive=archive)
    settings=QSettings(str(tmp_path/'settings.ini'),QSettings.IniFormat)
    dialog=RuntimeDialog(settings=settings);chosen=[];dialog.selected.connect(chosen.append)
    dialog.existing.setText(result['root']);dialog.use_existing()
    assert chosen[0]['root']==result['root']
    assert settings.value('solver/starter_exe')==result['starter']
    dialog.existing.setText(str(tmp_path/'missing'));dialog.use_existing()
    assert len(chosen)==1 and settings.value('solver/starter_exe')==result['starter']
    dialog.reject()


def test_async_offline_install_keeps_ui_alive_and_publishes_settings_once(tmp_path):
    package,archive=archive_fixture(tmp_path,target=native_target())
    def installer(_package,destination,**kwargs):return install_package(package,destination,**kwargs)
    settings=QSettings(str(tmp_path/'settings.ini'),QSettings.IniFormat)
    dialog=RuntimeDialog(settings=settings,installer=installer);dialog.show()
    dialog.destination.setText(str(tmp_path/'solvers'));dialog.archive.setText(str(archive))
    selected=[];dialog.selected.connect(selected.append);dialog.start_install()
    assert not dialog.install_button.isEnabled()
    settle(dialog)
    assert len(selected)==1 and dialog.install_button.isEnabled()
    assert Path(selected[0]['root']).is_dir()
    assert settings.value('solver/solver_root')==selected[0]['root']
    assert dialog.progress.value()==1000
    dialog.reject()


@pytest.mark.parametrize('fail',[False,True])
def test_close_cancels_waits_and_never_selects_late_result(tmp_path,fail):
    entered=Event();release=Event();settings=QSettings(str(tmp_path/'settings.ini'),QSettings.IniFormat)
    settings.setValue('solver/solver_root','existing')
    def installer(package,destination,**kwargs):
        entered.set();assert release.wait(3)
        assert kwargs['cancel'].is_set()
        if fail:raise OSError('worker error after close')
        return {'root':'late','starter':'late/s','engine':'late/e','target':native_target()}
    dialog=RuntimeDialog(settings=settings,installer=installer);dialog.show();dialog.start_install()
    assert entered.wait(3);dialog.reject();assert dialog._jobs
    release.set();settle(dialog)
    end=time.monotonic()+2
    while not getattr(dialog,'_native_done_emitted',False) and time.monotonic()<end:
        QApplication.processEvents();time.sleep(.002)
    assert dialog._native_done_emitted
    assert settings.value('solver/solver_root')=='existing'


def test_menu_and_runner_open_actual_native_dialog(tmp_path):
    host=QMainWindow();host.command_menus={};action=install_runtime_action(host)
    action.trigger();QApplication.processEvents()
    dialogs=host.findChildren(RuntimeDialog);assert len(dialogs)==1;dialogs[0].reject()
    from caelab_prep.ui.reconstruction_runner import RunnerDialog
    runner=RunnerDialog(run_root=tmp_path/'runs');dialog=runner._open_runtime()
    package,archive=archive_fixture(tmp_path,target=native_target())
    result=install_package(package,tmp_path/'solvers',archive=archive)
    dialog.existing.setText(result['root']);dialog.use_existing()
    assert runner.starter_exe.text()==result['starter']
    assert runner.engine_exe.text()==result['engine']
    dialog.reject();runner.reject();host.close()
