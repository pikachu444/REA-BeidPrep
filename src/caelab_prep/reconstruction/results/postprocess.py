"""Derived result values and selection masks, independent of display state."""
from dataclasses import replace
import numpy as np

from .contracts import ResultError, ResultField, frozen_array


def shell_fiber(values, position="max"):
    """Select two physical shell fibres; envelope retains the selected sign."""
    values=np.asarray(values)
    if values.ndim!=2 or values.shape[1]!=2:raise ResultError("FIBER", "bottom and top fibre values are required")
    if position=="bottom":out=values[:,0]
    elif position=="top":out=values[:,1]
    elif position=="mid":out=values.mean(axis=1)
    elif position=="max":out=np.where(np.abs(values[:,0])>=np.abs(values[:,1]),values[:,0],values[:,1])
    else:raise ResultError("FIBER", "unknown shell fibre position")
    return frozen_array(out)


def threshold_cells(frame, values, association, low, high, *, outside=False):
    """Inclusive range. A nodal range retains a cell if any node is inside."""
    if not np.isfinite([low,high]).all() or low>high:raise ResultError("RANGE", "threshold bounds must be finite and ordered")
    if association not in {"node","element"}:raise ResultError("ASSOCIATION", association)
    values=np.asarray(values)
    if values.ndim==2:
        values=values[:,0] if values.shape[1]==1 else np.linalg.norm(values,axis=1)
    count=len(frame.points) if association=="node" else len(frame.cells)
    if values.shape!=(count,):raise ResultError("SHAPE", "threshold values must cover the selected association")
    inside=(values>=low)&(values<=high)
    if association=="node":inside=np.fromiter((inside[list(cell)].any() for cell in frame.cells),bool,count=len(frame.cells))
    return frozen_array(~inside if outside else inside)


def nodes_of_cells(frame,mask):
    mask=np.asarray(mask,dtype=bool)
    if mask.shape!=(len(frame.cells),):raise ResultError("SHAPE", "one visibility flag per element required")
    nodes=np.zeros(len(frame.points),bool)
    for cell,keep in zip(frame.cells,mask):
        if keep:nodes[list(cell)]=True
    return frozen_array(nodes)


def nodal_average(frame, field):
    """Equal weight of connected element values, including part boundaries.

    Missing contributions propagate NaN; they are never silently replaced with
    zero or excluded from an apparently complete average. Orphan nodes have no
    derived value. The input mesh and native element values remain unchanged.
    Anonymous Radioss 1D links are display geometry, so their stored placeholder
    values do not dilute physical element averages at shared nodes.
    """
    if field.association!="element":raise ResultError("ASSOCIATION", "nodal averaging requires element values")
    if len(field.values)!=len(frame.cells):raise ResultError("SHAPE", "one value per element required")
    values=np.array(field.values,dtype=float);values[~field.coverage]=np.nan
    totals=np.zeros((len(frame.points),values.shape[1]));counts=np.zeros(len(frame.points),np.int64)
    contributions=~frame.display_link_mask()
    for cell,value,contributes in zip(frame.cells,values,contributions):
        if not contributes:continue
        indices=np.unique(cell);totals[indices]+=value;counts[indices]+=1
    with np.errstate(invalid="ignore",divide="ignore"):averages=totals/counts[:,None]
    return replace(field,name=field.name+" (nodal average)",association="node",values=averages,coverage=counts>0)


def envelope(frames, fields, *, absolute=False):
    """Static scalar envelope on the same mesh; no implicit row/units mapping."""
    frames=tuple(frames);fields=tuple(fields)
    if not frames or len(frames)!=len(fields):raise ResultError("ENVELOPE", "select at least one case and one field per case")
    first=frames[0];template=fields[0]
    if template.values.shape[1]!=1:raise ResultError("ENVELOPE", "select a scalar component before forming an envelope")
    for frame,field in zip(frames,fields):
        if frame.length_unit!=first.length_unit or frame.geometry_state!=first.geometry_state:
            raise ResultError("MESH", "envelope coordinate units and reference/deformed state must match")
        if frame.element_namespace_names!=first.element_namespace_names:raise ResultError('MESH','envelope native element namespaces differ')
        for name in ("points","cell_types","node_ids","element_ids","part_ids","element_namespaces","element_id_coverage"):
            a,b=getattr(first,name),getattr(frame,name)
            if (a is None)!=(b is None) or (a is not None and not np.array_equal(a,b)):raise ResultError("MESH", "envelope cases must use identical geometry, native IDs and ordering")
        if first.cells!=frame.cells:raise ResultError("MESH", "envelope connectivity differs")
        if field.values.shape!=template.values.shape or (field.association,field.unit,field.quantity,field.basis,field.value_form)!=(template.association,template.unit,template.quantity,template.basis,template.value_form):
            raise ResultError("ENVELOPE", "case field shape, semantics and units must match")
    # Stream the reduction: memory remains O(entities), not O(cases*entities).
    values=None;coverage=None
    for field in fields:
        candidate=field.scalar(0)
        if absolute:candidate=np.abs(candidate)
        values=candidate.copy() if values is None else np.maximum(values,candidate)
        coverage=field.coverage.copy() if coverage is None else np.logical_and(coverage,field.coverage,out=coverage)
    if np.any(np.isfinite(values)&(np.abs(values)>np.finfo(np.float32).max)):
        raise ResultError("PRECISION", "envelope exceeds the float32 result range; values were not discarded")
    values=values.astype(np.float32)
    name=template.name+(" (absolute envelope)" if absolute else " (maximum envelope)")
    return replace(template,name=name,values=values,coverage=coverage)
