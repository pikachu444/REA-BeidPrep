"""Independent fixed-field Radioss SPH writer and atomic document admission."""
from __future__ import annotations
from pathlib import Path
import os,tempfile,math
import numpy as np
from ...cae_core import PrepError
from ...radioss.modeling import real,integer,title
from ..adoption import NativeIdAllocator,append_generated_cards
from .geometry import positive,vector
from .units import Units


def i(value):return f'{0:10d}' if value==0 else integer(int(value))
def r(value):return real(float(value))
def block(keyword,*lines):return '\n'.join((keyword,*lines,''))
def idlines(ids):return [''.join(i(v) for v in ids[start:start+10]) for start in range(0,len(ids),10)]


def document_units(session):
    values=session._model_resource(None).unit_context().get('global')
    if not values:raise ValueError('The model must declare mass, length and time work units')
    return Units(values['mass'],values['length'],values['time'])


def document_version(session):
    resource=session._model_resource(None)
    for card in resource.cards:
        if card.keyword.upper()=='/BEGIN' and len(card.data)>1:
            return int(resource.lines[card.data[1]][:10])
    raise ValueError('The model has no BEGIN version')


def allocate(allocator,count,existing_material=None):
    ids={ns:allocator.reserve(ns)[0] for ns in ('PART','PROP','GRNOD','INIVEL','SURF','INTER','TH','RWALL')}
    ids['MAT']=existing_material if existing_material is not None else allocator.reserve('MAT')[0]
    ids['NODE']=allocator.reserve('NODE',count)
    return ids


def build_cards(cloud,ids,*,name='SPH particles',version=2024,smoothing_length=0.,material='water',contact_parts=(),gap=None,wall_half=None):
    """Create particle, property, material, velocity and optional contact blocks.

    material='existing' references ids['MAT']; 'water' uses a polynomial EOS;
    'bird' uses published Gruneisen parameters. All masses/coordinates are model units.
    """
    if not 2019<=int(version)<=2026:raise ValueError('SPH native layouts support BEGIN 2019..2026')
    if contact_parts and wall_half is not None:raise ValueError('Choose either part contact or the rigid-wall fixture')
    if material not in ('water','bird','existing'):raise ValueError('Unknown SPH material mode')
    if len(ids['NODE'])!=len(cloud.points) or len(set(ids['NODE']))!=len(cloud.points):raise ValueError('Particle node IDs must be unique')
    if not math.isfinite(smoothing_length) or smoothing_length<0:raise ValueError('Smoothing length must be nonnegative')
    name=title(name);u=cloud.units;rho=u.density(cloud.density_kg_m3)
    texts=[block('/NODE',*(integer(int(n))+''.join(r(v) for v in xyz) for n,xyz in zip(ids['NODE'],cloud.points))),
        block(f"/PART/{ids['PART']}",name,i(ids['PROP'])+i(ids['MAT'])+i(0))]
    prop=[name,r(cloud.particle_mass)+r(0)+r(0)+r(0)+i(0)+i(0),i(0)+r(smoothing_length)+r(0)]
    if version>=2026:prop.append(r(0))
    texts += [block(f"/PROP/TYPE34/{ids['PROP']}",*prop),block(f"/SPHCEL/{ids['PART']}",*(integer(int(n)) for n in ids['NODE']))]
    if material!='existing':
        viscosity=1e-3/cloud.density_kg_m3 if material=='bird' else 1e-6
        pmin=-1e6 if material=='bird' else -1e5
        texts.append(block(f"/MAT/LAW6/{ids['MAT']}",name,r(rho),r(u.kinematic_viscosity(viscosity))+r(u.pressure(pmin))))
        if material=='bird':
            rows=[name,''.join(r(v) for v in (u.velocity(1438),1.92,0,0)),''.join(r(v) for v in (.1,0,0))]
            if version>=2025:rows.append(r(0)+r(0))
            texts.append(block(f"/EOS/GRUNEISEN/{ids['MAT']}",*rows))
        else:
            bulk=u.pressure(cloud.density_kg_m3*1483**2)
            texts.append(block(f"/EOS/POLYNOMIAL/{ids['MAT']}",name,''.join(r(v) for v in (0,bulk,3*bulk,5*bulk)),r(0)*4))
    velocity=np.asarray(cloud.velocity_m_s)*u.t/u.L
    if np.any(velocity) or contact_parts or wall_half is not None:
        texts.append(block(f"/GRNOD/PART/{ids['GRNOD']}",name,i(ids['PART'])))
    if np.any(velocity):
        lines=[name,''.join(r(v) for v in velocity)+i(ids['GRNOD'])+i(0)]
        if version>=2025:lines.append(r(0)+i(0))
        texts.append(block(f"/INIVEL/TRA/{ids['INIVEL']}",*lines))
    if contact_parts:
        contact_parts=list(map(int,contact_parts))
        if ids['PART'] in contact_parts:raise ValueError('Contact target must not include the generated particle part')
        gap=cloud.spacing/2 if gap is None else positive(gap,'Contact gap')
        texts.append(block(f"/SURF/PART/{ids['SURF']}",name,*idlines(contact_parts)))
        # Native TYPE7 field slots: initial group/surface IDs and Gapmin in row 4.
        rows=[name,i(ids['GRNOD'])+i(ids['SURF'])+i(0)*3+' '*10+i(0)*4,
            r(0)*3,r(0)*4+i(0)*2,r(0)*2+r(gap)+r(0)*2,
            '       000'+' '*20+i(0)+r(0)*3,i(0)*2+r(0)+i(0)*3+r(0)+i(0)]
        texts.append(block(f"/INTER/TYPE7/{ids['INTER']}",*rows))
        texts.append(block(f"/TH/INTER/{ids['TH']}",name,'DEF       ',i(ids['INTER'])))
    if wall_half is not None:
        half=positive(wall_half,'Wall half width')
        texts.append(block(f"/RWALL/PARAL/{ids['RWALL']}",name,i(0)*2+i(ids['GRNOD'])+i(0),r(0)+' '*20+r(0),
            r(-half)+r(-half)+r(0),r(half)+r(-half)+r(0),r(-half)+r(half)+r(0)))
        texts.append(block(f"/TH/RWALL/{ids['TH']}",name,'DEF       ',i(ids['RWALL'])))
    return texts


def adopt_cloud(session,cloud,*,name='SPH particles',expected_revision=None,expected_document_id=None,material_id=None,contact_parts=(),smoothing_length=0.,gap=None,wall_half=None):
    with session._lock:
        session._check_model_edit(expected_revision,expected_document_id)
        if document_units(session)!=cloud.units:raise PrepError('unit_mismatch','Particle and document units differ')
        existing=None
        if material_id is not None:existing=session._unique_card(material_id,'MAT')[2][1]
        for part in contact_parts:
            if len(session._native_matches('PART',int(part)))!=1:raise PrepError('invalid_contact_target',f'Part {part} must have one unambiguous definition')
        if cloud.metadata.get('nasa_case'):
            if cloud.units!=Units():raise ValueError('NASA case requires kg, mm, ms')
            if any(c.keyword.upper() not in ('/BEGIN','/END') for resource in session._deck_resources() for c in resource.cards):raise ValueError('NASA case requires an empty model')
        ids=allocate(NativeIdAllocator(session),len(cloud.points),existing)
        texts=build_cards(cloud,ids,name=name,version=document_version(session),smoothing_length=smoothing_length,
            material='existing' if existing else cloud.metadata.get('material','water'),contact_parts=contact_parts,gap=gap,wall_half=wall_half)
        result=append_generated_cards(session,texts,label='Create SPH particles',expected_revision=expected_revision)
        return {**result,'part_id':ids['PART'],'node_ids':ids['NODE'],'particle_count':len(cloud.points),'native_ids':ids}


def write_include(path,cloud,*,existing_material_id=None,**options):
    class IDs:
        def reserve(self,namespace,count=1):return list(range(1,count+1))
    if existing_material_id is not None:options['material']='existing'
    texts=build_cards(cloud,allocate(IDs(),len(cloud.points),existing_material_id),**options)
    return _atomic_text(path,''.join(texts))


def _atomic_text(path,text):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    fd,temp=tempfile.mkstemp(prefix='.sph-',dir=path.parent)
    try:
        with os.fdopen(fd,'w',encoding='latin1',newline='') as stream:
            stream.write(text);stream.flush();os.fsync(stream.fileno())
        os.replace(temp,path)
    finally:
        if os.path.exists(temp):os.unlink(temp)
    return path
