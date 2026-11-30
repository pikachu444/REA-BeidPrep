from pathlib import Path
from dataclasses import replace
import os
import numpy as np
import pytest
from caelab_prep.reconstruction.runner import RunRequest,RunService,build_commands
from caelab_prep.reconstruction.runner._snapshot import snapshot_radioss_input


def test_default_engine_symlink_cannot_escape_input_bundle(tmp_path):
    source=tmp_path/"source";source.mkdir();outside=tmp_path/"external.rad"
    outside.write_text("/RUN/case/1\n.1\n/END/ENGINE\n")
    (source/"case_0000.rad").write_text("/BEGIN\n/END\n")
    (source/"case_0001.rad").symlink_to(outside)
    run=tmp_path/"run";run.mkdir()
    with pytest.raises(ValueError,match="symlink"):snapshot_radioss_input(source/"case_0000.rad",run)
    assert not list(run.iterdir())


def test_explicit_sequence_and_engine_only_command_contract(tmp_path):
    for n in (0,1,2):
        (tmp_path/f"case_{n:04d}.rad").write_text("/BEGIN\n/END\n" if n==0 else f"/RUN/case/{n}\n.01\n/END\n")
    run=tmp_path/"fresh";run.mkdir()
    data=snapshot_radioss_input(tmp_path/"case_0000.rad",run,engine_inputs=[tmp_path/"case_0001.rad",tmp_path/"case_0002.rad"])
    request=RunRequest("input","starter","engine")
    assert [argv[argv.index("-i")+1] for _,argv in build_commands(request,data)]==["case_0000.rad","case_0001.rad","case_0002.rad"]
    (tmp_path/"case_0001_0001.rst").write_bytes(b"opaque-native-restart")
    resumed=tmp_path/"resumed";resumed.mkdir()
    data=snapshot_radioss_input(tmp_path/"case_0002.rad",resumed,restart_from=tmp_path)
    assert [phase for phase,_ in build_commands(request,data)]==["engine"]
    assert (resumed/"case_0001_0001.rst").read_bytes()==b"opaque-native-restart"
    assert data["files"][-1]["original_sha256"]==data["files"][-1]["execution_sha256"]
    bad=tmp_path/"bad";bad.mkdir()
    with pytest.raises(ValueError,match="연속"):snapshot_radioss_input(tmp_path/"case_0000.rad",bad,engine_inputs=[tmp_path/"case_0002.rad"])


def test_actual_native_engine_sequence_and_restart_match_state(tmp_path):
    runtime=os.environ.get("BEIDPREP_SOLVER_ROOT");corpus=os.environ.get("BEIDPREP_PUBLIC_RESULTS")
    if not runtime or not corpus:pytest.skip("Actual solver runtime and public input not configured")
    from caelab_prep.reconstruction.results import read_animation,read_history,read_history_series
    runtime,corpus=Path(runtime),Path(corpus);source=tmp_path/"input";source.mkdir()
    for name in ("column_0000.rad","column_0001.rad"):(source/name).write_bytes((corpus/name).read_bytes())
    (source/"column_0002.rad").write_text((source/"column_0001.rad").read_text().replace("/RUN/column/1","/RUN/column/2").replace("0.004","0.008"))
    request=RunRequest(str(source/"column_0000.rad"),str(runtime/"exec/starter_linux64_gf"),str(runtime/"exec/engine_linux64_gf"),solver_root=str(runtime),timeout=30)
    service=RunService(tmp_path/"runs")
    try:
        service.start(replace(request,engine_inputs=(str(source/"column_0001.rad"),str(source/"column_0002.rad"))))
        sequence=service.wait(35);assert sequence["state"]=="completed",sequence["error"]
        assert [s["run_number"] for s in sequence["stages"]]==[0,1,2]
        assert len({s["log"] for s in sequence["stages"]})==3
        whole=read_history_series([Path(sequence["workdir"])/"columnT01",Path(sequence["workdir"])/"columnT02"])
        assert whole.metadata["segment_count"]==2 and len(whole.curves[0].time)>8
        service.start(request);first=service.wait(35);assert first["state"]=="completed",first["error"]
        before={p.name:p.read_bytes() for p in Path(first["workdir"]).glob("*.rst")}
        service.start(replace(request,starter=str(source/"column_0002.rad"),starter_executable="unused",restart_from=first["workdir"]))
        resumed=service.wait(35);assert resumed["state"]=="completed",resumed["error"]
        assert [s["name"] for s in resumed["stages"]]==["engine"] and resumed["stages"][0]["run_number"]==2
        assert {p.name:p.read_bytes() for p in Path(first["workdir"]).glob("*.rst")}==before
        for name in ("columnA003","columnA004"):
            a,b=(read_animation(Path(r["workdir"])/name) for r in (sequence,resumed))
            np.testing.assert_equal(a.points,b.points)
            for key in a.fields:np.testing.assert_equal(a.fields[key].values,b.fields[key].values)
        a,b=(read_history(Path(r["workdir"])/"columnT02") for r in (sequence,resumed))
        assert [c.name for c in a.curves]==[c.name for c in b.curves]
        for x,y in zip(a.curves,b.curves):np.testing.assert_equal(x.values,y.values)
    finally:assert service.close()


def test_actual_rfile_letter_sequence_restart_and_explicit_a_identifier(tmp_path):
    runtime=os.environ.get("BEIDPREP_SOLVER_ROOT");corpus=os.environ.get("BEIDPREP_PUBLIC_RESULTS")
    if not runtime or not corpus:pytest.skip("Actual solver runtime and public input not configured")
    import shutil
    from caelab_prep.reconstruction.results import read_animation,read_history
    runtime,corpus=Path(runtime),Path(corpus);source=tmp_path/"source";source.mkdir()
    shutil.copyfile(corpus/"column_0000.rad",source/"column_0000.rad")
    base=(corpus/"column_0001.rad").read_text()
    (source/"column_0001.rad").write_text(base.replace("/END","/RFILE/3\n10\n/END"))
    (source/"column_0002.rad").write_text(base.replace("/RUN/column/1","/RUN/column/2/I").replace("0.004","0.008"))
    request=RunRequest(str(source/"column_0000.rad"),str(runtime/"exec/starter_linux64_gf"),str(runtime/"exec/engine_linux64_gf"),solver_root=str(runtime),timeout=30,
        engine_inputs=tuple(str(source/f"column_{number:04d}.rad") for number in (1,2)))
    service=RunService(tmp_path/"runs")
    try:
        service.start(request);sequence=service.wait(35);assert sequence["state"]=="completed",sequence["error"]
        folder=Path(sequence["workdir"])
        assert all((folder/f"column_0001_0001_{letter}.rst").exists() for letter in "IJK")
        assert sequence["snapshot"]["engine_files"][1]["restart_letter"]=="I"
        service.start(replace(request,starter=str(source/"column_0002.rad"),starter_executable="unused",engine_inputs=(),restart_from=str(folder)))
        resumed=service.wait(35);assert resumed["state"]=="completed",resumed["error"]
        assert resumed["snapshot"]["restart_inputs"]==["column_0001_0001_I.rst"]
        assert next(item for item in resumed["snapshot"]["files"] if item.get("role")=="restart")["original_sha256"]==sequence["artifacts"]["column_0001_0001_I.rst"]["sha256"]
        a,b=(read_history(Path(row["workdir"])/"columnT02") for row in (sequence,resumed))
        for x,y in zip(a.curves,b.curves):np.testing.assert_equal(x.values,y.values)
        # RFILE emits I..Z; the engine also accepts an explicitly provided A set.
        aliases=tmp_path/"provided-A";aliases.mkdir();shutil.copyfile(folder/"column_0001_0001_I.rst",aliases/"column_0001_0001_A.rst")
        (source/"column_0002.rad").write_text((source/"column_0002.rad").read_text().replace("/2/I","/2/A"))
        service.start(replace(request,starter=str(source/"column_0002.rad"),starter_executable="unused",engine_inputs=(),restart_from=str(aliases)))
        explicit=service.wait(35);assert explicit["state"]=="completed",explicit["error"]
        actual=read_history(Path(explicit["workdir"])/"columnT02")
        for x,y in zip(a.curves,actual.curves):np.testing.assert_equal(x.values,y.values)
    finally:assert service.close()
