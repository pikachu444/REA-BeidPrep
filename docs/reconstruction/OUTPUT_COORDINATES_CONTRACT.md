# Output coordinate numerical checkpoint

`reconstruction/results/coordinate_frames.py` implements explicit R/C/S coordinate transformations and public pyNastran geometry snapshots. `OP2Source` preserves the snapshot as `frame.metadata['nastran_output_coordinates']`; native result values remain unchanged. A separate UI endpoint and random-response workflow are still in progress at this checkpoint.

The snapshot stores every GRID identity in exact model order, its CD, resolved coordinate origin and local Cartesian axes in the basic frame, and named unresolved-coordinate errors. It supports publicly resolved CORD1R/C/S and CORD2R/C/S geometry, including RID chains. Missing definitions never imply the basic frame.

Matrices use row axes. A row vector transforms as `v_basic = v_local @ B`. A symmetric tensor transforms as `T_basic = B.T @ T_local @ B`; engineering shear is an explicit option. Cylindrical and spherical displacement axes are evaluated at the native point, including spherical polar angle measured from +Z and azimuth around +Z. Angular coordinate values do not multiply physical vector components. Polar-axis ambiguity is rejected instead of assigning an arbitrary azimuth.

`transform_vectors` preserves N×3/N×6 shape, complex phase, row order and source arrays. `transform_tensors` preserves N×6 symmetric-tensor order `(xx, yy, zz, xy, yz, zx)`. A missing component keeps the row present but makes that transformed triplet/tensor unknown; it is not replaced by zero. `transform_field` requires declared basis, component order and physical real/imaginary representation. RMS, PSD, component magnitudes and component phases cannot be rotated as vectors: cross-spectral information is necessary for statistical transformations.

`nodal_field_to_basic(frame, field_name)` checks the complete native ID sequence, adds a separate `· basic` field and preserves original fields, IDs, mesh, units and coverage. Unknown stress bases are not promoted to global. Element-tensor field mapping and its evaluation-point metadata are a separate remaining integration task.

Validation: **36 standalone tests passed**, including 12 original own-input R/C/S vector observations, nested RID definitions, independent derivatives of public pyNastran position conversion, complex translations/rotations, tensor eigenvalues/trace/inverse, exact node/EID preservation, missing components, unknown bases, singular axes, memory refusal and finite position scales from `1e-250` to `1e250`. No original source, bytecode or keys are included in the numerical fixture.

```sh
PYTHONPATH=src .venv/bin/python -m pytest \
  tests/reconstruction/results/test_coordinate_frames.py -q
```

Primary public references:

- [Altair CORD2C](https://www.help.altair.com/2021/hwsolvers/os/topics/solvers/os/cord2c_bulk_r.htm): point-dependent physical displacement axes and polar-axis ambiguity.
- [Altair CORD2S](https://help.altair.com/hwsolvers/os/topics/solvers/os/cord2s_bulk_r.htm): spherical physical displacement components and reference-coordinate definitions.
- [pyNastran coordinate implementation](https://github.com/SteveDoyle2/pyNastran/blob/bcc47891a4eb2b426b1db1808cc970762d91ee33/pyNastran/bdf/cards/coordinate_systems.py): public geometry dependency resolution and independent point-conversion comparisons.

This checkpoint is numerical/reader evidence, not complete Windows application, rendering, performance or every OP2 coordinate convention equivalence.

Independent numerical review adds 14 boundary regressions. Nonzero azimuth
survives mixed 1e-200 radial / 1e200 axial coordinates; engineering shear
conversion reports overflow after its final factor of two. Completely missing
rows, including explicit coverage-false rows, remain NaN without evaluating an
unneeded polar basis. Covered singular rows still fail explicitly. There are
50 standalone coordinate tests, plus the 21 existing public/independent OP2
integration tests; these checks do not establish a completed coordinate UI or
an element evaluation-point mapping.
