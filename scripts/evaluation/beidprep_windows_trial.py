"""Observe the unmodified public BeidPrep 2.0.1-beta through its normal Windows UI.

The normal installer and application run with the machine's actual date. No
credentials, licence material, protected modules or expiry checks are altered.
Only observations are uploaded; installed binaries and public models stay in TEMP.
"""
from __future__ import annotations
import contextlib
import hashlib
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import traceback

from windows_public_inputs import (APPLICATION_SHA256, INSTALLER_SHA256, INSTALLER_URL,
                                   digest, download, mesh_inventory, tutorials, write_json)

OUT = Path('evaluation-output/original').resolve()
RESULT = {'application': 'BeidPrep 2.0.1-beta', 'steps': {}, 'full_product_equivalence': False,
          'credentials_entered': False, 'system_clock_changed': False,
          'scope': 'Normal public application launch, full Tutorial12 native model import, project save/reopen/native export, and normal three-curve Fibre calibration/full-part mapping.'}
PIDS = set()


def log(message):
    print(message, flush=True)
    with (OUT / 'trial.log').open('a', encoding='utf-8') as stream:
        stream.write(str(message) + '\n')


def owned_windows(backend='uia'):
    from pywinauto import Desktop
    import psutil
    for pid in list(PIDS):
        with contextlib.suppress(psutil.Error):
            PIDS.update(p.pid for p in psutil.Process(pid).children(recursive=True))
    return [w for w in Desktop(backend=backend).windows(visible_only=True) if w.process_id() in PIDS]


def ui_windows():
    """Qt exposes owned modal dialogs below its main UIA window, not always at Desktop level."""
    result = {}
    for top in owned_windows():
        for window in [top, *top.descendants(control_type='Window')]:
            if window.is_visible():
                key = window.handle or tuple(window.element_info.runtime_id)
                result[key] = window
    return list(result.values())


def accept_standard_onboarding(main):
    dialogs = [w for w in ui_windows() if w.window_text() == 'BeidPrep -- before you start']
    if dialogs:
        if len(dialogs) != 1:
            raise RuntimeError('Ambiguous first-run onboarding window')
        dialog = dialogs[0]
        text = next((c.window_text() for c in dialog.descendants(control_type='Text')
                     if c.window_text().startswith('BEIDPREP END-USER LICENCE AGREEMENT')), '')
        if not text:
            raise RuntimeError('Expected public first-run licence agreement was not displayed')
        snapshot('01a-standard-onboarding', dialog)
        click_observed(r'I accept', scope=dialog)
        RESULT['steps']['normal_onboarding'] = {
            'status':'accepted_displayed_standard_terms',
            'licence_text_sha256':hashlib.sha256(text.encode()).hexdigest(),
            'credentials_supplied':False, 'licence_or_clock_modified':False,
        }
    deadline = time.monotonic() + 15
    while not main.is_enabled() and time.monotonic() < deadline:
        time.sleep(.2)
    if not main.is_enabled():
        snapshot('startup-modal-unresolved', main)
        raise RuntimeError('An unhandled normal startup dialog still disables the main window')


def snapshot(name, main=None):
    observations = []
    for window in owned_windows():
        entry = {'title': window.window_text(), 'class': window.class_name(), 'pid': window.process_id(),
                 'rectangle': str(window.rectangle()), 'controls': []}
        with contextlib.suppress(Exception):
            for child in window.descendants()[:1500]:
                entry['controls'].append({'name': child.window_text(), 'type': child.element_info.control_type,
                    'class': child.class_name(), 'visible': child.is_visible(), 'enabled': child.is_enabled(),
                    'automation_id': getattr(child.element_info, 'automation_id', ''),
                    'runtime_id': child.element_info.runtime_id,
                    'rectangle': str(child.rectangle()), 'parent_name': child.parent().window_text()[:160]})
        observations.append(entry)
    write_json(OUT / (name + '-controls.json'), observations)
    if main is None:
        windows = owned_windows('win32')
        main = max(windows, key=lambda w: w.rectangle().width()*w.rectangle().height()) if windows else None
    if main:
        with contextlib.suppress(Exception):
            image = main.capture_as_image()
            image.thumbnail((1440, 1000))
            image.save(OUT / (name + '.png'), optimize=True)
    write_json(OUT / 'result.json', RESULT)
    return observations


def controls(kind=None, scope=None):
    found = {}
    for window in ([scope] if scope is not None else owned_windows()):
        with contextlib.suppress(Exception):
            for control in window.descendants(control_type=kind):
                if control.is_visible() and control.is_enabled():
                    # Qt popup children appear both under Desktop and under the
                    # application tree. They are one native UIA element.
                    found[tuple(control.element_info.runtime_id)] = control
    return list(found.values())


def click_observed(pattern, kind='Button', *, required=True, scope=None):
    matches = [c for c in controls(kind, scope) if re.fullmatch(pattern, c.window_text().replace('&', '').strip(), re.I)]
    if len(matches) != 1:
        if required:
            raise RuntimeError(f'Expected one visible {kind} matching {pattern!r}; found {len(matches)}')
        return False
    try:
        matches[0].invoke()
    except Exception:
        matches[0].click_input()
    return True


def find_main(timeout=120):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        matches = [w for w in owned_windows('win32')
                   if 'beidprep' in w.window_text().lower()
                   and w.class_name().lower().startswith('qt')
                   and w.rectangle().width() > 600 and w.rectangle().height() > 400]
        if matches:
            main = max(matches, key=lambda w: w.rectangle().width() * w.rectangle().height())
            # The PyInstaller splash is also a large BeidPrep-titled window.
            # Only a real Qt window with accessible application controls counts.
            from pywinauto import Desktop
            qt = Desktop(backend='uia').window(handle=main.handle).wrapper_object()
            if not qt.descendants(control_type='Button') and not qt.descendants(control_type='MenuBar'):
                time.sleep(.5)
                continue
            return main
        time.sleep(.5)
    raise RuntimeError('The normal application did not expose a main window; inspect recorded startup UI/logs')


def fill_file_dialog(main, filename, *, timeout=12):
    from pywinauto import keyboard
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for window in ui_windows():
            if window.handle == main.handle:
                continue
            edits = [e for e in window.descendants(control_type='Edit') if e.is_visible() and e.is_enabled()]
            named = [e for e in edits if 'file name' in e.window_text().lower()
                     or getattr(e.element_info, 'automation_id', '') in {'1148', 'fileNameEdit'}]
            # Standard Windows and Qt file dialogs expose this labelled edit.
            if len(named) == 1:
                named[0].set_edit_text(str(filename))
                named[0].set_focus()
                keyboard.send_keys('{ENTER}')
                return
            if window.class_name() == '#32770' and any(e.window_text() == 'File name:' for e in window.descendants()):
                window.set_focus()
                keyboard.send_keys('%n^a')
                keyboard.send_keys(str(filename), with_spaces=True, pause=.005)
                keyboard.send_keys('{ENTER}')
                return
        time.sleep(.2)
    snapshot('file-dialog-unresolved', main)
    raise RuntimeError('No unambiguous file-name control appeared; no blind confirmation was sent')


def wait_file(path, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.is_file() and path.stat().st_size:
            return
        time.sleep(.2)
    raise RuntimeError(f'Expected saved file did not appear: {path.name}')


def import_model(main, source):
    deadline = time.monotonic() + 15
    next_attempt = 0
    attempts = 0
    dialogs = []
    while time.monotonic() < deadline:
        dialogs = [w for w in ui_windows() if w.handle != main.handle and 'import' in w.window_text().lower()]
        if dialogs:
            break
        if attempts < 2 and time.monotonic() >= next_attempt and main.is_enabled():
            # A fresh Qt startup can still be finishing activation after its
            # onboarding closes. Retry only while no Import dialog exists.
            main.set_focus()
            time.sleep(.3)
            main.type_keys('^i', set_foreground=False)
            attempts += 1
            next_attempt = time.monotonic() + 3
        time.sleep(.2)
    snapshot('02-import-dialog', main)
    if len(dialogs) != 1:
        raise RuntimeError('Import Model did not expose one owned dialog')
    import_dialog = dialogs[0]
    click_observed(r'Browse(?:\.{3}|…)?', scope=import_dialog)
    fill_file_dialog(main, source)
    time.sleep(.5)
    # These controls are documented in the public v2.0.1 manual, section4.4/R4.1.
    radios = [c for c in controls('RadioButton', import_dialog) if c.window_text().lower().startswith('new project')]
    if len(radios) == 1:
        with contextlib.suppress(Exception): radios[0].select()
    click_observed(r'(?:Import|Import Model|OK)', scope=import_dialog)
    time.sleep(5)
    snapshot('03-tutorial12-imported', main)


def export_model(main, base):
    main.set_focus(); main.type_keys('^e', set_foreground=True)
    time.sleep(1)
    snapshot('04-export-dialog', main)
    # A validation warning is evidence, not permission to ignore a broken deck.
    names = [c.window_text().lower() for c in controls()]
    if any('export anyway' in text or 'model is not complete' in text for text in names):
        raise RuntimeError('The original export validator blocked or warned on the public deck; observation preserved')
    fill_file_dialog(main, base)
    target = base.with_name(base.name + '_0000.rad')
    wait_file(target)
    return target


def fibre_controls(kind=None):
    return [c for c in controls(kind)
            if c.element_info.automation_id.startswith('QApplication.fibre_panel.')]


def reveal_fibre_control(control):
    """Scroll the real clipped Qt form before using an actual input click."""
    from pywinauto import mouse
    viewports = [c for c in fibre_controls('Group') if c.element_info.automation_id ==
                 'QApplication.fibre_panel.QScrollArea.qt_scrollarea_viewport']
    if not viewports:
        return
    viewport = viewports[0]
    bars = [c for c in fibre_controls('ScrollBar') if c.element_info.automation_id ==
            'QApplication.fibre_panel.QScrollArea.qt_scrollarea_vcontainer.QScrollBar']
    for _ in range(20):
        target, bounds = control.rectangle(), viewport.rectangle()
        if target.top >= bounds.top + 3 and target.bottom <= bounds.bottom - 3:
            return
        delta = (target.top + target.bottom - bounds.top - bounds.bottom) / 2
        try:
            value = bars[0].iface_range_value
            value.SetValue(max(value.CurrentMinimum, min(value.CurrentMaximum, value.CurrentValue + delta)))
        except Exception:
            mouse.scroll(coords=(bounds.right - 25, (bounds.top + bounds.bottom) // 2),
                         wheel_dist=-3 if delta > 0 else 3)
        time.sleep(.15)
    raise RuntimeError('Could not reveal the requested Fibre input inside its actual scroll viewport')


def fibre_row_control(label_pattern, kind):
    labels = [c for c in fibre_controls('Text')
              if re.search(label_pattern, c.window_text().split('\n')[0], re.I)]
    matches = []
    for label in labels:
        left = label.rectangle()
        for control in fibre_controls(kind):
            right = control.rectangle()
            if right.left >= left.right - 4 and abs((right.top + right.bottom - left.top - left.bottom) / 2) <= max(18, left.height()/2):
                matches.append(control)
    if len(matches) != 1:
        raise RuntimeError(f'Expected one {kind} beside {label_pattern!r}; found {len(matches)}')
    return matches[0]


def select_fibre_combo(main, label, choice_pattern, name):
    combo = fibre_row_control(label, 'ComboBox')
    reveal_fibre_control(combo)
    combo.click_input()
    time.sleep(.25)
    snapshot('12-choice-' + name, main)
    choices = []
    for kind in ('ListItem', 'DataItem', 'Text'):
        choices = [c for c in controls(kind) if re.search(choice_pattern, c.window_text(), re.I)]
        if choices:
            break
    if len(choices) != 1:
        raise RuntimeError(f'Expected one visible choice for {label!r}: {choice_pattern!r}; found {len(choices)}')
    chosen = choices[0].window_text()
    choices[0].click_input()
    time.sleep(.2)
    RESULT['steps'].setdefault('fibre_input_choices', {})[name] = chosen


def expand_fibre_section(suffix):
    sections = [c for c in fibre_controls('Button') if c.element_info.automation_id.endswith('.' + suffix)]
    for section in sections:
        if any(c.window_text() == '[+]' for c in section.descendants(control_type='Text')):
            reveal_fibre_control(section)
            section.click_input()
            time.sleep(.2)


def load_fibre_file(main, label, path, name):
    button = fibre_row_control(label, 'Button')
    reveal_fibre_control(button)
    button.click_input()
    fill_file_dialog(main, path)
    time.sleep(.5)
    snapshot('13-loaded-' + name, main)


def wait_fibre_button(pattern, *, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        found = [c for c in fibre_controls('Button') if re.fullmatch(pattern, c.window_text(), re.I)]
        if len(found) == 1:
            return found[0]
        time.sleep(.3)
    raise RuntimeError(f'The original Fibre operation did not enable {pattern!r}')


def observe_fibre_inputs(main, root):
    """Run the public three-curve calibration and full specimen mapping through UI."""
    main.set_focus()
    click_observed(r'Model', kind='MenuItem')
    time.sleep(.5)
    snapshot('07-model-menu', main)
    # This ribbon tile has a separate QLabel and an unnamed covering QPushButton.
    # The actual UIA observation exposes its stable Qt object name.
    tiles = [c for c in controls('Button')
             if c.element_info.automation_id.endswith('.fibre_model_tile.QPushButton')]
    if len(tiles) != 1:
        raise RuntimeError(f'Expected one observed Fibre ribbon tile; found {len(tiles)}')
    tiles[0].click_input()
    time.sleep(1)
    snapshot('08-fibre-part', main)
    # The public Tutorial12 deck labels its one solid specimen "test bar".
    cells = [c for c in controls() if c.element_info.control_type in {'DataItem', 'Text', 'ListItem'}
             and c.window_text().strip().lower() == 'test bar']
    if len(cells) != 1:
        raise RuntimeError(f'Fibre panel did not expose one public test bar row: {len(cells)}')
    cells[0].click_input()
    time.sleep(.3)
    snapshot('08a-fibre-selected-part', main)
    click_observed(r'Next: Material')
    time.sleep(.5)
    snapshot('09-fibre-material', main)
    pattern = r'Calibrate a new material'
    if not click_observed(pattern, kind='RadioButton', required=False):
        click_observed(pattern, kind='Button')
    time.sleep(.5)
    snapshot('10-fibre-calibration-inputs', main)
    for label, choice, name in (
        (r'^Matrix$', r'\bPA6\b', 'matrix'),
        (r'^Fibre$', r'^glass \(short\)$', 'fibre'),
        (r'^Fibre content', r'^50(?:\s*(?:wt\s*)?%)?$', 'weight'),
        (r'^Moisture state', r'^dry', 'moisture'),
        (r'^Specimen type', r'plate', 'specimen'),
        (r'^Strain measurement', r'extensometer', 'measurement'),
        (r'^Strain in the files', r'^(?:percent|%)', 'strain_unit'),
        (r'^Stress.strain in the files', r'^engineering', 'stress_measure'),
    ):
        select_fibre_combo(main, label, choice, name)
    temperature = fibre_row_control(r'^Test temperature', 'Edit')
    reveal_fibre_control(temperature)
    temperature.set_edit_text('23')
    load_fibre_file(main, r'^0° curve', root / 'curves/PA6_GF50_00deg.csv', 'curve-00')
    expand_fibre_section('fold_rec')
    load_fibre_file(main, r'^45° curve', root / 'curves/PA6_GF50_45deg.csv', 'curve-45')
    load_fibre_file(main, r'^90° curve', root / 'curves/PA6_GF50_90deg.csv', 'curve-90')
    snapshot('14-calibration-ready', main)
    calibrate = wait_fibre_button(r'Calibrate and add to library', timeout=10)
    reveal_fibre_control(calibrate)
    started = time.monotonic()
    calibrate.click_input()
    next_step = wait_fibre_button(r'Next: Orientation', timeout=120)
    RESULT['steps']['fibre_calibration'] = {'status':'completed_through_normal_ui',
        'elapsed_s':time.monotonic()-started, 'curves_degrees':[0,45,90],
        'displayed_results':[c.window_text() for c in fibre_controls('Text')
                             if '.card.' in c.element_info.automation_id]}
    snapshot('15-calibrated-material', main)
    next_step.click_input()
    time.sleep(.5)
    snapshot('16-orientation-inputs', main)
    load_fibre_file(main, r'^(?:Moldflow )?mesh|^Patran', root / 'moldflow/plate_mesh.pat', 'pat')
    load_fibre_file(main, r'^(?:Fibre )?orientation(?: result)?', root / 'moldflow/orientation_4009.xml', 'xml')
    expand_fibre_section('fold_rec')
    expand_fibre_section('fold_opt')
    load_fibre_file(main, r'^Weld.line', root / 'moldflow/weld_lines_1722.nod', 'weld')
    mapping = wait_fibre_button(r'Map onto this part', timeout=10)
    reveal_fibre_control(mapping)
    started = time.monotonic()
    mapping.click_input()
    next_step = wait_fibre_button(r'Next: Export(?: for solver)?', timeout=180)
    RESULT['steps']['fibre_mapping'] = {'status':'completed_through_normal_ui',
        'elapsed_s':time.monotonic()-started, 'public_target_solids':6080,
        'displayed_results':[c.window_text() for c in fibre_controls('Text')]}
    snapshot('17-mapped-fibre', main)
    next_step.click_input()
    time.sleep(.5)
    snapshot('18-fibre-export-controls', main)
    RESULT['steps']['fibre_export'] = {'status':'controls_observed_export_not_yet_run'}


def close_application(main, process):
    """Close normally before testing a fresh launch; force-stop is cleanup only."""
    main.post_message(0x0010)  # WM_CLOSE uses the application's ordinary close handler.
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if not owned_windows('win32'):
            process.wait(timeout=10)
            PIDS.clear()
            RESULT['steps']['normal_close'] = {'status':'passed'}
            return
        time.sleep(.2)
    snapshot('normal-close-unresolved', main)
    raise RuntimeError('The normal application close did not finish; observation preserved')


def stop(process):
    owned_windows()  # Refresh ordinary child-process ownership before shutdown.
    for pid in sorted(PIDS, reverse=True):
        with contextlib.suppress(Exception):
            subprocess.run(['taskkill', '/PID', str(pid), '/T', '/F'], capture_output=True, timeout=15)
    PIDS.clear()


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='backslashreplace')
    if sys.platform != 'win32':
        raise RuntimeError('Original GUI observation requires a real Windows runner')
    OUT.mkdir(parents=True, exist_ok=True)
    work = Path(os.environ['RUNNER_TEMP']) / 'beidprep-original-trial'
    work.mkdir(parents=True, exist_ok=True)
    RESULT['observed_utc'] = datetime.now(timezone.utc).isoformat()
    process = None
    try:
        installer = work / 'BeidPrep_2.0.1-beta_Setup.exe'
        RESULT['steps']['download'] = download(INSTALLER_URL, installer, INSTALLER_SHA256)
        appdir = work / 'installed'
        install = subprocess.run([str(installer), '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/SP-',
            '/TASKS=', f'/DIR={appdir}', f'/LOG={OUT / "installer.log"}'], timeout=180, capture_output=True, text=True)
        RESULT['steps']['install'] = {'returncode': install.returncode, 'method': 'normal Inno Setup silent installation'}
        if install.returncode != 0:
            raise RuntimeError(f'Normal installer exited {install.returncode}')
        matches = list(appdir.rglob('BeidPrep_2.0.1-beta.exe'))
        if len(matches) != 1 or digest(matches[0]) != APPLICATION_SHA256:
            raise RuntimeError('Installed application is absent or differs from the inspected public2.0.1-beta build')
        executable = matches[0]
        mesa = Path(os.environ['BEIDPREP_MESA_DIR'])
        # Normal per-application graphics-driver deployment, never a binary patch.
        for dll in mesa.glob('*.dll'):
            target = executable.parent / dll.name
            if not target.exists(): shutil.copy2(dll, target)
        env = {k: v for k, v in os.environ.items()
               if not k.upper().startswith(('ACTIONS_', 'GITHUB_', 'RUNNER_'))
               and k.upper() not in {'GH_TOKEN', 'GITHUB_TOKEN', 'CI_TOKEN', 'CI_JOB_TOKEN'}}
        env.update(GALLIUM_DRIVER='llvmpipe', LIBGL_ALWAYS_SOFTWARE='true', QT_OPENGL='software',
                   QT_OPENGL_DLL=str(executable.parent / 'opengl32.dll'))
        tutorial_root, receipt = tutorials(work)
        source = tutorial_root / '12_Fibre_module/deck/test_bar_0000.rad'
        expected = mesh_inventory(source)
        assert expected['solids']['count'] == 6080
        RESULT['steps']['public_model'] = {'archive': receipt, 'inventory': expected}
        stream = (OUT / 'application.log').open('w', encoding='utf-8')
        with stream:
            process = subprocess.Popen([str(executable)], cwd=executable.parent, env=env, stdout=stream, stderr=subprocess.STDOUT)
            PIDS.add(process.pid)
            window = find_main()
            RESULT['steps']['launch'] = {'status': 'passed', 'title': window.window_text(), 'class': window.class_name(), 'sha256': digest(executable)}
            snapshot('01-launched', window)
            accept_standard_onboarding(window)
            import_model(window, source)
            target = export_model(window, work / 'observed_tutorial')
            inventory = mesh_inventory(target)
            assert inventory == expected, 'Original native export changed node/solid/shell inventory or data'
            RESULT['steps']['native_export'] = {'status': 'passed', 'sha256': digest(target), 'inventory': inventory}
            window.set_focus(); window.type_keys('^+s', set_foreground=True)
            saved = work / 'observed_tutorial.beid'
            fill_file_dialog(window, saved); wait_file(saved)
            RESULT['steps']['save_project'] = {'status': 'passed', 'bytes': saved.stat().st_size, 'sha256': digest(saved)}
            snapshot('05-saved-project', window)
            close_application(window, process)
            process = subprocess.Popen([str(executable)], cwd=executable.parent, env=env, stdout=stream, stderr=subprocess.STDOUT)
            PIDS.add(process.pid); window = find_main()
            accept_standard_onboarding(window)
            window.set_focus(); window.type_keys('^o', set_foreground=True)
            fill_file_dialog(window, saved); time.sleep(5)
            reopened = export_model(window, work / 'reopened_tutorial')
            assert mesh_inventory(reopened) == expected
            RESULT['steps']['reopen_export'] = {'status': 'passed', 'inventory': mesh_inventory(reopened), 'sha256': digest(reopened)}
            snapshot('06-reopened-project', window)
            # Tutorial12 starts from Open on its native Starter. A new imported
            # project / reopened .beid retains no saved native-deck identity in
            # the original Fibre panel, which requires that identity for its sidecar.
            window.set_focus(); window.type_keys('^o', set_foreground=True)
            fill_file_dialog(window, source); time.sleep(5)
            snapshot('06a-opened-native-for-fibre', window)
            observe_fibre_inputs(window, tutorial_root / '12_Fibre_module')
        RESULT['status'] = 'passed_document_calibration_mapping_export_pending'
        return 0
    except Exception as exc:
        RESULT.update(status='incomplete', error=str(exc))
        log(traceback.format_exc()); snapshot('failed-observation')
        return 1
    finally:
        stop(process)
        write_json(OUT / 'result.json', RESULT)
        log(RESULT)


if __name__ == '__main__':
    raise SystemExit(main())
