from pathlib import Path
import sys
import pytest
from PySide6.QtWidgets import QApplication
from caelab_prep.ui.main_window import MainWindow
from caelab_prep.cae_core import PrepError
sys.path.insert(0,str(Path(__file__).parents[2]))
from test_node_morph import opened_grid


@pytest.fixture
def owner(tmp_path,qt_widgets):
    window=MainWindow(opened_grid(tmp_path),enable_viewport=False);window._allow_close=True
    window.start_live_ipc(tmp_path/'connection.json');yield window._live_control
    window.stop_live_ipc();window.close();QApplication.processEvents()


def test_local_description_does_not_disclose_model(owner):
    value=owner._request('document.describe',{})
    assert 'document' not in value and 'source_path' not in str(value)
    with pytest.raises(PrepError):owner._request('document.cards',{})
    owner.policy.configure(read_level='structure')
    value=owner._request('automation.call',{'action':'model.parts','arguments':{}})
    assert value['result']['total']==2
    assert 'source_path' not in str(value)
    with pytest.raises(PrepError):owner._request('document.properties',{'target':{}})


def test_gui_approval_commits_exactly_once_and_stale_approval_does_not(owner):
    owner.policy.configure(read_level='full',write_mode='ask')
    card=next(c for c in owner._request('document.cards',{})['cards'] if c['group']=='Materials')
    before=owner.session.document.revision
    params={'handle':owner._handle(),'target':card['ref'],'values':{'young_modulus':12345.}}
    with pytest.raises(PrepError) as exc:owner._request('document.edit',params)
    assert exc.value.code=='approval_required' and owner.session.document.revision==before
    owner.automation_dock.decide(True)
    assert owner.session.document.revision==before+1
    value=next(v for v in owner.session.card_fields(card['ref']['object_id']) if v['name']=='young_modulus')['value']
    assert value==12345
    params={'handle':owner._handle(),'target':card['ref'],'values':{'young_modulus':333.}}
    with pytest.raises(PrepError):owner._request('document.edit',params)
    owner.session.undo();current=owner.session.document.revision
    owner.automation_dock.decide(True)
    assert owner.session.document.revision==current
    assert 'changed' in owner.automation_dock.status.text().lower()


def test_export_permission_boundary_and_actual_output(owner,tmp_path):
    owner.policy.configure(read_level='structure',write_mode='free',working=tmp_path)
    params={'handle':owner._handle(),'action':'model.export','arguments':{'file':'exports/model_0000.rad'}}
    result=owner._request('automation.call',params)
    assert (tmp_path/'exports/model_0000.rad').is_file()
    assert 'path' not in result['result']['result']
    params['arguments']['file']='../escape.rad'
    with pytest.raises(PrepError):owner._request('automation.call',params)
