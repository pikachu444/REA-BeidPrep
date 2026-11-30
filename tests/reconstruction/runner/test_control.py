from pathlib import Path
import os
import time
import pytest
from caelab_prep.reconstruction.runner.control import parse_engine_control
from caelab_prep.reconstruction.runner import RunRequest,RunService


def test_observed_native_engine_info_response():
    text=""" RUN CONTROL FILE
 CURRENT STATE:
 CYCLE      =       180
 TIME       = 0.1422022E-01
 TIME STEP  = 0.7900338E-04SOLID       1
 ENERGY ERROR      =  0.2%
 INTERNAL ENERGY   = 0.9920137E-06
 KINETIC ENERGY    = 0.9612969E-06
 ROT. KIN. ENERGY  =  0.000000
 EXTERNAL WORK     =  0.000000
 MASS.ERR (M-M0)/M0=  0.000000
 CURRENT ELAPSED TIME    =          0.01 s
 REMAINING TIME ESTIMATE =        953.16 s
"""
    state=parse_engine_control(text)
    assert state["cycle"]==180 and state["time"]==pytest.approx(.01422022)
    assert state["time_step"]==pytest.approx(.00007900338)
    assert (state["time_step_limiter"],state["time_step_entity"])==("SOLID",1)
    assert state["internal_energy"]==pytest.approx(.9920137e-6)
    assert state["energy_error_percent"]==.2 and state["relative_mass_error"]==0
    assert state["remaining_seconds"]==953.16
    assert parse_engine_control("/CYCLE/100\n/ANIM\n") is None


@pytest.mark.parametrize("command",["STOP","KILL"])
def test_actual_engine_info_stop_restart_and_kill_without_restart(tmp_path,command):
    solver=os.environ.get("BEIDPREP_SOLVER_ROOT");public=os.environ.get("BEIDPREP_PUBLIC_RESULTS")
    if not solver or not public:pytest.skip("Actual solver runtime and public input corpus not configured")
    solver,public=Path(solver),Path(public);source=tmp_path/"source";source.mkdir()
    (source/"column_0000.rad").write_bytes((public/"column_0000.rad").read_bytes())
    (source/"column_0001.rad").write_text((public/"column_0001.rad").read_text().replace("0.004","1000.0").replace("/TFILE/4\n0.0005","/TFILE/4\n1.0").replace("0.0 0.002","0.0 1.0"))
    (source/"column_0002.rad").write_text((source/"column_0001.rad").read_text().replace("/RUN/column/1","/RUN/column/2").replace("1000.0","2000.0"))
    service=RunService(tmp_path/"runs")
    try:
        service.start(RunRequest(str(source/"column_0000.rad"),str(solver/"exec/starter_linux64_gf"),str(solver/"exec/engine_linux64_gf"),solver_root=str(solver),timeout=20,
            engine_inputs=(str(source/"column_0001.rad"),str(source/"column_0002.rad"))))
        deadline=time.monotonic()+10
        while time.monotonic()<deadline:
            row=service.snapshot()
            if row.get("control_state"):break
            if row["state"] in {"failed","completed"}:raise AssertionError(row)
            time.sleep(.01)
        assert row.get("control_state"),row
        assert row["control_state"]["time_step"]>0
        service.send(command);row=service.wait(10)
        assert row["state"]=="user_stopped",row
        assert [s["run_number"] for s in row["stages"]]==[0,1],"User stop must not launch the next Engine"
        assert ("column_0001_0001.rst" in row["artifacts"])==(command=="STOP")
        assert row["last_control"]["command"]==command
        # The native Engine reports "RUN STOP" for both STOP and KILL;
        # restart creation is what distinguishes these two native effects.
        assert any("RUN STOP" in line for line in row["control_state"]["reported_actions"])
    finally:assert service.close()
