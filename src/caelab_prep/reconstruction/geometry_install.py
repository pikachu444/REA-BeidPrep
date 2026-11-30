"""Install public geometry workers into new, product-owned directories."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from urllib.request import Request, urlopen
from uuid import uuid4

from .geometry_runtime import configuration_path, inspect_runtime, save_runtime

MAMBA_RELEASE = '2.5.0-2'
# Official mamba-org/micromamba-releases release asset SHA-256 values.
MAMBA = {
    'linux': ('micromamba-linux-64', 'c04571cfb0750e5432d530a3068b8fcd232ebed3133358e056e59a90b9852b00'),
    'win32': ('micromamba-win-64.exe', 'baf6d56a31a63a75f0c77bdce27fefea57b1bdc8aa25b50a1be45696c0e737e7'),
}


def _check(cancel):
    if cancel is not None and cancel.is_set():
        raise InterruptedError('Geometry runtime installation cancelled')


def _space(parent, needed):
    available = shutil.disk_usage(parent).free
    if available < needed:
        raise OSError(f'Geometry installation needs at least {needed / 2**30:.1f} GiB free; {available / 2**30:.1f} GiB is available. Choose another installation folder.')


def run_command(command, *, log, cancel=None, progress=None, env=None, timeout=None):
    """Stream a bounded log tail while owning the whole installer process tree."""
    notify = progress or (lambda _: None)
    _check(cancel)
    group = process = None
    started = time.monotonic(); offset = 0; flags = 0x00000004 if os.name == 'nt' else 0
    try:
        with Path(log).open('wb') as output:
            process = subprocess.Popen(list(map(str, command)), stdout=output, stderr=subprocess.STDOUT,
                env=env, start_new_session=os.name != 'nt', creationflags=flags)
            if os.name == 'nt':
                from .runner._windows import _WindowsRunGroup, _resume_owned_windows_process
                group = _WindowsRunGroup(process); _resume_owned_windows_process(process)
            while True:
                _check(cancel)
                if timeout is not None and time.monotonic() - started > timeout:
                    raise TimeoutError('Geometry runtime check timed out')
                with Path(log).open('rb') as reader:
                    reader.seek(offset); block = reader.read(65536); offset = reader.tell()
                if block: notify(block.decode('utf-8', 'replace'))
                code = process.poll()
                if code is not None:
                    with Path(log).open('rb') as reader:
                        reader.seek(offset); tail = reader.read()
                    if tail: notify(tail.decode('utf-8', 'replace'))
                    if code:
                        with Path(log).open('rb') as reader:
                            reader.seek(max(0, Path(log).stat().st_size - 6000)); detail = reader.read().decode('utf-8', 'replace')
                        raise RuntimeError(f'Geometry setup command exited with {code}.\n{detail}')
                    break
                time.sleep(.1)
        if group: group.finish(grace=.2, timeout=3); group = None
    finally:
        if group:
            group.terminate()
        if process is not None:
            if os.name != 'nt':
                try: os.killpg(process.pid, signal.SIGTERM)
                except ProcessLookupError: pass
                if process.poll() is None:
                    try: process.wait(timeout=.5)
                    except subprocess.TimeoutExpired: pass
                # A compiler child can outlive its immediate parent.
                try: os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError: pass
            elif process.poll() is None: process.kill()
            process.wait(timeout=5)


def _micromamba(parent, *, cancel=None, progress=None):
    if platform.machine().lower() not in {'x86_64', 'amd64'} or sys.platform not in MAMBA:
        raise RuntimeError('Automatic geometry installation currently requires Windows or Linux x86-64. Existing compatible interpreters can still be selected.')
    name, digest = MAMBA[sys.platform]
    folder = parent / 'installer-tools'; folder.mkdir(exist_ok=True)
    destination = folder / name
    if destination.exists():
        if hashlib.sha256(destination.read_bytes()).hexdigest() != digest:
            raise RuntimeError(f'Existing installer binary has an unexpected checksum and was preserved: {destination}')
        return destination
    url = f'https://github.com/mamba-org/micromamba-releases/releases/download/{MAMBA_RELEASE}/{name}'
    notify = progress or (lambda _: None); notify('Downloading the pinned public Micromamba package manager…\n')
    fd, temporary = tempfile.mkstemp(prefix='.micromamba-', dir=folder)
    try:
        check = hashlib.sha256()
        with os.fdopen(fd, 'wb') as output, urlopen(Request(url, headers={'User-Agent': 'BeidPrep-Replica-runtime-setup'}), timeout=30) as response:
            if not response.geturl().startswith('https://'):
                raise RuntimeError('Runtime download redirected to a non-HTTPS address')
            while True:
                _check(cancel); block = response.read(1024 * 1024)
                if not block: break
                _space(parent, len(block) + 16 * 2**20); output.write(block); check.update(block)
        if check.hexdigest() != digest:
            raise RuntimeError('Micromamba download checksum does not match its pinned official release')
        Path(temporary).chmod(0o755)
        if destination.exists(): raise FileExistsError('Another runtime installer created the package manager file')
        os.replace(temporary, destination)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return destination


def build_assets():
    if getattr(sys, 'frozen', False):
        folder = Path(sys._MEIPASS) / 'geometry-build'
    else:
        folder = Path(__file__).resolve().parents[3] / 'scripts/reconstruction/netgen-edge-parameters'
    if not (folder / 'build.py').is_file():
        raise RuntimeError('This installation is missing the pinned public Netgen build scripts')
    return folder


def install_geometry(kind, destination=None, *, cancel=None, progress=None):
    if kind not in {'cad', 'netgen'}: raise ValueError('Choose CAD or Netgen')
    notify = progress or (lambda _: None)
    parent = Path(destination or configuration_path().parent).expanduser().absolute()
    parent.mkdir(parents=True, exist_ok=True)
    # Check before downloading; source builds also retain their exact inputs.
    _space(parent, (3 if kind == 'cad' else 8) * 2**30)
    if kind == 'netgen':
        assets = build_assets()
        if not shutil.which('git'): raise RuntimeError('Install Git before building the patched Netgen runtime.')
        if os.name != 'nt' and not (os.environ.get('CXX') or shutil.which('c++') or shutil.which('g++') or shutil.which('clang++')):
            raise RuntimeError('Install a C++ compiler and zlib development headers before building Netgen.')
        if os.name == 'nt':
            vswhere = Path(os.environ.get('ProgramFiles(x86)', 'C:/Program Files (x86)')) / 'Microsoft Visual Studio/Installer/vswhere.exe'
            if not vswhere.is_file():
                raise RuntimeError('Install Visual Studio 2022 Build Tools with Desktop development with C++ before building patched Netgen.')
    mamba = _micromamba(parent, cancel=cancel, progress=notify)
    label = 'pythonocc-7.7.2' if kind == 'cad' else 'netgen-6.2.2608-patched'
    folder = parent / (label + '-' + uuid4().hex[:8]); folder.mkdir()
    (folder / 'installation.json').write_text(json.dumps({'product': 'beidprep-replica', 'kind': kind, 'state': 'installing'}, indent=2), encoding='utf-8')
    prefix = folder / ('python' if kind == 'cad' else 'build-python')
    packages = ['python=3.10', 'pythonocc-core=7.7.2', 'numpy=1.26.4', 'scipy=1.11.4'] if kind == 'cad' else ['python=3.12', 'pip']
    env = dict(os.environ)
    for key in ('PYTHONPATH', 'PYTHONHOME', 'PYTHONUSERBASE'): env.pop(key, None)
    env['PYTHONNOUSERSITE'] = '1'
    notify(f'Installing {kind} into {folder}\n')
    command = [mamba, '--no-rc', '--root-prefix', parent / 'package-cache', 'create', '--yes', '--prefix', prefix,
               '--override-channels', '--channel', 'conda-forge', '--strict-channel-priority', *packages]
    try:
        run_command(command, log=folder / 'packages.log', cancel=cancel, progress=notify, env=env)
        python = prefix / ('python.exe' if os.name == 'nt' else 'bin/python')
        netgen_prefix = ''
        if kind == 'netgen':
            runtime = folder / 'runtime'
            run_command([python, assets / 'build.py', '--output', runtime], log=folder / 'build.log', cancel=cancel, progress=notify, env=env)
            python = runtime / '.venv' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
            netgen_prefix = str(runtime / 'patched-install')
        _check(cancel); notify('Checking the installed native geometry kernel…\n')
        result = inspect_runtime(kind, str(python), netgen_prefix)
        if not result['usable']: raise RuntimeError(result['detail'])
        _check(cancel)
        entry = save_runtime(kind, str(python), netgen_prefix)
        receipt = {'product': 'beidprep-replica', 'kind': kind, 'state': 'installed', 'requested_packages': packages,
                   'runtime': entry, 'check': result, 'source': 'conda-forge and pinned public source build' if kind == 'netgen' else 'conda-forge'}
        (folder / 'installation.json').write_text(json.dumps(receipt, indent=2) + '\n', encoding='utf-8')
        return {**result, **entry, 'installation': str(folder)}
    except BaseException as exc:
        (folder / 'installation.json').write_text(json.dumps({'product': 'beidprep-replica', 'kind': kind,
            'state': 'incomplete', 'error': str(exc)}, indent=2) + '\n', encoding='utf-8')
        raise


def main(argv=None):
    import argparse
    parser=argparse.ArgumentParser(description='Install or select isolated public CAD and meshing runtimes')
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--install',choices=('cad','netgen'))
    mode.add_argument('--select',choices=('cad','netgen'))
    mode.add_argument('--status',action='store_true')
    parser.add_argument('--destination');parser.add_argument('--python');parser.add_argument('--prefix',default='')
    args=parser.parse_args(argv)
    try:
        if args.install:
            result=install_geometry(args.install,args.destination,progress=lambda text:print(text,end='',flush=True))
            print(json.dumps(result,indent=2));return 0
        if args.select:
            if not args.python:parser.error('--select requires --python')
            result=inspect_runtime(args.select,args.python,args.prefix)
            if not result['usable']:raise RuntimeError(result['detail'])
            result.update(save_runtime(args.select,args.python,args.prefix));print(json.dumps(result,indent=2));return 0
        if args.status:
            from .geometry_runtime import load_configuration
            print(json.dumps({'configuration':str(configuration_path()),'runtimes':load_configuration()},indent=2));return 0
        from PySide6.QtWidgets import QApplication
        from ..product_identity import configure_application
        from ..ui.reconstruction_geometry_runtime import GeometryRuntimeDialog
        app=QApplication.instance() or QApplication([]);configure_application(app)
        dialog=GeometryRuntimeDialog();dialog.show();return app.exec()
    except (OSError,RuntimeError,ValueError,subprocess.SubprocessError) as exc:
        print(str(exc),file=sys.stderr);return 1


if __name__=='__main__':
    raise SystemExit(main())
