"""A four-boundary UV grid evaluated on unchanged original trim curves."""
from __future__ import annotations

import math
import numpy as np


class _CurveChain:
    def __init__(self,segments,scale):
        self.segments=segments
        weights=[np.linalg.norm((np.asarray(curve.Value(last).Coord())-curve.Value(first).Coord())/scale)
                 for curve,first,last in segments]
        if min(weights)<=1e-14:raise ValueError('A trim boundary has a degenerate parameter chord')
        self.lines=np.concatenate(([0.],np.cumsum(weights)/sum(weights)))
        self.lines[-1]=1.

    def reverse(self,scale):
        return _CurveChain([(curve,last,first) for curve,first,last in self.segments[::-1]],scale)

    def value(self,fraction):
        from OCC.Core.gp import gp_Pnt2d,gp_Vec2d
        index=min(len(self.segments)-1,int(np.searchsorted(self.lines,fraction,side='right')-1))
        curve,first,last=self.segments[index]
        lo,hi=self.lines[index:index+2]
        parameter=first+(last-first)*(fraction-lo)/(hi-lo)
        point=gp_Pnt2d();tangent=gp_Vec2d();curve.D1(float(parameter),point,tangent)
        return np.asarray(point.Coord()),np.asarray(tangent.Coord())*(last-first)/(hi-lo)


class OriginalTrimGrid:
    """Map a unit square to one four-sided original pcurve loop.

    Consecutive edges with the same UV direction form one boundary chain;
    each evaluated boundary point remains on its exact original pcurve.
    The Coons interpolation changes sampling coordinates, not CAD geometry.
    Holes, periodic seams, ambiguous sides, reversed mappings and anchors
    outside the original trim are rejected rather than filled or removed.
    """
    def __init__(self,face,tolerance=1e-7):
        from OCC.Core.BRep import BRep_Tool
        from OCC.Core.BRepTools import breptools,BRepTools_WireExplorer
        from OCC.Core.TopExp import TopExp_Explorer
        from OCC.Core.TopAbs import TopAbs_WIRE,TopAbs_REVERSED
        from OCC.Core.TopoDS import topods
        surface=BRep_Tool.Surface(face)
        if surface.IsUPeriodic() or surface.IsVPeriodic():raise ValueError('Original trim grid requires a nonperiodic source face')
        wires=[];iterator=TopExp_Explorer(face,TopAbs_WIRE)
        while iterator.More():wires.append(topods.Wire(iterator.Current()));iterator.Next()
        if len(wires)!=1:raise ValueError('Original trim grid requires one outer wire without holes')
        bounds=breptools.UVBounds(face);self.bounds=bounds
        scale=np.array([bounds[1]-bounds[0],bounds[3]-bounds[2]])
        if not np.isfinite(scale).all() or min(scale)<=0:raise ValueError('Original trim grid has invalid UV bounds')
        self.face=face;self.tolerance=tolerance;self.scale=scale
        groups=[];explorer=BRepTools_WireExplorer(wires[0],face)
        while explorer.More():
            edge=topods.Edge(explorer.Current());explorer.Next()
            curve,first,last=BRep_Tool.CurveOnSurface(edge,face)
            if curve is None:raise ValueError('Original trim edge has no pcurve')
            if edge.Orientation()==TopAbs_REVERSED:first,last=last,first
            start,end=(np.asarray(curve.Value(float(parameter)).Coord()) for parameter in (first,last))
            delta=(end-start)/scale;axis=int(np.argmax(np.abs(delta)));sign=1 if delta[axis]>0 else -1
            if abs(delta[axis])<=1e-14:raise ValueError('Original trim has a closed or degenerate side')
            key=axis,sign
            segment=(curve,first,last)
            if groups and groups[-1][0]==key:groups[-1][1].append(segment)
            else:groups.append((key,[segment]))
        if len(groups)>1 and groups[0][0]==groups[-1][0]:
            groups[0][1][:0]=groups.pop()[1]
        if len(groups)!=4 or {key for key,_ in groups}!={(0,-1),(0,1),(1,-1),(1,1)}:
            raise ValueError('Original trim does not form four unambiguous boundary chains')
        chains={0:[],1:[]}
        for (axis,sign),segments in groups:
            chain=_CurveChain(segments,scale)
            if sign<0:chain=chain.reverse(scale)
            chains[axis].append(chain)
        self.bottom,self.top=sorted(chains[0],key=lambda chain:chain.value(.5)[0][1])
        self.left,self.right=sorted(chains[1],key=lambda chain:chain.value(.5)[0][0])
        self.c00,self.c10=self.bottom.value(0.)[0],self.bottom.value(1.)[0]
        self.c01,self.c11=self.top.value(0.)[0],self.top.value(1.)[0]
        pairs=[(self.c00,self.left.value(0.)[0]),(self.c10,self.right.value(0.)[0]),
               (self.c01,self.left.value(1.)[0]),(self.c11,self.right.value(1.)[0])]
        if any(np.linalg.norm((a-b)/scale)>1e-9 for a,b in pairs):
            raise ValueError('Original trim pcurves do not share consistent UV corners')
        for chain in (self.bottom,self.top,self.left,self.right):
            for previous,current in zip(chain.segments[:-1],chain.segments[1:]):
                if np.linalg.norm((np.asarray(previous[0].Value(previous[2]).Coord())-current[0].Value(current[1]).Coord())/scale)>1e-9:
                    raise ValueError('An original trim chain has an inconsistent UV junction')
        # Early checks diagnose unsupported maps before expensive CAD roots;
        # every subsequent query repeats the same local trim/Jacobian tests.
        for s in np.linspace(0.,1.,5):
            for t in np.linspace(0.,1.,5):self(float(s),float(t))

    def __call__(self,s,t):
        from OCC.Core.BRepClass import BRepClass_FaceClassifier
        from OCC.Core.TopAbs import TopAbs_IN,TopAbs_ON
        from OCC.Core.gp import gp_Pnt2d
        if not all(math.isfinite(value) and 0<=value<=1 for value in (s,t)):
            raise ValueError('Original trim grid coordinates must lie in the unit square')
        b,db=self.bottom.value(s);top,dt=self.top.value(s)
        left,dl=self.left.value(t);right,dr=self.right.value(t)
        bilinear=(1-s)*(1-t)*self.c00+s*(1-t)*self.c10+(1-s)*t*self.c01+s*t*self.c11
        uv=(1-t)*b+t*top+(1-s)*left+s*right-bilinear
        du=(1-t)*db+t*dt-left+right-((1-t)*(self.c10-self.c00)+t*(self.c11-self.c01))
        dv=-b+top+(1-s)*dl+s*dr-((1-s)*(self.c01-self.c00)+s*(self.c11-self.c10))
        jacobian=(du[0]*dv[1]-du[1]*dv[0])/float(np.prod(self.scale))
        if not math.isfinite(jacobian) or jacobian<=1e-14:raise ValueError('Original trim sampling map is folded or singular')
        if BRepClass_FaceClassifier(self.face,gp_Pnt2d(*map(float,uv)),self.tolerance).State() not in (TopAbs_IN,TopAbs_ON):
            raise ValueError('Original trim sampling map leaves its source face')
        return tuple(map(float,uv))
