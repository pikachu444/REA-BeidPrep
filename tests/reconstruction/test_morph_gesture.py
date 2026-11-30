from pathlib import Path
import sys
import numpy as np
import pytest

from caelab_prep.application import PrepSession
from caelab_prep.cae_core import PrepError
from caelab_prep.reconstruction.morph_gesture import MorphGesture, SessionMorph, drag_seeds

sys.path.insert(0, str(Path(__file__).parents[1]))
from test_node_morph import opened_grid, points


def test_complete_gesture_crosses_part_boundaries_and_undo_save_export(tmp_path):
    session = opened_grid(tmp_path)
    service = SessionMorph(session)
    before = points(session)
    revisions = session.document.revision
    events = []
    session.subscribe(events.append)
    gesture = service.begin([225], metric="ring")
    assert 226 in gesture.field.ids and 227 in gesture.field.ids
    assert 1001 not in gesture.field.ids
    for dz in (.1, .4, .2):
        preview = gesture.positions((0, 0, dz))
        assert preview[225][2] == dz
        assert points(session) == before and events == []
    service.commit(gesture, (0, 0, 2))
    moved = points(session)
    assert moved[225][2] == 2 and moved[226][2] > 0
    assert len(events) == 1 and session.document.revision == revisions + 1
    session.undo()
    assert points(session) == before
    session.redo()
    assert points(session) == moved
    saved = tmp_path / "morph.caeprep"
    session.save_project(saved)
    reopened = PrepSession()
    reopened.open_project(saved)
    assert points(reopened) == moved
    target = tmp_path / "export" / "morph_0000.rad"
    reopened.export_rad(target)
    exported = PrepSession()
    exported.open_rad(target)
    assert points(exported) == moved


def test_multi_family_influence_and_no_implicit_quality_rejection(tmp_path):
    # A quad, bar and tetra share topology; every incident cell contributes.
    p = {i: (float(i), 0., 0.) for i in range(1, 9)}
    g = MorphGesture.create(p, [(1,2,3,4), (4,5), (5,6,7,8)], [1], rings=4, metric="ring")
    assert dict(zip(g.field.ids, g.field.layers)) == {2:1,3:1,4:1,5:2,6:3,7:3,8:3}
    session = opened_grid(tmp_path)
    service = SessionMorph(session)
    g = service.begin([225])
    service.commit(g, (0,0,10000))
    assert points(session)[225][2] == 10000


def test_cancel_zero_and_stale_gestures_never_commit(tmp_path):
    s = opened_grid(tmp_path)
    service = SessionMorph(s)
    before = s.document.tokens()
    g = service.begin([225]); g.positions((0,0,1)); g.cancel()
    with pytest.raises(PrepError, match="ended"):
        service.commit(g,(0,0,1))
    assert s.document.tokens() == before
    assert service.commit(service.begin([225]),(0,0,0)) is None
    assert s.document.tokens() == before
    g = service.begin([225])
    service.commit(service.begin([1]),(.1,0,0))
    after = s.document.tokens()
    with pytest.raises(PrepError, match="changed"):
        service.commit(g,(0,0,1))
    assert s.document.tokens() == after


def test_protected_follower_refuses_whole_gesture():
    p = {1:(0,0,0),2:(1,0,0),3:(2,0,0)}
    with pytest.raises(PrepError, match="initial state"):
        MorphGesture.create(p, [(1,2),(2,3)],[1],owners={1:"model",2:"state",3:"model"},protected_owners=["state"])
    assert drag_seeds(1,[99,2,1],p) == (1,2)
    assert drag_seeds(3,[1,2],p) == (3,)


def test_state_include_detection_and_no_finite_radius(tmp_path):
    s = opened_grid(tmp_path)
    resource = next(r for r in s._deck_resources() if r.is_include)
    resource.name = "INITIAL.STA"
    with pytest.raises(PrepError, match="initial state"):
        SessionMorph(s).begin([225])
    resource.name = "mesh.inc"
    g = SessionMorph(s).begin([225],metric="distance")
    assert 226 in g.field.ids
    assert np.isfinite(g.field.weights).all()
