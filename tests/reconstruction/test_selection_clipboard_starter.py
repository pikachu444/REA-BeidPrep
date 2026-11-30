"""Optional real public-solver parsing of independently generated selections."""
import os
from pathlib import Path
import re
import subprocess
import pytest
from caelab_prep.reconstruction.selection_clipboard import FaceSegment,selection_text
from caelab_prep.reconstruction.runner.service import RunRequest,runtime_environment


@pytest.mark.parametrize('kind',['node','part','face','legacy_node'])
def test_actual_starter_selection_syntax(tmp_path,kind):
    root=Path(os.environ.get('CAELAB_OPENCOURANT_ROOT',Path(__file__).resolve().parents[3]/'beidprep-reconstruction/opencourant-runtime/OpenCourant'))
    starter=root/'exec/starter_linux64_gf';engine=root/'exec/engine_linux64_gf'
    if not starter.is_file() or not engine.is_file():pytest.skip('public OpenCourant runtime unavailable')
    if kind=='face':payload=selection_text(faces=[FaceSegment(17,(1,2,3,3))])['text']
    elif kind=='part':payload=selection_text(parts=[1])['text']
    else:payload=selection_text(nodes=[4,1,2])['text']
    if kind=='legacy_node':payload=payload.replace('/GRNOD/NODE/1','/GRNOD/1')
    source=Path(__file__).with_name('fixtures')/'clipboard_base.rad'
    deck=tmp_path/'clipboard_0000.rad';deck.write_text(source.read_text().replace('/END\n',payload+'\n/END\n'))
    request=RunRequest(str(deck),str(starter),str(engine),solver_root=str(root))
    result=subprocess.run([str(starter),'-i',deck.name,'-nt','1','-np','1'],cwd=tmp_path,env=runtime_environment(request),capture_output=True,text=True,timeout=30)
    (tmp_path/'starter.log').write_text(result.stdout+result.stderr)
    errors=re.search(r'(\d+)\s*ERROR\(S\)',result.stdout)
    if kind=='legacy_node':
        assert result.returncode==2 and errors and int(errors[1])==2,result.stdout
        assert '/GRNOD/1' in result.stdout and 'Cannot read a floating point value' in result.stdout
    else:assert result.returncode==0 and errors and int(errors[1])==0,result.stdout
