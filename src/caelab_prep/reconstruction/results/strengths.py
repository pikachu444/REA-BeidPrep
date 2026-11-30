"""Explicit stress allowables; independent from constitutive material fitting."""
from dataclasses import dataclass, asdict, replace
from types import MappingProxyType
import numpy as np
from .contracts import ResultError, ResultField


@dataclass(frozen=True)
class ResolvedStrengths:
    form:str
    values:dict
    assumed:dict
    unit:str

    @property
    def state(self):return "assumed" if any(self.assumed.values()) else "measured"


@dataclass(frozen=True)
class Allowables:
    form:str="orthotropic"
    unit:str="unknown"
    x_t:float|None=None
    y_t:float|None=None
    s_12:float|None=None
    s45:float|None=None
    x_c:float|None=None
    y_c:float|None=None
    weld:float|None=None
    kc_fibre:float=1.
    kc_trans:float=1.
    yield_t:float|None=None
    yield_c:float|None=None
    source:str=""

    def resolve(self):
        if self.form not in {"isotropic","orthotropic"}:raise ResultError("STRENGTH","choose isotropic or orthotropic strengths")
        for name in ("x_t","y_t","s_12","s45","x_c","y_c","weld","yield_t","yield_c","kc_fibre","kc_trans"):
            value=getattr(self,name)
            if value is not None and (not np.isfinite(value) or value<0):raise ResultError("STRENGTH","strengths and factors must be finite and nonnegative")
        def required(value,name):
            if value is None or value<=0:raise ResultError("STRENGTH",f"positive {name} is required")
            return float(value)
        if self.form=="isotropic":
            tension=required(self.yield_t,"tensile yield")
            return ResolvedStrengths(self.form,MappingProxyType({"yield_t":tension,"yield_c":float(self.yield_c or tension)}),MappingProxyType({"yield_t":False,"yield_c":not bool(self.yield_c)}),self.unit)
        x=required(self.x_t,"longitudinal tensile strength");y=required(self.y_t,"transverse tensile strength")
        if x<y:raise ResultError("STRENGTH","longitudinal tensile strength must not be smaller than transverse strength")
        if self.s_12:shear=required(self.s_12,"in-plane shear strength");derived=False
        else:
            s45=required(self.s45,"shear strength or 45-degree tensile strength")
            if s45>=2*y:raise ResultError("STRENGTH","45-degree tensile strength must be below twice the transverse strength")
            shear=s45/np.sqrt(4-(s45/y)**2);derived=True
        xc=float(self.x_c or x*self.kc_fibre);yc=float(self.y_c or y*self.kc_trans);weld=float(self.weld or y)
        if not np.isfinite([xc,yc,shear,weld]).all() or min(xc,yc,shear,weld)<=0:raise ResultError("STRENGTH","resolved allowables must be finite and positive")
        if not y<=weld<=x:raise ResultError("STRENGTH","weld strength must lie between transverse and longitudinal tensile strengths")
        values={"x_t":x,"x_c":xc,"y_t":y,"y_c":yc,"s_12":float(shear),"weld":weld}
        assumed={"x_t":False,"y_t":False,"s_12":derived,"x_c":not bool(self.x_c),"y_c":not bool(self.y_c),"weld":not bool(self.weld)}
        return ResolvedStrengths(self.form,MappingProxyType(values),MappingProxyType(assumed),self.unit)


def in_plane_utilisation(stress,allowables,*,criterion="hill",f12_factor=-.5):
    """Return utilisation and three uncoupled governing contributions.

    stress columns are physical sigma11, sigma22 and tau12 in the material
    frame. The output is utilisation (1 at the limit), not its square.
    """
    stress=np.asarray(stress,float)
    if stress.ndim!=2 or stress.shape[1]!=3:raise ResultError("STRESS","Nx3 material-frame stress components required")
    values=allowables.values if isinstance(allowables,ResolvedStrengths) else allowables
    x1,x2,shear=(stress[:,i] for i in range(3))
    xt,xc,yt,yc,s=(np.asarray(values[k],float) for k in ("x_t","x_c","y_t","y_c","s_12"))
    if any(not np.isfinite(v).all() or np.any(v<=0) for v in (xt,xc,yt,yc,s)):raise ResultError("STRENGTH","positive finite allowables are required")
    x=np.where(x1>=0,xt,xc);y=np.where(x2>=0,yt,yc)
    with np.errstate(over="ignore",invalid="ignore",divide="ignore"):
        terms=np.column_stack(((x1/x)**2,(x2/y)**2,(shear/s)**2))
        if criterion=="hill":utilisation=np.sqrt(np.maximum(terms.sum(axis=1)-(x1/x)*(x2/x),0))
        elif criterion=="wu":
            if not np.isfinite(f12_factor) or abs(f12_factor)>1:raise ResultError("STRENGTH","Tsai-Wu interaction factor must be in [-1,1]")
            linear=x1/xt-x1/xc+x2/yt-x2/yc
            r1=(x1/np.sqrt(xt))/np.sqrt(xc);r2=(x2/np.sqrt(yt))/np.sqrt(yc)
            quadratic=r1*r1+r2*r2+2*f12_factor*r1*r2+(shear/s)**2
            discriminant=np.sqrt(np.maximum(linear*linear+4*quadratic,0))
            utilisation=np.where(quadratic>0,(linear+discriminant)/2,np.maximum(linear,0))
        else:raise ResultError("STRENGTH","unknown in-plane failure criterion")
    valid=np.isfinite(stress).all(axis=1)
    if np.any(valid&(~np.isfinite(utilisation)|~np.isfinite(terms).all(axis=1))):raise ResultError("PRECISION","failure calculation exceeds the representable numeric range")
    utilisation[~valid]=np.nan;terms[~valid]=np.nan
    return utilisation,terms


def reject_modal(frame):
    if frame.metadata.get("op2",{}).get("analysis_code") in {2,9}:
        raise ResultError("MODAL_STRENGTH","modal stress has arbitrary eigenvector magnitude and cannot be compared with absolute strength")


def matching_stress_units(stress_unit,strength_unit):
    return all(isinstance(unit,str) and bool(unit.strip()) and unit.strip().casefold()!='unknown' for unit in (stress_unit,strength_unit)) and stress_unit==strength_unit


def isotropic_safety_factor(frame,stress,allowables):
    reject_modal(frame);resolved=allowables.resolve() if isinstance(allowables,Allowables) else allowables
    if resolved.form!="isotropic":raise ResultError("STRENGTH","isotropic yield values are required")
    if stress.quantity!="stress":raise ResultError("STRESS","a stress result is required")
    if stress.values.shape[1]>1:
        from .tensors import derived_tensor
        stress=derived_tensor(stress,'von_mises')
    if stress.components!=("von_mises",) or stress.value_form!="real":raise ResultError("STRESS","explicit real von Mises stress components are required")
    if not matching_stress_units(stress.unit,resolved.unit):raise ResultError("UNITS","declare matching stress and strength units; values are not automatically converted")
    values=stress.scalar(0);out=np.full(len(values),np.nan);valid=np.isfinite(values)&(values>=0)
    if stress.association=='element':valid&=~frame.display_link_mask()
    # The original results definition uses tensile yield / von Mises. The
    # separately stored compressive yield is not substituted by stress sign.
    with np.errstate(over='ignore'):
        ratio=np.divide(resolved.values['yield_t'],values[valid],out=np.full(valid.sum(),np.inf),where=values[valid]>0)
    out[valid]=np.minimum(ratio,1000.)
    return ResultField("Isotropic safety factor (capped at 1000)",stress.association,out,"1","safety_factor","invariant",coverage=valid)


def blended_allowables(resolved,lambda1,*,blend=True,cut=.4):
    """Orientation-dependent interpolation, with an isotropic weld limit."""
    values=resolved.values if isinstance(resolved,ResolvedStrengths) else resolved
    lam=np.asarray(lambda1,float)
    if not np.isfinite(cut) or not 1/3<=cut<=1:raise ResultError('ORIENTATION','orientation cutoff must be in [1/3,1]')
    weight=np.clip((lam-1/3)/(1-1/3),0,1) if blend else (lam>=cut).astype(float)
    weight=np.where(np.isfinite(lam),weight,0.)
    weld=values['weld']
    return {k:(weld/np.sqrt(3) if k=='s_12' else weld)+weight*(values[k]-(weld/np.sqrt(3) if k=='s_12' else weld)) for k in ('x_t','x_c','y_t','y_c','s_12')}


def fibre_frame_stress(stress,directions):
    """Rotate global stresses to the axial/transverse basis of a fibre line."""
    from .tensors import tensor_matrix
    if stress.quantity!='stress' or stress.basis!='global' or stress.value_form!='real':raise ResultError('BASIS','real global stress is required for fibre failure calculation')
    axes=np.asarray(directions,float)
    if axes.shape!=(len(stress.values),3):raise ResultError('ORIENTATION','one fibre direction per stress row is required')
    finite=np.isfinite(axes).all(axis=1)&np.any(axes!=0,axis=1)
    e1=np.zeros_like(axes);scaled=axes[finite]/np.max(np.abs(axes[finite]),axis=1)[:,None]
    e1[finite]=scaled/np.linalg.norm(scaled,axis=1)[:,None]
    helper=np.tile([0.,0.,1.],(len(axes),1));helper[np.abs(e1[:,2])>.9]=[1.,0.,0.]
    e2=np.cross(e1,helper);length=np.linalg.norm(e2,axis=1)
    np.divide(e2,length[:,None],out=e2,where=length[:,None]>0)
    rotation=np.stack((e1,e2,np.cross(e1,e2)),axis=1)
    tensor=tensor_matrix(stress);valid=finite&stress.coverage&np.isfinite(tensor).all(axis=(1,2))
    with np.errstate(over='ignore',invalid='ignore'):local=rotation@tensor@rotation.swapaxes(1,2)
    if np.any(valid&~np.isfinite(local).all(axis=(1,2))):raise ResultError('PRECISION','rotated stress exceeds the numeric range')
    local[~valid]=np.nan
    return np.column_stack((local[:,0,0],local[:,1,1],local[:,0,1])),valid


def weld_retention(angles,*,head_on=.4,at_meld=.7,parallel=1.,meld_angle=135.):
    parameters=np.asarray([head_on,at_meld,parallel,meld_angle],float)
    if not np.isfinite(parameters).all() or not 0<head_on<=at_meld<=parallel<=1 or not 0<meld_angle<180:raise ResultError('STRENGTH','weld retention must be positive, ordered and at most one, with angle in (0,180)')
    angles=np.asarray(angles,float);clipped=np.clip(angles,0,180)
    values=np.where(clipped<=meld_angle,head_on+(at_meld-head_on)*clipped/meld_angle,at_meld+(parallel-at_meld)*(clipped-meld_angle)/(180-meld_angle))
    return np.where(np.isfinite(angles),values,1.)


def orientation_from_mapping(frame,mesh,mapping,*,displacement=None):
    """Join by exact native identity, connectivity and reference coordinates.

    Unmatched elements remain missing. IDs alone never establish that a live
    model and a result file describe the same mesh.
    """
    from ..fibre.tensors import principal_axes
    if frame.node_ids is None or frame.element_ids is None:raise ResultError('IDS','native result node and element IDs are required')
    if frame.length_unit=='unknown' or mesh.unit!=frame.length_unit:raise ResultError('UNITS','result and mapped mesh coordinate units must match')
    points=frame.points if frame.geometry_state=='reference' else frame.coordinates(displacement,0) if frame.geometry_state=='deformed' and displacement else None
    if points is None:raise ResultError('GEOMETRY','reference geometry or a complete displacement field is required')
    nodes={int(v):i for i,v in enumerate(frame.node_ids)};elements={}
    for row in range(len(frame.cells)):
        native=frame.native_element_id(row)
        if native is None or frame.element_namespace(row) not in {None,'radioss:3D'}:continue
        if native in elements:raise ResultError('IDS','mapped solid element identity is ambiguous')
        elements[native]=row
    if len(set(map(int,mesh.element_ids)))!=len(mesh.element_ids) or len(set(map(int,mapping.element_ids)))!=len(mapping.element_ids):raise ResultError('IDS','mapped element IDs are ambiguous')
    mesh_rows={int(v):i for i,v in enumerate(mesh.element_ids)};map_rows={int(v):i for i,v in enumerate(mapping.element_ids)}
    if mesh_rows.keys()!=map_rows.keys():raise ResultError('IDS','mapping and source mesh element IDs differ')
    for i,native in enumerate(mesh.node_ids):
        row=nodes.get(int(native))
        if row is None or not np.allclose(points[row],mesh.points[i],rtol=1e-10,atol=0):raise ResultError('GEOMETRY','mapped reference node coordinates differ from the result')
    kinds={'tetra':10,'tetra10':24,'hexahedron':12}
    axes=np.full((len(frame.cells),3),np.nan);lambda1=np.full(len(frame.cells),np.nan)
    principal=principal_axes(mapping.tensors)
    for eid,i in mesh_rows.items():
        row=elements.get(eid)
        if row is None:raise ResultError('IDS','a mapped element is absent from the result')
        expected=tuple(int(mesh.node_ids[n]) for n in mesh.connectivity[i]);actual=tuple(int(frame.node_ids[n]) for n in frame.cells[row])
        if actual!=expected or int(frame.cell_types[row])!=kinds.get(mesh.families[i]):raise ResultError('CONNECTIVITY','mapped native element connectivity differs from the result')
        j=map_rows[eid]
        if str(mapping.status[j]) in {'accepted','filled'} and principal.valid[j]:axes[row]=principal.axes[j,:,0];lambda1[row]=principal.values[j,0]
    return axes,lambda1


def orthotropic_fields(frame,stress,allowables,directions,lambda1,*,criterion='hill',blend=True,cut=.4,weld_retention=None):
    reject_modal(frame);resolved=allowables.resolve() if isinstance(allowables,Allowables) else allowables
    if resolved.form!='orthotropic' or stress.association!='element':raise ResultError('STRENGTH','orthotropic strengths and element stress are required')
    if not matching_stress_units(stress.unit,resolved.unit):raise ResultError('UNITS','declare matching stress and strength units; no automatic conversion is performed')
    local,valid=fibre_frame_stress(stress,directions);lam=np.asarray(lambda1,float)
    if lam.shape!=(len(local),):raise ResultError('ORIENTATION','one orientation eigenvalue per element is required')
    valid&=np.isfinite(lam)&(lam>=1/3-1e-7)&(lam<=1+1e-7)&~frame.display_link_mask()
    allowed=blended_allowables(resolved,lam,blend=blend,cut=cut)
    if weld_retention is not None:
        retention=np.asarray(weld_retention,float)
        if retention.shape!=(len(local),) or not np.isfinite(retention).all() or np.any((retention<=0)|(retention>1)):raise ResultError('STRENGTH','weld retention must be one value in (0,1] per element')
        allowed={k:v*retention for k,v in allowed.items()}
    util,terms=in_plane_utilisation(local,allowed,criterion=criterion);valid&=np.isfinite(util);util[~valid]=np.nan
    sf=np.full(len(local),np.nan)
    with np.errstate(over='ignore'):sf[valid]=np.minimum(np.divide(1.,util[valid],out=np.full(valid.sum(),np.inf),where=util[valid]>0),1000)
    mode=np.argmax(np.nan_to_num(terms,nan=-np.inf),axis=1).astype(float);mode[~valid]=np.nan
    fields=[ResultField(f'{criterion.title()} fibre utilisation','element',util,'1','utilisation','invariant',coverage=valid),
            ResultField(f'{criterion.title()} safety factor (capped at 1000)','element',sf,'1','safety_factor','invariant',coverage=valid),
            ResultField('Governing term (0 axial, 1 transverse, 2 shear)','element',mode,'1','failure_mode','material',coverage=valid)]
    from .tensors import tensor_matrix
    from .numeric import magnitude
    tensor=tensor_matrix(stress);safe=np.where(valid[:,None,None],tensor,0.)
    eigen,vectors=np.linalg.eigh(safe);eigen=eigen[:,::-1];vectors=vectors[:,:,::-1]
    largest=np.argmax(np.abs(eigen),axis=1);principal=vectors[np.arange(len(vectors)),:,largest]
    axis=np.asarray(directions,float);scaled=np.zeros_like(axis)
    scaled[valid]=axis[valid]/np.max(np.abs(axis[valid]),axis=1)[:,None];scaled[valid]/=magnitude(scaled[valid])[:,None]
    angle=np.degrees(np.arccos(np.clip(np.abs(np.einsum('ij,ij->i',principal,scaled)),0,1)))
    angle[~valid]=np.nan
    fields.append(ResultField('Principal stress / fibre misalignment','element',angle,'deg','angle','global',coverage=valid))
    return fields


def strength_record(frame,allowables,*,field_name,scope,criterion):
    resolved=allowables.resolve()
    return {'schema':1,'geometry_schema':2,'source_sha256':frame.provenance.sha256,'source_file':frame.provenance.path,'geometry_sha256':geometry_identity(frame),
            'allowables':asdict(allowables),'resolved':dict(resolved.values),'assumed':dict(resolved.assumed),
            'stress_field':field_name,'scope':scope,'criterion':criterion,'analysis':dict(frame.metadata.get('op2',{}))}


def geometry_identity(frame, *, version=2):
    import hashlib
    digest=hashlib.sha256()
    if version not in (1,2):raise ResultError('STRENGTH','unknown strength geometry identity version')
    arrays=(frame.points,frame.node_ids,frame.element_ids,frame.cell_types,frame.part_ids)
    if version==2:arrays+= (frame.element_namespaces,frame.element_id_coverage)
    for array in arrays:
        if array is None:digest.update(b'none');continue
        digest.update(str(array.dtype).encode());digest.update(str(array.shape).encode());digest.update(array.tobytes())
    for cell in frame.cells:
        digest.update(np.asarray([len(cell),*cell],dtype='<i8').tobytes())
    digest.update(frame.length_unit.encode());digest.update(frame.geometry_state.encode())
    if version==2:digest.update(repr(frame.element_namespace_names).encode())
    for source in frame.metadata.get('dependencies',()):digest.update(source.sha256.encode())
    for eid,mids in sorted(frame.metadata.get('element_material_ids',{}).items()):digest.update(repr((int(eid),tuple(map(int,mids)))).encode())
    return digest.hexdigest()


def strength_scope(frame,scope):
    if scope is None:mask=np.ones(len(frame.cells),bool)
    elif isinstance(scope,str) and scope.startswith('material:'):
        material=int(scope.partition(':')[2])
        if frame.element_ids is None:raise ResultError('IDS','material scope requires native element IDs')
        mask=np.zeros(len(frame.cells),bool)
        for row,eid in enumerate(frame.element_ids):
            ids=frame.element_material_ids(row)
            if material in ids:
                if len(ids)!=1:raise ResultError('MATERIAL','a multi-material property requires explicit layer-specific stress and strength assignments')
                mask[row]=True
    else:
        if frame.part_ids is None:raise ResultError('IDS','native PART/property IDs are unavailable')
        mask=frame.part_ids==scope
    mask&=~frame.display_link_mask()
    if not mask.any():raise ResultError('IDS','the requested native strength scope has no elements')
    return mask


def evaluate_strength_profile(frame,record,*,mapping_input=None,unit_override=None):
    """Compute one explicit material profile without changing source fields."""
    allow=Allowables(**record['allowables']);allow.resolve();name=record['stress_field']
    if record.get('criterion') not in ({'von_mises'} if allow.form=='isotropic' else {'hill','wu'}):raise ResultError('STRENGTH','profile criterion does not match the material model')
    if name not in frame.fields:raise ResultError('FIELD','profile stress field is unavailable')
    stress=frame.fields[name]
    if stress.association!='element' or stress.value_form!='real':raise ResultError('STRESS','profiles require real element stress')
    if stress.unit=='unknown' and unit_override:stress=replace(stress,unit=unit_override)
    if stress.unit=='unknown' and record.get('declare_unit'):stress=replace(stress,unit=allow.unit)
    if allow.form=='isotropic' and record.get('declare_vm'):
        if stress.values.shape[1]!=1:raise ResultError('STRESS','the explicit von Mises declaration requires one scalar')
        if stress.components and stress.components!=('von_mises',):raise ResultError('STRESS','a known scalar component cannot be reinterpreted as von Mises')
        stress=replace(stress,quantity='stress',components=('von_mises',),basis='invariant')
    mask=strength_scope(frame,record['scope']);stress=replace(stress,coverage=stress.coverage&mask)
    if allow.form=='isotropic':return [isotropic_safety_factor(frame,stress,allow)]
    if record.get('orientation')=='mapping':
        if mapping_input is None:raise ResultError('ORIENTATION','a current mapped fibre mesh is required')
        axes,lam=orientation_from_mapping(frame,*mapping_input[:2],displacement=mapping_input[2])
    elif record.get('orientation')=='uniform':
        direction=np.asarray(record.get('axis'),float);value=float(record.get('lambda1'))
        if direction.shape!=(3,) or not np.isfinite(direction).all() or not np.any(direction) or not np.isfinite(value) or not 1/3<=value<=1:raise ResultError('ORIENTATION','invalid uniform orientation axis or eigenvalue')
        axes=np.broadcast_to(direction,(len(frame.cells),3));lam=np.full(len(frame.cells),value)
    else:raise ResultError('ORIENTATION','unknown profile orientation source')
    retention=None;weld_name=record.get('weld_angle_field')
    if weld_name is not None:
        field=frame.fields.get(weld_name)
        if field is None or field.association!='element' or field.values.shape[1]!=1 or field.unit not in {'unknown','deg'} or field.value_form!='real':raise ResultError('STRENGTH','weld angles require a real scalar element field in degrees')
        retention=weld_retention(field.scalar(0))
    return orthotropic_fields(frame,stress,allow,axes,lam,criterion=record.get('criterion','hill'),blend=record.get('blend',True),cut=float(record.get('cut',.4)),weld_retention=retention)


def merge_strength_fields(frame,profiles,results):
    """Merge disjoint native assignments, preserving unassigned/missing rows."""
    from itertools import zip_longest
    if not profiles:raise ResultError('STRENGTH','at least one material profile is required')
    assigned=np.zeros(len(frame.cells),bool);merged={};records=[]
    names={'safety_factor':'Material safety factor (capped at 1000)','utilisation':'Material fibre utilisation','failure_mode':'Material governing term (0 axial, 1 transverse, 2 shear)','angle':'Material principal stress / fibre misalignment'}
    for record,fields in zip_longest(profiles,results):
        if record is None or fields is None:raise ResultError('STRENGTH','one computed result is required per profile')
        mask=strength_scope(frame,record['scope'])
        if np.any(mask&assigned):raise ResultError('MATERIAL','material profile scopes overlap; each element needs one unambiguous assignment')
        assigned|=mask
        if not any(f.coverage.any() for f in fields):raise ResultError('COVERAGE','a material profile has no valid stress/orientation rows')
        for field in fields:
            if field.quantity not in names or field.association!='element' or field.values.shape!=(len(frame.cells),1):raise ResultError('STRENGTH','invalid derived material field')
            values,coverage,unit,basis=merged.setdefault(field.quantity,(np.full(len(frame.cells),np.nan),np.zeros(len(frame.cells),bool),field.unit,field.basis))
            if unit!=field.unit or basis!=field.basis:raise ResultError('UNITS','material field units or basis differ')
            use=mask&field.coverage;values[use]=field.values[use,0];coverage[use]=True
        records.append(record)
    fields={name:field for name,field in frame.fields.items() if name not in names.values()}
    for quantity,(values,coverage,unit,basis) in merged.items():
        name=names[quantity];fields[name]=ResultField(name,'element',values,unit,quantity,basis,coverage=coverage)
    display=frame.display_link_mask()
    metadata=dict(frame.metadata);record={'schema':2,'source_sha256':frame.provenance.sha256,'geometry_sha256':geometry_identity(frame),'profiles':records,'assigned_elements':int(assigned.sum()),'unassigned_elements':int((~assigned&~display).sum()),'display_links':int(display.sum())}
    metadata['strength_calculation']=record
    return replace(frame,fields=fields,metadata=metadata),names['safety_factor'],record
