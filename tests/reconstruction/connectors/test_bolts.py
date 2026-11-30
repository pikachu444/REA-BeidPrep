import numpy as np
import pytest
from caelab_prep.application import PrepSession
from caelab_prep.reconstruction.adoption import adopt_generated_mesh
from caelab_prep.reconstruction.connectors.geometry import discover_mesh_holes,group_concentric,Hole
from caelab_prep.reconstruction.connectors.bolts import bolt_plan
from caelab_prep.reconstruction.connectors.service import adopt_plan


def rings():
    s=PrepSession();s.new_document('Fastener',{'mass':'kg','length':'mm','time':'ms'})
    mat=s.create_material('Steel',7.8e-6,210,.3)['card_id'];prop=s.create_shell_property('Plate',1)['card_id']
    for height in (0,10):
        angles=np.arange(16)*2*np.pi/16
        xyz=np.array([[r*np.cos(a),r*np.sin(a),height] for r in (3,6) for a in angles])
        quads=[[k,16+k,16+(k+1)%16,(k+1)%16] for k in range(16)]
        adopt_generated_mesh(s,xyz,{'quad':quads},length_unit='mm',material_id=mat,property_id=prop)
    return s


def test_annular_hole_discovery_spider_shank_batch():
    s=rings();holes=discover_mesh_holes(s.mesh_view());assert len(holes)==2
    assert all(len(h.node_ids)==16 and h.nominal_bin=='M6' for h in holes)
    groups=group_concentric(holes);assert len(groups)==1 and groups[0].all_meshed
    plan=bolt_plan(s,groups);assert len(plan.metadata['groups'][0]['centers'])==2
    assert sum(t.startswith('/RBE2/') for t in plan.texts)==3
    before=s.document.tokens();adopt_plan(s,plan);after=s.document.tokens();s.undo();assert s.document.tokens()==before;s.redo();assert s.document.tokens()==after


def test_physical_shank_and_invalid_constraint_pair():
    s=rings();groups=group_concentric(discover_mesh_holes(s.mesh_view()))
    with pytest.raises(ValueError,match='physical'):bolt_plan(s,groups,spider='RBE3',shank='RBE2')
    plan=bolt_plan(s,groups,spider='RBE3',shank='BEAM',new_property={'type':3,'area':1,'iyy':1,'izz':1,'ixx':1},new_material={'rho':1,'e':100,'nu':.3})
    assert sum(t.startswith('/RBE3/') for t in plan.texts)==2
    assert sum(t.startswith('/BEAM/') for t in plan.texts)==1
    assert not plan.metadata['original_product_support']
    adopt_plan(s,plan)


def test_no_false_bridge_through_adjacent_holes():
    def hole(x,z,body):return Hole(body,1,(x,0,z),(0,0,1),3,3,'M6',True,(1,2,3))
    groups=group_concentric([hole(0,0,'a'),hole(2.9,10,'b'),hole(5.8,20,'c')])
    assert len(groups)==1 and len(groups[0].holes)==2
