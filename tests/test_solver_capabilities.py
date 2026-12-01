"""Capability contracts use fake executables; actual native evidence is separate."""
from dataclasses import replace
import hashlib
from pathlib import Path
import sys

import pytest

from caelab_prep.application import solver_capabilities as cap
from caelab_prep.cae_core import PrepError
from caelab_prep.reconstruction.runner import RunRequest, RunService
from caelab_prep.reconstruction.runner._snapshot import snapshot_radioss_input
from test_generated_mixed_solver import _deck, _integers


@pytest.fixture
def selected_pair(tmp_path, monkeypatch):
    starter=tmp_path/"starter";engine=tmp_path/"engine"
    starter.write_text(f"#!{sys.executable}\nfrom pathlib import Path\nPath('case_0000.out').write_text('0 ERROR(S)\\nNORMAL TERMINATION\\n')\nPath('case_0000_0001.rst').write_bytes(b'initial restart')\n")
    engine.write_text(f"#!{sys.executable}\nfrom pathlib import Path\nimport sys\np=Path(sys.argv[sys.argv.index('-i')+1]);p.with_suffix('.out').write_text('0 ERROR(S)\\nNORMAL TERMINATION\\n');p.with_name(p.stem+'_0001.rst').write_bytes(b'engine restart')\n")
    for file in (starter,engine):file.chmod(0o755)
    monkeypatch.setattr(cap,"_STARTER_SHA256",hashlib.sha256(starter.read_bytes()).hexdigest())
    monkeypatch.setattr(cap,"_ENGINE_SHA256",hashlib.sha256(engine.read_bytes()).hexdigest())
    selection=cap.select_solver_profile(cap.EXPERIMENTAL_PYRAMID_PROFILE_ID,starter,engine)
    source=tmp_path/"source";source.mkdir()
    deck,_,_=_deck("mixed","extension",17)
    comment=cap.requirement_comment(cap.requirement_for_selection(selection))
    (source/"case_0000.rad").write_text(deck.replace("#RADIOSS STARTER\n","#RADIOSS STARTER\n"+comment+"\n",1))
    (source/"case_0001.rad").write_text("/RUN/case/1\n1e-5\n/TFILE/4\n1e-6\n")
    (source/"case_0002.rad").write_text("/RUN/case/2\n2e-5\n/TFILE/4\n1e-6\n")
    return selection,source


def test_exact_pair_selection_and_changed_executable(selected_pair):
    selection,_=selected_pair
    assert cap.verify_solver_selection(cap.SolverSelection.from_dict(selection.to_dict()))==selection
    assert "starter_executable" not in cap.requirement_for_selection(selection)
    for args in ({"processes":2},{"threads":2}):
        with pytest.raises(PrepError):cap.verify_solver_selection(selection,**args)
    with pytest.raises(PrepError):
        cap.select_solver_profile(selection.profile_id,selection.engine_executable,selection.starter_executable)
    Path(selection.engine_executable).write_text("replaced executable")
    with pytest.raises(PrepError,match="바이너리 쌍"):
        cap.verify_solver_selection(selection)


@pytest.mark.parametrize("change",["material","formulation","strain","contact","thermal","mass_scaling","other_degenerate_brick"])
def test_profile_checks_actual_cards_not_only_label(change):
    deck,_,_=_deck("mixed","extension",17)
    engine="/RUN/case/1\n1e-5\n"
    if change=="material":deck=deck.replace("/MAT/LAW1/1","/MAT/LAW2/1")
    elif change=="formulation":deck=deck.replace(_integers(17,4,0,0,0,0,1000,1).rstrip(),_integers(1,4,0,0,0,0,1000,1).rstrip())
    elif change=="strain":deck=deck.replace(_integers(17,4,0,0,0,0,1000,1).rstrip(),_integers(17,2,0,0,0,0,1000,1).rstrip())
    elif change=="contact":deck+="/INTER/TYPE7/1\nContact\n"
    elif change=="thermal":deck+="/HEAT/MAT/1\nThermal\n"
    elif change=="mass_scaling":engine+="/DT/NODA/CST\n.9 1e-6\n"
    else:deck=deck.replace(_integers(2,5,6,7,8,9,9,9,9),_integers(2,5,5,7,8,9,9,9,9))
    with pytest.raises(PrepError):cap.validate_pyramid_profile_decks([("case_0000.rad",deck.encode()),("case_0001.rad",engine.encode())])


def test_model_requirement_requires_explicit_choice_and_snapshots_model(selected_pair,tmp_path):
    selection,source=selected_pair
    target=tmp_path/"bad";target.mkdir()
    with pytest.raises(ValueError,match="명시적으로"):
        snapshot_radioss_input(source/"case_0000.rad",target)
    target=tmp_path/"good";target.mkdir()
    snapshot=snapshot_radioss_input(source/"case_0000.rad",target,solver_selection=selection)
    assert snapshot["solver_requirement"]==cap.requirement_for_selection(selection)
    assert snapshot["physics_validation"]["element_count"]==3
    assert len(snapshot["model_files"])==2


def _request(selection,source):
    return RunRequest(str(source/"case_0000.rad"),selection.starter_executable,selection.engine_executable,
                      solver_selection=selection,timeout=5)


@pytest.mark.parametrize("change",["engine","input","restart"])
def test_runner_rechecks_pair_and_input_between_native_stages(selected_pair,tmp_path,monkeypatch,change):
    selection,source=selected_pair
    service=RunService(tmp_path/"runs")
    original=service._run
    def changed(phase,argv,request,deadline,run_number=1):
        result=original(phase,argv,request,deadline,run_number)
        if phase=="starter":
            filename="case_0000_0001.rst" if change=="restart" else "case_0000.rad"
            target=Path(selection.engine_executable) if change=="engine" else Path(service.snapshot()["workdir"])/filename
            target.write_text(target.read_text()+"\n# replacement after Starter\n")
        return result
    monkeypatch.setattr(service,"_run",changed)
    try:
        service.start(_request(selection,source));result=service.wait(6)
        assert result["state"]=="failed",result
        assert len(result["stages"])==1 and result["stages"][0]["state"]=="completed"
        assert not (Path(result["workdir"])/"case_0001.out").exists()
    finally:assert service.close()


@pytest.mark.parametrize("point", ["engine_sequence", "copied_restart"])
def test_runner_binds_generated_and_copied_restart_inputs(selected_pair,tmp_path,monkeypatch,point):
    selection,source=selected_pair
    service=RunService(tmp_path/"runs")
    request=_request(selection,source)
    try:
        if point=="engine_sequence":
            original=service._run
            def change_after_engine(phase,argv,request,deadline,run_number=1):
                result=original(phase,argv,request,deadline,run_number)
                if phase=="engine" and run_number==1:
                    (Path(service.snapshot()["workdir"])/"case_0001_0001.rst").write_bytes(b"changed restart")
                return result
            monkeypatch.setattr(service,"_run",change_after_engine)
            request=replace(request,engine_inputs=tuple(str(source/f"case_{n:04d}.rad") for n in (1,2)))
        else:
            service.start(request);first=service.wait(6)
            assert first["state"]=="completed",first
            from caelab_prep.reconstruction.runner import service as module
            original=module.snapshot_radioss_input
            def change_after_copy(*args,**kwargs):
                snapshot=original(*args,**kwargs)
                (Path(args[1])/snapshot["restart_inputs"][0]).write_bytes(b"changed copy")
                return snapshot
            monkeypatch.setattr(module,"snapshot_radioss_input",change_after_copy)
            request=replace(request,starter=str(source/"case_0002.rad"),restart_from=first["workdir"])
        service.start(request);result=service.wait(6)
        assert result["state"]=="failed" and "재시작" in result["error"],result
        assert not (Path(result["workdir"])/"case_0002.out").exists()
    finally:assert service.close()


def test_restart_requires_matching_receipt_model_and_restart_digest(selected_pair,tmp_path):
    selection,source=selected_pair
    service=RunService(tmp_path/"runs")
    request=_request(selection,source)
    try:
        service.start(request);first=service.wait(6)
        assert first["state"]=="completed",first
        assert all(stage["solver_binding"]==selection.to_dict() for stage in first["stages"])
        resume=replace(request,starter=str(source/"case_0002.rad"),restart_from=first["workdir"])
        service.start(resume);second=service.wait(6)
        assert second["state"]=="completed",second
        assert second["snapshot"]["parent_run_id"]==first["id"]
        assert second["snapshot"]["physics_validation"]["element_count"]==3
        assert len(second["snapshot"]["model_files"])==2
        for item in second["snapshot"]["model_files"]:
            assert (Path(second["workdir"])/item["source_copy"]).exists()
        service.start(replace(resume,solver_selection=None));missing=service.wait(6)
        assert missing["state"]=="failed" and "같은 실험" in missing["error"]
        (Path(first["workdir"])/"case_0001_0001.rst").write_bytes(b"changed restart")
        service.start(resume);changed=service.wait(6)
        assert changed["state"]=="failed" and "이전 실험" in changed["error"]
    finally:assert service.close()


def test_experimental_runner_rejects_overrides_and_wrong_paths(selected_pair):
    selection,source=selected_pair
    request=_request(selection,source)
    for kwargs in ({"extra_arguments":("-np","2")},{"threads":2},{"mpi_executable":"mpi"}):
        with pytest.raises(ValueError):replace(request,**kwargs)
