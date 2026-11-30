"""Independent fallback from trimmed-face intersector to exact support intersections."""
import math

class RobustShapeIntersector:
    def __init__(self,shape,faces,tolerance):
        from OCC.Core.IntCurvesFace import IntCurvesFace_ShapeIntersector
        self.native=IntCurvesFace_ShapeIntersector();self.native.Load(shape,tolerance)
        self.faces=list(faces);self.tolerance=tolerance;self.individual=None;self.records=None;self.fallback_count=0
    def Perform(self,line,first,last):
        self.records=None
        try:self.native.Perform(line,first,last);return
        except RuntimeError:
            from OCC.Core.IntCurvesFace import IntCurvesFace_ShapeIntersector
            if self.individual is None:
                self.individual=[]
                for face in self.faces:
                    tool=IntCurvesFace_ShapeIntersector();tool.Load(face,self.tolerance);self.individual.append(tool)
            records=[]
            for face,tool in zip(self.faces,self.individual):
                try:
                    tool.Perform(line,first,last)
                    records.extend((tool.WParameter(i),face,tool.UParameter(i),tool.VParameter(i)) for i in range(1,tool.NbPnt()+1))
                except RuntimeError:
                    records.extend(self._support_hits(face,line,first,last))
                    self.fallback_count+=1
            self.records=sorted(records,key=lambda hit:hit[0])
    def _support_hits(self,face,line,first,last):
        from OCC.Core.BRep import BRep_Tool
        from OCC.Core.BRepAdaptor import BRepAdaptor_Surface
        from OCC.Core.BRepTools import breptools
        from OCC.Core.Geom import Geom_Line
        from OCC.Core.GeomAPI import GeomAPI_IntCS
        from OCC.Core.BRepClass import BRepClass_FaceClassifier
        from OCC.Core.TopAbs import TopAbs_IN,TopAbs_ON
        from OCC.Core.gp import gp_Pnt2d
        query=GeomAPI_IntCS(Geom_Line(line),BRep_Tool.Surface(face))
        if not query.IsDone() or query.NbSegments():raise RuntimeError('exact support ray intersection is incomplete or coincident')
        adaptor=BRepAdaptor_Surface(face);u0,u1,v0,v1=breptools.UVBounds(face)
        def shifted(value,period,low,high):
            if period is None:return [value]
            center=round(((low+high)/2-value)/period)
            return [value+(center+k)*period for k in (0,-1,1)]
        records=[]
        for i in range(1,query.NbPoints()+1):
            u,v,w=query.Parameters(i)
            if not all(math.isfinite(x) for x in (u,v,w)) or w<first-self.tolerance or w>last+self.tolerance:continue
            us=shifted(u,adaptor.UPeriod() if adaptor.IsUPeriodic() else None,u0,u1)
            vs=shifted(v,adaptor.VPeriod() if adaptor.IsVPeriodic() else None,v0,v1)
            accepted=None
            for a in us:
                for b in vs:
                    if BRepClass_FaceClassifier(face,gp_Pnt2d(a,b),self.tolerance).State() in (TopAbs_IN,TopAbs_ON):accepted=(w,face,a,b);break
                if accepted is not None:break
            if accepted is not None:records.append(accepted)
        return records
    def NbPnt(self):return len(self.records) if self.records is not None else self.native.NbPnt()
    def WParameter(self,k):return self.records[k-1][0] if self.records is not None else self.native.WParameter(k)
    def Face(self,k):return self.records[k-1][1] if self.records is not None else self.native.Face(k)
    def UParameter(self,k):return self.records[k-1][2] if self.records is not None else self.native.UParameter(k)
    def VParameter(self,k):return self.records[k-1][3] if self.records is not None else self.native.VParameter(k)
