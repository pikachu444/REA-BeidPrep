#!/usr/bin/env bash
set -euo pipefail

# Linux, Python 3.12, git, C/C++ compiler and zlib headers are required.
# All dependencies and source builds stay inside a new output directory.
script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
run_dir="${1:-$script_dir/_work}"
mkdir "$run_dir"
run_dir="$(cd "$run_dir" && pwd)"
python_bin="${PYTHON_BIN:-python3.12}"
"$python_bin" -m venv "$run_dir/.venv"
python_exe="$run_dir/.venv/bin/python"
"$python_exe" -m pip install -r "$script_dir/requirements.txt"
export PATH="$run_dir/.venv/bin:$PATH"
# This environment variable limits the nested Netgen superbuild as well.
export CMAKE_BUILD_PARALLEL_LEVEL=2
unset PYTHONPATH
"$python_exe" "$script_dir/fetch_sources.py" --output "$run_dir/sources"
"$python_exe" "$script_dir/run_baseline.py" --output "$run_dir/baseline-step" --input-dir "$script_dir/inputs"

cmake -G Ninja -S "$run_dir/sources/netgen-src" -B "$run_dir/build" \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$run_dir/patched-install" \
  -DUSE_SUPERBUILD=ON -DUSE_GUI=OFF -DUSE_PYTHON=ON -DUSE_OCC=ON \
  -DUSE_NATIVE_ARCH=OFF -DBUILD_STUB_FILES=OFF -DUSE_MPI=OFF \
  -DPython3_EXECUTABLE="$python_exe" -DPython3_ROOT_DIR="$run_dir/.venv"
cmake --build "$run_dir/build" --parallel 2
cmake --install "$run_dir/build"

python_version="$("$python_exe" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
python_lib="$("$python_exe" -c 'import sys; print(sys.base_prefix + "/lib")')"
export PYTHONPATH="$run_dir/patched-install/lib/python$python_version/site-packages"
export LD_LIBRARY_PATH="$run_dir/patched-install/lib:$run_dir/.venv/lib:$python_lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
for face_threads in 1 2; do
  "$python_exe" "$script_dir/run_baseline.py" --output "$run_dir/patched-step-$face_threads" --input-dir "$script_dir/inputs" \
    --label 'upstream source + public patches 0001-0008, OCC 7.8.1' --face-threads "$face_threads" --face-timeout 10
done
"$python_exe" "$script_dir/compare_results.py" \
  --baseline "$run_dir/baseline-step" --patched-one "$run_dir/patched-step-1" \
  --patched-two "$run_dir/patched-step-2" --output "$run_dir/comparison.json"
