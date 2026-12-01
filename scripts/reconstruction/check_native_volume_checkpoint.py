#!/usr/bin/env python3
"""Exercise native refusal boundaries from completed small checkpoint probes.

No meshing or volume optimization is repeated. A restored 142-Tet CAD mesh is
curved/refined only to verify explicit unsupported-state refusal.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import pickle
import shutil
import zipfile

import pyngcore
from netgen.meshing import Mesh, MeshPoint, Element3D, Pnt, SetMessageImportance
from caelab_prep.reconstruction.native_volume_checkpoint import load_volume_checkpoint, save_volume_checkpoint


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--layers',required=True,type=Path)
    p.add_argument('--cad',required=True,type=Path)
    p.add_argument('--output',required=True,type=Path)
    a=p.parse_args(); a.output.mkdir(exist_ok=False,parents=True)
    pyngcore.SetNumThreads(1); SetMessageImportance(0)
    result={}
    def reject(name,call):
        try: call()
        except Exception as exc: result[name]={'refused':True,'type':type(exc).__name__,'error':str(exc)}
        else: raise AssertionError(name+' was incorrectly accepted')
    with zipfile.ZipFile(a.layers/'pending.ngopt') as archive:
        payload=archive.read('state.bin')
    reject('native_truncated',lambda:Mesh.ImportVolumeOptimizerState(payload[:-1]))
    reject('native_checksum',lambda:Mesh.ImportVolumeOptimizerState(payload[:-1]+bytes([payload[-1]^1])))
    reject('native_version',lambda:Mesh.ImportVolumeOptimizerState(b'X'+payload[1:]))
    state=load_volume_checkpoint(a.layers/'pending.ngopt')
    mesh=state.mesh
    assert mesh.GetLocalH(1) is mesh.GetLocalH(4) and mesh.GetLocalH(3) is None
    query=Pnt(.05,.03,.02)
    old=mesh.GetLocalH(2).GetH(query)
    mesh.RestrictLocalH(query,.006,1)
    assert mesh.GetLocalH(1).GetH(query)==mesh.GetLocalH(4).GetH(query)==.006
    assert mesh.GetLocalH(2).GetH(query)==old
    result['alias_mutation_preserved']={'same_object':True,'independent_layer_unchanged':True}
    reject('changed_native_size_state',state.run_pending)
    mesh=load_volume_checkpoint(a.layers/'pending.ngopt').mesh
    pyngcore.SetNumThreads(2)
    with pyngcore.TaskManager():
        reject('active_parallel_task_manager',mesh.ExportVolumeOptimizerState)
    pyngcore.SetNumThreads(1)
    prism=Mesh(dim=3)
    ids=[prism.Add(MeshPoint(Pnt(*p))) for p in [(0,0,0),(1,0,0),(0,1,0),(0,0,1),(1,0,1),(0,1,1)]]
    prism.Add(Element3D(1,ids))
    reject('non_tet_volume',prism.ExportVolumeOptimizerState)
    cad=load_volume_checkpoint(a.cad/'pending.ngopt').mesh
    cad.Curve(2)
    reject('high_order_cad',cad.ExportVolumeOptimizerState)
    cad=load_volume_checkpoint(a.cad/'pending.ngopt').mesh
    cad.Refine()
    reject('refinement_ancestry',cad.ExportVolumeOptimizerState)
    source=load_volume_checkpoint(a.layers/'pending.ngopt').mesh
    source.Save(str(a.output/'legacy.vol'))
    legacy=Mesh(); legacy.Load(str(a.output/'legacy.vol'))
    assert legacy.GetLocalH(1) is None
    result['vol_is_not_original_state']={'original_local_h_present':True,'loaded_local_h_present':False}
    try:
        pickle.loads(pickle.dumps(source))
    except Exception as exc:
        result['legacy_pickle']={'restored':False,'error':str(exc)}
    else:
        result['legacy_pickle']={'restored':True}
    target=a.output/'atomic.ngopt'; shutil.copyfile(a.layers/'pending.ngopt',target)
    before=hashlib.sha256(target.read_bytes()).hexdigest()
    calls=0
    def cancelled():
        nonlocal calls
        calls+=1
        return calls==3
    reject('cancel_before_publish',lambda:save_volume_checkpoint(target,source,cancelled=cancelled))
    assert hashlib.sha256(target.read_bytes()).hexdigest()==before
    result['cancel_before_publish'].update(previous_bytes_unchanged=True,temporary_files=list(a.output.glob('.*.tmp')))
    path=a.output/'result.json'; path.write_text(json.dumps(result,indent=2)+'\n')
    print(path.read_text())

if __name__=='__main__': main()
