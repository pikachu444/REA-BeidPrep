"""Read-only fastener candidates using the existing independent CAD services.

All files are application-owned job snapshots. This worker never modifies a
native model or writes an input file; adoption is a separate approved command.
"""
from __future__ import annotations
import argparse
from dataclasses import asdict,dataclass,replace
import hashlib
import json
from pathlib import Path
import time


@dataclass(frozen=True)
class UnmeshedBody:
    body_id:str
    shape_path:str
    shape_sha256:str
    length_unit:str
    face_ids:tuple|None=None
    native_part_id:None=None

    def validate(self):
        from ..sph.units import LENGTH
        if self.length_unit not in LENGTH or not self.body_id:
            raise ValueError('An unmeshed CAD body needs an explicit identity and coordinate unit.')
        if hashlib.sha256(Path(self.shape_path).read_bytes()).hexdigest()!=self.shape_sha256:
            raise ValueError('Unmeshed CAD geometry changed during discovery.')


def run(request,output_folder,*,cancel_file=None):
    from ..cad.operation_worker import OperationCancelled,_save_report,run as cad_operation
    target=Path(output_folder);target.mkdir(parents=True,exist_ok=True);started=time.monotonic()
    operation=request.get('operation')
    report={'schema_version':1,'kind':'tooling_candidate','operation':operation,'status':'running','adoptable':False,'bodies':[],
            'vendor_equivalence_verified':False,'metadata':{}}
    def check():
        if cancel_file is not None and Path(cancel_file).exists():raise OperationCancelled('Tooling discovery cancelled.')
    try:
        check();parameters=request['parameters']
        if operation=='washers_candidate':
            if len(request['input_files'])!=1 or len(request['body_metadata'])!=1:raise ValueError('Washer rings require one exact CAD body.')
            source=Path(request['input_files'][0]);source_hash=hashlib.sha256(source.read_bytes()).hexdigest()
            scan_request={'operation':'scan_holes','input_files':[str(source)],'parameters':{
                'minimum_diameter':parameters['d_min'],'maximum_diameter':parameters['d_max']}}
            scan=cad_operation(scan_request,target/'scan',cancel_file=cancel_file);check()
            if scan['status']!='completed':raise ValueError(scan.get('error','Hole scan failed.'))
            holes=scan['metadata']['holes']
            if not holes:raise ValueError('No circular holes were found in the requested diameter range.')
            hole_ids=[hole['id'] for hole in holes]
            candidate=cad_operation({'operation':'washers','input_files':[str(source)],'body_metadata':request['body_metadata'],
                'quality':request.get('quality','Balanced'),'parameters':{
                    'minimum_diameter':parameters['d_min'],'maximum_diameter':parameters['d_max'],
                    'source_fingerprint':scan['metadata']['source_fingerprint'],'hole_ids':hole_ids,'width':parameters['pad']}},target,cancel_file=cancel_file)
            check()
            if candidate['status']!='completed' or not candidate['adoptable']:
                raise ValueError(candidate.get('error','Exact washer partition failed.'))
            if hashlib.sha256(source.read_bytes()).hexdigest()!=source_hash:raise ValueError('Exact CAD input changed during the candidate operation.')
            before=request['body_metadata'][0].get('topology',{}).get('face_count')
            after=candidate['bodies'][0]['topology']['face_count'];made=len(candidate['metadata']['hole_ids'])
            if not made or before is None or after<=before:raise ValueError('The operation did not create any washer faces.')
            candidate['metadata']['tooling']={'body_uids':[request['body_metadata'][0]['uid']],**parameters,
                'source_hashes':[source_hash],'holes_scanned':len(holes),'rings_made':made,'faces_before':before,'faces_after':after,
                'other_inner_boundaries':len(scan['metadata'].get('skipped',[]))}
            report=candidate
        elif operation=='rivets_candidate':
            from ..connectors.cad import BodyMapping,discover_cad_holes
            from ..connectors.geometry import discover_mesh_holes,group_concentric
            from ..sph.units import LENGTH
            view=json.loads(Path(request['model_file']).read_text());model_unit=request['model_length_unit']
            options={'diameter_range':(parameters['d_min'],parameters['d_max']),'circularity':parameters['circularity'],'max_area_ratio':parameters['area_ratio']}
            if parameters['discovery']=='cad':
                mappings=[]
                for item in request['mappings']:
                    cls=UnmeshedBody if item['native_part_id'] is None else BodyMapping
                    mappings.append(cls(**item))
                discovered=discover_cad_holes(mappings,view,model_length_unit=model_unit,rim_tolerance_mm=parameters['rim_tolerance'],check_cancelled=check,**options)
                # A CAD face can span several native PARTs. The same exact BREP
                # traversal gives identical geometric keys; combine its actual
                # rim node sets while retaining unbound faces in the inventory.
                combined={};parts_by_hole={}
                for hole in discovered:
                    key=(hole.body_uid,hole.face_id,hole.centroid,hole.axis_unit,hole.inscribed_radius_mm,hole.circumscribed_radius_mm)
                    parts=parts_by_hole.setdefault(key,set())
                    if hole.part_id is not None:parts.add(hole.part_id)
                    previous=combined.get(key)
                    if previous is None:combined[key]=hole;continue
                    nodes=tuple(sorted(set(previous.node_ids)|set(hole.node_ids)))
                    part=next(iter(parts)) if len(parts)==1 else None
                    combined[key]=replace(hole,node_ids=nodes,is_meshed=len(nodes)>=3,part_id=part)
                holes=list(combined.values())
            else:
                holes=discover_mesh_holes(view,part_ids=set(parameters['parts']),length_to_mm=LENGTH[model_unit]*1000,**options)
            check();groups=group_concentric(holes,axis_parallel_tol_deg=parameters['axis_tol_deg'],
                min_axial_span_mm=parameters['min_span'],max_axial_span_mm=parameters['max_span'])
            if not groups:raise ValueError('No concentric hole group was found in the selected bodies or parts.')
            ready=sum(group.all_meshed for group in groups)
            if not ready:raise ValueError('The discovered groups have no completely meshed rims; generate the body meshes first.')
            report.update(status='completed',metadata={'groups':[asdict(group) for group in groups],'tooling':{
                **parameters,'body_uids':request.get('body_uids',[]),'holes_scanned':len(holes),'groups_found':len(groups),
                'groups_ready':ready,'groups_unmeshed':len(groups)-ready,'source_hashes':[m['shape_sha256'] for m in request.get('mappings',[])]}})
        else:raise ValueError('Unknown tooling candidate operation.')
        check()
    except OperationCancelled as exc:report.update(status='cancelled',adoptable=False,error=str(exc))
    except Exception as exc:report.update(status='failed',adoptable=False,error=str(exc),error_type=type(exc).__name__)
    report['elapsed_seconds']=time.monotonic()-started;_save_report(report,target/'report.json');return report


def main():
    parser=argparse.ArgumentParser();parser.add_argument('request');parser.add_argument('--output',required=True);parser.add_argument('--cancel-file');args=parser.parse_args()
    report=run(json.loads(Path(args.request).read_text()),args.output,cancel_file=args.cancel_file)
    print(json.dumps({'status':report['status'],'operation':report['operation']}))
    return 0 if report['status']=='completed' else 1


if __name__=='__main__':raise SystemExit(main())
