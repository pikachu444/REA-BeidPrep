# Native reconstruction kernels

This directory contains independently written C++20 surface and volume mesh
kernels. No vendor executable, recovered source, or license logic is included.

Build from the repository root:

```sh
python scripts/reconstruction/build_native.py
```

The Python interfaces are
`caelab_prep.reconstruction.native.quad` and
`caelab_prep.reconstruction.native.tetra`. Coordinates are finite `float64[N,3]`
arrays. Connectivity uses compact, zero-based indices. The shared library has
an opaque C result API and can also be built with this directory's CMake file.
`CAELAB_RECONSTRUCTION_LIBRARY` selects an explicitly built library.

The surface engine performs optional advancing-front quad construction with
edge recovery and interior splitting, quality-ordered graph pairing, tangent
smoothing, target-size and square preference, minimum-quality search, triangle /
quad recutting, and local smoothing. Boundary nodes and explicit fixed nodes
are retained. Preserved edges and positive per-node target sizes are supported.
The ordinary application options use pairing with advancing front disabled.
CAD projection after surface movement belongs to the CAD caller.

The tetra engine provides exact-sign orientation and in-sphere predicates,
Delaunay point insertion, closed-surface recovery, body masks, bounded interior
refinement and quality improvement. Recovery that cannot preserve all requested
faces returns an explicit failure. A verified star-shaped recovery is reported
separately. Remaining long interior edges are reported in diagnostics. These
bounds and failure cases are not a general PLC success guarantee.

**Mesh → Native surface / tetra meshing…** opens the actual candidate workflow.
Choose a shell part or selected elements, generate a candidate, inspect the 3D
mesh and element quality, and adopt it as a new part with one Undo entry. The
source remains unchanged until adoption. A stale candidate cannot be adopted.
`Export mesh INCLUDE` writes mesh and PART cards referencing the selected
material/property IDs; use the ordinary document export after adoption for the
complete model.

Tests compare numerical leaves, complete smoothing stages and complete raw
surface / Delaunay stages with recorded execution of the original machine code
on independent synthetic inputs. Raw-stage control and array packing were
reconstructed separately; this is not Windows GUI or complete application
parity. Some front and Delaunay tie choices intentionally produce different
connectivity, and those fixtures compare preserved region, boundary and quality
explicitly. Windows compilation and full application throughput remain separate
verification tasks.
