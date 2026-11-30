"""Exact-sign rejection of definitely separate triangle pairs.

False means unresolved, never an intersection verdict. The caller retains its
full exact intersection predicate for every unresolved pair.
"""
import ctypes as C
import numpy as np
from ._loader import load_native


class SeparationFilter:
    def __init__(self, points, triangles):
        self.points=np.ascontiguousarray(points,dtype=np.float64)
        raw=np.asarray(triangles)
        if (self.points.ndim!=2 or self.points.shape[1]!=3 or not np.isfinite(self.points).all()
                or raw.ndim!=2 or raw.shape[1]!=3 or raw.dtype.kind not in 'iu'
                or np.any(raw<0) or np.any(raw>=len(self.points))):
            raise ValueError('Expected finite XYZ and valid triangle indices.')
        self.triangles=np.ascontiguousarray(raw,dtype=np.int64)
        self.call=load_native().caelab_surface_separate_batch
        self.call.argtypes=[C.POINTER(C.c_double),C.c_int64,C.POINTER(C.c_int64),C.c_int64,
                            C.POINTER(C.c_int64),C.c_int64,C.POINTER(C.c_uint8)]
        self.call.restype=C.c_int

    def __call__(self,pairs):
        raw=np.asarray(pairs)
        if raw.ndim!=2 or raw.shape[1]!=2 or raw.dtype.kind not in 'iu' or np.any(raw<0) or np.any(raw>=len(self.triangles)):
            raise ValueError('Expected valid triangle-pair indices.')
        pairs=np.ascontiguousarray(raw,dtype=np.int64);out=np.zeros(len(pairs),np.uint8)
        status=self.call(self.points.ctypes.data_as(C.POINTER(C.c_double)),len(self.points),
            self.triangles.ctypes.data_as(C.POINTER(C.c_int64)),len(self.triangles),
            pairs.ctypes.data_as(C.POINTER(C.c_int64)),len(pairs),out.ctypes.data_as(C.POINTER(C.c_uint8)))
        if status:raise RuntimeError('Native exact separation filter rejected its input.')
        return out.astype(bool)
