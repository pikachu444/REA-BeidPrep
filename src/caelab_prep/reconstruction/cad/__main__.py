"""File-based worker; run inside a Python environment containing pythonocc-core."""
from __future__ import annotations

import argparse
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import time

from .io import read_shape,unique_solids,write_brep
from .midsurface import extract_midsurface,MidsurfaceConfig,ExtractionCancelled
from .audit import surface_area,topology_summary
from .preview import write_preview


def run(input_path,output_folder,config=None,cancel_file=None):
    """Extract every solid independently and retain every failure in the report."""
    config=config or MidsurfaceConfig()
    source=Path(input_path);folder=Path(output_folder);folder.mkdir(parents=True,exist_ok=True)
    started=time.monotonic()
    report={'schema_version':1,'input_name':source.name,'input_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),
            'algorithm':'independent_face_pair_midsurface','config':asdict(config),'solids':[],
            'full_feature_equivalence_verified':False,'coverage_verified':False}
    try:
        solids=unique_solids(read_shape(source));report['source_solid_count']=len(solids)
        if not solids:raise ValueError('input has no closed solids; surface-only files require a separate healing operation')
        for index,solid in enumerate(solids):
            entry={'source_solid_index':index,'previews':{}}
            input_name=f'solid-{index:04d}-input.brep';write_brep(solid,folder/input_name);entry['input_brep']=input_name
            try:entry['previews']['source']=write_preview(solid,folder/f'solid-{index:04d}-input-preview.npz')
            except Exception as exc:entry['previews']['source']={'error':str(exc),'display_only':True}
            try:
                result=extract_midsurface(solid,config,cancel=(lambda:Path(cancel_file).exists()) if cancel_file else None,
                    checkpoint_directory=folder/f'solid-{index:04d}-fit-checkpoints',input_sha256=report['input_sha256'])
                entry.update(status=result.status,wall_count=result.wall_count,output_face_count=len(result.faces),
                             regions=[asdict(r) for r in result.regions],diagnostics=result.diagnostics,
                             source_face_audit=result.source_face_audit,timing=result.timing,
                             thickness_groups=result.thickness_groups(config.thickness_step),coverage_verified=result.coverage_verified)
                if result.shape is not None:
                    filename=f'solid-{index:04d}-midsurface.brep';write_brep(result.shape,folder/filename)
                    entry.update(output_brep=filename,output_area=surface_area(result.shape),topology=topology_summary(result.shape))
                    if result.thickness_field_info:
                        from .thickness import build_thickness_field
                        digest=hashlib.sha256((folder/filename).read_bytes()).hexdigest()
                        try:
                            entry['thickness_field']=build_thickness_field(result,digest,cancel=(lambda:Path(cancel_file).exists()) if cancel_file else None)
                        except (ExtractionCancelled,TimeoutError):raise
                        except Exception as exc:
                            entry['thickness_field']={'schema':1,'state':'unavailable','coordinate_space':'cad','length_unit':'mm',
                                                      'geometry_sha256':digest,'samples':[],'faces':[],'coverage_verified':False,
                                                      'reason':str(exc),'error_type':type(exc).__name__}
                            entry['status']='partial'
                            entry['diagnostics'].append('Spatial thickness could not be evaluated; analysis mesh adoption is blocked: '+str(exc))
                    try:entry['previews']['midsurface']=write_preview(result.shape,folder/f'solid-{index:04d}-midsurface-preview.npz',result.faces,thickness_field=entry.get('thickness_field'))
                    except Exception as exc:entry['previews']['midsurface']={'error':str(exc),'display_only':True}
                    entry['face_properties']=[{'index':i,'wall_id':f.wall_id,'thickness':f.thickness,'source_faces':list(f.source_faces)} for i,f in enumerate(result.faces)]
            except (ExtractionCancelled,TimeoutError) as exc:
                entry.update(status='cancelled' if isinstance(exc,ExtractionCancelled) else 'timeout',error=str(exc))
            except Exception as exc:entry.update(status='failed',error_type=type(exc).__name__,error=str(exc))
            report['solids'].append(entry)
            if entry['status']=='cancelled':
                report['unattempted_solid_indices']=list(range(index+1,len(solids)));break
        statuses={s['status'] for s in report['solids']}
        report['status']='cancelled' if 'cancelled' in statuses else 'candidate' if statuses=={'candidate'} else 'partial' if any('output_brep' in s for s in report['solids']) else 'failed'
    except Exception as exc:report.update(status='failed',error_type=type(exc).__name__,error=str(exc))
    report['elapsed_seconds']=time.monotonic()-started
    temporary=folder/'report.json.pending';temporary.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n');temporary.replace(folder/'report.json')
    return report


def main():
    parser=argparse.ArgumentParser(description='Independent CAD midsurface extraction')
    parser.add_argument('input');parser.add_argument('--output',required=True)
    parser.add_argument('--samples',type=int,default=5);parser.add_argument('--timeout',type=float,default=300.)
    parser.add_argument('--thickness-step',type=float,default=.1);parser.add_argument('--cancel-file')
    args=parser.parse_args()
    report=run(args.input,args.output,MidsurfaceConfig(samples_per_direction=args.samples,time_limit_seconds=None if args.timeout==0 else args.timeout,thickness_step=args.thickness_step),args.cancel_file)
    print(json.dumps({'status':report['status'],'report':str(Path(args.output)/'report.json'),'full_feature_equivalence_verified':False}))
    return 0 if report['status']=='candidate' else 2


if __name__=='__main__':raise SystemExit(main())
