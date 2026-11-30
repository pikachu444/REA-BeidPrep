# Native material/property changes and attachments

These native Qt workflows implement CARDS-009/010. Full original Windows workflow and performance equivalence remain open.

## Type replacement

Load a MAT or PROP in Native cards, choose a registered type in the same family, and select Preview type change. The virtualized decision table shows retained quantities, removed values with reasons, and new inputs. Fields, native text and the complete diff remain available. Target edits update the decision table when previewed. Apply makes one Undo transaction; Discard leaves the model unchanged.

The replacement retains the native identity, title and optional UNIT reference where the target format supports them. A target without a UNIT field explicitly lists that loss before application. The transaction rejects an invented or changed UNIT reference. Transfer uses independently documented public solver quantities and zero/default semantics; matching names or array slots alone is insufficient. Unknown quantities are explicitly removed from the draft, rather than copied into a different physical field. The chooser retains all registered types:49 MAT and22 PROP. This does not certify their constitutive interchangeability.

Original own-input observations and independent public-proof differences are documented in the type-change evidence. All-case labels refer to the tested probe values and registered pairs, not to all parameter combinations or solver results.

## Material attachments

Load the material and choose its failure or EOS type. The material action fills its native ID, preserves blank native inputs for review, and creates the attachment after the material and its contiguous attachments. Material definitions in INCLUDE or solver-written .sta files produce the new card in the selected owning Starter root, leaving the included bytes unchanged. A material located after /END is reported explicitly and its attachment is inserted before /END.

Multiple FAIL cards are allowed, including repeated types. A second EOS is refused because the solver accepts duplicate settings without a diagnostic. The UI exposes the45 registered FAIL/EOS types; unsupported VISC/NONLOCAL/ALE/EULER formats are never fabricated. Generic new-card creation directs material attachments through their material action. Actual public Starter observations, negative controls and reproduction commands are in MATERIAL_ATTACHMENT_VALIDATION.md.

## Native file ordering and persistence

Deck state version6 adds an optional placement anchor for created blocks. Unanchored states continue to serialize as version5, and earlier states remain readable. Source spans, INCLUDE directives, line endings and comments are retained. A keyword replacement keeps its exact position and redirects existing attachment followers to the replacement. Repeated replacements of an already-created card do not accumulate tombstones. Invalid anchors, END placement, BEGIN duplication and cycles are rejected atomically. The iterative placement traversal preserves long chains without Python recursion limits.

Independent checks cover root and INCLUDE files, source and created materials, multi-root ownership, read-only included bytes, stale drafts, duplicate material IDs, all registered attachment drafts, native Qt edits/cancel/apply, one Undo/Redo, save/reopen, malicious placement states and large chains. See frozen validation receipts for the exact broader snapshot tested. Later working-tree tests are separate evidence.
