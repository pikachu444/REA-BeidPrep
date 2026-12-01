"""Reject broken selected interpreters before starting a measurement campaign."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import venv

import pytest


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "complex_mesh_runtime", ROOT / "scripts/reconstruction/complex_mesh_comparison.py")
report = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = report
SPEC.loader.exec_module(report)


@pytest.fixture
def selected_runtime(tmp_path, monkeypatch):
    """A distinct interpreter; no dependency downloads or expensive meshing."""
    target = tmp_path / "selected-runtime"
    venv.EnvBuilder(with_pip=False).create(target)
    program = target / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    site = Path(subprocess.check_output(
        [str(program), "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
        text=True).strip())
    # Reuse installed test dependencies, but allow this child alone to lack an
    # import. A probe of the application interpreter would incorrectly pass.
    custom = site / "sitecustomize.py"
    custom.write_text("import sys\nsys.path.extend(" + repr(
        [str(Path(p).resolve()) for p in sys.path if p and Path(p).is_dir()]) + ")\n")
    monkeypatch.setenv("CAELAB_NETGEN_PYTHON", str(program))
    monkeypatch.delenv("CAELAB_NETGEN_ROOT", raising=False)
    monkeypatch.delenv("CAELAB_NETGEN_PREFIX", raising=False)
    monkeypatch.setenv("BEIDPREP_GEOMETRY_CONFIG", str(tmp_path / "no-config.json"))
    return program, custom


@pytest.mark.parametrize("missing", ["scipy.spatial", "caelab_prep.reconstruction.native.quad"])
def test_missing_import_in_selected_runtime_stops_before_cases(
        tmp_path, selected_runtime, missing):
    pytest.importorskip("scipy")
    program, custom = selected_runtime
    with custom.open("a") as stream:
        stream.write("import importlib.abc\n"
                     "class MissingDependency(importlib.abc.MetaPathFinder):\n"
                     "    def find_spec(self, fullname, path=None, target=None):\n"
                     f"        if fullname == {missing!r}:\n"
                     "            raise ModuleNotFoundError('unavailable in selected runtime: ' + fullname)\n"
                     "sys.meta_path.insert(0, MissingDependency())\n")
    work = tmp_path / "measurements"
    with pytest.raises(RuntimeError) as caught:
        report.IsolatedRunner(work, 60, 1)
    message = str(caught.value)
    assert str(program) in message and missing in message
    assert "no new case was started" in message
    assert not list(work.iterdir())


def test_selected_runtime_records_loaded_dependencies_and_native_binary(selected_runtime):
    pytest.importorskip("scipy")
    pytest.importorskip("netgen")
    from caelab_prep.reconstruction.native._loader import load_native
    try:
        load_native()
    except (RuntimeError, OSError) as exc:
        pytest.skip(f"Native reconstruction build is unavailable: {exc}")
    program, _ = selected_runtime
    expected = json.loads(subprocess.check_output([str(program), "-c",
        "import json,numpy,scipy,importlib.metadata as m; "
        "print(json.dumps({'numpy':numpy.__version__,'scipy':scipy.__version__,"
        "'netgen-mesher':m.version('netgen-mesher'),'netgen-occt':m.version('netgen-occt')}))"], text=True))
    context = report.ExecutionContext.observe()
    assert context["python"] == str(program)
    assert context["engine"]["package_versions"] == expected
    assert context["engine"]["module_versions"] == {k: expected[k] for k in ("numpy", "scipy")}
    native = context["engine"]["native_library"]
    assert context["binary_identity"][native] == report.file_identity(native)
    assert context["engine"]["python_version"]
