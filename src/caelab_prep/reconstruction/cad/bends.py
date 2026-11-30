"""Analytic fragments and rational bend bands between measured wall skins."""
from __future__ import annotations

from dataclasses import dataclass
import math
import numpy as np

# Observed original round-band admission defaults. CAD inputs are normalized
# to millimetres by the importer; these are geometric limits, not size caps.
MIN_BEND_EDGE_LENGTH_MM=.5
MIN_BEND_CHORD_MM=.02
MAX_BEND_CHORD_THICKNESS_RATIO=3.625


@dataclass(frozen=True)
class AnalyticFragment:
    source: int
    opposite: int
    kind: str
    thickness: float


def partition_mixed_wall(skins, members):
    """Retain constant analytic sides without offsetting a mixed opposite skin.

    Every member must be a retained skin or its measured opposite. Incomplete
    partitions return None so the existing unresolved-region path remains in
    force. Drafted and noncoaxial pairs are outside this analytic construction.
    """
    from OCC.Core.GeomAbs import GeomAbs_Plane, GeomAbs_Cylinder
    if {skins[i].kind for i in members}!={int(GeomAbs_Plane),int(GeomAbs_Cylinder)}:
        return None
    fragments=[]
    for index in members:
        source=skins[index]
        hits=[hit for hit in source.hits if hit[0] in members]
        if not hits or any(skins[hit[0]].kind!=source.kind for hit in hits):continue
        partners={hit[0] for hit in hits}
        if len(partners)!=1:continue
        other=skins[next(iter(partners))]
        if not any(hit[0]==index for hit in other.hits):continue
        measured=float(np.median([hit[1] for hit in hits]))
        if source.kind==int(GeomAbs_Plane):
            if float(np.dot(source.normal,other.normal))>-.999999:continue
            thickness=abs(float(np.dot(source.normal,source.centre-other.centre)))
            kind='plane'
        else:
            a=source.adaptor.Cylinder();b=other.adaptor.Cylinder()
            axis=np.array(a.Axis().Direction().Coord());other_axis=np.array(b.Axis().Direction().Coord())
            delta=np.array(a.Location().Coord())-np.array(b.Location().Coord())
            if abs(float(np.dot(axis,other_axis)))<.999999 or np.linalg.norm(delta-axis*np.dot(delta,axis))>1e-7:continue
            thickness=abs(a.Radius()-b.Radius());kind='cylinder'
        tolerance=max(thickness*1e-6,1e-7)
        if thickness<=0 or abs(measured-thickness)>tolerance:continue
        if any(abs(hit[1]-thickness)>tolerance for hit in hits):continue
        fragments.append(AnalyticFragment(index,other.index,kind,measured))
    covered={i for fragment in fragments for i in (fragment.source,fragment.opposite)}
    return fragments if fragments and covered==set(members) else None


def bend_bridges(built, walls, skins, edge_owners, solid, tolerance, cancel=None):
    """Build source-connected constant-thickness bend bands on axial edges.

    The round-band chord limit is measured relative to wall thickness. Only
    existing native adjacency can authorize a pair; nearby disconnected edges
    cannot. Returned ownership refers to the larger complete source skin.
    """
    from OCC.Core.BRepAdaptor import BRepAdaptor_Curve
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCC.Core.BRepCheck import BRepCheck_Analyzer
    from OCC.Core.BRepClass3d import BRepClass3d_SolidClassifier
    from OCC.Core.GeomAbs import GeomAbs_Line,GeomAbs_BSplineCurve,GeomAbs_BezierCurve
    from OCC.Core.Geom import Geom_BezierSurface
    from OCC.Core.TopAbs import TopAbs_EDGE,TopAbs_IN,TopAbs_ON
    from OCC.Core.TopExp import TopExp_Explorer
    from OCC.Core.TopoDS import topods
    from OCC.Core.TColgp import TColgp_Array2OfPnt
    from OCC.Core.TColStd import TColStd_Array2OfReal
    from OCC.Core.gp import gp_Pnt
    from .midsurface import ExtractionCancelled
    if not any(wall.preserve_extent for wall in walls):return [],[],[]
    def check():
        if cancel is not None and cancel():raise ExtractionCancelled('midsurface extraction cancelled')
    native_neighbours={(a,b) for owners in edge_owners for a in owners for b in owners if a!=b}
    edges=[]
    for face,wall in zip(built,walls):
        check();explorer=TopExp_Explorer(face,TopAbs_EDGE)
        while explorer.More():
            curve=BRepAdaptor_Curve(topods.Edge(explorer.Current()));explorer.Next()
            p=np.array(curve.Value(curve.FirstParameter()).Coord());q=np.array(curve.Value(curve.LastParameter()).Coord())
            if curve.GetType()!=GeomAbs_Line:
                # OCCT may store a transferred exact axial line as a spline.
                # Inspect its complete control polygon, not sparse samples:
                # positive weights and collinear ordered poles preserve a line.
                kind=curve.GetType()
                if kind not in (GeomAbs_BSplineCurve,GeomAbs_BezierCurve):continue
                spline=curve.BSpline() if kind==GeomAbs_BSplineCurve else curve.Bezier()
                direction=q-p;length=float(np.linalg.norm(direction))
                if length<=tolerance:continue
                direction/=length
                poles=np.array([spline.Pole(i).Coord() for i in range(1,spline.NbPoles()+1)])
                if any(spline.Weight(i)<=0 for i in range(1,spline.NbPoles()+1)):continue
                along=(poles-p)@direction
                if np.max(np.linalg.norm(poles-p-along[:,None]*direction,axis=1))>tolerance:continue
                if np.any(np.diff(along)<-tolerance):continue
            edges.append((wall,p,q))
    def gap(p,q,r,s):return min(np.linalg.norm(p-r)+np.linalg.norm(q-s),np.linalg.norm(p-s)+np.linalg.norm(q-r))
    free=[]
    for i,item in enumerate(edges):
        check()
        if not any(i!=j and gap(item[1],item[2],other[1],other[2])<2*tolerance for j,other in enumerate(edges)):free.append(item)
    unique={wall.index:wall for wall in walls};pairs=[]
    for a in unique.values():
        check()
        for b in unique.values():
            if a.index>=b.index or not (a.preserve_extent or b.preserve_extent):continue
            support_a=a.support_faces or tuple(i for i in a.members if i not in a.sources)
            support_b=b.support_faces or tuple(i for i in b.members if i not in b.sources)
            connected=any((i,j) in native_neighbours for aa,bb in [(a.sources,b.sources),(support_a,support_b)] for i in aa for j in bb)
            if not connected:continue
            curved=next((wall for wall in (a,b) if wall.cylinder is not None),None)
            if curved is None or any(wall.kind not in ('plane','cylinder') for wall in (a,b)):continue
            if abs(a.thickness-b.thickness)>max(a.thickness,b.thickness)*1e-6:continue
            axis=np.array(curved.cylinder.Axis().Direction().Coord())
            if any(wall.cylinder is not None and abs(float(np.dot(axis,np.array(wall.cylinder.Axis().Direction().Coord()))))<.999999 for wall in (a,b)):continue
            candidates=[]
            for left_index,(wa,p,q) in enumerate(free):
                check()
                if wa.index!=a.index:continue
                for right_index,(wb,r,s) in enumerate(free):
                    if wb.index!=b.index:continue
                    if np.dot(q-p,s-r)<0:r,s=s,r
                    length=np.linalg.norm(q-p)
                    if length<MIN_BEND_EDGE_LENGTH_MM or abs(np.linalg.norm(s-r)-length)>tolerance:continue
                    if abs(np.dot((q-p)/length,axis))<.999999 or abs(np.dot((s-r)/length,axis))<.999999:continue
                    if abs(np.dot(r-p,axis))>tolerance:continue
                    candidates.append((gap(p,q,r,s),p,q,r,s,left_index,right_index))
            used_left=set();used_right=set()
            for selected in sorted(candidates,key=lambda row:row[0]):
                left_index,right_index=selected[-2:]
                if left_index in used_left or right_index in used_right:continue
                chord=selected[0]/2
                if MIN_BEND_CHORD_MM<=chord<=MAX_BEND_CHORD_THICKNESS_RATIO*max(a.thickness,b.thickness):
                    pairs.append((a,b,selected[:5],axis));used_left.add(left_index);used_right.add(right_index)
    made=[];owners=[];unresolved=[]
    classifier=BRepClass3d_SolidClassifier(solid)
    for a,b,(_,p,q,r,s),axis in pairs:
        check()
        if math.fsum(skins[i].area for i in a.sources)<math.fsum(skins[i].area for i in b.sources):a,b,p,q,r,s=b,a,r,s,p,q
        if np.dot(q-p,axis)<0:p,q,r,s=q,p,s,r
        def normal(wall,point):
            if wall.kind=='plane':return wall.normal
            direction=np.array(wall.cylinder.Axis().Direction().Coord());radial=point-np.array(wall.cylinder.Location().Coord());radial-=direction*np.dot(radial,direction)
            return radial/np.linalg.norm(radial)
        controls=[]
        for left,right in [(p,r),(q,s)]:
            u=np.cross(normal(a,left),axis);v=np.cross(normal(b,right),axis)
            matrix=np.column_stack((u,-v))
            if np.linalg.matrix_rank(matrix)!=2:break
            coefficients=np.linalg.lstsq(matrix,right-left,rcond=None)[0]
            control=left+coefficients[0]*u
            if np.linalg.norm(control-(right+coefficients[1]*v))>tolerance:break
            controls.append(control)
        if len(controls)!=2:
            unresolved.append((a,b,'Bend endpoint tangents do not define a common round section'));continue
        incoming=controls[0]-p;outgoing=r-controls[0]
        product=np.linalg.norm(incoming)*np.linalg.norm(outgoing)
        if product<=1e-14:
            unresolved.append((a,b,'Bend tangent intersection is degenerate'));continue
        cosine=float(np.dot(incoming,outgoing)/product)
        middle_weight=math.sqrt(max(0.,(1+cosine)/2))
        if middle_weight<=1e-8:
            unresolved.append((a,b,'Bend section turns through an unsupported angle'));continue
        poles=TColgp_Array2OfPnt(1,3,1,3);weights=TColStd_Array2OfReal(1,3,1,3)
        for i,(low,high) in enumerate([(p,q),(controls[0],controls[1]),(r,s)],1):
            for j,point in enumerate([low,(low+high)/2,high],1):
                poles.SetValue(i,j,gp_Pnt(*point));weights.SetValue(i,j,middle_weight if i==2 else 1.)
        surface=Geom_BezierSurface(poles,weights)
        inside=True
        for u in np.linspace(.05,.95,9):
            check()
            for v in (.1,.5,.9):
                classifier.Perform(surface.Value(float(u),v),tolerance)
                if classifier.State() not in (TopAbs_IN,TopAbs_ON):inside=False;break
            if not inside:break
        if not inside:
            unresolved.append((a,b,'Proposed round bend leaves the source solid'));continue
        maker=BRepBuilderAPI_MakeFace(surface,tolerance)
        if not maker.IsDone() or not BRepCheck_Analyzer(maker.Face()).IsValid():
            unresolved.append((a,b,'Geometry kernel could not construct a valid bend band'));continue
        made.append(maker.Face());owners.append(a)
    return made,owners,unresolved
