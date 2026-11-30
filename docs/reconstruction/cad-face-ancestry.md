# CAD face mesh provenance

Append, whole-PART replacement, and extracted-PART fill retain every generated
triangle/quad's exact CAD face ID in the same Undo command as the native mesh.
The project carries the CAD UID and BREP SHA-256, native PART/resource/card
identities, element IDs, formulation, and ordered native node connectivity.
Arrays use signed 64-bit integers in compressed NPZ assets; no element-count cap
or 32-bit ID truncation is introduced. Source geometry is archived separately.

The CAD selection filter queries the current native mesh, including hidden
elements, against that provenance. Two faces sharing one PART remain distinct:
deleting all elements of only one face cannot leave that face marked meshed.

| State | Meaning |
| --- | --- |
| complete | All recorded elements of that face still exist unchanged. |
| partial | Some recorded elements remain and some have been deleted. |
| absent | No current recorded element remains, or the exact CAD face has never acquired a mesh binding. |
| unknown | Legacy/missing tags, changed connectivity or ownership, untracked elements, ambiguous IDs, a changed CAD source, or unreadable provenance prevents a conclusion. |

These are origin and retention states, **not geometric area-coverage or quality
certificates**. A face initially meshed with three elements does not become a
certified full geometric surface merely because those three elements survive.
Node movement retains origin; a new or changed connectivity needs an explicit
new face map. Unsupported topology edits report unknown until that map is
provided. No proximity inference assigns a CAD face to an element.

Meshed selects complete and partial faces; Unmeshed selects absent faces.
Unknown faces are reported explicitly instead of silently classified. A live
preview is a separately identified source of tags; it is not adopted mesh.
Solid volume elements do not receive fabricated single-face ancestry.

The portable `.caeprep` archive persists this data and its SHA-256. Undo/Redo,
save/reopen, deletion of the original external CAD file, and remesh reuse of
native IDs are covered by native-session regressions. The identity must match
the exact CAD body archived in this project before a query is accepted.

Validation is in `tests/reconstruction/test_cad_mesh_ancestry.py`, the extracted
PART fill suite, and the native CAD selection GUI tests. This bounded contract
does not close whole-program BeidPrep parity acceptance.
