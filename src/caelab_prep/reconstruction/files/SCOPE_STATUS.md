# File workflows

The file adapter operates on the editable native document. `install_files_actions(host)` exposes model dispatch, Beid save/open, LS-DYNA conversion review, typed append review, Engine creation, unit declaration, and export review. The existing main-window dirty guard, asynchronous file task, Save action, and project routing are reused.

| Scope | Implemented behavior | Validation |
| --- | --- | --- |
| FILES-001 | Existing New/Open Save–Discard–Cancel guard; file adapter uses the same guard | Actual Qt dirty-open Cancel and Ctrl+S tests; existing shell tests |
| FILES-002, 006 | Starter plus matching Engine, independent include roots; existing BEGIN version retained | `_0000.rad` and plain `.rad`, version 140/BOM/CRLF and 2026 fixtures |
| FILES-003–005 | Existing recursive include resolver; missing/invalid include diagnostics; asynchronous loading; staged publication | Native multi-root/include, cancellation, malformed input and core include regression tests |
| FILES-007, 008 | Typed identity/reference offset, preview, collision/range/closure gates, one Undo | Auto/manual offsets, stale plan, mismatched units and missing internal references |
| FILES-009, 010 | Reviewed LS-DYNA subset, explicit unsupported-card omission, adjacent RAD 2026, required unit declaration | Three genuine original converter observations on independent meshes; rollback and actual Qt subset/unit workflow |
| FILES-011, 012 | Beid ZIP/JSON/NPZ interoperability, exact geometry bytes and opaque members, supported-extension dispatch | Original writer input → independent reader/writer → actual original reader; corrupted inputs; same-path Qt Save |
| FILES-013 | Separate Starter/Engine export; explicit Engine creation with one Undo | Add/Undo/Redo/reopen/export; typed cards route by stage |
| FILES-014, 015 | Unchanged raw bytes and edited resource ownership; `.sta` always immutable | Includes, CRLF/BOM, relocated projects, initial-state checks and core replacement tests |
| FILES-016, 017 | Typed dangling references, required empty groups, missing includes, edited unknown-card UNPROVEN; explicit review-copy acknowledgement | Diagnostic API and actual Qt stale-review/acknowledgement tests |
| FILES-018 | Explicit missing BEGIN/version/units; missing PART property/material assignments; missing material and thickness diagnostics | First-card BEGIN and one Undo; required-part creation and compatible property check |
| FILES-019 | Existing atomic multi-file writer and staged model replacement; failed conversion restores prior output | Injected write/installation failure, source protection, invalid data and cancellation tests |

## Persistence and provenance

The conventional Beid members remain readable by the original format reader. `rad/project.rad` is the canonical public native deck. Independent split-root members are informational; they cannot supersede external edits to the canonical deck.

An independent v7 working-document snapshot is embedded to preserve feature archives, native UUIDs, analysis cases, source assemblies, recipes and model relationships. It is read only when its content hash and a fingerprint of the public Beid metadata, native files, mesh arrays and assets match. External changes invalidate it; the public data is then active and a diagnostic explains why the old workflow state was not restored. A separate public CAD fingerprint prevents stale private exact geometry, names or units from superseding external CAD edits. Unknown units remain unknown.

Source append archives retain the original source files. Native IDs are offset uniformly across typed definitions and references. The automatic offset is the maximum existing typed ID, including non-mesh definitions; this conservative rule differs from the original mesh-only maximum. Source units must equal destination units; no automatic scaling is performed.

## Explicit boundaries

- The shipped original-format test fixtures contain only independently constructed input and original writer output. They contain no vendor code, material databases, geometry assets, or application resources.
- Original format execution used the unchanged format/mesh-converter code with an independent empty template registry. It does not verify all vendor card templates, the commercial solver, or the Windows GUI.
- Genuine original observations cover the supplied program's Beid version 1, raw Starter/Engine writer and three small LS-DYNA geometry cases. Other Beid major versions are rejected; legacy version 0 acceptance has not been compared against a separate original release.
- LS-DYNA conversion supports nodes, parts, linear shells, Tet4/Tet10/Hex8/Penta6 connectivity and a bounded isotropic-elastic/section subset. Unknown keywords require explicit partial conversion. Optional materials/sections without a conversion contract are rejected. This is not a complete LS-DYNA physics translator.
- Append requires a complete available typed schema. Unknown cards, unresolved references, ambiguous definitions, initial-state files and nested SUBMODEL/SUBDOMAIN ID scopes are refused. Inputs with those scopes need a separate explicit remapping contract.
- Beid cache serialization refuses unsupported element formulations and ambiguous duplicate node ownership. It does not silently drop an unsupported mesh family.
- Only explicit existing material/property IDs can repair missing parts. No material law, physical thickness, or unit is guessed.
- Review-copy acknowledgement never overrides source protection, unresolved include/export constraints, stale mesh target checks, or initial-state immutability.
- Qt evidence is actual Linux offscreen widget interaction and VTK rendering. Windows GUI behavior and commercial-solver execution remain unverified.

## Archive resources and large imports

The Beid and CAEPREP container readers have no fixed 2 GiB or 10,000-member ceiling. Before materializing data, they compare the declared minimum allocation with current OS/cgroup memory headroom; failures report required and available bytes. The embedded working snapshot is copied through bounded buffers to a temporary file, so its compressed ZIP bytes do not need a second full in-memory copy. Temporary-file disk requirements are checked explicitly. Unknown compression ratios are not treated as a pessimistic full uncompressed disk quota; an actual write failure leaves the previous target intact.

JSON, byte members, NPZ caches and embedded snapshots use streaming writers. NPZ/ZIP payloads are not compressed twice. Loaded arrays are not copied merely to outlive the NPZ reader, and public-data hashing uses array memory views. Actual 10,005-member archives round-trip in both container formats. A header-only 3 GiB preflight test verifies removal of the old boundary; it is not evidence that a 3 GiB engineering model was executed.

This is not an out-of-core model architecture: editable raw cards, parsed strings, mesh arrays and feature assets still occupy memory. The preflight is a minimum allocation check, not a guarantee of sufficient memory for every later mesh operation. Structured recipe generation also retains its separate pre-existing recipe-size contract; that contract is outside these container changes.

Native import runs in the existing worker and reports file read/parse/loaded phases to a real Qt progress dialog. Cancellation is cooperative between files and before publication; a single card-parser pass is not interrupted mid-parse. A 20,000-node fixture verifies that the Qt event loop remains responsive and opening a native deck clears the previous working-project save path.
