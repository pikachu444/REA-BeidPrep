"""Automation of the actual runner, using locally configured executables only."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import re
import math
from ..results.automation import object_schema,validate,S,B,I,N,FILES,UNITS
from ..results.contracts import ResultError
from .service import TERMINAL
from .control import parse_engine_control
from ._snapshot import engine_restart_letter,restart_filename


def listing_summary(path):
    digest=hashlib.sha256();normal=False;user_break=False;errors=warnings=None;messages=[];tail=""
    with path.open("rb") as stream:
        for raw in stream:
            digest.update(raw);line=raw.decode("utf-8",errors="replace");upper=line.upper()
            normal |= bool(re.fullmatch(r"\s*NORMAL TERMINATION\s*",line))
            user_break |= "USER BREAK" in upper
            for label in ("ERROR","WARNING"):
                found=re.search(r"\b(\d+)\s+"+label+r"\(S\)",upper)
                if found:
                    if label=="ERROR":errors=max(errors or 0,int(found.group(1)))
                    else:warnings=max(warnings or 0,int(found.group(1)))
            if any(marker in upper for marker in ("FATAL ERROR","ABNORMAL TERMINATION","ERROR TERMINATION")):errors=max(errors or 0,1)
            if len(messages)<100 and ("WARNING" in upper or "ERROR" in upper):messages.append(line.strip()[:500])
            tail=(tail+line)[-65536:]
    return {"file":path.name,"sha256":digest.hexdigest(),"normal_termination":normal,"user_break":user_break,
            "errors":errors,"warnings":warnings,"messages":messages,"control_metrics":parse_engine_control(tail)}


class RunnerAutomation:
    actions={"runner.start":{"read_level":"structure","write":True,"long":True},
             "runner.status":{"read_level":"structure","write":False,"long":False},
             "runner.command":{"read_level":"structure","write":True,"long":False},
             "runner.summary":{"read_level":"structure","write":False,"long":False},
             "runner.details":{"read_level":"full","write":False,"long":False}}
    schemas={
        "runner.start":object_schema({"input":S,"model":B,"engine_inputs":FILES,"restart_from":S,"units":object_schema({key:S for key in ("mass","length","time")}),
            "threads":{"type":"integer","minimum":1,"maximum":1024},"processes":{"type":"integer","minimum":1,"maximum":1024},"timeout":{"type":"number","minimum":.1,"maximum":1e8}},("input","threads","processes","timeout")),
        "runner.status":object_schema({"run_id":S}),
        "runner.command":object_schema({"run_id":S,"command":{"type":"string","enum":["INFO","STOP","KILL","ANIM","RFILE","OUTP","CANCEL"]},"cycle":I,"at_time":{"type":"number","minimum":0}},("run_id","command")),
        "runner.summary":object_schema({"run_id":S,"files":FILES,"model":B}),
        "runner.details":object_schema({"run_id":S,"files":FILES,"model":B}),
    }

    def __init__(self,host,policy):self.host,self.policy=host,policy;self._runs={};self._latest=None

    def dispatch(self,action,params):
        if action not in self.actions:raise ResultError("ACTION","unknown runner action")
        validate(params,self.schemas[action])
        try:return getattr(self,"_"+action.split(".")[1])(params)
        except ResultError as exc:raise ResultError(exc.code,"runner operation could not be completed; inspect the native runner and advertised schema") from None
        except Exception as exc:
            if hasattr(exc,"code"):raise
            raise ResultError("RUNNER_OPERATION","runner operation failed") from None

    def _dialog(self,create=False):
        d=getattr(self.host,"reconstruction_runner_dialog",None)
        if d is None and create:
            action=getattr(self.host,"reconstruction_runner_action",None)
            if action is None:raise ResultError("HOST","native runner action is not installed")
            action.trigger();d=self.host.reconstruction_runner_dialog
        if d is None:raise ResultError("RUNNER","no native runner is open")
        return d

    def _start(self,p):
        if not getattr(self.policy,"run_enabled",False):raise ResultError("RUN_PERMISSION","automated runs are disabled")
        cap=getattr(self.policy,"max_run_seconds",None);threads=getattr(self.policy,"max_threads",0)
        if type(cap) not in (int,float) or not math.isfinite(cap) or cap<=0:raise ResultError("RUN_PERMISSION","a positive runtime cap must be configured locally")
        if p["timeout"]>cap or p["threads"]*p["processes"]>threads:raise ResultError("RUN_LIMIT","requested resources exceed the local run authorization")
        # Match the native timeout control exactly; never round a request up
        # beyond the authorized execution deadline.
        if round(p["timeout"],2)!=p["timeout"]:raise ResultError("PARAMS","timeout precision is one hundredth of a second")
        model=p.get("model",False)
        source=self.policy.resolve_file(p["input"],model=model)
        engines=[self.policy.resolve_file(path,model=model) for path in p.get("engine_inputs",[])]
        restart=self.policy.resolve_file(p["restart_from"],directory=True) if p.get("restart_from") else None
        root=self.policy.resolve_file("runs",write=True,directory=True)
        parsed=re.fullmatch(r"([^/\\\r\n\x00]+)_(\d{4})\.rad",source.name,re.I)
        if parsed is None:raise ResultError("INPUT","select a numbered Starter or Engine deck")
        allowed={"mass":{"unknown","kg","g","mg","Mg","t"},"length":{"unknown","m","mm","cm"},"time":{"unknown","s","ms","us"}}
        if any(value not in allowed[key] for key,value in p.get("units",{}).items()):raise ResultError("UNITS","unsupported runner base-unit declaration")
        d=self._dialog(True)
        current=d.service.snapshot() if d.service is not None else None
        if current and current["state"] not in TERMINAL:raise ResultError("BUSY","the native runner already owns a run")
        if d.arguments.text().strip():raise ResultError("ARGS","clear local extra arguments before an automated run")
        executable_fields=(d.engine_exe,d.starter_exe) if int(parsed.group(2))==0 else (d.engine_exe,)
        if p["processes"]>1:executable_fields=(*executable_fields,d.mpi)
        if any(not Path(widget.text()).is_file() for widget in executable_fields):raise ResultError("EXECUTABLE","configure the solver executables in the native runner first")
        for key,value in p.get("units",{}).items():
            if key not in d.unit_fields or d.unit_fields[key].findText(value)<0:raise ResultError("UNITS","unsupported runner base-unit declaration")
        for key in ("threads","processes","timeout"):
            widget=getattr(d,key)
            if not widget.minimum()<=p[key]<=widget.maximum():raise ResultError("RANGE",f"{key} is outside the configured native control range")
        name,number=parsed.group(1),int(parsed.group(2))
        if not engines:
            default=source.with_name(name+"_0001.rad") if number==0 else source
            boundary=self.policy.model if model else self.policy.working
            engines=[self.policy.resolve_file(default.relative_to(boundary).as_posix(),model=model)]
        expected=1 if number==0 else number
        letters=[]
        for offset,engine in enumerate(engines):
            if engine.parent!=source.parent or engine.name!=f"{name}_{expected+offset:04d}.rad":raise ResultError("INPUT","Engine inputs must be sequential in the selected job folder")
            try:letters.append(engine_restart_letter(engine.read_bytes(),name,expected+offset))
            except ValueError:raise ResultError("INPUT","Engine RUN card and input number must agree") from None
        if number==0 and restart is not None:raise ResultError("INPUT","restart inputs require an Engine deck")
        if number:
            directory=restart or source.parent
            boundary=self.policy.working if restart else self.policy.model if model else self.policy.working
            for partition in range(1,p["processes"]+1):
                candidate=directory/restart_filename(name,number-1,partition,letters[0])
                self.policy.resolve_file(candidate.relative_to(boundary).as_posix(),model=model and restart is None)
        d.starter.setText(str(source));d.run_root.setText(str(root));d.engine_files.setPlainText("\n".join(str(path) for path in engines));d.restart_folder.setText(str(restart) if restart else "")
        for key in ("threads","processes","timeout"):getattr(d,key).setValue(p[key])
        for key,value in p.get("units",{}).items():d.unit_fields[key].setCurrentText(value)
        run_id=d.start_configured_run();self._runs[run_id]=root;self._latest=run_id
        return {"run_id":run_id,"state":"preparing","asynchronous":True}

    def _record(self,run_id):
        if not isinstance(run_id,str) or not re.fullmatch(r"[a-f0-9]{32}",run_id):raise ResultError("RUN","invalid run ID")
        d=getattr(self.host,"reconstruction_runner_dialog",None)
        receipt=self.policy.resolve_file(f"runs/{run_id}/run.json");root=receipt.parent.parent
        if run_id in self._runs and self._runs[run_id]!=root:raise ResultError("SCOPE","the run belongs to a previously selected working folder")
        if d is not None and d.service is not None and d.service.root==root:
            row=d.service.snapshot(run_id)
        else:row=json.loads((root/run_id/"run.json").read_text())
        if row.get("id")!=run_id:raise ResultError("RUN","run receipt ID does not match")
        return root,row

    def _status(self,p):
        run_id=p.get("run_id",self._latest)
        if run_id is None:return {"state":"idle"}
        root,row=self._record(run_id)
        cache=row.get('results_file',{})
        return {"run_id":run_id,"state":row["state"],"phase":row.get("phase"),"active_engine":row.get("active_engine"),
                "created_at":row["created_at"],"finished_at":row.get("finished_at"),"progress":row.get("progress",{}),
                "stages":[{k:s.get(k) for k in ("name","run_number","state","returncode")} for s in row["stages"]],
                "error_code":"run_failed" if row.get("error") else None,"artifact_count":len(row.get("artifacts",{})),
                "results_cache":{"state":cache.get('state','waiting'),"files":cache.get('files',0),
                                 "available":bool(cache.get('vtkhdf') and cache.get('files',0)),"final":cache.get('final',False)}}

    def _command(self,p):
        root,row=self._record(p["run_id"]);d=self._dialog()
        if d.service is None or d.service.root!=root or not d.service.snapshot() or d.service.snapshot()["id"]!=p["run_id"]:raise ResultError("OWNER","this process does not own the requested run")
        if p["command"]=="CANCEL":
            if "cycle" in p or "at_time" in p:raise ResultError("PARAMS","process cancellation cannot be scheduled")
            accepted=d.service.cancel();d.refresh()
            return {"run_id":p["run_id"],"cancellation_requested":accepted,"state":d.service.snapshot()["state"]}
        d.service.send(p["command"],cycle=p.get("cycle"),at_time=p.get("at_time"));d.refresh()
        return {"run_id":p["run_id"],"command":p["command"],"request_written":True,"effect_verified":False}

    def _summary(self,p):return self._summarize(p,details=False)

    def _details(self,p):return self._summarize(p,details=True)

    def _summarize(self,p,*,details):
        if bool(p.get("run_id"))==bool(p.get("files")):raise ResultError("PARAMS","choose a run ID or explicit listing files")
        observed=False;state=None
        if p.get("run_id"):
            root,row=self._record(p["run_id"]);folder=root/p["run_id"];state=row["state"]
            observed=bool(row["stages"]) and all(s.get("returncode") is not None for s in row["stages"])
            paths=[folder/name for name in row["artifacts"] if Path(name).suffix.lower() in {".out",".ctl"}]
            for path in paths:
                if not path.resolve().is_relative_to(folder.resolve()):raise ResultError("PATH","listing escapes its run folder")
        else:paths=[self.policy.resolve_file(name,model=p.get("model",False)) for name in p["files"]]
        if not paths:raise ResultError("LISTING","no solver listings are available")
        if any(not path.is_file() or path.suffix.lower() not in {".out",".ctl",".log"} for path in paths):raise ResultError("LISTING","only existing .out/.ctl/.log files are accepted")
        summaries=[listing_summary(path) for path in paths]
        if p.get("run_id"):
            for path,summary in zip(paths,summaries):
                if row["artifacts"][path.relative_to(folder).as_posix()]["sha256"]!=summary["sha256"]:raise ResultError("SOURCE_CHANGED","listing changed after the run receipt")
        if not details:
            for summary in summaries:
                summary.pop("messages",None)
                if summary["control_metrics"] is not None:
                    summary["control_metrics"]={key:value for key,value in summary["control_metrics"].items() if key in {
                        "cycle","time","time_step","energy_error_percent","internal_energy","kinetic_energy",
                        "rotational_kinetic_energy","external_work","relative_mass_error","elapsed_seconds","remaining_seconds"}}
        return {"process_exit_observed":observed,"recorded_state":state,"files":summaries}
