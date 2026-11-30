"""Measured 0/45/90 hardening with continuous stress-direction interpolation.

Equivalent plastic strain and stress remain work conjugate under Hill flow.
Only supplied measurements enter this law; predicted directional curves do not.
"""
from dataclasses import dataclass
import numpy as np
from .curves import StressStrain,HardeningCurve
from .mechanics import stress_tensor


def direction_measure(stress):
    s=np.asarray(stress,float)
    stress_tensor(s)
    denominator=s[...,0]**2+s[...,1]**2+2*s[...,3]**2
    return np.divide(s[...,0]**2-s[...,1]**2,denominator,out=np.zeros_like(denominator),where=denominator>0)


def _law(curve,modulus,ratio):
    if not isinstance(curve,StressStrain) or not np.isfinite([modulus,ratio]).all() or modulus<=0 or ratio<=0:
        raise ValueError('Each direction needs a measured curve, positive modulus and yield ratio')
    plastic=ratio*np.maximum.accumulate(np.maximum(curve.strain-curve.stress/modulus,0))
    stress=curve.stress/ratio
    unique=np.unique(plastic)
    levels=np.array([stress[plastic==p].max() for p in unique])
    return unique,np.maximum.accumulate(levels)


def trimmed_master(curve,modulus):
    """One measured 0-degree curve with the shared 1e-4 plastic onset."""
    p,h=_law(curve,modulus,1.)
    onset=float(np.interp(1e-4,p,h))
    offset=float(np.interp(onset,h,p))
    remaining=p>offset
    p=np.r_[0.,p[remaining]-offset]
    h=np.r_[onset,np.maximum(h[remaining],onset)]
    keep=np.r_[True,np.diff(h)>1e-9]
    p,h=p[keep],h[keep]
    return HardeningCurve(StressStrain(np.r_[0.,h/modulus+p],np.r_[0.,h],curve.name+' common onset'),modulus)


@dataclass(frozen=True)
class DirectionalHardening:
    grid: np.ndarray
    h: np.ndarray
    modulus: float
    ends: np.ndarray
    source: str='measured 0/45/90'

    def __post_init__(self):
        grid=np.array(self.grid,float,copy=True);h=np.array(self.h,float,copy=True);ends=np.array(self.ends,float,copy=True)
        if grid.ndim!=1 or len(grid)<2 or grid[0]!=0 or np.any(np.diff(grid)<=0) or not np.isfinite(grid).all():
            raise ValueError('Equivalent plastic grid must start at zero and strictly increase')
        if h.shape!=(3,len(grid)) or not np.isfinite(h).all() or np.any(h<=0) or np.any(np.diff(h,axis=1)<-1e-9):
            raise ValueError('Three finite nondecreasing positive hardening laws are required')
        if not np.isfinite(self.modulus) or self.modulus<=0 or ends.shape!=(3,) or not np.isfinite(ends).all() or np.any(ends<=0) or np.any(ends>grid[-1]+1e-12):
            raise ValueError('Positive modulus and directional data endpoints are required')
        for name,a in [('grid',grid),('h',h),('ends',ends)]:
            a.flags.writeable=False;object.__setattr__(self,name,a)

    @classmethod
    def from_measured(cls,curves,moduli,yield_ratios,*,source='measured 0/45/90'):
        if set(curves)!={0,45,90} or set(moduli)!={0,45,90}:
            raise ValueError('Directional hardening requires measured 0, 45 and 90 degree curves')
        ratios={0:1.,45:float(yield_ratios[45]),90:float(yield_ratios[90])}
        laws={a:_law(curves[a],moduli[a],ratios[a]) for a in (0,45,90)}
        onset=float(np.interp(1e-4,*laws[0]))
        shifted=[]
        for angle in (0,45,90):
            p,h=laws[angle]
            if h[-1]<onset:raise ValueError(f'{angle}-degree data do not reach the shared onset stress')
            offset=float(np.interp(onset,h,p))
            remaining=p>offset
            shifted.append((np.r_[0.,p[remaining]-offset],np.r_[onset,np.maximum(h[remaining],onset)]))
        ends=np.array([p[-1] for p,h in shifted])
        grid=np.unique(np.concatenate([p for p,h in shifted]))
        return cls(grid,np.array([np.interp(grid,p,h) for p,h in shifted]),float(moduli[0]),ends,source)

    def coefficients(self,direction,weight):
        x=np.clip(np.asarray(direction,float),-1,1);w=np.broadcast_to(np.asarray(weight,float),x.shape)
        if not np.isfinite(x).all() or not np.isfinite(w).all() or np.any(w<0) or np.any(w>1):
            raise ValueError('Finite direction and anisotropy carry-over weights in [0,1] are required')
        return np.stack([1-w+w*np.maximum(x,0),w*(1-np.abs(x)),w*np.maximum(-x,0)],axis=-1)

    def stress_at(self,coefficients,plastic):
        c=np.asarray(coefficients,float);p=np.asarray(plastic,float)
        return np.sum(c*np.stack([np.interp(p,self.grid,h) for h in self.h],axis=-1),axis=-1)

    def top(self,coefficients):return np.asarray(coefficients)@self.h[:,-1]
    def end_at(self,coefficients):return np.asarray(coefficients)@self.ends

    def slope_at(self,coefficients,plastic):
        p=np.asarray(plastic,float);index=np.clip(np.searchsorted(self.grid,p,side='right')-1,0,len(self.grid)-2)
        slopes=(self.h[:,index+1]-self.h[:,index])/(self.grid[index+1]-self.grid[index])
        return np.where(p>=self.grid[-1],0,np.sum(np.asarray(coefficients)*np.moveaxis(slopes,0,-1),axis=-1))

    def plastic_at(self,coefficients,stress):
        c=np.asarray(coefficients,float);s=np.asarray(stress,float)
        shape=np.broadcast_shapes(c.shape[:-1],s.shape)
        c=np.broadcast_to(c,shape+(3,)).reshape(-1,3);s=np.broadcast_to(s,shape).ravel()
        out=[]
        for weights,value in zip(c,s):
            h=weights@self.h
            if value<=h[0]:out.append(0.);continue
            if value>=h[-1]:out.append(self.grid[-1]);continue
            high=int(np.searchsorted(h,value,side='left'));low=high-1
            out.append(self.grid[low]+(self.grid[high]-self.grid[low])*(value-h[low])/(h[high]-h[low]))
        return np.array(out).reshape(shape)

    def master_curve(self):
        keep=np.r_[True,np.diff(self.h[0])>1e-9]
        h=self.h[0,keep];p=self.grid[keep]
        return HardeningCurve(StressStrain(np.r_[0.,h/self.modulus+p],np.r_[0.,h],self.source+' common onset'),self.modulus)

    def failure_strains(self,weights):
        w=np.atleast_1d(np.asarray(weights,float))
        if not np.isfinite(w).all() or np.any((w<0)|(w>1)):raise ValueError('Anisotropy weights must lie in [0,1]')
        return (1-w[:,None])*self.ends[0]+w[:,None]*self.ends

    def curve_at(self,coefficients):
        return _BlendedCurve(self,np.asarray(coefficients,float))

    def uniaxial_curve(self,angle,yield_ratio,modulus,*,weight=1.,end=None,scale=1.):
        if min(yield_ratio,modulus,scale)<=0:raise ValueError('Positive uniaxial scaling values are required')
        c=self.coefficients(np.cos(np.deg2rad(2*angle)),weight)
        stress=scale*yield_ratio*self.stress_at(c,self.grid)
        strain=stress/modulus+self.grid/yield_ratio
        strain=np.r_[0.,strain];stress=np.r_[0.,stress]
        if end is not None:
            if not np.isfinite(end) or end<=0:raise ValueError('A positive strain endpoint is required')
            at=np.searchsorted(strain,end)
            strain,stress=np.r_[strain[:at],end],np.r_[stress[:at],np.interp(end,strain,stress)]
        return strain,stress


@dataclass(frozen=True)
class _BlendedCurve:
    law: DirectionalHardening
    coefficients: np.ndarray
    @property
    def modulus(self):return self.law.modulus
    def plastic_table(self):return np.column_stack([self.law.grid,self.coefficients@self.law.h])
    def plastic_at_stress(self,stress):return self.law.plastic_at(self.coefficients,stress)
    def past_table(self,stress):return np.asarray(stress)>self.law.top(self.coefficients)*(1+1e-12)
