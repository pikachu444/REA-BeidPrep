"""Published FastMCP/mcpc CLI reaches real CAD tooling and native approval."""
import os
import pytest
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from test_mcp_client import mcp_owner,pump_until
from reconstruction.automation.test_tooling import cad_runtime,plate,add_rings
from caelab_prep.reconstruction.cad.archive import load_document
from caelab_prep.ui.reconstruction_cad_document import CadDocumentDialog

pytestmark=[pytest.mark.usefixtures('qt_widgets'),pytest.mark.skipif(
    not ((os.environ.get('CAELAB_MCPC') or os.environ.get('CAELAB_FASTMCP')) and os.environ.get('CAELAB_MCP_PYTHON')),
    reason='Actual published MCP client and isolated server runtime required')]


def test_published_client_prepares_and_approves_native_washer_and_rivet(mcp_owner,cad_runtime,tmp_path):
    host,session,client=mcp_owner;owner=host._live_control
    dialog=CadDocumentDialog(host,enable_preview=False,worker=str(cad_runtime));host.reconstruction_cad_document_dialog=dialog
    try:
        dialog.import_files([plate(cad_runtime,tmp_path/'own-annulus.brep')],brep_unit='mm')
        pump_until(lambda:dialog.process is None)
        body=load_document(session)['data']['bodies'][0]
        discovery=client.tool('prep_actions')
        assert {'tooling.prepare_washers','tooling.prepare_rivets','tooling.status','cad.make_washers','connectors.create_rivets'}<=discovery['actions'].keys()
        owner.policy.configure(write_mode='ask');before=session.document.tokens()
        def action(name,args,*,error=None):
            return client.tool('prep_action',{'action':name,'arguments':args,'handle':owner._handle()},error=error)
        started=action('tooling.prepare_washers',{'body':body['uid']})['result'];pump_until(lambda:dialog.process is None)
        status=action('tooling.status',{'plan_id':started['plan_id']})['result']
        assert status['state']=='candidate' and status['counts']['rings']==1 and session.document.tokens()==before
        action('cad.make_washers',status['apply_arguments'],error='approval_required')
        pending=next(iter(owner.policy.pending.values()));assert pending.params['arguments']==status['apply_arguments']
        assert pending.params['arguments']['parameters']['pad']==3
        QTest.mouseClick(owner.automation_dock.approve,Qt.LeftButton)
        applied=action('tooling.status',{'plan_id':started['plan_id']})['result']
        assert applied['state']=='applied' and load_document(session)['data']['bodies'][0]['topology']['face_count']==2
        owner.policy.configure(write_mode='free')
        client.tool('prep_undo',{'handle':owner._handle()});assert session.document.tokens()==before
        # Real mesh discovery and native mutation also travel through the same
        # published client, server process, IPC owner and read/write gates.
        owner.policy.configure(write_mode='free');add_rings(session)
        before=session.document.tokens()
        started=action('tooling.prepare_rivets',{'discovery':'mesh'})['result'];pump_until(lambda:dialog.process is None)
        status=action('tooling.status',{'plan_id':started['plan_id']})['result']
        assert status['state']=='candidate' and status['counts']['groups']==1
        applied=action('connectors.create_rivets',status['apply_arguments'])['result']
        assert applied['created']['rbe2_cards']==3
        assert sum(card['keyword'].startswith('/RBE2/') for card in session.list_cards())==3
        client.tool('prep_undo',{'handle':owner._handle()});assert session.document.tokens()==before
    finally:dialog.close();QApplication.processEvents()
