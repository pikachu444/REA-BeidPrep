import json
from pathlib import Path
import numpy as np
import pytest

from caelab_prep.reconstruction.results import HistoryCurve,impulse_to_force
from caelab_prep.reconstruction.results.semantics import variable_contract,channel_semantics


@pytest.mark.parametrize("kind",["node","rbody","section"])
def test_every_original_variable_identity_impulse_and_display_dimension(kind):
    fixture=json.loads((Path(__file__).parent/"fixtures/th-variable-contract.json").read_text())
    for row in fixture["tables"][kind]:
        name,raw_dims,measure=variable_contract(kind,row["variable_number"])
        assert name==row["variable"]
        assert (measure in {"impulse","angular_impulse"})==row["is_impulse"]
        if row["is_impulse"]:
            curve=HistoryCurve(name,[0,.1,.4,1],[0,.01,.16,1],dimensions=raw_dims,measure=measure)
            displayed=impulse_to_force(curve)
            np.testing.assert_allclose(displayed.values,[.1,.2,.8,1.4])
            assert dict(displayed.dimensions)==row["dimensions"]
        else:assert raw_dims==(row["dimensions"] or {})


def test_unknown_codes_remain_raw_and_declared_units_are_not_guessed():
    for kind in ["node","rbody","section","spring","shell"]:
        assert channel_semantics(kind,99999,{})==("var99999","unknown",{},"raw","unknown")
    assert channel_semantics("node",620,{"impulse":"N*s"})==("REACX","impulse",{"F":1,"T":1},"impulse","N*s")
    assert variable_contract("sectio",1)==variable_contract("section",1)


def test_native_unit_factors_are_preserved_as_metadata(tmp_path,monkeypatch):
    from types import SimpleNamespace
    from caelab_prep.reconstruction.results import readers
    source=tmp_path/"caseT01";source.write_bytes(b"reader-double")
    def steps(*args,**kwargs):
        for t in [0,1]:yield t,SimpleNamespace(field_data={"radioss_th:unit_factors":np.array([1000.,.001,.001]),"radioss_th:global:mass":np.array([2.])})
    monkeypatch.setattr(readers,"_meshio",lambda:SimpleNamespace(__version__="test",read_sequence=steps))
    data=readers.read_history(source)
    assert data.metadata["native_unit_factors"]==(1000.,.001,.001)
    assert data.curves[0].unit=="unknown"
    np.testing.assert_equal(data.curves[0].values,[2.,2.])
