"""Standalone OpenRadioss execution, owned processes and durable run receipts."""
from __future__ import annotations

import copy
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shlex
import signal
import subprocess
import tempfile
import threading
import time
import uuid

from filelock import FileLock, Timeout

from ._snapshot import snapshot_radioss_input
from .control import parse_engine_control


TERMINAL = {"completed", "failed", "cancelled", "interrupted", "user_stopped"}


def _now():
    return datetime.now(timezone.utc).isoformat()


def atomic_write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=path.name+".", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        for attempt in range(20):
            try:
                os.replace(temporary, path)
                break
            except PermissionError:
                if attempt == 19: raise
                time.sleep(.025)
    finally:
        if temporary is not None: temporary.unlink(missing_ok=True)


def split_arguments(text):
    args = shlex.split(text, posix=os.name != "nt") if isinstance(text, str) else list(text)
    for arg in args:
        if not isinstance(arg, str) or "\0" in arg:
            raise ValueError("Solver arguments must be strings without NUL")
        if re.match(r"^-(?:i|input)(?:=|$)", arg, re.I):
            raise ValueError("The exported input file is selected separately")
    return tuple(args)


@dataclass(frozen=True)
class RunRequest:
    starter: str
    starter_executable: str
    engine_executable: str
    solver_root: str | None = None
    threads: int = 1
    processes: int = 1
    mpi_executable: str | None = None
    extra_arguments: tuple[str, ...] | str = ()
    timeout: float = 3600
    units: dict = field(default_factory=dict)
    environment: dict = field(default_factory=dict)
    engine_inputs: tuple[str,...] = ()
    restart_from: str | None = None
    solver_selection: object | None = None

    def __post_init__(self):
        if any(type(v) is not int or v < 1 for v in (self.threads, self.processes)):
            raise ValueError("Thread and process counts must be positive integers")
        if not math.isfinite(self.timeout) or self.timeout <= 0:
            raise ValueError("A positive finite timeout is required")
        object.__setattr__(self, "extra_arguments", split_arguments(self.extra_arguments))
        object.__setattr__(self,"engine_inputs",tuple(str(p) for p in self.engine_inputs))
        if self.solver_selection is not None:
            from ...application.solver_capabilities import SolverSelection
            selected = SolverSelection.from_dict(self.solver_selection) if isinstance(self.solver_selection,dict) else self.solver_selection
            if not isinstance(selected,SolverSelection):raise ValueError("Invalid experimental solver selection")
            object.__setattr__(self,"solver_selection",selected)
            if self.extra_arguments or self.mpi_executable or self.processes != 1 or self.threads != 1:
                raise ValueError("실험 solver는 추가 인자·MPI 없이 1 프로세스·1 스레드로 실행해야 합니다.")
        if self.processes > 1 and not self.mpi_executable:
            raise ValueError("Multiple processes require an explicitly configured MPI executable and MPI Engine")


def _verify_selected_solver(request):
    if request.solver_selection is None:return None
    from ...application.solver_capabilities import verify_solver_selection
    selection=verify_solver_selection(request.solver_selection,processes=request.processes,threads=request.threads)
    if (str(Path(request.starter_executable).expanduser().resolve()),str(Path(request.engine_executable).expanduser().resolve())) != (selection.starter_executable,selection.engine_executable):
        raise ValueError("실제 실행할 Starter·Engine 경로가 선택한 실험 프로필과 다릅니다.")
    return selection


def _restart_artifact(path):
    """Bind one completed restart to its producer before the next stage."""
    from ._snapshot import fingerprint
    before = fingerprint(path)
    if path.is_symlink() or before is None or not path.is_file() or not before["st_size"]:
        raise ValueError(f"실험 재시작 파일이 없거나 별칭입니다: {path.name}")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    if fingerprint(path) != before:
        raise ValueError(f"확인 중 실험 재시작 파일이 변경되었습니다: {path.name}")
    return {"sha256": digest.hexdigest(), "bytes": before["st_size"]}


def build_commands(request: RunRequest, snapshot):
    args = list(request.extra_arguments)
    commands=[]
    if snapshot.get("execution_input"):
        commands.append(("starter",[request.starter_executable,"-i",snapshot["execution_input"],"-np",str(request.processes),"-nt",str(request.threads),*args]))
    for stage in snapshot.get("engine_files",[{"input":snapshot["engine_input"]}]):
        engine=[request.engine_executable,"-i",stage["input"],"-nt",str(request.threads),*args]
        if request.processes>1:engine=[request.mpi_executable,"-n",str(request.processes),*engine]
        commands.append(("engine",engine))
    return tuple(commands)


def runtime_environment(request):
    env = dict(os.environ)
    env.update(request.environment)
    if request.solver_root:
        root = Path(request.solver_root).resolve()
        env["OPENRADIOSS_PATH"] = str(root)
        env["RAD_CFG_PATH"] = str(root / "hm_cfg_files")
        platform = "win64" if os.name == "nt" else "linux64"
        h3d = root / "extlib" / "h3d" / "lib" / platform
        env["RAD_H3D_PATH"] = str(h3d)
        directories = [root/"exec", root/"extlib"/"hm_reader"/platform, h3d,
                       root/"extlib"/"intelOneAPI_runtime"/platform]
        key = "PATH" if os.name == "nt" else "LD_LIBRARY_PATH"
        env[key] = os.pathsep.join([str(p) for p in directories if p.is_dir()] + [env.get(key, "")])
    env["OMP_NUM_THREADS"] = str(request.threads)
    env.pop("OMP_DYNAMIC", None)
    return env


def control_text(command, *, cycle=None, at_time=None):
    command = command.upper().strip("/")
    if command not in {"STOP", "KILL", "ANIM", "RFILE", "OUTP", "INFO"}:
        raise ValueError("Unknown Engine control command")
    lines = []
    if cycle is not None:
        if type(cycle) is not int or cycle < 0: raise ValueError("Cycle must be a nonnegative integer")
        lines.append(f"/CYCLE/{cycle}")
    if at_time is not None:
        if not math.isfinite(at_time) or at_time < 0: raise ValueError("Time must be finite and nonnegative")
        lines.append(f"/TIME/{float(at_time)!r}")
    return "\n".join([*lines, "/"+command])+"\n"


def _stage_valid(folder, snapshot, phase, returncode,run_number=1,processes=1):
    if returncode != 0: raise RuntimeError(f"{phase} exited with code {returncode}")
    sequence = "0000" if phase == "starter" else f"{run_number:04d}"
    path = folder / f"{snapshot['run_name']}_{sequence}.out"
    text = path.read_text(encoding="utf-8", errors="replace")
    errors = re.findall(r"(?im)^\s*(\d+)\s+ERROR\(S\)\s*$", text)
    if any(int(x) > 0 for x in errors) or re.search(r"(?im)^\s*(FATAL ERROR|ABNORMAL TERMINATION|ERROR TERMINATION|TERMINATION WITH ERROR)", text):
        raise RuntimeError(f"{phase}: solver listing reports an error")
    normal = bool(re.search(r"(?im)^\s*NORMAL TERMINATION\s*$", text))
    warning = bool(re.search(r"(?im)^\s*TERMINATION WITH WARNING\s*$", text))
    if not normal and not (phase == "starter" and warning and errors and int(errors[-1]) == 0):
        raise RuntimeError(f"{phase}: normal termination was not found in {path.name}")
    if phase == "starter":
        for partition in range(1,processes+1):
            restart = folder / f"{snapshot['run_name']}_0000_{partition:04d}.rst"
            if not restart.is_file() or restart.stat().st_size == 0:raise RuntimeError(f"Starter produced no restart partition {partition} for Engine")
    return {"listing": path.name, "warning": warning, "user_break": "USER BREAK" in text.upper()}


def _posix_group_running(group):
    """A sent signal is not termination; Linux zombies are already terminated."""
    proc=Path("/proc")
    if proc.is_dir():
        for path in proc.glob("[0-9]*/stat"):
            try:
                fields=path.read_text().rsplit(") ",1)[1].split()
                if int(fields[2])==group and fields[0] not in {"Z","X"}:return True
            except (OSError,ValueError,IndexError):continue
        return False
    try:os.killpg(group,0)
    except ProcessLookupError:return False
    return True


class RunService:
    """Owns one active process tree; reopening records never adopts stored PIDs."""
    def __init__(self, root):
        if not os.fspath(root).strip(): raise ValueError('Choose a nonempty execution folder.')
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self._guard = threading.RLock()
        self._lease = FileLock(str(self.root / ".solver-owner.lock"), thread_local=False)
        self._thread = None
        self._record = None
        self._process = None
        self._group = None
        self._cancel = threading.Event()
        self._control_stamp=None
        self._result_feed=None
        self.recover()

    def recover(self):
        if self._thread is not None and self._thread.is_alive(): return
        try: self._lease.acquire(timeout=0)
        except Timeout: return
        try:
            for path in self.root.glob("*/run.json"):
                record = json.loads(path.read_text())
                if record.get("state") not in TERMINAL:
                    record.update(state="interrupted", error="Previous owner ended before a terminal receipt", finished_at=_now())
                    atomic_write(path, json.dumps(record, allow_nan=False, indent=2).encode())
        finally: self._lease.release()

    def _save(self, **updates):
        with self._guard:
            self._record.update(updates)
            atomic_write(Path(self._record["workdir"])/"run.json", json.dumps(self._record, allow_nan=False, indent=2).encode())

    def start(self, request: RunRequest):
        with self._guard:
            if self._thread is not None and self._thread.is_alive(): raise RuntimeError("A solver run is already active")
            from .paths import ensure_request_paths
            ensure_request_paths(request, self.root)
            _verify_selected_solver(request)
            self._lease.acquire(timeout=0)
            try:
                selected=re.search(r"_(\d{4})\.rad$",str(request.starter),re.I)
                continuation=selected is not None and int(selected.group(1))>0
                executables=(request.engine_executable,) if continuation else (request.starter_executable,request.engine_executable)
                if request.processes > 1: executables=(*executables,request.mpi_executable)
                for executable in executables:
                    if executable is not None and not Path(executable).is_file(): raise ValueError(f"Executable not found: {executable}")
                run_id = uuid.uuid4().hex
                folder = self.root/run_id
                folder.mkdir()
                self._record = {"schema_version": 1, "id": run_id, "workdir": str(folder), "state": "preparing",
                                "created_at": _now(), "finished_at": None, "request": asdict(request), "stages": [],
                                "progress": {}, "snapshot": None, "error": "", "artifacts": {}, "user_stop_requested": False}
                self._cancel.clear()
                self._control_stamp=None
                self._save()
                self._thread = threading.Thread(target=self._work, args=(request,), daemon=True)
                self._thread.start()
                return run_id
            except BaseException:
                self._lease.release()
                raise

    def snapshot(self, run_id=None):
        with self._guard:
            if self._record is not None and (run_id is None or run_id == self._record["id"]):
                return copy.deepcopy(self._record)
        if run_id is None: return None
        if not re.fullmatch(r"[a-f0-9]{32}", run_id): raise ValueError("Invalid run ID")
        return json.loads((self.root/run_id/"run.json").read_text())

    def records(self):
        rows=[json.loads(p.read_text()) for p in self.root.glob("*/run.json")]
        return sorted(rows,key=lambda r:(r.get("created_at",""),r["id"]))

    def cancel(self):
        with self._guard:
            if self._thread is None or not self._thread.is_alive(): return False
            self._cancel.set()
            return True

    def wait(self, timeout=None):
        thread = self._thread
        if thread is not None: thread.join(timeout)
        return self.snapshot()

    def close(self, timeout=5):
        self.cancel()
        self.wait(timeout)
        return self._thread is None or not self._thread.is_alive()

    def send(self, command, *, cycle=None, at_time=None):
        text = control_text(command, cycle=cycle, at_time=at_time)
        with self._guard:
            if not self._record or self._record.get("phase") != "engine" or self._record["state"] != "running":
                raise RuntimeError("Engine is not running")
            snapshot = self._record["snapshot"]
            target = Path(self._record["workdir"])/f"{snapshot['run_name']}_{self._record.get('active_engine',1):04d}.ctl"
            atomic_write(target, text.encode("ascii"))
            updates = {"last_control": {"command": command, "text": text, "sent_at": _now()}}
            if command.upper().strip("/") in {"STOP", "KILL"}: updates["user_stop_requested"] = True
            self._save(**updates)

    def _read_control(self):
        with self._guard:self._read_control_locked()

    def _read_control_locked(self):
        snapshot=self._record.get("snapshot")
        if not snapshot:return
        path=Path(self._record["workdir"])/f"{snapshot['run_name']}_{self._record.get('active_engine',1):04d}.ctl"
        try:
            stamp=(path.stat().st_mtime_ns,path.stat().st_size)
            if stamp==self._control_stamp:return
            with path.open("r",encoding="ascii",errors="replace") as stream:text=stream.read(65536)
        except OSError:return
        metrics=parse_engine_control(text)
        if metrics is None:return
        self._control_stamp=stamp
        updates={"control_state":{**metrics,"observed_at":_now(),"source":path.name}}
        control=self._record.get("last_control")
        if control and not control.get("response_observed_at"):updates["last_control"]={**control,"response_observed_at":_now()}
        self._save(**updates)

    def _check(self):
        if self._cancel.is_set(): raise InterruptedError("Cancelled by user")

    def _terminate(self):
        process = self._process
        if process is None: return
        if os.name == "nt":
            if self._group is not None: self._group.terminate()
            elif process.poll() is None: process.kill()
        else:
            try: os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError: pass
            deadline = time.monotonic()+.5
            while time.monotonic() < deadline:
                process.poll()
                if not _posix_group_running(process.pid):break
                time.sleep(.025)
            try: os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError: pass
        process.wait(timeout=3)
        if os.name!="nt":
            deadline=time.monotonic()+3
            while _posix_group_running(process.pid):
                if time.monotonic()>=deadline:raise TimeoutError("Owned process group did not finish after SIGKILL")
                time.sleep(.01)

    def _progress(self, log, position):
        with log.open("rb") as stream:
            stream.seek(position)
            data = stream.read(256*1024)
            position = stream.tell()
        added = data.decode("utf-8", errors="replace")
        text = getattr(self, "_log_partial", "")+added
        self._log_partial = text.rsplit("\n", 1)[-1][-4096:]
        progress = dict(self._record["progress"])
        cycles = re.findall(r"NC=\s*(\d+)\s+T=\s*([-+\d.Ee]+)", text)
        if cycles:
            try:
                value = float(cycles[-1][1])
                if math.isfinite(value): progress.update(cycle=int(cycles[-1][0]), time=value)
            except ValueError: pass
        totals=re.findall(r"TOTAL NUMBER OF CYCLES\s*:\s*(\d+)",text)
        if totals:progress["total_cycles"]=int(totals[-1])
        elapsed=re.findall(r"ELAPSED TIME\s*=\s*([\d.]+)\s*s",text)
        if elapsed:progress["elapsed_seconds"]=float(elapsed[-1])
        estimates = re.findall(r"ELAPSED TIME\s*=\s*([\d.]+)\s*s\s+REMAINING TIME\s*=\s*([\d.]+)\s*s", text)
        if estimates:
            try: progress.update(elapsed_seconds=float(estimates[-1][0]), remaining_seconds=float(estimates[-1][1]))
            except ValueError: pass
        if added: self._save(progress=progress, log_tail=(self._record.get("log_tail", "")+added)[-32768:])
        return position

    def _run(self, phase, argv, request, deadline,run_number=1):
        folder = Path(self._record["workdir"])
        selection = _verify_selected_solver(request)
        restart_inputs = {}
        if selection is not None:
            from ...application.solver_capabilities import requirement_for_selection, validate_solver_profile_decks
            snapshot=self._record["snapshot"]
            if snapshot["solver_requirement"] != requirement_for_selection(selection):
                raise ValueError("실행 snapshot의 solver 요구조건이 달라졌습니다.")
            contents=[]
            for item in snapshot["files"]:
                if item.get("role")=="restart":
                    actual = _restart_artifact(folder/item["execution_path"])
                    if actual["sha256"] != item["execution_sha256"]:
                        raise ValueError("실행 직전 복사한 실험 재시작 파일이 변경되었습니다.")
                    continue
                path=folder/item["execution_path"];data=path.read_bytes()
                if hashlib.sha256(data).hexdigest()!=item["execution_sha256"]:
                    raise ValueError("실행 직전 실험 입력 사본이 변경되었습니다.")
                contents.append((item["execution_path"],data))
            validate_solver_profile_decks(contents, snapshot["solver_requirement"])
            if phase == "engine":
                from ._snapshot import restart_filename
                engine_stage = next(item for item in snapshot["engine_files"] if item["run_number"] == run_number)
                filename = restart_filename(snapshot["run_name"], run_number-1, 1, engine_stage.get("restart_letter"))
                expected = next(({"sha256": item["execution_sha256"]} for item in snapshot["files"]
                                 if item.get("role") == "restart" and item["execution_path"] == filename), None)
                if expected is None:
                    producer = next((item for item in reversed(self._record["stages"])
                                     if item["state"] == "completed" and item["run_number"] == run_number-1), {})
                    expected = producer.get("restart_artifacts", {}).get(filename)
                actual = _restart_artifact(folder/filename)
                if expected is None or actual["sha256"] != expected["sha256"]:
                    raise ValueError("이전 실험 단계가 생성한 재시작 파일이 변경되었거나 기록이 없습니다.")
                restart_inputs[filename] = actual
        numbered=phase=="engine" and (run_number!=1 or len(self._record["snapshot"].get("engine_files",[]))>1)
        log = folder/(f"engine-{run_number:04d}.log" if numbered else f"{phase}.log")
        self._log_partial = ""
        self._control_stamp=None
        self._save(state="running", phase=phase,active_engine=run_number if phase=="engine" else None,control_state={},last_control=None,progress={},log_tail="")
        stage = {"name": phase,"run_number":run_number if phase=="engine" else 0,"input":argv[argv.index("-i")+1], "argv": argv, "state": "running", "started_at": _now(), "log": log.name}
        if selection is not None:
            stage["solver_binding"] = selection.to_dict()
            stage["restart_inputs"] = restart_inputs
        self._save(stages=[*self._record["stages"], stage])
        with log.open("wb") as stream:
            # Win32 CREATE_SUSPENDED is not exported by Python's subprocess.
            # Keep the solver suspended until its Job Object owns the process.
            flags = 0x00000004 if os.name == "nt" else 0
            self._process = subprocess.Popen(argv, cwd=folder, env=runtime_environment(request), stdin=subprocess.DEVNULL,
                                             stdout=stream, stderr=subprocess.STDOUT, start_new_session=os.name != "nt", creationflags=flags)
            if os.name == "nt":
                from ._windows import _WindowsRunGroup, _resume_owned_windows_process
                self._group = _WindowsRunGroup(self._process)
                _resume_owned_windows_process(self._process)
            position = 0
            last_info=0.
            while self._process.poll() is None:
                self._check()
                if time.monotonic() > deadline: raise TimeoutError("Solver timeout")
                position = self._progress(log, position)
                if phase=="engine":
                    self._read_control()
                    # Serialize with user commands. A read-only poll must not
                    # replace an outstanding control request.
                    with self._guard:
                        control=self._record.get("last_control") or {}
                        if (not control or control.get("response_observed_at")) and time.monotonic()-last_info>=1:
                            target=folder/f"{self._record['snapshot']['run_name']}_{run_number:04d}.ctl"
                            if not target.exists() or parse_engine_control(target.read_text(errors="replace")) is not None:
                                atomic_write(target,b"/INFO\n");last_info=time.monotonic()
                self._cancel.wait(.05)
            self._check()
            self._progress(log, position)
            if phase=="engine":self._read_control()
            code = self._process.returncode
            if self._group is not None:
                self._group.finish(grace=.1, timeout=3)
                self._group = None
            # Even a normally exiting solver must not leave an owned child
            # process behind. A separate process group contains only this job.
            if os.name != "nt": self._terminate()
            self._process = None
            stage["returncode"]=code
            self._save(stages=[*self._record["stages"][:-1],stage])
        result = _stage_valid(folder, self._record["snapshot"], phase, code,run_number,request.processes)
        if selection is not None:
            pattern = re.compile(re.escape(self._record["snapshot"]["run_name"])+rf"_{run_number:04d}_\d{{4}}(?:_[A-Z])?\.rst")
            stage["restart_artifacts"] = {path.name: _restart_artifact(path) for path in folder.iterdir()
                                          if pattern.fullmatch(path.name)}
        stage.update(state="completed", returncode=code, finished_at=_now(),progress=copy.deepcopy(self._record["progress"]),control_state=copy.deepcopy(self._record.get("control_state",{})), **result)
        self._save(stages=[*self._record["stages"][:-1], stage])
        return result

    def _work(self, request):
        state, error = "failed", ""
        folder = Path(self._record["workdir"])
        try:
            snapshot = snapshot_radioss_input(request.starter,folder,self._check,engine_inputs=request.engine_inputs,restart_from=request.restart_from,processes=request.processes,solver_selection=request.solver_selection)
            self._save(snapshot=snapshot,solver_requirement=snapshot.get("solver_requirement"))
            from ..results.live_feed import LiveResultFeed
            before={p.name:p.stat().st_mtime_ns for p in folder.iterdir() if p.is_file()}
            self._result_feed=LiveResultFeed(folder,snapshot['run_name'],units=request.units,before=before,publish=lambda state:self._save(results_file=state),cancelled=self._cancel.is_set).start()
            deadline = time.monotonic()+request.timeout
            stopped = False
            for phase, argv in build_commands(request, snapshot):
                self._check()
                run_number=0
                if phase=="engine":
                    selected=argv[argv.index("-i")+1]
                    stage=next(s for s in snapshot["engine_files"] if s["input"]==selected);run_number=stage["run_number"]
                    from ._snapshot import restart_filename
                    for partition in range(1,request.processes+1):
                        restart=folder/restart_filename(snapshot["run_name"],run_number-1,partition,stage.get("restart_letter"))
                        if not restart.is_file() or not restart.stat().st_size:raise RuntimeError(f"Missing restart before Engine {run_number}: {restart.name}")
                result = self._run(phase, argv, request, deadline,run_number)
                stopped |= result["user_break"]
                if stopped:break
            state = "user_stopped" if stopped else "completed"
        except InterruptedError as exc: state, error = "cancelled", str(exc)
        except Exception as exc: state, error = "failed", f"{type(exc).__name__}: {exc}"
        finally:
            try: self._terminate()
            except Exception as exc: state, error = "failed", error+f"; process cleanup failed: {exc}"
            if self._result_feed is not None:
                # This is the service's background owner thread, not Qt. The
                # cache worker observes cancellation and owns no solver process.
                self._result_feed.finish(final=state!='cancelled')
                self._result_feed=None
            last_code=self._process.returncode if self._process is not None else None
            self._process = None
            try:
                if self._group is not None:
                    try:self._group.close()
                    except Exception as exc:state,error="failed",error+f"; job handle cleanup failed: {exc}"
                    finally:self._group=None
                stages = self._record["stages"]
                if stages and stages[-1]["state"] == "running":
                    last={**stages[-1],"state":state,"finished_at":_now(),"error":error}
                    if last_code is not None:last["returncode"]=last_code
                    stages = [*stages[:-1],last]
                artifacts = {}
                inputs = {f["execution_path"] for f in (self._record.get("snapshot") or {}).get("files", [])}
                for path in folder.rglob("*"):
                    if path.is_file() and not path.is_symlink():
                        relative = path.relative_to(folder).as_posix()
                        if relative not in inputs and not relative.startswith(".source/") and relative != "run.json":
                            digest = hashlib.sha256()
                            with path.open("rb") as stream:
                                for block in iter(lambda: stream.read(1024*1024), b""): digest.update(block)
                            artifacts[relative] = {"sha256": digest.hexdigest(), "bytes": path.stat().st_size}
                self._save(state=state, error=error, artifacts=artifacts, stages=stages, finished_at=_now())
            finally: self._lease.release()
