"""Read-only CAD face measurements and explicit selection predicates."""
from __future__ import annotations
import math
import numpy as np


def inspect_faces(shape,*,check_cancelled=None):
    """Exact OCCT surface area and nearest inner-wire radius from its centroid.

    Eight samples per edge estimate the farthest radius independently of display
    tessellation. These are radial descriptors, not a largest inscribed circle.
    """
    from OCC.Core.TopAbs import TopAbs_FACE,TopAbs_WIRE,TopAbs_EDGE
    from OCC.Core.TopoDS import topods
    from OCC.Core.BRepTools import breptools
    from OCC.Core.BRepGProp import brepgprop
    from OCC.Core.GProp import GProp_GProps
    from OCC.Core.BRepAdaptor import BRepAdaptor_Curve
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCC.Core.BRepExtrema import BRepExtrema_DistShapeShape
    from OCC.Core.GeomAbs import GeomAbs_Circle,GeomAbs_Ellipse
    from .operations import subshapes
    records=[]
    for index,raw in enumerate(subshapes(shape,TopAbs_FACE)):
        if check_cancelled:check_cancelled()
        face=topods.Face(raw);props=GProp_GProps();brepgprop.SurfaceProperties(face,props)
        record={'index':index,'area':abs(float(props.Mass())),'inner_wires':[],'diagnostics':[]}
        outer=breptools.OuterWire(face)
        for raw_wire in subshapes(face,TopAbs_WIRE):
            wire=topods.Wire(raw_wire)
            if wire.IsSame(outer):continue
            if check_cancelled:check_cancelled()
            try:
                line=GProp_GProps();brepgprop.LinearProperties(wire,line)
                if line.Mass()<=0:raise ValueError('Inner boundary has zero length.')
                centre=line.CentreOfMass();edges=subshapes(wire,TopAbs_EDGE);centroid_source='occt-line-properties'
                # Full periodic conics have their line centroid at the conic
                # centre by symmetry. OCCT's fixed line-property quadrature
                # otherwise shifts an eccentric ellipse enough to alter the
                # circularity threshold.
                if len(edges)==1:
                    curve=BRepAdaptor_Curve(topods.Edge(edges[0]));kind=curve.GetType()
                    if kind in (GeomAbs_Circle,GeomAbs_Ellipse) and abs(curve.LastParameter()-curve.FirstParameter()-2*math.pi)<1e-10:
                        centre=(curve.Circle() if kind==GeomAbs_Circle else curve.Ellipse()).Location();centroid_source='analytic-periodic-conic'
                origin=np.array([centre.X(),centre.Y(),centre.Z()]);samples=[]
                for raw_edge in edges:
                    if check_cancelled:check_cancelled()
                    curve=BRepAdaptor_Curve(topods.Edge(raw_edge))
                    for parameter in np.linspace(curve.FirstParameter(),curve.LastParameter(),8):
                        point=curve.Value(float(parameter));samples.append([point.X(),point.Y(),point.Z()])
                distances=np.linalg.norm(np.asarray(samples)-origin,axis=1)
                distance=BRepExtrema_DistShapeShape(BRepBuilderAPI_MakeVertex(centre).Vertex(),wire)
                if not distance.IsDone():raise ValueError('Exact nearest inner-boundary distance did not converge.')
                low,high=float(distance.Value()),float(np.max(distances))
                high=max(low,high)
                if not 0<low<=high or not math.isfinite(high):raise ValueError('Inner boundary radii are not finite positive values.')
                record['inner_wires'].append({'radial_min':low,'radial_max':high,'circularity':low/high,
                    'bounding_ellipse_area':math.pi*low*high,'sample_count':len(samples),'centroid':origin.tolist(),'centroid_source':centroid_source})
            except Exception as exc:record['diagnostics'].append(str(exc))
        records.append(record)
    return records


def washer_face_ids(records,selected_ids,*,area_ratio=4.,diameter_range=(2.,30.),circularity_range=(.3,1.)):
    """Retain a face if one inner boundary meets all documented criteria.

    Ratio uses face area / bounding-ellipse hole area. It applies independently
    to every hole, including multi-hole faces; no silent multi-hole exemption.
    """
    values=[float(area_ratio),*map(float,diameter_range),*map(float,circularity_range)]
    if not all(math.isfinite(v) for v in values) or area_ratio<=0 or not 0<diameter_range[0]<=diameter_range[1] or not 0<circularity_range[0]<=circularity_range[1]<=1:
        raise ValueError('Use a positive area ratio and ordered diameter/circularity bounds.')
    table={r['index']:r for r in records};selected=list(dict.fromkeys(selected_ids))
    if any(type(i) is not int or i not in table for i in selected):raise ValueError('Selected CAD face is absent from the current exact body.')
    result=[]
    for index in selected:
        row=table[index]
        for hole in row['inner_wires']:
            low,high=hole['radial_min'],hole['radial_max'];diameter=2*low
            if diameter_range[0]-1e-4<=diameter<=diameter_range[1]+1e-4 and circularity_range[0]-1e-12<=low/high<=circularity_range[1]+1e-12 and row['area']/(math.pi*low*high)<=area_ratio*(1+1e-12):
                result.append(index);break
    return result


def filter_mesh_faces(selected_ids,meshed_faces,*,meshed=True):
    """A missing/empty actual mesh is distinct from an unmeshed face subset."""
    available=set(meshed_faces)
    if not available:raise ValueError('No current face-tagged mesh is available for this body. Generate a preview first.')
    return [i for i in dict.fromkeys(selected_ids) if (i in available)==bool(meshed)]
