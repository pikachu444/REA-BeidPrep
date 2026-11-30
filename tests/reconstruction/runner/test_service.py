from pathlib import Path
import json
import os
import sys
import time
import pytest
from filelock import Timeout

from caelab_prep.reconstruction.runner import RunRequest, RunService, build_commands, control_text, split_arguments


def test_commands_threads_mpi_and_input_ownership():
    request=RunRequest("case_0000.rad","starter","engine",threads=4,processes=2,mpi_executable="mpiexec",extra_arguments="-foo bar")
    commands=build_commands(request,{"execution_input":"case_0000.rad","engine_input":"case_0001.rad"})
    assert commands[0][1] == ["starter","-i","case_0000.rad","-np","2","-nt","4","-foo","bar"]
    assert commands[1][1] == ["mpiexec","-n","2","engine","-i","case_0001.rad","-nt","4","-foo","bar"]
    assert split_arguments('-foo "two words"') == ("-foo","two words")
    for text in ["-i other.rad","-input other.rad","-i=other.rad"]:
        with pytest.raises(ValueError):split_arguments(text)
    with pytest.raises(ValueError):RunRequest("x","s","e",processes=2)


def test_engine_control_semantics():
    assert control_text("ANIM",cycle=12) == "/CYCLE/12\n/ANIM\n"
    assert control_text("STOP",at_time=.4) == "/TIME/0.4\n/STOP\n"
    with pytest.raises(ValueError):control_text("INVALID")
    with pytest.raises(ValueError):control_text("INFO",cycle=-1)


def setup_case(tmp_path, *, fail=False, wait=False, child=False):
    if os.name == "nt": pytest.skip("POSIX executable fixture; Windows Job Object needs a native Windows executable gate")
    source=tmp_path/"source";source.mkdir()
    (source/"case_0000.rad").write_text("/BEGIN\n#include mesh.inc\n/END\n")
    (source/"case_0001.rad").write_text("/RUN/case/1\n0.1\n/END/ENGINE\n")
    (source/"mesh.inc").write_text("/NODE\n1 0 0 0\n#ENDDATA\n")
    starter=tmp_path/"starter"
    starter.write_text(f"#!{sys.executable}\nfrom pathlib import Path\nPath('case_0000.out').write_text('0 ERROR(S)\\nNORMAL TERMINATION\\n')\nPath('case_0000_0001.rst').write_bytes(b'restart')\n")
    engine=tmp_path/"engine"
    code=f"#!{sys.executable}\nfrom pathlib import Path\nimport time,os,subprocess,sys\nprint('NC= 10 T= 0.025 ELAPSED TIME= 0.2 s REMAINING TIME= 0.1 s',flush=True)\n"
    if child:
        code+="p=subprocess.Popen([sys.executable,'-c','import signal,time;signal.signal(signal.SIGTERM,signal.SIG_IGN);time.sleep(60)']);Path('child.pid').write_text(str(p.pid))\n"
    if wait:
        code+="Path('running').write_text('yes')\nwhile True: time.sleep(.05)\n"
    else:
        footer="1 ERROR(S)\nNORMAL TERMINATION\n" if fail else "0 ERROR(S)\nNORMAL TERMINATION\n"
        code+=f"Path('case_0001.out').write_text({footer!r})\nPath('caseA001').write_bytes(b'opaque-result-preserved')\n"
    engine.write_text(code)
    for path in (starter,engine):path.chmod(0o755)
    return source,RunRequest(str(source/"case_0000.rad"),str(starter),str(engine),timeout=5)


def until(service, predicate, timeout=5):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        row=service.snapshot()
        if predicate(row):return row
        time.sleep(.02)
    raise AssertionError(service.snapshot())


def test_two_stage_run_snapshot_artifacts_and_reopen(tmp_path):
    source,request=setup_case(tmp_path)
    originals={p.name:p.read_bytes() for p in source.iterdir()}
    service=RunService(tmp_path/"runs")
    try:
        run_id=service.start(request);row=service.wait(6)
        assert row["state"] == "completed",row
        assert [s["state"] for s in row["stages"]] == ["completed","completed"]
        assert row["progress"]["cycle"] == 10
        assert row["progress"]["time"] == .025
        assert "caseA001" in row["artifacts"]
        assert {p.name:p.read_bytes() for p in source.iterdir()} == originals
        assert RunService(tmp_path/"runs").snapshot(run_id)["state"] == "completed"
        for f in row["snapshot"]["files"]:assert f["original_sha256"] == f["execution_sha256"]
    finally:assert service.close()


def test_exit_zero_with_solver_error_is_failed(tmp_path):
    _,request=setup_case(tmp_path,fail=True);service=RunService(tmp_path/"runs")
    try:
        service.start(request);row=service.wait(6)
        assert row["state"] == "failed" and "listing reports an error" in row["error"]
        assert row["stages"][-1]["state"] == "failed"
    finally:assert service.close()


def test_cancel_control_and_single_owner(tmp_path):
    _,request=setup_case(tmp_path,wait=True,child=True);service=RunService(tmp_path/"runs")
    try:
        service.start(request)
        row=until(service,lambda r:(Path(r["workdir"])/"running").exists())
        second=RunService(tmp_path/"runs")
        with pytest.raises(Timeout):second.start(request)
        service.send("ANIM",cycle=100)
        assert (Path(row["workdir"])/"case_0001.ctl").read_text() == "/CYCLE/100\n/ANIM\n"
        service.cancel();row=service.wait(6)
        assert row["state"] == "cancelled",row
        pid=int((Path(row["workdir"])/"child.pid").read_text())
        proc=Path(f"/proc/{pid}/stat")
        if proc.exists():assert proc.read_text().split()[2] == "Z", "owned child still running"
    finally:assert service.close()


def test_timeout_and_interrupted_receipt_never_relaunch(tmp_path):
    from dataclasses import replace
    _,request=setup_case(tmp_path,wait=True);service=RunService(tmp_path/"runs")
    try:
        service.start(replace(request,timeout=.1));row=service.wait(6)
        assert row["state"] == "failed" and "timeout" in row["error"].lower()
    finally:assert service.close()
    receipt=Path(row["workdir"])/"run.json"
    row["state"]="running";row["pid"]=os.getpid();receipt.write_text(json.dumps(row))
    reopened=RunService(tmp_path/"runs")
    assert reopened.snapshot(row["id"])["state"] == "interrupted"
