# Washer and rivet application actions

These actions use the native CAD document and connector services through the
existing live automation interface. They require no model service or subscription.
`automation.describe` advertises their schemas through the existing MCP bridge.

| Action | Read grant | Changes the model |
|---|---|---|
| `tooling.prepare_washers` | Structure | No: creates an isolated exact CAD candidate |
| `tooling.prepare_rivets` | Full | No: discovers actual holes and native rim nodes |
| `tooling.status` | Structure | No |
| `cad.make_washers` | Structure | Yes: approved exact CAD replacement, one Undo |
| `connectors.create_rivets` | Full | Yes: approved native NODE/GRNOD/RBE2 cards, one Undo |

Call the prepare action with the current native document handle. Its result has a
`plan_id`, `job_id`, and a private cancellation capability. Poll `tooling.status`
with that `plan_id`. A `candidate` result includes counts, a candidate SHA-256,
the matching apply action, and canonical `apply_arguments`. Pass these arguments
back to the apply action. The normal local permission dialog approves that exact
candidate; changing counts, geometry, or the native document invalidates it.
Use the existing `cad.cancel` action and returned capability to cancel a worker.

Washer preparation accepts one archived CAD body UID, `d_min=4`, `d_max=10`, and
`pad=3`, in millimetres. CAD coordinates must explicitly be normalized to mm.
The isolated worker scans circular holes and constructs real annular face
partitions. It leaves the native archive and the original input file unchanged
until adoption. Widths that overlap another ring or cross a face boundary fail
the whole candidate; no partial geometry is adopted. The original adapter's
per-hole partial-success behavior remains a difference.

Rivet preparation defaults to `discovery="cad"` and all archived bodies. Supply
a `bodies` array to limit it. Defaults are diameters 2–30 mm, axis tolerance
10 degrees, and axial span 0–20 mm. Exact CAD source hashes and explicit PART
bindings determine the mesh association. All selected faces are inventoried,
including unmeshed faces. A hole spanning multiple bound PARTs uses the union
of their actual rim node IDs. Unmeshed groups are reported and skipped; a
candidate with no ready group fails. `discovery="mesh"` is a separate extension
using selected native `parts` and closed shell boundary loops.

Each ready group creates a centre node and rigid RBE2 spider per rim, with RBE2
shanks between successive centres. All approved groups are handled; the test
batch of 101 groups produces 303 RBE2 cards and 202 new nodes. Native export,
save/reopen, Undo and Redo preserve the resulting model. The entire batch has
one Undo entry; the original adapter describes its operation as non-undoable.

The original interface contracts were read statically. Original Windows GUI
execution and whole-workflow equality have not been verified. Independent
geometry, grouping, and sampling behavior is therefore recorded separately from
the interface contract in `tooling-actions-contract.json`. Executable native
integration checks are in `tests/reconstruction/automation/test_tooling.py`.

Candidate ownership is explicit. While a worker runs, its CAD job owns the
dialog. A completed candidate awaiting approval owns only its workspace lease
and exact adoption payload; closing the CAD window does not invalidate that
reviewed candidate. Applying it, cancelling its worker, a worker failure, or a
stale document releases unused input/output files and native payloads. Another
mesh dialog sharing the source workspace retains its own lease until it closes.
No count limit or timer expires pending approvals. Historical status, counts,
parameters and digests remain available without retaining widgets or meshes.

Cleanup failure after a successful native commit remains an applied receipt,
with a separate cleanup error retried on status inspection. Preparation failures
before a worker starts also remove the inputs they created.
`tests/reconstruction/automation/test_tooling_lifetime.py` exercises these paths
with actual small OCCT jobs, Qt closure/garbage collection, and exact local
approval. `cad.status` for a finished mesh is an immutable generation receipt;
later manual generation or adoption in that window does not rewrite history.
