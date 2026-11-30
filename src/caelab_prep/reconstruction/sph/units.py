"""Explicit SI to model-unit conversion for particle input."""
from dataclasses import dataclass

MASS={'kg':1.,'g':1e-3,'mg':1e-6,'Mg':1e3,'t':1e3,'ton':1e3,'lb':.45359237}
LENGTH={'m':1.,'mm':1e-3,'cm':1e-2,'dm':.1,'km':1e3,'um':1e-6,'mum':1e-6,'in':.0254,'ft':.3048}
TIME={'s':1.,'ms':1e-3,'us':1e-6,'mus':1e-6,'min':60.,'h':3600.}

@dataclass(frozen=True)
class Units:
    mass_name:str='kg'
    length_name:str='mm'
    time_name:str='ms'
    def __post_init__(self):
        for name,table in ((self.mass_name,MASS),(self.length_name,LENGTH),(self.time_name,TIME)):
            if name not in table:raise ValueError(f'Unknown work unit: {name}')
    @property
    def m(self):return MASS[self.mass_name]
    @property
    def L(self):return LENGTH[self.length_name]
    @property
    def t(self):return TIME[self.time_name]
    def mass(self,kg):return kg/self.m
    def length(self,m):return m/self.L
    def density(self,kg_m3):return kg_m3*self.L**3/self.m
    def velocity(self,m_s):return m_s*self.t/self.L
    def pressure(self,pa):return pa*self.L*self.t**2/self.m
    def kinematic_viscosity(self,m2_s):return m2_s*self.t/self.L**2
    def length_to_mm(self,value):return value*self.L*1000
    def label(self):return ', '.join((self.mass_name,self.length_name,self.time_name))
