"""Result constraint connectivity and frame-local spider coordinates.

Rigid links carry native node identities. They are not inferred from proximity,
mesh motion or a fitted rigid transform; their endpoints follow the displayed
coordinates of those exact nodes on every frame.
"""
from dataclasses import dataclass
from numbers import Integral
from types import MappingProxyType
import numpy as np
from .contracts import ResultError,frozen_array


def _integer(value,label):
    if isinstance(value,bool) or not isinstance(value,Integral):raise ResultError('RIGID_ID',f'{label} must be a native integer')
    return int(value)


def snapshot_nastran_rigids(geometry):
    """Detach supported native constraints from a public geometry reader."""
    constraints=[];diagnostics=[]
    for key,card in sorted(getattr(geometry,'rigid_elements',{}).items()):
        kind=str(getattr(card,'type','unknown'));eid=_integer(key,'constraint ID')
        if kind!='RBE2':
            diagnostics.append(f'{kind} {eid}: constraint topology is not mapped');continue
        try:
            independent=_integer(card.gn,'independent GRID');dependents=tuple(_integer(v,'dependent GRID') for v in card.Gmi)
            if not dependents:raise ResultError('RIGID_TOPOLOGY','no dependent GRID')
            if independent in dependents or len(set(dependents))!=len(dependents):raise ResultError('RIGID_TOPOLOGY','repeated/independent dependent GRID')
            constraints.append(MappingProxyType({'kind':kind,'id':eid,'independent':independent,'dependents':dependents,'components':str(card.cm)}))
        except (AttributeError,ResultError) as exc:diagnostics.append(f'{kind} {eid}: {exc}')
    return tuple(constraints),tuple(diagnostics)


@dataclass(frozen=True)
class RigidLinks:
    points:np.ndarray
    node_rows:np.ndarray
    edges:np.ndarray
    native_constraint_ids:tuple[int,...]
    diagnostics:tuple[str,...]=()
    def __post_init__(self):
        object.__setattr__(self,'points',frozen_array(self.points,dtype=float,ndim=2))
        object.__setattr__(self,'node_rows',frozen_array(self.node_rows,dtype=np.int64,ndim=1))
        object.__setattr__(self,'edges',frozen_array(self.edges,dtype=np.int64,ndim=2))
        if self.points.shape!=(len(self.node_rows),3) or self.edges.shape!=(len(self.native_constraint_ids),2):raise ResultError('SHAPE','invalid rigid display connectivity')
        if not np.isfinite(self.points).all():raise ResultError('PRECISION','nonfinite rigid display coordinates')


def rigid_links(frame,display_points=None,*,visible_nodes=None):
    records=frame.metadata.get('rigid_constraints',());diagnostics=list(frame.metadata.get('rigid_diagnostics',()))
    points=frame.points if display_points is None else np.asarray(display_points)
    if points.shape!=frame.points.shape:raise ResultError('SHAPE','one current display point per native node is required')
    visible=np.ones(len(points),bool) if visible_nodes is None else np.asarray(visible_nodes)
    if visible.shape!=(len(points),) or visible.dtype.kind!='b':raise ResultError('VISIBILITY','one boolean visibility flag per node is required')
    if records and frame.node_ids is None:
        diagnostics.append('Rigid constraints cannot be joined: native node IDs are unavailable.');records=()
    index={} if not records else {int(v):i for i,v in enumerate(frame.node_ids)}
    pairs=[];ids=[]
    for record in records:
        eid=_integer(record['id'],'constraint ID');kind=str(record.get('kind','rigid'))
        master=_integer(record['independent'],'independent node');dependent=tuple(_integer(v,'dependent node') for v in record['dependents'])
        if master not in index:diagnostics.append(f'{kind} {eid}: independent node {master} is missing');continue
        if master in dependent or len(set(dependent))!=len(dependent):raise ResultError('RIGID_TOPOLOGY',f'{kind} {eid}: repeated/independent dependent node')
        for node in dependent:
            if node not in index:diagnostics.append(f'{kind} {eid}: dependent node {node} is missing');continue
            # Masters may be floating reference nodes with no surface cell.
            # A link is visible when its actual dependent node is visible.
            if visible[index[node]]:pairs.append((index[master],index[node]));ids.append(eid)
    if not pairs:return RigidLinks(np.empty((0,3)),np.empty(0,np.int64),np.empty((0,2),np.int64),(),tuple(diagnostics))
    pairs=np.asarray(pairs,np.int64);rows,inverse=np.unique(pairs,return_inverse=True)
    return RigidLinks(points[rows],rows,inverse.reshape(-1,2),tuple(ids),tuple(diagnostics))


def update_mapper_points(mapper,points):
    """Update the dataset actually drawn, not a caller's potentially stale copy."""
    from vtk.util.numpy_support import numpy_to_vtk
    data=mapper.GetInput();values=np.asarray(points,float)
    if data is None or values.shape!=(data.GetNumberOfPoints(),3):raise ResultError('RIGID_TOPOLOGY','mapper topology changed; rebuild the constraint actor')
    if not np.isfinite(values).all():raise ResultError('PRECISION','nonfinite rigid coordinates')
    data.GetPoints().SetData(numpy_to_vtk(np.ascontiguousarray(values),deep=True));data.GetPoints().Modified();data.Modified();mapper.Modified()
