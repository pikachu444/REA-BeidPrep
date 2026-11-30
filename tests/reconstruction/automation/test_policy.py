from pathlib import Path
import pytest
from caelab_prep.reconstruction.automation.policy import AutomationPolicy
from caelab_prep.cae_core import PrepError


def test_new_connection_has_no_model_or_mutation_grant(tmp_path):
    p=AutomationPolicy(working=tmp_path)
    p.require_read('local')
    with pytest.raises(PrepError,match='structure'):p.require_read('structure')
    with pytest.raises(PrepError,match='read-only'):p.require_write('edit',{'value':5})
    p.configure(read_level='full',write_mode='free');p.require_read('full');p.require_write('edit',{})
    assert AutomationPolicy(working=tmp_path).write_mode=='readonly'


def test_approval_is_exact_consumed_once_and_copy_isolated():
    p=AutomationPolicy();p.configure(write_mode='ask');params={'handle':{'revision':2},'value':10}
    with pytest.raises(PrepError) as result:p.require_write('edit',params)
    request=next(iter(p.pending.values()));params['value']=20
    assert request.params['value']==10
    p.decide(request.id,True)
    with pytest.raises(PrepError):p.require_write('edit',params)
    p.require_write('edit',{'handle':{'revision':2},'value':10})
    with pytest.raises(PrepError):p.require_write('edit',{'handle':{'revision':2},'value':10})


@pytest.mark.parametrize('name',['../outside','/tmp/absolute','C:\\secret.txt','C:relative','\\\\server\\share\\file','x/../../escape','x/./file','x//file','x:stream'])
def test_both_platform_path_escape_rules(tmp_path,name):
    p=AutomationPolicy(working=tmp_path)
    with pytest.raises(PrepError):p.resolve_file(name,write=True)


def test_symlinks_template_write_and_listing(tmp_path):
    work=tmp_path/'work';work.mkdir();outside=tmp_path/'outside';outside.mkdir();(outside/'secret').write_text('secret')
    (work/'link').symlink_to(outside,target_is_directory=True);(work/'allowed.txt').write_text('hello')
    p=AutomationPolicy(working=work,templates=outside)
    with pytest.raises(PrepError):p.resolve_file('link/secret')
    with pytest.raises(PrepError):p.resolve_file('secret',template=True,write=True)
    assert p.resolve_file('secret',template=True)==outside/'secret'
    assert p.list_files()==[{'name':'allowed.txt','bytes':5,'type':'.txt'}]
    assert p.redact({'source_path':str(outside/'secret'),'value':2,'nested':{'traceback':'secret'}})=={'value':2,'nested':{}}
