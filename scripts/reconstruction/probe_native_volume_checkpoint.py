#!/usr/bin/env python3
"""Small exact-state evidence, no large CAD mesh and no reconstructed-size claim.

Run inside the isolated patched Netgen interpreter with this checkout on PYTHONPATH.
Both child processes use the same executable/environment, but share no Mesh object.
"""
from __future__ import annotations
import argparse
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import numpy as np
import pyngcore
from netgen.meshing import Mesh, MeshPoint, Pnt, FaceDescriptor, Element2D, Element3D, MeshingParameters, SetMessageImportance
from caelab_prep.reconstruction.native_volume_checkpoint import (
    VolumeOptimizerRecipe, save_volume_checkpoint, load_volume_checkpoint, runtime_binding,
)


def fixture(*, single_layer=False):
    mesh = Mesh(dim=3)
    skin = ((1, 2, 3), (0, 3, 2), (0, 1, 3), (0, 2, 1))
    base = np.array(((0., 0., 0.), (1., 0., 0.), (.5, 3**.5/2, 0.), (.5, 3**.5/6, (2/3)**.5)))
    ids = []
    for body in (1, 2):
        points = np.vstack((base, base.mean(axis=0) * .06)) + [3.*(body-1), 0., 0.]
        block=[]
        for p in points:
            point=MeshPoint(Pnt(*p),body)
            pid=mesh.Add(point)
            # Upstream Add(MeshPoint) copies XYZ only. Assign the full point
            # through the existing mesh item API before adding connectivity.
            mesh[pid]=point
            block.append(pid)
        ids.extend(block)
        fd = mesh.Add(FaceDescriptor(surfnr=body, domin=body, domout=0, bc=body))
        mesh.SetMaterial(body, f'body-{body}')
        mesh.SetBCName(body-1, f'skin-{body}')
        for a,b,c in skin:
            mesh.Add(Element2D(fd, [block[a],block[b],block[c]]))
            # Netgen's native Tet convention is opposite the NumPy determinant.
            mesh.Add(Element3D(body, [block[4],block[b],block[a],block[c]]))
    mesh.SetGlobalH(.45)
    mesh.SetMinimalH(.005)
    mesh.SetMaxHDomain([.31,.42])
    mesh.CalcLocalH(.3,1)
    if not single_layer:
        mesh.SetLocalH(None,2)  # native CalcLocalH expects the layer slot to exist
        mesh.CalcLocalH(.65,2)
    mesh.RestrictLocalH(Pnt(.05,.03,.02),.008,1)
    if not single_layer:
        mesh.RestrictLocalH(Pnt(3.05,.03,.02),.025,2)
        mesh.SetLocalH(None,3)
        mesh.SetLocalH(mesh.GetLocalH(1),4)
    mesh.AddLockedPoint(ids[4])
    return mesh


def cad_fixture():
    from netgen.occ import Box, Compound, OCCGeometry, Pnt as OCCPnt
    a=Box(OCCPnt(0,0,0),OCCPnt(1,1,1)); a.mat('first'); a.maxh=.32
    b=Box(OCCPnt(3,0,0),OCCPnt(4,1,1)); b.mat('second'); b.maxh=.55
    return OCCGeometry(Compound([a,b])).GenerateMesh(maxh=.65, grading=.3,
                        optsteps3d=0, nthreads=1, facethreads=1)


QUERIES = np.array(((.05,.03,.02),(.2,.2,.2),(.8,.05,.05),(3.05,.03,.02),(3.2,.2,.2),(5.,0.,0.)))


def arrays(mesh):
    result = dict(points=np.array([p.p for p in mesh.Points()]),
                  layers=np.array([p.layer for p in mesh.Points()],int),
                  tets=np.array([[v.nr for v in el.vertices] for el in mesh.Elements3D()],int),
                  bodies=np.array([el.index for el in mesh.Elements3D()],int),
                  triangles=np.array([[v.nr for v in el.vertices] for el in mesh.Elements2D()],int),
                  faces=np.array([el.index for el in mesh.Elements2D()],int),
                  queries=QUERIES,
                  face_descriptors=np.array([(fd.surfnr,fd.domin,fd.domout,fd.bc) for fd in mesh.FaceDescriptors()],int),
                  boundary_names=np.array([fd.bcname for fd in mesh.FaceDescriptors()]),
                  materials=np.array([mesh.GetMaterial(i) for i in range(1,mesh.GetNDomains()+1)]),
                  segments=np.array([[v.nr for v in el.vertices] for el in mesh.Elements1D()],int))
    geometry=mesh.GetGeometry()
    if geometry is not None and hasattr(geometry,'shape'):
        shape=geometry.shape
        result['geometry_inventory']=np.array([len(shape.solids),len(shape.faces),len(shape.edges),len(shape.vertices)])
        result['geometry_solid_mass_center']=np.array([[solid.mass,*solid.center] for solid in shape.solids])
        result['geometry_solid_names']=np.array([solid.name or '' for solid in shape.solids])
        result['geometry_face_mass_center']=np.array([[face.mass,*face.center] for face in shape.faces])
    for layer in (1,2,3,4):
        local = mesh.GetLocalH(layer)
        result[f'local_h_{layer}'] = np.array([local.GetH(Pnt(*p)) for p in QUERIES]) if local else np.empty(0)
        result[f'effective_h_{layer}'] = np.array([mesh.GetH(Pnt(*p),layer) for p in QUERIES])
    return result


def write_json(path,value):
    path.write_text(json.dumps(value,indent=2,sort_keys=True)+'\n')


def compare(a,b):
    return {key: bool(np.array_equal(a[key],b[key])) for key in a}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--restore',action='store_true')
    parser.add_argument('--case',choices=('layers','single','cad'),default='layers')
    args=parser.parse_args()
    out=args.output.absolute(); out.mkdir(parents=True,exist_ok=True)
    pyngcore.SetNumThreads(1); SetMessageImportance(0)
    recipe=VolumeOptimizerRecipe()
    started=time.monotonic()
    if args.restore:
        state=load_volume_checkpoint(out/'pending.ngopt',expected_recipe=recipe)
        np.savez(out/'restored-before.npz',**arrays(state.mesh))
        before_info=state.mesh.VolumeOptimizerStateInfo()
        restored_geometry=state.mesh.GetGeometry()
        state.run_pending()
        np.savez(out/'restored-after.npz',**arrays(state.mesh))
        save_volume_checkpoint(out/'complete.ngopt',state.mesh,recipe,phase=state.phase,
                               call_id=state.call_id,provenance=state.provenance)
        try: load_volume_checkpoint(out/'complete.ngopt').run_pending()
        except ValueError as exc: no_repeat=str(exc)
        else: raise AssertionError('A completed call was repeated')
        write_json(out/'restore.json',dict(native_info=before_info,phase=state.phase,
                   no_repeat=no_repeat,geometry_present=restored_geometry is not None,
                   seconds=time.monotonic()-started))
        return
    mesh=cad_fixture() if args.case=='cad' else fixture(single_layer=args.case=='single')
    before=arrays(mesh)
    np.savez(out/'continuous-before.npz',**before)
    info=mesh.VolumeOptimizerStateInfo()
    assert len(set(before['bodies']))==2
    if args.case=='layers':
        assert info['local_h_slots']==[0,1,None,0]
        assert len(set(before['layers']))==2
        assert not np.array_equal(before['local_h_1'],before['local_h_2'])
    elif args.case=='single':
        assert info['local_h_slots']==[0] and len(set(before['layers']))==2
        assert np.array_equal(before['local_h_1'],before['local_h_2'])
    manifest=save_volume_checkpoint(out/'pending.ngopt',mesh,recipe,
                      provenance={'fixture':args.case+'-v1'})
    assert compare(before,arrays(mesh))==dict.fromkeys(before,True), 'Saving changed the source mesh'
    mesh.OptimizeVolumeMesh(MeshingParameters(**asdict(recipe)))
    after=arrays(mesh)
    np.savez(out/'continuous-after.npz',**after)
    with (out/'child.log').open('w') as log:
        subprocess.run([sys.executable,__file__,'--output',str(out),'--restore','--case',args.case],
                       env=os.environ.copy(),stdout=log,stderr=subprocess.STDOUT,check=True,timeout=60)
    restored_before=dict(np.load(out/'restored-before.npz'))
    restored_after=dict(np.load(out/'restored-after.npz'))
    equal_before=compare(before,restored_before); equal_after=compare(after,restored_after)
    assert all(equal_before.values()) and all(equal_after.values())
    skin=np.unique(before['triangles'])-1
    assert np.array_equal(before['points'][skin],after['points'][skin])
    locks=np.array(info['locked_points'],int)-1
    assert np.array_equal(before['points'][locks],after['points'][locks])
    moved=bool(np.any(before['points']!=after['points']))
    if args.case!='cad':
        assert not np.array_equal(before['points'][9],after['points'][9])
    result=dict(schema=1,case=args.case,seconds=time.monotonic()-started,recipe=asdict(recipe),native_info=info,
                before_exact=equal_before,after_exact=equal_after,fixed_skin_exact=True,
                locked_interior_exact=True,locked_interior_count=len(locks),free_interior_moved=moved,
                original_local_h_preserved=True,runtime=manifest['runtime'],
                checkpoint_sha256=hashlib.sha256((out/'pending.ngopt').read_bytes()).hexdigest())
    write_json(out/'result.json',result)
    print(json.dumps({k:v for k,v in result.items() if k!='runtime'},indent=2))

if __name__=='__main__': main()
