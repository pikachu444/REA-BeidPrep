"""Multi-file CAD import with XCAF instance names, colors and exact geometry."""
from __future__ import annotations

from dataclasses import dataclass,field,replace
import hashlib
from pathlib import Path
import threading
from .document import CadBody
from .operations import compound,sew,imprint,topology_report
from .io import read_shape

_IMPORT_LOCK=threading.Lock()


@dataclass
class CadImportResult:
    bodies:list[CadBody]=field(default_factory=list)
    failures:list[dict]=field(default_factory=list)
    combined_shape:object|None=None
    metadata:dict=field(default_factory=dict)


def _xcaf_file(path):
    from OCC.Core.TDocStd import TDocStd_Document
    from OCC.Core.XCAFDoc import XCAFDoc_DocumentTool,XCAFDoc_ColorTool,XCAFDoc_ColorGen,XCAFDoc_ColorSurf
    from OCC.Core.TDF import TDF_LabelSequence,TDF_Label
    from OCC.Core.TopLoc import TopLoc_Location
    from OCC.Core.Quantity import Quantity_Color
    from OCC.Core.IFSelect import IFSelect_RetDone
    from OCC.Core.STEPCAFControl import STEPCAFControl_Reader
    from OCC.Core.IGESCAFControl import IGESCAFControl_Reader
    from OCC.Core.Interface import Interface_Static
    from OCC.Core.TopAbs import TopAbs_SOLID,TopAbs_FACE
    from .operations import subshapes
    suffix=path.suffix.lower()
    if suffix in ('.brep','.brp'):
        shape=read_shape(path);solids=subshapes(shape,TopAbs_SOLID)
        return [{'shape':item,'name':path.stem if len(solids)<=1 else f'{path.stem}_{i+1}','color':None,
                 'assembly_path':[],'label_path':str(i)} for i,item in enumerate(solids or [shape])]
    if suffix not in ('.step','.stp','.iges','.igs'):raise ValueError('CAD import supports STEP, IGES and BREP')
    document=TDocStd_Document('caelab-cad-import')
    shapes=XCAFDoc_DocumentTool.ShapeTool(document.Main());colors=XCAFDoc_DocumentTool.ColorTool(document.Main())
    reader=STEPCAFControl_Reader() if suffix in ('.step','.stp') else IGESCAFControl_Reader()
    reader.SetNameMode(True);reader.SetColorMode(True);reader.SetLayerMode(True)
    if reader.ReadFile(str(path))!=IFSelect_RetDone:raise ValueError('CAD reader refused the file')
    if suffix in ('.step','.stp'):reader.Reader().SetSystemLengthUnit(1.)
    if not reader.Transfer(document):raise ValueError('CAD reader could not transfer the document')
    roots=TDF_LabelSequence();shapes.GetFreeShapes(roots);result=[]
    def color_of(label):
        color=Quantity_Color()
        for kind in (XCAFDoc_ColorSurf,XCAFDoc_ColorGen):
            if XCAFDoc_ColorTool.GetColor(label,kind,color):return (color.Red(),color.Green(),color.Blue())
        return None
    def walk(label,location,path_indices,names,instance=None):
        label_name=label.GetLabelName() or path.stem
        if shapes.IsReference(label):
            target=TDF_Label()
            if not shapes.GetReferredShape(label,target):raise ValueError('Assembly contains an unresolved instance reference')
            walk(target,location.Multiplied(shapes.GetLocation(label)),path_indices,names+[label_name],label)
        elif shapes.IsAssembly(label):
            components=TDF_LabelSequence();shapes.GetComponents(label,components)
            for index in range(1,components.Length()+1):
                walk(components.Value(index),location,path_indices+[index],names+[label_name])
        else:
            shape=shapes.GetShape(label)
            if shape.IsNull():return
            shape=shape.Moved(location)
            name=instance.GetLabelName() if instance is not None and instance.GetLabelName() else label_name
            face_colors=[]
            for face in subshapes(shapes.GetShape(label),TopAbs_FACE):
                color=Quantity_Color();value=None
                for kind in (XCAFDoc_ColorSurf,XCAFDoc_ColorGen):
                    if colors.GetColor(face,kind,color):value=[color.Red(),color.Green(),color.Blue()];break
                face_colors.append(value)
            result.append({'shape':shape,'name':name,'definition_name':label_name,
                           'color':color_of(instance) if instance is not None and color_of(instance) is not None else color_of(label),
                           'face_colors':face_colors,'assembly_path':names,'label_path':'/'.join(map(str,path_indices))})
    for index in range(1,roots.Length()+1):walk(roots.Value(index),TopLoc_Location(),[index],[])
    if not result:raise ValueError('CAD document contains no transferable shapes')
    return result


def import_many(paths,*,sewing=False,sewing_tolerance=1e-5,general_fuse=False,imprint_tolerance=1e-7,quality='Balanced',brep_unit='mm'):
    if brep_unit not in ('mm','m','cm','um','in'):raise ValueError('BREP coordinates require a supported length unit')
    if quality not in ('Fast','Balanced','Fine'):raise ValueError('Viewport quality must be Fast, Balanced or Fine')
    source_paths=[Path(path) for path in paths]
    if not source_paths:raise ValueError('Choose at least one CAD file')
    result=CadImportResult(metadata={'model_units':'mm','display_quality':quality,'display_deflection':{'Fast':.5,'Balanced':.2,'Fine':.05}[quality],
                                     'sewing':bool(sewing),'sewing_tolerance':float(sewing_tolerance),'general_fuse':bool(general_fuse)})
    from OCC.Core.Interface import Interface_Static
    with _IMPORT_LOCK:
        previous_unit=Interface_Static.CVal('xstep.cascade.unit')
        Interface_Static.SetCVal('xstep.cascade.unit','MM')
        try:
            for file_index,path in enumerate(source_paths):
                try:
                    digest=hashlib.sha256(path.read_bytes()).hexdigest();items=_xcaf_file(path)
                    source_unit=brep_unit if path.suffix.lower() in ('.brep','.brp') else 'file_declared'
                    if path.suffix.lower() in ('.brep','.brp') and brep_unit!='mm':
                        from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_Transform
                        from OCC.Core.gp import gp_Trsf,gp_Pnt
                        scale={'mm':1.,'m':1000.,'cm':10.,'um':.001,'in':25.4}[brep_unit];transform=gp_Trsf();transform.SetScale(gp_Pnt(),scale)
                        items=[{**item,'shape':BRepBuilderAPI_Transform(item['shape'],transform,True).Shape()} for item in items]
                    if sewing:
                        sewn=sew([item['shape'] for item in items],sewing_tolerance)
                        items=[{'shape':sewn.shape,'name':path.stem,'color':None,'assembly_path':[],'label_path':'sewn',
                                'components':[{'name':x['name'],'label_path':x['label_path'],'assembly_path':x['assembly_path']} for x in items],
                                'sewing_report':sewn.metadata}]
                    for item in items:
                        uid=f'cad-{digest[:12]}-{file_index}-{item["label_path"].replace("/","-")}'
                        metadata={key:value for key,value in item.items() if key not in ('shape','name','color')}
                        metadata.update(source_sha256=digest,source_file_index=file_index,units='mm',source_units=source_unit,topology=topology_report(item['shape']))
                        result.bodies.append(CadBody(uid,item['name'],item['shape'],item['color'] or (.72,.76,.82),source_file=str(path),
                                                     provenance='healed' if sewing else 'imported',recipe={'operation':'import','file':str(path),'sewing':sewing,'tolerance':sewing_tolerance},metadata=metadata))
                except Exception as exc:result.failures.append({'file':str(path),'error_type':type(exc).__name__,'error':str(exc)})
        finally:
            if previous_unit:Interface_Static.SetCVal('xstep.cascade.unit',previous_unit)
    if result.bodies:
        if general_fuse:
            fused=imprint([body.shape for body in result.bodies],imprint_tolerance)
            result.bodies=[replace(body,shape=shape,recipe={**body.recipe,'imprint':True}) for body,shape in zip(result.bodies,fused.subresults)]
            result.combined_shape=fused.shape;result.metadata['imprint_report']=fused.metadata
        else:result.combined_shape=compound([body.shape for body in result.bodies])
    return result


def _export_bodies(bodies,path):
    """Write an atomic STEP/IGES file retaining body names and assigned colors."""
    from OCC.Core.TDocStd import TDocStd_Document
    from OCC.Core.XCAFDoc import XCAFDoc_DocumentTool,XCAFDoc_ColorGen,XCAFDoc_ColorSurf
    from OCC.Core.TDataStd import TDataStd_Name
    from OCC.Core.Quantity import Quantity_Color,Quantity_TOC_RGB
    from OCC.Core.STEPCAFControl import STEPCAFControl_Writer
    from OCC.Core.IGESCAFControl import IGESCAFControl_Writer
    from OCC.Core.STEPControl import STEPControl_AsIs
    from OCC.Core.IFSelect import IFSelect_RetDone
    from OCC.Core.TopAbs import TopAbs_FACE
    from .operations import subshapes
    values=list(bodies);target=Path(path);suffix=target.suffix.lower()
    if not values:raise ValueError('Choose at least one CAD body to export')
    if suffix in ('.brep','.brp'):
        from .io import write_brep
        write_brep(compound([body.shape for body in values]),target)
        return {'file':str(target),'format':'BREP','body_count':len(values),'metadata_embedded':False}
    if suffix not in ('.step','.stp','.iges','.igs'):raise ValueError('CAD export supports STEP, IGES and BREP')
    doc=TDocStd_Document('caelab-cad-export');shapes=XCAFDoc_DocumentTool.ShapeTool(doc.Main());colors=XCAFDoc_DocumentTool.ColorTool(doc.Main())
    for body in values:
        label=shapes.AddShape(body.shape,False);TDataStd_Name.Set(label,body.name)
        colors.SetColor(label,Quantity_Color(*body.color,Quantity_TOC_RGB),XCAFDoc_ColorGen)
        for face,color in zip(subshapes(body.shape,TopAbs_FACE),body.metadata.get('face_colors',[])):
            if color is not None:colors.SetColor(shapes.AddSubShape(label,face),Quantity_Color(*color,Quantity_TOC_RGB),XCAFDoc_ColorSurf)
    target.parent.mkdir(parents=True,exist_ok=True);temporary=target.with_suffix(target.suffix+'.pending')
    try:
        if suffix in ('.step','.stp'):
            writer=STEPCAFControl_Writer();writer.SetNameMode(True);writer.SetColorMode(True)
            if not writer.Transfer(doc,STEPControl_AsIs):raise OSError('STEP export transfer failed')
            if writer.Write(str(temporary))!=IFSelect_RetDone:raise OSError('STEP export failed')
        else:
            writer=IGESCAFControl_Writer();writer.SetNameMode(True);writer.SetColorMode(True)
            if not writer.Transfer(doc) or not writer.Write(str(temporary)):raise OSError('IGES export failed')
        temporary.replace(target)
    finally:
        if temporary.exists():temporary.unlink()
    return {'file':str(target),'format':'STEP' if suffix in ('.step','.stp') else 'IGES','body_count':len(values),'metadata_embedded':True,'model_units':'mm'}


def export_bodies(bodies,path):
    from OCC.Core.Interface import Interface_Static
    from OCC.Core.STEPControl import STEPControl_Writer
    with _IMPORT_LOCK:
        STEPControl_Writer()  # initialize exchange parameters before reading them
        previous=Interface_Static.CVal('write.step.unit')
        Interface_Static.SetCVal('write.step.unit','MM')
        try:return _export_bodies(bodies,path)
        finally:Interface_Static.SetCVal('write.step.unit',previous or 'MM')
