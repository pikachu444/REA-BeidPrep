from dataclasses import replace
import numpy as np
import pytest
from caelab_prep.reconstruction.results import HistoryCurve,HistoryDataset,Provenance,ResultError
from caelab_prep.reconstruction.results import readers


def test_history_series_keeps_provenance_and_only_deduplicates_identical_boundary(monkeypatch):
    first=Provenance("/results/aT01","a","fixture","1");second=Provenance("/results/aT02","b","fixture","1")
    curve=HistoryCurve("node",[0,1],[0,2],(first,),unit="mm",time_unit="s")
    next_curve=replace(curve,time=[1,2],values=[2,4],provenance=(second,))
    data={"a":HistoryDataset((curve,),first),"b":HistoryDataset((next_curve,),second)}
    monkeypatch.setattr(readers,"read_history",lambda path,**kw:data[path])
    result=readers.read_history_series(["a","b"])
    np.testing.assert_equal(result.curves[0].time,[0,1,2]);np.testing.assert_equal(result.curves[0].values,[0,2,4])
    assert result.curves[0].provenance==(first,second) and result.metadata["segment_count"]==2
    data["b"]=HistoryDataset((replace(next_curve,values=[3,4]),),second)
    with pytest.raises(ResultError,match="OVERLAP"):readers.read_history_series(["a","b"])
    with pytest.raises(ResultError,match="SOURCE_CHANGED"):readers.read_history_series(["a"],expected_hashes={"/results/aT01":"wrong"})
