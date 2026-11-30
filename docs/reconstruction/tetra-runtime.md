# Tetra fill: native kernel and Standard fallback

`Mesh → Native surface / tetra meshing… → Fill closed surface with tetrahedra`
generates a candidate without modifying the document. Inspect its quality and
diagnostic, then adopt it as a new part. Adoption, Undo/Redo and native RAD
export use the document commands. Discard leaves the source unchanged.

Fast fill is attempted for a triangular source with automatic interior size.
A positive target size, a quad source, or clearing **Try Fast fill** selects
Standard directly. A Fast quality/recovery refusal, abnormal worker exit or
caller-selected worker timeout triggers Standard. Invalid input is rejected.
The independent Fast native library runs in a child process by default.

Standard is the actual public Netgen mesher in a separate Python process.
Its inputs are oriented closed surface triangles, original coordinates,
inside/outside region descriptors, interior size and grading. Every input
triangle, original point coordinate, exterior boundary and interface region
assignment is checked after generation. Per-body volume and manifold incidence
are also checked. No partial failed result is adopted.

**The Fast quality gate applies only to Fast fill.** Standard retains its
resulting quality, including values below 0.2, and the candidate displays the
Fast refusal and Standard completion. This matches the separate fallback
contract; it is not an assertion that Standard passed the Fast gate.

The default growth is 1.3 (`grading = clamp(growth - 1, .05, 1)`). Standard
interior improvement uses 10 passes, or 3 with **Fewer Standard improvement
passes**; disabling improvement uses 0. Original boundary nodes stay fixed.
The API also accepts extra improvement passes, threads and optional time/point
limits. There is no default 200,000-point or 60-second restriction. The Fast
index representation reserves four uint32 vertices for its enclosing tetrahedron;
adjacency indices must fit signed int. These representation limits fail explicitly.

## Runtime configuration

Install Netgen in the app interpreter, or configure an external compatible
Python and install prefix:

```sh
export CAELAB_NETGEN_PYTHON=/path/to/netgen-environment/bin/python
export CAELAB_NETGEN_PREFIX=/path/to/netgen-install
```

For the documented public-source build layout, `CAELAB_NETGEN_ROOT` selects
`ROOT/.venv/bin/python` and `ROOT/patched-install`; the individual variables
override those paths. Production code does not search research folders.
The prefix must contain the Python package and shared libraries. No vendor
executable, recovered source or protected module is needed by this adapter.

The tested public build is Netgen 6.2.2608, upstream commit
`96e5682f6ea43ba77ba3bb2ae4bb4bd1791f506e`, with public BeiderSim patches
0001–0008 at commit `eedfacf1d8981c9c757e88e3d114807c34d997bc`.
Its LGPL distribution/source obligations remain separate from this adapter.

## Evidence and remaining differences

[tetra-comparison.json](tetra-comparison.json) records the same geometric
inputs and original numerical-stage observations alongside the independent
Fast and actual public Standard results. The tests cover right/regular
tetrahedra, cube, elongated box, translated cube, concave L prism, cavity,
disconnected regions, shared interfaces, sparse body bits and a sliver.
Original leaf and whole Delaunay numerical observations are separate test fixtures.

The L prism now succeeds in independent Fast fill with 20 tetrahedra and
minimum quality about 0.23355. The original numerical stages produced 18 and
about 0.30619. The cavity still requires Standard because independent Fast
facet recovery refuses it. Standard produces 36 tetrahedra for that fixture;
the original Fast stages with their quality gate disabled produced 75.
These are documented differences, not full recovery/topology equivalence.

The numerical-stage reference driver is not the original Python `recover`
wrapper or the original Windows application. Full Windows interaction,
all production PLC shapes and throughput equivalence remain unverified.
Independent Delaunay and batched quality timings are local measurements only.

Run the actual optional backend and GUI tests with a configured Netgen runtime:

```sh
QT_QPA_PLATFORM=offscreen PYTHONPATH=src python -m pytest -q tests/reconstruction/native
```

Backend tests explicitly skip when Netgen is absent. A skipped optional
runtime test is not backend validation.
