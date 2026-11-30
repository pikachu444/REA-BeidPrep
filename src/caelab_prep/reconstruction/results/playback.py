"""Synthetic pose interpolation; synthetic frames never become physical time."""
import math
import numpy as np
from .contracts import ResultError


def fraction(mode,index,steps):
    if mode not in {"static","modal"}:raise ResultError("PLAYBACK", "static or modal interpolation required")
    if type(steps) is not int or not 2<=steps<=100 or type(index) is not int:raise ResultError("PLAYBACK", "use 2–100 synthetic frames and an integer index")
    index=max(0,min(index,steps-1))
    return math.sin(2*math.pi*index/steps) if mode=="modal" else index/(steps-1)


def deformation_auto_scale(points,vectors):
    """99th-percentile displacement is 5% of the bounding-box diagonal."""
    points=np.asarray(points,dtype=float);vectors=np.asarray(vectors,dtype=float)
    if points.ndim!=2 or points.shape[1]!=3 or not len(points) or not np.isfinite(points).all():raise ResultError("GEOMETRY", "finite nonempty Nx3 coordinates required")
    if vectors.ndim!=2 or vectors.shape[1]!=3:raise ResultError("DISPLACEMENT", "Nx3 displacement required")
    diagonal=float(np.linalg.norm(np.ptp(points,axis=0))) or 1.
    magnitudes=np.linalg.norm(vectors,axis=1);magnitudes=magnitudes[np.isfinite(magnitudes)]
    if not len(magnitudes):return 1.
    typical=float(np.percentile(magnitudes,99))
    if typical<=0:typical=float(magnitudes.max())
    if typical<=0:return 1.
    scale=.05*diagonal/typical
    return scale if np.isfinite(scale) and scale>0 else 1.
