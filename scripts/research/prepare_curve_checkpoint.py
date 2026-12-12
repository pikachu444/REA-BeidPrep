"""Create a fresh parametric Line2 checkpoint on one original CAD solid."""
import argparse
import math
from pathlib import Path

import gmsh_surface_batches as batches


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--size-mm', type=float, required=True)
    parser.add_argument('--min-mm', type=float, default=0.)
    parser.add_argument('--seconds', type=float, default=120.)
    args = parser.parse_args()
    if not (0 <= args.min_mm <= args.size_mm and math.isfinite(args.size_mm) and args.size_mm > 0):
        parser.error('Expected finite sizes with 0 <= min <= max and max > 0')
    batches.configure_limits(args.seconds)
    import gmsh

    source = args.source.resolve()
    if source.suffix.lower() not in {'.step', '.stp', '.brep'}:
        parser.error('Expected the original STEP or BREP')
    source_hash = batches.digest(source)
    args.output.mkdir(parents=True, exist_ok=False)
    settings = {'Mesh.MeshSizeMax': args.size_mm, 'Mesh.MeshSizeMin': args.min_mm,
                'Mesh.MeshSizeFromCurvature': 12., 'Mesh.MeshSizeFromPoints': 1.,
                'Mesh.MeshSizeExtendFromBoundary': 1., 'Mesh.Algorithm': 6.}
    gmsh.initialize(['', '-nt', '1'], readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setString('Geometry.OCCTargetUnit', 'MM')
        model = gmsh.model
        model.occ.importShapes(str(source), highestDimOnly=True)
        model.occ.synchronize()
        if len(model.getEntities(3)) != 1:
            raise ValueError('Expected a single CAD solid')
        for name, value in {**settings, 'Mesh.SaveAll': 1, 'Mesh.SaveParametric': 1,
                            'Mesh.Binary': 1, 'Mesh.MshFileVersion': 4.1}.items():
            gmsh.option.setNumber(name, value)
        model.mesh.generate(1)
        domain = batches.domain_record(model)
        pending = args.output / 'curves.pending.msh'
        model_before = batches.fingerprints(model)
        gmsh.write(str(pending))
        batches.verify_serialized_checkpoint(gmsh, source, pending, domain, model_before)
        if batches.digest(source) != source_hash:
            raise ValueError('Source changed during curve generation')
        mesh = args.output / 'curves.msh'
        pending.replace(mesh)
        batches.atomic_json(args.output / 'producer.json', dict(
            source_sha256=source_hash, mesh_sha256=batches.digest(mesh),
            source_policy='original_geometry', settings=settings, gmsh=gmsh.__version__,
            line_elements=len(model.mesh.getElementsByType(1)[0]), nodes=len(model.mesh.getNodes()[0]),
            full_mesh_accepted=False))
    finally:
        gmsh.finalize()


if __name__ == '__main__':
    main()
