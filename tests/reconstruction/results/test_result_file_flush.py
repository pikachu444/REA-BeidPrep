"""Result publication uses writable file handles on Windows and POSIX."""
import os

import numpy as np
import pytest

from caelab_prep.reconstruction.automation.policy import AutomationPolicy
from caelab_prep.reconstruction.results.automation import ResultsAutomation
from caelab_prep.reconstruction.results.contracts import HistoryCurve


@pytest.mark.parametrize('fail_flush', [False, True])
def test_history_csv_flush_and_atomic_replacement(tmp_path, monkeypatch, fail_flush):
    curve = HistoryCurve('Force', [0, 1, 2], [10, 20, 30], unit='N', time_unit='ms')
    adapter = ResultsAutomation(None, AutomationPolicy(working=tmp_path))
    monkeypatch.setattr(adapter, '_selected_curves', lambda ids: (None, [('force', curve)]))
    target = tmp_path / 'force.csv'
    target.write_bytes(b'existing user output')
    original = os.fsync

    def windows_flush(fd):
        os.write(fd, b'')  # Windows fsync needs write access; preserve bytes.
        if fail_flush:
            raise OSError('storage flush failed')
        original(fd)

    monkeypatch.setattr(os, 'fsync', windows_flush)
    if fail_flush:
        with pytest.raises(OSError, match='storage flush failed'):
            adapter._history_export({'curve_ids': ['force'], 'output': target.name})
        assert target.read_bytes() == b'existing user output'
    else:
        result = adapter._history_export({'curve_ids': ['force'], 'output': target.name})
        assert result['bytes'] == target.stat().st_size
        np.testing.assert_array_equal(np.loadtxt(target, delimiter=',', skiprows=1), [[0, 10], [1, 20], [2, 30]])
    assert sorted(path.name for path in tmp_path.iterdir()) == ['force.csv']
