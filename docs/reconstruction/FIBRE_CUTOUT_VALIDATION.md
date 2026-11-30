# Fibre mapping: cutouts and boundary evidence

`reconstruction/fibre/cutout.py` independently implements geometric cutout inspection. It does not rewrite the input mesh or tensors. `mapping.py` owns transfer and the UI owns presenting the resulting diagnostics.

The initial mapping implementation treated every FE outer face as a mould wall. This is incorrect for a machined specimen cut from a larger moulding: an internal cut face can reject its nearest orientation sample solely because no corresponding mould wall exists. Replacing that missing direct sample with a neighbour average changes the transferred tensor.

## Observed contract

The recorded observations use authored regular grids, native positive IDs, diagonal orientation tensors and an unchanged numerical instruction stream from the original modules. Only unpacker instrumentation constants are inert in the private loader. No application admission, license, material lookup or GUI function is substituted. The receipt contains module hashes and numerical observations, not original implementation bodies or vendor material data. The private harness is not a product dependency.

| Own input | Source Tet4 / target Hex8 | Source node coverage | Observation |
|---|---:|---:|---|
| Small interior cube | 10,368 / 1 | 0.0150204824761 | Six machined faces; direct accepted sample, versus empty without cut-face treatment |
| Small cube touching a mould wall | 10,368 / 1 | 0.0104688211197 | Five machined faces; the actual mould-wall normal remains |
| Coincident cube | 48 / 8 | 1 | No cut faces or clipping planes |
| Half cube | 384 / 32 | 0.8 | Outward +X plane at X=2, 16 faces, 25% boundary area; the opposite source half is excluded |
| Disjoint cube | 48 / 1 | 0 | Refused before transfer |

The detector requires at least 98% of target corner nodes to be contained in source cells, testing the nearest 48 source tetrahedra with barycentric tolerance 0.05. Hexes and wedges are subdivided into corner tetrahedra; Tet10 uses its corners. This does not certify curved high-order geometry. Source-node coverage uses a distance of twice the larger target face-edge occurrence mean and source nearest-node median spacing. Source cells must already represent the selected source part and available orientation dataset.

Below 10% source-node coverage, candidate machined faces are removed only from the target surface-normal test. No source cells are clipped. Otherwise, a clipping plane requires at least ten faces and 2% of total target boundary area. Its outward normal is preserved. Candidate tests use material-cell proximity plus absence of a compatible source boundary normal within 30 degrees. The implementation retains the observed four-slot triangular face sampling convention and occurrence-weighted mean edge length; these differ from a triangle area centroid and a unique-edge mean.

`orientation_asymmetry` compares reflected principal directions for eligible source pairs. Own-input 0, 9 and 30 degree differences each produce 128 pairs and the expected median/P90. Only 30 degrees triggers the greater-than-10-degree warning. Isotropic or unmatched directions remain explicitly unjudged. The observed source algorithm samples at most 20,000 cells with seed 0; the product reports that sampling and does not describe it as an exhaustive symmetry proof.

## Verification boundaries

`tests/reconstruction/fibre/test_cutout.py` checks these numerical observations, unit conversion, corner containment, source geometry ownership, finite parameters and actual memory admission. `test_tutorial_review.py` adds five original own-curve observations and two independent floating-point safety cases. The original itself produces an undefined result for an extreme overflow case; the product must return a correct finite result or an explicit precision error.

These tests do not prove the full public tutorial, its calibration, nonlinear solve, physical measurements, or Windows GUI are equivalent. Full public PAT/XML3D mapping, native LAW93/FAIL export and solver comparison are separate integration receipts. An external software result must remain labelled as a reference-software result, not a physical measurement. Source moulding materials, feed-system filtering, Dual Domain transfer and unsupported formulations require their own evidence.

## Public tutorial integration receipt

The subsequent full tutorial run used the supplied 317,948-Tet4 moulding and 6,080-Hex8 target. The original runtime reported FE containment 0.9986928104575163, source-node coverage 0.045076390443874126 and 1,296 machined faces. The integrated independent detector returned the same coverage and face count. Original and product both directly accepted all 6,080 target elements with no fill; the prior product result was 5,440 direct and 640 filled.

A separate reviewer then joined the saved arrays by native EID, checked unique and complete identities, and compared all 54,720 tensor components. The largest binary64 difference is 2.9792785682936085e-8. Every product tensor component rounded to binary32 and back equals the reference array exactly; the original XML reader stores single-precision components before promoting the mapped array. No row or nonfinite value was dropped. Input/output hashes and these assertions are in `fibre-cutout-public-comparison.json`.

This receipt closes this specific full tutorial mapping comparison. It does not extend that numerical agreement to material calibration, grouped constitutive cards, failure criteria, solver response, other source geometries or physical experimental validation.

## Calibration/export review boundary

The independent extra calibration review checks five further elastic-line inputs, including the exact binary64 2% decision boundary, and ten element yield-transfer cases spanning two explicit off-axis factors. Native Hill card order is `(11,22,12,33,13,23)`; constitutive order is `(11,22,33,12,13,23)`. The observed maximum transfer difference is 4.44e-16 after applying that declared order mapping. A warped Hex8 additionally verifies all six outward polygon normals and face samples, including the nonplanar face for which using only the first triangle gives a different normal.

A separate static instruction review of the original material-entry return contract found that its `a11_specimen` always uses the thickness-weighted mean of the selected table state's per-layer maximum orientation eigenvalues. Its normal alignment-cap path uses the largest such eigenvalue. These are distinct from a fitted calibration alignment. This instruction review does not supply or validate the original table values. Unavailable source profile values cannot silently be replaced by a fitted alignment while claiming identical native failure cards. Master-curve preparation, grouping and equivalent failure export remain separate integration checks owned by the material workflow.

The replica's explicit profile API supplies orientation tensors in one common specimen frame. Its failure reference now averages those tensors before finding principal values, consistently with its fitted skin/core reference: equal 0°/90° layers therefore give `(0.5, 0.5, 0)`, not `(1, 0, 0)`. This independent convention preserves layer permutation, subdivision and whole-profile rotation; it does not reproduce the original table-based maximum-eigenvalue convention or close the public tutorial failure-card gap. Supplied profiles also remain active when fitting two or three measured curves, instead of being silently replaced by a fitted profile.
