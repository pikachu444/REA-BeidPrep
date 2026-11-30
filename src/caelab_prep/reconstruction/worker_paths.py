"""Locate shipped Python source for external CAD and Netgen interpreters."""
from pathlib import Path
import sys


def source_root():
    if getattr(sys,'frozen',False):
        path=Path(sys._MEIPASS)/'worker_source'
        if not (path/'caelab_prep').is_dir():
            raise RuntimeError('This application package is missing its external worker sources.')
        return path
    return Path(__file__).resolve().parents[2]


def worker_script(module):
    if not module.startswith('caelab_prep.') or any(not part.isidentifier() for part in module.split('.')):
        raise ValueError('Choose a packaged CAE worker module.')
    path=source_root().joinpath(*module.split('.')).with_suffix('.py')
    if not path.is_file():raise RuntimeError('The selected external worker source is missing.')
    return path


def module_arguments(module, *arguments):
    """Pin our package before runpy, including on external Python 3.10.

    Keeping cwd preserves relative user input paths. Plain ``-m`` would search
    cwd before PYTHONPATH and could select another product's shared namespace.
    """
    if not module.startswith('caelab_prep.') or any(not part.isidentifier() for part in module.split('.')):
        raise ValueError('Choose a packaged CAE worker module.')
    root=source_root()
    path=root.joinpath(*module.split('.'))
    if not path.with_suffix('.py').is_file() and not (path/'__main__.py').is_file():
        raise RuntimeError('The selected external worker source is missing.')
    bootstrap=('import os,runpy,sys; _dll_handles=[]; '
               '_dll_handles.extend(os.add_dll_directory(p) for p in os.environ.get("PATH","").split(os.pathsep) '
               'if os.name=="nt" and p and os.path.isdir(p)); '
               'root=sys.argv.pop(1); module=sys.argv.pop(1); '
               'sys.path.insert(0,root); sys.argv[0]=module; '
               'runpy.run_module(module,run_name="__main__")')
    return ['-c',bootstrap,str(root),module,*map(str,arguments)]
