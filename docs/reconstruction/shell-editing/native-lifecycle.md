# Native dialog lifetime

Closing the main window first runs the existing unsaved-file decision. Choosing
Cancel leaves native work running and its cancellation tokens unchanged. Once
closing is approved, the window requests cancellation of its own dialog work and
keeps Qt receivers alive until the work and queued completion delivery finish.
It then rejects child dialogs, finalizes their VTK previews and shuts down the
main viewport. A Qt timer performs the waiting without a blocking event loop.

Fibre and native mesh workers that cannot stop immediately discard late results
and finish before their dialog is destroyed. SPH and CAD meshing receive their
cooperative cancellation events. CAD QProcess operations keep their existing
cancellation mechanism and must deliver their finished/error callback. Result
reader threads are tracked through actual thread exit and queue settlement.
The solver service cancels only its owned process chain; UI polling stops while
closing so a changed run-directory field cannot replace the active service.
Escape, reject and accept use the same gate as window close.
Finished dialogs clear their owner's cached instance and are deleted only after
completion. Reopening Fibre creates an enabled dialog and a fresh VTK preview;
an old document's finishing worker cannot clear a newer dialog's cache. Preview
finalization is idempotent across viewport shutdown, dialog cleanup and QVTK's
later close event.

The shutdown regressions use actual Qt dialogs, QRunnable workers, Python reader
threads, QProcess children and VTK previews. They include host-first closure,
queued late errors, cooperative SPH cancellation, Escape and unsaved-close
Cancel. Existing runner tests wait for actual process cancellation and dialog
closure, rather than assuming cancellation is synchronous with the Escape key.

Two defects found during integration were repaired: shell preview contexts were
not explicitly shut down, and the offscreen viewport paint path used a private
old render window after its public render-window accessor had been replaced.
The former caused an interpreter-exit crash in a combined test process; the
latter caused a reproducible crash during an existing viewport test.

External CAD workers now obtain shipped source paths from `worker_paths`.
A frozen GUI executable is never offered as the default CAD Python interpreter;
the user must configure the external Open CASCADE runtime if none is available.
No Windows lifecycle equivalence is claimed by the Linux offscreen tests.
