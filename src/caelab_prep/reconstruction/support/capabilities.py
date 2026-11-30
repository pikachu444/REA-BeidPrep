"""Read-only product capability facts and isolated, allowlisted runtime checks.

This module is descriptive. It does not grant permissions, gate commands, read
vendor entitlements, contact a status service or inspect the user's model files.
"""
from __future__ import annotations

from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
import contextlib
import io
import json
import os
import sys
import time


@dataclass(frozen=True)
class Feature:
    id: str
    title: str
    runtimes: tuple[str, ...] = ()
    model: str = ""
    navigation: str = ""
    evidence: str = "Implemented workflow; whole original/Windows equivalence is not certified."
    permission: str = ""
    implemented: bool = True


FEATURES = (
    Feature('model.open', 'Open existing models', navigation='open'),
    Feature('model.export', 'Save / export existing models', model='document', navigation='model'),
    Feature('cards', 'Typed cards, groups and function curves', model='document', navigation='cards'),
    Feature('curve.excel', 'Excel XY import', ('spreadsheet',), navigation='curves'),
    Feature('cad', 'CAD import, cleanup, holes and midsurfaces', ('cad',), navigation='cad', evidence='CAD workflow exists; general midsurface/topology parity remains partial.'),
    Feature('mesh.gmsh', 'Gmsh surface / volume meshing', ('gmsh',), navigation='meshing'),
    Feature('mesh.native', 'Native quad conversion and fast tetrahedra', ('native',), 'mesh', 'meshing'),
    Feature('mesh.netgen', 'Standard Netgen tetrahedralization', ('netgen',), 'mesh', 'meshing'),
    Feature('quality', 'Element quality and timestep estimates', ('numerics',), 'mesh', 'quality', 'Metrics are implemented; estimates can differ from the selected solver formulation.'),
    Feature('editing', 'Node movement, projection, morph and equivalence', ('numerics',), 'mesh', 'model'),
    Feature('connectors', 'Rigid / 1D elements and grouped rivets', ('numerics',), 'mesh', 'connectors'),
    Feature('sph', 'SPH geometry, fill, Bird and model setup', ('numerics',), 'document', 'sph'),
    Feature('fibre', 'Fibre inspection, calibration, mapping and export', ('numerics',), 'document', 'fibre', 'Implemented bounded material workflows; not every material or commercial solver path is verified.'),
    Feature('solver.manual', 'Manual Starter / Engine execution', ('solver',), navigation='solver', evidence='Installation inspection does not execute or certify a solve.'),
    Feature('results.vtk', 'VTK result contours, deformation and queries', ('vtk',), navigation='results'),
    Feature('results.hdf', 'VTKHDF and live animation caches', ('vtk', 'hdf5'), navigation='results'),
    Feature('results.op2', 'Nastran OP2 and output coordinate systems', ('vtk', 'nastran'), navigation='results', evidence='Public result fixtures are covered; arbitrary OP2 dialects and complete original parity remain open.'),
    Feature('results.native', 'Native animation and time history', ('vtk', 'animation'), navigation='results'),
    Feature('results.strengths', 'Material strengths and safety factors', ('numerics', 'vtk'), navigation='results', evidence='Requires actual stress semantics, units, coordinate basis and explicit allowables.'),
    Feature('automation.query', 'Automation model/result queries', permission='read', navigation='automation'),
    Feature('automation.edit', 'Automation model changes', model='document', permission='write', navigation='automation'),
    Feature('automation.run', 'Automation solver execution', ('solver',), permission='run', navigation='automation'),
)

RUNTIMES = {
    'numerics': ('NumPy / SciPy', 'repair'),
    'vtk': ('VTK native data pipeline', 'repair'),
    'hdf5': ('HDF5 result storage', 'repair'),
    'nastran': ('pyNastran readers', 'repair'),
    'animation': ('Native animation / history readers', 'repair'),
    'spreadsheet': ('Excel readers', 'repair'),
    'native': ('Replica native meshing library', 'repair'),
    'cad': ('Selected CAD Python / Open CASCADE', 'cad'),
    'gmsh': ('Gmsh meshing library', 'meshing'),
    'netgen': ('Selected Netgen Python runtime', 'meshing'),
    'solver': ('Configured Starter / Engine', 'solver'),
}


def reference_matrix():
    return json.loads(files(__package__).joinpath('capability_reference.json').read_text(encoding='utf-8'))


def evaluate(context, probes, *, features=FEATURES):
    """Describe a captured context without invoking a permission/action guard."""
    rows = []
    for feature in features:
        reasons = []
        if not feature.implemented:
            reasons.append(('not_implemented', 'This workflow is not implemented.'))
        for key in feature.runtimes:
            probe = probes.get(key, {})
            state = probe.get('state', 'not_checked')
            if state != 'passed':
                label = RUNTIMES[key][0]
                code = {'missing': 'missing_backend', 'unconfigured': 'configuration_required', 'configured': 'configuration_only'}.get(state, state)
                reasons.append((code, f"{label}: {probe.get('detail', 'not checked in this session')}."))
        if feature.model == 'document' and not context.get('document_loaded'):
            reasons.append(('invalid_model', 'Create or open a document first.'))
        if feature.model == 'mesh' and not context.get('node_count', 0):
            reasons.append(('invalid_model', 'No mesh nodes are loaded. Choose a mesh/model in the application.'))
        if feature.model and context.get('busy'):
            reasons.append(('busy', 'A native model operation is active. Its own action guard determines when editing can resume.'))
        if feature.permission:
            policy = context.get('automation', {})
            if not policy.get('connected'):
                reasons.append(('configuration_required', 'Start a local automation connection in the application.'))
            else:
                if policy.get('read_level', 'local') not in ('structure', 'full'):
                    reasons.append(('permission_required', 'This connection has local read access; model/result queries need an appropriate read grant.'))
                if feature.permission in ('write', 'run') and policy.get('write_mode') != 'free':
                    text = 'Approve the exact requested action in the application.' if policy.get('write_mode') == 'ask' else 'The connection is read-only. Change its permission explicitly in the automation panel.'
                    reasons.append(('permission_required', text))
                if feature.permission == 'run' and not (policy.get('run_enabled') and policy.get('max_run_seconds') is not None):
                    reasons.append(('permission_required', 'Automatic solver runs need an explicit enable and resource/time authorization.'))
        rows.append({'id': feature.id, 'title': feature.title, 'implemented': feature.implemented,
                     'eligible': True, 'availability': reasons[0][0] if reasons else 'available',
                     'reasons': [{'code': code, 'text': text} for code, text in reasons],
                     'required_runtime': list(feature.runtimes), 'navigation': feature.navigation,
                     'evidence': feature.evidence, 'verified_equivalence': False})
    return rows


def probe_command(key, config=None):
    """Use exactly the runtime selection used by the real CAD/Netgen workflow."""
    if key not in RUNTIMES:
        raise ValueError('Unknown capability probe.')
    config = dict(config or {})
    environment = dict(os.environ)
    program = sys.executable
    external = key in ('cad', 'netgen')
    if key == 'cad':
        program = config.get('cad_python', '')
        if not program:
            raise ValueError('Configure the CAD Python executable in the CAD bodies window.')
        from ..geometry_runtime import interpreter_environment
        environment = interpreter_environment(program, environment)
    elif key == 'netgen':
        from ..netgen_fill import _runtime
        program, environment, _ = _runtime()
    if external:
        selected = Path(program).expanduser()
        if not selected.is_file() or (os.name != 'nt' and not os.access(selected, os.X_OK)):
            raise ValueError(f'The configured {key} Python executable is missing or not executable: {program}')
        program = str(selected)
    arguments = ['--probe', key, '--config', json.dumps(config, allow_nan=False)]
    if getattr(sys, 'frozen', False) and not external:
        command = [program, 'capability-probe', key, '--config', json.dumps(config, allow_nan=False)]
    else:
        from ..worker_paths import module_arguments
        command = [program, *module_arguments(__name__, *arguments)]
    environment.pop('PYTHONHOME', None)
    environment.pop('PYTHONUSERBASE', None)
    environment.update(PYTHONNOUSERSITE='1', OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1', MKL_NUM_THREADS='1')
    return command, environment


def _check(key, config):
    if key == 'numerics':
        import numpy as np
        import scipy.linalg
        actual = scipy.linalg.solve([[2., 0.], [0., 4.]], [6., 8.])
        if not np.array_equal(actual, [3., 2.]):
            raise RuntimeError('Small linear-system check returned the wrong answer.')
        return 'passed', 'Small NumPy/SciPy linear-system check passed; model computations were not run.', {'numpy': np.__version__}
    if key == 'vtk':
        from vtkmodules.vtkCommonCore import vtkPoints, vtkVersion
        from vtkmodules.vtkCommonDataModel import vtkPolyData
        points = vtkPoints(); points.InsertNextPoint(1, 2, 3)
        data = vtkPolyData(); data.SetPoints(points)
        if data.GetPoint(0) != (1., 2., 3.):
            raise RuntimeError('VTK point-data roundtrip failed.')
        return 'passed', 'Native VTK data roundtrip passed. Graphics context/rendering is not tested by this check.', {'vtk': vtkVersion.GetVTKVersion()}
    if key == 'hdf5':
        import h5py
        import numpy as np
        stream = io.BytesIO()
        with h5py.File(stream, 'w') as handle:
            handle['native_id'] = np.array([2**63 + 1], dtype=np.uint64)
        stream.seek(0)
        with h5py.File(stream, 'r') as handle:
            if int(handle['native_id'][0]) != 2**63 + 1:
                raise RuntimeError('HDF5 exact integer roundtrip failed.')
        return 'passed', 'In-memory HDF5 uint64 write/read passed.', {'h5py': h5py.__version__}
    if key == 'nastran':
        import pyNastran
        from pyNastran.bdf.bdf import BDF
        from pyNastran.op2.op2 import OP2
        model = BDF(debug=False); model.add_grid(7, [1., 2., 3.]); OP2(debug=False)
        if model.nodes[7].nid != 7:
            raise RuntimeError('Nastran model construction failed.')
        return 'passed', 'BDF/OP2 readers imported and a native-ID model was constructed. No user OP2 was parsed.', {'pyNastran': pyNastran.__version__}
    if key == 'animation':
        from ..results import read_animation, read_history
        import meshioplusplus
        if not callable(read_animation) or not callable(read_history):
            raise RuntimeError('Native result reader entry is missing.')
        return 'passed', 'Native animation/history readers imported; no result file was decoded by this check.', {'reader': getattr(meshioplusplus, '__version__', 'unknown')}
    if key == 'spreadsheet':
        import openpyxl
        import xlrd
        workbook = openpyxl.Workbook(); workbook.active.append([1.25, 2.5]); stream = io.BytesIO(); workbook.save(stream); workbook.close(); stream.seek(0)
        loaded = openpyxl.load_workbook(stream, data_only=True, read_only=True)
        try:
            if next(loaded.active.values) != (1.25, 2.5):
                raise RuntimeError('Excel XY roundtrip failed.')
        finally:
            loaded.close()
        return 'passed', 'XLSX XY roundtrip passed; XLS reader imported.', {'openpyxl': openpyxl.__version__, 'xlrd': xlrd.__version__}
    if key == 'native':
        from ..native.tetra import orient3d, quality
        points = [[0., 0., 0.], [1., 0., 0.], [0., 1., 0.], [0., 0., 1.]]
        if orient3d(points, exact=True) != -1 or abs(quality(points) - .5) > 1e-12:
            raise RuntimeError('Native orientation/quality smoke check failed.')
        return 'passed', 'Compiled orientation and tetra-quality checks passed on an in-memory tetrahedron.', {}
    if key == 'cad':
        from OCC.Core.BRepPrimAPI import BRepPrimAPI_MakeBox
        from OCC.Core.BRepCheck import BRepCheck_Analyzer
        from ..cad.operations import topology_report
        shape = BRepPrimAPI_MakeBox(1., 1., 1.).Shape()
        report = topology_report(shape)
        if shape.IsNull() or not BRepCheck_Analyzer(shape).IsValid() or report['face_count'] != 6:
            raise RuntimeError('The actual CAD API could not construct and inspect a unit box.')
        return 'passed', 'Selected interpreter constructed a valid unit box and passed the product CAD topology API. Advanced operations are not certified.', {'faces': 6}
    if key == 'gmsh':
        import gmsh
        gmsh.initialize()
        try:
            gmsh.option.setNumber('General.Terminal', 0); gmsh.option.setNumber('General.NumThreads', 1)
            gmsh.model.add('replica_runtime_check')
            points = [gmsh.model.geo.addPoint(*xyz, 1.) for xyz in ((0., 0., 0.), (1., 0., 0.), (0., 1., 0.))]
            edges = [gmsh.model.geo.addLine(points[i], points[(i + 1) % 3]) for i in range(3)]
            loop = gmsh.model.geo.addCurveLoop(edges); gmsh.model.geo.addPlaneSurface([loop]); gmsh.model.geo.synchronize(); gmsh.model.mesh.generate(2)
            count = len(gmsh.model.mesh.getNodes()[0])
            if count < 3:
                raise RuntimeError('Gmsh returned no usable triangle mesh.')
        finally:
            gmsh.finalize()
        return 'passed', 'An in-memory triangle was meshed; no model/file was changed.', {'gmsh': gmsh.__version__, 'nodes': count}
    if key == 'netgen':
        import netgen
        import pyngcore
        from netgen.csg import unit_cube
        from netgen.meshing import SetMessageImportance
        SetMessageImportance(0); pyngcore.SetNumThreads(1)
        with pyngcore.TaskManager():
            mesh = unit_cube.GenerateMesh(maxh=1.)
        count = len(list(mesh.Elements3D()))
        if not count:
            raise RuntimeError('Netgen returned no volume cells.')
        return 'passed', 'Selected runtime meshed an in-memory unit cube; constrained user-surface fill is not certified.', {'netgen': getattr(netgen, '__version__', 'unknown'), 'tetrahedra': count}
    if key == 'solver':
        from ..runtime_install import inspect_runtime, _binary_target, native_target
        root = config.get('solver_root', '')
        starter, engine = config.get('starter', ''), config.get('engine', '')
        if bool(starter) != bool(engine):
            return 'unconfigured', 'Both selected Starter and Engine paths are required; a partial selection is not replaced by another installation.', {}
        if not starter and not engine:
            if not root:
                return 'unconfigured', 'Select the solver installation or both executables in the Runner.', {}
            inspected = inspect_runtime(root); starter, engine = inspected['starter'], inspected['engine']
        facts = {}
        for role, name in (('starter', starter), ('engine', engine)):
            path = Path(name).expanduser()
            if not path.is_file() or (os.name != 'nt' and not os.access(path, os.X_OK)):
                raise FileNotFoundError(f'The configured {role} is missing or not executable: {path}')
            architecture = _binary_target(path)
            if architecture is not None and architecture != native_target():
                raise ValueError(f'The configured {role} binary targets {architecture}, not this host.')
            facts[role] = {'path': str(path), 'architecture': architecture or 'wrapper/unrecognized header'}
        return 'configured', 'Starter/Engine paths inspected. No executable was launched; solve availability is not verified.', facts
    raise ValueError('Unknown capability probe.')


def run_probe(key, config=None):
    if key not in RUNTIMES:
        raise ValueError('Unknown capability probe.')
    config = dict(config or {})
    if set(config) - {'cad_python', 'solver_root', 'starter', 'engine'} or any(not isinstance(v, str) or '\0' in v for v in config.values()):
        raise ValueError('Unsupported capability probe configuration.')
    started = time.monotonic()
    try:
        state, detail, facts = _check(key, config)
    except (ImportError, FileNotFoundError) as exc:
        state, detail, facts = 'missing', f'{type(exc).__name__}: {exc}', {}
    except Exception as exc:
        state, detail, facts = 'failed', f'{type(exc).__name__}: {exc}', {}
    return {'schema': 1, 'key': key, 'state': state, 'detail': detail, 'facts': facts,
            'seconds': time.monotonic() - started, 'verified_equivalence': False}


def probe_main(argv=None):
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--probe', required=True, choices=tuple(RUNTIMES))
    parser.add_argument('--config', default='{}')
    args = parser.parse_args(argv)
    with contextlib.redirect_stdout(sys.stderr):
        result = run_probe(args.probe, json.loads(args.config))
    print(json.dumps(result, allow_nan=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(probe_main())
