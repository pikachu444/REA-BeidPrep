"""File-based OCCT operation worker shared by interactive and automation clients.

Run ``python -m caelab_prep.reconstruction.cad.operation_worker request.json
--output folder``. A caller adopts completed BREP outputs as one undo transaction.
Cancellation during a native kernel call requires terminating this process; no
source input is overwritten, and cancelled reports are never adoptable.
"""
from __future__ import annotations
import argparse,json,time,traceback,hashlib
from pathlib import Path
from .document import CadBody
from .io import read_shape,write_brep
from .preview import write_preview
from . import operations as op


class OperationCancelled(Exception):pass


def _save_report(report,path):
    temporary=path.with_suffix('.json.pending');temporary.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');temporary.replace(path)


def run(request,output_folder,*,cancel_file=None):
    target=Path(output_folder);target.mkdir(parents=True,exist_ok=True);started=time.monotonic()
    report={'schema_version':1,'kind':'cad_operation','operation':request.get('operation'),'status':'running',
            'adoptable':False,'bodies':[],'vendor_equivalence_verified':False,'input_files':request.get('input_files',[])}
    _save_report(report,target/'report.json')
    def check():
        if cancel_file is not None and Path(cancel_file).exists():raise OperationCancelled('CAD operation cancelled')
    def emit(body,index,quality,*,new_thickness_field=False):
        check();stem=f'body-{index:04d}';brep=stem+'.brep';write_brep(body.shape,target/brep)
        entry=body.to_metadata();entry['brep']=brep;entry['topology']=op.topology_report(body.shape);entry['metadata']['topology']=entry['topology']
        thickness_field=entry['metadata'].get('thickness_field')
        if thickness_field:
            digest=hashlib.sha256((target/brep).read_bytes()).hexdigest()
            if new_thickness_field:
                thickness_field['geometry_sha256']=digest
            elif thickness_field.get('geometry_sha256')!=digest:
                thickness_field['state']='stale_geometry'
            thickness_field['length_unit']=entry['metadata'].get('units','mm')
        if entry['topology']['face_count']:
            entry['preview']=write_preview(body.shape,target/(stem+'-display.npz'),entry['metadata'].get('face_properties'),linear_deflection={'Fast':.5,'Balanced':.2,'Fine':.05}[quality],thickness_field=thickness_field)
        report['bodies'].append(entry)
    try:
        if not isinstance(request,dict):raise ValueError('CAD request must be a JSON object')
        allowed={'operation','input_files','parameters','body_metadata','quality','export_file'}
        if set(request)-allowed:raise ValueError('Unknown CAD request field')
        operation=request.get('operation');params=request.get('parameters',{});paths=request.get('input_files',[]);quality=request.get('quality','Balanced')
        if not isinstance(params,dict) or not isinstance(paths,list) or not paths or any(not isinstance(path,str) for path in paths):raise ValueError('input_files must be a nonempty list of filenames and parameters an object')
        if quality not in ('Fast','Balanced','Fine'):raise ValueError('Unknown display quality')
        check()
        if operation=='import':
            from .importer import import_many
            imported=import_many(paths,quality=quality,**params);check()
            for index,body in enumerate(imported.bodies):emit(body,index,quality)
            report['failures']=imported.failures;report['metadata']=imported.metadata
            if imported.combined_shape is not None:
                write_brep(imported.combined_shape,target/'combined.brep');report['combined_brep']='combined.brep'
            report['status']='partial' if imported.failures and imported.bodies else 'failed' if imported.failures else 'completed'
            report['adoptable']=bool(imported.bodies)
        elif operation=='midsurface':
            from .__main__ import run as extract_file
            from .midsurface import MidsurfaceConfig
            report['failures']=[];report['metadata']={'extractions':[]};source_metadata=request.get('body_metadata',[])
            for source_index,path in enumerate(paths):
                check();subfolder=target/f'extract-{source_index:04d}'
                extraction=extract_file(path,subfolder,MidsurfaceConfig(**params),cancel_file)
                report['metadata']['extractions'].append(extraction)
                base=source_metadata[source_index] if source_index<len(source_metadata) else {'uid':f'input-{source_index}','name':Path(path).stem}
                for entry in extraction.get('solids',[]):
                    if not entry.get('output_brep'):
                        report['failures'].append({'source_index':source_index,'solid_index':entry['source_solid_index'],'status':entry['status'],'error':entry.get('error')});continue
                    body_meta={**base,'uid':base['uid']+f'-mid-{entry["source_solid_index"]}','name':base['name']+'_midsurface','provenance':'midsurface',
                               'metadata':{**base.get('metadata',{}),'source_uid':base['uid'],'source_solid_index':entry['source_solid_index'],
                                           'face_properties':entry.get('face_properties',[]),'regions':entry.get('regions',[]),'coverage_verified':False,
                                           **({'thickness_field':entry['thickness_field']} if entry.get('thickness_field') else {}),
                                           'source_face_audit':entry.get('source_face_audit',[])},'recipe':{'operation':'midsurface','parameters':params}}
                    output_shape=read_shape(subfolder/entry['output_brep']);body_index=len(report['bodies'])
                    from .regions import write_region_previews
                    regions,region_previews=write_region_previews(read_shape(subfolder/entry['input_brep']),output_shape,entry.get('regions',[]),target,f'body-{body_index:04d}')
                    body_meta['metadata']['regions']=regions
                    emit(CadBody.from_metadata(output_shape,body_meta),body_index,quality,new_thickness_field=bool(entry.get('thickness_field')))
                    report['bodies'][-1]['region_previews']=region_previews
                if extraction.get('error'):report['failures'].append({'source_index':source_index,'status':extraction['status'],'error':extraction['error']})
            incomplete_fields=[body['uid'] for body in report['bodies'] if body.get('metadata',{}).get('thickness_field',{}).get('state')=='unavailable']
            if incomplete_fields:report['warnings']=['Spatial thickness is unavailable for '+', '.join(incomplete_fields)+'; analysis mesh adoption is blocked.']
            report['status']='partial' if (report['failures'] or incomplete_fields) and report['bodies'] else 'failed' if not report['bodies'] else 'completed'
            report['adoptable']=bool(report['bodies']);report['metadata']['coverage_verified']=False
        elif operation in ('offset','fillet','chamfer','trim','heal','consolidate','tessellate') and len(paths)>1:
            source_metadata=request.get('body_metadata',[]);children=[]
            if operation=='trim' and 'face_index' in params:
                from OCC.Core.TopAbs import TopAbs_FACE
                params=dict(params);face_index=params.pop('face_index');faces=op.subshapes(read_shape(paths[0]),TopAbs_FACE)
                if type(face_index) is not int or not 0<=face_index<len(faces):raise ValueError('Invalid trim face index')
                params['origin'],params['normal']=op.plane_from_face(faces[face_index])
            for index,path in enumerate(paths):
                check();prefix=f'item-{index:04d}';child_request={**request,'input_files':[path],'parameters':params}
                if source_metadata:child_request['body_metadata']=[source_metadata[index]]
                child=run(child_request,target/prefix,cancel_file=cancel_file);children.append(child)
                for body in child['bodies']:
                    body['brep']=prefix+'/'+body['brep']
                    if body.get('preview'):body['preview']['file']=prefix+'/'+body['preview']['file']
                    report['bodies'].append(body)
            report['metadata']={'children':children};report['adoptable']=all(child['adoptable'] for child in children)
            report['status']='completed' if report['adoptable'] else 'failed'
            if not report['adoptable']:report['error']='One or more selected bodies failed; none were adopted'
        else:
            shapes=[]
            for path in paths:check();shapes.append(read_shape(path))
            shape=shapes[0];result=None
            if operation=='inspect':report['metadata']={'topology':[op.topology_report(item) for item in shapes]}
            elif operation=='inspect_faces':
                if params:raise ValueError('Face inspection accepts no geometry-changing parameters.')
                from .face_metrics import inspect_faces
                report['metadata']={'faces':[inspect_faces(item,check_cancelled=check) for item in shapes],
                    'source_sha256':[hashlib.sha256(Path(path).read_bytes()).hexdigest() for path in paths]}
            elif operation=='tessellate':
                if params:raise ValueError('Display tessellation takes quality rather than geometry parameters')
                result=op.CadOperationResult(shape,'tessellate',{'display_only':True,'exact_geometry_changed':False})
            elif operation=='sew':result=op.sew(shapes,**params)
            elif operation in ('imprint','glue'):result=op.imprint(shapes,**params)
            elif operation=='boolean':result=op.boolean(shapes,**params)
            elif operation=='offset':result=op.offset(shape,**params)
            elif operation=='fillet':result=op.fillet(shape,**params)
            elif operation=='chamfer':result=op.chamfer(shape,**params)
            elif operation=='trim':
                if 'points' in params:
                    params=dict(params);params['origin'],params['normal']=op.plane_from_points(params.pop('points'))
                if 'face_index' in params:
                    from OCC.Core.TopAbs import TopAbs_FACE
                    params=dict(params);index=params.pop('face_index');faces=op.subshapes(shapes[0],TopAbs_FACE)
                    if isinstance(index,bool) or not isinstance(index,int) or not 0<=index<len(faces):raise ValueError('Invalid trim face index')
                    params['origin'],params['normal']=op.plane_from_face(faces[index])
                result=op.trim(shape,**params)
            elif operation=='heal':result=op.heal(shape,**params)
            elif operation=='consolidate':
                from .holes import consolidate_holes
                result=consolidate_holes(shape,**params)
            elif operation=='repair_holes':
                from .holes import repair_projected_holes
                if len(shapes)!=2:raise ValueError('Projected hole repair requires sheet and exact source CAD inputs')
                result=repair_projected_holes(shape,shapes[1],**params)
            elif operation in ('scan_holes','washers','remove_holes'):
                from .holes import scan_holes,make_washers,remove_holes
                params=dict(params);scan=scan_holes(shape,params.pop('minimum_diameter',.5),params.pop('maximum_diameter',12.))
                expected=params.pop('source_fingerprint',None)
                if expected is not None and expected!=scan.source_fingerprint:raise ValueError('CAD body changed since the hole scan')
                if operation=='scan_holes':
                    if params:raise ValueError('Unknown hole scan parameter')
                    report['metadata']=scan.describe()
                elif operation=='washers':result=make_washers(shape,scan,**params)
                else:result=remove_holes(shape,scan,**params)
            elif operation=='export':
                from .importer import export_bodies
                metadata=request.get('body_metadata',[])
                bodies=[CadBody.from_metadata(item,metadata[i]) if i<len(metadata) else CadBody(f'body-{i}',Path(paths[i]).stem,item) for i,item in enumerate(shapes)]
                report['metadata']=export_bodies(bodies,request['export_file'])
            else:raise ValueError('Unknown CAD operation: '+str(operation))
            check()
            if result is not None:
                metadata=request.get('body_metadata',[]);base=metadata[0] if metadata else {'uid':'result','name':operation}
                body=CadBody.from_metadata(result.shape,{**base,'provenance':'healed' if operation in ('heal','sew') else base.get('provenance','edited'),
                                                        'recipe':{'operation':operation,'parameters':params,'input_files':paths}})
                if operation in ('imprint','glue') and result.subresults:
                    for index,item in enumerate(result.subresults):
                        value=metadata[index] if index<len(metadata) else {'uid':f'body-{index}','name':Path(paths[index]).stem}
                        emit(CadBody.from_metadata(item,{**value,'recipe':{'operation':operation,'parameters':params,'input_files':paths}}),index,quality)
                    write_brep(result.shape,target/'combined.brep');report['combined_brep']='combined.brep'
                else:emit(body,0,quality)
                if operation=='tessellate' and Path(paths[0]).suffix.lower() in ('.brep','.brp'):(target/report['bodies'][0]['brep']).write_bytes(Path(paths[0]).read_bytes())
                report['metadata']=result.metadata;report['warnings']=result.warnings;report['adoptable']=True
            report['status']='completed'
        check()
    except OperationCancelled as exc:report.update(status='cancelled',adoptable=False,error=str(exc))
    except Exception as exc:report.update(status='failed',adoptable=False,error=str(exc),error_type=type(exc).__name__)
    report['elapsed_seconds']=time.monotonic()-started;_save_report(report,target/'report.json');return report


def main():
    parser=argparse.ArgumentParser();parser.add_argument('request');parser.add_argument('--output',required=True);parser.add_argument('--cancel-file');args=parser.parse_args()
    request=json.loads(Path(args.request).read_text(encoding='utf-8'));report=run(request,args.output,cancel_file=args.cancel_file)
    print(json.dumps({'status':report['status'],'report':str(Path(args.output)/'report.json'),'adoptable':report['adoptable']}))
    return 0 if report['status'] in ('completed','partial') else 2


if __name__=='__main__':raise SystemExit(main())
