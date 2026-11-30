from pathlib import Path
import sys
import pytest
from caelab_prep.application import PrepSession
from caelab_prep.reconstruction.adoption import append_generated_cards
sys.path.insert(0,str(Path(__file__).parents[1]))
from test_node_morph import opened_grid


@pytest.mark.usefixtures('qt_widgets')
def test_sph_particle_native_ids_display_hide_and_roundtrip(tmp_path,qt_widgets):
    from caelab_prep.ui.viewport import MeshViewport
    s=opened_grid(tmp_path)
    append_generated_cards(s,['/SPHCEL/1\n'+''.join(f'{n:10d}\n' for n in (1,2,3))],label='Test particles')
    view=s.mesh_view()
    cells=[c for c in view['cells'] if c['formulation']=='SPHCEL']
    assert [c['nodes'] for c in cells]==[(1,),(2,),(3,)]
    assert [c['id'] for c in cells]==[1,2,3]
    v=MeshViewport();v.set_mesh(view)
    assert v._family_counts['Particle']==3
    assert v._grid.GetNumberOfCells()==len(view['cells'])
    v.set_color_mode('element_family')
    v.render()
    path=tmp_path/'out'/'sph_0000.rad';s.export_rad(path)
    r=PrepSession();r.open_rad(path)
    assert len([c for c in r.mesh_view()['cells'] if c['formulation']=='SPHCEL'])==3
    v.close();v.deleteLater()
