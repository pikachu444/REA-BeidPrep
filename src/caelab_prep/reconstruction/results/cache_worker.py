"""Static child-process entry for a run's animation cache; no user code execution."""
import contextlib,json,os,re,sys
from pathlib import Path


def main(argv=None):
    argv=list(sys.argv[1:] if argv is None else argv)
    try:
        if len(argv)!=1:raise ValueError('one cache request JSON is required')
        request=json.loads(Path(argv[0]).read_text())
        if set(request)!={'schema','folder','stem','output','sources','units'} or request['schema']!=1:raise ValueError('invalid cache request schema')
        folder=Path(request['folder']).resolve(strict=True)
        if not folder.is_dir():raise ValueError('run folder is not a directory')
        stem=request['stem']
        if not isinstance(stem,str) or not stem or Path(stem).name!=stem:raise ValueError('one run basename is required')
        names=request['sources'];output=request['output']
        if not isinstance(names,list) or not names or not all(isinstance(n,str) and re.fullmatch(re.escape(stem)+r'A\d+',n) for n in names):raise ValueError('only this run’s animation basenames are accepted')
        if not isinstance(output,str) or Path(output).name!=output or not output.endswith('.vtkhdf'):raise ValueError('cache output must be one VTKHDF basename')
        paths=[folder/n for n in names];target=folder/output
        if any(p.is_symlink() or p.resolve().parent!=folder for p in [*paths,target]):raise ValueError('cache input/output must remain inside the run folder')
        try:
            if hasattr(os,'nice'):os.nice(5)
        except OSError:pass
        from .units import coherent_units
        coherent_units(request['units'])
        from .animation_cache import update_animation_cache
        with contextlib.redirect_stdout(sys.stderr):result=update_animation_cache(paths,target,units=request['units'])
        print(json.dumps(result,allow_nan=False));return 0
    except Exception as exc:
        print(json.dumps({'error':f'{type(exc).__name__}: {exc}'},allow_nan=False));return 1


if __name__=='__main__':raise SystemExit(main())
