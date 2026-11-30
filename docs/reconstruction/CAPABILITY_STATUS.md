# Own-product capability and runtime status

Help → **Capabilities and runtime status…**, and the same button under About,
open a native, read-only status window. All implemented tools are eligible;
this window has no edition selector, expiry clock, vendor licence importer or
remote stop/status service. It does not enable/disable existing workflow
actions, change a document, create approvals or grant automation permission.

The capabilities table describes 22 implemented workflow groups, their required
runtimes and a captured document/permission context. It is not the full 347-item
acceptance inventory. No matching mesh/document, an active native operation,
an absent local automation connection or an actual read/write/run grant are
reported separately. Manual solver running never depends on the automation
run grant. A workflow entry being available is not a claim that every possible
input, original implementation or platform has been verified.

**Check runtimes** starts sequential isolated child processes. The GUI remains
responsive and **Cancel checks** terminates its owned process, reaps it, and
does not accept a late success. A queued check carries its refresh generation;
cancel/restart cannot create an unowned second process. Close/Escape and host
close use the native worker lifecycle gate. Each smoke check has a 15-second
diagnostic deadline; a timeout reports unknown readiness instead of success.
This deadline does not change solver or model-processing limits.

The checks observe:

| Runtime | Executed check | Explicit limit |
|---|---|---|
| NumPy/SciPy | Small exact linear-system solve | No model analysis |
| VTK | Native point-data roundtrip | No graphics-context/rendering certification |
| HDF5 | In-memory exact uint64 write/read | No large-series performance claim |
| pyNastran | Reader imports and a native-ID model construction | No arbitrary OP2 file coverage claim |
| Native animation/history | Product reader imports | No user result decoded |
| Excel | XLSX XY write/read, XLS reader import | No formula calculation |
| Replica native library | Compiled orientation and tetra quality | No general meshing proof |
| CAD | Unit box validity plus the actual product CAD topology API in the selected interpreter | No advanced midsurface/cleanup proof |
| Gmsh | Small in-memory triangle mesh | No general CAD mesh proof |
| Netgen | Small in-memory cube mesh using the workflow's selected interpreter/environment | No constrained user-surface fill proof |
| Starter/Engine | Selected paths, executable permission and recognized binary architecture | **Configured only:** neither executable is launched |

The CAD selection is the same open CAD window value, saved setting or explicit
environment selection used by that workflow. Netgen uses the existing runtime
resolver and its library-prefix environment. A mere `find_spec` or existing
Python filename is not reported as a successful native backend check. A partial
solver path selection is not silently replaced by another installation.

Probe facts are bound to their selected CAD interpreter, Netgen environment or
solver configuration. Refreshing the context, or receiving a result after a
configuration change, invalidates stale facts in both runtime and feature
tables. Context/permission refresh is explicit and does not call a permission
guard, which could otherwise create an approval as a side effect. Navigation
buttons open existing configuration/workflow windows; they do not start a
solve or change a permission.

The **Original edition reference** tab separately shows the audit's 24-row,
three-edition matrix for the packaged BeidPrep 2.0.1-beta documentation. It is
reference information only, marked as not applying to Replica and not verified
by executing the original Windows entitlement system. Original signatures,
trust material, entitlement services and vendor licences are not included.

## Validation and open criteria

The initial integrated suite passed 55 tests with zero skips: real isolated
native smoke processes, the native Help/About path, configuration navigation,
advanced SPH save/export/reopen and existing Support workflows. It includes 22
independent tests, not an additional disjoint count. Those tests reproduced and
closed partial solver-configuration replacement, queued cancel/restart process
ownership, stale configuration display, late-success cancellation, timeout and
host/dialog lifetime boundaries. Existing save/export/manual-run/SPH/Fibre
actions and document/Undo ownership were preserved while runtime states were
unavailable. `CAPABILITY_INDEPENDENT_REVIEW.md` records the reviewer scope.

Frozen Windows worker execution and whole original workflow/performance
equivalence remain unverified. The source-mode/frozen command dispatch tests
do not substitute for launching a frozen Windows executable. Full product
acceptance remains OPEN.
