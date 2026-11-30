# Public OCCT edge parameter bindings

The independent patch exposes two public OCCT routines on the public Netgen
`Edge` class. `UniformParameters(node_count)` calls `GCPnts_UniformAbscissa`;
`ArcLengthParameters(fractions)` calls `GCPnts_AbscissaPoint`. Both return
interior parameters normalized to the underlying CAD curve's parameter range.
The wrappers contain no recovered application implementation.

`source-lock.json` pins Netgen v6.2.2608, its eight publicly released mesh
patches, and this ninth patch by commit and SHA-256. Netgen's LGPL-2.1 license
is included. The new wrapper is supplied under the same license.

From a Linux shell with Python 3.12, git, a C++ compiler and zlib headers:

```sh
python3.12 scripts/reconstruction/netgen-edge-parameters/build.py --output /absolute/new/netgen-runtime
PYTHONPATH=src CAELAB_NETGEN_ROOT=/absolute/new/netgen-runtime .venv/bin/python -m pytest -q tests/reconstruction/test_structured_surface.py
```

The first command downloads pinned public dependencies and sources into a new
directory, verifies patch checksums, applies patches, and builds and installs
with two compiler jobs. It records the resulting binary hashes. A separate
application test environment needs the project's test dependencies.

The checked-in `build-record.json` records the executed build. OCCT 7.8.1 was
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
