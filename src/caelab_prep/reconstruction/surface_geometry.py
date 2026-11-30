"""Independent CAD surface meshing geometry; no vendor implementation bodies."""
from __future__ import annotations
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


def convert_face_quads(points, triangles, uv, face, boundary, *, target_size, mode):
    """Use the independent native quad kernel, then project onto the exact CAD."""
    from scipy.spatial import cKDTree
    from .native.quad import quad_face,QuadOptions
    points=np.asarray(points,float);triangles=np.asarray(triangles,np.int32)
    uv=np.asarray(uv,float);fixed=np.zeros(len(points),np.uint8);fixed[list(boundary)]=1
    normals=np.zeros_like(points)
    tri=points[triangles];cross=np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0])
    for column in range(3):np.add.at(normals,triangles[:,column],cross)
    length=np.linalg.norm(normals,axis=1)
    if np.any(length<=0):raise ValueError('CAD face mesh contains an undefined vertex normal.')
    normals/=length[:,None]
    result=quad_face(points,normals,triangles,fixed,options=QuadOptions(
        use_qmorph=mode=='quad-only',target_size=target_size))
    if not np.array_equal(result.xyz[:len(points)][fixed.astype(bool)],points[fixed.astype(bool)]):
        raise ValueError('Quad conversion changed a shared CAD boundary node.')
    movable=np.ones(len(result.xyz),bool);movable[:len(points)]=~fixed.astype(bool)
    output=result.xyz.copy()
    if movable.any():
        nearest=cKDTree(points).query(output[movable])[1]
        output[movable],_=surface_projection(face.surf,output[movable],uv[nearest],
            tolerance=max(target_size*1e-9,1e-12))
    reference=normals[cKDTree(points).query(output)[1]]
    for cells in (result.triangles,result.quads):
        if not len(cells):continue
        xyz=output[cells];normal=reference[cells].sum(axis=1)
        for corner in range(cells.shape[1]):
            a=xyz[:,(corner+1)%cells.shape[1]]-xyz[:,corner]
            b=xyz[:,(corner-1)%cells.shape[1]]-xyz[:,corner]
            signed=np.einsum('ij,ij->i',np.cross(a,b),normal)
            if np.any(signed<=0):raise ValueError('Quad conversion produced an inverted surface element; the candidate was rejected.')
    return output,result.triangles,result.quads,result.diagnostic
