# Shell topology checkpoint

`Mesh → Shell topology / gap fill…` opens a modeless draft. Combine, split,
normal alignment/reversal, gap fill, and shell/part/unused-node deletion use
`ShellEdit` candidates. Preview does not edit source text; Apply performs one
`execute_many` transaction. All affected includes participate in the same Undo.

The adapter retains unchanged lines, comments and line endings. It checks the
source document, revision, session epoch and resource tokens before applying,
rejects edits to solver-written `.sta` includes and refuses an existing stale
mesh-target state. Shared boundary nodes keep their original IDs and coordinates.
SHELL/SH3N angle and thickness values retain columns 60/80 across conversion.
Plane-solid QUAD/TRIA conversions retain their physical family; shell normal
reversal is not applied to plane solids. Collapsed `SHELL a b c c` is read as
three geometric corners and written back with the required repeated fourth node.
Same-number elements in different native families can be selected as `SHELL:10`
and `SH3N:10`; viewport picks carry the family. An unqualified ambiguous ID is
refused. Nodes and groups are repaired using that native family identity.

Split/combine allocate IDs above the maximum surviving element ID. Original
`ReplaceElementsCommand.execute` bytecode was observed on two controlled inputs:
with unrelated maximum ID 40, split 10 produced 41/42 and combine 10/11 produced
41. Its command body did not change shell-group membership. That isolated
command oracle used caller-supplied card storage/part resolution and a recorded
presentation-sync callback; it is not a whole original GUI observation.

The independent adapter repairs retired members instead of copying a dangling
reference. Standalone shell groups move converted members to a newly identified
matching group family while retaining the original group, including empty groups
and comments. Same-family replacements keep the original group identity.
Group-derived `/SURF/GRSHEL` or `/SURF/GRSH3N` targets can become `/SURF/SEG`
with the same native surface ID, including negative selector normal reversal.
Derived `/GRNOD/GRSHEL` and `/GRNOD/GRSH3N` targets can become `/GRNOD/NODE`
with the same node-group ID and signed set subtraction. Consequently existing
contact/load cards continue to refer to their native target ID. These are
independent reference repairs, not a claim that the original command performs
the same transformation. TYPE7 target resolution and condition editing continue
through the preserved surface ID. Explicit SEG targets are displayed as their
actual directional polygons/edges, including a partial face of an element;
whole parent volumes are not selected in place of a contact face. The resolver
accepts optional segment IDs, triangle fourth-node omission, pasted shell rows
and 2D edge segments. Missing or ambiguous nodes remain errors.

Public format facts:

- [4-node shell groups](https://help.altair.com/hwsolvers/rad/topics/solvers/rad/grshel_starter_r.htm)
- [Group-derived surface orientation](https://help.altair.com/hwsolvers/rad/topics/solvers/rad/surf_grshel_starter_r.htm)
- [Three-node group-derived surfaces](https://help.altair.com/hwsolvers/rad/topics/solvers/rad/surf_grsh3n_starter_r.htm)
- [Explicit segments, including omitted fourth triangle node](https://help.altair.com/hwsolvers/rad/topics/solvers/rad/surf_seg_starter_r.htm)
- [Part surfaces and negative orientation](https://help.altair.com/hwsolvers/rad/topics/solvers/rad/surf_part_starter_r.htm)
- [Signed group-derived node selection](https://help.altair.com/hwsolvers/rad/topics/solvers/rad/grnod_grsh3n_starter_r.htm)

Gap fill preserves both ordered boundary paths, supports edge-path expansion,
single-node fans, joining-edge node counts and second-path reversal. Click a
joining edge to add one node, right-click to remove one, or drag to adjust its
count. All three gestures regenerate the candidate without editing the deck;
Cancel restores the actual model in the preview. Its own
triangular lattice/constrained triangulation is passed to the shared independent
native quad converter and smoother. It produces mixed triangles and quads.
This gap algorithm has not been numerically matched to the original full fill
pipeline. Long unsplit boundary edges can limit quality despite a small interior
size request; the final minimum angle is displayed.

Validation currently includes 30 original quad-cut numerical cases, source
transaction/Undo/Redo/project/native-export reopening, multi-resource groups,
negative surface orientation, part/unused-node deletion, retained empty groups,
collapsed shell encoding, family-qualified duplicate IDs, actual TYPE7 references
after group conversion, real Qt/VTK segment highlighting, connector mouse
gestures and preview/apply/cancel. The image below is
an actual Linux offscreen Qt/VTK capture, not a Windows interaction comparison.

![Gap preview](qt-gap-preview.png)

Open work remains: full TH/SECT and implicit group conversion, general non-shell
deletion cascades, exact original fill topology/performance and Windows UI
behavior. Repeated definitions inside the same native element family remain
ambiguous and are refused. Cases with an identified unsupported dependent reference are
explicit candidate blockers. Combining a subset of a group's triangles is
blocked if the replacement quad would enlarge its physical membership. This
checkpoint does not close EDIT-017 through EDIT-024 as a whole.
