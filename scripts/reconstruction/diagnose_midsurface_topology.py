"""Read-only bounded diagnosis of source wall pairs and saved medial topology."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[2]


def save(path,value):
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')


def edge_consistency(shape,count=101):
    import numpy as np
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.BRepAdaptor import BRepAdaptor_Curve
    from OCC.Core.TopExp import TopExp_Explorer
    from OCC.Core.TopAbs import TopAbs_EDGE
    from OCC.Core.TopoDS import topods
    from caelab_prep.reconstruction.cad.midsurface import _faces
    from caelab_prep.reconstruction.cad.audit import surface_area
    records=[]
    for face_index,face in enumerate(_faces(shape)):
        surface=BRep_Tool.Surface(face);edges=[];explorer=TopExp_Explorer(face,TopAbs_EDGE)
        while explorer.More():
            edge=topods.Edge(explorer.Current());explorer.Next()
            if any(edge.IsSame(old) for old in edges):continue
            edges.append(edge)
        for index,edge in enumerate(edges):
            if BRep_Tool.Degenerated(edge):continue
            curve=BRepAdaptor_Curve(edge);lo,hi=curve.FirstParameter(),curve.LastParameter()
            pcurve,first,last=BRep_Tool.CurveOnSurface(edge,face)
            errors=[]
            if pcurve is not None:
                for parameter in np.linspace(lo,hi,count):
                    uv=pcurve.Value(float(parameter))
                    errors.append(curve.Value(float(parameter)).Distance(surface.Value(uv.X(),uv.Y())))
            records.append(dict(face=face_index,edge=index,curve_range=[lo,hi],pcurve_range=[first,last],
                same_parameter=BRep_Tool.SameParameter(edge),same_range=BRep_Tool.SameRange(edge),
                tolerance=BRep_Tool.Tolerance(edge),surface_type=surface.DynamicType().Name(),
                face_tolerance=BRep_Tool.Tolerance(face),maximum_same_parameter_distance=max(errors,default=None)))
    return dict(area=surface_area(shape),edges=records)


def uv_footprint(face,parameter_bounds=None):
    from caelab_prep.reconstruction.cad.curved_junctions import parameter_footprint
    return parameter_footprint(face,parameter_bounds)


def partition_probe(source,candidate,indices,fit_checkpoint=None,anchor_owners=None):
    import numpy as np
    from collections import Counter
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCC.Core.BRepExtrema import BRepExtrema_DistShapeShape
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.BRepTools import breptools
    from OCC.Core.GeomAPI import GeomAPI_ProjectPointOnSurf
    from OCC.Core.BRepClass import BRepClass_FaceClassifier
    from OCC.Core.TopAbs import TopAbs_IN,TopAbs_ON
    from OCC.Core.gp import gp_Pnt2d
    from caelab_prep.reconstruction.cad.midsurface import _faces,_measure
    from caelab_prep.reconstruction.cad.audit import surface_sample_report
    targets=[_faces(source)[i] for i in indices];records=[]
    source_bounds={index:list(breptools.UVBounds(face)) for index,face in zip(indices,targets)}
    fit_bounds=None
    if fit_checkpoint:
        manifest=json.loads(Path(fit_checkpoint).read_text())
        fit_bounds=manifest['fingerprint']['parameter_bounds'][2]
    for index,face in enumerate(_faces(candidate)):
        skin=_measure(face,index);points,sampling=surface_sample_report(face,5)
        distances=[];locations=[];anchor_records=[]
        for point in points:
            vertex=BRepBuilderAPI_MakeVertex(point).Vertex();row=[]
            for target in targets:
                query=BRepExtrema_DistShapeShape(vertex,target)
                if not query.IsDone():raise ValueError('Source-skin ownership distance failed')
                row.append(query.Value())
            distances.append(row);locations.append(list(point.Coord()))
            if anchor_owners:
                owner=anchor_owners[index];target=targets[indices.index(owner)]
                projection=GeomAPI_ProjectPointOnSurf(point,BRep_Tool.Surface(face))
                if not projection.NbPoints():raise ValueError('Candidate self projection failed')
                u,v=projection.LowerDistanceParameters()
                if owner==indices[0] and fit_bounds:
                    u=fit_bounds[0]+u*(fit_bounds[1]-fit_bounds[0])
                    v=fit_bounds[2]+v*(fit_bounds[3]-fit_bounds[2])
                classifier=BRepClass_FaceClassifier(target,gp_Pnt2d(u,v),1e-7)
                anchor_records.append(dict(uv=[u,v],state=int(classifier.State()),
                    in_source_trim=classifier.State() in (TopAbs_IN,TopAbs_ON)))
        values=np.asarray(distances)
        labels=[f'{indices[int(np.argmin(row[:2]))]}/{indices[2+int(np.argmin(row[2:]))]}' for row in values]
        uv=list(breptools.UVBounds(face));anchor_bounds=None
        if fit_bounds:
            anchor_bounds=[fit_bounds[0]+uv[0]*(fit_bounds[1]-fit_bounds[0]),
                           fit_bounds[0]+uv[1]*(fit_bounds[1]-fit_bounds[0]),
                           fit_bounds[2]+uv[2]*(fit_bounds[3]-fit_bounds[2]),
                           fit_bounds[2]+uv[3]*(fit_bounds[3]-fit_bounds[2])]
        footprint_record=None
        if anchor_owners:
            try:
                owner=anchor_owners[index]
                source_footprint=uv_footprint(targets[indices.index(owner)])
                child_footprint=uv_footprint(face,fit_bounds if owner==indices[0] else None)
                query=BRepExtrema_DistShapeShape(source_footprint,child_footprint)
                footprint_record=dict(done=query.IsDone(),distance=query.Value() if query.IsDone() else None)
            except (ValueError,RuntimeError) as exc:
                footprint_record=dict(done=False,error=str(exc))
        records.append(dict(face=index,area=skin.area,centre=skin.centre.tolist(),sample_count=len(points),
            uv_bounds=uv,support_bounds=list(BRep_Tool.Surface(face).Bounds()),
            normalized_fit_anchor_bounds=anchor_bounds,
            anchor_owner=None if not anchor_owners else anchor_owners[index],
            source_trim_anchor_classifications=anchor_records,
            exact_pcurve_footprint_distance=footprint_record,
            sampling=sampling,nearest_outer_inner_pairs=dict(Counter(labels)),
            outer_gap_range=[float(np.min(values[:,0]-values[:,1])),float(np.max(values[:,0]-values[:,1]))],
            inner_gap_range=[float(np.min(values[:,2]-values[:,3])),float(np.max(values[:,2]-values[:,3]))],
            positions=locations,distances=distances))
    return dict(source_faces=indices,source_uv_bounds=source_bounds,fit_parameter_bounds=fit_bounds,faces=records,
        limitation='Finite exact trimmed-source-face distance samples; ownership observations, not deletion or a coverage proof')


def junction_surfaces(shape,indices,folder,domain='trimmed'):
    """Isolate support intersection accuracy; these are not replacement faces."""
    import numpy as np
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.BRepTools import breptools
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCC.Core.BRepAlgoAPI import BRepAlgoAPI_Section
    from OCC.Core.BRepAdaptor import BRepAdaptor_Curve
    from OCC.Core.BRepExtrema import BRepExtrema_DistShapeShape
    from OCC.Core.TopExp import TopExp_Explorer
    from OCC.Core.TopAbs import TopAbs_EDGE
    from OCC.Core.TopoDS import topods
    from caelab_prep.reconstruction.cad.midsurface import _faces
    from caelab_prep.reconstruction.cad.io import write_brep
    all_faces=_faces(shape);faces=[];domains=[]
    for index in indices:
        face=all_faces[index]
        surface=BRep_Tool.Surface(face);trimmed=breptools.UVBounds(face);support=surface.Bounds()
        selected=trimmed if domain=='trimmed' else support
        if not np.isfinite(selected).all() or max(abs(value) for value in selected)>1e50:
            raise ValueError('Support extension requires an existing finite surface domain')
        domains.append(dict(index=index,trimmed=trimmed,support=support,selected=selected))
        faces.append(BRepBuilderAPI_MakeFace(surface,*selected,1e-7).Face())
    save(folder/'junction-domains.json',dict(domain=domain,faces=domains))
    distance=BRepExtrema_DistShapeShape(faces[0],faces[1])
    save(folder/'junction-distance.json',dict(done=distance.IsDone(),minimum_distance=distance.Value() if distance.IsDone() else None))
    records=[]
    for approximation in (True,False):
        started=time.monotonic();name='approximate' if approximation else 'unapproximated'
        save(folder/f'{name}-started.json',dict(source_faces=indices,approximation=approximation,
             purpose='Intersection of saved output supports over their UV rectangles; not a trimming or coverage repair'))
        section=BRepAlgoAPI_Section(faces[0],faces[1],False)
        section.SetNonDestructive(True);section.SetRunParallel(False)
        section.Approximation(approximation);section.ComputePCurveOn1(True);section.ComputePCurveOn2(True)
        section.Build()
        record=dict(approximation=approximation,done=section.IsDone(),seconds=time.monotonic()-started,edges=[])
        if section.IsDone():
            write_brep(section.Shape(),folder/f'{name}-section.brep')
            explorer=TopExp_Explorer(section.Shape(),TopAbs_EDGE)
            while explorer.More():
                edge=topods.Edge(explorer.Current());explorer.Next()
                curve=BRepAdaptor_Curve(edge);lo,hi=curve.FirstParameter(),curve.LastParameter()
                pcurves=[BRep_Tool.CurveOnSurface(edge,face)[0] for face in faces]
                errors=[];mutual=[]
                for parameter in np.linspace(lo,hi,129):
                    point=curve.Value(float(parameter));surface_points=[]
                    for face,pcurve in zip(faces,pcurves):
                        if pcurve is None:continue
                        uv=pcurve.Value(float(parameter));surface_point=BRep_Tool.Surface(face).Value(uv.X(),uv.Y())
                        surface_points.append(surface_point);errors.append(point.Distance(surface_point))
                    if len(surface_points)==2:mutual.append(surface_points[0].Distance(surface_points[1]))
                record['edges'].append(dict(range=[lo,hi],tolerance=BRep_Tool.Tolerance(edge),
                    pcurves_present=[p is not None for p in pcurves],
                    max_curve_surface_distance=max(errors,default=None),max_between_surfaces=max(mutual,default=None)))
        records.append(record);save(folder/'junction-sections.json',records)


def replay_junctions(shape,skins,walls,edge_owners,request,folder):
    """Rebuild only changed junction participants; retain saved other faces."""
    import numpy as np
    from OCC.Core.BRep import BRep_Tool,BRep_Builder
    from OCC.Core.BRepTools import breptools
    from OCC.Core.BRepCheck import BRepCheck_Analyzer
    from OCC.Core.TopoDS import TopoDS_Compound
    from caelab_prep.reconstruction.cad.midsurface import _faces,_offset_face,_imprint
    from caelab_prep.reconstruction.cad.curved_junctions import ParameterAnchor,extend_offset_junctions,filter_external_extensions
    from caelab_prep.reconstruction.cad.freeform import _support_bounds,_SupportProjector,_xyz,_boundary_samples
    from caelab_prep.reconstruction.cad.audit import topology_summary,surface_samples,surface_area
    from caelab_prep.reconstruction.cad.io import read_shape,write_brep
    write_brep(shape,folder/'original-before.brep')
    saved=read_shape(request['midsurface']);saved_faces=_faces(saved)
    properties=json.loads(Path(request['replay_whole']).read_text())['solids'][0]['face_properties']
    if len(saved_faces)!=len(properties):raise ValueError('Saved whole BREP and ownership table do not agree')
    source_index=request['fit_source_faces'][0]
    fitted_wall=next(wall for wall in walls if source_index in wall.sources)
    replacement_ids=set(request['replace_offset_walls'])|{fitted_wall.index}
    built=[];built_walls=[];anchors={}
    for face,record in zip(saved_faces,properties):
        if record['wall_id'] in replacement_ids:continue
        built.append(face);built_walls.append(walls[record['wall_id']])
    fit_bounds=tuple(json.loads(Path(request['fit_checkpoint']).read_text())['fingerprint']['parameter_bounds'][2])
    fitted_wall.kind='fitted'
    for face in _faces(read_shape(request['pair_midsurface'])):
        anchors[len(built)]=ParameterAnchor(skins[source_index].shape,source_index,fit_bounds)
        built.append(face);built_walls.append(fitted_wall)
    for wall_index in request['replace_offset_walls']:
        wall=walls[wall_index]
        if len(wall.sources)!=1:raise ValueError('Changed offset wall must have one source anchor')
        source=skins[wall.sources[0]]
        for face in _offset_face(source,wall):
            anchors[len(built)]=ParameterAnchor(source.shape,source.index)
            built.append(face);built_walls.append(wall)
    built,provenance,active,extensions=extend_offset_junctions(built,built_walls,anchors,skins,edge_owners,shape,lambda:None)
    built_walls=[built_walls[index] for index in provenance]
    save(folder/'replay-preparation.json',dict(replaced_wall_ids=sorted(replacement_ids),
        input_faces=len(saved_faces),built_faces=len(built),extensions=extensions,
        purpose='Saved-whole topology replay with only changed junction participants rebuilt; no midpoint fit'))
    history=[];joined=_imprint(built,1e-6,history)
    write_brep(joined,folder/'replay-before-filter.brep')
    kept,exclusions=filter_external_extensions(_faces(joined),history,active)
    output=TopoDS_Compound();builder=BRep_Builder();builder.MakeCompound(output)
    for face in kept:builder.Add(output,face)
    write_brep(output,folder/'replay-midsurface.brep')
    save(folder/'replay-consistency.json',edge_consistency(output))
    projectors=[]
    for index in request['fit_source_faces']:
        face=skins[index].shape;surface=BRep_Tool.Surface(face)
        projectors.append(_SupportProjector(surface,_support_bounds(surface,breptools.UVBounds(face),.25)))
    records=[];fitted_audits=[]
    for index,face in enumerate(_faces(output)):
        owner_indices={owner for child,owner in history if child.IsSame(face)}
        owner_ids=sorted({built_walls[owner].index for owner in owner_indices})
        records.append(dict(face=index,wall_ids=owner_ids,area=surface_area(face)))
        if owner_ids!=[fitted_wall.index]:continue
        record=dict(face=index,wall_id=fitted_wall.index)
        for tag,points in [('interior',surface_samples(face,51)),('boundary',_boundary_samples(face,101))]:
            errors=[]
            for point in points:
                xyz=_xyz(point)
                errors.append(abs(float(np.linalg.norm(xyz-projectors[0](xyz)))-float(np.linalg.norm(xyz-projectors[1](xyz)))))
            record[tag]=dict(samples=len(errors),max_balance_error=max(errors,default=None),above_1e4=sum(value>1e-4 for value in errors))
        fitted_audits.append(record)
    write_brep(shape,folder/'original-after.brep')
    save(folder/'replay-result.json',dict(valid=BRepCheck_Analyzer(output).IsValid(),area=surface_area(output),
        topology=topology_summary(output),face_ownership=records,exclusions=exclusions,
        fitted_audits=fitted_audits,original_brep_identical=(folder/'original-before.brep').read_bytes()==(folder/'original-after.brep').read_bytes(),
        limitation='Local junction algorithm replay on a saved partial whole output. Missing walls, total coverage, normal direction and non-fitted thickness remain open.'))


def worker(request):
    import faulthandler
    import numpy as np
    import OCC
    sys.path.insert(0,str(ROOT/'src'))
    from caelab_prep.reconstruction.cad.io import read_shape
    from caelab_prep.reconstruction.cad.midsurface import _faces,_measure,_sample_walls,_group,_edge_adjacency,MidsurfaceConfig
    from caelab_prep.reconstruction.cad.audit import surface_area
    from OCC.Core.BRepCheck import BRepCheck_Analyzer
    from OCC.Core.BRepTools import breptools
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_Copy
    from OCC.Core.BRepMesh import BRepMesh_IncrementalMesh
    from OCC.Core.TopLoc import TopLoc_Location
    from OCC.Core.TopoDS import topods
    folder=Path(request['work']);started=time.monotonic()
    fault=(folder/'tracebacks.log').open('w');faulthandler.enable(file=fault)
    faulthandler.register(signal.SIGUSR1,file=fault);faulthandler.dump_traceback_later(5,repeat=True,file=fault)
    try:
        shape=read_shape(request['source'])
        if request.get('inspect_group_checkpoint'):
            from caelab_prep.reconstruction.cad.fit_checkpoint import MedialPointCheckpoint,_brep_digest
            from caelab_prep.reconstruction.cad.face_groups import FaceGroupProjector
            from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
            from OCC.Core.BRepExtrema import BRepExtrema_DistShapeShape
            from OCC.Core.BRepClass import BRepClass_FaceClassifier
            from OCC.Core.gp import gp_Pnt,gp_Pnt2d
            from OCC.Core.TopAbs import TopAbs_IN,TopAbs_ON
            directory=Path(request['inspect_group_checkpoint'])
            manifest=json.loads((directory/'checkpoint.json').read_text());fingerprint=manifest['fingerprint']
            if fingerprint['solid_brep_sha256']!=_brep_digest(shape):raise ValueError('Checkpoint geometry does not match the original solid')
            u,v,cache=MedialPointCheckpoint(directory,fingerprint).load()
            faces=_faces(shape);anchor=faces[fingerprint['pair_indices'][0]]
            surface=BRep_Tool.Surface(anchor);u0,u1,v0,v1=fingerprint['parameter_bounds'][2]
            if fingerprint.get('source_parameterization')=='original_trim_coons':
                from caelab_prep.reconstruction.cad.trimmed_grid import OriginalTrimGrid
                from caelab_prep.reconstruction.cad.fit_checkpoint import point_fingerprint, point_fingerprints_match
                groups=tuple(tuple(faces[i] for i in side) for side in fingerprint['support_group_indices'])
                current=point_fingerprint(shape,anchor,faces[fingerprint['pair_indices'][1]],fingerprint['point_tolerance'],
                    fingerprint['parameter_bounds'],input_sha256=fingerprint['input_file_sha256'],support_groups=groups,
                    group_point_method=fingerprint['group_point_method'])
                if not point_fingerprints_match(fingerprint, current):
                    raise ValueError('The saved source parameterization requires compatible original geometry and algorithm')
                parameterization=OriginalTrimGrid(anchor)
            else:parameterization=lambda x,y:(float(u0+x*(u1-u0)),float(v0+y*(v1-v0)))
            source_uv=np.array([[parameterization(float(x),float(y)) for y in v] for x in u])
            originals=np.array([[list(surface.Value(*uv).Coord()) for uv in row] for row in source_uv])
            points=np.full((len(u),len(v),3),np.nan)
            for i,x in enumerate(u):
                for j,y in enumerate(v):
                    if (float(x),float(y)) in cache:points[i,j]=cache[float(x),float(y)][0]
            groups=fingerprint['support_group_indices'];projectors=[FaceGroupProjector([faces[i] for i in side]) for side in groups]
            jumps=[]
            for axis in (0,1):
                source_lengths=np.linalg.norm(np.diff(originals,axis=axis),axis=2)
                middle_lengths=np.linalg.norm(np.diff(points,axis=axis),axis=2)
                ratio=middle_lengths/np.maximum(source_lengths,1e-12)
                available=np.flatnonzero(np.isfinite(ratio.ravel()))
                for flat in available[np.argsort(ratio.ravel()[available])[-4:][::-1]]:
                    index=list(map(int,np.unravel_index(flat,ratio.shape)));other=index.copy();other[axis]+=1
                    record=dict(axis=axis,index=index,other=other,anchor_distance=float(source_lengths[tuple(index)]),
                                middle_distance=float(middle_lengths[tuple(index)]),ratio=float(ratio[tuple(index)]),nodes=[])
                    for node in (index,other):
                        xyz=points[tuple(node)];uv=source_uv[tuple(node)].tolist()
                        vertex=BRepBuilderAPI_MakeVertex(gp_Pnt(*xyz)).Vertex();nearest=[]
                        for side in groups:
                            distances=[]
                            for face_index in side:
                                query=BRepExtrema_DistShapeShape(vertex,faces[face_index]);distances.append((query.Value(),face_index))
                            nearest.append(min(distances))
                        record['nodes'].append(dict(index=node,position=xyz.tolist(),source_uv=uv,
                            anchor_inside_trim=BRepClass_FaceClassifier(anchor,gp_Pnt2d(*uv),1e-7).State() in (TopAbs_IN,TopAbs_ON),
                            nearest_original_face=nearest,balance_error=abs(nearest[0][0]-nearest[1][0]),
                            stored_thickness=cache[float(u[node[0]]),float(v[node[1]])][1]))
                    jumps.append(record)
            np.savez_compressed(folder/'point-grid.npz',u_values=u,v_values=v,source_positions=originals,medial_points=points)
            save(folder/'continuity-result.json',dict(grid=[len(u),len(v)],groups=groups,jumps=jumps,
                 solved_points=len(cache),missing_points=len(u)*len(v)-len(cache),
                 source_parameterization=fingerprint.get('source_parameterization','affine_original_uv'),
                 limitation='Largest sampled neighbour displacement ratios and independently recomputed per-face native distances; no new point fitting'))
            save(folder/'worker-result.json',dict(status='completed',seconds=time.monotonic()-started,
                 python=sys.version,pythonocc=OCC.VERSION,numpy=np.__version__))
            return
        if request.get('refilter_replay'):
            from caelab_prep.reconstruction.cad.curved_junctions import ParameterAnchor,filter_external_extensions
            from caelab_prep.reconstruction.cad.io import write_brep
            from caelab_prep.reconstruction.cad.audit import topology_summary
            from OCC.Core.BRep import BRep_Builder
            from OCC.Core.TopoDS import TopoDS_Compound
            previous=Path(request['refilter_replay'])
            report=json.loads((previous/'replay-result.json').read_text())
            original=_faces(shape);faces=_faces(read_shape(previous/'replay-before-filter.brep'))
            fit_bounds=tuple(json.loads(Path(request['fit_checkpoint']).read_text())['fingerprint']['parameter_bounds'][2])
            history=[];anchors={}
            for record in report['exclusions']:
                owner=record['owner'];source=record['source_face']
                history.append((faces[record['face']],owner))
                anchors[owner]=ParameterAnchor(original[source],source,fit_bounds if source==request['fit_source_faces'][0] else None)
            write_brep(shape,folder/'original-before.brep')
            retained,evidence=filter_external_extensions(faces,history,anchors)
            joined=TopoDS_Compound();builder=BRep_Builder();builder.MakeCompound(joined)
            for face in retained:builder.Add(joined,face)
            write_brep(joined,folder/'refiltered-midsurface.brep')
            write_brep(shape,folder/'original-after.brep')
            save(folder/'refilter-result.json',dict(valid=BRepCheck_Analyzer(joined).IsValid(),
                topology=topology_summary(joined),area=surface_area(joined),evidence=evidence,
                original_brep_identical=(folder/'original-before.brep').read_bytes()==(folder/'original-after.brep').read_bytes()))
            save(folder/'worker-result.json',dict(status='completed',seconds=time.monotonic()-started,
                 python=sys.version,pythonocc=OCC.VERSION,numpy=np.__version__))
            return
        if request.get('inspect_partition'):
            candidate=read_shape(request['inspect_partition'])
            save(folder/'partition-probe.json',partition_probe(shape,candidate,request['partition_sources'],request.get('partition_fit_checkpoint'),request.get('partition_anchor_owners')))
            if request.get('filter_partition'):
                from caelab_prep.reconstruction.cad.curved_junctions import ParameterAnchor,filter_external_extensions
                from caelab_prep.reconstruction.cad.io import write_brep
                from caelab_prep.reconstruction.cad.audit import topology_summary
                from OCC.Core.BRep import BRep_Builder
                from OCC.Core.TopoDS import TopoDS_Compound
                write_brep(shape,folder/'original-before.brep')
                fit_bounds=tuple(json.loads(Path(request['partition_fit_checkpoint']).read_text())['fingerprint']['parameter_bounds'][2])
                faces=_faces(candidate);source_faces=_faces(shape);history=[];anchors={}
                for face,source_index in zip(faces,request['partition_anchor_owners']):
                    owner=request['partition_sources'].index(source_index)
                    anchors[owner]=ParameterAnchor(source_faces[source_index],source_index,fit_bounds if owner==0 else None)
                    history.append((face,owner))
                retained,evidence=filter_external_extensions(faces,history,anchors)
                joined=TopoDS_Compound();builder=BRep_Builder();builder.MakeCompound(joined)
                for face in retained:builder.Add(joined,face)
                write_brep(joined,folder/'filtered-junction.brep')
                save(folder/'filtered-consistency.json',edge_consistency(joined))
                write_brep(shape,folder/'original-after.brep')
                save(folder/'filter-result.json',dict(evidence=evidence,valid=BRepCheck_Analyzer(joined).IsValid(),
                    area=surface_area(joined),topology=topology_summary(joined),
                    original_brep_identical=(folder/'original-before.brep').read_bytes()==(folder/'original-after.brep').read_bytes()))
            save(folder/'worker-result.json',dict(status='completed',seconds=time.monotonic()-started,
                 python=sys.version,pythonocc=OCC.VERSION,numpy=np.__version__))
            return
        if request.get('junction_faces'):
            junction_surfaces(shape,request['junction_faces'],folder,request.get('junction_domain','trimmed'))
            save(folder/'worker-result.json',dict(status='completed',seconds=time.monotonic()-started,
                 python=sys.version,pythonocc=OCC.VERSION,numpy=np.__version__))
            return
        skins=[_measure(f,i) for i,f in enumerate(_faces(shape))]
        config=MidsurfaceConfig(samples_per_direction=request['samples'])
        _sample_walls(shape,skins,config,started+request['timeout']-2,None,sample_indices=request.get('sample_faces'))
        edges,owners=_edge_adjacency(skins);walls=_group(skins,config,owners)
        neighbours=defaultdict(set)
        for attached in owners:
            for i in attached:neighbours[i].update(attached-{i})
        records=[]
        for skin in skins:
            values=[hit[1] for hit in skin.hits]
            records.append(dict(index=skin.index,kind=skin.kind,area=skin.area,width=skin.width,
                centre=skin.centre.tolist(),normal=skin.normal.tolist(),uv=breptools.UVBounds(skin.shape),
                support_uv=BRep_Tool.Surface(skin.shape).Bounds(),samples=skin.sample_count,
                sample_area_measure=skin.sample_area_measure,hit_area_measure=skin.hit_area_measure,
                hit_counts=dict(Counter(hit[0] for hit in skin.hits)),neighbours=sorted(neighbours[skin.index]),
                thickness_quantiles=np.quantile(values,[0,.1,.5,.9,1]).tolist() if values else None,
                hits=skin.hits if skin.index in request['faces'] or request.get('group_midpoints') is not None else None))
        wall_records=[dict(index=w.index,members=w.members,sources=w.sources,support_faces=w.support_faces,
                           kind=w.kind,thickness=w.thickness) for w in walls]
        save(folder/'source-walls.json',dict(faces=records,walls=wall_records,seconds=time.monotonic()-started))
        from caelab_prep.reconstruction.cad.face_groups import opposing_face_groups
        from dataclasses import asdict
        face_groups=opposing_face_groups(skins,owners,config.thickness_to_face_width)
        save(folder/'face-groups.json',[asdict(group) for group in face_groups])
        if request.get('group_midpoints') is not None:
            from caelab_prep.reconstruction.cad.face_groups import FaceGroupProjector
            from caelab_prep.reconstruction.cad.freeform import _middle,_xyz
            from caelab_prep.reconstruction.cad.io import write_brep
            from OCC.Core.BRepClass import BRepClass_FaceClassifier
            from OCC.Core.BRepClass3d import BRepClass3d_SolidClassifier
            from OCC.Core.TopAbs import TopAbs_IN,TopAbs_ON
            from OCC.Core.gp import gp_Pnt2d,gp_Pnt
            source_index=request['group_midpoints']
            group=next(group for group in face_groups if any(source_index in side for side in group.sides))
            if not group.bipartite or not group.connected_sides or group.reciprocal_overlap<.5:
                raise ValueError('The connected face group has not passed reciprocal sampled-area overlap')
            side=0 if source_index in group.sides[0] else 1
            a=FaceGroupProjector([skins[i].shape for i in group.sides[side]])
            b=FaceGroupProjector([skins[i].shape for i in group.sides[1-side]])
            source=skins[source_index].shape;surface=BRep_Tool.Surface(source)
            u0,u1,v0,v1=breptools.UVBounds(source);points=[]
            classifier=BRepClass3d_SolidClassifier();classifier.Load(shape)
            write_brep(shape,folder/'original-before.brep')
            for u in u0+(np.arange(request['samples'])+.5)/request['samples']*(u1-u0):
                for v in v0+(np.arange(request['samples'])+.5)/request['samples']*(v1-v0):
                    if BRepClass_FaceClassifier(source,gp_Pnt2d(float(u),float(v)),1e-7).State() not in (TopAbs_IN,TopAbs_ON):continue
                    point=_xyz(surface.Value(float(u),float(v)));record=dict(uv=[float(u),float(v)],source_position=point.tolist())
                    before=time.monotonic()
                    try:
                        middle,thickness=_middle(point,None,None,None,None,1e-7,projectors=(a,b))
                        da=float(np.linalg.norm(middle-a(middle)));db=float(np.linalg.norm(middle-b(middle)))
                        classifier.Perform(gp_Pnt(*middle),1e-7)
                        record.update(status='solved',position=middle.tolist(),thickness=thickness,
                                      distances=[da,db],balance_error=abs(da-db),inside=classifier.State() in (TopAbs_IN,TopAbs_ON))
                    except (ValueError,RuntimeError) as exc:record.update(status='failed',reason=str(exc))
                    record['seconds']=time.monotonic()-before;points.append(record)
                    save(folder/'group-midpoints.json',dict(source_face=source_index,group=asdict(group),points=points,
                         limitation='Finite original-CAD face-group midpoint solves only; no fitted surface or coverage claim'))
            write_brep(shape,folder/'original-after.brep')
            save(folder/'worker-result.json',dict(status='completed',seconds=time.monotonic()-started,
                solved=sum(point['status']=='solved' for point in points),attempted=len(points),
                original_brep_identical=(folder/'original-before.brep').read_bytes()==(folder/'original-after.brep').read_bytes(),
                python=sys.version,pythonocc=OCC.VERSION,numpy=np.__version__))
            return
        if request.get('replay_whole'):
            replay_junctions(shape,skins,walls,owners,request,folder)
            save(folder/'worker-result.json',dict(status='completed',seconds=time.monotonic()-started,
                 python=sys.version,pythonocc=OCC.VERSION,numpy=np.__version__))
            return
        if request.get('offset_wall') is not None:
            from OCC.Core.ShapeCustom import shapecustom
            from caelab_prep.reconstruction.cad import midsurface
            from caelab_prep.reconstruction.cad.io import write_brep
            wall=walls[request['offset_wall']]
            if len(wall.sources)!=1:raise ValueError('This diagnostic expects one source skin')
            source=skins[wall.sources[0]]
            write_brep(shape,folder/'original-before.brep')
            save(folder/'source-consistency.json',edge_consistency(source.shape))
            original=shapecustom.ConvertToBSpline;converted_outputs=[]
            def convert(candidate,*flags):
                write_brep(candidate,folder/'offset-before-conversion.brep')
                save(folder/'offset-before-conversion.json',edge_consistency(candidate))
                converted=original(candidate,*flags)
                converted_outputs.append(converted)
                write_brep(converted,folder/'offset-after-conversion.brep')
                save(folder/'offset-after-conversion.json',edge_consistency(converted))
                return converted
            shapecustom.ConvertToBSpline=convert
            try:midsurface._offset_face(source,wall)
            finally:shapecustom.ConvertToBSpline=original
            write_brep(shape,folder/'original-after.brep')
            extension=None
            if request.get('extend_offset'):
                from caelab_prep.reconstruction.cad.freeform import _trim_medial_surface,_SupportProjector,_support_bounds,_xyz,_boundary_samples
                from caelab_prep.reconstruction.cad.audit import topology_summary,surface_samples
                converted=converted_outputs[0]
                if len(_faces(converted))!=1:raise ValueError('Local extension diagnostic expects one offset support')
                surface=BRep_Tool.Surface(_faces(converted)[0])
                extended=_trim_medial_surface(surface,shape)
                write_brep(extended,folder/'extended-offset-solid-trim.brep')
                save(folder/'extended-offset-consistency.json',edge_consistency(extended))
                extension=dict(valid=BRepCheck_Analyzer(extended).IsValid(),area=surface_area(extended),
                               faces=len(_faces(extended)),support_bounds=surface.Bounds())
                if request.get('pair_midsurface'):
                    paired=read_shape(request['pair_midsurface']);paired_faces=_faces(paired)
                    built=paired_faces+_faces(extended);history=[];active_anchors=None
                    if request.get('fit_checkpoint'):
                        from caelab_prep.reconstruction.cad.curved_junctions import ParameterAnchor,extend_offset_junctions,filter_external_extensions
                        fit_bounds=tuple(json.loads(Path(request['fit_checkpoint']).read_text())['fingerprint']['parameter_bounds'][2])
                        fit_source=request['fit_source_faces'][0]
                        fitted_wall=next(candidate for candidate in walls if fit_source in candidate.sources)
                        fitted_wall.kind='fitted'
                        offset_faces=_faces(converted)
                        original_built=paired_faces+offset_faces
                        original_walls=[fitted_wall]*len(paired_faces)+[wall]*len(offset_faces)
                        anchors={i:ParameterAnchor(skins[fit_source].shape,fit_source,fit_bounds) for i in range(len(paired_faces))}
                        anchors.update({i:ParameterAnchor(source.shape,source.index) for i in range(len(paired_faces),len(original_built))})
                        built,provenance,active_anchors,preparation=extend_offset_junctions(original_built,original_walls,anchors,skins,owners,shape,lambda:None)
                        extension['product_preparation']=preparation
                    joined=midsurface._imprint(built,1e-6,history)
                    if active_anchors is not None:
                        from OCC.Core.BRep import BRep_Builder
                        from OCC.Core.TopoDS import TopoDS_Compound
                        write_brep(joined,folder/'product-before-filter.brep')
                        retained,evidence=filter_external_extensions(_faces(joined),history,active_anchors)
                        compound=TopoDS_Compound();builder=BRep_Builder();builder.MakeCompound(compound)
                        for face in retained:builder.Add(compound,face)
                        joined=compound;extension['product_filter']=evidence
                    write_brep(joined,folder/'local-imprint.brep')
                    save(folder/'local-imprint-consistency.json',edge_consistency(joined))
                    source_faces=_faces(shape)
                    projectors=[]
                    for index in request['fit_source_faces']:
                        face=source_faces[index];surface=BRep_Tool.Surface(face)
                        projectors.append(_SupportProjector(surface,_support_bounds(surface,breptools.UVBounds(face),.25)))
                    audits=[]
                    for index,face in enumerate(_faces(joined)):
                        owners={owner for child,owner in history if child.IsSame(face)}
                        if not owners:continue
                        record=dict(face=index,owners=sorted(owners))
                        if not owners<=set(range(len(paired_faces))):
                            record['scope']='offset wall; the original one-pair fitted balance contract does not apply'
                            audits.append(record);continue
                        for tag,points in [('interior',surface_samples(face,51)),('boundary',_boundary_samples(face,101))]:
                            errors=[]
                            for point in points:
                                xyz=_xyz(point)
                                errors.append(abs(float(np.linalg.norm(xyz-projectors[0](xyz)))-float(np.linalg.norm(xyz-projectors[1](xyz)))))
                            record[tag]=dict(samples=len(errors),max_balance_error=max(errors,default=None),
                                             above_1e4=sum(error>1e-4 for error in errors))
                        audits.append(record)
                    extension['local_imprint']=dict(valid=BRepCheck_Analyzer(joined).IsValid(),
                        area=surface_area(joined),topology=topology_summary(joined),fitted_face_audits=audits)
                write_brep(shape,folder/'original-after-extension.brep')
                extension['original_brep_identical']=(folder/'original-before.brep').read_bytes()==(folder/'original-after-extension.brep').read_bytes()
            save(folder/'worker-result.json',dict(status='completed',seconds=time.monotonic()-started,
                python=sys.version,pythonocc=OCC.VERSION,numpy=np.__version__,wall=wall_records[wall.index],
                original_brep_identical=(folder/'original-before.brep').read_bytes()==(folder/'original-after.brep').read_bytes(),
                extension=extension))
            return
        if request.get('midsurface'):
            shape=read_shape(request['midsurface']);faces=_faces(shape)
            skins=[_measure(face,i) for i,face in enumerate(faces)]
            edges,owners=_edge_adjacency(skins)
            parents=list(range(len(faces)))
            def root(i):
                while parents[i]!=i:parents[i]=parents[parents[i]];i=parents[i]
                return i
            for attached in owners:
                for i in attached:parents[root(i)]=root(next(iter(attached)))
            components=defaultdict(list)
            for i in range(len(faces)):components[root(i)].append(i)
            records=[]
            for skin in skins:
                record=dict(index=skin.index,kind=skin.kind,area=skin.area,centre=skin.centre.tolist(),
                            normal=skin.normal.tolist(),uv=breptools.UVBounds(skin.shape),
                            valid=BRepCheck_Analyzer(skin.shape).IsValid(),orientation=int(skin.shape.Orientation()))
                if skin.index in request['mesh_faces']:
                    copied=topods.Face(BRepBuilderAPI_Copy(skin.shape,True,False).Shape())
                    mesh=BRepMesh_IncrementalMesh(copied,request['deflection'],False,.25,False)
                    tri=BRep_Tool.Triangulation(copied,TopLoc_Location())
                    record['display_mesh']=dict(done=mesh.IsDone(),status_flags=mesh.GetStatusFlags(),
                        nodes=0 if tri is None else tri.NbNodes(),triangles=0 if tri is None else tri.NbTriangles())
                records.append(record)
            save(folder/'saved-midsurface.json',dict(components=list(components.values()),faces=records,
                 edges=[dict(index=i,owners=sorted(attached)) for i,attached in enumerate(owners)],
                 area=surface_area(shape),valid=BRepCheck_Analyzer(shape).IsValid()))
        save(folder/'worker-result.json',dict(status='completed',seconds=time.monotonic()-started,
             python=sys.version,pythonocc=OCC.VERSION,numpy=np.__version__))
    finally:faulthandler.cancel_dump_traceback_later()


def execute(args):
    import psutil
    folder=args.work.resolve();folder.mkdir(parents=True,exist_ok=False)
    request=dict(source=str(args.source.resolve()),work=str(folder),faces=args.faces,samples=args.samples,
                 timeout=args.timeout,memory_mib=args.memory_mib,mesh_faces=args.mesh_faces,deflection=args.deflection)
    if args.sample_faces:request['sample_faces']=args.sample_faces
    if args.group_midpoints is not None:request['group_midpoints']=args.group_midpoints
    if args.inspect_group_checkpoint:request['inspect_group_checkpoint']=str(args.inspect_group_checkpoint.resolve())
    if args.junction_faces:request['junction_faces']=args.junction_faces
    request['junction_domain']=args.junction_domain
    if args.offset_wall is not None:request['offset_wall']=args.offset_wall
    if args.extend_offset:request['extend_offset']=True
    if args.pair_midsurface:
        request['pair_midsurface']=str(args.pair_midsurface.resolve());request['fit_source_faces']=args.fit_source_faces
        if args.fit_checkpoint:request['fit_checkpoint']=str(args.fit_checkpoint.resolve())
    if args.inspect_partition:
        request['inspect_partition']=str(args.inspect_partition.resolve());request['partition_sources']=args.partition_sources
        if args.partition_fit_checkpoint:request['partition_fit_checkpoint']=str(args.partition_fit_checkpoint.resolve())
        if args.partition_anchor_owners:request['partition_anchor_owners']=args.partition_anchor_owners
        if args.filter_partition:request['filter_partition']=True
    if args.midsurface:request['midsurface']=str(args.midsurface.resolve())
    if args.replay_whole:
        request['replay_whole']=str(args.replay_whole.resolve());request['replace_offset_walls']=args.replace_offset_walls
    if args.refilter_replay:
        request['refilter_replay']=str(args.refilter_replay.resolve())
        request['fit_checkpoint']=str(args.fit_checkpoint.resolve());request['fit_source_faces']=args.fit_source_faces
    request['input_sha256']={key:hashlib.sha256(Path(request[key]).read_bytes()).hexdigest()
                              for key in ('source','midsurface','inspect_partition','partition_fit_checkpoint','pair_midsurface','fit_checkpoint','replay_whole') if key in request}
    save(folder/'request.json',request)
    save(folder/'code.json',dict(head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
         diff=subprocess.check_output(['git','diff'],cwd=ROOT,text=True)))
    (folder/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    snapshot=folder/'product-snapshot';snapshot.mkdir()
    for name in ('midsurface.py','freeform.py','curved_junctions.py','face_groups.py','fit_checkpoint.py','normal_medial.py','trimmed_grid.py','rays.py'):
        path=ROOT/'src/caelab_prep/reconstruction/cad'/name
        if path.exists():(snapshot/name).write_bytes(path.read_bytes())
    env=dict(os.environ,OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1',PYTHONNOUSERSITE='1')
    for key in ('PYTHONPATH','PYTHONHOME','PYTHONUSERBASE'):env.pop(key,None)
    started=time.monotonic();peak=0;reason=None
    with (folder/'worker.log').open('w') as log:
        process=subprocess.Popen([str(args.python),str(Path(__file__).resolve()),'--worker',str(folder/'request.json')],
                 cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
        parent=psutil.Process(process.pid)
        try:
            while process.poll() is None:
                try:family=[parent,*parent.children(recursive=True)]
                except psutil.Error:family=[parent]
                rss=0
                for child in family:
                    try:rss+=child.memory_info().rss
                    except psutil.Error:pass
                peak=max(peak,rss)
                if rss>args.memory_mib*1024**2:reason='resource_limit'
                elif time.monotonic()-started>args.timeout:reason='timeout'
                if reason:
                    os.killpg(process.pid,signal.SIGUSR1);time.sleep(.01);os.killpg(process.pid,signal.SIGTERM);break
                time.sleep(.02)
            try:process.wait(timeout=1)
            except subprocess.TimeoutExpired:os.killpg(process.pid,signal.SIGKILL);process.wait()
        finally:
            if process.poll() is None:os.killpg(process.pid,signal.SIGKILL);process.wait()
    result=dict(status=reason or ('completed' if process.returncode==0 else 'failed'),returncode=process.returncode,
                seconds=time.monotonic()-started,peak_tree_rss_bytes=peak)
    save(folder/'result.json',result);print(json.dumps(result,indent=2))


if __name__=='__main__':
    if '--worker' in sys.argv:worker(json.loads(Path(sys.argv[2]).read_text()))
    else:
        parser=argparse.ArgumentParser()
        parser.add_argument('--source',required=True,type=Path);parser.add_argument('--midsurface',type=Path)
        parser.add_argument('--work',required=True,type=Path);parser.add_argument('--python',required=True,type=Path)
        parser.add_argument('--faces',nargs='+',type=int,default=[63,67,80,82]);parser.add_argument('--samples',type=int,default=5)
        parser.add_argument('--sample-faces',nargs='+',type=int)
        parser.add_argument('--group-midpoints',type=int)
        parser.add_argument('--inspect-group-checkpoint',type=Path)
        parser.add_argument('--mesh-faces',nargs='*',type=int,default=[]);parser.add_argument('--deflection',type=float,default=.1)
        parser.add_argument('--junction-faces',nargs=2,type=int)
        parser.add_argument('--junction-domain',choices=['trimmed','support'],default='trimmed')
        parser.add_argument('--offset-wall',type=int)
        parser.add_argument('--extend-offset',action='store_true')
        parser.add_argument('--pair-midsurface',type=Path)
        parser.add_argument('--fit-checkpoint',type=Path)
        parser.add_argument('--fit-source-faces',nargs=2,type=int,default=[80,63])
        parser.add_argument('--inspect-partition',type=Path)
        parser.add_argument('--partition-sources',nargs=4,type=int,default=[80,81,63,65])
        parser.add_argument('--partition-fit-checkpoint',type=Path)
        parser.add_argument('--partition-anchor-owners',type=int,nargs='+')
        parser.add_argument('--filter-partition',action='store_true')
        parser.add_argument('--replay-whole',type=Path)
        parser.add_argument('--replace-offset-walls',type=int,nargs='+',default=[])
        parser.add_argument('--refilter-replay',type=Path)
        parser.add_argument('--timeout',type=float,default=40);parser.add_argument('--memory-mib',type=float,default=512)
        execute(parser.parse_args())
