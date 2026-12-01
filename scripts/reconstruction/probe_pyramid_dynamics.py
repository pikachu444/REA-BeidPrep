#!/usr/bin/env python3
"""Free apex oscillation and pure Hex/Tet controls for an experimental solver.

The Pyramid has one free z DOF, exact stiffness C3333*V/h**2, and row-sum
apex mass rho*V/4. Its displacement is solved, not prescribed. Output/input
decks and all native histories are retained; no product writer is involved.
"""
from __future__ import annotations
import argparse
import csv
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

import numpy as np


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--solver", type=Path, required=True)
    ap.add_argument("--converter", type=Path, required=True)
    ap.add_argument("--output", type=Path, required=True)
    args = ap.parse_args()
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "src"))
    spec = importlib.util.spec_from_file_location("pyramid_fixture", root / "tests/test_generated_mixed_solver.py")
    p = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(p)
    I, R = p._integers, p._reals
    rho, young, nu = p._RHO, p._E, p._NU
    cube = ((0.,0.,0.),(1.,0.,0.),(1.,1.,0.),(0.,1.,0.),(0.,0.,1.),(1.,0.,1.),(1.,1.,1.),(0.,1.,1.))
    tet = ((0.,0.,0.),(1.,0.,0.),(.5,.5,1.),(.5,-.5,.5))
    cases = [("pyramid-free-apex", p._PYRAMID, p._APEX_BRICK, "BRICK", 1/3, "free"),
             ("hex-extension", cube, tuple(range(1,9)), "BRICK", 1., "extension"),
             ("tet-shear", tet, tuple(range(1,5)), "TETRA4", 1/8, "shear")]
    args.output.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, OPENCOURANT_PATH=str(args.solver), RAD_CFG_PATH=str(args.solver/"hm_cfg_files"),
               RAD_H3D_PATH=str(args.solver/"extlib/h3d/lib/linux64"),OMP_NUM_THREADS="1",OMP_STACKSIZE="400m")
    env["LD_LIBRARY_PATH"] = os.pathsep.join(str(args.solver/x) for x in ("extlib/hm_reader/linux64","extlib/h3d/lib/linux64"))
    binaries = (args.solver/"exec/starter_linux64_gf_db",args.solver/"exec/engine_linux64_gf_db",args.converter)
    reports=[]
    for name,nodes,connection,topology,volume,mode in cases:
        folder=args.output/name
        folder.mkdir(exist_ok=False)
        free=mode=="free"
        duration=2e-6 if free else 1e-5
        # The free vibration is intentionally almost undamped; its positive
        # explicit coefficients avoid zero/default substitution by the reader.
        qa,qb=(1e-12,1e-12) if free else (1.1,.05)
        lines=["#RADIOSS STARTER\n/BEGIN\nPyramid source patch dynamics control\n",I(2024,0),
               "                  Mg                  mm                   s\n"*2,
               "/MAT/LAW1/1\nElastic steel\n",R(rho),R(young,nu),
               "/PROP/SOLID/1\nFull integration control\n",I(17,4,0,0,0,0,1000,1).rstrip("\n")+R(0),
               R(qa,qb,.1,0,0),R(0,0,0,0,0),"/NODE\n"]
        lines += [f"{nid:10d}"+R(*x) for nid,x in enumerate(nodes,1)]
        lines += ["/PART/1\nPatch\n",I(1,1,0),f"/{topology}/1\n",I(1,*connection)]
        if not free:
            lines += ["/FUNCT/1\nAffine displacement\n",R(0,0),R(duration,10*duration)]
        for nid,x in enumerate(nodes,1):
            coeff=x[0 if mode=="extension" else 1]
            fixed=("110" if nid==5 else "111") if free else ("011" if coeff else "111")
            lines += [f"/GRNOD/NODE/{nid}\nNode {nid}\n",I(nid),
                      f"/BCS/{nid}\nGuide {nid}\n",f"{fixed:>6} 111"+I(0,nid)]
            if not free and coeff:
                lines += [f"/IMPDISP/{nid}\nAffine {nid}\n",I(1,"X",0,0,nid,0,0),R(1,coeff,0,1)]
        if free:
            lines += ["/INIVEL/TRA/1\nApex velocity\n",R(0,0,1).rstrip("\n")+I(5,0),
                      "/TH/NODE/4\nTip displacement\n",I("DZ"),I(5,0),
                      "/TH/NODE/5\nTip velocity\n",I("VZ"),I(5,0)]
        lines += ["/TH/BRIC/1\nSolids\n",I("SX","SY","SZ","SXY","IE","DENS","VOL"),I(1)]
        if topology=="BRICK":
            comp="SZ" if free else "SX"
            lines += ["/TH/BRIC/2\nIntegration points\n",I(*(f"{comp}{i}{j}{k}" for i in (1,2) for j in (1,2) for k in (1,2))),I(1)]
        lines += ["/END\n"]
        (folder/"patch_0000.rad").write_text("".join(lines))
        engine=f"#RADIOSS ENGINE\n/RUN/patch/1\n{duration}\n/TFILE/4\n{1e-9 if free else 1e-6}\n"
        if free: engine += "/DT\n0.2 0.0\n"
        (folder/"patch_0001.rad").write_text(engine)
        for binary,argv,label in zip(binaries,(["-i","patch_0000.rad","-np","1"],["-i","patch_0001.rad"],["patchT01"]),("starter","engine","converter")):
            run=subprocess.run([str(binary),*argv],cwd=folder,env=dict(env,PWD=str(folder)),capture_output=True,text=True,timeout=30)
            (folder/f"{label}.log").write_text(run.stdout+run.stderr)
            assert run.returncode==0,run.stdout+run.stderr
            if label in ("starter","engine"): assert "NORMAL TERMINATION" in run.stdout
            if label=="starter": assert "0 ERROR(S)" in run.stdout and "0 WARNING(S)" in run.stdout
        with (folder/"patchT01.csv").open() as stream:
            rows=[{k:float(v) for k,v in row.items() if k and v} for row in csv.DictReader(stream)]
        mass,*center=p._starter_mass_center((folder/"patch_0000.out").read_text())
        report={"name":name,"native_mass":mass,"expected_mass":rho*volume,"native_center":center,"rows":len(rows)}
        assert np.isclose(mass,rho*volume,rtol=1e-10)
        failures=[]
        if free:
            m=rho*volume/4
            stiffness=young*(1-nu)/((1+nu)*(1-2*nu))*volume
            omega=np.sqrt(stiffness/m)
            times=np.array([r["time"] for r in rows])
            displacement=np.array([p._variables(r,"Tip displacement",5)[0] for r in rows])
            energy=np.array([r["INTERNAL ENERGY"]+r["KINETIC ENERGY"] for r in rows])
            crossing=np.where(displacement[:-1]*displacement[1:]<0)[0]
            zero=times[crossing]-displacement[crossing]*(times[crossing+1]-times[crossing])/(displacement[crossing+1]-displacement[crossing])
            observed_period=2*np.diff(zero).mean()
            expected_period=2*np.pi/omega
            report.update(expected_period=expected_period,native_period=observed_period,
                period_ratio=observed_period/expected_period,expected_amplitude=1/omega,
                native_max_amplitude=float(abs(displacement).max()),
                amplitude_ratio=float(abs(displacement).max()*omega),
                expected_initial_energy=.5*m,native_initial_energy=float(energy[0]),
                max_relative_total_energy_drift=float(abs(energy/(.5*m)-1).max()))
            if abs(report["period_ratio"]-1)>2e-3: failures.append("free natural period")
            if abs(report["amplitude_ratio"]-1)>2e-3: failures.append("free amplitude")
            if not np.isclose(energy[0],.5*m,rtol=1e-6): failures.append("initial kinetic energy")
            if report["max_relative_total_energy_drift"]>2e-2: failures.append("free total energy")
            np.savez(folder/"oscillation-oracle.npz",time=times,displacement=displacement,
                     expected_displacement=np.sin(omega*times)/omega,total_energy=energy,zero_crossings=zero)
        else:
            modulus=young*(1-nu)/((1+nu)*(1-2*nu)) if mode=="extension" else young/(2*(1+nu))
            stress_errors=[]; volume_errors=[]; energy_errors=[]; density_errors=[]
            for row in rows:
                values=p._variables(row,"Solids",1)
                assert len(values)==7
                strain=10*row["time"]
                actual_volume=volume*((1+strain) if mode=="extension" else 1)
                volume_errors.append(abs(values[6]/actual_volume-1))
                density_errors.append(abs(values[5]/(rho*volume/actual_volume)-1))
                if row["time"]<3e-6: continue
                stress_errors.append(abs(values[0 if mode=="extension" else 3]/(modulus*strain)-1))
                energy_errors.append(abs(row["INTERNAL ENERGY"]/(.5*modulus*strain**2*volume)-1))
            report.update(max_stress_relative_error=max(stress_errors),max_volume_relative_error=max(volume_errors),
                          max_energy_relative_error=max(energy_errors),max_density_relative_error=max(density_errors))
            if max(stress_errors+volume_errors+energy_errors+density_errors)>2e-4: failures.append("non-Pyramid affine control")
        report["failures"]=failures
        (folder/"physical-oracle.json").write_text(json.dumps(report,indent=2)+"\n")
        reports.append(report)
        (args.output/"dynamics-controls.json").write_text(json.dumps({"scope":"Experimental native solver; product gate unchanged","cases":reports},indent=2)+"\n")
        print(json.dumps(report),flush=True)
    assert not any(r["failures"] for r in reports), "Native dynamic/control physics failed; raw output retained"


if __name__=="__main__":
    main()
