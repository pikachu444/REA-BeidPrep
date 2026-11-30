"""Norms with the normal-path rounding retained and extreme scales guarded."""
import numpy as np


def magnitude(values):
    values=np.asarray(values,dtype=float)
    limit=np.finfo(float);absolute=np.abs(values)
    risky=((absolute>np.sqrt(limit.max/values.shape[-1]))|((absolute>0)&(absolute<np.sqrt(limit.tiny)))).any(axis=-1)
    with np.errstate(over='ignore',invalid='ignore',under='ignore'):
        result=np.linalg.norm(values,axis=-1)
        if np.any(risky):result=np.where(risky,np.hypot.reduce(values,axis=-1),result)
    return result


def normalized_direction(vector):
    vector=np.asarray(vector,dtype=float)
    maximum=float(np.max(np.abs(vector)))
    if not np.isfinite(vector).all() or maximum==0:return None
    # Scaling before the sum of squares avoids both squaring overflow and
    # underflow while preserving the direction of a finite nonzero vector.
    if maximum>np.sqrt(np.finfo(float).max/len(vector)) or maximum<np.sqrt(np.finfo(float).tiny):
        scaled=vector/maximum;result=scaled/np.linalg.norm(scaled)
    else:result=vector/np.linalg.norm(vector)
    return result if np.isfinite(result).all() and np.any(result) else None
