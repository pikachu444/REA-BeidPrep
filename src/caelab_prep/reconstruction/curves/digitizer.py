"""Affine coordinates from two linear reference points on each image axis."""
from __future__ import annotations
from dataclasses import dataclass
import math
from .data import CurveError,number

@dataclass(frozen=True)
class AxisReference:
    first:tuple[float,float]
    first_value:float
    second:tuple[float,float]
    second_value:float

    def __post_init__(self):
        for name in ("first","second"):
            value=getattr(self,name)
            if len(value)!=2:raise CurveError("An image reference requires two pixel coordinates")
            object.__setattr__(self,name,tuple(number(v) for v in value))
        object.__setattr__(self,"first_value",number(self.first_value));object.__setattr__(self,"second_value",number(self.second_value))
        if self.first_value==self.second_value:raise CurveError("The two reference values on an axis must differ")
        if self.first==self.second:raise CurveError("The two image reference points on an axis must differ")


@dataclass(frozen=True)
class LinearCalibration:
    x:AxisReference
    y:AxisReference

    def __post_init__(self):
        u=tuple((b-a)/(self.x.second_value-self.x.first_value) for a,b in zip(self.x.first,self.x.second))
        v=tuple((b-a)/(self.y.second_value-self.y.first_value) for a,b in zip(self.y.first,self.y.second))
        determinant=u[0]*v[1]-u[1]*v[0]
        if not math.isfinite(determinant) or abs(determinant)<=1e-10*math.hypot(*u)*math.hypot(*v):raise CurveError("The calibrated axes are parallel or numerically indistinguishable")
        object.__setattr__(self,"_x",(v[1]/determinant,-v[0]/determinant))
        object.__setattr__(self,"_y",(-u[1]/determinant,u[0]/determinant))

    def point(self,pixel):
        if len(pixel)!=2:raise CurveError("An image point requires two coordinates")
        pixel=tuple(number(v) for v in pixel)
        x=self.x.first_value+sum(a*(p-r) for a,p,r in zip(self._x,pixel,self.x.first))
        y=self.y.first_value+sum(a*(p-r) for a,p,r in zip(self._y,pixel,self.y.first))
        return number(x),number(y)

    def points(self,pixels):return tuple(self.point(p) for p in pixels)
