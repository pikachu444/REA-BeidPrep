import numpy as np
import pytest
from caelab_prep.reconstruction.connectors.cad import BodyMapping,save_mappings,load_mappings,rim_nodes


def test_mapping_round_trip_hash_and_owned_rim(tmp_path):
    shape=tmp_path/'part.brep';shape.write_bytes(b'local CAD fixture')
    mapping=BodyMapping.create(shape,7,face_ids=[1,3]);path=save_mappings(tmp_path/'body-map.json',[mapping])
    assert load_mappings(path)[0].native_part_id==7
    theta=np.arange(16)*2*np.pi/16;wire=np.column_stack((3*np.cos(theta),3*np.sin(theta),np.zeros(16)))
    ids=range(1,18);xyz=np.vstack([wire,[0,0,0]])
    assert rim_nodes(xyz,ids,wire,.01)==tuple(range(1,17))
    shape.write_bytes(b'changed')
    with pytest.raises(ValueError,match='changed'):mapping.validate()


def test_mapping_rejects_invalid_part_and_face_indices(tmp_path):
    shape=tmp_path/'part.brep';shape.write_bytes(b'fixture')
    for part in (0,-1,2.5,True):
        with pytest.raises(ValueError):BodyMapping.create(shape,part)
    for faces in ([-1],[1.5],[True]):
        with pytest.raises(ValueError):BodyMapping.create(shape,1,face_ids=faces)
