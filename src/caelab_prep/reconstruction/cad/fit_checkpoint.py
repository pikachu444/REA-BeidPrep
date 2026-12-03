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


def point_fingerprint(solid,source_face,opposite_face,point_tolerance,bounds,*,input_sha256=None,support_groups=None,
                      group_point_method='newton',group_distance_method='native',solid_classification_method='native'):
    """Exclude fit/probe choices: they do not change the solved median points."""
    import OCC
    from . import freeform
    from .midsurface import _faces
    if group_distance_method!='native':
        from .boundary_distance import DISTANCE_METHOD
        if group_distance_method!=DISTANCE_METHOD or support_groups is None or group_point_method!='normal_first_exit':
            raise ValueError('The explicit boundary distance metric requires original groups and normal-first-exit points')
    if solid_classification_method!='native':
        from .support_classification import CLASSIFICATION_METHOD
        from .boundary_distance import DISTANCE_METHOD
        if (solid_classification_method!=CLASSIFICATION_METHOD or group_distance_method!=DISTANCE_METHOD
                or support_groups is None or group_point_method!='normal_first_exit'):
            raise ValueError('The selected solid recheck requires explicit boundary-distance normal points')
    functions=(freeform._middle,freeform._SupportProjector,freeform._support_bounds,freeform._expanded,freeform._xyz)
    algorithm='\n'.join(inspect.getsource(function) for function in functions)
    faces=_faces(solid)
    result=dict(schema=1,solid_brep_sha256=_brep_digest(solid),input_file_sha256=input_sha256,
        pair_indices=[next((i for i,face in enumerate(faces) if face.IsSame(target)),None)
                      for target in (source_face,opposite_face)],
        pair_brep_sha256=[_brep_digest(face) for face in (source_face,opposite_face)],
        point_algorithm_sha256=hashlib.sha256(algorithm.encode()).hexdigest(),
        python=platform.python_version(),pythonocc=OCC.VERSION,numpy=np.__version__,
        point_tolerance=float(point_tolerance),parameter_bounds=[list(map(float,b)) for b in bounds])
    if support_groups is not None:
        from .face_groups import FaceGroupProjector
        indices=[[next((i for i,face in enumerate(faces) if face.IsSame(target)),None) for target in group]
                 for group in support_groups]
        if any(index is None for group in indices for index in group):
            raise ValueError('Checkpoint support groups must consist of original solid faces')
        result.update(schema=2,support_group_indices=indices,distance_domain='trimmed_original_face_groups',
            group_distance_algorithm_sha256=hashlib.sha256(inspect.getsource(FaceGroupProjector).encode()).hexdigest())
        if group_point_method=='normal_first_exit':
            from .normal_medial import NormalMedialSolver,first_distance_root
            from .trimmed_grid import OriginalTrimGrid,_CurveChain
            from .rays import RobustShapeIntersector
            from .midsurface import _normal
            from .face_groups import validate_support_groups
            functions=(NormalMedialSolver,first_distance_root,OriginalTrimGrid,_CurveChain,
                       RobustShapeIntersector,_normal,validate_support_groups)
            algorithm='\n'.join(inspect.getsource(function) for function in functions)
            result.update(schema=3,group_point_method=group_point_method,source_parameterization='original_trim_coons',
                          point_algorithm_sha256=hashlib.sha256(algorithm.encode()).hexdigest())
            if group_distance_method!='native':
                from .boundary_distance import FaceBoundaryProjector,BoundaryNormalMedialSolver
                distance_algorithm=inspect.getsource(FaceGroupProjector)+'\n'+inspect.getsource(FaceBoundaryProjector)
                result.update(schema=4,group_distance_method=group_distance_method,
                    group_distance_algorithm_sha256=hashlib.sha256(distance_algorithm.encode()).hexdigest(),
                    point_algorithm_sha256=hashlib.sha256((algorithm+'\n'+inspect.getsource(BoundaryNormalMedialSolver)).encode()).hexdigest())
                if solid_classification_method!='native':
                    from .support_classification import SupportRayClassifier
                    from .support_normal import SupportRayNormalMedialSolver
                    classification_algorithm=inspect.getsource(SupportRayClassifier)
                    result.update(schema=5,solid_classification_method=solid_classification_method,
                        solid_classification_algorithm_sha256=hashlib.sha256(classification_algorithm.encode()).hexdigest(),
                        point_algorithm_sha256=hashlib.sha256((algorithm+'\n'+inspect.getsource(BoundaryNormalMedialSolver)
                            +'\n'+inspect.getsource(SupportRayNormalMedialSolver)+'\n'+classification_algorithm).encode()).hexdigest())
        elif group_point_method!='newton':raise ValueError('Unknown medial group point method')
    return result


_BRACKETED_ROOT_UPGRADES = {
    3: ("9846342ae389a9c335bc04dd35b185213452debd5ca5f3472e478314462a0c47",
        "580106bfdc025cc98bf01da9823cc7c2455d309ed02eaeb7c98dabe2c7a52e17"),
    4: ("f417d0370492a91eaaa100473ea89aaf905a661596c1a661a6d4855df7631133",
        "60119baf9f77cd042028b60b0e3a32dd9255f63c943dd23cedae42885b83cbfa"),
    5: ("3cfb93b03eccf0095894202d8289884a13395b2654b5e045eaae453d0e69c5c8",
        "8a474a03e3f983bcb5c823963cb944a729f3e43d858177bb7019ad2cedb2b7d1"),
}


def point_fingerprints_match(saved, current):
    """The bracketed solver returns every previously accepted normal root unchanged.

    Its new branch starts only where the older solver raised on overshoot. Allow
    that specific forward upgrade for solved points, with identical CAD, groups,
    distance metric, tolerances and runtime. Mesh audit caches have their own keys.
    """
    if saved == current:
        return True
    if not isinstance(saved, dict) or not isinstance(current, dict):
        return False
    schema = current.get("schema")
    if type(schema) is not int or current.get("group_point_method") != "normal_first_exit":
        return False
    hashes = (saved.get("point_algorithm_sha256"), current.get("point_algorithm_sha256"))
    return (_BRACKETED_ROOT_UPGRADES.get(schema) == hashes
            and dict(saved, point_algorithm_sha256=hashes[1]) == current)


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
            if not point_fingerprints_match(record.get('fingerprint'), self.fingerprint):
                self.state='fingerprint_mismatch';return None
            name=record['payload']
            if Path(name).name!=name:raise ValueError('Checkpoint payload must be a local file')
            payload=self.directory/name
            if _digest(payload)!=record['payload_sha256']:raise ValueError('Checkpoint payload checksum mismatch')
            if record.get('point_layout','dense-v1') not in {'dense-v1','sparse-v1'}:
                raise ValueError('Unknown checkpoint point layout')
            with np.load(payload,allow_pickle=False) as saved:
                u,v=saved['u_values'].copy(),saved['v_values'].copy()
                xyz,thickness,inside=saved['points'].copy(),saved['thickness'].copy(),saved['inside'].copy()
                coordinates=saved['solved_uv'].copy() if record.get('point_layout')=='sparse-v1' else None
            for values in (u,v):
                if (values.ndim!=1 or len(values)<5 or not np.isfinite(values).all() or values[0]!=0.
                        or values[-1]!=1. or np.any(np.diff(values)<=0)):
                    raise ValueError('Invalid checkpoint parameter grid')
            if coordinates is None:
                if xyz.shape!=(len(u),len(v),3) or thickness.shape!=xyz.shape[:2] or inside.shape!=thickness.shape:
                    raise ValueError('Checkpoint array dimensions do not agree')
            else:
                if (coordinates.ndim!=2 or coordinates.shape[1]!=2 or xyz.shape!=(len(coordinates),3)
                        or thickness.shape!=(len(coordinates),) or inside.shape!=thickness.shape):
                    raise ValueError('Partial checkpoint array dimensions do not agree')
                keys=[tuple(map(float,point)) for point in coordinates]
                allowed_u,allowed_v=set(u),set(v)
                if len(set(keys))!=len(keys) or any(a not in allowed_u or b not in allowed_v for a,b in keys):
                    raise ValueError('Partial checkpoint contains duplicate or off-grid coordinates')
            if not np.isfinite(xyz).all() or not np.isfinite(thickness).all() or np.any(thickness<=0) or inside.dtype!=np.bool_:
                raise ValueError('Invalid solved-point checkpoint values')
            self.state='matched'
            if coordinates is not None:
                return u,v,{key:(xyz[i],float(thickness[i]),bool(inside[i])) for i,key in enumerate(keys)}
            return u,v,{(float(a),float(b)):(xyz[i,j],float(thickness[i,j]),bool(inside[i,j]))
                        for i,a in enumerate(u) for j,b in enumerate(v)}
        except (OSError,ValueError,KeyError,TypeError,EOFError,zipfile.BadZipFile) as exc:
            self.state='invalid: '+str(exc)
            return None

    def save(self,u_values,v_values,cache):
        self.directory.mkdir(parents=True,exist_ok=True)
        complete=len(cache)==len(u_values)*len(v_values)
        if complete:
            points=np.array([[cache[float(u),float(v)][0] for v in v_values] for u in u_values])
            thickness=np.array([[cache[float(u),float(v)][1] for v in v_values] for u in u_values])
            inside=np.array([[cache[float(u),float(v)][2] for v in v_values] for u in u_values],dtype=bool)
            extra={}
        else:
            keys=sorted(cache)
            extra={'solved_uv':np.asarray(keys,dtype=float).reshape((-1,2))}
            points=np.asarray([cache[key][0] for key in keys],dtype=float).reshape((-1,3))
            thickness=np.asarray([cache[key][1] for key in keys],dtype=float)
            inside=np.asarray([cache[key][2] for key in keys],dtype=bool)
        temporary=None
        try:
            with tempfile.NamedTemporaryFile(mode='wb',dir=self.directory,prefix='points-',suffix='.pending.npz',delete=False) as stream:
                temporary=Path(stream.name)
                np.savez_compressed(stream,u_values=u_values,v_values=v_values,points=points,thickness=thickness,inside=inside,**extra)
                stream.flush();os.fsync(stream.fileno())
            digest=_digest(temporary);name=f'points-{digest}.npz';temporary.replace(self.directory/name)
        finally:
            if temporary is not None:temporary.unlink(missing_ok=True)
        record=dict(fingerprint=self.fingerprint,payload=name,payload_sha256=digest,
                    uv_shape=[len(u_values),len(v_values)],solved_point_count=len(cache),
                    point_layout='dense-v1' if complete else 'sparse-v1')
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
