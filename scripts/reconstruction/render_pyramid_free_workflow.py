"""Render the actual desktop candidate window from a saved industrial mesh."""
import argparse
import json
from pathlib import Path
import resource
from time import monotonic, sleep

from PySide6.QtWidgets import QApplication

from caelab_prep.application import PrepSession
from caelab_prep.ui.main_window import MainWindow
from caelab_prep.ui.pyramid_free_workflow import PyramidFreeMeshDialog


def render(package, output, *, timeout=180.):
    output.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([])
    session = PrepSession()
    session.new_document('CAD 혼합 메시', {'mass': 'Mg', 'length': 'mm', 'time': 's'})
    session.create_material('강재', 7.8e-9, 210000., .3)
    session.create_solid_property('솔리드', element_family='hexa8')
    host = MainWindow(session=session, enable_viewport=False, ui_language='ko')
    dialog = PyramidFreeMeshDialog(host, enable_preview=True)
    dialog.resize(1280, 850)
    dialog.show()
    started = monotonic()
    dialog.open_saved(package)
    try:
        while dialog.task is not None and monotonic() - started < timeout:
            app.processEvents()
            sleep(.01)
        if dialog.task is not None:
            raise TimeoutError(f'Desktop candidate did not settle in {timeout:g} seconds')
        if dialog.candidate is None or dialog.viewport._render_failed:
            raise ValueError(dialog.status.text())
        for _ in range(10):
            app.processEvents()
            sleep(.05)
        image = output / 'candidate.png'
        # QWidget.grab may miss the separate native VTK OpenGL surface.
        frame = dialog.screen().grabWindow(dialog.winId())
        if frame.isNull() or not frame.save(str(image)):
            raise ValueError('Could not save the actual Qt candidate window')
        report = dict(cells=dialog.candidate.element_count, seconds=monotonic()-started,
                      host_peak_mib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,
                      worker_peak_mib=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss/1024,
                      viewport_failed=dialog.viewport._render_failed, image=image.name,
                      quality=dialog.candidate.audit['quality'])
        (output / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
        return report
    finally:
        dialog.reject()
        if dialog.task is not None:
            deadline = monotonic() + 10
            while dialog.task is not None and monotonic() < deadline:
                app.processEvents()
                sleep(.01)
        host._allow_close = True
        host.close()
        app.processEvents()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('package', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--timeout', type=float, default=180.)
    args = parser.parse_args()
    print(json.dumps(render(args.package.resolve(), args.output.resolve(), timeout=args.timeout), indent=2))
