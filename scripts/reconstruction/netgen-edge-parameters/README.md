# Public OCCT bindings, failure diagnostics and optimizer state

The independent patch exposes two public OCCT routines on the public Netgen
`Edge` class. `UniformParameters(node_count)` calls `GCPnts_UniformAbscissa`;
`ArcLengthParameters(fractions)` calls `GCPnts_AbscissaPoint`. Both return
interior parameters normalized to the underlying CAD curve's parameter range.
The wrappers contain no recovered application implementation.

`source-lock.json` pins Netgen v6.2.2608, its eight publicly released mesh
patches, the ninth edge wrapper, the tenth diagnostic patch and the eleventh optimizer-state patch.
Netgen's LGPL-2.1 license is included; all independent patches use the same license.

Patch 0010 retains the failed face and OCCT wire status when display
triangulation cannot supply curvature sizing. It probes only the missing face,
because the shape-wide status combines all faces. It does not heal CAD, change
tolerances, disable curvature sizing, or omit the failed face. The application
maps the native one-based number through the selected geometry to the original
zero-based CAD face ID. Existing runtimes without patch 0010 still supply the
face ID, but no particular wire cause is inferred from the old generic error.

From a Linux shell with Python 3.12, git, a C++ compiler and zlib headers:

```sh
python3.12 scripts/reconstruction/netgen-edge-parameters/build.py --output /absolute/new/netgen-runtime
PYTHONPATH=src CAELAB_NETGEN_ROOT=/absolute/new/netgen-runtime .venv/bin/python -m pytest -q tests/reconstruction/test_structured_surface.py
```

The first command downloads pinned public dependencies and sources into a new
directory, verifies patch checksums, applies patches, and builds and installs
with two compiler jobs. It records the resulting binary hashes. A separate
application test environment needs the project's test dependencies.

The checked-in `build-record.json` is the earlier nine-patch build record; it
does not record the later diagnostic patch. OCCT 7.8.1 was
compared with an unchanged original PythonOCC 7.7.2 numerical oracle: all 27
line, circular arc and nonuniform Bezier seed cases matched within 2e-12 in
parameters and XYZ. Maximum parameter error was 1.6653345369377348e-16.
The application test also checks 13 interval cases, four TFI cases, six grid
quality fixtures, memory refusal before grid allocation, and real public
Netgen topology/mapped-surface cases. These are scoped numerical observations,
not a whole-application equivalence claim.

UniformAbscissa's numerical discretization is intentional. Precise integral
inversion differs on the nonuniform Bezier fixture by approximately 2e-4 in
parameter. `seed_parameters(..., backend="quadrature")` is an explicit
alternative and is never selected silently when this binding is absent.


Patch 0011 adds `Mesh.ExportVolumeOptimizerState`,
`Mesh.ImportVolumeOptimizerState`, `Mesh.VolumeOptimizerStateInfo` and
`VolumeOptimizerStateVersion`. It leaves the legacy Mesh archive layout alone.
It is an optimizer **call-boundary** format, not a C++ stack checkpoint and not
`.vol` or a size field reconstructed from a mesh. It preserves the actual
LocalH grading-box graphs in every layer slot, including null/alias slots,
global/minimum/domain size limits, locked points and the usual native mesh and
geometry archive. MPI, high-order/refinement state, non-Tet4 volumes and attached
user data are explicitly rejected in v1. The mesh must be exclusively owned by
a quiescent worker. A pending `ms`/3 call is replayed whole, never as 3 calls.

The application helper `native_volume_checkpoint.py` adds checksum verification,
exact loaded-binary/Python/CPU binding, a fixed recipe, and atomic publication.
Only Linux is currently validated; Windows compilation and exact resume remain
unverified. General CAD runtime usability does not depend on this extra feature.
The offline installer bundle includes all local patches from `source-lock.json`,
so adding a patch no longer requires updating a separate filename whitelist.

See [the checkpoint contract and small reproduction](../../../docs/native-volume-checkpoint.md).
