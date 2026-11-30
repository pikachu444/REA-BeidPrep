"""JSON adapters for the actual native result dialog; parent owns access gates."""
from __future__ import annotations
from dataclasses import replace
from pathlib import Path
import base64
import io
import os
import re
import secrets
import tempfile
import time
import uuid
import numpy as np

from .contracts import ResultError
from .tensors import derived_tensor
from .history import export_csv


def object_schema(properties,required=()):
    return {"type":"object","properties":properties,"required":list(required),"additionalProperties":False}


def validate(value,schema,path="params"):
    kind=schema.get("type")
    valid={"object":lambda:isinstance(value,dict),"array":lambda:isinstance(value,list),"string":lambda:isinstance(value,str),
           "integer":lambda:type(value) is int,"number":lambda:type(value) in (int,float) and np.isfinite(value),"boolean":lambda:type(value) is bool}
    if kind and not valid[kind]():raise ResultError("PARAMS",f"{path}: expected {kind}")
    if "enum" in schema and value not in schema["enum"]:raise ResultError("PARAMS",f"{path}: unsupported value")
    if kind=="object":
        properties=schema.get("properties",{})
        if set(schema.get("required",()))-value.keys() or (schema.get("additionalProperties") is False and value.keys()-properties.keys()):raise ResultError("PARAMS",f"{path}: unexpected or missing keys")
        for key,item in value.items():
            if key in properties:validate(item,properties[key],path+"."+key)
    elif kind=="array":
        if len(value)<schema.get("minItems",0) or len(value)>schema.get("maxItems",10**12):raise ResultError("PARAMS",f"{path}: invalid item count")
        for item in value:validate(item,schema["items"],path+"[]")
    elif kind in {"integer","number"}:
        if value<schema.get("minimum",-float("inf")) or value>schema.get("maximum",float("inf")):raise ResultError("PARAMS",f"{path}: outside permitted range")


S={"type":"string"};B={"type":"boolean"};I={"type":"integer","minimum":0};N={"type":"number"}
FILES={"type":"array","items":S,"minItems":1}
CURVES={"type":"array","items":S,"minItems":1,"maxItems":8}
UNITS=object_schema({key:S for key in ("mass","length","time","stress")})


class ResultsAutomation:
    actions={"results."+name:{"read_level":level,"write":False,"long":long} for name,level,long in (
        ("series","structure",False),("list","structure",False),("open","structure",True),("fields","structure",False),
        ("contour","local",False),("frame","local",True),("peak","full",False),("history_list","structure",False),
        ("history_values","full",False),("history_plot","full",False),("table_list","structure",False),("table_values","full",False))}
    schemas={
        "results.list":object_schema({"folder":S,"model":B,"offset":I,"limit":{"type":"integer","minimum":1,"maximum":500}}),
        "results.series":object_schema({"job_id":S,"cancel":B,"cancel_token":S}),
        "results.open":object_schema({"files":FILES,"model":B,"units":UNITS,"geometry_file":S},("files",)),
        "results.fields":object_schema({}),
        "results.contour":object_schema({"field":S,"component":S,"component_index":I,"deformation_scale":N},("field",)),
        "results.frame":object_schema({"index":I},("index",)),
        "results.peak":object_schema({"field":S,"component":S,"component_index":I,"extreme":{"type":"string","enum":["minimum","maximum","absolute"]},"visible_only":B},("field",)),
        "results.history_list":object_schema({"offset":I,"limit":{"type":"integer","minimum":1,"maximum":500}}),
        "results.history_values":object_schema({"curve_ids":CURVES,"offset":I,"limit":{"type":"integer","minimum":1,"maximum":100000}},("curve_ids",)),
        "results.history_plot":object_schema({"curve_ids":CURVES},("curve_ids",)),
        "results.history_export":object_schema({"curve_ids":CURVES,"output":S},("curve_ids","output")),
        "results.parts":object_schema({}),
        "results.table_list":object_schema({"offset":I,"limit":{"type":"integer","minimum":1,"maximum":500}}),
        "results.table_values":object_schema({"table":S,"offset":I,"limit":{"type":"integer","minimum":1,"maximum":100000}},("table",)),
        "results.visibility":object_schema({"hidden_parts":{"type":"array","items":{"type":"integer"}},"erosion":{"type":"string","enum":["show","hide","ghost"]},"alive_field":S}),
    }

    def __init__(self,host,policy):
        self.host,self.policy=host,policy
        self._jobs={};self._allowed={};self._curve_ids={}

    def _permitted(self,path):
        grant=self._allowed.get(str(path))
        if grant is None:return False
        try:return self.policy.resolve_file(grant[0],model=grant[1])==Path(path)
        except Exception:return False

    def _frame_permitted(self,dialog):
        frame=dialog.frame
        if frame is None:return True
        from .animation_cache import AnimationCacheSource
        source=dialog._series_source
        if isinstance(source,AnimationCacheSource):
            # Native provenance describes the animation used to build this
            # self-contained cache; it is not an additional file read grant.
            if not self._permitted(source.path) or not 0<=dialog.frame_index<len(source):return False
            row=source.manifest[dialog.frame_index]
            return frame.provenance.path==row['path'] and frame.provenance.sha256==row['sha256']
        return all(self._permitted(item.path) for item in (frame.provenance,*frame.metadata.get('dependencies',())))

    def dispatch(self,action,params):
        if action not in self.actions:raise ResultError("ACTION","unknown result action")
        validate(params,self.schemas[action])
        try:return getattr(self,"_"+action.split(".")[1])(params)
        except ResultError as exc:raise ResultError(exc.code,"result operation could not be completed; inspect the native view and advertised schema") from None
        except Exception as exc:
            if hasattr(exc,"code"):raise
            raise ResultError("RESULT_OPERATION","result operation failed") from None

    def _dialog(self,create=False):
        dialog=getattr(self.host,"reconstruction_results_dialog",None)
        if dialog is None and create:
            actions=getattr(self.host,"reconstruction_results_actions",())
            if not actions:raise ResultError("HOST","native results actions are not installed")
            actions[0].trigger();dialog=self.host.reconstruction_results_dialog
        if dialog is None:raise ResultError("RESULTS","no result view is open")
        return dialog

    def _list(self,p):
        folder=p.get("folder",".");base=self.policy.resolve_file(folder,model=p.get("model",False),directory=True)
        if not base.is_dir():raise ResultError("PATH","result folder is not a directory")
        entries=[]
        for path in sorted(base.iterdir(),key=lambda x:x.name):
            if not path.is_file() or not (path.suffix.lower() in {".vtu",".vtk",".vtkhdf",".op2"} or re.search(r"[AT]\d{2,3}$",path.name,re.I)):continue
            relative=str(Path(folder)/path.name)
            self.policy.resolve_file(relative,model=p.get("model",False))
            entries.append({"file":relative,"kind":"history" if re.search(r"T\d{2}$",path.name,re.I) else "frame","bytes":path.stat().st_size})
        offset,limit=p.get("offset",0),p.get("limit",200)
        return {"files":entries[offset:offset+limit],"total":len(entries),"next_offset":offset+limit if offset+limit<len(entries) else None}

    def _job(self,dialog,kind):
        job_id=uuid.uuid4().hex;token=secrets.token_urlsafe(24)
        self._jobs[job_id]={"dialog":dialog,"generation":dialog._generation,"kind":kind,"token":token,"created_at":time.time()}
        return {"job_id":job_id,"cancel_token":token,"state":"loading","kind":kind}

    def _open(self,p):
        paths=[self.policy.resolve_file(name,model=p.get("model",False)) for name in p["files"]]
        geometry=self.policy.resolve_file(p["geometry_file"],model=p.get("model",False)) if p.get("geometry_file") else None
        if geometry is not None and (len(paths)!=1 or paths[0].suffix.lower()!=".op2"):raise ResultError("PARAMS","paired geometry is only valid for one OP2 input")
        if any(not path.is_file() for path in paths):raise ResultError("PATH","all result inputs must be regular files")
        history=[bool(re.search(r"T\d{2}$",path.name,re.I)) for path in paths]
        if any(history) and not all(history):raise ResultError("FORMAT","open frames and histories separately")
        d=self._dialog(True)
        if any(not job["done"].is_set() for job in d._load_jobs.values()):raise ResultError("BUSY","a result reader is still running")
        choices=[]
        for key in ("mass","length","time","stress"):
            value=p.get("units",{}).get(key,"unknown")
            widget=getattr(d,key+"_unit");index=widget.findText(value)
            if index<0:raise ResultError("UNITS",f"unsupported {key} unit")
            choices.append((widget,index))
        for widget,index in choices:widget.setCurrentIndex(index)
        self._allowed.update({str(path.resolve()):(name,p.get("model",False)) for path,name in zip(paths,p["files"])})
        if geometry is not None:self._allowed[str(geometry.resolve())]=(p["geometry_file"],p.get("model",False))
        def guard(dependency):
            root=self.policy.model if p.get("model",False) else self.policy.working
            try:relative=Path(dependency).relative_to(root).as_posix()
            except ValueError:raise ResultError("SCOPE","paired geometry INCLUDE leaves the allowed folder") from None
            resolved=self.policy.resolve_file(relative,model=p.get("model",False))
            self._allowed[str(resolved)]=(relative,p.get("model",False))
        if all(history):d.load_history_files(paths)
        else:d.load_frames(paths,geometry_path=geometry,file_guard=guard);d.tabs.setCurrentIndex(0)
        return self._job(d,"history" if all(history) else "frames")

    def _series(self,p):
        if p.get("job_id"):
            if p["job_id"] not in self._jobs:raise ResultError("JOB","unknown result job")
            owned=self._jobs[p["job_id"]];d=owned["dialog"];job=d._load_jobs.get(owned["generation"])
            if job is None:return {"job_id":p["job_id"],"state":"expired"}
            if p.get("cancel"):
                if not secrets.compare_digest(p.get("cancel_token",""),owned["token"]):raise ResultError("CAPABILITY","the creator's cancellation token is required")
                d.cancel_loading(owned["generation"])
            if job["cancel_requested"]:state="cancelled" if job["done"].is_set() else "cancelling"
            elif not job["done"].is_set():state="loading"
            elif job["error"]:state="failed"
            elif not job["settled"]:state="applying"
            elif d._generation!=owned["generation"]:state="superseded"
            else:state="completed"
            return {"job_id":p["job_id"],"state":state,"kind":owned["kind"],"error_code":"load_failed" if job["error"] else None}
        if p.get("cancel") or p.get("cancel_token"):raise ResultError("PARAMS","job_id is required for cancellation")
        d=self._dialog()
        if any(not self._permitted(str(Path(path).resolve())) for path in d.paths) or any(not curve.provenance or any(not self._permitted(source.path) for source in curve.provenance) for curve in d.curves):raise ResultError("SCOPE","open the result through allowed file paths first")
        if not self._frame_permitted(d):raise ResultError("SCOPE","result data is outside the current allowed folder")
        return {"loading":d._loading,"frame_count":len(d.paths),"loaded_frames":sorted(d._cache),"current_frame":d.frame_index,
                "history_curve_count":len(d.curves),"view_tab":d.tabs.currentIndex()}

    def _frame_data(self):
        d=self._dialog()
        if d._loading:raise ResultError("BUSY","result loading is in progress")
        if d.frame is None:raise ResultError("FRAME","no frame is loaded")
        if not self._frame_permitted(d):raise ResultError("SCOPE","open the result through an allowed file path first")
        return d,d.frame

    def _fields(self,p):
        d,f=self._frame_data()
        return {"frame":d.frame_index,"fields":[{"name":key,"association":field.association,"components":list(field.components),"component_count":field.values.shape[1],"unit":field.unit,"quantity":field.quantity,"basis":field.basis,"value_form":field.value_form} for key,field in f.fields.items()]}

    def _table_list(self,p):
        d,f=self._frame_data();offset,limit=p.get("offset",0),p.get("limit",200)
        tables=list(f.tables.items())
        return {"tables":[{"name":name,"rows":len(table.values),"identity_columns":list(table.identity_columns),"components":list(table.components),"component_units":list(table.component_units),"value_form":table.metadata.get("value_form","real")} for name,table in tables[offset:offset+limit]],
            "total":len(tables),"next_offset":offset+limit if offset+limit<len(tables) else None}

    def _table_values(self,p):
        d,f=self._frame_data()
        if p["table"] not in f.tables:raise ResultError("TABLE","unknown native result table")
        table=f.tables[p["table"]];offset,limit=p.get("offset",0),p.get("limit",1000);end=offset+limit
        values=table.values[offset:end]
        answer={"name":table.name,"identities":table.identities[offset:end].tolist(),"identity_columns":list(table.identity_columns),
            "values":[[v.item() if np.isfinite(v) else None for v in row] for row in values],"finite":np.isfinite(values).tolist(),
            "components":list(table.components),"component_units":list(table.component_units),"value_form":table.metadata.get("value_form","real"),
            "offset":offset,"total":len(table.values),"next_offset":end if end<len(table.values) else None}
        for key in ("row_labels","row_kinds"):
            if key in table.metadata:answer[key]=list(table.metadata[key][offset:end])
        answer["row_unit_overrides"]={str(index-offset):list(units) for index,units in table.metadata.get("row_unit_overrides",{}).items() if offset<=index<end}
        return answer

    def _parts(self,p):
        d,f=self._frame_data()
        return {"available":f.part_ids is not None,"parts":[] if f.part_ids is None else [
            {"part_id":int(part),"name":f.metadata.get("part_names",{}).get(str(int(part)),""),"element_count":int(count),"visible":int(part) not in d._hidden_parts}
            for part,count in zip(*np.unique(f.part_ids,return_counts=True))],"erosion":d.erosion.currentData(),"alive_field":d.activity.currentData()}

    def _visibility(self,p):
        d,f=self._frame_data();d.set_visibility(**p);return {"view_updated":True}

    @staticmethod
    def _component(p):
        if "component" in p and "component_index" in p:raise ResultError("PARAMS","choose a component name or index")
        return p.get("component",p.get("component_index",0))

    def _contour(self,p):
        d,f=self._frame_data()
        if p["field"] not in f.fields:raise ResultError("FIELD","unknown field")
        field=f.fields[p["field"]];component=self._component(p)
        supported=set(range(field.values.shape[1]))|set(field.components)
        if field.values.shape[1]>1 and field.value_form!="component_phase":supported.add("magnitude")
        if field.values.shape[1] in {6,9} and field.value_form in {"real","imaginary"}:supported.update(("von_mises","principal"))
        if component not in supported:raise ResultError("COMPONENTS","unknown component")
        if "deformation_scale" in p and not d.warp.minimum()<=p["deformation_scale"]<=d.warp.maximum():raise ResultError("RANGE","deformation scale is outside the view range")
        target_index=d.field.findData(p["field"])
        if target_index<0:raise ResultError("FIELD","the field is absent from the active view")
        selection=field.components.index(component) if isinstance(component,str) and component in field.components else component
        if component in {"von_mises","principal"}:
            tensor=field
            if not tensor.components and d.tensor_layout.isChecked() and tensor.values.shape[1]==6:tensor=replace(tensor,components=("xx","yy","zz","xy","yz","zx"))
            derived_tensor(tensor,component,engineering_shear=d.engineering.isChecked())
        else:field.scalar(component)
        before=(d.field.currentData(),d.component.currentData(),d.warp.value(),d.tabs.currentIndex(),d.field_unit.text())
        try:
            d.field.setCurrentIndex(target_index)
            index=d.component.findData(selection)
            if index<0:raise ResultError("COMPONENTS","unknown component")
            d.component.setCurrentIndex(index)
            if "deformation_scale" in p:d.warp.setValue(p["deformation_scale"])
            d.render_frame();d.tabs.setCurrentIndex(0)
            if d._render_error:raise ResultError("VIEW","the requested contour could not be rendered")
        except Exception:
            d.field.setCurrentIndex(max(0,d.field.findData(before[0])));d.component.setCurrentIndex(max(0,d.component.findData(before[1])));d.warp.setValue(before[2]);d.field_unit.setText(before[4]);d.render_frame();d.tabs.setCurrentIndex(before[3])
            raise
        return {"view_updated":True}

    def _frame(self,p):
        d=self._dialog()
        if any(not self._permitted(str(Path(path).resolve())) for path in d.paths):raise ResultError("SCOPE","open this series through allowed file paths first")
        if not self._frame_permitted(d):raise ResultError("SCOPE","result data is outside the current allowed folder")
        if not 0<=p["index"]<len(d.paths):raise ResultError("FRAME","frame index outside the series")
        if d._loading:raise ResultError("BUSY","result loading is in progress")
        d.select_frame(p["index"]);d.tabs.setCurrentIndex(0)
        return self._job(d,"frames") if d._loading else {"state":"completed","view_updated":True}

    def _peak(self,p):
        d,f=self._frame_data()
        if p["field"] not in f.fields:raise ResultError("FIELD","unknown field")
        field=f.fields[p["field"]];component=self._component(p)
        if component in {"von_mises","principal","hydrostatic"}:
            if not field.components and d.tensor_layout.isChecked() and field.values.shape[1]==6:field=replace(field,components=("xx","yy","zz","xy","yz","zx"))
            values=derived_tensor(field,component,engineering_shear=d.engineering.isChecked()).scalar(0)
        else:values=field.scalar(component)
        valid=np.isfinite(values)&field.coverage
        if field.association=='element':valid&=~f.display_link_mask()
        if p.get("visible_only",False):
            actors=d.renderer.GetActors()
            if actors.GetNumberOfItems()==0 or not actors.GetItemAsObject(0).GetVisibility():valid[:]=False
            mask=getattr(d,"visible_"+field.association+"_mask",None)
            if mask is not None:valid &= np.asarray(mask,dtype=bool)
        rows=np.flatnonzero(valid)
        if not len(rows):raise ResultError("COVERAGE","no covered values in the requested scope")
        extreme=p.get("extreme","maximum");data=values[rows]
        index=int(rows[np.argmin(data) if extreme=="minimum" else np.argmax(abs(data) if extreme=="absolute" else data)])
        ids=f.node_ids if field.association=="node" else f.element_ids
        unit=d.field_unit.text().strip() if d.field.currentData()==p["field"] and d.field_unit.text().strip() else field.unit
        return {"field":p["field"],"association":field.association,"component":component,"value":float(values[index]),"unit":unit,
                "entity_id":(None if ids is None else int(ids[index])) if field.association=='node' else f.native_element_id(index),
                "entity_namespace":None if field.association=='node' else f.element_namespace(index),
                "row_index":index,"time":f.time,"time_unit":f.time_unit,"visible_only":p.get("visible_only",False)}

    def _sync_curves(self):
        d=self._dialog();active={}
        for curve in d.curves:
            if not curve.provenance or any(not self._permitted(p.path) for p in curve.provenance):continue
            previous=self._curve_ids.get(id(curve))
            active[id(curve)]=previous if previous and previous[0] is curve else (curve,uuid.uuid4().hex)
        self._curve_ids=active
        return d,{token:curve for curve,token in active.values()}

    def _history_list(self,p):
        d,curves=self._sync_curves();offset,limit=p.get("offset",0),p.get("limit",200)
        rows=[{"curve_id":token,"name":c.display_name,"unit":c.unit,"time_unit":c.time_unit,"samples":len(c.time),"quantity":c.quantity,"measure":c.measure} for token,c in curves.items()]
        return {"curves":rows[offset:offset+limit],"total":len(rows),"next_offset":offset+limit if offset+limit<len(rows) else None}

    def _selected_curves(self,ids):
        d,curves=self._sync_curves()
        if len(set(ids))!=len(ids) or any(i not in curves for i in ids):raise ResultError("CURVE","unknown, stale or duplicate curve ID")
        return d,[(i,curves[i]) for i in ids]

    def _history_values(self,p):
        d,curves=self._selected_curves(p["curve_ids"]);offset,limit=p.get("offset",0),p.get("limit",2000)
        return {"curves":[{"curve_id":token,"time":c.time[offset:offset+limit].tolist(),"values":c.values[offset:offset+limit].tolist(),"unit":c.unit,"time_unit":c.time_unit,
                           "total_samples":len(c.time),"next_offset":offset+limit if offset+limit<len(c.time) else None} for token,c in curves]}

    def _history_plot(self,p):
        from PySide6.QtCore import Qt
        d,curves=self._selected_curves(p["curve_ids"]);selected={id(c) for _,c in curves}
        if len({c.time_unit for _,c in curves})>1:raise ResultError("UNITS","convert the curves to the same time unit first")
        d.curve_list.blockSignals(True)
        for index,curve in enumerate(d.curves):d.curve_list.item(index).setCheckState(Qt.CheckState.Checked if id(curve) in selected else Qt.CheckState.Unchecked)
        d.curve_list.blockSignals(False);d.x_curve.setCurrentIndex(0);d.x_log.setChecked(False);d.y_log.setChecked(False);d.tabs.setCurrentIndex(1);d.draw_history()
        stream=io.BytesIO();d.figure.savefig(stream,format="png");raw=stream.getvalue();identity=uuid.uuid4().hex
        if hasattr(self.policy,"artifacts"):self.policy.artifacts[identity]={"bytes":raw,"mime_type":"image/png","source":"results.history_plot"}
        return {"view_updated":True,"capture_id":identity,"mime_type":"image/png","data":base64.b64encode(raw).decode("ascii"),"curve_ids":p["curve_ids"]}

    def _history_export(self,p):
        d,curves=self._selected_curves(p["curve_ids"])
        output=self.policy.resolve_file(p["output"],write=True)
        if output.suffix.lower() not in {".csv",".png"}:raise ResultError("FORMAT","history export requires .csv or .png")
        output.parent.mkdir(parents=True,exist_ok=True)
        descriptor,name=tempfile.mkstemp(dir=output.parent,prefix="."+output.name+"-",suffix=output.suffix)
        os.close(descriptor);temporary=Path(name)
        try:
            if output.suffix.lower()==".csv":export_csv([c for _,c in curves],temporary)
            else:
                plotted=self._history_plot({"curve_ids":p["curve_ids"]})
                temporary.write_bytes(base64.b64decode(plotted["data"]))
            # FlushFileBuffers on Windows rejects a read-only file handle.
            with temporary.open("r+b") as stream:os.fsync(stream.fileno())
            os.replace(temporary,output)
        finally:temporary.unlink(missing_ok=True)
        return {"output":p["output"],"curve_ids":p["curve_ids"],"bytes":output.stat().st_size}


for _action in ("results.open","results.contour","results.frame","results.history_plot"):
    ResultsAutomation.actions[_action]["view"]=True
ResultsAutomation.actions["results.history_export"]={"read_level":"full","write":True,"long":False,"view":True}
ResultsAutomation.actions["results.parts"]={"read_level":"structure","write":False,"long":False}
ResultsAutomation.actions["results.visibility"]={"read_level":"local","write":False,"long":False,"view":True}
