"""Explicit Nastran output-coordinate transformations.

Axes are rows: each local Cartesian unit axis expressed in basic coordinates.
Curvilinear displacement components are physical lengths along the basis at
the evaluation point; their angular coordinates are not vector components.
"""
from dataclasses import dataclass,replace
import numpy as np
from .contracts import ResultError,ResultField,frozen_array
from ...application.storage import require_memory


def _immutable(values):
    array=np.asarray(values)
    if not array.flags.c_contiguous:array=np.ascontiguousarray(array)
    return np.frombuffer(array.tobytes(),dtype=array.dtype).reshape(array.shape)


@dataclass(frozen=True)
class CoordinateFrame:
    kind: str
    origin: object
    axes: object

    def __post_init__(self):
        kind=str(self.kind).upper();origin=np.asarray(self.origin,float);axes=np.asarray(self.axes,float)
        if kind not in ('R','C','S'):raise ResultError('COORDINATE',f'unsupported coordinate kind {kind!r}')
        if origin.shape!=(3,) or axes.shape!=(3,3) or not np.isfinite(origin).all() or not np.isfinite(axes).all():raise ResultError('COORDINATE','finite origin and three axes are required')
        if not np.allclose(axes@axes.T,np.eye(3),rtol=1e-10,atol=1e-12) or not np.isclose(np.linalg.det(axes),1.,rtol=1e-10,atol=1e-12):raise ResultError('COORDINATE','axes must form a right-handed orthonormal frame')
        object.__setattr__(self,'kind',kind);object.__setattr__(self,'origin',_immutable(origin));object.__setattr__(self,'axes',_immutable(axes))

    def basis_at(self,points):
        points=np.asarray(points,float)
        if points.ndim!=2 or points.shape[1]!=3 or not np.isfinite(points).all():raise ResultError('COORDINATE','finite evaluation points are required')
        require_memory(len(points)*200,label='Output-coordinate bases')
        if self.kind=='R':return np.broadcast_to(self.axes,(len(points),3,3))
        with np.errstate(over='ignore',invalid='ignore'):local=(points-self.origin)@self.axes.T
        if not np.isfinite(local).all():raise ResultError('COORDINATE','evaluation coordinates exceed finite subtraction range')
        x,y,z=local.T;xy_scale=np.maximum(abs(x),abs(y))
        if np.any(xy_scale==0):raise ResultError('COORDINATE_SINGULAR',f'{self.kind} output directions are ambiguous on the polar axis; rows {np.flatnonzero(xy_scale==0).tolist()}')
        # Azimuth depends only on x/y. Scaling these by a very large z can
        # erase a finite, nonzero radial direction through underflow.
        xn=x/xy_scale;yn=y/xy_scale;radial_unit=np.hypot(xn,yn)
        cosine=xn/radial_unit;sine=yn/radial_unit;zero=np.zeros(len(points));one=np.ones(len(points))
        if self.kind=='C':
            local_axes=np.stack([np.column_stack([cosine,sine,zero]),np.column_stack([-sine,cosine,zero]),np.column_stack([zero,zero,one])],axis=1)
        else:
            scale=np.maximum(xy_scale,abs(z));radial=radial_unit*(xy_scale/scale);zs=z/scale
            radius=np.hypot(radial,zs);st=radial/radius;ct=zs/radius
            local_axes=np.stack([np.column_stack([st*cosine,st*sine,ct]),np.column_stack([ct*cosine,ct*sine,-st]),np.column_stack([-sine,cosine,zero])],axis=1)
        return local_axes@self.axes


def snapshot_output_coordinates(geometry,node_ids):
    """Detach public pyNastran geometry definitions; keep unresolved IDs explicit."""
    ids=np.asarray(node_ids)
    if ids.ndim!=1 or ids.dtype.kind not in 'iu' or len(np.unique(ids))!=len(ids):raise ResultError('IDS','coordinate snapshot needs unique native node IDs')
    require_memory(len(ids)*32+len(geometry.coords)*512,label='Output-coordinate metadata')
    cd=[]
    for identity in ids:
        node=geometry.nodes.get(int(identity))
        if node is None:raise ResultError('IDS',f'coordinate metadata is missing GRID {int(identity)}')
        cd.append(int(node.Cd()))
    systems={0:{'kind':'R','origin':(0.,0.,0.),'axes':((1.,0.,0.),(0.,1.,0.),(0.,0.,1.)),'definition_type':'basic'}};errors={}
    for identity,coordinate in geometry.coords.items():
        identity=int(identity)
        if identity==0:continue
        try:
            definition=str(coordinate.type)
            if definition not in ('CORD1R','CORD1C','CORD1S','CORD2R','CORD2C','CORD2S'):raise ResultError('COORDINATE',f'{definition} is not an R/C/S coordinate definition')
            # Public pyNastran resolves RID and CORD1 GRID dependencies here.
            coordinate.setup()
            frame=CoordinateFrame(definition[-1],coordinate.origin,coordinate.beta())
            systems[identity]={'kind':frame.kind,'origin':tuple(map(float,frame.origin)),
                'axes':tuple(tuple(map(float,row)) for row in frame.axes),'definition_type':definition}
        except Exception as exc:errors[identity]=str(exc)
    for identity in set(cd):
        if identity not in systems and identity not in errors:errors[identity]='output coordinate ID is not defined in geometry'
    return {'schema':1,'axis_convention':'rows: local Cartesian axes expressed in basic',
        'node_ids':frozen_array(ids,dtype=np.int64),'cd':frozen_array(cd,dtype=np.int64),'systems':systems,'errors':errors}


def frames_from_metadata(metadata):
    if not isinstance(metadata,dict) and not hasattr(metadata,'get'):raise ResultError('COORDINATE','output coordinate metadata is unavailable')
    if metadata.get('schema')!=1 or metadata.get('axis_convention')!='rows: local Cartesian axes expressed in basic':raise ResultError('COORDINATE','unrecognized output coordinate metadata convention')
    frames={}
    for identity,definition in metadata.get('systems',{}).items():
        frames[int(identity)]=CoordinateFrame(definition['kind'],definition['origin'],definition['axes'])
    return frames


def _bases(coordinate_ids,points,frames):
    ids=np.asarray(coordinate_ids);points=np.asarray(points,float)
    if ids.ndim!=1 or ids.dtype.kind not in 'iu' or points.shape!=(len(ids),3):raise ResultError('SHAPE','one integer coordinate ID and point are required per result row')
    require_memory(len(ids)*320,label='Output-coordinate transformation')
    basis=np.empty((len(ids),3,3))
    for identity in np.unique(ids):
        frame=frames.get(int(identity))
        if frame is None:raise ResultError('COORDINATE',f'coordinate ID {int(identity)} is undefined; no rows were discarded')
        rows=ids==identity;basis[rows]=frame.basis_at(points[rows])
    return basis


def transform_vectors(values,coordinate_ids,points,frames,*,to_basic=True):
    """Transform each 3- or 6-component vector, including real and imaginary parts.

    Missing components make that triplet unknown, without removing its row.
    The input remains unchanged. RMS/component magnitudes must not call this
    linear algebra helper; use transform_field's representation guard.
    """
    values=np.asarray(values)
    if values.ndim!=2 or values.shape[1] not in (3,6) or values.dtype.kind not in 'fci':raise ResultError('SHAPE','vectors need N×3 or N×6 numeric components')
    if len(values)!=len(coordinate_ids):raise ResultError('IDS','vector and coordinate row counts differ')
    require_memory(len(values)*320,label='Output-coordinate transformation')
    available=np.isfinite(values.reshape(len(values),values.shape[1]//3,3)).all(axis=2).any(axis=1)
    ids=np.asarray(coordinate_ids);points=np.asarray(points)
    if ids.ndim!=1 or ids.dtype.kind not in 'iu' or points.shape!=(len(ids),3):raise ResultError('SHAPE','one integer coordinate ID and point are required per result row')
    basis=np.zeros((len(values),3,3));basis[available]=_bases(ids[available],points[available],frames)
    output=np.full(values.shape,np.nan,dtype=np.result_type(values,float))
    if not to_basic:basis=basis.transpose(0,2,1)
    for start in range(0,values.shape[1],3):
        vector=values[:,start:start+3];valid=np.isfinite(vector).all(axis=1)
        with np.errstate(over='ignore',invalid='ignore'):transformed=np.einsum('ni,nij->nj',vector[valid],basis[valid])
        if not np.isfinite(transformed).all():raise ResultError('PRECISION','vector transformation exceeds finite numeric range')
        output[valid,start:start+3]=transformed
    return _immutable(output)


def transform_tensors(values,coordinate_ids,points,frames,*,to_basic=True,shear_convention='tensor'):
    """Symmetric tensor order xx, yy, zz, xy, yz, zx; shear convention is explicit."""
    values=np.asarray(values)
    if values.ndim!=2 or values.shape[1]!=6 or values.dtype.kind not in 'fci':raise ResultError('SHAPE','symmetric tensors need N×6 numeric components')
    if len(values)!=len(coordinate_ids):raise ResultError('IDS','tensor and coordinate row counts differ')
    if shear_convention not in ('tensor','engineering'):raise ResultError('COMPONENTS','declare tensor or engineering shear convention')
    require_memory(len(values)*320,label='Output-coordinate transformation')
    valid=np.isfinite(values).all(axis=1)
    ids=np.asarray(coordinate_ids);points=np.asarray(points)
    if ids.ndim!=1 or ids.dtype.kind not in 'iu' or points.shape!=(len(ids),3):raise ResultError('SHAPE','one integer coordinate ID and point are required per result row')
    basis=np.zeros((len(values),3,3));basis[valid]=_bases(ids[valid],points[valid],frames)
    if not to_basic:basis=basis.transpose(0,2,1)
    source=values[valid];matrix=np.zeros((len(source),3,3),dtype=np.result_type(values,float))
    for column,(i,j) in enumerate(((0,0),(1,1),(2,2),(0,1),(1,2),(2,0))):
        factor=.5 if column>=3 and shear_convention=='engineering' else 1.
        matrix[:,i,j]=matrix[:,j,i]=source[:,column]*factor
    b=basis[valid]
    with np.errstate(over='ignore',invalid='ignore'):rotated=b.transpose(0,2,1)@matrix@b
    if not np.isfinite(rotated).all():raise ResultError('PRECISION','tensor transformation exceeds finite numeric range')
    output=np.full(values.shape,np.nan,dtype=matrix.dtype)
    for column,(i,j) in enumerate(((0,0),(1,1),(2,2),(0,1),(1,2),(2,0))):
        with np.errstate(over='ignore',invalid='ignore'):component=rotated[:,i,j]*(2. if column>=3 and shear_convention=='engineering' else 1.)
        if not np.isfinite(component).all():raise ResultError('PRECISION','tensor shear conversion exceeds finite numeric range')
        output[valid,column]=component
    return _immutable(output)


def transform_field(field,coordinate_ids,points,frames,*,name=None,to_basic=True,shear_convention=None):
    """Create a distinct physical field, preserving row order, units and coverage."""
    if field.value_form not in ('real','imaginary'):raise ResultError('COORDINATE','RMS, PSD, component magnitudes and phases are not physical vectors/tensors; cross-spectral information is required')
    if field.basis not in ('global','nastran-output-coordinate','declared-local-coordinate'):raise ResultError('COORDINATE','the source field basis is unknown')
    if to_basic and field.basis=='global':raise ResultError('COORDINATE','the field is already expressed in basic/global coordinates')
    if not to_basic and field.basis!='global':raise ResultError('COORDINATE','conversion into an output system needs a basic/global source field')
    source=np.where(field.coverage[:,None],field.values,np.nan)
    if field.values.shape[1]==3:
        if field.components!=('x','y','z'):raise ResultError('COMPONENTS','the vector component order must be explicitly x, y, z')
        values=transform_vectors(source,coordinate_ids,points,frames,to_basic=to_basic)
    elif field.values.shape[1]==6:
        if field.components!=('xx','yy','zz','xy','yz','zx'):raise ResultError('COMPONENTS','the symmetric tensor component order must be explicit')
        if shear_convention is None:
            if field.quantity!='stress':raise ResultError('COMPONENTS','the tensor shear convention must be declared')
            shear_convention='tensor'
        values=transform_tensors(source,coordinate_ids,points,frames,to_basic=to_basic,shear_convention=shear_convention)
    else:raise ResultError('COMPONENTS','only complete physical 3-vectors and symmetric 6-component tensors can be transformed')
    return ResultField(name or field.name+(' · basic' if to_basic else ' · output coordinates'),field.association,values,field.unit,field.quantity,
                       'global' if to_basic else 'nastran-output-coordinate',field.components,field.coverage,field.value_form)


def nodal_field_to_basic(frame,field_name,*,name=None):
    field=frame.fields[field_name]
    if field.association!='node' or frame.node_ids is None:raise ResultError('IDS','native node IDs are required for nodal output-coordinate conversion')
    metadata=frame.metadata.get('nastran_output_coordinates');frames=frames_from_metadata(metadata)
    ids=np.asarray(metadata.get('node_ids'));cd=np.asarray(metadata.get('cd'))
    if not np.array_equal(ids,frame.node_ids) or cd.shape!=ids.shape:raise ResultError('IDS','coordinate metadata does not match every native node in order')
    transformed=transform_field(field,cd,frame.points,frames,name=name)
    if transformed.name in frame.fields:raise ResultError('FIELDS','the transformed field name already exists')
    fields=dict(frame.fields);fields[transformed.name]=transformed
    meta=dict(frame.metadata);meta['derived_output_coordinates']={'source':field_name,'target':transformed.name,'direction':'to basic','missing_rows':int((~np.isfinite(transformed.values).all(axis=1)).sum())}
    return replace(frame,fields=fields,metadata=meta)


def element_field_to_basic(frame,field_name,*,name=None,shear_convention=None):
    """Convert explicit native tensor CIDs without inventing result locations."""
    field=frame.fields[field_name]
    if field.association!='element' or frame.element_ids is None:raise ResultError('IDS','native element IDs are required for output-coordinate conversion')
    contract=frame.metadata.get('field_output_coordinates',{}).get(field_name)
    if contract is None:raise ResultError('COORDINATE','the native element output coordinate contract is unavailable')
    if not np.array_equal(contract.get('element_ids'),frame.element_ids):raise ResultError('IDS','coordinate metadata does not match every native element in order')
    coordinates=np.asarray(contract.get('coordinate_ids'));points=np.asarray(contract.get('evaluation_points'))
    if coordinates.shape!=frame.element_ids.shape or points.shape!=(len(coordinates),3):raise ResultError('IDS','one coordinate ID and evaluation point per native element are required')
    frames=frames_from_metadata(frame.metadata.get('nastran_output_coordinates'))
    needed=field.coverage & np.isfinite(field.values).all(axis=1)
    unavailable=np.flatnonzero(needed & ~np.isfinite(points).all(axis=1))
    if len(unavailable):raise ResultError('COORDINATE_POINT','the physical evaluation point is unresolved for native elements '+str(frame.element_ids[unavailable].tolist())+'; no centroid or GRID position was guessed')
    transformed=transform_field(field,coordinates,points,frames,name=name,shear_convention=shear_convention)
    if transformed.name in frame.fields:raise ResultError('FIELDS','the transformed field name already exists')
    fields={**frame.fields,transformed.name:transformed};meta={**frame.metadata,'derived_output_coordinates':{'source':field_name,'target':transformed.name,'direction':'to basic','missing_rows':int((~np.isfinite(transformed.values).all(axis=1)).sum())}}
    return replace(frame,fields=fields,metadata=meta)


def field_to_basic(frame,field_name,*,name=None,shear_convention=None):
    field=frame.fields[field_name]
    if name is None and field.value_form in ('real','imaginary'):
        for group in frame.metadata.get('complex_field_groups',{}).values():
            if group.get(field.value_form)==field_name:return complex_fields_to_basic(frame,group,shear_convention=shear_convention)
    return nodal_field_to_basic(frame,field_name,name=name) if field.association=='node' else element_field_to_basic(frame,field_name,name=name,shear_convention=shear_convention)


def complex_fields_to_basic(frame,group,*,shear_convention=None):
    """Rotate a declared complex pair and rederive magnitudes/phase afterward."""
    real=frame.fields.get(group.get('real'));imaginary=frame.fields.get(group.get('imaginary'))
    if real is None or imaginary is None or real.value_form!='real' or imaginary.value_form!='imaginary':raise ResultError('COMPONENTS','both declared real and imaginary result fields are required')
    if (real.association,real.unit,real.quantity,real.basis,real.components,real.values.shape)!=(imaginary.association,imaginary.unit,imaginary.quantity,imaginary.basis,imaginary.components,imaginary.values.shape):raise ResultError('COMPONENTS','complex pair identity, component, basis and unit contracts differ')
    valid=real.coverage & imaginary.coverage & np.isfinite(real.values).all(axis=1) & np.isfinite(imaginary.values).all(axis=1)
    fields=dict(frame.fields);fields[real.name]=replace(real,coverage=valid);fields[imaginary.name]=replace(imaginary,coverage=valid)
    working=replace(frame,fields=fields);convert=nodal_field_to_basic if real.association=='node' else element_field_to_basic
    options={} if real.association=='node' else {'shear_convention':shear_convention}
    first=convert(working,real.name,**options);second=convert(first,imaginary.name,**options)
    r=second.fields[real.name+' · basic'];i=second.fields[imaginary.name+' · basic'];complex_values=r.values+1j*i.values
    output=dict(frame.fields);output[r.name]=r;output[i.name]=i
    for form,values,unit in (('component_magnitude',np.hypot(r.values,i.values),r.unit),('component_phase',np.angle(complex_values,deg=True),'deg')):
        if not np.isfinite(values[valid]).all():raise ResultError('PRECISION','transformed complex representation exceeds finite numeric range')
        source_name=group.get(form)
        if not source_name:raise ResultError('COMPONENTS','the complex representation group is incomplete')
        target=source_name+' · basic'
        if target in output:raise ResultError('FIELDS','the transformed complex field name already exists')
        output[target]=ResultField(target,r.association,values,unit,r.quantity,'global',r.components,valid,form)
    return replace(frame,fields=output,metadata={**frame.metadata,'derived_output_coordinates':{'source_fields':dict(group),'direction':'to basic','complex_pair':True,'missing_rows':int((~valid).sum())}})
