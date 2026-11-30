"""Stable animation discovery and one isolated incremental cache worker per run."""
from pathlib import Path
import copy,json,math,os,re,stat,subprocess,sys,tempfile,threading,time
from .contracts import ResultError
from .animation_cache import file_signature


def animation_files(folder,stem,before=None):
    folder=Path(folder).resolve();before=before or {};files=[];seen=set()
    for path in folder.iterdir():
        match=re.fullmatch(re.escape(stem)+r'A(\d+)',path.name)
        if match is None:continue
        if path.is_symlink():raise ResultError('CACHE_SOURCE','animation links are not read outside the run folder')
        signature=file_signature(path)
        if signature['mtime_ns']==before.get(path.name):continue
        number=int(match.group(1))
        if number in seen:raise ResultError('CACHE_SOURCE','two animation names have the same frame number')
        seen.add(number);files.append((number,signature))
    return [signature for _,signature in sorted(files,key=lambda row:row[0])]


class StableSeries:
    def __init__(self,stable_seconds=3.):
        if not math.isfinite(stable_seconds) or stable_seconds<0:raise ResultError('CACHE_TIME','nonnegative finite stability time required')
        self.stable_seconds=stable_seconds;self.observed={};self.committed=None
    def select(self,files,now,*,final=False):
        """Return a stable ordered prefix, even while later files keep arriving."""
        if not math.isfinite(now):raise ResultError('CACHE_TIME','finite monotonic time required')
        current={};selected=[];blocked=False
        for row in files:
            path=row['path'];signature=(row['size'],row['mtime_ns']);old=self.observed.get(path)
            since=old[1] if old is not None and old[0]==signature else now
            current[path]=(signature,since)
            if not final and now-since<self.stable_seconds:blocked=True
            if not blocked:selected.append(row)
        self.observed=current
        key=tuple((r['path'],r['size'],r['mtime_ns']) for r in selected)
        return selected if key and (final or key!=self.committed) else []
    def ready(self,files,now,*,final=False):
        return bool(self.select(files,now,final=final))
    def commit(self,files):self.committed=tuple((r['path'],r['size'],r['mtime_ns']) for r in files)


def worker_command(request):
    if getattr(sys,'frozen',False):return [sys.executable,'result-cache-worker',str(request)]
    from ..worker_paths import module_arguments
    return [sys.executable,*module_arguments('caelab_prep.reconstruction.results.cache_worker',request)]


def _open_log(path):
    """Append only a regular owned-folder entry, without following a link."""
    try:
        if not stat.S_ISREG(path.lstat().st_mode):raise ResultError('CACHE_LOG','cache log must be a regular file, not a link or device')
    except FileNotFoundError:pass
    flags=os.O_WRONLY|os.O_APPEND|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_NONBLOCK',0)
    try:fd=os.open(path,flags)
    except FileNotFoundError:fd=os.open(path,flags|os.O_CREAT|os.O_EXCL,0o600)
    try:
        opened=os.fstat(fd);entry=path.lstat()
        if not stat.S_ISREG(opened.st_mode) or not stat.S_ISREG(entry.st_mode) or (opened.st_dev,opened.st_ino)!=(entry.st_dev,entry.st_ino):raise ResultError('CACHE_LOG','cache log entry changed while opening')
        return os.fdopen(fd,'ab')
    except BaseException:os.close(fd);raise


class LiveResultFeed:
    def __init__(self,folder,stem,*,units=None,before=None,publish=lambda value:None,cancelled=lambda:False,poll_seconds=2.,stable_seconds=3.):
        if not isinstance(stem,str) or not stem or stem in ('.','..') or any(c in stem for c in '/\\\x00'):raise ResultError('CACHE_SOURCE','one run basename is required')
        self.folder=Path(folder).resolve();self.stem=stem;self.units=dict(units or {});self.before=dict(before or {});self.publish=publish;self.cancelled=cancelled
        if not math.isfinite(poll_seconds) or poll_seconds<=0:raise ResultError('CACHE_TIME','positive finite poll interval required')
        self.poll_seconds=poll_seconds;self.series=StableSeries(stable_seconds);self._done=threading.Event();self._thread=None;self._process=None;self._final=True;self._lock=threading.Lock()
        self.state={'state':'waiting','files':0,'vtkhdf':None,'message':'','final':False,'observed_files':0}
    def _emit(self,**values):
        with self._lock:self.state.update(values);value=copy.deepcopy(self.state)
        self.publish(value)
    def snapshot(self):
        with self._lock:return copy.deepcopy(self.state)
    def start(self):
        if self._thread is not None:raise RuntimeError('this live feed has already started')
        self._emit();self._thread=threading.Thread(target=self._work,name='result-cache-feed',daemon=True);self._thread.start();return self
    def finish(self,*,final=True,timeout=None):
        self._final=bool(final);self._done.set()
        if self._thread is not None:self._thread.join(timeout)
        return self._thread is None or not self._thread.is_alive()
    def _stop_process(self):
        process=self._process
        if process is not None and process.poll() is None:
            try:process.terminate()
            except ProcessLookupError:return
            try:process.wait(timeout=2)
            except subprocess.TimeoutExpired:process.kill();process.wait(timeout=2)
    def _build(self,files,*,final=False):
        request={'schema':1,'folder':str(self.folder),'stem':self.stem,'output':self.stem+'.results.vtkhdf','sources':[Path(r['path']).name for r in files],'units':self.units}
        request_path=output_path=None
        try:
            fd,name=tempfile.mkstemp(prefix='.cache-request-',suffix='.json',dir=self.folder);request_path=Path(name)
            with os.fdopen(fd,'w') as stream:json.dump(request,stream)
            self._emit(state='building',observed_files=len(files),message=f'Building results for {len(files)} animation files.',final=False)
            env=dict(os.environ)
            for key in ('PYTHONPATH','PYTHONHOME','PYTHONUSERBASE'):env.pop(key,None)
            env.update(PYTHONNOUSERSITE='1',PYTHONSAFEPATH='1',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1')
            output_fd,output_name=tempfile.mkstemp(prefix='.cache-worker-output-',suffix='.json',dir=self.folder);output_path=Path(output_name)
            with os.fdopen(output_fd,'wb') as output,_open_log(self.folder/(self.stem+'.results-cache.log')) as errors:
                self._process=subprocess.Popen(worker_command(request_path),cwd=self.folder,env=env,stdout=output,stderr=errors,stdin=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
                while self._process.poll() is None:
                    if self.cancelled() or (self._done.is_set() and not self._final):raise InterruptedError('result caching cancelled')
                    time.sleep(.05)
                result=json.loads(output_path.read_text())
                if self._process.returncode!=0:raise ResultError('CACHE_WORKER',result.get('error','cache process failed'))
            self.series.commit(files);self._emit(state='ready' if final else 'building',files=int(result['files']),vtkhdf=result['path'],message=f"Results cover {result['files']} animation files.",final=final)
            return True
        except Exception as exc:
            self._emit(state='failed',message=str(exc),final=final);return False
        finally:
            self._stop_process();self._process=None
            if request_path is not None:request_path.unlink(missing_ok=True)
            if output_path is not None:output_path.unlink(missing_ok=True)
    def _poll(self,*,final=False):
        try:
            files=animation_files(self.folder,self.stem,self.before)
            selected=self.series.select(files,time.monotonic(),final=final)
            if selected:self._build(selected,final=final)
            elif final:self._emit(state='waiting',observed_files=0,message='The run wrote no animation file.',final=True)
        except Exception as exc:self._emit(state='failed',message=str(exc),final=final)
    def _work(self):
        try:
            while not self._done.wait(self.poll_seconds):
                if self.cancelled():break
                self._poll()
            if self._final and not self.cancelled():self._poll(final=True)
            elif self.cancelled():self._emit(state='failed',message='Result caching stopped with the cancelled run.',final=True)
        except Exception as exc:self._emit(state='failed',message=str(exc),final=True)
        finally:self._stop_process()
