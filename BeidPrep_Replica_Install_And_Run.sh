#!/usr/bin/env bash
set -euo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec "${BEIDPREP_PYTHON:-python3}" -I "$root/scripts/install_and_run_prep.py" "$@"
