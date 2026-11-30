"""Explicit tensor component and coordinate conventions for derived fields."""
from dataclasses import replace
import numpy as np
from .contracts import ResultError, ResultField


def tensor_matrix(field: ResultField, *, engineering_shear=False, plane_stress=False):
    if field.value_form not in {"real","imaginary"}:
        raise ResultError("TENSOR", "component magnitudes, phases or statistical values are not a physical tensor; select real or imaginary components")
    labels = tuple(field.components)
    values = field.values
    if values.shape[1] == 9 and labels == ("xx", "xy", "xz", "yx", "yy", "yz", "zx", "zy", "zz"):
        matrix = np.array(values.reshape(-1, 3, 3))
        if not np.allclose(matrix, matrix.transpose(0, 2, 1), equal_nan=True):
            raise ResultError("TENSOR", "symmetric tensors required")
    else:
        matrix = np.full((len(values), 3, 3), np.nan)
        for i, axis in enumerate("xyz"):
            if axis+axis in labels: matrix[:, i, i] = values[:, labels.index(axis+axis)]
        for i, j in ((0, 1), (1, 2), (0, 2)):
            a, b = "xyz"[i], "xyz"[j]
            label = a+b if a+b in labels else b+a
            if label in labels:matrix[:, i, j] = matrix[:, j, i] = values[:, labels.index(label)]
    if engineering_shear:
        for i,j in ((0,1),(0,2),(1,2)):matrix[:,i,j]/=2;matrix[:,j,i]/=2
    if plane_stress:
        matrix[:, 2, :] = 0
        matrix[:, :, 2] = 0
    return matrix


def derived_tensor(field, operation="von_mises", *, engineering_shear=False, plane_stress=False):
    tensor = tensor_matrix(field, engineering_shear=engineering_shear, plane_stress=plane_stress)
    coverage = field.coverage & np.isfinite(tensor).all(axis=(1, 2))
    safe = np.where(coverage[:, None, None], tensor, 0)
    labels = (operation,)
    if operation == "von_mises":
        xx, yy, zz = (safe[:, i, i] for i in range(3))
        xy, yz, zx = safe[:, 0, 1], safe[:, 1, 2], safe[:, 2, 0]
        with np.errstate(over='ignore',under='ignore',invalid='ignore'):
            values = np.sqrt(.5*((xx-yy)**2+(yy-zz)**2+(zz-xx)**2)+3*(xy**2+yz**2+zx**2))
            scale=np.max(np.abs(safe),axis=(1,2));limits=np.finfo(float)
            risky=(scale>np.sqrt(limits.max/24))|((scale>0)&(scale<np.sqrt(limits.tiny)))
            t=safe[risky]/scale[risky,None,None]
            if len(t):
                x,y,z=(t[:,i,i] for i in range(3));a,b,c=t[:,0,1],t[:,1,2],t[:,2,0]
                values[risky]=np.sqrt(.5*((x-y)**2+(y-z)**2+(z-x)**2)+3*(a*a+b*b+c*c))*scale[risky]
    elif operation == "hydrostatic": values = np.trace(safe, axis1=1, axis2=2)/3
    elif operation == "principal":
        values = np.linalg.eigvalsh(safe)[:, ::-1]
        labels = ("maximum", "middle", "minimum")
    else: raise ResultError("OPERATION", operation)
    finite=np.isfinite(values) if values.ndim==1 else np.isfinite(values).all(axis=1)
    if np.any(coverage&~finite):raise ResultError('PRECISION','derived tensor result exceeds the numeric range')
    values[~coverage] = np.nan
    return ResultField(f"{operation}({field.name})", field.association, values, field.unit,
                       field.quantity, "invariant", labels, coverage)


def rotate_tensor(field, rotation, *, target_basis, engineering_shear=False):
    """R rows are target axes in source axes: T'=R T R^T. Output uses tensor shear."""
    r = np.asarray(rotation, dtype=float)
    if r.shape not in {(3, 3), (len(field.values), 3, 3)} or not np.isfinite(r).all():
        raise ResultError("BASIS", "a 3x3 rotation or one rotation per entity required")
    if not np.allclose(r @ r.swapaxes(-1, -2), np.eye(3), rtol=1e-10, atol=1e-10) or np.any(np.linalg.det(r) < 0):
        raise ResultError("BASIS", "right-handed orthonormal rotation required")
    tensor = tensor_matrix(field, engineering_shear=engineering_shear)
    rotated = r @ tensor @ r.swapaxes(-1, -2)
    values = np.column_stack([rotated[:, i, j] for i, j in ((0,0),(1,1),(2,2),(0,1),(1,2),(2,0))])
    return replace(field, values=values, basis=target_basis, components=("xx","yy","zz","xy","yz","zx"))
