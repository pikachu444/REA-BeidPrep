"""Fixed-column solver cards. Values are checked before any document mutation."""
import math
from ...radioss.modeling import real,integer,title

PROP_TYPES={'BEAM':{3,18},'TRUSS':{2},'SPRING':{4,8,13,23,25,32}}
PROP_NAMES={'BEAM':3,'INT_BEAM':18,'TRUSS':2,'SPRING':4,'SPR_GENE':8,'SPR_BEAM':13,'SPR_MAT':23,'SPR_AXI':25,'SPR_PRE':32}
SECTION_FIELDS={2:('area',),3:('area','iyy','izz','ixx'),4:('mass','k'),13:('mass','inertia','k_tens','k_shy','k_shz','k_tors','k_beny','k_benz')}


def i(value):return f'{0:10d}' if value==0 else integer(int(value))
def r(value):return real(float(value))
def block(keyword,*rows):return '\n'.join((keyword,*rows,''))

def number(value,name,*,zero=False):
    if value is None or isinstance(value,bool):raise ValueError(f'{name} is required')
    try:v=float(str(value).replace('D','e').replace('d','e'))
    except (TypeError,ValueError):raise ValueError(f'{name} must be a number') from None
    if not math.isfinite(v) or (v<0 if zero else v<=0):raise ValueError(f'{name} must be '+('nonnegative' if zero else 'positive'))
    return v


def dof_field(flags=(True,)*6):
    if len(flags)!=6 or any(v not in (True,False,0,1) for v in flags) or not any(flags):raise ValueError('Choose at least one of the six DOFs')
    bits=''.join('1' if v else '0' for v in flags)
    return '   '+bits[:3]+' '+bits[3:]


def property_rows(type_no,name,values):
    if type_no not in SECTION_FIELDS:raise ValueError('New properties support TYPE2, TYPE3, TYPE4 and TYPE13')
    v={key:number(values.get(key),key,zero=type_no==13 and key.startswith('k_')) for key in SECTION_FIELDS[type_no]}
    rows=[title(name)]
    if type_no==2:return rows+[r(v['area'])+r(0)]
    if type_no==3:return rows+[' '*10+i(0),r(0)*2,''.join(r(v[k]) for k in ('area','iyy','izz','ixx')),'   000 000'+i(0)]
    if type_no==4:return rows+[r(v['mass'])+' '*30+i(0)*3,r(v['k'])+r(0)*4,i(0)*5+' '*10+r(0)*2,r(0)*4]
    rows.append(r(v['mass'])+r(v['inertia'])+i(0)*6)
    for key in SECTION_FIELDS[13][2:]:rows.extend([r(v[key])+r(0)*4,i(0)*5+' '*10+r(0)*2,r(0)*4])
    return rows+[r(0)*3+i(0)]+[r(0)*4]*6


def material_rows(name,values):
    density=number(values.get('rho'),'Density');young=number(values.get('e'),'Young modulus')
    poisson=number(values.get('nu'),'Poisson ratio',zero=True)
    if poisson>=.5:raise ValueError('Poisson ratio must be below 0.5')
    return [title(name),r(density),r(young)+r(poisson)]


def element_row(kind,eid,nodes):
    if kind not in PROP_TYPES:raise ValueError('Choose BEAM, TRUSS or SPRING')
    if len(nodes)<2 or nodes[0]==nodes[1]:raise ValueError('Two distinct nodes are required')
    return i(eid)+i(nodes[0])+i(nodes[1])+(i(nodes[2] if len(nodes)>2 else 0) if kind=='BEAM' else '')


def group_block(gid,node_ids,name):
    ids=list(dict.fromkeys(map(int,node_ids)))
    if not ids:raise ValueError('A node group cannot be empty')
    return block(f'/GRNOD/NODE/{gid}',title(name),*[''.join(i(n) for n in ids[j:j+8]) for j in range(0,len(ids),8)])


def rbe2_rows(master,group,flags=(True,)*6,name='Rigid connector'):
    return [title(name),i(master)+dof_field(flags)+i(0)+i(group)+i(0)]


def rbe3_rows(reference,sets,flags=(True,)*6,name='Weighted connector',modification=2):
    if modification not in (0,1,2,3):raise ValueError('Invalid RBE3 weight policy')
    if not sets:raise ValueError('At least one independent set is required')
    rows=[title(name),i(reference)+dof_field(flags)+i(len(sets))+i(modification)]
    for group,weight,mask in sets:
        if number(weight,'Weight')<.001:raise ValueError('RBE3 weight must be at least 0.001')
        rows.append(r(weight)+dof_field(mask)+i(0)+i(group))
    return rows
