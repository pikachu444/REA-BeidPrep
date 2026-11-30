"""Exact native part/activity masks; no connectivity or field rows are discarded."""
from dataclasses import dataclass
import numpy as np
from .contracts import ResultError,frozen_array


@dataclass(frozen=True)
class Visibility:
    elements:np.ndarray
    nodes:np.ndarray
    contour_elements:np.ndarray
    contour_nodes:np.ndarray
    ghost_elements:np.ndarray
    eroded_count:int
    activity_unknown_count:int


def visibility(frame,*,hidden_parts=(),erosion="hide",alive_field=None):
    hidden_parts=tuple(hidden_parts)
    if erosion not in {"show","hide","ghost"}:raise ResultError("VISIBILITY","unknown erosion display mode")
    parts=np.ones(len(frame.cells),dtype=bool)
    if hidden_parts:
        if frame.part_ids is None:raise ResultError("PARTS","this result has no native part IDs")
        missing=set(hidden_parts)-set(int(v) for v in np.unique(frame.part_ids))
        if missing:raise ResultError("PARTS","one or more requested part IDs are absent")
        parts=~np.isin(frame.part_ids,list(hidden_parts))
    eroded=np.zeros(len(frame.cells),dtype=bool);unknown=len(frame.cells)
    if alive_field is not None:
        field=frame.fields.get(alive_field)
        if field is None or field.association!="element" or field.values.shape[1]!=1:raise ResultError("ACTIVITY","activity requires a scalar element field")
        values=field.values[:,0];known=field.coverage&np.isfinite(values);unknown=int((~known).sum())
        eroded=known&(values==0)  # -1/0xFF shell flags are alive, as are 1 brick flags.
    shown=parts&(~eroded if erosion=="hide" else True)
    contour=parts&(~eroded if erosion in {"hide","ghost"} else True)
    ghost=parts&eroded if erosion=="ghost" else np.zeros(len(frame.cells),dtype=bool)
    def nodes(mask):
        out=np.zeros(len(frame.points),dtype=bool)
        for cell,keep in zip(frame.cells,mask):
            if keep:out[list(cell)]=True
        return out
    return Visibility(*(frozen_array(a) for a in (shown,nodes(shown),contour,nodes(contour),ghost)),int(eroded.sum()),unknown)
