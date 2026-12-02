"""Constrained medial points on original inward normals and first solid intervals."""
from __future__ import annotations

import math
import numpy as np


def first_distance_root(start,direction,length,projectors,tolerance,check=None):
    """Find the first balanced point without jumping to another 3D branch.

    Each Euclidean distance is 1-Lipschitz, so their signed difference is
    2-Lipschitz along a unit-speed line. A step of half its negative magnitude
    cannot skip the first zero for exact distances. Imported CAD tolerances
    can slightly violate that bound. A detected crossing is bisected only
    within the last step; interval size alone never accepts a root. This is
    a numerical point search, not a bound on a subsequently fitted surface.
    """
    position=0.
    previous=None
    upper=None
    for _ in range(256):
        if check:check()
        point=start+position*direction
        distances=[float(np.linalg.norm(point-project(point))) for project in projectors]
        error=distances[0]-distances[1]
        if not all(math.isfinite(value) for value in distances):
            raise ValueError('The medial distance query returned a non-finite distance')
        if abs(error)<=tolerance:
            if min(distances)<=tolerance:raise ValueError('The medial root is a degenerate group contact')
            return point,sum(distances)
        if upper is not None or error>0:
            if previous is None:
                raise ValueError('The medial search starts beyond its first distance root')
            if error>0:upper=position
            else:previous=position
            middle=(previous+upper)/2
            if middle<=previous or middle>=upper:
                raise ValueError('The bracketed medial distance root does not satisfy its tolerance')
            position=middle
            continue
        step=-error/2
        if not math.isfinite(step) or position+step>length:
            raise ValueError('No medial root was reached inside the first solid interval')
        previous=position
        position+=step
    raise ValueError('The first medial distance root did not converge')


class NormalMedialSolver:
    """Solve original-face samples along normals, retaining trim and solid tests.

    Opposing faces beyond the first solid exit cannot attract this search.
    The groups must contain only the unchanged original solid's faces, and
    every requested UV anchor must belong to its original trimmed face.
    """
    def __init__(self,solid,source_face,support_groups,tolerance=1e-7,check=None):
        from OCC.Core.BRepAdaptor import BRepAdaptor_Surface
        from OCC.Core.BRepClass3d import BRepClass3d_SolidClassifier
        from OCC.Core.BRepCheck import BRepCheck_Analyzer
        from OCC.Core.Bnd import Bnd_Box
        from OCC.Core.BRepBndLib import brepbndlib
        from .face_groups import FaceGroupProjector,validate_support_groups
        from .midsurface import _faces
        from .rays import RobustShapeIntersector
        if not math.isfinite(tolerance) or tolerance<=0:raise ValueError('A positive medial point tolerance is required')
        if solid is None or solid.IsNull() or not BRepCheck_Analyzer(solid).IsValid():raise ValueError('A valid original solid is required')
        self.groups=validate_support_groups(solid,support_groups,(source_face,))
        self.face=source_face;self.adaptor=BRepAdaptor_Surface(source_face)
        self.projectors=tuple(FaceGroupProjector(group) for group in self.groups)
        self.tolerance=tolerance;self.ray_tolerance=1e-7;self.check=check
        self.ray=RobustShapeIntersector(solid,_faces(solid),self.ray_tolerance)
        self.classifier=BRepClass3d_SolidClassifier();self.classifier.Load(solid)
        box=Bnd_Box();brepbndlib.Add(solid,box);bounds=box.Get()
        self.ray_limit=float(np.linalg.norm(np.array(bounds[3:])-bounds[:3]))*2

    def __call__(self,u,v):
        from OCC.Core.BRepClass import BRepClass_FaceClassifier
        from OCC.Core.TopAbs import TopAbs_IN,TopAbs_ON,TopAbs_OUT
        from OCC.Core.gp import gp_Pnt,gp_Pnt2d,gp_Dir,gp_Lin
        from .midsurface import _normal
        if self.check:self.check()
        if not math.isfinite(u) or not math.isfinite(v):raise ValueError('A finite source UV point is required')
        if BRepClass_FaceClassifier(self.face,gp_Pnt2d(u,v),self.ray_tolerance).State() not in (TopAbs_IN,TopAbs_ON):
            raise ValueError('Medial anchor is outside its original trimmed source face')
        anchor,normal=_normal(self.face,self.adaptor,u,v)
        start=np.asarray(anchor.Coord(),dtype=float);direction=-normal
        self.ray.Perform(gp_Lin(anchor,gp_Dir(*direction)),0.,self.ray_limit)
        hits=sorted((self.ray.WParameter(k),k) for k in range(1,self.ray.NbPnt()+1)
                    if self.ray.WParameter(k)>self.ray_tolerance)
        if not hits:raise ValueError('The medial normal has no bounded original solid exit')
        # Use the open interval bounded by native intersections. An arbitrary
        # tiny offset can be misclassified even when the exact original skin
        # point has zero source distance (observed on imported spline skins).
        self.classifier.Perform(gp_Pnt(*(start+direction*(hits[0][0]/2))),self.ray_tolerance)
        if self.classifier.State() not in (TopAbs_IN,TopAbs_ON):raise ValueError('The medial normal initially leaves the original solid')
        # A face intersection is not necessarily a solid exit: rays can graze
        # a hole or an original shared edge whose native tolerance spans the
        # intersection. Classify the open intervals bounded by all hits, and
        # stop at the first interval that actually leaves this original body.
        # No face tolerance or source coordinate is changed.
        parameters=[]
        for distance,_ in hits:
            if not parameters or distance-parameters[-1]>self.ray_tolerance:parameters.append(distance)
        length=None
        for distance,next_distance in zip(parameters,parameters[1:]+[self.ray_limit]):
            self.classifier.Perform(gp_Pnt(*(start+direction*((distance+next_distance)/2))),self.ray_tolerance)
            state=self.classifier.State()
            if state==TopAbs_OUT:length=distance;break
            if state not in (TopAbs_IN,TopAbs_ON):raise ValueError('The medial normal has an unclassified solid interval')
        if length is None:raise ValueError('The medial normal has no classified original solid exit')
        point,thickness=first_distance_root(start,direction,length,self.projectors,self.tolerance,self.check)
        self.classifier.Perform(gp_Pnt(*point),self.ray_tolerance)
        if self.classifier.State() not in (TopAbs_IN,TopAbs_ON):raise ValueError('The medial root is outside the original solid')
        return point,thickness
