"""Independent type replacement contracts; no private vendor tables or imports.

Own-input numeric cases were also passed to the isolated upstream transfer
function. Public OpenCourant readers establish the quantities independently.
These tests do not assert constitutive-law equivalence or solver acceptance.
"""
from dataclasses import replace
from pathlib import Path
import json

import pytest

from caelab_prep.reconstruction.cards import CardDocument, CardError, CardRegistry
from caelab_prep.reconstruction.cards.document import create_card
from caelab_prep.reconstruction.cards.type_change import (
    card_family, prepare_type_change, type_choices,
)


@pytest.fixture(scope='module')
def registry():
    return CardRegistry.builtin()


def card(registry, keyword, values=None, *, version=2026, newline='\n', title='Own transfer fixture'):
    schema=registry.get(keyword,version)
    fields={f.name:f'{row.key}[0].{f.name}' for row in schema.rows for f in row.fields}
    native={'header.'+schema.header_fields[0]:71}
    if 'unit_ID' in schema.header_fields:
        native['header.unit_ID']=9
    title_name='mat_title' if keyword.startswith('/MAT/') else 'prop_title'
    native[fields[title_name]]=title
    for name,value in (values or {}).items():
        native[name if '[' in name or name.startswith('header.') else fields[name]]=value
    return create_card(schema,native,version=version,newline=newline,keyword=keyword,use_defaults=False)


def named(document):
    return {v.spec.name:v.value for v in document.fields}


def decisions(draft, kind):
    return {v.source_path.rsplit('.',1)[-1]:v for v in getattr(draft,kind) if v.source_path}


@pytest.mark.parametrize('source,target,values,expected,dropped',[
    ('/MAT/LAW1','/MAT/LAW2',dict(rho_i=7.85,Refer_Rho=0.,E=210000.,nu=.3),
     dict(rho_i=7.85,Refer_Rho=0.,E=210000.,nu=.3),set()),
    ('/MAT/LAW1','/MAT/LAW6',dict(rho_i=7.85,Refer_Rho=0.,E=210000.,nu=.3),
     dict(rho_i=7.85,rho_0=0.),{'E','nu'}),
    ('/MAT/LAW1','/MAT/LAW42',dict(rho_i=7.85,E=210000.,nu=0.),dict(rho_i=7.85),{'E','nu'}),
    ('/MAT/LAW1','/MAT/LAW42',dict(rho_i=7.85,E=210000.,nu=.3),dict(rho_i=7.85,nu=.3),{'E'}),
    ('/MAT/LAW2','/MAT/LAW27',dict(a=0.,b=100.,n=0.,Fsmooth=1,Fcut=0.),
     dict(b=100.,n=0.,F_cut=0.),{'a','Fsmooth'}),
    ('/MAT/LAW2','/MAT/LAW36',dict(rho_i=7.85,E=210000.,nu=.3,Fcut=0.),
     dict(rho_i=7.85,E=210000.,nu=.3),{'Fcut'}),
    ('/MAT/LAW2','/MAT/LAW36',dict(rho_i=7.85,E=210000.,nu=.3,Fcut=100.),
     dict(rho_i=7.85,E=210000.,nu=.3,Fcut=100.),set()),
    ('/MAT/LAW2','/MAT/LAW27',dict(Iflag=1,sigma_y=9.,UTS=99.,e_UTS=.2),
     dict(a=9.),{'Iflag','UTS','e_UTS'}),
    ('/MAT/LAW25','/MAT/LAW19',dict(rho_i=7.85,E_11=100.,nu_12=.3),{}, {'rho_i','E_11','nu_12'}),
    ('/PROP/TYPE1','/PROP/TYPE9',dict(Thick=2.,N=3,Ishell=24,dm=.1,Ipos=0),
     dict(Thick=2.,N=3,Ishell=24,dm=.1),{'Ipos'}),
    ('/PROP/TYPE1','/PROP/TYPE11',dict(Thick=2.,N=3,Ishell=24,dm=.1,Ipos=0),
     dict(Thick=2.,I_shell=24,d_m=.1),{'N','Ipos'}),
    ('/PROP/TYPE1','/PROP/TYPE14',dict(Thick=2.,N=3,Ishell=24,dm=.1,Ipos=0),
     {},{'Thick','N','Ishell','dm','Ipos'}),
    ('/PROP/TYPE14','/PROP/TYPE20',dict(Isolid=1,Ismstr=2,qa=1.1,qb=1.2,h=.1,dtmin=.01),
     dict(I_smstr=2,q_a=1.1,q_b=1.2,dt_min=.01),{'Isolid','h'}),
])
def test_own_input_transfer_cases(registry,source,target,values,expected,dropped):
    original=card(registry,source,values);text=original.text
    draft=prepare_type_change(original,target,registry=registry)
    result=named(draft.candidate)
    assert not draft.candidate.errors
    assert {name:result[name] for name in expected}==expected
    assert {v.target_path.rsplit('.',1)[-1] for v in draft.carried}==set(expected)
    assert set(decisions(draft,'dropped'))==dropped
    assert original.text==text
    assert named(draft.candidate)[original.schema.header_fields[0]]==71
    assert result['unit_ID']==9
    assert result.get('mat_title',result.get('prop_title'))=='Own transfer fixture'
    assert all(v.sources and all(u.startswith('https://github.com/OpenCourant/') for u in v.sources)
               for v in draft.carried)


def test_all_registered_same_family_pairs_are_available_and_have_valid_drafts(registry):
    counts={}
    for family in ('MAT','PROP'):
        keywords=[k for k in registry.keywords() if k.startswith('/'+family+'/')]
        counts[family]=len(keywords)
        for source in keywords:
            original=card(registry,source)
            assert set(type_choices(original,registry))==set(keywords)
            for target in keywords:
                draft=prepare_type_change(original,target,registry=registry)
                assert not draft.candidate.errors, (source,target,draft.candidate.errors)
                assert draft.candidate.schema.keyword==target
                assert named(draft.candidate)[original.schema.header_fields[0]]==71
                assert named(draft.candidate).get('mat_title',named(draft.candidate).get('prop_title'))=='Own transfer fixture'
    assert counts=={'MAT':49,'PROP':22}


def test_sanitized_all_pair_observations_and_explicit_public_differences(registry):
    data=json.loads(Path(__file__).with_name('fixtures').joinpath('type-change-observations.json').read_text())
    assert set(data)=={'schema_version','scope','pair_probe','focused_cases','all_pair_cases','comparison'}
    assert data['schema_version']==1 and len(data['focused_cases'])==13
    rows=data['all_pair_cases'];comparison=data['comparison']
    assert len(rows)==2814 and len({(r['source'],r['target']) for r in rows})==2814
    assert comparison['same_retained_decisions']==2728
    differences={(r['source'],r['target']):r for r in comparison['differences']}
    assert len(differences)==86 and comparison['unbuildable_count']==0
    for row in rows:
        assert set(row)=={'source','target','inputs','pair_known','carried','dropped','native_id','title'}
        assert row['source']!=row['target'] and len(row['inputs'])<=5
        assert all(value==.25 for value in row['inputs'].values())
        assert row['native_id']==71 and row['title']=='Own transfer fixture'
        expected={(v['from'],v['to']) for v in row['carried']}
        difference=differences.get((row['source'],row['target']))
        if difference:
            expected-=set(map(tuple,difference['original_only']))
            expected|=set(map(tuple,difference['product_only']))
        draft=prepare_type_change(card(registry,row['source'],row['inputs']),row['target'],registry=registry)
        actual={(v.source_path.rsplit('.',1)[-1],v.target_path.rsplit('.',1)[-1]) for v in draft.carried}
        assert actual==expected,(row['source'],row['target'],expected,actual)


def test_public_source_manifest_contains_identities_not_bodies():
    path=Path(__file__).resolve().parents[3]/'docs/reconstruction/cards/type-change-public-sources.json'
    data=json.loads(path.read_text());assert len(data['files'])==32
    assert data['commit']=='b86362f3e70a24fd6bc0d7b0cfdfaf8dd810d592'
    for record in data['files']:
        assert set(record)=={'path','blob','sha256','bytes','url'}
        assert record['url']==data['repository']+'/blob/'+data['commit']+'/'+record['path']
        assert len(record['sha256'])==64 and len(record['blob'])==40 and record['bytes']>0


def test_blank_source_field_and_explicit_zero_have_distinct_decisions(registry):
    empty=prepare_type_change(card(registry,'/MAT/LAW1'),'/MAT/LAW42',registry=registry)
    zero=prepare_type_change(card(registry,'/MAT/LAW1',{'nu':0.}),'/MAT/LAW42',registry=registry)
    assert not empty.dropped
    assert decisions(zero,'dropped')['nu'].value==0.
    assert 'Zero has different' in decisions(zero,'dropped')['nu'].reason
    assert named(zero.candidate)['nu'] is None


def test_same_name_hydro_nu_is_not_poisson_ratio(registry):
    draft=prepare_type_change(card(registry,'/MAT/LAW6',{'nu':2.5}),'/MAT/LAW1',registry=registry)
    assert not draft.carried
    assert named(draft.candidate)['nu'] is None
    assert set(decisions(draft,'dropped'))=={'nu'}


def test_public_law4_bindings_use_real_native_fields_and_are_not_vendor_pseudo_names(registry):
    draft=prepare_type_change(card(registry,'/MAT/LAW2',{'rho_i':7.8,'E':210000.,'nu':.3,'a':100.,'n':0.,'m':0.}),
                              '/MAT/LAW4',registry=registry)
    values=named(draft.candidate)
    assert {name:values[name] for name in ('rho_i','E','nu','a','m')}==dict(rho_i=7.8,E=210000.,nu=.3,a=100.,m=0.)
    assert values['n'] is None
    assert 'Zero has different' in decisions(draft,'dropped')['n'].reason
    assert not any('(input)' in v.target_path for v in draft.carried)


def test_reference_density_public_extension_is_explicitly_distinct_from_old_metadata_gap(registry):
    draft=prepare_type_change(card(registry,'/MAT/LAW27',{'Refer_Rho':7.8}),'/MAT/LAW1',registry=registry)
    assert named(draft.candidate)['Refer_Rho']==7.8
    assert decisions(draft,'carried')['Refer_Rho'].quantity=='Reference mass density'


@pytest.mark.parametrize('source,target',[('/PROP/TYPE2','/PROP/TRUS'),('/PROP/TRUS','/PROP/TYPE2')])
def test_public_aliases_of_same_truss_reader_keep_both_physical_inputs(registry,source,target):
    draft=prepare_type_change(card(registry,source,{'AREA':2.5,'GAP':0.}),target,registry=registry)
    assert named(draft.candidate)['AREA']==2.5 and named(draft.candidate)['GAP']==0.
    assert len(draft.carried)==2 and not draft.dropped


def test_zero_filter_depends_on_source_rate_branch(registry):
    source=card(registry,'/MAT/LAW2',{'flagVP':1,'Fcut':0.})
    draft=prepare_type_change(source,'/MAT/LAW27',registry=registry)
    assert named(draft.candidate)['F_cut'] is None
    assert '10000-per-second' in decisions(draft,'dropped')['Fcut'].reason


def test_type11_layer_count_can_leave_but_never_synthesize_new_layers(registry):
    source=card(registry,'/PROP/TYPE11',{'N':2,'r005[0].mat_ID_i':3,'r005[1].mat_ID_i':4})
    draft=prepare_type_change(source,'/PROP/TYPE1',registry=registry)
    assert named(draft.candidate)['N']==2
    assert len([v for v in draft.dropped if v.source_path.endswith('mat_ID_i')])==2
    reverse=prepare_type_change(draft.candidate,'/PROP/TYPE11',registry=registry)
    assert named(reverse.candidate)['N'] is None
    # The native N=blank default may expose a blank default layer, but no
    # source layer material or other value may be fabricated or copied.
    assert all(v.value is None for v in reverse.candidate.fields if v.path.startswith('r005'))


def test_explicit_target_formulation_prevents_zero_default_from_old_formulation(registry):
    source=card(registry,'/PROP/TYPE1',{'Ishell':1,'hm':0.})
    target=card(registry,'/PROP/TYPE9')
    path=next(v.path for v in target.fields if v.spec.name=='Ishell')
    draft=prepare_type_change(source,'/PROP/TYPE9',registry=registry,target_values={path:24})
    assert named(draft.candidate)['Ishell']==24
    assert named(draft.candidate)['hm'] is None
    assert 'Zero has different' in decisions(draft,'dropped')['hm'].reason


def test_blank_and_zero_default_formulation_do_not_create_false_semantic_difference(registry):
    source=card(registry,'/PROP/TYPE1',{'hm':0.,'hr':0.})
    target=card(registry,'/PROP/TYPE9')
    path=next(v.path for v in target.fields if v.spec.name=='Ishell')
    draft=prepare_type_change(source,'/PROP/TYPE9',registry=registry,target_values={path:0})
    assert named(draft.candidate)['hm']==0. and named(draft.candidate)['hr']==0.


def test_source_comments_line_endings_and_no_final_newline_survive(registry):
    source=card(registry,'/MAT/ELAST',dict(E=210000.,nu=.3),newline='\r\n')
    lines=source.text.splitlines(keepends=True)
    text=lines[0]+'# source comment\r\n'+''.join(lines[1:3])+'  $ trailing explanation\r\n'+''.join(lines[3:]).rstrip('\r\n')
    source=CardDocument(text,source.schema,2026)
    draft=prepare_type_change(source,'/MAT/LAW2',registry=registry)
    assert draft.candidate.keyword=='/MAT/PLAS_JOHNS'
    assert '# source comment\r\n' in draft.candidate.text
    assert '  $ trailing explanation\r\n' in draft.candidate.text
    assert not draft.candidate.text.endswith(('\r','\n'))
    assert all(line.endswith('\r\n') for line in draft.candidate.lines[:-1])
    assert source.text==text


def test_inline_header_comment_and_unterminated_final_comment_survive(registry):
    original=card(registry,'/MAT/LAW1',{'E':100.})
    lines=list(original.lines);lines[0]=lines[0].rstrip('\n')+'  # material annotation\n'
    source=CardDocument(''.join(lines)+'$ final unterminated comment',original.schema,2026)
    draft=prepare_type_change(source,'/MAT/LAW2',registry=registry)
    assert draft.candidate.lines[0].endswith('  # material annotation\n')
    assert '$ final unterminated comment\n' in draft.candidate.text
    assert named(draft.candidate)['E']==100.
    assert not draft.candidate.text.endswith('\n')


def test_unmodeled_nonblank_source_data_is_in_loss_report(registry):
    a=card(registry,'/MAT/LAW1',dict(E=10.))
    source=CardDocument(a.text+'unmodeled own data\n',a.schema,a.version)
    draft=prepare_type_change(source,'/MAT/LAW2',registry=registry)
    assert any(v.source_path.startswith('unmodeled.') and v.value=='unmodeled own data' for v in draft.dropped)
    assert 'unmodeled own data' not in draft.candidate.text


def test_target_without_unit_header_reports_loss(registry):
    draft=prepare_type_change(card(registry,'/MAT/LAW1'),'/MAT/PLAS_PREDEF',registry=registry)
    assert decisions(draft,'dropped')['unit_ID'].value==9
    assert any('unit_ID=9' in warning for warning in draft.warnings)


@pytest.mark.parametrize('header',['header.mat_ID','header.unit_ID','r000[0].mat_title'])
def test_identity_unit_and_title_cannot_be_overridden(registry,header):
    with pytest.raises(CardError,match='preserves'):
        prepare_type_change(card(registry,'/MAT/LAW1'),'/MAT/LAW2',registry=registry,
                            target_values={header:'changed' if header.endswith('title') else 99})


def test_absent_optional_unit_is_also_preserved_as_absent(registry):
    original=card(registry,'/MAT/LAW1',{'E':210000.})
    lines=list(original.lines);lines[0]='/MAT/LAW1/71\n'
    source=CardDocument(''.join(lines),original.schema,2026)
    with pytest.raises(CardError,match='unit reference'):
        prepare_type_change(source,'/MAT/LAW2',registry=registry,target_values={'header.unit_ID':9})
    draft=prepare_type_change(source,'/MAT/LAW2',registry=registry)
    assert draft.candidate.lines[0]=='/MAT/LAW2/71\n'


def test_target_specific_inputs_are_explicit_not_described_as_automatic_carry(registry):
    source=card(registry,'/MAT/LAW1',{'E':100.})
    draft=prepare_type_change(source,'/MAT/LAW2',registry=registry,target_values={'r002[0].E':200.})
    assert named(draft.candidate)['E']==200.
    assert not draft.carried
    assert any(v.target_path=='r002[0].E' and v.value==200. and v.reason=='Explicit target input.' for v in draft.new_fields)
    assert decisions(draft,'dropped')['E'].value==100.


def test_same_type_is_lossless_noop_and_rejects_conversion_overrides(registry):
    source=card(registry,'/MAT/LAW1',dict(E=123.))
    draft=prepare_type_change(source,'/MAT/ELAST',registry=registry)
    assert draft.candidate is source and not draft.dropped and not draft.new_fields
    assert draft.mapping_status=='unchanged'
    with pytest.raises(CardError,match='existing card'):
        prepare_type_change(source,'/MAT/LAW1',registry=registry,target_values={'r002[0].E':456.})


def test_source_errors_are_never_silently_dropped(registry):
    source=card(registry,'/MAT/LAW1',dict(E=123.))
    value=next(v for v in source.fields if v.spec.name=='E')
    lines=list(source.lines);lines[value.line]='invalid E'.ljust(20)+lines[value.line][20:]
    broken=CardDocument(''.join(lines),source.schema,2026)
    assert broken.errors
    with pytest.raises(CardError,match='Repair invalid'):
        prepare_type_change(broken,'/MAT/LAW2',registry=registry)


def test_cross_family_unknown_type_and_invalid_id_are_explicit_errors(registry):
    source=card(registry,'/MAT/LAW1')
    with pytest.raises(CardError,match='same|stay within'):
        prepare_type_change(source,'/PROP/TYPE1',registry=registry)
    with pytest.raises(CardError,match='No registered'):
        prepare_type_change(source,'/MAT/LAW999999',registry=registry)
    with pytest.raises(CardError):card_family('/FAIL/JOHNSON')
    source=card(registry,'/MAT/LAW1',{'header.mat_ID':0})
    with pytest.raises(CardError,match='positive native'):
        prepare_type_change(source,'/MAT/LAW2',registry=registry)


def test_new_type_field_width_cannot_truncate_title(registry):
    source=card(registry,'/PROP/TYPE1',title='x'*90)
    with pytest.raises(CardError):
        prepare_type_change(source,'/PROP/TYPE34',registry=registry)


def test_choices_respect_version_availability(registry):
    base=registry.get('/MAT/LAW1',2026)
    from caelab_prep.reconstruction.cards.model import VersionRange
    future=replace(registry.get('/MAT/LAW2',2026),version=VersionRange(2026,None))
    local=CardRegistry([base,future])
    original=card(local,'/MAT/LAW1',version=2025)
    assert type_choices(original,local)==('/MAT/LAW1',)
    with pytest.raises(CardError):prepare_type_change(original,'/MAT/LAW2',registry=local)


@pytest.mark.parametrize('kind,expected',[(2,'truss'),(3,'beam'),(13,'spring'),(19,'shell'),(20,'solid'),(34,'sph'),(45,'spring')])
def test_property_element_classes_follow_public_element_families(registry,kind,expected):
    draft=prepare_type_change(card(registry,f'/PROP/TYPE{kind}'),'/PROP/TYPE1',registry=registry)
    assert draft.source_element_class==expected
