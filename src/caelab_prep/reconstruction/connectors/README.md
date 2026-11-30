# Connector workbench

Independent connector geometry and fixed-column card generation, with explicit
model revision/document identity, read-only preview and a single native Undo
transaction. Mesh → 1D / rigid / fastener connectors opens the workbench.

- Manual BEAM, TRUSS and SPRING use existing compatible PART/PROP/MAT cards or
  explicit new TYPE2/3/4/13 and LAW1 physical values. Empty/invalid values stop
  preview. Beam orientation is optional but cannot be collinear.
- RBE2 uses an existing master or creates the mean of the selected dependents.
  RBE3 supports multiple independent sets, per-set DOFs and weights ≥ 0.001.
  The default I_modif=2 retains explicit weights; this is selectable through
  the service API, whereas the original recorded card default was zero.
- Hole discovery uses oriented shell boundary loops or mapped CAD inner wires.
  CAD requires an explicit body → native PART mapping and a matching source
  SHA256. The shared CAD binding comments in native PART cards are consumed.
  Rim lookup uses only the mapped part's nodes; unmatched rims are visible and
  are not created unless the user explicitly chooses to skip their groups.
- Concentric grouping uses the recorded seed-based tolerance contract, one hole
  per body and no union-chain bridge. Selection and large-batch review precede
  card creation. New names may contain `{bin}`.
- RBE2 spiders with RBE2/RBE3 shanks follow observed original contracts.
  Physical BEAM/TRUSS/SPRING shanks and RBE3 spiders are independent extensions;
  RBE3 spiders combined with rigid shanks are refused to avoid constraining the
  same centre twice. Material stiffness remains supplied by the user.
- Export writes only generated cards as an include for the open parent deck.
  Existing selected nodes and reused PART/PROP/MAT cards are not duplicated.
  Save project or export the model for a complete deck.

Evidence: 22 recorded original numerical/card-format cases; atomic
preview/apply/Undo/redo/project/export tests; Qt control and actual framebuffer
pixel tests. Actual OCP execution on two annular BREP bodies found four inner
wires, two owned 16-node rims, one ready group and one unmeshed group.

Limits: original Windows GUI was not executed. Connector output has not been
validated by an external structural solver. Global overconstraint/cycle
analysis against arbitrary existing rigid-constraint cards is not yet provided;
this workbench validates its selected sets and batch but does not certify the
entire deck. CAD discovery runs synchronously and sampled curved edges require
a suitable rim tolerance. Solid-volume mesh boundary-hole discovery is not
implemented; use mapped CAD for solid parts.
