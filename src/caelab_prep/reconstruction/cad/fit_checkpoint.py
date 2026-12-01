"""Content-checked restart data for solved medial points, not accepted geometry."""
from __future__ import annotations

import hashlib
import inspect
import json
import os
from pathlib import Path
import platform
import tempfile
import zipfile

import numpy as np


def _digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _brep_digest(shape):
    from .io import write_brep
    with tempfile.TemporaryDirectory(prefix='medial-signature-') as temporary:
        path=Path(temporary)/'shape.brep';write_brep(shape,path)
        return _digest(path)


def point_fingerprint(solid,source_face,opposite_face,point_tolerance,bounds,*,input_sha256=None):
    """Exclude fit/probe choices: they do not change the solved median points."""
    import OCC
    from . import freeform
    from .midsurface import _faces
    functions=(freeform._middle,freeform._SupportProjector,freeform._support_bounds,freeform._expanded,freeform._xyz)
    algorithm='\n'.join(inspect.getsource(function) for function in functions)
    faces=_faces(solid)
    return dict(schema=1,solid_brep_sha256=_brep_digest(solid),input_file_sha256=input_sha256,
        pair_indices=[next((i for i,face in enumerate(faces) if face.IsSame(target)),None)
                      for target in (source_face,opposite_face)],
        pair_brep_sha256=[_brep_digest(face) for face in (source_face,opposite_face)],
        point_algorithm_sha256=hashlib.sha256(algorithm.encode()).hexdigest(),
        python=platform.python_version(),pythonocc=OCC.VERSION,numpy=np.__version__,
        point_tolerance=float(point_tolerance),parameter_bounds=[list(map(float,b)) for b in bounds])


class MedialPointCheckpoint:
    def __init__(self,directory,fingerprint):
        self.directory=Path(directory);self.fingerprint=fingerprint
        self.state='missing'

    def load(self):
        manifest=self.directory/'checkpoint.json'
        if not manifest.is_file():return None
        try:
            record=json.loads(manifest.read_text())
            if not isinstance(record,dict):raise ValueError('Checkpoint manifest must be an object')
            if record.get('fingerprint')!=self.fingerprint:
                self.state='fingerprint_mismatch';return None
            name=record['payload']
            if Path(name).name!=name:raise ValueError('Checkpoint payload must be a local file')
            payload=self.directory/name
            if _digest(payload)!=record['payload_sha256']:raise ValueError('Checkpoint payload checksum mismatch')
            with np.load(payload,allow_pickle=False) as saved:
                u,v=saved['u_values'].copy(),saved['v_values'].copy()
                xyz,thickness,inside=saved['points'].copy(),saved['thickness'].copy(),saved['inside'].copy()
            for values in (u,v):
                if (values.ndim!=1 or len(values)<5 or not np.isfinite(values).all() or values[0]!=0.
                        or values[-1]!=1. or np.any(np.diff(values)<=0)):
                    raise ValueError('Invalid checkpoint parameter grid')
            if xyz.shape!=(len(u),len(v),3) or thickness.shape!=xyz.shape[:2] or inside.shape!=thickness.shape:
                raise ValueError('Checkpoint array dimensions do not agree')
            if not np.isfinite(xyz).all() or not np.isfinite(thickness).all() or np.any(thickness<=0) or inside.dtype!=np.bool_:
                raise ValueError('Invalid solved-point checkpoint values')
            self.state='matched'
            return u,v,{(float(a),float(b)):(xyz[i,j],float(thickness[i,j]),bool(inside[i,j]))
                        for i,a in enumerate(u) for j,b in enumerate(v)}
        except (OSError,ValueError,KeyError,TypeError,EOFError,zipfile.BadZipFile) as exc:
            self.state='invalid: '+str(exc)
            return None

    def save(self,u_values,v_values,cache):
        self.directory.mkdir(parents=True,exist_ok=True)
        points=np.array([[cache[float(u),float(v)][0] for v in v_values] for u in u_values])
        thickness=np.array([[cache[float(u),float(v)][1] for v in v_values] for u in u_values])
        inside=np.array([[cache[float(u),float(v)][2] for v in v_values] for u in u_values],dtype=bool)
        temporary=None
        try:
            with tempfile.NamedTemporaryFile(mode='wb',dir=self.directory,prefix='points-',suffix='.pending.npz',delete=False) as stream:
                temporary=Path(stream.name)
                np.savez_compressed(stream,u_values=u_values,v_values=v_values,points=points,thickness=thickness,inside=inside)
                stream.flush();os.fsync(stream.fileno())
            digest=_digest(temporary);name=f'points-{digest}.npz';temporary.replace(self.directory/name)
        finally:
            if temporary is not None:temporary.unlink(missing_ok=True)
        record=dict(fingerprint=self.fingerprint,payload=name,payload_sha256=digest,
                    uv_shape=[len(u_values),len(v_values)],solved_point_count=len(u_values)*len(v_values))
        pending=None
        try:
            with tempfile.NamedTemporaryFile(mode='w',dir=self.directory,prefix='checkpoint-',suffix='.pending.json',delete=False) as stream:
                pending=Path(stream.name)
                json.dump(record,stream,sort_keys=True,indent=2);stream.write('\n');stream.flush();os.fsync(stream.fileno())
            pending.replace(self.directory/'checkpoint.json')
        finally:
            if pending is not None:pending.unlink(missing_ok=True)
        # Each writer owns its temporary files and publishes its complete
        # fingerprint/payload association atomically. Published payloads are
        # immutable: another writer or reader may still reference one. The
        # last complete writer wins; a different fingerprint never matches.
