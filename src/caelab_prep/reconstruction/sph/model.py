"""Particle candidates carry units and mass independently of a GUI/document."""
from __future__ import annotations
from dataclasses import dataclass,field
import numpy as np
from .geometry import cell_volume,positive,vector
from .units import Units

@dataclass(frozen=True)
class ParticleCloud:
    points:np.ndarray
    spacing:float
    packing:str
    units:Units
    density_kg_m3:float
    mass_kg:float
    particle_mass:float
    geometric_volume:float
    velocity_m_s:tuple=(0.,0.,0.)
    metadata:dict=field(default_factory=dict)
    def __post_init__(self):
        p=np.array(self.points,dtype=float,copy=True)
        if p.ndim!=2 or p.shape[1]!=3 or not len(p) or not np.isfinite(p).all():raise ValueError('No finite particle cloud; decrease spacing or change the shape')
        p.setflags(write=False);object.__setattr__(self,'points',p)
        positive(self.spacing,'Spacing');positive(self.density_kg_m3,'Density');positive(self.mass_kg,'Mass');positive(self.particle_mass,'Particle mass')
        vector(self.velocity_m_s,'Velocity')
        if not np.isclose(self.particle_mass*len(p)*self.units.m,self.mass_kg,rtol=1e-12):raise ValueError('Particle and total mass disagree')
    @property
    def occupied_volume(self):return len(self.points)*cell_volume(self.spacing,self.packing)
    @property
    def effective_density_kg_m3(self):return self.mass_kg/(self.occupied_volume*self.units.L**3)


def make_cloud(points,spacing,packing,units,*,density_kg_m3=1000.,mass_kg=None,geometric_volume=0.,velocity_m_s=(0,0,0),metadata=None):
    p=np.asarray(points,float)
    if not len(p):raise ValueError('No particles fit at this spacing')
    volume=len(p)*cell_volume(spacing,packing)*units.L**3
    if mass_kg is None:mass_kg=positive(density_kg_m3,'Density')*volume
    else:
        positive(mass_kg,'Mass')
        if density_kg_m3 is None:density_kg_m3=mass_kg/volume
    return ParticleCloud(p,spacing,packing,units,float(density_kg_m3),float(mass_kg),units.mass(mass_kg)/len(p),float(geometric_volume),tuple(vector(velocity_m_s)),metadata or {})


def fill_relation(volume_m3,*,mass_kg=None,density_kg_m3=None,fraction=None):
    """Solve the third of mass, density and geometric fill-volume fraction."""
    positive(volume_m3,'Closed volume')
    if sum(x is not None for x in (mass_kg,density_kg_m3,fraction))!=2:raise ValueError('Specify exactly two of mass, density and fraction')
    if mass_kg is not None and (not np.isfinite(mass_kg) or mass_kg<0):raise ValueError('Mass must be nonnegative')
    if density_kg_m3 is not None:positive(density_kg_m3,'Density')
    if fraction is not None and (not np.isfinite(fraction) or not 0<=fraction<=1):raise ValueError('Fill fraction must be 0..1')
    if mass_kg is None:mass_kg=density_kg_m3*volume_m3*fraction
    elif fraction is None:fraction=mass_kg/(density_kg_m3*volume_m3)
    else:
        if fraction==0:raise ValueError('Density cannot be inferred from zero fill')
        density_kg_m3=mass_kg/(volume_m3*fraction)
    if fraction>1+1e-12:raise ValueError('Requested mass exceeds the closed volume at this density')
    return {'mass_kg':mass_kg,'density_kg_m3':density_kg_m3,'fraction':min(fraction,1.)}


def fill_cloud(tris,spacing,packing,units,*,direction=(0,0,1),solve_for='mass_kg',mass_kg=1.,density_kg_m3=1000.,fraction=1.,velocity_m_s=(0,0,0),check_cancelled=None):
    """Resolve mass/density against sampled cell volume, respecting whole lattice layers."""
    from .geometry import fill_closed,unit
    d=unit(direction);points,_,closed_volume=fill_closed(tris,spacing,packing,1.,d,check_cancelled=check_cancelled)
    if not len(points):raise ValueError('No particles fit in the closed surface')
    flat=np.asarray(tris).reshape(-1,3);projection=flat@d;lo,extent=float(projection.min()),float(np.ptp(projection))
    cell_m3=cell_volume(spacing,packing)*units.L**3
    if solve_for=='fraction':
        positive(mass_kg,'Mass');positive(density_kg_m3,'Density')
        target=mass_kg/(density_kg_m3*cell_m3)
        if target>len(points)+.5:raise ValueError('Requested mass exceeds the sampled closed volume at this density')
        levels,counts=np.unique(np.round(points@d,12),return_counts=True);counts=counts.cumsum()
        level=levels[int(np.argmin(np.abs(counts-target)))];fraction=float((level-lo)/extent)
    elif solve_for not in ('mass_kg','density_kg_m3'):raise ValueError('Unknown fill relation')
    if not np.isfinite(fraction) or not 0<=fraction<=1:raise ValueError('Fill fraction must be 0..1')
    points=points[points@d<=lo+extent*fraction+1e-9]
    if not len(points):raise ValueError('Fill height contains no particles')
    sampled_m3=len(points)*cell_m3
    if solve_for=='mass_kg':mass_kg=positive(density_kg_m3,'Density')*sampled_m3
    elif solve_for=='density_kg_m3':density_kg_m3=positive(mass_kg,'Mass')/sampled_m3
    return make_cloud(points,spacing,packing,units,density_kg_m3=density_kg_m3,mass_kg=mass_kg,
        geometric_volume=closed_volume,velocity_m_s=velocity_m_s,
        metadata={'fill_extent_fraction':fraction,'sampled_volume':sampled_m3/units.L**3,'relation_solved_for':solve_for,
                  'density_discretization_error':mass_kg/sampled_m3-density_kg_m3})
