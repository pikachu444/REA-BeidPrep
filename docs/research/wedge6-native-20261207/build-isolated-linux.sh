#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Build a separately patched checkout. Never run this in the installed solver.
set -euo pipefail
solver_checkout=$(realpath "${1:?Pass the patched OpenCourant checkout}")
toolchain_root=$(realpath "${2:?Pass the isolated conda toolchain prefix}")
build_output=$(realpath -m "${3:?Pass a new directory for build logs and wrappers}")
host_library_dir=${HOST_LIBRARY_DIR:-/usr/lib/x86_64-linux-gnu}
test -f "$solver_checkout/common_source/elements/pyramid8_integrals_mod.F90"
test -x "$toolchain_root/bin/x86_64-conda-linux-gnu-gfortran"
test -x "$toolchain_root/bin/cmake"
test -f "$solver_checkout/extlib/hm_reader/linux64/libhm_reader_linux64.so"
mkdir -p "$build_output/wrappers"
ln -sf "$toolchain_root/bin/x86_64-conda-linux-gnu-gcc" "$build_output/wrappers/gcc"
ln -sf "$toolchain_root/bin/x86_64-conda-linux-gnu-g++" "$build_output/wrappers/g++"
# The conda sysroot omits libuuid/libcrypt needed transitively by upstream APR.
# Link against the host ABI-compatible libraries, without modifying extlib.
python3 - "$toolchain_root" "$build_output/wrappers/gfortran" "$host_library_dir" <<'PY'
from pathlib import Path
import shlex
import sys
compiler=shlex.quote(str(Path(sys.argv[1])/"bin/x86_64-conda-linux-gnu-gfortran"))
extra=shlex.quote("-Wl,-rpath-link,"+sys.argv[3])
p=Path(sys.argv[2])
p.write_text('#!/bin/bash\nfor arg in "$@"; do\n'
             '  if [ "$arg" = "-c" ] || [ "$arg" = "-E" ]; then\n'
             f'    exec {compiler} "$@"\n  fi\ndone\n'
             f'exec {compiler} "$@" {extra}\n')
p.chmod(0o755)
PY
export PATH="$toolchain_root/bin:$build_output/wrappers:$PATH"
export OMP_NUM_THREADS=1
for component in starter engine; do
  (cd "$solver_checkout/$component"
   bash build_script.sh -arch=linux64_gf -debug=1 -nt=1 -no-python) \
    > "$build_output/$component-build.log" 2>&1
done
sha256sum "$solver_checkout/exec/starter_linux64_gf_db" \
          "$solver_checkout/exec/engine_linux64_gf_db" > "$build_output/binaries.sha256"
printf 'cb760c206e346eff12161a2268b134ef9d48a4ef + preserved patches 1..5 + wedge extension\n' > "$build_output/source-head.txt"
printf 'Separate extracted upstream source; exact extension is preserved as diff.\n' > "$build_output/source-status.txt"
printf 'Built separate Starter and Engine; hashes and logs: %s\n' "$build_output"
