import numpy as np
import pytest

pytest.importorskip('OCC.Core.BRepPrimAPI', reason='pythonocc-core CAD runtime required')
from fixture_geometry import box
from test_normal_medial import plate_faces
from caelab_prep.reconstruction.cad.transition_patches import MedialTransitionSampler
from caelab_prep.reconstruction.cad.boundary_distance import DISTANCE_METHOD
from caelab_prep.reconstruction.cad.support_classification import CLASSIFICATION_METHOD


def test_opt_in_classification_has_a_separate_bidirectional_checkpoint_contract(tmp_path):
    solid = box(10, 8, 2); lower, upper = plate_faces(solid)
    groups = ((upper,), (lower,))
    common = dict(distance_method=DISTANCE_METHOD)
    native = MedialTransitionSampler(solid, upper, lower, groups, **common, checkpoint_directory=tmp_path/'native')
    native.point(.3, .4); native.save()
    native_manifest = (tmp_path/'native/checkpoint.json').read_bytes()
    assert native.signature['schema'] == 4 and 'solid_classification_method' not in native.signature
    selected = dict(common, solid_classification_method=CLASSIFICATION_METHOD)
    with pytest.raises(ValueError, match='point algorithm did not match'):
        MedialTransitionSampler(solid, upper, lower, groups, **selected, seed_directories=(tmp_path/'native',))
    sampler = MedialTransitionSampler(solid, upper, lower, groups, **selected, checkpoint_directory=tmp_path/'selected')
    point = sampler.point(.3, .4).copy(); sampler.save()
    assert sampler.signature['schema'] == 5
    assert sampler.signature['solid_classification_method'] == CLASSIFICATION_METHOD
    assert sampler.classifier is sampler.solver.classifier
    with pytest.raises(ValueError, match='point algorithm did not match'):
        MedialTransitionSampler(solid, upper, lower, groups, **common, seed_directories=(tmp_path/'selected',))
    resumed = MedialTransitionSampler(solid, upper, lower, groups, **selected, seed_directories=(tmp_path/'selected',))
    def no_repeat(*args): raise AssertionError('An unchanged schema5 point was solved again')
    resumed.solver = no_repeat
    assert np.array_equal(resumed.point(.3, .4), point) and resumed.solved_points == 0
    assert (tmp_path/'native/checkpoint.json').read_bytes() == native_manifest


def test_recheck_requires_explicit_metric_and_saved_points_are_reclassified(tmp_path):
    from OCC.Core.TopAbs import TopAbs_UNKNOWN
    solid = box(10, 8, 2); lower, upper = plate_faces(solid)
    groups = ((upper,), (lower,))
    with pytest.raises(ValueError, match='explicit original-boundary'):
        MedialTransitionSampler(solid, upper, lower, groups, solid_classification_method=CLASSIFICATION_METHOD)
    args = dict(distance_method=DISTANCE_METHOD, solid_classification_method=CLASSIFICATION_METHOD)
    sampler = MedialTransitionSampler(solid, upper, lower, groups, **args, checkpoint_directory=tmp_path/'points')
    sampler.point(.3, .4); sampler.save()
    resumed = MedialTransitionSampler(solid, upper, lower, groups, **args, seed_directories=(tmp_path/'points',))
    class Unclassified:
        def Perform(self, *args): pass
        def State(self): return TopAbs_UNKNOWN
    resumed.classifier = Unclassified()
    with pytest.raises(ValueError, match='reused transition point is outside'):
        resumed.point(.3, .4)
