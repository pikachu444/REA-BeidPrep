# Independent CAD midsurface module

This module is an independent Open CASCADE implementation. It has no import or runtime dependency on the recovered vendor modules. The private reference runtime and research data stay outside the product repository.

`extract_midsurface(shape, MidsurfaceConfig(...), cancel=...)` accepts one valid closed solid (a compound containing one solid is also accepted). Assemblies must be split into solids. It returns BREP geometry, per-face thickness and wall provenance, junction records, unresolved regions, per-source-face classification, timings, and an explicit unverified coverage flag.

`status="candidate"` means the detected wall faces were constructed with valid output topology. It does **not** certify that every source wall was found, that all junctions are suitable for meshing, or that another product would produce the same result. `coverage_verified` and the worker's `full_feature_equivalence_verified` remain false. A partial result retains its missing regions; a failed solid is not silently removed from an assembly.

## Runtime boundary

The CAD worker requires `pythonocc-core` and NumPy. Reference comparisons currently use Python 3.10 / pythonocc-core 7.7.2 / OCCT 7.7.2. The module does not require the desktop application's Python environment.

```bash
PYTHONPATH=/path/to/beidprep-replica/src /path/to/occ-env/bin/python \
  -m caelab_prep.reconstruction.cad part.step --output /path/to/job
```

Inputs: STEP (`.step`, `.stp`), IGES (`.iges`, `.igs`), BREP (`.brep`, `.brp`). Parasolid is not supported by this reader. Surface-only inputs are reported explicitly; this worker does not silently pretend they are closed solids.

Optional arguments: `--samples 5`, `--timeout 300`, `--thickness-step 0.1`, `--cancel-file /path/to/cancel`. The timeout is checked between sampling rows and wall construction. An individual OCCT call can take longer; the caller should also enforce a process deadline.

For each solid, `report.json` includes:

| Field | Meaning |
| --- | --- |
| `source_solid_index` | Zero-based solid index in the imported file |
| `input_brep` | Original solid geometry in the report folder |
| `output_brep` | Midsurface geometry, if construction produced one |
| `status`, `regions`, `diagnostics` | Candidate, partial, failed, timeout or cancellation, with reasons |
| `source_face_audit` | Every input face, sampled hits, measured thickness, wall membership or pending cap/transition classification |
| `face_properties` | Output face index, wall ID, thickness, and original source-face indices |
| `thickness_groups` | Rounded thickness groups using the requested step |
| `topology` | Components and shared-edge lengths measured on actual BREP topology |
| `previews.source`, `previews.midsurface` | Optional display-only native OCCT tessellation |

Preview NPZ arrays: `positions` (N×3 float64), `triangles` (M×3 int64, zero-based), `face_ids` (M int32), `thickness` (M float64; NaN on unassigned source faces). Face locations and orientation are applied. These triangles are for visualization and must **not** be presented as an analysis mesh. Mesh generation must start from the BREP output and its face properties.

## Reconstruction scope and present gaps

| Behavior | Current implementation | Remaining verification or implementation |
| --- | --- | --- |
| Opposite-wall measurement | Inward normal rays, trimmed UV samples, exact face intersection, reciprocal pairing | Asymmetric and fragmented mixed-surface pairing remains incomplete |
| Planar/drafted/variable planar walls | Bisector support, source cap constraints, explicit adjacent-wall intersections | Complex nonconvex curved outlines with unequal boundary moves |
| Cylindrical bosses and ribs | Coaxial support, end-plane extension, full-height rib attachment segmentation | General trimmed cylindrical holes and oblique intersections |
| Cones | Coaxial equal-angle median support | Nonparallel cones and cone junction extensions |
| General constant-thickness curved walls | Kernel offset with orientation and sampled-midpoint checks | Variable-thickness freeform fitting and fully trimmed curved junctions |
| Fillet transitions | One-face adjacency continuation, checked by analytic rib-root fixtures | General fillet reconstruction and bend bands |
| Step transitions | Bridge between matching parallel planar boundaries | Unequal, curved and multi-branch step boundaries |
| Imprinting | Native BREP splitting, actual shared-topology audit | General seam repair and dangling-edge removal |
| Small features | Preserved geometry and explicit construction failures | Feature-aware short-edge collapse and narrow-face merge |
| Thickness | Per-face values, source provenance, configurable grouping | Full variable field and post-edit remapping equivalence |
| Runtime | Cancellation checkpoints, timeout and per-solid error reports | Kernel-call preemption, memory estimation, full large-model performance parity |

The original synthetic validation models published by the vendor are not available in this repository. Independently constructed fixtures and the author's public MidSurfer research data are separate test inputs and must not be described as those vendor models. Reference-output comparisons are private experiments and do not constitute Windows GUI validation.

## Verification

The test module covers analytic area, variable planar walls, bosses/ribs, shared junction topology, curved surfaces, rigid transforms, invalid inputs, cancellation, worker BREP roundtrips, and display tessellation. Run it in the OCC environment:

```bash
PYTHONPATH=src:tests/reconstruction/cad /path/to/occ-env/bin/python \
  -m pytest tests/reconstruction/cad -q
```

`audit.py` compares area, bidirectional surface samples, edge samples, and shared topology. Sampling is not a certified continuous Hausdorff bound. Equal area alone is insufficient: it can conceal boundary displacement or disconnected surfaces.

## CAD document and geometry operations

`ui.reconstruction_cad_document.CadDocumentDialog` is the actual import/edit UI.
It uses the same isolated process as automation:

```text
python -m caelab_prep.reconstruction.cad.operation_worker request.json --output folder
```

A request contains `operation`, nonempty `input_files`, `parameters`, optional
`body_metadata`, and `quality` (`Fast`, `Balanced`, `Fine`). Operations include
import, inspect, display tessellation, sewing, imprint/glue, Boolean operations,
offset, fillet, chamfer, plane/face trim, graduated healing, projected-hole repair,
consolidation, hole scan, washers, hole removal, midsurface, and STEP/IGES/BREP
export. Midsurface enumerates every input solid. Unary edits apply to all selected
bodies; if any fails, none of those edits is adoptable. Native kernel calls can
be stopped by terminating the isolated process. The general UI has no deadline
by default; an explicit positive deadline is optional. Midsurface configuration
accepts `time_limit_seconds=None` for no algorithm deadline.

`report.json` contains status, adoptable, bodies, metadata, failures and warnings.
Each body contains exact BREP, display NPZ, UID and editable metadata. Display
NPZ includes triangles/face IDs and separate native curve segments/edge IDs;
the displayed CAD edges are not triangle edges. These are visualization data,
not analysis meshes. Reported missing regions are orange; separate shared-edge
components are magenta review candidates, with area, location and focus controls.
This topology diagnostic does not establish complete midsurface coverage.

`cad.archive` stores the `cad-document` FeatureArchive, including every BREP,
combined imprint BREP, display/region cache, and original source references as
bytes. A saved `.caeprep` relocates and reopens without the original source files.
Every adoption validates document ID, epoch and revision and makes one undo
transaction. Native `/PROP/SHELL` and `/PART` cards, CAD parts/properties/subsets,
and body assets share that transaction for midsurface grouping or body promotion.
Material remains blank; unknown thickness is zero. CAD thickness converts into
the document length unit. STEP/IGES and explicitly declared BREP units normalize
to mm on import. Assembly instance names, locations, body and face colors are
preserved where XCAF provides them; persistent face naming across arbitrary
operations is not yet established.

`CADAutomation(host, policy)` publishes strict JSON schemas for `cad.describe`,
`cad.import`, `cad.mesh`, `cad.status`, and `cad.cancel`. It calls the actual UI
worker/meshing path and returns asynchronous job state. Mesh creation reports a
candidate until region material/property assignment and adoption. It does not
label an unadopted mesh as a model mutation. The parent automation gate controls
read/write permission and document revision; paths resolve through its policy.

See `SCOPE_STATUS.json` and `SCOPE_STATUS.md` for all twenty documented CAD rows
and both module-derived candidates. `complete` remains false. The original three
1800-second CAD stalls, two independent dataset timeouts, complex variable-wall
and junction disagreements, and performance equivalence remain unresolved.

The current extractor supplements sparse or mixed-thickness planar ray samples
and retains narrow opposite fragments supported by a measured wider skin. An
independently authored annular flange regression checks its sheet/tube thicknesses
and shared circular junction. When OCCT's trimmed-face ray intersector raises,
`cad.rays` retries individual faces and intersects the exact support surface,
then classifies intersections against the original trims. Coincident or incomplete
support intersections remain errors. Source-face diagnostics count the recovered
kernel calls; successful recovery does not establish source-wall coverage.

Wall orientation selects the whole skin by total area, then fragment count and
stable source order when rounded areas tie. A floating-point area difference
between otherwise symmetric skins no longer reverses the output. Planar corners
constrained to a cylindrical junction use the exact line/cylinder intersection
when the linear constraints have rank two. The calculation starts from the line's
closest point to the cylinder axis, retaining distinct intersections even when
the input point is far along that line. Other constraint ranks retain the existing
iterative path.

Authored comparisons cover area-tie selection, fragmented skins, tangent and
near-tangent intersections, distant line anchors, and rigidly transformed bent
walls with shared seams and unchanged thickness. Five small previously differing
original-reference cases pass the final geometry, edge and sampled-normal checks.
This does not certify continuous normals, all original geometry, or performance.
Short planar continuations can now be retained when a reciprocal opposing plane
pair shares native topology with an established wall of matching measured
thickness. This does not lower the global thickness/width threshold. Authored
0.1, 0.5, 1 and 3 mm flanges on a 2 mm wall retain three connected faces under
rigid transformations; the 0.5 and 1 mm cases also match original geometry.
Cylinder/plane angular splitting handles machine-precision tangency before
`acos`, preventing false narrow bands from disappearing during imprinting.
Mixed plane/cylinder groups can retain their constant analytic portions when
every source face belongs to a reciprocal, parallel-plane or coaxial-cylinder
pair. Physical openings are retained on the medial support. Source-connected axial free edges can
receive rational quadratic round bands; existing chord, length and thickness
admission checks remain effective. The proposed band is also sampled against the
source solid before construction. Unsupported mixtures stay on the fitting or
explicit unresolved-region path. These checks are not a continuous coverage
certificate.

The 0.5 mm minimum edge length, 0.02 mm minimum chord and maximum chord of
3.625 times thickness are observed original callable defaults. CAD import
normalizes length units to mm. The last threshold is additionally bracketed by
authored original inputs; the two dimensional boundaries are not yet bracketed.
These admission observations are distinct from the exact rational-arc formula.
Disjoint axial edge fragments are matched separately within each wall pair, so
splitting a native face does not remove half its bend band. More general branching
still requires the complex corpus review.

Imprinting carries native face ancestry into output ownership, so a bend band
retains its source wall and nominal thickness even beside another wall on the
same cylindrical support. Nine authored original comparisons include different
radii, thicknesses, heights, rigid transformations and both sides of the round
band admission boundary. They check geometry, normals, shared topology, source
ownership, worker output and reopened BREP. General curved junctions, variable
wall bands and the full original corpus remain open.

Nonrectangular cylindrical walls are intersected with the exact source solid at
the medial radius. This preserves physical holes while retaining material at rib
attachments; projecting a single skin’s attachment notches would wrongly remove
that material. Axial edges represented by the kernel as splines remain eligible
only when their complete positive-weight control polygon proves a straight
ordered line. Independent through-window checks retain both the opening and the
connected bend bands. A seam-window case retains a partial status when another
proposed band across its opening is correctly refused. The original callable
produced invalid topology for that authored window input, so its output is not
accepted as a valid parity reference.

The geometry audit requires interior samples on every face. Narrow trimmed faces
use denser UV grids, classified inward boundary offsets, then copied tessellation
UV locations if needed. Distances still target exact BREP geometry. This closes a
coarse-grid blind spot; it is still not a certified continuous Hausdorff bound.

`cad.mesh` exposes surface mode, selected face IDs, exact edge node counts/bias,
face sizes, curvature safety and segment controls through the same native dialog.
IDs in JSON maps are canonical decimal strings. Job status includes separate
triangle and quad counts and preserves the candidate/adoption distinction.
