"""Source-checkout installer for an isolated Linux desktop environment."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
EXTRAS='.[gui,cad,reconstruction,native-build,nastran]'


def main(argv=None):
    parser=argparse.ArgumentParser(description='Install and run BeidPrep Replica in this checkout only')
    parser.add_argument('--install-only',action='store_true')
    parser.add_argument('--dry-run',action='store_true')
    parser.add_argument('--force-reinstall',action='store_true')
    parser.add_argument('--setup-geometry',action='store_true')
    parser.add_argument('--install-geometry',action='store_true')
    args=parser.parse_args(argv)
    target=ROOT/'.venv-beidprep-replica';python=target/'bin/python'
    if args.dry_run:
        print(f'Isolated environment: {target}\nInstall: {EXTRAS}\nBuild and load native kernels.')
        if args.install_geometry:print('Install isolated PythonOCC and patched Netgen runtimes.')
        if args.setup_geometry:print('Open CAD and meshing runtime setup.')
        if not args.install_only:print('Start BeidPrep Replica.')
        return 0
    if sys.platform=='win32':raise RuntimeError('Use BeidPrep_Replica_Install_And_Run.bat on Windows.')
    if not (3,11)<=sys.version_info[:2]<=(3,13):raise RuntimeError('Python 3.11–3.13 is required. Set BEIDPREP_PYTHON to the desired interpreter.')
    import fcntl
    with (ROOT/'.beidprep-replica-install.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        owner=target/'.beidprep-replica-owner.json';stamp=target/'.beidprep_replica_env.sha256'
        identity={'product':'beidprep-replica','root':str(ROOT)}
        if target.is_symlink():raise RuntimeError('The dedicated environment path is a symbolic link and was preserved.')
        if target.exists():
            if not owner.is_file() or json.loads(owner.read_text(encoding='utf-8-sig'))!=identity:
                raise RuntimeError(f'Existing environment is not owned by this checkout and was preserved: {target}')
            config=target/'pyvenv.cfg'
            if not config.is_file() or 'include-system-site-packages = false' not in config.read_text().lower() or not python.is_file():
                raise RuntimeError('Existing environment is incomplete or shared and was preserved. Use a new checkout or restore its interpreter.')
            verify='import sys,importlib.metadata as m; from pathlib import Path; assert sys.prefix!=sys.base_prefix; assert Path(sys.prefix).resolve()==Path(sys.argv[1]).resolve(); assert not any(m.distributions(name="caelab-prep"))'
            subprocess.run([python,'-I','-c',verify,target],check=True,cwd=ROOT)
        else:
            subprocess.run([sys.executable,'-I','-m','venv',target],check=True,cwd=ROOT)
            owner.write_text(json.dumps(identity,indent=2)+'\n',encoding='utf-8')
        signature=hashlib.sha256((ROOT/'pyproject.toml').read_bytes()).hexdigest()
        healthy='from beidprep_replica_bootstrap import assert_isolated_runtime,assert_application_origin; assert_isolated_runtime(); assert_application_origin(); import PySide6,vtk,gmsh,numpy,scipy,meshioplusplus,filelock,matplotlib,pptx,openpyxl,xlrd,h5py'
        current=(stamp.is_file() and stamp.read_text().strip()==signature and
                 subprocess.run([python,'-I','-c',healthy],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,cwd=ROOT).returncode==0)
        if args.force_reinstall or not current:
            stamp.unlink(missing_ok=True)
            subprocess.run([python,'-I','-m','pip','install',*(['--force-reinstall'] if args.force_reinstall else []),'-e',EXTRAS],check=True,cwd=ROOT)
            subprocess.run([python,'-I','-c',healthy],check=True,cwd=ROOT)
            stamp.write_text(signature+'\n',encoding='ascii')
        subprocess.run([python,'-I',ROOT/'scripts/reconstruction/build_native.py','--if-needed'],check=True,cwd=ROOT)
        subprocess.run([python,'-I','-c','from caelab_prep.reconstruction.native._loader import load_native; load_native()'],check=True,cwd=ROOT)
        if args.install_geometry:
            for kind in ('cad','netgen'):
                subprocess.run([python,'-I','-m','beidprep_replica_bootstrap','geometry-setup','--install',kind],check=True,cwd=ROOT)
    if args.setup_geometry:
        subprocess.run([python,'-I','-m','beidprep_replica_bootstrap','geometry-setup'],check=True,cwd=ROOT)
    print('CAD and Netgen: Tools → CAD and meshing runtime setup. Solver: Tools → OpenCourant solver installation.')
    if not args.install_only:
        return subprocess.call([python,'-I','-m','beidprep_replica_bootstrap','gui'],cwd=ROOT)
    return 0


if __name__=='__main__':
    try:raise SystemExit(main())
    except (OSError,RuntimeError,ValueError,subprocess.CalledProcessError) as exc:
        print(str(exc),file=sys.stderr);raise SystemExit(1)
