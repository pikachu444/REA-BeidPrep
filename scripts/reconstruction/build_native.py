"""Build the independent native kernel; no vendor binaries or runtime needed."""

from __future__ import annotations
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import os
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]


def build(output: Path | None = None, *, zig: str | None = None, target: str | None = None,
          if_needed=False, package=False) -> Path:
    source = ROOT / "native/reconstruction"
    output = output or source / "build"
    output.mkdir(parents=True, exist_ok=True)
    windows = 'windows' in target if target else sys.platform == 'win32'
    macos = 'macos' in target if target else sys.platform == 'darwin'
    name = 'caelab_reconstruction.dll' if windows else 'libcaelab_reconstruction.dylib' if macos else 'libcaelab_reconstruction.so'
    library = output / name
    inputs = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(source.iterdir()) if p.suffix in {'.cpp','.hpp'} or p.name=='CMakeLists.txt'}
    stamp = output / 'build-record.json'
    signature = dict(inputs=inputs, target=target or sys.platform,
                     builder=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    cached = json.loads(stamp.read_text()) if stamp.is_file() else {}
    if if_needed and all(cached.get(k)==v for k,v in signature.items()) and library.is_file() and cached.get('library_sha256')==hashlib.sha256(library.read_bytes()).hexdigest():
        if package:shutil.copy2(library,ROOT/'src/caelab_prep/reconstruction/native'/name)
        return library
    if zig is None:
        zig = shutil.which('zig')
        if zig is None:
            spec = importlib.util.find_spec('ziglang')
            if spec and spec.origin:
                binary=Path(spec.origin).parent / ('zig.exe' if os.name=='nt' else 'zig')
                if binary.is_file():zig=str(binary)
    compiler = os.environ.get("CXX") or shutil.which("g++") or shutil.which("clang++")
    if zig:
        flags=['-std=c++20','-O3','-Wall','-Wextra','-fno-fast-math','-ffp-contract=off', '-shared']
        if target:flags += ['-target',target]
        if not windows:flags += ['-fPIC']
        command=[zig,'c++',*flags,*map(str,sorted(source.glob('*.cpp'))),'-o',str(library)]
        subprocess.run(command,check=True)
        compiler_version=subprocess.check_output([zig,'version'],text=True).strip()
    elif sys.platform == "win32" and target is None:
        if not shutil.which("cmake"):
            raise RuntimeError(
                "Install CMake and a C++20 compiler to build the native kernel"
            )
        subprocess.run(
            [
                "cmake",
                "-S",
                str(source),
                "-B",
                str(output),
                "-DCMAKE_BUILD_TYPE=Release",
            ],
            check=True,
        )
        subprocess.run(
            ["cmake", "--build", str(output), "--config", "Release", "--parallel"],
            check=True,
        )
        built=output/'Release'/name
        if built.is_file():shutil.copy2(built,library)
        if not library.is_file():raise RuntimeError('CMake did not produce the requested native library.')
        command=['cmake','--build',str(output),'--config','Release']
        compiler_version='CMake build; see CMakeCache.txt'
    elif not compiler or target:
        raise RuntimeError("A C++20 compiler is required")
    else:
        command=[
            compiler,
            "-std=c++20",
            "-O3",
            "-Wall",
            "-Wextra",
            "-fPIC",
            "-dynamiclib" if sys.platform == "darwin" else "-shared",
            "-fno-fast-math",
            "-ffp-contract=off",
            *map(str, sorted(source.glob("*.cpp"))),
            "-o",
            str(library),
        ]
        subprocess.run(command,check=True)
        compiler_version=subprocess.check_output([compiler,'--version'],text=True).splitlines()[0]
    record=dict(signature,command=command,compiler_version=compiler_version,
                library_sha256=hashlib.sha256(library.read_bytes()).hexdigest(),runtime_executed=False)
    stamp.write_text(json.dumps(record,indent=2)+'\n')
    if package:shutil.copy2(library,ROOT/'src/caelab_prep/reconstruction/native'/name)
    return library


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--output", type=Path)
    p.add_argument('--zig',help='Zig executable for a native build or cross compilation')
    p.add_argument('--target',help='Zig target triple, e.g. x86_64-windows-gnu')
    p.add_argument('--if-needed',action='store_true')
    p.add_argument('--package',action='store_true',help='Also copy the built library into the Python package')
    args = p.parse_args()
    print(build(args.output,zig=args.zig,target=args.target,if_needed=args.if_needed,package=args.package))
