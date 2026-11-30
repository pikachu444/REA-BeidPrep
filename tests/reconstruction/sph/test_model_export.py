from pathlib import Path
import numpy as np
import pytest
from caelab_prep.application import PrepSession
from caelab_prep.cae_core import PrepError
from caelab_prep.reconstruction.sph.geometry import box,fill_closed
from caelab_prep.reconstruction.sph.model import make_cloud,fill_relation
from caelab_prep.reconstruction.sph.units import Units
from caelab_prep.reconstruction.sph.export import adopt_cloud,write_include
from caelab_prep.reconstruction.sph.cases import NASA_CASES,nasa_cloud,write_nasa_decks


def cloud(units=Units()):
    p,v=box([0,0,0],[2,2,2],[1,0,0],.5)
    return make_cloud(p,.5,'cubic',units,density_kg_m3=1000,geometric_volume=v,velocity_m_s=(2,0,-3))


def session():
    s=PrepSession();s.new_document('SPH',{'mass':'kg','length':'mm','time':'ms'});return s


def test_mass_unit_relation():
    a=cloud();assert a.mass_kg==pytest.approx(8e-6)
    assert a.particle_mass*len(a.points)==pytest.approx(a.mass_kg)
    assert fill_relation(.01,mass_kg=5,density_kg_m3=1000)['fraction']==.5
    assert fill_relation(.01,density_kg_m3=1000,fraction=.5)['mass_kg']==5
    assert fill_relation(.01,mass_kg=5,fraction=.5)['density_kg_m3']==1000
    with pytest.raises(ValueError):fill_relation(.01,mass_kg=11,density_kg_m3=1000)
    u=Units('g','cm','s');assert u.mass(1)==1000 and u.length(1)==100 and u.density(1000)==pytest.approx(1)


def test_atomic_adopt_collision_undo_export_reopen(tmp_path):
    s=session();before=s.document.tokens();events=[];s.subscribe(events.append)
    a=adopt_cloud(s,cloud());assert len(events)==1
    after=s.document.tokens();s.undo();assert s.document.tokens()==before
    s.redo();assert s.document.tokens()==after
    b=adopt_cloud(s,cloud());assert not(set(a['node_ids'])&set(b['node_ids']))
    assert a['part_id']!=b['part_id']
    project=tmp_path/'particles.caeprep';s.save_project(project)
    reopened=PrepSession();reopened.open_project(project)
    assert len([c for c in reopened.list_cards() if c['keyword'].startswith('/SPHCEL/')])==2
    path=tmp_path/'export'/'particles_0000.rad';s.export_rad(path)
    reread=PrepSession();reread.open_rad(path)
    assert len(reread.mesh_view()['node_ids'])==128
    assert '/PROP/TYPE34/' in path.read_text() and '/EOS/POLYNOMIAL/' in path.read_text()


def test_bad_units_stale_and_contact_leave_document_unchanged():
    s=session();before=s.document.tokens()
    for kwargs,candidate in [({},cloud(Units('kg','m','s'))),({'expected_revision':99},cloud()),({'contact_parts':[999]},cloud())]:
        with pytest.raises((ValueError,PrepError)):adopt_cloud(s,candidate,**kwargs)
        assert s.document.tokens()==before


def test_native_version_lines_and_type7_fields(tmp_path):
    a=cloud();p=write_include(tmp_path/'p.inc',a,version=2026,contact_parts=[9],gap=.125)
    text=p.read_text();cards={}
    for part in text.split('\n/'):
        rows=part.splitlines();cards[rows[0].lstrip('/')]=rows[1:]
    assert len(cards['PROP/TYPE34/1'])==4
    assert len(cards['INIVEL/TRA/1'])==3
    rows=cards['INTER/TYPE7/1'];assert int(rows[1][:10])==1 and int(rows[1][10:20])==1
    assert float(rows[4][40:60])==.125
    assert 'SURF/PART/1' in cards and 'TH/INTER/1' in cards


def test_nasa_case_mass_gap_and_bundle(tmp_path):
    assert len(NASA_CASES)==16
    for case in NASA_CASES:
        p=nasa_cloud(case['id']);assert p.points[:,2].min()==pytest.approx(1)
        assert p.particle_mass*len(p.points)==pytest.approx(case['mass_kg'])
        assert p.velocity_m_s==(0,0,-case['speed_mps'])
    paths=write_nasa_decks(tmp_path,'5-3332')
    assert '/RWALL/PARAL/' in paths[0].read_text() and '/TH/RWALL/' in paths[0].read_text()
    assert '/RUN/nasa_5_3332/1' in paths[1].read_text() and '1.5' in paths[1].read_text()


def test_nasa16_original_particle_arrays_bit_identical():
    import hashlib,json
    rows=json.loads(Path(__file__).with_name('nasa_oracle.json').read_text())['rows']
    for row in rows:
        cloud=nasa_cloud(row['case'])
        assert len(cloud.points)==row['count']
        assert hashlib.sha256(cloud.points.astype('<f8').tobytes()).hexdigest()==row['original_points_sha256']


def test_fill_mass_density_use_sampled_volume():
    import json
    from caelab_prep.reconstruction.sph.model import fill_cloud
    row=next(r for r in json.loads(Path(__file__).with_name('oracle.json').read_text())['rows'] if r['function']=='closed_check')
    surface=row['args'][0]
    a=fill_cloud(surface,.25,'cubic',Units(),fraction=.5,density_kg_m3=1000,solve_for='mass_kg')
    assert len(a.points)==32 and a.mass_kg==pytest.approx(5e-7)
    b=fill_cloud(surface,.25,'cubic',Units(),fraction=.5,mass_kg=1e-6,solve_for='density_kg_m3')
    assert b.density_kg_m3==pytest.approx(2000)
    c=fill_cloud(surface,.25,'cubic',Units(),mass_kg=5e-7,density_kg_m3=1000,solve_for='fraction')
    assert len(c.points)==32 and c.mass_kg==pytest.approx(5e-7)
