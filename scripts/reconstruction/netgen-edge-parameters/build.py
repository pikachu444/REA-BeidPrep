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


def build(output):
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    subprocess.run([sys.executable, "-m", "venv", str(output / ".venv")], check=True)
    python = output / ".venv/bin/python"
    subprocess.run([str(python), "-m", "pip", "install", "-r", str(HERE / "requirements.txt")], check=True)
    subprocess.run([str(python), str(HERE / "fetch_sources.py"), "--output", str(output / "sources")], check=True)
    lock = json.loads((HERE / "source-lock.json").read_text())
    patch = HERE / lock["independent_wrapper"]["path"]
    if hashlib.sha256(patch.read_bytes()).hexdigest() != lock["independent_wrapper"]["sha256"]:
        raise RuntimeError("Independent wrapper patch checksum mismatch")
    source = output / "sources/netgen-src"
    subprocess.run(["git", "-C", str(source), "apply", "--check", str(patch)], check=True)
    subprocess.run(["git", "-C", str(source), "apply", str(patch)], check=True)
    env = dict(os.environ, CMAKE_BUILD_PARALLEL_LEVEL="2")
    env.pop("PYTHONPATH", None)
    env["PATH"] = str(output / ".venv/bin") + os.pathsep + env.get("PATH", "")
    cmake = output / ".venv/bin/cmake"
    flags = json.loads((HERE / "build-record.json").read_text())["cmake_flags"]
    command = [str(cmake), "-G", "Ninja", "-S", str(source), "-B", str(output / "build"),
               f"-DCMAKE_INSTALL_PREFIX={output / 'patched-install'}",
               f"-DPython3_EXECUTABLE={python}", f"-DPython3_ROOT_DIR={output / '.venv'}"]
    command += [f"-D{key}={value}" for key, value in flags.items()]
    subprocess.run(command, check=True, env=env)
    subprocess.run([str(cmake), "--build", str(output / "build"), "--parallel", "2"], check=True, env=env)
    subprocess.run([str(cmake), "--install", str(output / "build")], check=True, env=env)
    record = {"source_lock": lock, "configure_command": command,
              "build_success": True, "install_success": True,
              "binary_sha256": {str(path.relative_to(output)): hashlib.sha256(path.read_bytes()).hexdigest()
                                for path in (output / "patched-install/lib").glob("libng*.so")}}
    (output / "edge-wrapper-build-record.json").write_text(json.dumps(record, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=Path, help="A new Linux build directory")
    build(parser.parse_args().output)
