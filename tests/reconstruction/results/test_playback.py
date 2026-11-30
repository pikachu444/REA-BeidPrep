import json
from pathlib import Path
import numpy as np
import pytest
from caelab_prep.reconstruction.results.playback import fraction,deformation_auto_scale
CASES=json.loads(Path(__file__).with_name('fixtures').joinpath('playback-original.json').read_text())['fixtures']
@pytest.mark.parametrize('case',CASES)
def test_original_unchanged_playback_and_scale(case):
    if case['operation']=='playback_fraction':value=fraction(case['mode'],case['index'],case['steps'])
    else:
        b=case['bounds'];points=np.array([[b[0],b[2],b[4]],[b[1],b[3],b[5]]]);value=deformation_auto_scale(points,np.asarray(case['values'],float))
    np.testing.assert_allclose(value,case['output'],rtol=0,atol=0)
