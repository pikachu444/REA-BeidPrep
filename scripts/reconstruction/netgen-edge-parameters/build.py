"""Build the pinned public Netgen sources plus public and independent patches."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent


def apply_independent_patches(source, lock):
    """Verify every local patch before modifying the pinned checkout."""
    entries = [lock["independent_wrapper"], *lock.get("independent_runtime_patches", [])]
    patches = []
    for entry in entries:
        patch = HERE / entry["path"]
        if hashlib.sha256(patch.read_bytes()).hexdigest() != entry["sha256"]:
            raise RuntimeError(f"Independent patch checksum mismatch: {patch.name}")
        patches.append(patch)
    for patch in patches:
        subprocess.run(["git", "-C", str(source), "apply", "--check", str(patch)], check=True)
        subprocess.run(["git", "-C", str(source), "apply", str(patch)], check=True)


def dependency_paths(python):
    query = '''
import importlib.metadata as metadata, json, sys, sysconfig
from pathlib import Path
occ = next(Path(f.locate()).resolve().parent for f in metadata.files('netgen-occt-devel') if f.name == 'OpenCASCADEConfig.cmake')
print(json.dumps({'occ': occ.as_posix(), 'include': Path(sysconfig.get_path('include')).as_posix(),
    'library': (Path(sys.base_prefix) / 'libs' / f'python{sys.version_info.major}{sys.version_info.minor}.lib').as_posix()}))
'''
    values = json.loads(subprocess.check_output([str(python), '-c', query], text=True))
    if not (Path(values['occ']) / 'OpenCASCADEConfig.cmake').is_file():
        raise RuntimeError('The pinned OCCT development package has no CMake configuration')
    if os.name == 'nt' and (not (Path(values['include']) / 'Python.h').is_file() or not Path(values['library']).is_file()):
        raise RuntimeError('The selected build Python is missing its C++ development headers or library')
    return values


def build(output):
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    subprocess.run([sys.executable, "-m", "venv", str(output / ".venv")], check=True)
    scripts = output / ('.venv/Scripts' if os.name == 'nt' else '.venv/bin')
    python = scripts / ('python.exe' if os.name == 'nt' else 'python')
    subprocess.run([str(python), "-m", "pip", "install", "-r", str(HERE / "requirements.txt")], check=True)
    dependencies = dependency_paths(python)
    subprocess.run([str(python), str(HERE / "fetch_sources.py"), "--output", str(output / "sources")], check=True)
    lock = json.loads((HERE / "source-lock.json").read_text())
    source = output / "sources/netgen-src"
    apply_independent_patches(source, lock)
    env = dict(os.environ, CMAKE_BUILD_PARALLEL_LEVEL="2")
    env.pop("PYTHONPATH", None)
    env["PATH"] = str(scripts) + os.pathsep + env.get("PATH", "")
    cmake = scripts / ('cmake.exe' if os.name == 'nt' else 'cmake')
    flags = dict(CMAKE_BUILD_TYPE='Release', USE_SUPERBUILD='ON', USE_GUI='OFF',
                 USE_PYTHON='ON', USE_OCC='ON', USE_NATIVE_ARCH='OFF',
                 BUILD_STUB_FILES='OFF', USE_MPI='OFF',
                 NETGEN_VERSION_GIT=f"{lock['upstream']['tag']}-0-g{lock['upstream']['commit'][:7]}-dirty")
    generator = ['-G', 'Visual Studio 17 2022', '-A', 'x64'] if os.name == 'nt' else ['-G', 'Ninja']
    # SuperBuild writes these values into another CMake script. Native Windows
    # backslashes there become escape sequences (for example D:\\a -> \\a).
    command = [str(cmake), *generator, "-S", source.as_posix(), "-B", (output / "build").as_posix(),
               f"-DCMAKE_INSTALL_PREFIX:PATH={(output / 'patched-install').as_posix()}",
               f"-DPython3_EXECUTABLE:FILEPATH={python.as_posix()}", f"-DPython3_ROOT_DIR:PATH={(output / '.venv').as_posix()}",
               f"-DOpenCascade_DIR:PATH={dependencies['occ']}"]
    if os.name == 'nt':
        command += [f"-DPython3_INCLUDE_DIR:PATH={dependencies['include']}",
                    f"-DPython3_LIBRARY:FILEPATH={dependencies['library']}"]
    command += [f"-D{key}={value}" for key, value in flags.items()]
    subprocess.run(command, check=True, env=env)
    subprocess.run([str(cmake), "--build", str(output / "build"), '--config', 'Release', "--parallel", "2"], check=True, env=env)
    subprocess.run([str(cmake), "--install", str(output / "build"), '--config', 'Release'], check=True, env=env)
    record = {"source_lock": lock, "configure_command": command,
              "build_success": True, "install_success": True,
              "binary_sha256": {str(path.relative_to(output)): hashlib.sha256(path.read_bytes()).hexdigest()
                                for path in (output / "patched-install").rglob('*')
                                if path.is_file() and path.suffix in {'.so', '.dll', '.pyd'}}}
    (output / "edge-wrapper-build-record.json").write_text(json.dumps(record, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=Path, help="A new runtime build directory")
    build(parser.parse_args().output)
