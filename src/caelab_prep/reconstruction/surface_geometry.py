"""Independent CAD surface meshing geometry; no vendor implementation bodies."""
from __future__ import annotations
import math
import numpy as np

def _vector(value):
    return np.asarray([value.x,value.y,value.z],float)


def seed_parameters(edge, node_count, bias=1.0):
    """Original arc-length seed contract through the public OCCT wrapper."""
    from .structured_surface import seed_parameters as discretize
    return discretize(edge,node_count,bias)


def surface_projection(surface, points, initial_uv, *, tolerance):
    """Closest-point Newton steps initialized from the originating face mesh.

    Boundary points remain the caller's responsibility. Failure is explicit;
    an unconverged off-surface point is never published as a CAD mesh node.
    """
    points=np.asarray(points,float);uv=np.asarray(initial_uv,float).copy();out=np.empty_like(points)
    for index,(target,parameters) in enumerate(zip(points,uv)):
        for _ in range(40):
            value,du,dv=surface.D1(float(parameters[0]),float(parameters[1]))
            origin=_vector(value);jac=np.column_stack((_vector(du),_vector(dv)))
            step=np.linalg.lstsq(jac,target-origin,rcond=None)[0]
            if not np.isfinite(step).all():raise ValueError('CAD projection reached a singular surface parameter.')
            parameters+=step
            if np.linalg.norm(jac@step)<=tolerance:break
        else:raise ValueError('CAD projection did not converge on the selected face.')
        out[index]=tuple(surface.Value(float(parameters[0]),float(parameters[1])))
    if not np.isfinite(out).all():raise ValueError('CAD projection returned non-finite points.')
    return out,uv


class _CadSurfaceProjector:
    """Keep nominated native positions and their normals on the exact CAD surface.

    The nearest source node only initializes a local chart. Subsequent trials
    use the parameters of their current accepted position, avoiding a jump to
    another periodic sheet during optimization. The scalar 2x2 Newton solve
    avoids a separate least-squares allocation for each native trial.
    """
    def __init__(self, surface, points, uv, orientation, tolerance):
        from scipy.spatial import cKDTree
        self.surface = surface
        self.points = points
        self.uv = uv
        self.tree = cKDTree(points)
        self.orientation = orientation
        self.tolerance = tolerance
        self.parameters = {tuple(p): tuple(t) for p,t in zip(points,uv)}

    def __call__(self, point, origin):
        parameters = self.parameters.get(origin)
        if parameters is None:
            parameters = self.uv[self.tree.query(origin)[1]]
        u,v = map(float,parameters)
        for _ in range(40):
            value,du,dv = self.surface.D1(float(u),float(v))
            x,y,z = tuple(value)
            ux,uy,uz = du.x,du.y,du.z
            vx,vy,vz = dv.x,dv.y,dv.z
            dx,dy,dz = point[0]-x,point[1]-y,point[2]-z
            e = ux*ux+uy*uy+uz*uz
            f = ux*vx+uy*vy+uz*vz
            g = vx*vx+vy*vy+vz*vz
            det = e*g-f*f
            if det <= 1e-24*e*g:
                return None
            a = ux*dx+uy*dy+uz*dz
            b = vx*dx+vy*dy+vz*dz
            su,sv = (g*a-f*b)/det,(e*b-f*a)/det
            u,v = u+su,v+sv
            if not math.isfinite(u) or not math.isfinite(v):
                return None
            if e*su*su+2*f*su*sv+g*sv*sv <= self.tolerance**2:
                break
        else:
            return None
        value,du,dv = self.surface.D1(float(u),float(v))
        position = tuple(value)
        ux,uy,uz = du.x,du.y,du.z
        vx,vy,vz = dv.x,dv.y,dv.z
        direction = (uy*vz-uz*vy,uz*vx-ux*vz,ux*vy-uy*vx)
        length = sum(x*x for x in direction)**.5
        if not length > 0 or not all(map(math.isfinite,position)):
            return None
        self.parameters[position] = (u,v)
        return position,tuple(self.orientation*x/length for x in direction)


def convert_face_quads(points, triangles, uv, face, boundary, *, target_size, mode, adaptive_front=False):
    """Accept quad moves and splits only after exact CAD evaluation."""
    from .native.quad import quad_face,QuadOptions
    points=np.asarray(points,float);triangles=np.asarray(triangles,np.int32)
    uv=np.asarray(uv,float);fixed=np.zeros(len(points),np.uint8);fixed[list(boundary)]=1
    normals=np.zeros_like(points)
    tri=points[triangles];cross=np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0])
    for column in range(3):np.add.at(normals,triangles[:,column],cross)
    length=np.linalg.norm(normals,axis=1)
    if np.any(length<=0):raise ValueError('CAD face mesh contains an undefined vertex normal.')
    normals/=length[:,None]
    exact=np.asarray([tuple(face.surf.Normal(float(u),float(v))) for u,v in uv])
    orientation=float(np.sign(np.median(np.einsum('ij,ij->i',normals,exact))))
    if not orientation:raise ValueError('CAD face mesh has inconsistent surface orientation.')
    normals=orientation*exact
    # The background triangulation already resolves CAD curvature and local
    # features. Carry its length field into optimization instead of assigning
    # the global maximum to every vertex.
    edges=np.unique(np.sort(np.vstack((triangles[:,[0,1]],triangles[:,[1,2]],triangles[:,[2,0]])),axis=1),axis=0)
    edge_lengths=np.linalg.norm(points[edges[:,1]]-points[edges[:,0]],axis=1)
    sums=np.zeros(len(points));counts=np.zeros(len(points))
    for column in range(2):
        np.add.at(sums,edges[:,column],edge_lengths);np.add.at(counts,edges[:,column],1)
    node_sizes=np.minimum(sums/counts,target_size)
    project=_CadSurfaceProjector(face.surf,points,uv,orientation,max(target_size*1e-9,1e-12))
    result=quad_face(points,normals,triangles,fixed,options=QuadOptions(
        use_qmorph=mode=='quad-only',target_size=target_size),node_sizes=node_sizes,
        surface_project=project,adaptive_front=adaptive_front)
    if not np.array_equal(result.xyz[:len(points)][fixed.astype(bool)],points[fixed.astype(bool)]):
        raise ValueError('Quad conversion changed a shared CAD boundary node.')
    output=result.xyz
    output_uv=np.asarray([project.parameters[tuple(p)] for p in output])
    reference=orientation*np.asarray([tuple(face.surf.Normal(float(u),float(v))) for u,v in output_uv])
    for cells in (result.triangles,result.quads):
        if not len(cells):continue
        xyz=output[cells];normal=reference[cells].sum(axis=1)
        for corner in range(cells.shape[1]):
            a=xyz[:,(corner+1)%cells.shape[1]]-xyz[:,corner]
            b=xyz[:,(corner-1)%cells.shape[1]]-xyz[:,corner]
            signed=np.einsum('ij,ij->i',np.cross(a,b),normal)
            if np.any(signed<=0):raise ValueError('Quad conversion produced an inverted surface element; the candidate was rejected.')
    return output,result.triangles,result.quads,result.diagnostic
