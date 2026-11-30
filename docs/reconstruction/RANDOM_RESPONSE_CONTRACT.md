# Random response and output-coordinate workflows

This is an independent implementation of observed numerical contracts and
published Nastran formats. The product contains no recovered program bodies.

## Implemented endpoints

The native Results window has a **좌표계 · PSD/RMS** tab. It can add a basic/global
copy of a physical output-coordinate vector or an explicitly mapped symmetric
tensor; rotate a declared complex pair together and then recompute its basic
component magnitudes/phases; integrate a native OP2 PSD table over its full recorded band; calculate
component and von Mises RMS from complex harmonic responses and paired BDF
RANDPS/TABRND input; show each native row's cumulative RMS; and export that curve
with IDs, component, frequency and units. Original fields, tables and geometry
remain available. Async cancellation/generation handling is shared with the
Results window. Loading a different source object clears the prior curve even
when the OP2 bytes are identical and only its geometry or unit declarations
changed.

`integrate_psd` preserves frequency order and every trailing row/component.
Frequencies must be finite, nonnegative, strictly increasing and contain at
least two samples. Linear trapezoids are the observed original behavior;
exact power-law integration between positive samples is a separately selected
log–log mode. Cumulative storage is optional, with actual memory preflight.
Negative auto PSD, infinity, incompatible units, overflow, or missing samples
fail explicitly. Explicit partial mode retains incomplete rows as NaN and
reports sample counts; it does not fill them with zero or discard their IDs.

`response_psd` uses H S H* with S Hermitian positive semidefinite. Cross-load
phase is retained. Float32/complex64 input is promoted before products, without
altering the native source arrays. `native_frf_rms` requires each referenced
RANDPS excitation to exist, with matching frequency and full native row
identities. It never silently omits unavailable loads. TABRND1 declared axes
and extrapolation are the default. `original-loglog` explicitly selects the
original observed log/log interpolation with constant ends. MSC logarithmic
jumps use a geometric mean; arithmetic and original last-value jumps are
separate options. TABRNDG implements the published von Karman and Dryden forms.

Von Mises RMS uses the plane-stress or full six-component quadratic form and
complex component correlations. Component auto PSD alone is insufficient and
is not relabeled as a physical stress tensor. Every integration/corner row is
retained in the native table and separate spatial fields. An additional
per-element maximum chooses the final-RMS governing row for each component;
its cumulative curve belongs to that fixed row. It is not an envelope whose
row changes at each frequency. Translational RSS RMS uses the first three
physical translational channels, excluding rotational channels.

## OP2 semantics

PSD, RMS/CRM, zero-crossing rate (NO), and autocorrelation (ATO) have distinct
`value_form` metadata and units. A native RMS/NO summary record whose internal
step value is zero is labeled `random summary`, not a zero-Hz harmonic case.
The raw value remains in `native_step_value`. PSD density units include the
native inverse-time frequency scale; unknown units remain unknown. Native
SPOINT rows remain in tables with unknown physical row units. Statistical
fields cannot be used as displacement warps, tensor-derived stress, or rotated
physical vectors. GRID CD metadata is detached from the public geometry reader.

The reader skips unrelated load cross-reference during geometry resolution,
for both embedded OP2 geometry and paired BDF, while keeping geometry,
coordinates, material and property references. This permits inspecting public
files with incomplete RANDPS case-control definitions; the random-response
calculation itself still rejects missing excitation cases.

## Evidence

- Eight own-input observations of the original numerical functions cover the
  plane/solid quadratic forms, nonuniform cumulative quadrature, input PSD
  interpolation, solid/shell stress RMS and acceleration RMS. Two end-to-end
  native adapter regressions reproduce original per-element maxima and their
  governing cumulative curves. These are numeric inputs/outputs, not source.
- Pinned public `random_test_bar_plus_tri` and `rms_tri_oesrmx1` OP2/BDF files
  exercise 203 frames and **2,098 native table instances**. Every returned
  native value, column position and identity is compared with the reader's
  original native arrays, including the four-column complex strain-energy
  contract. Missing result GRID rows remain NaN in the full display mesh.
- Linear PSD integration reproduces all five solver RMS tables in the first
  public fixture within relative 2e-6, without an absolute-error allowance.
- Public `freq_random_elements` contains a RANDPS reference to absent case 2;
  this is explicitly rejected. A separately authored one-case excitation uses
  its unchanged complex OP2 responses to verify all solid/shell stress and
  displacement native rows against direct complex quadrature.
- Native Qt tests exercise PSD integration, cumulative plot/CSV, complex FRF
  plus RANDPS, missing-case refusal, coordinate conversion, source restoration,
  stale async cancellation, and source-specific curve invalidation.

The independent coordinate tests also cover CORD1 and CORD2, RID chains,
rectangular/cylindrical/spherical bases, complex six-vectors, tensor/engineering
shear, extreme coordinate scales, partial coverage, and explicit singularity.

## Explicit remaining boundaries

Element tensor metadata preserves native `element_cid`, EIDs and native point
IDs. Rectangular CIDs do not depend on a point; cylindrical/spherical GRID rows
use their recorded GRID position. A curved-coordinate centroid or integration
point without a proven physical location is rejected, and negative element
coordinate systems are not guessed. Shell/material/ply output conventions and
all negative-CID element frames still require separate validated mappings.
These unresolved mappings are not presented as global stress.

At this checkpoint, the focused coordinate/RMS/public-OP2 suites contain 120
passing tests. The full results directory then passed 693 tests with no skips, including
the configured OpenCourant physical Qt solver runs. That broad run preceded
the last complex-pair transformation addition; the focused 120-test rerun
covers that final addition.

Windows original-GUI execution, complete-original feature equivalence and
production-scale throughput are not established by these tests. The standalone
coordinate and RMS endpoints do not close those broader gaps.

## Primary sources

- MSC Nastran 2022.2 DMAP Programmer's Guide, RANDOM equations 4-78 through 4-86:
  https://documentation-be.hexagon.com/bundle/MSC_Nastran_2022.2_DMAP_Programmer_Guide/raw/resource/enus/MSC_Nastran_2022.2_DMAP_Programmer_Guide.pdf
- MSC Nastran 2022.1 Quick Reference Guide, TABRND1 and TABRNDG:
  https://help-be.hexagonmi.com/bundle/MSC_Nastran_2022.1_Quick_Reference_Guide/raw/resource/enus/MSC_Nastran_2022.1_Quick_Reference_Guide.pdf
- Altair Random Response Analysis and RANDPS:
  https://www.help.altair.com/2021/hwsolvers/os/topics/solvers/os/analysis_random_response_r.htm
  https://www.help.altair.com/2021/hwsolvers/os/topics/solvers/os/randps_bulk_r.htm
- Altair element output-coordinate conventions:
  https://help.altair.com/hwsolvers/os/topics/solvers/os/output_results_element_results_rep_models_r.htm
- Public pyNastran corpus, pinned revision
  `bcc47891a4eb2b426b1db1808cc970762d91ee33`; exact paths and hashes are in
  `public-random-results-provenance.json`.
