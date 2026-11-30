from hashlib import sha256
from io import BytesIO
from pathlib import Path
import os
import pytest
from pptx import Presentation
from PIL import Image
from caelab_prep.reconstruction.automation.policy import AutomationPolicy
from caelab_prep.reconstruction.automation.presentations import PresentationAutomation
from caelab_prep.cae_core import PrepError


def test_editable_presentation_preserves_template_and_capture_provenance(tmp_path):
    templates=tmp_path/'templates';templates.mkdir();work=tmp_path/'work';work.mkdir()
    source=templates/'layout.pptx';template=Presentation();template.slides.add_slide(template.slide_layouts[6]);template.save(source)
    original=source.read_bytes();policy=AutomationPolicy(working=work,templates=templates)
    buffer=BytesIO();Image.new('RGB',(200,100),(100,20,30)).save(buffer,'PNG')
    policy.artifacts['capture']={'bytes':buffer.getvalue(),'mime_type':'image/png','source':'view.capture'}
    adapter=PresentationAutomation(None,policy)
    result=adapter.dispatch('presentation.create',{'file':'report.pptx','template':'layout.pptx','slides':[{
        'title':'Native solver result','points':['Peak displacement: 0.25 mm','Mesh: 824 tetrahedra'],
        'table':[['Method','Displacement (mm)'],['Direct',.25]],'images':[{'capture_id':'capture'}],
        'notes':'Own model; original result source retained.'}]})
    assert result['added_slides']==1 and result['total_slides']==2 and result['package_verified']
    assert result['powerpoint_runtime_verified'] is False
    output=Presentation(work/'report.pptx');slide=output.slides[1]
    assert any(s.has_table and s.table.cell(1,1).text=='0.25' for s in slide.shapes)
    assert 'Native solver result' in '\n'.join(s.text for s in slide.shapes if s.has_text_frame)
    assert any(s.shape_type==13 for s in slide.shapes)
    assert source.read_bytes()==original
    assert adapter.dispatch('presentation.templates',{})['templates'][0]['name']=='layout.pptx'


def test_unsourced_image_or_invalid_late_slide_leaves_existing_report_unchanged(tmp_path):
    p=AutomationPolicy(working=tmp_path);adapter=PresentationAutomation(None,p)
    target=tmp_path/'report.pptx';target.write_bytes(b'existing output')
    with pytest.raises(PrepError):adapter.dispatch('presentation.create',{'file':'report.pptx','slides':[{'title':'first'},{'title':'invalid','images':[{'file':'private.png'}]}]})
    assert target.read_bytes()==b'existing output'
    with pytest.raises(PrepError):adapter.dispatch('presentation.create',{'file':'../outside.pptx','slides':[{'title':'escape'}]})


@pytest.mark.parametrize('fail_flush',[False,True])
def test_presentation_flush_requires_write_access_and_preserves_previous_report(tmp_path,monkeypatch,fail_flush):
    target=tmp_path/'report.pptx';target.write_bytes(b'existing report')
    adapter=PresentationAutomation(None,AutomationPolicy(working=tmp_path))
    original=os.fsync
    def windows_flush(fd):
        os.write(fd,b'')
        if fail_flush:raise OSError('storage flush failed')
        original(fd)
    monkeypatch.setattr(os,'fsync',windows_flush)
    request={'file':target.name,'slides':[{'title':'Finished result'}]}
    if fail_flush:
        with pytest.raises(OSError,match='storage flush failed'):adapter.dispatch('presentation.create',request)
        assert target.read_bytes()==b'existing report'
    else:
        adapter.dispatch('presentation.create',request)
        saved=Presentation(target)
        assert len(saved.slides)==1
        assert 'Finished result' in '\n'.join(s.text for s in saved.slides[0].shapes if s.has_text_frame)
    assert sorted(p.name for p in tmp_path.iterdir())==['report.pptx']
