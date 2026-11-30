from pathlib import Path
import json
import numpy as np
import pytest
from caelab_prep.reconstruction.results.plot_queries import parse_range,fit_visible_y,nearest_recorded
from caelab_prep.reconstruction.results import ResultError
CASES=json.loads(Path(__file__).with_name('fixtures').joinpath('plot-query-original.json').read_text())['fixtures']
@pytest.mark.parametrize('case',CASES)
def test_original_range_fit_and_pixel_nearest_recorded_sample(case):
    if case['operation']=='parse':
        if 'error' in case or case.get('nonfinite_original'):
            with pytest.raises(ResultError):parse_range(case['text'])
        else:assert parse_range(case['text'])==(None if case['value'] is None else tuple(case['value']))
    elif case['operation']=='fit':
        if case['text'] is None:
            with pytest.raises(ResultError,match='COVERAGE'):fit_visible_y([(np.array([0.,1,2]),case['y'])],case['xlim'])
        else:
            result=fit_visible_y([(np.array([0.,1,2]),case['y'])],case['xlim']);assert f'{result[0]:.6g} – {result[1]:.6g}'==case['text']
    else:
        result=nearest_recorded([(7,np.array([0,1,2.]),np.array([0,2,4.]))],case['position'],lambda p:p*10,pixel_ratio=case['pixel_ratio'])
        assert (None if result is None else [result['key'],result['sample']])==case['answer']


def test_nearest_sample_is_not_an_interpolated_line_point_and_preserves_tie_order():
    lines=[('first',[0,10],[0,0]),('second',[0,10],[0,0])]
    assert nearest_recorded(lines,[500,0],lambda xy:xy*100) is None
    result=nearest_recorded(lines,[1,1],lambda xy:xy*100);assert result['key']=='first' and result['sample']==0 and result['x']==0
    result=nearest_recorded([('a',[0,np.nan,2],[0,1,2])],[20,20],lambda xy:xy*10);assert result['sample']==2


def test_log_fit_positive_constant_and_rejection_without_visible_points():
    lo,hi=fit_visible_y([([0,1],[10,10])],(0,1),log=True);assert 0<lo<10<hi
    with pytest.raises(ResultError,match='LOG_AXIS'):fit_visible_y([([0,1],[-1,3])],(0,1),log=True)
    with pytest.raises(ResultError,match='PRECISION'):fit_visible_y([([0,1],[-1.7e308,1.7e308])],(0,1))
