"""CAD analysis meshes from a separately installed public Netgen/OCCT runtime.

This worker retains geometric face and volume region identities. Display
tessellation is never accepted as an analysis mesh. The subprocess boundary
also permits cancellation while OCCT or the mesher is executing native code.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import numpy as np


@dataclass(frozen=True)
class CadMesh:
    points: np.ndarray
    triangles: np.ndarray
    face_ids: np.ndarray
    tetrahedra: np.ndarray
    body_ids: np.ndarray
    boundary_edges: np.ndarray
    report: dict
    quads: np.ndarray = field(default_factory=lambda:np.empty((0,4),np.int64))
    quad_face_ids: np.ndarray = field(default_factory=lambda:np.empty(0,np.int64))
    boundary_edge_ids: np.ndarray = field(default_factory=lambda:np.empty(0,np.int64))
    triangle_thickness: np.ndarray = field(default_factory=lambda:np.empty(0,float))
    quad_thickness: np.ndarray = field(default_factory=lambda:np.empty(0,float))

    @property
    def dimension(self):
        return self.report['dimension']

    def blocks(self):
        return {'tetra': self.tetrahedra} if self.dimension == 3 else {'triangle': self.triangles,'quad':self.quads}


def _digest(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for data in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(data)
    return value.hexdigest()


def mesh_cad(path, *, size, dimension=2, grading=.3, segments_per_edge=1,
             curvature_safety=2, face_sizes=None, threads=1, timeout=None,
             cancel=None, output=None, brep_unit='mm',face_ids=None,edge_seeds=None,
             surface_mode='tri-only',structured=True,thickness_field=None,locked_boundary=None):
    """Generate and audit every imported face, with no automatic entity cap."""
    from .netgen_fill import _runtime
    source = Path(path).expanduser().resolve()
    if not source.is_file():
        raise ValueError('Choose an existing STEP, IGES or BREP file.')
    suffix = source.suffix.lower()
    aliases = {'.igs': '.iges', '.brp': '.brep'}
    suffix = aliases.get(suffix, suffix)
    if suffix not in {'.step', '.stp', '.iges', '.brep'}:
        raise ValueError('Supported CAD files are STEP, IGES and BREP.')
    if brep_unit not in {'mm', 'm', 'cm', 'um', 'in'}:
        raise ValueError('Declare a supported coordinate unit for unitless BREP geometry.')
    if dimension not in (2, 3):
        raise ValueError('Mesh dimension must be two or three.')
    if surface_mode not in {'tri-only','quad-dom','quad-only'}:
        raise ValueError('Choose Tri-Only, Quad-Dom or Quad-Only surface meshing.')
    if type(structured) is not bool:raise ValueError('Structured surface preference must be boolean.')
    if dimension==3 and (face_ids is not None or surface_mode!='tri-only'):
        raise ValueError('A volume mesh needs the complete boundary and triangular surface facets.')
    if face_ids is not None and (not isinstance(face_ids,(list,tuple)) or not face_ids or
            any(type(i) is not int or i<0 for i in face_ids) or len(set(face_ids))!=len(face_ids)):
        raise ValueError('Select distinct zero-based CAD face IDs.')
    seeds={}
    for edge,seed in (edge_seeds or {}).items():
        if type(edge) is not int or edge<0 or not isinstance(seed,dict) or set(seed)-{'n_nodes','bias'}:
            raise ValueError('Edge seeds require zero-based CAD edge IDs and node count/bias.')
        count=seed.get('n_nodes');bias=seed.get('bias',1.)
        if type(count) is not int or count<2 or not np.isfinite(bias) or bias<=0:
            raise ValueError('An edge seed needs at least two nodes and positive finite bias.')
        seeds[str(edge)]={'n_nodes':count,'bias':float(bias)}
    if not np.isfinite([size, grading, segments_per_edge, curvature_safety]).all() or min(size, grading, segments_per_edge, curvature_safety) <= 0:
        raise ValueError('Mesh size, grading, edge segments and curvature safety must be positive.')
    if type(threads) is not int or threads < 1:
        raise ValueError('Thread count must be a positive integer.')
    if timeout is not None and (not np.isfinite(timeout) or timeout <= 0):
        raise ValueError('Timeout must be positive, or None for no time limit.')
    local_sizes = {}
    for face, value in (face_sizes or {}).items():
        if type(face) is not int or face < 0 or not np.isfinite(value) or value <= 0:
            raise ValueError('Local face sizes require zero-based integer face IDs and positive sizes.')
        local_sizes[str(face)] = float(value)
    before = _digest(source)
    if locked_boundary is not None:
        if dimension != 2 or not isinstance(locked_boundary, dict) or locked_boundary.get('source_sha256') != before:
            raise ValueError('Locked surface boundaries must refer to this exact CAD source.')
        if not isinstance(locked_boundary.get('nodes'), dict) or not isinstance(locked_boundary.get('segments'), list):
            raise ValueError('Locked surface boundaries need exact native nodes and face-paired segments.')
    if thickness_field is not None:
        from .cad_thickness import validate_field
        validate_field(thickness_field,source_sha256=before,length_unit=brep_unit if suffix=='.brep' else 'mm')
        if dimension!=2:raise ValueError('A wall thickness field applies to surface analysis elements.')
    python, env, prefix = _runtime()
    from .worker_paths import source_root,worker_script
    env['PYTHONPATH']=os.pathsep.join([str(source_root()),env.get('PYTHONPATH','')])
    with tempfile.TemporaryDirectory(prefix='caelab-cad-mesh-') as temporary:
        folder = Path(temporary)
        copied = folder / ('source' + suffix)
        shutil.copyfile(source, copied)
        if _digest(copied) != before or _digest(source) != before:
            raise RuntimeError('The CAD source changed while creating the input snapshot.')
        request = {'path': str(copied), 'size': float(size), 'dimension': dimension,
                   'grading': float(grading), 'segmentsperedge': float(segments_per_edge),
                   'curvaturesafety': float(curvature_safety), 'face_sizes': local_sizes,
                   'threads': threads,'face_ids':face_ids,'edge_seeds':seeds,'surface_mode':surface_mode,'structured':structured,
                   'thickness_field':thickness_field,'locked_boundary':locked_boundary,
                   'coordinate_unit':brep_unit if suffix == '.brep' else 'mm'}
        (folder / 'request.json').write_text(json.dumps(request), encoding='utf8')
        log_path = folder / 'worker.log'
        with log_path.open('wb') as log:
            process = subprocess.Popen([python, str(worker_script('caelab_prep.reconstruction.cad_meshing')), '--worker', str(folder)],
                                       env=env, stdout=log, stderr=subprocess.STDOUT,
                                       stdin=subprocess.DEVNULL)
            started = time.monotonic()
            try:
                while process.poll() is None:
                    if cancel is not None and cancel.is_set():
                        raise InterruptedError('CAD meshing cancelled.')
                    if timeout is not None and time.monotonic() - started > timeout:
                        raise TimeoutError('CAD meshing exceeded the requested time limit.')
                    if cancel is not None:
                        cancel.wait(.05)
                    else:
                        time.sleep(.05)
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        process.kill(); process.wait()
        text = log_path.read_text(errors='replace')
        if process.returncode != 0:
            raise RuntimeError(f'CAD meshing failed (exit {process.returncode}):\n{text[-12000:]}')
        if cancel is not None and cancel.is_set():
            raise InterruptedError('CAD meshing cancelled.')
        report = json.loads((folder / 'report.json').read_text())
        report.update(source_path=str(source), source_sha256=before, runtime=prefix,
                      elapsed_seconds=time.monotonic() - started,
                      coordinate_unit=brep_unit if suffix == '.brep' else 'mm')
        if _digest(source) != before:
            raise RuntimeError('The CAD source changed during meshing.')
        with np.load(folder / 'mesh.npz', allow_pickle=False) as data:
            arrays = {name: data[name].copy() for name in data.files}
        result = CadMesh(**arrays, report=report)
        _audit(result)
        if output is not None:
            destination = Path(output)
            destination.mkdir(parents=True, exist_ok=False)
            np.savez_compressed(destination / 'mesh.npz', **arrays)
            (destination / 'report.json').write_text(json.dumps(report, indent=2), encoding='utf8')
            shutil.copyfile(copied, destination / ('source' + suffix))
            shutil.copyfile(log_path, destination / 'worker.log')
        return result


def _audit(mesh):
    p = mesh.points
    if p.ndim != 2 or p.shape[1] != 3 or not len(p) or not np.isfinite(p).all():
        raise RuntimeError('The mesher returned invalid coordinates.')
    for cells, arity, tags in ((mesh.triangles, 3, mesh.face_ids), (mesh.quads,4,mesh.quad_face_ids),(mesh.tetrahedra, 4, mesh.body_ids)):
        if cells.ndim != 2 or cells.shape[1] != arity or cells.dtype.kind not in 'iu' or len(cells) != len(tags):
            raise RuntimeError('The mesher returned invalid topology or region coverage.')
        if len(cells) and (cells.min() < 0 or cells.max() >= len(p)):
            raise RuntimeError('The mesher returned an out-of-range node index.')
    if not len(mesh.triangles)+len(mesh.quads):
        raise RuntimeError('No analysis surface elements were generated.')
    if mesh.report.get('thickness_mapping') is not None:
        for values,cells in ((mesh.triangle_thickness,mesh.triangles),(mesh.quad_thickness,mesh.quads)):
            if values.shape!=(len(cells),) or np.isinf(values).any() or np.any(values[np.isfinite(values)]<=0):
                raise RuntimeError('Invalid per-element CAD thickness field.')
            if mesh.report['thickness_mapping']['adoptable'] and not np.isfinite(values).all():
                raise RuntimeError('An adoptable CAD thickness field must cover every element.')
    tri = p[np.vstack((mesh.triangles,mesh.quads[:,[0,1,2]],mesh.quads[:,[0,2,3]]))]
    areas = np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1) / 2
    if np.any(areas <= 0) or not np.isfinite(areas).all():
        raise RuntimeError('The mesher returned degenerate surface elements.')
    expected = set(mesh.report.get('selected_face_ids',range(mesh.report['face_count'])))
    actual=set(map(int,np.r_[mesh.face_ids,mesh.quad_face_ids]))
    if actual != expected:
        raise RuntimeError(f'Incomplete CAD face coverage: missing {sorted(expected - actual)}; unexpected {sorted(actual-expected)}.')
    if mesh.dimension == 3:
        if not len(mesh.tetrahedra):
            raise RuntimeError('No analysis volume elements were generated.')
        q = p[mesh.tetrahedra]
        volumes = np.linalg.det(np.stack((q[:, 1] - q[:, 0], q[:, 2] - q[:, 0], q[:, 3] - q[:, 0]), axis=1)) / 6
        if np.any(volumes <= 0) or not np.isfinite(volumes).all():
            raise RuntimeError('The mesher returned inverted or degenerate tetrahedra.')
        if set(map(int, mesh.body_ids)) != set(range(mesh.report['solid_count'])):
            raise RuntimeError('The mesher omitted or added a CAD body.')
        mesh.report['mesh_volume'] = float(volumes.sum())
    mesh.report['mesh_area'] = float(areas.sum())


def _worker(folder):
    # The worker is a script so imports do not rely on the caller's cwd.
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
    import netgen
    from netgen.occ import OCCGeometry,Compound
    from netgen.meshing import MeshingStep
    request = json.loads((folder / 'request.json').read_text())
    # Netgen's dim=2 means planar geometry: it copies/reverses negative-Z
    # faces and can split their shared CAD edges. A surface analysis mesh of
    # 3D CAD retains dim=3 geometry and stops at MESHSURFACE below.
    complete = OCCGeometry(request['path'], dim=3)
    face_count, solid_count = len(complete.faces), len(complete.solids)
    if not face_count or (request['dimension'] == 3 and not solid_count):
        raise ValueError('The CAD source has no faces or no solid for a volume mesh.')
    chosen=request.get('face_ids')
    chosen=list(range(face_count)) if chosen is None else chosen
    if any(i>=face_count for i in chosen):raise ValueError('Selected CAD face does not exist.')
    geometry=complete if request.get('face_ids') is None else OCCGeometry(Compound([complete.faces[i] for i in chosen]),dim=3)
    original_faces={face:i for i,face in enumerate(complete.faces)}
    # Ownership comes from the complete source topology, not the selected-face
    # compound. Two solids in one STEP must never acquire the same body label.
    cad_face_bodies=[[] for _ in range(face_count)];cad_bodies={}
    for kind,shapes in (('solid',complete.solids),('shell',complete.shape.shells)):
        for index,shape in enumerate(shapes):
            members=sorted({original_faces[face] for face in shape.faces})
            if kind=='shell':members=[face for face in members if not cad_face_bodies[face]]
            if not members:continue
            identity=f'{kind}:{index}'
            cad_bodies[identity]={'kind':kind,'index':index,'face_ids':members}
            for face in members:cad_face_bodies[face].append(identity)
    for face,owners in enumerate(cad_face_bodies):
        if not owners:
            identity=f'face:{face}';owners.append(identity)
            cad_bodies[identity]={'kind':'face','index':face,'face_ids':[face]}
    face_map=[original_faces[face] for face in geometry.faces]
    original_edges={edge:i for i,edge in enumerate(complete.edges)}
    edge_map=[original_edges[edge] for edge in geometry.edges]
    from caelab_prep.reconstruction.surface_geometry import seed_parameters,convert_face_quads
    from caelab_prep.reconstruction.structured_surface import classify_faces,assign_intervals,mapped_face
    candidates=[];structured_reasons={};effective_seeds=dict(request.get('edge_seeds',{}))
    locked_partitions={}
    if request.get('locked_boundary') is not None:
        from caelab_prep.reconstruction.cad_boundary_constraints import recover_partitions
        locked_partitions=recover_partitions(complete,request['locked_boundary'],source_unit=request['coordinate_unit'])
        for edge,values in locked_partitions.items():
            effective_seeds[str(edge)]={'n_nodes':len(values)+2,'bias':1.,'preserved':True}
    if request.get('structured',True) and request.get('surface_mode','tri-only')!='tri-only':
        candidates,structured_reasons=classify_faces(complete,face_ids=chosen)
        edge_sizes={}
        for candidate in candidates:
            local_size=request['face_sizes'].get(str(candidate.face_index),request['size'])
            for side in candidate.sides:
                for edge,_ in side.edges:edge_sizes[edge]=min(edge_sizes.get(edge,local_size),local_size)
        counts,candidates,rejected=assign_intervals(candidates,{i:float(e.mass) for i,e in enumerate(complete.edges)},request['size'],
            fixed={int(key):seed['n_nodes']-1 for key,seed in effective_seeds.items()},edge_sizes=edge_sizes)
        structured_reasons.update(rejected)
        for edge,count in counts.items():effective_seeds.setdefault(str(edge),{'n_nodes':count+1,'bias':1.})
    for key,seed in effective_seeds.items():
        edge=int(key)
        if edge not in edge_map:raise ValueError(f'Edge seed {edge} is outside the selected CAD faces.')
        geometry.edges[edge_map.index(edge)].partition=(locked_partitions[edge] if edge in locked_partitions
            else seed_parameters(complete.edges[edge],seed['n_nodes'],seed['bias']))
    # OCCGeometry captures shape properties while constructing its edge graph.
    # Rebuild after assigning exact partitions so seeds reach the actual mesher.
    if effective_seeds:
        geometry=OCCGeometry(geometry.shape,dim=3)
        face_map=[original_faces[face] for face in geometry.faces]
        edge_map=[original_edges[edge] for edge in geometry.edges]
    for face, size in request['face_sizes'].items():
        if int(face) not in face_map:raise ValueError(f'Unknown CAD face {face}.')
        geometry.SetFaceMeshsize(face_map.index(int(face)), size)
    parameters = dict(maxh=request['size'], grading=request['grading'],
                      segmentsperedge=request['segmentsperedge'], curvaturesafety=request['curvaturesafety'])
    parameters['facethreads'] = request['threads']
    if request['dimension'] == 2:
        parameters['perfstepsend'] = MeshingStep.MESHSURFACE
    mesh = geometry.GenerateMesh(**parameters)
    points = np.asarray([tuple(p.p) for p in mesh.Points()], dtype=float).reshape(-1, 3)
    triangles, faces, tetrahedra, bodies, edges,edge_ids,uv_rows = [], [], [], [], [],[],[]
    for element in mesh.Elements2D():
        row = [int(v.nr) - 1 for v in element.vertices]
        if len(row) != 3:
            raise ValueError('Unexpected surface element topology; no elements were discarded.')
        triangles.append(row)
        faces.append(face_map[int(mesh.FaceDescriptor(element.index).surfnr) - 1])
        uv_rows.append(element.uv)
    for element in mesh.Elements3D():
        row = [int(v.nr) - 1 for v in element.vertices]
        if len(row) != 4:
            raise ValueError('Unexpected volume element topology; no elements were discarded.')
        tetrahedra.append([row[0], row[2], row[1], row[3]])
        bodies.append(int(element.index) - 1)
    for element in mesh.Elements1D():
        row = [int(v.nr) - 1 for v in element.vertices]
        if len(row) != 2:
            raise ValueError('Unexpected CAD edge topology.')
        edges.append(row)
        edge_ids.append(edge_map[int(mesh.EdgeDescriptor(element.index).edgenr)-1])
    reference_points=points;reference_triangles=triangles;reference_faces=faces
    quads=[];quad_faces=[];face_diagnostics={}
    if request.get('surface_mode','tri-only')!='tri-only':
        from collections import defaultdict
        by_face=defaultdict(list)
        for index,face in enumerate(faces):by_face[face].append(index)
        boundary_nodes={node for row in edges for node in row}
        by_edge=defaultdict(set)
        for edge,row in zip(edge_ids,edges):by_edge[edge].add(tuple(sorted(row)))
        edge_chains={}
        for edge in {item[0] for candidate in candidates for side in candidate.sides for item in side.edges}:
            adjacency=defaultdict(set)
            for a,b in by_edge[edge]:adjacency[a].add(b);adjacency[b].add(a)
            ends=[node for node,neighbors in adjacency.items() if len(neighbors)==1]
            if len(ends)!=2 or any(len(v)>2 for v in adjacency.values()):continue
            start=np.asarray(tuple(complete.edges[edge].start))
            first=min(ends,key=lambda n:np.linalg.norm(points[n]-start));chain=[first];visited={first};previous=None
            while True:
                neighbors=adjacency[chain[-1]]-({previous} if previous is not None else set())
                if not neighbors:break
                node=next(iter(neighbors))
                if node in visited:break
                previous=chain[-1];chain.append(node);visited.add(node)
            if len(chain)==len(adjacency):edge_chains[edge]=chain
        mapped_candidates={candidate.face_index:candidate for candidate in candidates}
        out_points=points.tolist();out_triangles=[];out_faces=[]
        for original_face in chosen:
            indices=by_face[original_face]
            source_tri=np.asarray([triangles[i] for i in indices],np.int64)
            used=np.unique(source_tri);local={int(n):i for i,n in enumerate(used)}
            compact=np.asarray([[local[n] for n in row] for row in source_tri],np.int32)
            uv=np.zeros((len(used),2))
            for index in indices:
                for node,value in zip(triangles[index],uv_rows[index]):uv[local[node]]=value
            if original_face in mapped_candidates:
                try:
                    face=complete.faces[original_face]
                    grid,bound= mapped_face(face,mapped_candidates[original_face],edge_chains,points,
                        {int(node):uv[local[int(node)]] for node in used})
                    source_vertices=points[source_tri[0]];reference_uv=np.mean(uv[compact[0]],axis=0)
                    n=face.surf.Normal(float(reference_uv[0]),float(reference_uv[1]));normal=np.array([n[0],n[1],n[2]])
                    sign=np.dot(np.cross(source_vertices[1]-source_vertices[0],source_vertices[2]-source_vertices[0]),normal)
                    first=grid.points[grid.quads[0]];centre_uv=grid.uv[grid.quads[0]].mean(axis=0)
                    n=face.surf.Normal(float(centre_uv[0]),float(centre_uv[1]));normal=np.array([n[0],n[1],n[2]])
                    grid_sign=np.dot(np.cross(first[1]-first[0],first[3]-first[0]),normal)
                    cells=grid.quads if sign*grid_sign>0 else grid.quads[:,[0,3,2,1]]
                    global_ids=[]
                    for node,position in enumerate(grid.points):
                        if node in bound:global_ids.append(bound[node])
                        else:global_ids.append(len(out_points));out_points.append(position.tolist())
                    quads.extend([[global_ids[n] for n in row] for row in cells]);quad_faces.extend([original_face]*len(cells))
                    face_diagnostics[str(original_face)]={'triangles':0,'quads':len(cells),'structured':True,
                        'grid_shape':list(grid.shape),'minimum_scaled_jacobian':grid.minimum_scaled_jacobian}
                    continue
                except ValueError as exc:structured_reasons[original_face]=str(exc)
            boundary={local[int(n)] for n in used if int(n) in boundary_nodes}
            xyz,new_tri,new_quad,diagnostic=convert_face_quads(points[used],compact,uv,
                complete.faces[original_face],boundary,target_size=request['face_sizes'].get(str(original_face),request['size']),mode=request['surface_mode'])
            global_ids=used.tolist()+list(range(len(out_points),len(out_points)+len(xyz)-len(used)))
            for local_index,node in enumerate(used):out_points[node]=xyz[local_index].tolist()
            out_points.extend(xyz[len(used):].tolist())
            out_triangles.extend([[global_ids[n] for n in row] for row in new_tri]);out_faces.extend([original_face]*len(new_tri))
            quads.extend([[global_ids[n] for n in row] for row in new_quad]);quad_faces.extend([original_face]*len(new_quad))
            face_diagnostics[str(original_face)]={'triangles':len(new_tri),'quads':len(new_quad),'diagnostic':diagnostic,
                'structured':False,'structured_reason':structured_reasons.get(original_face,'Structured meshing was not requested.')}
        points=np.asarray(out_points);triangles=out_triangles;faces=out_faces
    arrays = dict(points=points, triangles=np.asarray(triangles, np.int64).reshape(-1, 3),
                  face_ids=np.asarray(faces, np.int64), tetrahedra=np.asarray(tetrahedra, np.int64).reshape(-1, 4),
                  body_ids=np.asarray(bodies, np.int64), boundary_edges=np.asarray(edges, np.int64).reshape(-1, 2),
                  boundary_edge_ids=np.asarray(edge_ids,np.int64),quads=np.asarray(quads,np.int64).reshape(-1,4),
                  quad_face_ids=np.asarray(quad_faces,np.int64))
    if candidates:
        active_mask=np.zeros(len(points),bool)
        for key in ('triangles','quads','tetrahedra','boundary_edges'):active_mask[arrays[key].ravel()]=True
        active=np.flatnonzero(active_mask)
        remap=np.full(len(points),-1,np.int64);remap[active]=np.arange(len(active));arrays['points']=points[active]
        for key in ('triangles','quads','tetrahedra','boundary_edges'):arrays[key]=remap[arrays[key]]
    thickness_report=None
    if request.get('thickness_field') is not None:
        from caelab_prep.reconstruction.cad_thickness import map_mesh_thickness
        values,thickness_report=map_mesh_thickness(complete,request['thickness_field'],arrays['points'],arrays['triangles'],arrays['face_ids'],
            arrays['quads'],arrays['quad_face_ids'],reference_points,reference_triangles,reference_faces,uv_rows)
        arrays.update(triangle_thickness=values['triangle'],quad_thickness=values['quad'])
    report = {'schema_version': 1, 'dimension': request['dimension'], 'face_count': face_count,
              'solid_count': solid_count, 'netgen_version': netgen.config.version,
              'parameters': parameters, 'face_sizes': request['face_sizes'],
              'cad_face_areas': [float(face.mass) for face in complete.faces],
              'cad_face_bodies':cad_face_bodies,'cad_bodies':cad_bodies,
              'cad_body_volumes': [float(solid.mass) for solid in geometry.solids],
              'native_tetra_to_positive_determinant': [0, 2, 1, 3], 'display_only': False,
              'selected_face_ids':chosen,'edge_count':len(complete.edges),'edge_seeds':request.get('edge_seeds',{}),
              'effective_edge_seeds':effective_seeds,'structured_requested':request.get('structured',True),
              'preserved_edge_partitions':{str(edge):values.tolist() for edge,values in locked_partitions.items()},
              'surface_mode':request.get('surface_mode','tri-only'),'face_diagnostics':face_diagnostics,
              'thickness_mapping':thickness_report,
              'remaining_triangle_count':len(triangles)}
    report['parameters'].pop('perfstepsend', None)
    result = CadMesh(**arrays, report=report)
    _audit(result)
    np.savez_compressed(folder / 'mesh.npz', **arrays)
    (folder / 'report.json').write_text(json.dumps(report, indent=2), encoding='utf8')


if __name__ == '__main__':
    if len(sys.argv) != 3 or sys.argv[1] != '--worker':
        raise SystemExit('This module is an isolated CAD mesh worker.')
    _worker(Path(sys.argv[2]))
