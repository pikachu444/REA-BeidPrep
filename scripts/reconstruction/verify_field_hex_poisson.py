"""Scalar Poisson patch tests on the exported Hex8/Tet4/Pyramid5 meshes."""

import argparse
import hashlib
import json
from pathlib import Path
import time

import gmsh
import numpy as np
import scipy
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import splu


LINEAR = np.array([.43, -.31, .28])
QUADRATIC = np.array([1., .7, .5])


def exact_fields(x, origin, length):
    p = (x - origin) / length
    return np.stack((p @ LINEAR, (p * p) @ QUADRATIC), axis=-1)


def element_batches(typ, connectivity, xyz, order):
    """Tabulate the original Gmsh reference basis and independently form the maps."""
    q, weights = gmsh.model.mesh.getIntegrationPoints(typ, f"Gauss{order}")
    components, values, orientations = gmsh.model.mesh.getBasisFunctions(typ, q, "Lagrange")
    gradient_components, gradients, gradient_orientations = gmsh.model.mesh.getBasisFunctions(typ, q, "GradLagrange")
    if (components, orientations, gradient_components, gradient_orientations) != (1, 1, 3, 1):
        raise ValueError("Expected scalar, orientation-independent, first-order Gmsh shape functions")
    n = connectivity.shape[1]
    basis = np.asarray(values).reshape(-1, n)
    gradients = np.asarray(gradients).reshape(-1, n, 3)
    if not np.allclose(basis.sum(1), 1., rtol=0, atol=1.e-12) or not np.allclose(
            gradients.sum(1), 0., rtol=0, atol=1.e-12):
        raise ValueError("Reference basis does not form a partition of unity")
    for first in range(0, len(connectivity), 64):
        rows = connectivity[first:first+64]
        corners = xyz[rows]
        jac = np.einsum("ena,qnb->eqab", corners, gradients)
        det = np.linalg.det(jac)
        if np.any(det <= 0):
            raise ValueError("Nonpositive FE quadrature Jacobian")
        yield rows, basis, gradients, jac, det * np.asarray(weights)[None, :]


def measure_error(blocks, xyz, origin, length, solution, order):
    integral = np.zeros(2)
    norms = np.zeros(2)
    volume = 0.
    for typ, conn in blocks:
        for rows, basis, _, _, dv in element_batches(typ, conn, xyz, order):
            positions = np.einsum("qn,ena->eqa", basis, xyz[rows])
            truth = exact_fields(positions, origin, length)
            numerical = np.einsum("qn,enf->eqf", basis, solution[rows])
            integral += np.einsum("eqf,eq->f", (numerical - truth)**2, dv)
            norms += np.einsum("eqf,eq->f", truth**2, dv)
            volume += float(dv.sum())
    return np.sqrt(np.maximum(integral, 0.)/norms), volume


def solve_mesh(path):
    gmsh.clear()
    gmsh.open(str(path))
    mesh = gmsh.model.mesh
    tags, flat_xyz, _ = mesh.getNodes()
    sorted_nodes = np.argsort(tags)
    ids = np.asarray(tags)[sorted_nodes]
    xyz = np.asarray(flat_xyz).reshape(-1, 3)[sorted_nodes]
    origin = (xyz.min(axis=0) + xyz.max(axis=0)) / 2.
    length = float(np.max(np.ptp(xyz, axis=0)))
    blocks = []
    for typ, _, conn in zip(*mesh.getElements(3)):
        typ = int(typ)
        n = {4: 4, 5: 8, 7: 5}[typ]
        blocks.append((typ, np.searchsorted(ids, conn).reshape(-1, n)))
    surface = np.unique(np.concatenate(mesh.getElements(2)[2]))
    fixed = np.searchsorted(ids, surface)
    free = np.setdiff1d(np.arange(len(ids)), fixed)
    if not len(fixed) or not len(free):
        raise ValueError("A nonempty boundary and free interior degrees of freedom are required")
    row_ids, col_ids, entries = [], [], []
    load = np.zeros((len(ids), 2))
    forcing = np.array([0., -2*QUADRATIC.sum()/length**2])
    for typ, conn in blocks:
        for rows, basis, grad_ref, jac, dv in element_batches(typ, conn, xyz, 7):
            grad = np.einsum("qnb,eqba->eqna", grad_ref, np.linalg.inv(jac))
            ke = np.einsum("eqna,eqma,eq->enm", grad, grad, dv, optimize=True)
            fe = np.einsum("qn,eq->en", basis, dv)
            n = rows.shape[1]
            row_ids.append(np.repeat(rows, n, axis=1).ravel())
            col_ids.append(np.tile(rows, (1, n)).ravel())
            entries.append(ke.ravel())
            np.add.at(load, rows, fe[:, :, None] * forcing)
    stiffness = coo_matrix((np.concatenate(entries), (np.concatenate(row_ids), np.concatenate(col_ids))),
                           shape=(len(ids), len(ids))).tocsr()
    solution = np.zeros_like(load)
    solution[fixed] = exact_fields(xyz[fixed], origin, length)
    kff = stiffness[free][:, free].tocsc()
    boundary_load = stiffness[free][:, fixed] @ solution[fixed]
    solution[free] = splu(kff).solve(load[free] - boundary_load)
    residual = stiffness[free] @ solution - load[free]
    scale = np.linalg.norm(kff @ solution[free], axis=0) + np.linalg.norm(boundary_load, axis=0) + np.linalg.norm(load[free], axis=0)
    l2_nine, volume_nine = measure_error(blocks, xyz, origin, length, solution, 9)
    l2_eleven, volume_eleven = measure_error(blocks, xyz, origin, length, solution, 11)
    return {"degrees_of_freedom": len(ids), "boundary_dofs": len(fixed), "free_dofs": len(free),
            "linear_relative_l2": float(l2_eleven[0]), "quadratic_relative_l2": float(l2_eleven[1]),
            "quadratic_relative_l2_order9": float(l2_nine[1]), "error_quadrature_absolute_change": float(abs(l2_eleven[1] - l2_nine[1])),
            "scaled_interior_equation_residuals": (np.linalg.norm(residual, axis=0) / scale).tolist(),
            "integrated_volume": volume_eleven, "relative_quadrature_volume_change": abs(volume_eleven - volume_nine)/volume_eleven}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate_folder", type=Path)
    parser.add_argument("benchmark_json", type=Path)
    parser.add_argument("output_json", type=Path)
    args = parser.parse_args()
    rows = []
    gmsh.initialize(readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("General.NumThreads", 1)
        for sample in json.loads(args.benchmark_json.read_text(encoding="utf8"))["rows"]:
            if sample["status"] != "accepted":
                continue
            meshes = [p for p in (args.candidate_folder / sample["sample"]).glob("*/mesh.msh")
                      if hashlib.sha256(p.read_bytes()).hexdigest() == sample["mesh_sha256"]]
            if not meshes:
                raise ValueError(f"Saved mesh with the recorded SHA256 not found for {sample['sample']}")
            start = time.monotonic()
            row = dict(sample=sample["sample"], split=sample["split"], mesh_sha256=sample["mesh_sha256"])
            row.update(solve_mesh(meshes[0]))
            row["relative_volume_difference_from_product"] = abs(row["integrated_volume"]/sample["mesh_volume"] - 1.)
            row["seconds"] = time.monotonic()-start
            rows.append(row)
            print(row["sample"], row["degrees_of_freedom"], row["linear_relative_l2"], row["quadratic_relative_l2"], flush=True)
    finally:
        gmsh.finalize()
    result = dict(equation="Scalar isotropic -laplacian(u)=f in the exported mesh with nodal Dirichlet values on every exterior face",
                  coordinates="p=(x - bounding_box_center)/max_bounding_box_side_length",
                  exact_fields=["u=0.43*p_x-0.31*p_y+0.28*p_z", "u=p_x^2+0.7*p_y^2+0.5*p_z^2"],
                  forcing=["0", "-4.4/length^2"], gmsh=gmsh.__version__, scipy=scipy.__version__,
                  method="Scalar P1 isoparametric Tet4/Hex8/Pyramid5 basis; Gauss7 assembly, Gauss9 and Gauss11 independent L2 integration, SuperLU sparse direct solve", rows=rows)
    args.output_json.parent.mkdir(parents=True, exist_ok=True)
    args.output_json.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
