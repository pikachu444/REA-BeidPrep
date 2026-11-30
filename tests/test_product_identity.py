"""Coexistence checks use disposable settings/data and an isolated child process."""

import importlib.metadata
import json
import os
from pathlib import Path
import subprocess
import sys
import types

import pytest

from beidprep_replica_bootstrap import assert_isolated_runtime
from caelab_prep.product_identity import settings_application


@pytest.mark.parametrize(
    "name", ["caelab-prep", "CAELAB_PREP", "caelab.prep", "caelab__prep"]
)
def test_shared_namespace_distribution_is_rejected_before_app_import(name):
    foreign = types.SimpleNamespace(
        metadata={"Name": name}, locate_file=lambda _: "/original/environment"
    )
    with pytest.raises(RuntimeError, match="dedicated.*No existing environment"):
        assert_isolated_runtime([foreign])
    assert_isolated_runtime(
        [types.SimpleNamespace(metadata={"Name": "beidprep-replica"})]
    )


@pytest.mark.parametrize(
    "metadata_text",
    [
        "Name: caelab-prep\nVersion: 0.1.0\n",
        "Version: 0.1.0\n",
        "Name: \n",
        "Name: unrelated\n",
        None,
    ],
)
def test_real_metadata_guard_stops_before_foreign_namespace_import(
    tmp_path, metadata_text
):
    import shutil
    import venv

    environment = tmp_path / "isolated"
    venv.EnvBuilder(with_pip=False).create(environment)
    python = environment / (
        "Scripts/python.exe" if sys.platform == "win32" else "bin/python"
    )
    site = Path(
        subprocess.check_output(
            [
                str(python),
                "-I",
                "-c",
                "import sysconfig;print(sysconfig.get_path('purelib'))",
            ],
            text=True,
        ).strip()
    )
    from beidprep_replica_bootstrap import __file__ as bootstrap_source

    shutil.copyfile(bootstrap_source, site / "beidprep_replica_bootstrap.py")
    metadata = site / "caelab_prep-0.1.0.dist-info"
    metadata.mkdir()
    if metadata_text is not None:
        (metadata / "METADATA").write_text(metadata_text)
    foreign = site / "caelab_prep"
    foreign.mkdir()
    marker = tmp_path / "imported"
    (foreign / "__init__.py").write_text(
        f"from pathlib import Path\nPath({str(marker)!r}).write_text('wrong app')\n"
    )
    before = {p: p.read_bytes() for p in site.rglob("*") if p.is_file()}
    result = subprocess.run(
        [str(python), "-I", "-B", "-m", "beidprep_replica_bootstrap", "--help"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 2 and (
        "separate caelab-prep distribution" in result.stderr
        or "metadata is incomplete" in result.stderr
    )
    assert not marker.exists()
    assert before == {p: p.read_bytes() for p in site.rglob("*") if p.is_file()}


def test_unique_console_ignores_foreign_pythonpath(tmp_path):
    distribution = importlib.metadata.distribution("beidprep-replica")
    (entry,) = [e for e in distribution.entry_points if e.group == "console_scripts"]
    assert (entry.name, entry.value) == (
        "beidprep-replica",
        "beidprep_replica_bootstrap:entrypoint",
    )
    marker = tmp_path / "foreign-imported"
    foreign = tmp_path / "foreign" / "caelab_prep"
    foreign.mkdir(parents=True)
    (foreign / "__init__.py").write_text(
        f"from pathlib import Path\nPath({str(marker)!r}).write_text('wrong app')\nraise RuntimeError('foreign namespace imported')\n"
    )
    result = subprocess.run(
        [sys.executable, "-m", "beidprep_replica_bootstrap", "--help"],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(foreign.parent)},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "usage: beidprep-replica" in result.stdout
    assert not marker.exists()


def test_descendant_python_does_not_reintroduce_ambient_path_or_cwd(tmp_path):
    foreign = tmp_path / "caelab_prep"
    foreign.mkdir()
    marker = tmp_path / "foreign-imported"
    (foreign / "__init__.py").write_text(
        f"from pathlib import Path\nPath({str(marker)!r}).write_text('wrong app')\n"
    )
    code = """
import os,subprocess,sys
from beidprep_replica_bootstrap import isolate_child_environment
isolate_child_environment()
assert all(name not in os.environ for name in ['PYTHONPATH','PYTHONHOME','PYTHONUSERBASE'])
subprocess.run([sys.executable,'-c','from caelab_prep.product_identity import PRODUCT_SLUG;assert PRODUCT_SLUG=="beidprep-replica"'],check=True)
"""
    result = subprocess.run(
        [sys.executable, "-I", "-c", code],
        cwd=tmp_path,
        env={
            **os.environ,
            "PYTHONPATH": str(tmp_path),
            "PYTHONHOME": str(tmp_path),
            "PYTHONUSERBASE": str(tmp_path),
        },
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert not marker.exists()


def test_import_origin_is_checked_before_foreign_namespace_initialization(tmp_path):
    foreign = tmp_path / "caelab_prep"
    foreign.mkdir()
    marker = tmp_path / "foreign-imported"
    (foreign / "__init__.py").write_text(
        f"from pathlib import Path\nPath({str(marker)!r}).write_text('wrong app')\n"
    )
    code = "import sys;from beidprep_replica_bootstrap import main;sys.path.insert(0,sys.argv[1]);raise SystemExit(main(['--help']))"
    result = subprocess.run(
        [sys.executable, "-I", "-c", code, str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert (
        result.returncode == 2
        and "outside this BeidPrep Replica installation" in result.stderr
    )
    assert not marker.exists()


def test_qt_settings_and_default_data_do_not_read_or_modify_original(tmp_path):
    pytest.importorskip("PySide6")
    code = r"""
import json, sys
from pathlib import Path
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QMainWindow
from caelab_prep.product_identity import configure_application,product_settings,data_directory,temporary_directory
from caelab_prep.ui.reconstruction_runtime import RuntimeDialog
from caelab_prep.ui.reconstruction_runner import RunnerDialog
app=QApplication([])
app.setOrganizationName('CAELab');app.setApplicationName('CAELab Prep')
old=[QSettings('CAELab',name) for name in ['Prep','Prep-abaqus','ComponentGallery','Reconstruction','BeidPrepReplica','']]
for s in old:s.setValue('collision-sentinel','original');s.setValue('solver/solver_root','original-runtime');s.sync()
before={s.fileName():Path(s.fileName()).read_bytes() for s in old}
original_data=Path(sys.argv[1])/'CAELab'/'solvers';original_data.mkdir(parents=True);(original_data/'sentinel').write_bytes(b'original solver')
paths=[]
for role in ['main','gallery','cad','runtime']:
 for profile in [None,'abaqus'] if role in ['main','gallery'] else [None]:
  s=product_settings(role,profile);assert not s.fallbacksEnabled();assert s.value('collision-sentinel') is None
  assert s.value('solver/solver_root') is None;s.setValue('replica','new');s.sync();paths.append(s.fileName())
assert len(paths)==len(set(paths)) and set(paths).isdisjoint(before)
expected=Path(sys.argv[1])/'CAELab'/'BeidPrepReplica'
assert data_directory()==expected
configure_application(app);assert data_directory()==expected
assert app.applicationName()=='BeidPrep Replica' and app.desktopFileName()=='beidprep-replica'
runtime=RuntimeDialog();runner=RunnerDialog()
assert Path(runtime.destination.text())==expected/'solvers'
assert not runtime.existing.text()
assert Path(runner.run_root.text())==expected/'runs'
assert runtime.settings.fileName()==runner.settings.fileName()
from caelab_prep.application import PrepSession
from caelab_prep.ui.reconstruction_fibre import FibreDialog
host=QMainWindow();host.session=PrepSession();host.session.new_document('Identity test',{'mass':'Mg','length':'mm','time':'s'})
fibre=FibreDialog(host,enable_preview=False)
assert fibre.library.directory==expected/'fibre-materials'
explicit=FibreDialog(host,enable_preview=False,library_directory=Path(sys.argv[1])/'explicit-library')
assert explicit.library.directory==Path(sys.argv[1])/'explicit-library'
fibre.close();explicit.close();host.close()
assert temporary_directory('cad-sources').parts[-2:]==('beidprep-replica','cad-sources')
assert before=={path:Path(path).read_bytes() for path in before}
assert (original_data/'sentinel').read_bytes()==b'original solver'
runtime.close();runner.close()
print(json.dumps({'settings':paths,'data':str(expected)}))
"""
    data = tmp_path / "data"
    env = {
        **os.environ,
        "QT_QPA_PLATFORM": "offscreen",
        "XDG_CONFIG_HOME": str(tmp_path / "config"),
        "XDG_DATA_HOME": str(data),
    }
    # QSettings NativeFormat is a registry on Windows. Do not write user registry
    # test data there; that platform has a separate actual installation acceptance.
    if sys.platform == "win32":
        pytest.skip("Disposable XDG settings/data test runs on Linux")
    result = subprocess.run(
        [sys.executable, "-I", "-c", code, str(data)],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout)["data"].endswith("CAELab/BeidPrepReplica")


def test_original_theme_environment_does_not_change_replica(monkeypatch):
    pytest.importorskip("PySide6")
    from caelab_prep.ui.main_window import _resolve_theme_mode, _resolve_ui_language

    monkeypatch.delenv("BEIDPREP_REPLICA_THEME_MODE", raising=False)
    monkeypatch.delenv("BEIDPREP_REPLICA_UI_LANGUAGE", raising=False)
    monkeypatch.setenv("CAELAB_THEME_MODE", "dark")
    monkeypatch.setenv("CAELAB_UI_LANGUAGE", "ko")
    assert (_resolve_theme_mode(None), _resolve_ui_language(None)) == ("light", "en")
    monkeypatch.setenv("BEIDPREP_REPLICA_THEME_MODE", "dark")
    monkeypatch.setenv("BEIDPREP_REPLICA_UI_LANGUAGE", "ko")
    assert (_resolve_theme_mode(None), _resolve_ui_language(None)) == ("dark", "ko")


def test_settings_scope_cannot_escape_to_another_application():
    with pytest.raises(ValueError):
        settings_application("unknown")
    with pytest.raises(ValueError):
        settings_application("main", "../Prep")


@pytest.mark.skipif(sys.platform != "win32", reason="Actual Windows installer guard")
@pytest.mark.parametrize("force", [False, True])
@pytest.mark.parametrize(
    "ownership", ["unowned", "missing-interpreter", "broken-interpreter"]
)
def test_windows_installer_preserves_unverifiable_environment(
    tmp_path, force, ownership
):
    import shutil

    root = Path(__file__).parents[1]
    scripts = tmp_path / "checkout" / "scripts"
    scripts.mkdir(parents=True)
    script = Path(
        shutil.copyfile(
            root / "scripts/install_and_run_prep.ps1",
            scripts / "install_and_run_prep.ps1",
        )
    )
    for name in [".venv", ".venv-beidprep-replica"]:
        folder = scripts.parent / name
        folder.mkdir()
        (folder / "user-data").write_bytes(b"must survive")
    if ownership != "unowned":
        environment = scripts.parent / ".venv-beidprep-replica"
        (environment / ".beidprep-replica-owner.json").write_text(
            json.dumps({"product": "beidprep-replica", "root": str(scripts.parent)})
        )
        (environment / "pyvenv.cfg").write_text(
            "include-system-site-packages = false\n"
        )
        foreign = environment / "Lib/site-packages/caelab_prep-0.1.0.dist-info"
        foreign.mkdir(parents=True)
        (foreign / "METADATA").write_text("Name: caelab-prep\nVersion: 0.1.0\n")
        if ownership == "broken-interpreter":
            (environment / "Scripts").mkdir()
            (environment / "Scripts/python.exe").write_bytes(b"unusable interpreter")
    before = {p: p.read_bytes() for p in scripts.parent.rglob("*") if p.is_file()}
    powershell = (
        Path(os.environ["SystemRoot"])
        / "System32/WindowsPowerShell/v1.0/powershell.exe"
    )
    args = [
        str(powershell),
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(script),
        "-InstallOnly",
    ]
    result = subprocess.run(
        args + (["-ForceReinstall"] if force else []),
        capture_output=True,
        text=True,
        timeout=30,
    )
    reason = {
        "unowned": "ownership record",
        "missing-interpreter": "Python is missing",
        "broken-interpreter": "original CAELab Prep distribution",
    }[ownership]
    assert result.returncode == 1 and reason in result.stderr
    assert before == {
        p: p.read_bytes() for p in scripts.parent.rglob("*") if p.is_file()
    }
