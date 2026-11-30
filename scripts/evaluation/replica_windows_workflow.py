"""Installed replica on real Qt/windows: full public Tutorial12 mapping and export.

Uses the application's own Qt controls and workflow APIs. This is not OS-input,
commercial equivalence, solver-response or specimen-profile validation.
"""
from __future__ import annotations
import ctypes
from datetime import datetime, timezone
import importlib.metadata
import json
import os
from pathlib import Path
import sys
import time
import traceback

from windows_public_inputs import digest, mesh_inventory, tutorials, write_json

OUT = Path('evaluation-output/replica').resolve()
REPORT = {'scope': __doc__, 'full_product_equivalence': False, 'steps': {}}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    work = Path(os.environ['RUNNER_TEMP']) / 'beidprep-replica-workflow'
    work.mkdir(parents=True, exist_ok=True)
    app = host = dialog = None
    try:
        if sys.platform != 'win32' or sys.prefix == sys.base_prefix:
            raise RuntimeError('This workflow requires the installed dedicated Windows environment')
        from beidprep_replica_bootstrap import assert_isolated_runtime, assert_application_origin
        assert_isolated_runtime(); assert_application_origin()
        os.environ['QT_QPA_PLATFORM'] = 'windows'
        os.environ['QT_OPENGL'] = 'software'
        os.environ['GALLIUM_DRIVER'] = 'llvmpipe'
        mesa = Path(os.environ['BEIDPREP_MESA_DIR'])
        os.environ['QT_OPENGL_DLL'] = str(mesa / 'opengl32.dll')
        dll_search = os.add_dll_directory(str(mesa))
        opengl = ctypes.WinDLL(str(mesa / 'opengl32.dll'))
        from PySide6.QtCore import QEventLoop, QTimer, QCoreApplication, QEvent
        from PySide6.QtWidgets import QApplication
        from caelab_prep.application import PrepSession
        from caelab_prep.product_identity import configure_application
        from caelab_prep.ui.main_window import MainWindow
        from caelab_prep.ui.reconstruction_fibre import FibreDialog
        from caelab_prep.reconstruction.fibre import Orthotropy, StressStrain
        from caelab_prep.reconstruction.fibre.calibration import CalibrationRequest
        from caelab_prep.reconstruction.fibre.workflow import model_key
        from caelab_prep.reconstruction.native._loader import load_native
        from caelab_prep.reconstruction.native.tetra import quality
        import numpy as np
        import vtk
        native = load_native()
        q = quality(np.array([[0.,0.,0.],[1.,0.,0.],[0.,1.,0.],[0.,0.,1.]]))
        assert np.isfinite(q) and q > 0
        REPORT['steps']['installed_runtime'] = {'python': sys.version, 'prefix': sys.prefix,
            'native_library': str(native._name), 'native_tetra_quality': float(q),
            'versions': {name: importlib.metadata.version(name) for name in ['beidprep-replica','PySide6','vtk','numpy','scipy','gmsh']}}
        root, receipt = tutorials(work)
        root = root / '12_Fibre_module'
        REPORT['steps']['public_inputs'] = receipt
        app = QApplication.instance() or QApplication([])
        configure_application(app)
        assert app.platformName() == 'windows', app.platformName()
        REPORT['qt_platform'] = app.platformName()
        REPORT['observed_utc'] = datetime.now(timezone.utc).isoformat()
        session = PrepSession()
        host = MainWindow(session, enable_viewport=True)
        desktop = app.primaryScreen().availableGeometry()
        window_size = (min(1440, desktop.width()-40), min(920, desktop.height()-60))
        host.resize(*window_size); host.show(); app.processEvents()

        def wait_until(predicate, timeout=300):
            loop = QEventLoop(); beats = []; start = time.monotonic()
            timer = QTimer(); timer.setInterval(20)
            def poll():
                beats.append(time.monotonic())
                if predicate(): loop.quit()
            timer.timeout.connect(poll); timer.start()
            deadline = QTimer(); deadline.setSingleShot(True); deadline.timeout.connect(loop.quit); deadline.start(timeout * 1000)
            if not predicate(): loop.exec()
            timer.stop(); deadline.stop(); app.processEvents()
            if not predicate(): raise TimeoutError('Owned Qt workflow did not settle before its deadline')
            end = time.monotonic()
            gaps = [b-a for a,b in zip([start]+beats, beats+[end])]
            return {'elapsed_s': end-start, 'ui_heartbeats': len(beats), 'maximum_event_gap_s': max(gaps, default=0)}

        host._files_controller.open_rad(root / 'deck/test_bar_0000.rad')
        opened = wait_until(lambda: not host._busy and session.document is not None)
        cells = session.mesh_view()['cells']
        assert sum(c['type'] == 'hexahedron' for c in cells) == 6080
        opened['hexahedra'] = 6080
        REPORT['steps']['native_gui_import'] = opened
        before = model_key(session)
        dialog = FibreDialog(host, enable_preview=True, library_directory=work / 'materials')
        dialog.resize(*window_size); dialog.move(desktop.topLeft()); dialog.show(); app.processEvents()
        dialog.part.setCurrentIndex(dialog.part.findData(1)); assert dialog.select_part() is not None
        # Same explicit benchmark inputs as the Linux reproduction. No original
        # protected specimen-profile table is supplied or inferred here.
        request = CalibrationRequest('Tutorial PA6 GF50 dry 23 C','PA6','glass',.5,'dry',23,
            'plate','extensometer',
            {angle: StressStrain.read_csv(root / f'curves/PA6_GF50_{angle:02d}deg.csv', strain_unit='%')
             for angle in (0,45,90)},
            Orthotropy.isotropic(3500,.38,1130), Orthotropy.isotropic(73000,.18,2600),
            'Explicit numerical benchmark assumptions: PA6 E3500 MPa nu.38 rho1130; glass E73000 MPa nu.18 rho2600; fitted specimen profile, not original profile lookup.')
        dialog._populate_material(request); dialog.tabs.setCurrentIndex(1)
        dialog.calibrate_button.click()
        calibration = wait_until(lambda: not dialog._jobs)
        assert dialog.material is not None, dialog.status.text()
        calibration['confidence'] = dialog.material.confidence
        REPORT['steps']['qt_calibration'] = calibration
        dialog.pat_path.setText(str(root / 'moldflow/plate_mesh.pat'))
        dialog.xml_path.setText(str(root / 'moldflow/orientation_4009.xml'))
        dialog.weld_path.setText(str(root / 'moldflow/weld_lines_1722.nod'))
        dialog.pat_unit.setCurrentIndex(dialog.pat_unit.findData('m'))
        dialog.tabs.setCurrentIndex(2); dialog.map_button.click()
        mapped = wait_until(lambda: not dialog._jobs)
        assert dialog.mapping is not None, dialog.status.text()
        assert dialog.mapping_table.model().rowCount() == 6080
        assert np.count_nonzero(dialog.mapping.status == 'accepted') == 6080
        mapped.update(elements=6080, source_nodes=58057, source_tetrahedra=317948,
                      tensor_sha256=__import__('hashlib').sha256(dialog.mapping.tensors.astype('<f4').tobytes()).hexdigest())
        REPORT['steps']['qt_full_mapping'] = mapped
        from PySide6.QtTest import QTest
        dialog.raise_(); dialog.activateWindow(); QTest.qWait(250)
        render = dialog.preview.widget.GetRenderWindow(); render.Render(); app.processEvents()
        framebuffer = vtk.vtkWindowToImageFilter(); framebuffer.SetInput(render); framebuffer.ReadFrontBufferOff(); framebuffer.Update()
        assert framebuffer.GetOutput().GetScalarRange()[1] > framebuffer.GetOutput().GetScalarRange()[0]
        assert 'Win32' in render.GetClassName(), render.GetClassName()
        REPORT['steps']['windows_vtk_render'] = {'render_window': render.GetClassName(),
            'actors': dialog.preview.renderer.GetActors().GetNumberOfItems(), 'capabilities': render.ReportCapabilities()[:5000],
            'framebuffer_range': list(framebuffer.GetOutput().GetScalarRange()),
            'desktop_available': [desktop.width(), desktop.height()], 'dialog_size': [dialog.width(),dialog.height()]}
        writer = vtk.vtkPNGWriter(); writer.SetFileName(str(OUT / 'tutorial12-vtk-framebuffer.png'))
        writer.SetInputData(framebuffer.GetOutput()); writer.Write()
        # QWidget.grab does not include a native OpenGL child on Windows. Keep
        # actual screen/window captures separately; never paste a framebuffer
        # over the widget capture and describe that composite as a real screen.
        assert dialog.grab().save(str(OUT / 'tutorial12-qt-widget.png'))
        screen_capture = dialog.screen().grabWindow(int(dialog.winId()))
        if not screen_capture.isNull(): screen_capture.save(str(OUT / 'tutorial12-native-window.png'))
        from PIL import ImageGrab
        ImageGrab.grab(all_screens=True).save(OUT / 'tutorial12-desktop.png', optimize=True)
        target = work / 'native' / 'test_bar_0000.rad'
        dialog.export_async(target)
        exported = wait_until(lambda: not dialog._jobs)
        assert dialog.export_report is not None, dialog.status.text()
        report = dialog.export_report
        assert report['elements'] == 6080 and sum(part['groups'] for part in report['parts']) == 69
        exported.update(elements=6080, groups=69, files={Path(p).name:digest(p) for p in report['files']})
        REPORT['steps']['qt_full_export'] = exported
        # Small compressed generated decks allow cross-platform field comparison.
        # Original installer/application and large input/archive files are excluded.
        import gzip
        for filename in report['files']:
            native_path = Path(filename)
            with gzip.open(OUT / (native_path.name + '.gz'), 'wb') as saved_output:
                saved_output.write(native_path.read_bytes())
        existing = {Path(p):Path(p).read_bytes() for p in report['files']}
        dialog.export_async(target); QTimer.singleShot(200, dialog.cancel)
        cancelled = wait_until(lambda: not dialog._jobs)
        assert dialog.export_report is None and 'cancelled' in dialog.status.text().lower(), dialog.status.text()
        assert all(path.read_bytes() == payload for path,payload in existing.items())
        cancelled['existing_output_bytes_preserved'] = True
        REPORT['steps']['qt_cancel_export'] = cancelled
        dialog.save_button.click()
        project = work / 'tutorial12.caeprep'; session.save_project(project)
        assert model_key(session) == before
        reopened = PrepSession(); reopened.open_project(project)
        from caelab_prep.reconstruction.fibre.storage import load_project_workflow
        saved = load_project_workflow(reopened)
        assert saved['mapping'] is not None and len(saved['mapping'].element_ids) == 6080
        np.testing.assert_array_equal(saved['mapping'].tensors, dialog.mapping.tensors)
        REPORT['steps']['archive_reopen'] = {'bytes': project.stat().st_size, 'elements':6080,
            'tensor_arrays_equal':True, 'live_source_bytes_unchanged':True}
        separate = PrepSession(); separate.open_rad(target)
        assert sum(c['type'] == 'hexahedron' for c in separate.mesh_view()['cells']) == 6080
        REPORT['steps']['native_output_reopen'] = {'elements':6080, 'inventory':mesh_inventory(target)}
        REPORT['status'] = 'passed_windows_workflow'
        return 0
    except Exception as exc:
        REPORT.update(status='failed', error=str(exc), traceback=traceback.format_exc())
        if dialog:
            with __import__('contextlib').suppress(Exception): dialog.grab().save(str(OUT / 'failure.png'))
        traceback.print_exc()
        return 1
    finally:
        write_json(OUT / 'result.json', REPORT)
        if dialog: dialog.close()
        if host: host._allow_close=True; host.close()
        if app:
            from PySide6.QtCore import QCoreApplication, QEvent
            QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete); app.processEvents()


if __name__ == '__main__':
    raise SystemExit(main())
