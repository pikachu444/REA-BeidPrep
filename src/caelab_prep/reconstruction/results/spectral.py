"""Power spectra, correlated frequency-response reduction and RMS integration.

No frequency sorting, row deletion, implicit zero filling or clipping of input
PSD values is performed. Linear trapezoids match the observed original RMS
integration; log-log segment integration is a separately named option.
"""
from dataclasses import dataclass
import re
import numpy as np
from .contracts import ResultError
from .units import parse_unit
from .coordinate_frames import _immutable
from ...application.storage import require_memory


def frequency_axis(values):
    raw=np.asarray(values)
    if raw.ndim!=1 or raw.dtype.kind not in 'fiu' or len(raw)<2:raise ResultError('FREQUENCY','at least two real frequency samples are required')
    axis=raw.astype(float)
    if not np.isfinite(axis).all() or np.any(axis<0) or np.any(np.diff(axis)<=0):raise ResultError('FREQUENCY','frequencies must be finite, nonnegative and strictly increasing; no samples were reordered')
    return axis


def _unit(text):
    text=str(text)
    for label,substitution in (('MHz','(1/us)'),('kHz','(1/ms)'),('Hz','(1/s)')):text=re.sub(r'\b'+label+r'\b',substitution,text)
    return parse_unit(text)


def _integration_units(frequency_unit,density_unit,response_unit):
    if frequency_unit=='unknown':
        if density_unit not in (None,'unknown') or response_unit!='unknown':raise ResultError('UNITS','known PSD/RMS units require an explicit frequency unit')
        return 1.,'unknown'
    ff,fd=_unit(frequency_unit)
    if fd not in ({'T':-1},{'A':1,'T':-1}):raise ResultError('UNITS','frequency must have inverse-time or angular-frequency dimensions')
    if response_unit=='unknown':
        if density_unit not in (None,'unknown'):raise ResultError('UNITS','declare the response unit to validate and convert the supplied PSD unit')
        return 1.,'unknown'
    rf,rd=_unit(response_unit)
    if density_unit in (None,'unknown'):density_unit=f'({response_unit})^2/({frequency_unit})'
    pf,pd=_unit(density_unit);product=dict(pd)
    for key,power in fd.items():product[key]=product.get(key,0)+power
    product={k:v for k,v in product.items() if v};expected={k:2*v for k,v in rd.items()}
    if product!=expected:raise ResultError('UNITS','PSD × frequency does not have squared response dimensions')
    factor=pf*ff/(rf*rf)
    if not np.isfinite(factor) or factor<=0:raise ResultError('UNITS','spectral unit conversion exceeds finite numeric range')
    return factor,density_unit


@dataclass(frozen=True)
class PSDIntegral:
    frequencies: np.ndarray
    rms: np.ndarray
    mean_square: np.ndarray
    cumulative_rms: object
    coverage: np.ndarray
    missing_samples: np.ndarray
    frequency_unit: str
    density_unit: str
    response_unit: str
    method: str

    @property
    def complete(self):return bool(self.coverage.all())


def _log_segment(f0,f1,y0,y1):
    if f0<=0:raise ResultError('FREQUENCY','log-log integration requires positive frequencies')
    both_zero=(y0==0)&(y1==0);positive=(y0>0)&(y1>0)
    if np.any(~(both_zero|positive)):raise ResultError('PSD','log-log integration needs positive endpoints or a wholly zero segment')
    result=np.zeros_like(y0,dtype=float)
    if not positive.any():return result
    a=y0[positive];b=y1[positive]
    with np.errstate(over='ignore'):
        relative=(f1-f0)/f0;ratio=(b-a)/a
    width=np.log1p(relative) if np.isfinite(relative) else np.log(f1)-np.log(f0)
    with np.errstate(divide='ignore'):difference=np.log1p(ratio)
    difference=np.where(np.isfinite(difference),difference,np.log(b)-np.log(a));t=difference+width
    log_exprel=np.empty_like(t);near=abs(t)<1e-6;high=t>50;low=t<-50;middle=~(near|high|low)
    log_exprel[near]=t[near]/2+t[near]**2/24
    log_exprel[high]=t[high]-np.log(t[high]);log_exprel[low]=-np.log(-t[low])
    log_exprel[middle]=np.log(np.expm1(t[middle])/t[middle])
    with np.errstate(over='ignore'):result[positive]=np.exp(np.log(a)+np.log(f0)+np.log(width)+log_exprel)
    return result


def integrate_psd(frequencies,density,*,frequency_unit='Hz',density_unit=None,response_unit='unknown',
                  method='linear',cumulative=True,allow_partial=False):
    """Frequency is axis 0; every trailing row/component dimension is preserved."""
    x=frequency_axis(frequencies);y=np.asarray(density)
    if y.ndim<1 or y.shape[0]!=len(x) or y.dtype.kind not in 'fiu':raise ResultError('PSD','auto PSD must be a real numeric array with frequency on axis 0; complex cross spectra require response_psd')
    if method not in ('linear','loglog'):raise ResultError('PSD','integration method must be linear or loglog')
    tail=y.shape[1:];rows=int(np.prod(tail,dtype=np.int64)) if tail else 1
    require_memory((y.size*16 if cumulative else 0)+rows*160+len(x)*16,label='PSD RMS integration')
    factor,density_unit=_integration_units(frequency_unit,density_unit,response_unit)
    area=np.zeros(tail,dtype=float);compensation=np.zeros(tail,dtype=float);coverage=np.ones(tail,dtype=bool);missing=np.zeros(tail,dtype=np.int64)
    accumulated=np.empty(y.shape,dtype=float) if cumulative else None
    previous=None
    for i in range(len(x)):
        current=np.asarray(y[i],dtype=float);valid=np.isfinite(current)
        if np.any(current[valid]<0):raise ResultError('PSD',f'negative auto PSD at frequency row {i}; input values were not clipped')
        if np.isinf(current).any():raise ResultError('PSD',f'infinite PSD at frequency row {i}')
        if not allow_partial and not valid.all():raise ResultError('COVERAGE',f'missing PSD samples at frequency row {i}; no result rows were discarded or filled with zero')
        coverage&=valid;missing+=~valid
        if i:
            pair=np.isfinite(previous)&valid&coverage
            with np.errstate(over='ignore',invalid='ignore'):
                if method=='linear':increment=(previous*.5+current*.5)*(x[i]-x[i-1])*factor
                else:
                    increment=np.zeros(tail,dtype=float)
                    increment[pair]=_log_segment(x[i-1],x[i],previous[pair],current[pair])*factor
            if not np.isfinite(increment[pair]).all():raise ResultError('PRECISION','integrated mean square exceeds finite numeric range')
            correction=np.where(pair,increment,0.)-compensation;total=area+correction;compensation=(total-area)-correction;area=total
            if not np.isfinite(area[coverage]).all():raise ResultError('PRECISION','accumulated mean square exceeds finite numeric range')
        if accumulated is not None:accumulated[i]=np.where(coverage,np.sqrt(area),np.nan)
        previous=current
    final_area=np.where(coverage,area,np.nan);rms=np.where(coverage,np.sqrt(area),np.nan)
    return PSDIntegral(_immutable(x),_immutable(rms),_immutable(final_area),_immutable(accumulated) if accumulated is not None else None,
        _immutable(coverage),_immutable(missing),frequency_unit,density_unit,response_unit,method)


def interpolate_psd(frequencies,values,query,*,xaxis='log',yaxis='log',extrapolation='constant',jump='axis'):
    """TABRND-style two-axis interpolation; all modes and extrapolation are explicit.

    Defaults reproduce the original log-log interpolation with constant ends.
    A public TABRND1 adapter must pass its declared axes and FLAT policy.
    """
    x=np.asarray(frequencies,float);y=np.asarray(values,float);q=np.asarray(query,float)
    if x.ndim!=1 or y.shape!=x.shape or len(x)<2 or not np.isfinite(x).all() or not np.isfinite(y).all() or not np.isfinite(q).all():raise ResultError('PSD','finite equal-length PSD table samples and query frequencies are required')
    if np.any(y<0):raise ResultError('PSD','a source auto PSD table cannot contain negative values')
    if np.all(np.diff(x)<=0):x=x[::-1];y=y[::-1]
    if np.any(np.diff(x)<0) or x[0]==x[1] or x[-1]==x[-2]:raise ResultError('FREQUENCY','PSD table frequencies must be monotonic, without endpoint jumps')
    if xaxis.lower() not in ('linear','log') or yaxis.lower() not in ('linear','log'):raise ResultError('PSD','interpolation axes must be linear or log')
    if extrapolation not in ('constant','linear','error'):raise ResultError('PSD','declare constant, linear or error extrapolation')
    if jump not in ('axis','arithmetic','last'):raise ResultError('PSD','declare axis, arithmetic or last-value jump policy')
    if xaxis.lower()=='log' and (np.any(x<=0) or np.any(q<=0)):raise ResultError('FREQUENCY','log frequency interpolation requires positive coordinates')
    if yaxis.lower()=='log' and np.any(y<=0):raise ResultError('PSD','log PSD interpolation requires positive values')
    outside=(q<x[0])|(q>x[-1])
    if extrapolation=='error' and outside.any():raise ResultError('FREQUENCY','the requested response band is outside the input PSD table')
    tx=np.log(x) if xaxis.lower()=='log' else x;ty=np.log(y) if yaxis.lower()=='log' else y;tq=np.log(q) if xaxis.lower()=='log' else q
    result=np.interp(tq,tx,ty)
    if yaxis.lower()=='log':result=np.exp(result)
    # MSC TABRND1 uses the ordinate-axis mean at a jump (geometric for LOG).
    # Arithmetic and original numpy last-value behavior remain explicit modes.
    unique,starts,counts=np.unique(x,return_index=True,return_counts=True)
    for point,start,count in zip(unique[counts>1],starts[counts>1],counts[counts>1]):
        value=y[start+count-1] if jump=='last' else np.exp(np.mean(np.log(y[start:start+count]))) if jump=='axis' and yaxis.lower()=='log' else np.mean(y[start:start+count])
        result=np.where(q==point,value,result)
    if extrapolation=='linear':
        result=np.where(q<x[0],y[0]+(q-x[0])*(y[1]-y[0])/(x[1]-x[0]),result)
        result=np.where(q>x[-1],y[-1]+(q-x[-1])*(y[-1]-y[-2])/(x[-1]-x[-2]),result)
    if not np.isfinite(result).all() or np.any(result<0):raise ResultError('PSD','interpolation/extrapolation produced an invalid auto PSD')
    return _immutable(result)


def _hermitian_psd(matrix,label):
    matrix=np.asarray(matrix)
    if matrix.ndim!=3 or matrix.shape[1]!=matrix.shape[2] or matrix.dtype.kind not in 'fci' or not np.isfinite(matrix).all():raise ResultError('PSD',f'{label} needs finite F×K×K covariance matrices')
    require_memory(matrix.size*64,label='Spectral covariance validation')
    matrix=matrix.astype(np.result_type(matrix.dtype,np.float64),copy=False)
    if np.any(np.diagonal(matrix,axis1=1,axis2=2).real<0):raise ResultError('PSD',f'{label} contains negative auto spectral density')
    scale=np.maximum(np.max(abs(matrix.real),axis=(1,2)),np.max(abs(matrix.imag),axis=(1,2))) if np.iscomplexobj(matrix) else np.max(abs(matrix),axis=(1,2))
    scaled=matrix/np.where(scale>0,scale,1)[:,None,None]
    if not np.allclose(scaled,scaled.conj().transpose(0,2,1),rtol=1e-12,atol=1e-13):raise ResultError('PSD',f'{label} is not Hermitian')
    eigenvalues=np.linalg.eigvalsh(scaled)
    if np.any(eigenvalues < -1e-12):raise ResultError('PSD',f'{label} is not positive semidefinite')
    return matrix


def response_psd(responses,load_psd,*,quadratic=None):
    """H[F,row,component,load] and load covariance S[F,load,load].

    Returns auto PSD per component, or H* Q H for a specified physical
    component quadratic form. Complex phase and cross-load correlations remain
    in the contraction. Component PSD alone cannot recover these correlations.
    """
    h=np.asarray(responses);s=_hermitian_psd(load_psd,'Load PSD')
    if h.ndim!=4 or h.shape[0]!=len(s) or h.shape[-1]!=s.shape[-1] or h.dtype.kind not in 'fci' or not np.isfinite(h).all():raise ResultError('SHAPE','finite frequency-response data must have F×row×component×load dimensions matching the load PSD')
    require_memory(h.size*32+h.shape[0]*h.shape[1]*h.shape[2]*32,label='Random response PSD')
    h=h.astype(np.result_type(h.dtype,np.float64),copy=False)
    with np.errstate(over='ignore',invalid='ignore'):
        if quadratic is None:power=np.einsum('fnci,fij,fncj->fnc',h,s,h.conj(),optimize=True)
        else:
            q=np.asarray(quadratic,float)
            if q.shape!=(h.shape[2],h.shape[2]) or not np.isfinite(q).all() or not np.allclose(q,q.T):raise ResultError('PSD','the component quadratic form must be finite and symmetric')
            if np.linalg.eigvalsh(q).min() < -1e-12:raise ResultError('PSD','the component quadratic form must be positive semidefinite')
            power=np.einsum('fnci,fij,cd,fndj->fn',h,s,q,h.conj(),optimize=True)
    if not np.isfinite(power).all():raise ResultError('PRECISION','response PSD exceeds finite numeric range')
    scale=np.max(abs(power),initial=0.)
    if np.iscomplexobj(power) and np.max(abs(power.imag),initial=0.)>max(scale,np.finfo(float).tiny)*1e-12:raise ResultError('PSD','an auto-response PSD has a nonzero imaginary part')
    real=power.real
    if np.min(real,initial=0.) < -max(scale,np.finfo(float).tiny)*1e-12:raise ResultError('PSD','response PSD became negative')
    # Only contraction roundoff is removed; supplied negative PSD is rejected.
    return _immutable(np.maximum(real,0.))


def von_mises_quadratic(components):
    aliases={'oxx':'xx','oyy':'yy','ozz':'zz','txy':'xy','tyz':'yz','txz':'zx','xz':'zx'}
    names=tuple(aliases.get(str(name).lower(),str(name).lower()) for name in components)
    if len(set(names))!=len(names):raise ResultError('COMPONENTS','duplicate stress components')
    if set(names) not in ({'xx','yy','xy'},{'xx','yy','zz','xy','yz','zx'}):raise ResultError('COMPONENTS','von Mises RMS needs declared plane-stress or full 3D stress components; unrelated columns are not shear stresses')
    matrix=np.zeros((len(names),len(names)))
    for i,name in enumerate(names):
        matrix[i,i]=1. if name in ('xx','yy','zz') else 3.
        if name in ('xx','yy','zz'):
            for j,other in enumerate(names):
                if i!=j and other in ('xx','yy','zz'):matrix[i,j]=-.5
    return _immutable(matrix)


def diagonal_load_psd(values):
    values=np.asarray(values)
    if values.ndim!=2 or values.dtype.kind not in 'fiu' or not np.isfinite(values).all() or np.any(values<0):raise ResultError('PSD','uncorrelated load PSD needs finite nonnegative F×load values')
    require_memory(values.shape[0]*values.shape[1]**2*8,label='Load spectral matrix')
    matrix=np.zeros((len(values),values.shape[1],values.shape[1]),float);indices=np.arange(values.shape[1]);matrix[:,indices,indices]=values
    return _immutable(matrix)


@dataclass(frozen=True)
class RandomResponse:
    identities: np.ndarray
    components: tuple
    component_psd: np.ndarray
    component_integral: PSDIntegral
    quadratic_integral: object


def random_response_rms(frequencies,responses,load_psd,identities,components,*,quadratic=None,
                        frequency_unit='Hz',response_unit='unknown',cumulative=True,allow_partial=False):
    """Preserve every native row and calculate correlated physical responses.

    In partial mode an incomplete FRF row remains unknown across its whole band.
    Missing responses are never treated as zero transfer functions.
    """
    x=frequency_axis(frequencies);h=np.asarray(responses);ids=np.asarray(identities)
    if h.ndim!=4 or h.shape[0]!=len(x) or ids.ndim!=2 or ids.dtype.kind not in 'iu' or len(ids)!=h.shape[1] or len(components)!=h.shape[2]:raise ResultError('SHAPE','native identities, components and frequency-response dimensions must agree')
    require_memory(h.size*48+h.shape[0]*h.shape[1]*h.shape[2]*64,label='Random RMS result')
    valid=np.isfinite(h).all(axis=(0,2,3))
    if not valid.all() and not allow_partial:raise ResultError('COVERAGE','frequency-response rows are incomplete; no transfer functions were filled with zero')
    density=np.full(h.shape[:3],np.nan);quadratic_density=np.full(h.shape[:2],np.nan) if quadratic is not None else None
    if valid.any():
        density[:,valid]=response_psd(h[:,valid],load_psd)
        if quadratic is not None:quadratic_density[:,valid]=response_psd(h[:,valid],load_psd,quadratic=quadratic)
    else:_hermitian_psd(load_psd,'Load PSD')
    component=integrate_psd(x,density,frequency_unit=frequency_unit,response_unit=response_unit,cumulative=cumulative,allow_partial=allow_partial)
    equivalent=None if quadratic is None else integrate_psd(x,quadratic_density,frequency_unit=frequency_unit,response_unit=response_unit,cumulative=cumulative,allow_partial=allow_partial)
    return RandomResponse(_immutable(ids),tuple(components),_immutable(density),component,equivalent)


def load_spectral_matrix(frequencies,load_ids,randps,tables,*,set_id):
    """RANDPS records and TABRND1 definitions, detached from any reader.

    Each record has sid,j,k,x,y,tid. Tables contain frequency,value,xaxis,yaxis,
    and extrapolation (linear/constant). Cross-load terms remain complex.
    """
    x=frequency_axis(frequencies);loads=tuple(map(int,load_ids))
    if not loads or len(set(loads))!=len(loads):raise ResultError('IDS','load case IDs must be nonempty and unique')
    require_memory(len(x)*len(loads)**2*32,label='RANDPS spectral matrix')
    indices={value:i for i,value in enumerate(loads)};matrix=np.zeros((len(x),len(loads),len(loads)),complex);found=False
    for record in randps:
        if int(record['sid'])!=int(set_id):continue
        found=True;j,k=int(record['j']),int(record['k']);real,imag=float(record['x']),float(record['y']);tid=int(record['tid'])
        if j not in indices or k not in indices:raise ResultError('IDS',f'RANDPS refers to unavailable response case {j}/{k}')
        if k<j or (j==k and imag!=0) or not np.isfinite([real,imag]).all():raise ResultError('PSD','RANDPS requires K >= J, finite X/Y, and Y=0 for auto spectra')
        if tid==0:shape=np.ones(len(x))
        else:
            table=tables.get(tid)
            if table is None:raise ResultError('PSD',f'RANDPS table {tid} is undefined')
            shape=gust_psd(x,table['psd_type'],table['LU'],table['WG']) if table.get('type')=='TABRNDG' else interpolate_psd(table['frequency'],table['value'],x,xaxis=table.get('xaxis','linear'),yaxis=table.get('yaxis','linear'),extrapolation=table.get('extrapolation','linear'),jump=table.get('jump','axis'))
        i,l=indices[j],indices[k];entry=(real+1j*imag)*shape;matrix[:,i,l]+=entry
        if i!=l:matrix[:,l,i]+=entry.conj()
    if not found:raise ResultError('PSD',f'RANDPS set {set_id} is undefined')
    return _immutable(_hermitian_psd(matrix,'RANDPS spectral matrix'))


@dataclass(frozen=True)
class NativeRMS:
    frame: object
    table: object
    frequencies: np.ndarray
    cumulative_rms: object
    coverage: np.ndarray
    missing_samples: np.ndarray
    field_names: tuple


def integrate_native_psd(source,table_name,*,case_key=None,method='linear',cumulative=True,allow_partial=False):
    """Integrate one native OP2 PSD table with all row identities and columns.

    No tensor-equivalent RMS is inferred from component auto spectra. That
    calculation requires the complex component correlations in an FRF model.
    """
    from dataclasses import replace
    from .contracts import Provenance,ResultField,ResultTable
    from .op2 import _native_rows,_step_key,_NODAL
    if not table_name.startswith('psd.'):raise ResultError('PSD','select a native PSD table; RMS/CRM and harmonic magnitudes are not PSD')
    candidates=[entry for entry in source.tables if entry[0]==table_name and (case_key is None or str(entry[1])==str(case_key))]
    if len(candidates)!=1:raise ResultError('CASE','select one unambiguous native PSD case')
    name,key,case,identity=candidates[0];data=np.asarray(case.data);frequency=frequency_axis(case._times)
    if np.iscomplexobj(data):raise ResultError('PSD','complex native cross spectra cannot be integrated as auto PSD')
    for receipt in (source.provenance,*source.dependencies):
        if Provenance.of(receipt.path,receipt.reader,receipt.reader_version).sha256!=receipt.sha256:raise ResultError('SOURCE_CHANGED','a spectral input changed after loading')
    first=source.keys.index(_step_key(case,0));frame=source.frame(first)
    table=next(t for t in frame.tables.values() if t.metadata['native_table']==name and t.metadata['native_case_key']==str(key))
    identities=table.identities
    for step in range(len(frequency)):
        if not np.array_equal(_native_rows(case,step)[0],identities):raise ResultError('IDS','native spectral identities change across frequency; no rows were reordered or discarded')
    response_units=table.metadata.get('response_units',('unknown',)*data.shape[-1]);frequency_unit=table.metadata.get('frequency_unit','unknown')
    if frequency_unit=='unknown':response_units=('unknown',)*data.shape[-1]
    require_memory(data.size*(40 if cumulative else 8)+data.shape[1]*data.shape[2]*64,label='Native PSD RMS tables')
    results=[integrate_psd(frequency,data[:,:,column],frequency_unit=frequency_unit,density_unit=table.component_units[column],response_unit=response_units[column],method=method,cumulative=cumulative,allow_partial=allow_partial) for column in range(data.shape[-1])]
    rms=np.column_stack([result.rms for result in results]);coverage=np.column_stack([result.coverage for result in results]);missing=np.column_stack([result.missing_samples for result in results])
    curve=np.stack([result.cumulative_rms for result in results],axis=-1) if cumulative else None
    label=table.name+' · integrated RMS';metadata={**dict(table.metadata),'value_form':'rms','statistic':'integrated_rms','method':method,'source_table':table.name,'frequency_band':(float(frequency[0]),float(frequency[-1])),'missing_samples':_immutable(missing)}
    output=ResultTable(label,identities,table.identity_columns,rms,table.components,response_units,metadata)
    fields=dict(frame.fields);field_names=[]
    def add(field):
        if field.name in fields:raise ResultError('FIELDS','derived RMS field already exists')
        fields[field.name]=field;field_names.append(field.name)
    if identity=='node_gridtype':
        native_ids=identities[:,0];values=np.full((len(frame.node_ids),data.shape[-1]),np.nan);lookup={int(v):i for i,v in enumerate(frame.node_ids)}
        for row,node in enumerate(native_ids):
            if int(node) in lookup:values[lookup[int(node)]]=rms[row]
        base=name[4:];basis='global' if all(source.cd[lookup[int(n)]]==0 for n in native_ids if int(n) in lookup) else 'nastran-output-coordinate'
        if base in _NODAL and values.shape[1]==6:
            title,quantity=_NODAL[base]
            add(ResultField(title+' · integrated RMS','node',values[:,:3],response_units[0],quantity,basis,('x','y','z'),value_form='rms'))
            add(ResultField(title+' rotation/moment · integrated RMS','node',values[:,3:],response_units[3],'unknown',basis,('x','y','z'),value_form='rms'))
        else:
            for column,header in enumerate(table.components):add(ResultField(label+' · '+header,'node',values[:,column],response_units[column],components=(header,),value_form='rms'))
    elif identity in ('element','element_node','element_layer'):
        lookup={int(v):i for i,v in enumerate(frame.element_ids)};ordinals={};slots={}
        for row,element in enumerate(identities[:,0]):
            element=int(element);ordinal=ordinals.get(element,0);ordinals[element]=ordinal+1
            values=slots.setdefault(ordinal,np.full((len(frame.element_ids),data.shape[-1]),np.nan))
            if element in lookup:values[lookup[element]]=rms[row]
        for ordinal,values in slots.items():
            for column,header in enumerate(table.components):add(ResultField(f'{label} · row {ordinal+1} · {header}','element',values[:,column],response_units[column],components=(header,),value_form='rms'))
    tables={**frame.tables,label:output};meta={**dict(frame.metadata),'random_rms':{'table':label,'frequency_band':metadata['frequency_band'],'method':method,'complete':bool(coverage.all()),'missing_samples':int(missing.sum())}}
    return NativeRMS(replace(frame,fields=fields,tables=tables,metadata=meta),output,_immutable(frequency),_immutable(curve) if curve is not None else None,_immutable(coverage),_immutable(missing),tuple(field_names))


def snapshot_random_input(geometry):
    """Detach the public BDF reader's RANDPS/TABRND1 data without load xref."""
    records=[];tables={};unresolved={}
    for entries in getattr(geometry,'dload_entries',{}).values():
        for entry in entries:
            if getattr(entry,'type','')=='RANDPS':records.append({key:getattr(entry,key) for key in ('sid','j','k','x','y','tid')})
    for tid,table in getattr(geometry,'random_tables',{}).items():
        if getattr(table,'type','')=='TABRND1':tables[int(tid)]={'frequency':_immutable(table.x),'value':_immutable(table.y),'xaxis':table.xaxis.lower(),'yaxis':table.yaxis.lower(),'extrapolation':'constant' if getattr(table,'flat',0)==1 else 'linear'}
        elif getattr(table,'type','')=='TABRNDG':tables[int(tid)]={'type':'TABRNDG','psd_type':table.psd_type,'LU':table.LU,'WG':table.WG}
        else:unresolved[int(tid)]=str(getattr(table,'type','unknown'))
    return {'randps':tuple(records),'tables':tables,'unresolved_tables':unresolved}


def native_frf_rms(source,table_name,*,set_id,interpolation='declared',cumulative=True,allow_partial=False):
    """Physical component and von Mises RMS from complex load-case responses.

    `declared` follows the BDF TABRND1 axes/extrapolation. `original-loglog`
    explicitly selects the observed BeidPrep log/log + constant-end behavior.
    Cross RANDPS terms are retained in either interpolation mode.
    """
    from dataclasses import replace
    from .contracts import Provenance,ResultTable,ResultField
    from .op2 import _native_rows,_step_key,_column_unit
    contract=source.random_input;records=[r for r in contract['randps'] if int(r['sid'])==int(set_id)]
    if not records:raise ResultError('PSD','the selected RANDPS set is unavailable in the paired geometry')
    if interpolation not in ('declared','original-loglog'):raise ResultError('PSD','declare the input PSD interpolation policy')
    loads=sorted({int(r[key]) for r in records for key in ('j','k')});cases=[]
    for load in loads:
        matches=[(key,case,identity) for name,key,case,identity in source.tables if name==table_name and int(case.isubcase)==load and int(case.analysis_code)==5]
        if len(matches)!=1:raise ResultError('CASE',f'load case {load} needs one complex harmonic response table {table_name}')
        cases.append(matches[0])
    key,first,identity=cases[0];frequencies=frequency_axis(first._times);identities,id_columns,_=_native_rows(first,0);headers=tuple(first.get_headers())
    if len(headers)!=first.data.shape[-1]:raise ResultError('COMPONENTS','frequency-response native columns have no established semantic contract')
    if table_name.startswith('stress.'):
        required=('oxx','oyy','ozz','txy','tyz','txz') if {'oxx','oyy','ozz','txy','tyz','txz'}<=set(headers) else ('oxx','oyy','txy')
        if not set(required)<=set(headers):raise ResultError('COMPONENTS','this stress table has no complete plane or solid physical stress components')
        columns=[headers.index(v) for v in required];quadratic=von_mises_quadratic(required)
    else:required=headers;columns=list(range(len(headers)));quadratic=None
    require_memory(len(frequencies)*len(identities)*len(columns)*len(loads)*64,label='Native correlated frequency response')
    response=[]
    for _,case,kind in cases:
        if kind!=identity or tuple(case.get_headers())!=headers or not np.array_equal(case._times,frequencies):raise ResultError('FREQUENCY','response cases need the same native frequency samples, identity kind and component order')
        if not np.iscomplexobj(case.data):raise ResultError('PSD','complex harmonic responses are required; real magnitudes are insufficient')
        for step in range(len(frequencies)):
            if not np.array_equal(_native_rows(case,step)[0],identities):raise ResultError('IDS','native response identities differ across cases/frequencies; no rows were discarded or silently reordered')
        response.append(case.data[:,:,columns])
    for receipt in (source.provenance,*source.dependencies):
        if Provenance.of(receipt.path,receipt.reader,receipt.reader_version).sha256!=receipt.sha256:raise ResultError('SOURCE_CHANGED','a random-response input changed after loading')
    tables=contract['tables']
    if interpolation=='original-loglog':tables={tid:{**table,'xaxis':'log','yaxis':'log','extrapolation':'constant','jump':'last'} for tid,table in tables.items()}
    covariance=load_spectral_matrix(frequencies,loads,records,tables,set_id=set_id)
    frequency_unit=f'1/({source.units["time"]})' if source.units.get('time','unknown')!='unknown' else 'unknown'
    # Arithmetic is in the native coherent frequency/load convention. Each
    # component retains its own physical unit, including rotational channels.
    result=random_response_rms(frequencies,np.stack(response,axis=-1),covariance,identities,required,quadratic=quadratic,frequency_unit=frequency_unit,response_unit='unknown',cumulative=cumulative,allow_partial=allow_partial)
    units=tuple(_column_unit(table_name,h,source.units) for h in required)
    rms=result.component_integral.rms;coverage=result.component_integral.coverage;missing=result.component_integral.missing_samples;curve=result.component_integral.cumulative_rms;names=tuple(required)
    if result.quadratic_integral is not None:
        rms=np.column_stack([rms,result.quadratic_integral.rms]);coverage=np.column_stack([coverage,result.quadratic_integral.coverage]);missing=np.column_stack([missing,result.quadratic_integral.missing_samples]);names+=('von_mises_rms',);units+=(units[0],)
        if cumulative:curve=np.concatenate([curve,result.quadratic_integral.cumulative_rms[:,:,None]],axis=2)
    elif table_name in ('accelerations','velocities','displacements') and names[:3]==('t1','t2','t3'):
        magnitude=np.hypot.reduce(result.component_integral.rms[:,:3],axis=1);rms=np.column_stack([rms,magnitude])
        coverage=np.column_stack([coverage,result.component_integral.coverage[:,:3].all(axis=1)]);missing=np.column_stack([missing,result.component_integral.missing_samples[:,:3].sum(axis=1)])
        names+=('translation_rss_rms',);units+=(units[0],)
        if cumulative:curve=np.concatenate([curve,np.hypot.reduce(curve[:,:,:3],axis=2)[:,:,None]],axis=2)
    if frequency_unit=='unknown':units=('unknown',)*len(names)
    frame=source.frame(source.keys.index(_step_key(first,0)));label=f'{table_name} · RANDPS {int(set_id)} RMS'
    metadata={'value_form':'rms','statistic':'frf_rms','source_table':table_name,'set_id':int(set_id),'load_cases':tuple(loads),'interpolation':interpolation,'method':'linear','frequency_unit':frequency_unit,'frequency_band':(float(frequencies[0]),float(frequencies[-1])),'missing_samples':_immutable(missing)}
    table=ResultTable(label,identities,id_columns,rms,names,units,metadata);fields=dict(frame.fields);created=[]
    association='node' if identity=='node_gridtype' else 'element' if identity in ('element','element_node','element_layer') else None
    if association:
        native=frame.node_ids if association=='node' else frame.element_ids;lookup={int(value):i for i,value in enumerate(native)};ordinals={};slots={}
        for row,value in enumerate(identities[:,0]):
            value=int(value);ordinal=ordinals.get(value,0);ordinals[value]=ordinal+1
            values=slots.setdefault(ordinal,np.full((len(native),len(names)),np.nan))
            if value in lookup:values[lookup[value]]=rms[row]
        for ordinal,values in slots.items():
            for column,name in enumerate(names):
                field_name=f'{label} · row {ordinal+1} · {name}';fields[field_name]=ResultField(field_name,association,values[:,column],units[column],'stress' if quadratic is not None else 'unknown',components=(name,),value_form='rms');created.append(field_name)
        if association=='element':
            envelope=np.full((len(native),len(names)),np.nan);governing=np.full(envelope.shape,-1,dtype=np.int64)
            for value,target in lookup.items():
                rows=np.flatnonzero(identities[:,0]==value)
                if not len(rows):continue
                known=np.isfinite(rms[rows]).all(axis=0)
                for column in np.flatnonzero(known):
                    row=rows[np.argmax(rms[rows,column])];envelope[target,column]=rms[row,column];governing[target,column]=row
            for column,name in enumerate(names):
                field_name=f'{label} · element maximum · {name}';fields[field_name]=ResultField(field_name,'element',envelope[:,column],units[column],'stress' if quadratic is not None else 'unknown',components=(name,),value_form='rms');created.append(field_name)
            metadata['element_envelope']={'element_ids':_immutable(native),'governing_native_rows':_immutable(governing),'curve_policy':'the fixed row governing the final RMS, not an envelope changing with frequency'}
    return NativeRMS(replace(frame,fields=fields,tables={**frame.tables,label:table},metadata={**frame.metadata,'random_rms':metadata}),table,_immutable(frequencies),_immutable(curve) if curve is not None else None,_immutable(coverage),_immutable(missing),tuple(created))


def gust_psd(frequencies,psd_type,lu,wg):
    """Public TABRNDG von Karman/Dryden spectrum in cycles per native time."""
    frequency=np.asarray(frequencies,float);lu=float(lu);wg=float(wg)
    if psd_type not in (1,2) or not np.isfinite([lu,wg]).all() or lu<=0 or wg<0 or not np.isfinite(frequency).all() or np.any(frequency<0):raise ResultError('PSD','TABRNDG requires TYPE 1/2, positive L/U, nonnegative WG and frequencies')
    if wg==0:return _immutable(np.zeros_like(frequency))
    p,k=(1/3,1.339) if psd_type==1 else (.5,1.)
    with np.errstate(divide='ignore',over='ignore'):
        log_square=2*(np.log(frequency)+np.log(2*np.pi)+np.log(lu)+np.log(k))
        logarithm=np.log(2)+2*np.log(wg)+np.log(lu)+np.logaddexp(0,np.log(2*(p+1))+log_square)-(p+1.5)*np.logaddexp(0,log_square)
        result=np.exp(logarithm)
    if not np.isfinite(result).all():raise ResultError('PRECISION','TABRNDG spectral density exceeds finite numeric range')
    return _immutable(result)
