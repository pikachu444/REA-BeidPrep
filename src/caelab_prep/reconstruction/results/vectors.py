"""Vector glyph values remain physical; glyph length is a display quantity."""
from dataclasses import dataclass
import numpy as np
from .contracts import ResultError, frozen_array
from .numeric import magnitude


def vector_auto_scale(points,vectors,visible=None):
    points=np.asarray(points,float);vectors=np.asarray(vectors,float)
    if points.ndim!=2 or points.shape[1]!=3 or not len(points) or not np.isfinite(points).all():raise ResultError("GEOMETRY","finite Nx3 coordinates required")
    if vectors.ndim!=2 or vectors.shape[1]!=3:raise ResultError("VECTOR","Nx3 vector values required")
    lengths=magnitude(vectors);valid=np.isfinite(lengths)
    if np.any(np.isfinite(vectors).all(axis=1)&~valid):raise ResultError("PRECISION","vector magnitude exceeds the representable numeric range")
    if visible is not None:
        visible=np.asarray(visible)
        if visible.shape!=valid.shape or visible.dtype.kind!='b':raise ResultError("SHAPE","one visibility flag per vector required")
        valid&=visible
    nonzero=lengths[valid&(lengths>0)]
    if len(nonzero):reference=float(np.percentile(nonzero,99))
    else:
        finite=lengths[np.isfinite(lengths)];reference=float(finite.max()) if len(finite) and finite.max()>0 else 1.
    diagonal=float(magnitude(np.ptp(points,axis=0))) or 1.
    scale=.03*diagonal/reference
    return (scale if np.isfinite(scale) and scale>0 else 1.),reference


@dataclass(frozen=True)
class VectorLayer:
    rows:np.ndarray
    directions:np.ndarray
    magnitudes:np.ndarray
    color:tuple[float,float,float]|None
    label:str


def vector_layers(frame,field,visible,*,axes=(True,True,True),resultant=True,uniform=False,scale=1.):
    if field.association!='node' or field.values.shape!=(len(frame.points),3):raise ResultError("VECTOR","a nodal three-component vector is required")
    if field.basis!='global' or field.value_form not in {'real','imaginary'}:raise ResultError("VECTOR","global real/imaginary components are required; component phase or magnitude is not a direction")
    if len(axes)!=3 or any(type(v) is not bool for v in axes) or not np.isfinite(scale) or scale<0:raise ResultError("VECTOR","three axis flags and a finite nonnegative scale are required")
    visible=np.asarray(visible)
    if visible.shape!=(len(frame.points),) or visible.dtype.kind!='b':raise ResultError("SHAPE","one nodal visibility flag required")
    original=np.array(field.values,dtype=float);original[~field.coverage]=np.nan
    factor,reference=vector_auto_scale(frame.points,original,visible)
    full=original.copy();full[:,~np.asarray(axes)]=0
    sequences=[(full,None,'resultant')] if resultant else [(np.column_stack([original[:,j] if j==axis else np.zeros(len(original)) for j in range(3)]),color,label) for axis,(color,label) in enumerate((((1.,.2,.2),'X'),((.2,1.,.2),'Y'),((.2,.4,1.),'Z'))) if axes[axis]]
    layers=[];missing=np.count_nonzero(visible&(~np.isfinite(full).all(axis=1)|~np.isfinite(magnitude(full))))
    for vectors,color,label in sequences:
        lengths=magnitude(vectors);rows=np.flatnonzero(visible&np.isfinite(vectors).all(axis=1)&np.isfinite(lengths)&(lengths>0))
        values=lengths[rows];direction=vectors[rows]/values[:,None]
        diagonal=float(magnitude(np.ptp(frame.points,axis=0))) or 1.
        if uniform:length=np.full(len(rows),.03*diagonal*scale)
        else:
            # Ratio-first avoids an unrepresentable reciprocal at very small
            # field units and preserves the same geometric length.
            with np.errstate(over='ignore',invalid='ignore'):ratio=np.minimum(values/reference,3.)
            length=ratio*(.03*diagonal)*scale
        if not np.isfinite(length).all():raise ResultError("PRECISION","display arrow length exceeds the representable numeric range")
        layers.append(VectorLayer(frozen_array(rows),frozen_array(direction*length[:,None]),frozen_array(values),color,label))
    return tuple(layers),{"reference_magnitude":reference,"factor_at_1x":factor,"missing_count":int(missing),"visual_cap_magnitude":None if uniform else 3*reference,"length_is_visual":True}
