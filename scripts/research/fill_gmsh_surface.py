"""Fill an original, complete CAD surface without remeshing its boundary.

This creates a parametric Tet4 checkpoint for joint_tet_worker --seed.
A written checkpoint may still have deficient tetrahedra.
"""
import argparse
from pathlib import Path
from time import monotonic

import gmsh_surface_batches as batches
from gmsh_curve_order import _preserved_elements, _restore_preserved_element_tags, tagged_fingerprints


def generate(gmsh, source, mesh, binding, algorithm, output, report):
    from caelab_prep.adapters.gmsh_joint_repair import _measure, _save
    from caelab_prep.adapters.pyramid_free_provenance import read_seed_geometry_provenance

    if binding['source_policy'] != 'original_geometry' or read_seed_geometry_provenance(mesh) is not None:
        raise ValueError('Only an original-geometry surface can seed this exact CAD path')
    gmsh.option.setString('Geometry.OCCTargetUnit', 'MM')
    model = gmsh.model
    model.occ.importShapes(str(source), highestDimOnly=True)
    model.occ.synchronize()
    solid, = model.getEntities(3)
    domain = batches.domain_record(model)
    gmsh.merge(str(mesh))
    if batches.domain_record(model) != domain:
        raise ValueError('Surface MSH changed the original CAD domain')
    if binding['producer_inventory'] is not None and binding['producer_inventory'] != domain['inventory']:
        raise ValueError('CAD inventory differs from the surface producer')
    before = batches.fingerprints(model)
    faces = [tag for _, tag in model.getEntities(2)]
    if not all(row['elements'] for row in before['faces'].values()):
        raise ValueError('Cannot fill an incomplete surface')
    if not all(row['complete'] for row in batches.native_face_completion(model, faces).values()):
        raise ValueError('Surface does not match every original CAD wire')
    original = tagged_fingerprints(model)
    elements = _preserved_elements(model, ())
    report['triangles'] = sum(row['elements'] for row in before['faces'].values())
    report['settings'] = binding['settings']
    report['fields'] = batches.restore_meshing_settings(gmsh, binding, source)
    for name, value in {'Mesh.Algorithm3D': algorithm, 'Mesh.MeshOnlyEmpty': 1,
                        'Mesh.MeshOnlyVisible': 1, 'Mesh.Renumber': 0, 'Mesh.Optimize': 1,
                        'Mesh.OptimizeNetgen': 0, 'Mesh.SaveAll': 1, 'Mesh.SaveParametric': 1,
                        'Mesh.Binary': 1, 'Mesh.MshFileVersion': 4.1}.items():
        gmsh.option.setNumber(name, value)
    model.setVisibility(model.getEntities(), 0, recursive=False)
    model.setVisibility([solid], 1, recursive=False)
    report.update(stage='generating_volume')
    batches.atomic_json(output / 'report.json', report)
    model.mesh.generate(3)
    model.setVisibility(model.getEntities(), 1, recursive=False)
    report["restored_tags"] = _restore_preserved_element_tags(model, elements)
    if tagged_fingerprints(model) != original or batches.domain_record(model) != domain:
        raise ValueError('Filling the solid changed the prescribed surface or CAD')
    audit = _measure(model)
    if batches.digest(source) != binding['source_sha256'] or batches.digest(mesh) != binding['initial_mesh_sha256']:
        raise ValueError('CAD or surface input changed during generation')
    checked = output / 'verified.pending.msh'
    checkpoint = _save(gmsh, source, checked, audit, {})
    if tagged_fingerprints(model) != original or batches.domain_record(model) != domain:
        raise ValueError('Reopened volume changed the prescribed boundary IDs, geometry or CAD')
    checkpoint['path'] = 'seed.msh'
    checked.replace(output / checkpoint['path'])
    report.update(checkpoint=checkpoint, stage='partial' if audit['below'] else 'seed_quality_passed',
                  prescribed_surface_unchanged=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('source', 'mesh', 'record', 'output'):
        parser.add_argument(key, type=Path)
    parser.add_argument('--algorithm', choices=('delaunay', 'hxt', 'frontal'), default='delaunay')
    parser.add_argument('--seconds', type=float, default=120.)
    args = parser.parse_args()
    batches.configure_limits(args.seconds)
    import gmsh

    started = monotonic()
    binding = batches.normalize_record(batches.load_json(args.record), args.source, args.mesh)
    algorithm = {'delaunay': 1, 'hxt': 10, 'frontal': 4}[args.algorithm]
    args.output.mkdir(parents=True, exist_ok=False)
    report = dict(source_sha256=binding['source_sha256'], surface_sha256=binding['initial_mesh_sha256'],
                  algorithm=args.algorithm, gmsh=gmsh.__version__, stage='loading', accepted=False)
    batches.atomic_json(args.output / 'report.json', report)
    gmsh.initialize(['', '-nt', '1'], readConfigFiles=False, interruptible=False)
    try:
        generate(gmsh, args.source, args.mesh, binding, algorithm, args.output, report)
    except Exception as exc:
        report.update(stage='failed', error=str(exc))
        raise
    finally:
        gmsh.finalize()
        report.update(seconds=monotonic() - started)
        batches.atomic_json(args.output / 'report.json', report)
    return 2 if report['stage'] == 'partial' else 0


if __name__ == '__main__':
    raise SystemExit(main())
