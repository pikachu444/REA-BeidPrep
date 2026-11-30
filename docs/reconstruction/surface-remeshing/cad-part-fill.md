# Fill extraction-time CAD parts

`CadPartFill` routes newly generated triangles and quads through the current
CAD archive's `face_part_ids`. It reuses the native PART and PROP definitions
created during midsurface extraction. Existing valid materials remain; an empty
material requires an explicit MAT selection. Only that native PART assignment
field changes. Initial filling, replacement of already meshed parts, material
assignment, CAD metadata and the recipe archive form one Undo transaction.

Construction requires the archived CAD UID, exact BREP SHA256 and geometry
revision. Preparation verifies the worker source/face inventory, extraction
PART ownership and native card UUIDs. A missing or deleted face assignment must
route to an explicitly selected existing fallback PART. No implicit new PART or
property is created. Reusing a part with existing mesh invokes `SurfaceRemesh`
with its dependency, source, field-loss and seam gates.

The ordinary grouped-thickness path uses existing property thickness. Optional
physical element thickness is a separate independently implemented extension,
validated using the public solver format and solver runs by the thickness
module. Initial-state thickness cards are not the geometry thickness path.

Six private original bytecode cases exercised the native mesh-row writer and
thickness-group routing: generated rows contain connectivity only, complete
face mappings route to existing parts, missing mappings use the explicit own
part or refuse when absent, and input row fields survive the routing operation.
The body-to-part lookup and small presentation containers were supplied as test
inputs. Full original CAD extraction and GUI commit were not executed by those
cases. No proprietary implementation is included in this module.

A partial initial fill touching an unselected existing mesh requires a verified
CAD-edge-to-native-node mapping. Without it the candidate is blocked rather than
publishing a coincident disconnected seam. Selecting the adjacent assigned parts
together uses the shared replacement path. Arbitrary partial-face replacement
inside an already meshed native PART is also outside this whole-PART service;
its exact face ownership must remain unchanged.

Tests: `tests/reconstruction/test_cad_part_fill.py` and
`tests/reconstruction/test_surface_session.py`. Qt/OCC integration is exercised
separately by the CAD meshing UI tests.
