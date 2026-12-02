"""Launch a relocated frozen desktop on the real public Tutorial12 model.

No source modules are imported into the application. Windows UI grants read
access and saves the project; the existing authenticated IPC reads its live
document and native viewport. This is a development bundle check, not parity.
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import runpy
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import traceback
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'evaluation'))
from windows_public_inputs import digest, tutorials, write_json


def wait_for(predicate, timeout=90):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        try:
            value = predicate()
            if value:
                return value
        except Exception as exc:
            last = exc
        time.sleep(.2)
    raise TimeoutError(f'Windows bundle workflow did not settle: {last}')


def isolated_environment(executable, mesa):
    env = os.environ.copy()
    for name in ('PYTHONPATH', 'PYTHONHOME', 'PYTHONUSERBASE', 'QT_PLUGIN_PATH',
                 'QT_QPA_PLATFORM_PLUGIN_PATH', 'VTK_DEFAULT_OPENGL_WINDOW'):
        env.pop(name, None)
    # os.environ is case-insensitive on Windows; its copied plain dict is not.
    windows = Path(env['SYSTEMROOT'])
    env['PATH'] = os.pathsep.join(map(str, (executable.parent, mesa, windows / 'System32', windows)))
    env.update(QT_QPA_PLATFORM='windows', QT_OPENGL='software', GALLIUM_DRIVER='llvmpipe',
               QT_OPENGL_DLL=str(mesa / 'opengl32.dll'), PYTHONNOUSERSITE='1')
    return env


def command_result(result):
    """Keep CLI error JSON: application errors are written to stdout."""
    if result.returncode:
        detail = '\n'.join(value[-5000:] for value in (result.stdout, result.stderr) if value.strip())
        raise RuntimeError(f'Bundled command failed ({result.returncode}): {detail or "no diagnostic output"}')
    return json.loads(result.stdout)


def application_dialog(application, title):
    """Find this process's visible Qt/native dialog, including owned windows."""
    titles = {title, title + ' - BeidPrep Replica'}
    for window in application.windows():
        candidates = [window, *window.descendants(control_type='Window')]
        for candidate in candidates:
            if (candidate.element_info.process_id == application.process
                    and candidate.window_text() in titles and candidate.is_visible()):
                return candidate
    return None


def acknowledge_product_notice(application):
    """Exercise only this application's first-start notice through its UI."""
    notice = application_dialog(application, 'BeidPrep Replica — product notice')
    if notice is not None:
        button = next((item for item in notice.descendants(control_type='Button')
                       if item.window_text() == 'Acknowledge and continue'), None)
        if button is not None and button.is_enabled():
            notice.set_focus()
            button.click_input()
            return True
    return False


def hide_document_parts(request, handle):
    """Hide the model's qualified parts; isolating an empty selection is a no-op."""
    references = []
    offset = 0
    while offset is not None:
        page = request('automation.call', {'handle':handle, 'action':'model.parts',
                                           'arguments':{'offset':offset, 'limit':200}})['result']
        references.extend(item['reference'] for item in page['items'])
        offset = page['next_offset']
    if not references:
        raise RuntimeError('The public model has no parts to hide for the native image check')
    request('automation.call', {'handle':handle, 'action':'view.parts',
                                'arguments':{'mode':'hide', 'parts':references}})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    out = args.output.resolve(); out.mkdir(parents=True, exist_ok=True)
    report = {'scope': __doc__, 'full_product_equivalence': False, 'steps': {}}
    process = window = log = None
    work = Path(os.environ['RUNNER_TEMP']) / 'beidprep-relocated-bundle'
    try:
        if sys.platform != 'win32':
            raise RuntimeError('This workflow requires the real Windows desktop')
        from pywinauto import Application
        from PIL import Image, ImageGrab
        work.mkdir()  # A previous run is preserved, never merged into this one.
        with zipfile.ZipFile(args.archive) as archive:
            archive.extractall(work)
        executable = work / 'BeidPrep-Replica/beidprep-replica.exe'
        manifest = json.loads((executable.parent / 'build-manifest.json').read_text(encoding='utf8'))
        report['bundle'] = {'archive_sha256': digest(args.archive), 'compressed_bytes': args.archive.stat().st_size,
                            'source_commit': manifest['source_commit'], 'packaging_commit': manifest['packaging_commit'],
                            'runtime_bytes': sum(item['bytes'] for item in manifest['files'])}
        internal = executable.parent / '_internal'
        geometry = internal / 'geometry-build'
        geometry_lock = json.loads((geometry / 'source-lock.json').read_text(encoding='utf8'))
        asset_names = runpy.run_path(str(geometry / 'build_assets.py'))['resource_names'](geometry_lock)
        resources = ['geometry-build/' + name for name in asset_names] + [
                     'worker_source/caelab_prep/reconstruction/cad/operation_worker.py',
                     'caelab_prep/reconstruction/native/caelab_reconstruction.dll',
                     'caelab_prep/reconstruction/support/capability_reference.json']
        report['steps']['external_runtime_resources'] = {name:digest(internal / name) for name in resources}
        for patch in [geometry_lock['independent_wrapper'], *geometry_lock.get('independent_runtime_patches', [])]:
            if report['steps']['external_runtime_resources']['geometry-build/' + patch['path']] != patch['sha256']:
                raise ValueError('Bundled geometry patch differs from source-lock: ' + patch['path'])
        mesa = Path(os.environ['BEIDPREP_MESA_DIR'])
        # This temporary renderer belongs only to this disposable runner. It is
        # added after ZIP verification and is not part of the measured bundle.
        # Local DLL resolution makes VTK use the same verified Mesa as Qt.
        for dll in mesa.glob('*.dll'):
            if (executable.parent / dll.name).exists():
                raise ValueError('The runner renderer must not replace a bundle file')
            shutil.copyfile(dll, executable.parent / dll.name)
        env = isolated_environment(executable, mesa)
        def command(*arguments, timeout=90):
            result = subprocess.run([str(executable), *arguments], env=env, cwd=work,
                                    text=True, encoding='utf8', errors='replace', capture_output=True, timeout=timeout)
            return command_result(result)
        probes = {}
        for backend in ('native', 'numerics', 'gmsh', 'vtk', 'hdf5', 'nastran', 'animation', 'spreadsheet'):
            probes[backend] = command('capability-probe', backend)
            if probes[backend]['state'] != 'passed':
                raise RuntimeError(f'Bundled {backend} failed: {probes[backend]}')
        report['steps']['bundled_capabilities'] = probes
        source, receipt = tutorials(work)
        report['steps']['public_input'] = receipt
        deck = source / '12_Fibre_module/deck/test_bar_0000.rad'
        project = work / 'tutorial12.caeprep'
        def launch(path, phase):
            nonlocal process, window, log
            connection = work / f'{phase}-private-connection.json'
            log = (out / f'{phase}-application.log').open('w', encoding='utf8')
            process = subprocess.Popen([str(executable), 'gui', str(path), '--ipc', str(connection),
                                        '--settings-file', str(work / f'{phase}.ini')],
                                       env=env, cwd=work, stdout=log, stderr=subprocess.STDOUT)
            def ready():
                if process.poll() is not None:
                    raise RuntimeError(f'Bundled GUI exited: {process.returncode}')
                return connection.is_file()
            wait_for(ready)
            application = Application(backend='uia').connect(process=process.pid)
            def main_window():
                acknowledge_product_notice(application)
                for candidate in application.windows():
                    for combo in candidate.descendants(control_type='ComboBox'):
                        if combo.selected_text() == 'Keep local':
                            return candidate, combo
            window, read = wait_for(main_window)
            window.set_focus(); window.maximize()
            read.select('Full values and pictures')
            def request(method, params=None):
                return command('live', '--connection', str(connection), '--method', method,
                               '--params', json.dumps(params or {}))
            def document_ready():
                acknowledge_product_notice(application)
                value = request('document.describe')
                owner = value.get('owner', {})
                return value if 'document' in value and not owner.get('modal') and not owner.get('busy') else None
            description = wait_for(document_ready)
            assert description['document']['element_count'] == 6080, description
            assert description['document']['node_count'] > 6000, description
            handle = description['handle']
            request('automation.call', {'handle':handle, 'action':'view.camera', 'arguments':{'view':'isometric'}})
            capture = request('automation.call', {'handle':handle, 'action':'view.capture', 'arguments':{}})['result']
            assert capture['qt_platform'] == 'windows' and 'Win32' in capture['renderer'], capture
            assert capture['framebuffer_range'][1] > capture['framebuffer_range'][0]
            raw = base64.b64decode(capture.pop('data'), validate=True)
            image = Image.open(io.BytesIO(raw)); image.load()
            assert image.size == (capture['width'], capture['height'])
            assert min(image.size) > 100 and image.convert('RGB').getcolors(32) is None
            (out / f'{phase}-viewport.png').write_bytes(raw)
            # A gradient and axes alone are not evidence of visible model data.
            hide_document_parts(request, handle)
            hidden = request('automation.call', {'handle':handle, 'action':'view.capture', 'arguments':{}})['result']
            assert hidden['framebuffer_rgb_sha256'] != capture['framebuffer_rgb_sha256'], 'The native image did not contain visible model geometry'
            request('automation.call', {'handle':handle, 'action':'view.parts', 'arguments':{'mode':'all'}})
            capture['hide_all_changes_native_pixels'] = True
            ImageGrab.grab(all_screens=True).save(out / f'{phase}-desktop.png', optimize=True)
            report['steps'][phase] = {'document':description['document'], 'capture':capture}
            return application, request
        application, request = launch(deck, 'public-deck')
        window.menu_select('Tools->CAD and meshing runtime setup…')
        setup = wait_for(lambda: application_dialog(application, 'CAD and meshing runtime setup'))
        assert any(item.window_text() == 'Download and install selected runtime'
                   for item in setup.descendants(control_type='Button'))
        ImageGrab.grab(all_screens=True).save(out / 'runtime-setup-desktop.png', optimize=True)
        report['steps']['runtime_setup'] = {'opened_from_tools':True, 'installer_button_present':True,
                                            'external_cad_netgen_installation_exercised':False}
        setup.close()
        window.set_focus(); window.menu_select('Help->Capabilities and runtime status…')
        capabilities = wait_for(lambda: application_dialog(application, 'BeidPrep Replica — capabilities and runtimes'))
        ImageGrab.grab(all_screens=True).save(out / 'capabilities-desktop.png', optimize=True)
        report['steps']['capabilities_dialog'] = {'opened_from_help':True}
        capabilities.close()
        # Save through the actual native file dialog; IPC remains read-only.
        window.set_focus()
        window.type_keys('^+s')
        dialog = wait_for(lambda: application_dialog(application, 'Save BeidPrep Replica project'))
        dialog.set_focus(); dialog.type_keys('%n')
        from pywinauto.keyboard import send_keys
        send_keys('^a'); send_keys(str(project), with_spaces=True, pause=.01); send_keys('{ENTER}')
        wait_for(lambda: project.is_file() and zipfile.is_zipfile(project))
        wait_for(lambda: not request('document.describe')['owner']['busy'])
        with zipfile.ZipFile(project) as saved:
            saved_manifest=json.loads(saved.read('manifest.json'))
            for resource in saved_manifest['resources']:
                assert saved.read(resource['raw_member']) == (deck.parent / resource['logical_path']).read_bytes()
        report['steps']['native_save_dialog'] = {'project_bytes':project.stat().st_size, 'sha256':digest(project),
                                               'native_source_bytes_equal':True, 'source_files':len(saved_manifest['resources'])}
        window.close(); process.wait(timeout=30); log.close(); log=None
        assert process.returncode == 0
        # Prove reopening the saved document does not borrow original deck data.
        shutil.rmtree(source)
        application, request = launch(project, 'archive-reopen')
        before=report['steps']['public-deck']['document']; after=report['steps']['archive-reopen']['document']
        assert (before['node_count'],before['element_count']) == (after['node_count'],after['element_count'])
        window.close(); process.wait(timeout=30); log.close(); log=None
        assert process.returncode == 0
        report.update(status='passed_windows_bundle_workflow', source_deleted_before_reopen=True)
        return 0
    except Exception as exc:
        report.update(status='failed', error=str(exc), traceback=traceback.format_exc())
        traceback.print_exc()
        try:
            from PIL import ImageGrab
            ImageGrab.grab(all_screens=True).save(out / 'failure-desktop.png')
            if window:
                report['visible_controls']=[{'type':item.element_info.control_type,'name':item.window_text()}
                                            for item in window.descendants()][:150]
        except Exception:
            pass
        return 1
    finally:
        if process and process.poll() is None:
            process.terminate()
            try: process.wait(timeout=10)
            except subprocess.TimeoutExpired: process.kill(); process.wait(timeout=10)
        if log: log.close()
        write_json(out / 'result.json', report)


if __name__ == '__main__':
    raise SystemExit(main())
