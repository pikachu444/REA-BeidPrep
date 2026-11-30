# Capability status: independent review

The independent regression file is `tests/reconstruction/support/test_capabilities_independent_review.py`. Its 22 tests passed in an offscreen Linux Qt environment. They launch real, small Python child processes and exercise the actual MainWindow close path with its viewport disabled. No CAD mesh, user model computation or solver run is required by these tests.

Three reproducible issues were corrected by the implementation owner:

1. A partially specified solver configuration could silently replace an explicitly selected missing executable with a discovered executable from the installation root. Inspection now preserves the selected configuration's meaning.
2. Invalidating a runtime observation after a configuration change could leave the visible runtime table showing its previous successful state. The stored observation, feature rows and visible runtime table now agree.
3. A queued callback from a cancelled check sequence could consume the replacement sequence and start two actual QProcess children concurrently, losing the first child's active ownership. The advance timer is now owned by the dialog, is stopped on cancellation/restart, checks its generation and does not advance while a process is active.

The regressions also verify cancellation despite a late successful payload, cancellation of queued work, timeout as unknown execution readiness rather than success, malformed/nonfinite worker result rejection, package-pinned subprocess execution in a hostile current directory, and solver file inspection without executing the selected files. All implemented workflows remain eligible; runtime evidence and automation permissions are descriptive conditions, not an edition gate. A configured solver installation is not labelled tested execution.

The actual MainWindow test verifies unchanged document tokens and named workflow action states, cancellation during close, reaping the child, drainage of the deferred-delete registry, and collection of the host/dialog Python ownership cycle. The queued configuration-failure close path is also collected without a surviving timer receiver.

These checks establish the tested status/lifetime behavior. They do not certify every runtime or a complete workflow. Graphics rendering, large CAD operations, solver physics and Windows lifecycle behavior require separate evidence. The Help/CLI integration hooks were held outside checkpoint21ffeee and subsequently restored. The later55-test integrated run includes the real Help/About path, configuration navigation and advanced SPH save/export/reopen, with these22 independent cases included rather than added as a disjoint count.
