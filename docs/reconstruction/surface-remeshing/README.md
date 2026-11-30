# CAD mesh replacement

`SurfaceRemesh(session).prepare(points, parts, length_unit=..., recipe=...)`
prepares whole selected native PART mesh replacement. Each part supplies its
existing `part_id`, generated element `blocks`, optional current `cad_binding`
and optional physical `thickness`. `commit(candidate)` changes all affected
resources and the CAD recipe archive in one Undo operation. Preparation, blocked
candidates and cancellation do not mutate the document.

PART IDs, material/property assignments, source comments and unaffected native
rows remain. Existing elements in the selected PARTs are replaced; unrelated
unused nodes remain. Nodes still used by a surviving element of the same proved
CAD body retain their native ID and exact coordinates. The new mesh must contain
exactly one matching point per locked seam node. Coordinates are matched with a
KD tree and checked precisely before locking. Triangle/quad orientation and
solid geometry are checked again after locking. Missing seams, opposite or
unknown body joins, duplicate native nodes, stale candidates and read-only
initial-state includes prevent commit.

CAD ownership uses a source SHA256 and explicit `occt-topology` face/body
identities. Whole-PART replacement preserves the complete face/owner snapshot;
a part can contain several proved loose shells. Seam reuse additionally needs
one consistent body owner on both sides. A historical `surface` label or
geometric proximity alone is not ownership evidence. Reopened
projects can use their archived CAD source; untracked native meshes require an
explicit, independently established CAD ownership mapping before this path can
replace them. Whole-model automatic correspondence is not implemented here.

Explicit ELEM and retiring NODE references prevent replacement. Surviving seam
node references and PART-based definitions stay valid. Known family-specific
element lists are checked in their own namespace. Malformed references or
unmodeled cards containing possibly affected numeric identities are reported as
unresolved dependency checks. This conservative fallback is not a claim of full
native graph equivalence for every solver card/version.

Physical shell thickness is written into columns 81–100 of new SHELL/SH3N rows
through the common thickness writer. It is supplied in model length units with
one value per new element. INISHE/THICK and INISH3/THICK are initial state;
existing references in those cards remain blockers and are never automatically
deleted or reused as physical geometry thickness.
Existing nonzero shell thickness cannot be dropped when no replacement values
are supplied. Existing nonzero native orientation angles also block replacement
until a verified direction-field mapping is available. Neither field is silently
reset to a property/default value.

Private original-bytecode experiments covered nine replacement-guard cases:
isolated and joined meshes, same-body retained elements, direct/indirect node
references, successful command bundling and rollback after failed insertion.
Dependency-query inputs were supplied independently. Those experiments did not
execute the complete original graph scanner, CAD ownership finder or GUI.
The implementation is independent and does not claim identical original code.

Tests in `tests/reconstruction/test_surface_session.py` cover native mutation,
Undo/redo, project reopen, includes/CRLF, read-only state, seam locking, ownership,
reference rejection, duplicate node definitions, inverted geometry, Tet4 volume,
physical thickness and one coordinate/source validation per batch. These are
synthetic native-document tests; actual CAD generation and Qt adoption are
validated separately by the CAD integration tests.
