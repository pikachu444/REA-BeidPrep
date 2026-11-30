from dataclasses import replace
import numpy as np
import pytest
from caelab_prep.reconstruction.results import ResultFrame,ResultField,Provenance,ResultError
from caelab_prep.reconstruction.results.visibility import visibility


def fixture():
    return ResultFrame(np.array([[0,0,0],[1,0,0],[2,0,0],[3,0,0],[8,0,0]]),((0,1),(1,2),(2,3)),np.array([3,3,3]),
        {"alive":ResultField("alive","element",[-1,0,1])},Provenance("fixture","independent","fixture","1"),part_ids=np.array([7,99,99]))


def test_part_and_nonzero_alive_masks_keep_shared_nodes_and_unknown_flags():
    frame=fixture();mask=visibility(frame,hidden_parts=[7],alive_field="alive",erosion="hide")
    np.testing.assert_equal(mask.elements,[False,False,True]);np.testing.assert_equal(mask.nodes,[False,False,True,True,False])
    assert mask.eroded_count==1 and mask.activity_unknown_count==0
    shown=visibility(frame,alive_field="alive",erosion="show");assert shown.elements.all();np.testing.assert_equal(shown.nodes,[True,True,True,True,False])
    ghost=visibility(frame,alive_field="alive",erosion="ghost")
    assert ghost.elements.all();np.testing.assert_equal(ghost.ghost_elements,[False,True,False]);np.testing.assert_equal(ghost.contour_elements,[True,False,True])
    field=ResultField("alive","element",[1,np.nan,0]);uncertain=visibility(replace(frame,fields={"alive":field}),alive_field="alive")
    np.testing.assert_equal(uncertain.elements,[True,True,False]);assert uncertain.activity_unknown_count==1
    assert visibility(frame).activity_unknown_count==3
    with pytest.raises(ResultError,match="PARTS"):visibility(frame,hidden_parts=[42])
    with pytest.raises(ResultError,match="ACTIVITY"):visibility(frame,alive_field="absent")
