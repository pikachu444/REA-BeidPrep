"""Exact native entity readouts and validated numeric callout formatting."""
from dataclasses import dataclass
import re
import string
import numpy as np
from .contracts import ResultError


def validate_number_format(template):
    if not isinstance(template,str) or len(template)>256:raise ResultError('FORMAT','enter one numeric format such as {:.4g}')
    try:
        fields=[(name,spec,conversion) for _,name,spec,conversion in string.Formatter().parse(template) if name is not None]
        if len(fields)!=1 or fields[0][0] not in {'','0'} or fields[0][2] is not None:raise ValueError()
        spec=fields[0][1]
        if '{' in spec or '}' in spec or any(int(n)>1000 for n in re.findall(r'\d+',spec)):raise ValueError()
        result=template.format(1.2345)
        if len(result)>2048:raise ValueError()
    except (ValueError,IndexError,KeyError,AttributeError):raise ResultError('FORMAT','enter one numeric format such as {:.4g} or {:.3e}') from None
    return template


def format_value(value,template='{:.4g}'):
    validate_number_format(template)
    if value is None:return 'not covered'
    if isinstance(value,(int,np.integer)):return str(int(value))
    if not np.isfinite(value):return 'NaN' if np.isnan(value) else ('+Inf' if value>0 else '-Inf')
    return template.format(float(value))


@dataclass(frozen=True)
class ProbeStyle:
    font_size:int=13
    number_format:str='{:.4g}'
    font_color:tuple=(.1,.1,.12)
    background_color:tuple=(1.,1.,1.)
    filled:bool=False
    box:bool=True
    show_id:bool=True

    def __post_init__(self):
        if type(self.font_size) is not int or not 8<=self.font_size<=40:raise ResultError('STYLE','font size must be 8..40')
        validate_number_format(self.number_format)
        for color in (self.font_color,self.background_color):
            value=np.asarray(color,float)
            if value.shape!=(3,) or not np.isfinite(value).all() or np.any((value<0)|(value>1)):raise ResultError('STYLE','RGB values must lie in [0,1]')
        if any(type(v) is not bool for v in (self.filled,self.box,self.show_id)):raise ResultError('STYLE','callout visibility settings must be boolean')


def entity_row(frame,kind,*,native_id=None,row=None,namespace=None):
    if kind not in {'node','element'}:raise ResultError('ENTITY','choose node or element')
    ids=frame.node_ids if kind=='node' else frame.element_ids;count=len(frame.points) if kind=='node' else len(frame.cells)
    if native_id is not None:
        if type(native_id) is not int or ids is None:raise ResultError('IDS','native integer IDs are unavailable for this entity')
        limits=np.iinfo(ids.dtype)
        if not limits.min<=native_id<=limits.max:raise ResultError('IDS','native identity is outside the stored integer range')
        matching=ids==np.asarray(native_id,dtype=ids.dtype)
        if kind=='element':
            if frame.element_id_coverage is not None:matching &= frame.element_id_coverage
            if namespace is not None:
                if namespace not in frame.element_namespace_names:raise ResultError('IDS','native element namespace is absent')
                matching &= frame.element_namespaces==frame.element_namespace_names.index(namespace)
        elif namespace is not None:raise ResultError('IDS','node lookup has no element namespace')
        matches=np.flatnonzero(matching)
        if len(matches)!=1:raise ResultError('IDS','native identity is absent or ambiguous')
        found=int(matches[0])
        if row is not None and row!=found:raise ResultError('IDS','picked row and native identity disagree')
        return found
    if type(row) is not int or not 0<=row<count:raise ResultError('IDS','a valid actual picked row is required')
    return row


def read_entity(frame,kind,*,native_id=None,row=None,namespace=None,display_points=None,include_values=True):
    row=entity_row(frame,kind,native_id=native_id,row=row,namespace=namespace);ids=frame.node_ids if kind=='node' else frame.element_ids
    native=(None if ids is None else int(ids[row])) if kind=='node' else frame.native_element_id(row)
    namespace=None if kind=='node' else frame.element_namespace(row)
    indices=[row] if kind=='node' else list(frame.cells[row])
    coordinates=frame.points[indices].mean(axis=0);points=frame.points if display_points is None else np.asarray(display_points,float)
    if points.shape!=frame.points.shape or not np.isfinite(points[indices]).all():raise ResultError('GEOMETRY','finite displayed coordinates must match the result')
    displayed=points[indices].mean(axis=0)
    if not np.isfinite(coordinates).all() or not np.isfinite(displayed).all():raise ResultError('PRECISION','entity position exceeds the numeric range')
    values=[]
    if include_values:
        for name,field in frame.fields.items():
            if field.association!=kind:continue
            for column,value in enumerate(field.values[row]):
                covered=bool(field.coverage[row]);raw=value.item()
                values.append({'field':name,'component':field.components[column] if field.components else str(column),'value':raw if covered else None,'native_value':raw,'unit':field.unit,'representation':field.value_form,'covered':covered,'basis':field.basis,'quantity':field.quantity})
    return {'kind':kind,'native_id':native,'native_namespace':namespace,'raw_native_id':None if ids is None else int(ids[row]),'row':row,'coordinates':tuple(map(float,coordinates)),'display_coordinates':tuple(map(float,displayed)),
            'length_unit':frame.length_unit,'cell_type':None if kind=='node' else int(frame.cell_types[row]),'part_id':None if kind=='node' or frame.part_ids is None else int(frame.part_ids[row]),
            'material_ids':() if kind=='node' else frame.element_material_ids(row),
            'values':values,'source':frame.provenance}
