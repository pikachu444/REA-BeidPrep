"""Windows solver path preflight; source decks stay in their original location."""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path, PureWindowsPath
import re


@dataclass(frozen=True)
class PathIssue:
    field: str
    value: str
    encoding: str


class SolverPathError(ValueError):
    def __init__(self, issues, *, safe_root=None):
        self.issues = tuple(issues)
        self.fixable = bool(self.issues) and all(item.field == 'run folder' for item in self.issues)
        self.safe_root = str(safe_root) if safe_root is not None else None
        lines = ['The solver cannot encode these execution paths with the Windows ANSI code page:']
        lines.extend(f'{item.field}: {item.value} ({item.encoding})' for item in self.issues)
        if self.fixable and self.safe_root:
            lines.append(f'Run a separate unchanged input snapshot in {self.safe_root}. The source model stays where it is.')
        else:
            lines.append('Choose encodable solver paths or change the run/include name explicitly before running.')
        super().__init__('\n'.join(lines))


def solver_path_encoding():
    """Python's mbcs codec uses the actual Windows ANSI code page, not cp1252."""
    return 'mbcs' if os.name == 'nt' else None


def path_issues(paths, *, encoding=None):
    codec = solver_path_encoding() if encoding is None else encoding
    if codec is None: return ()
    result = []
    for label, value in paths.items():
        if not value: continue
        value = os.fspath(value)
        try: value.encode(codec, errors='strict')
        except UnicodeEncodeError: result.append(PathIssue(label, value, codec))
    return tuple(result)


def safe_run_root():
    """Independent product directory; never reuse the original application's root."""
    drive = os.environ.get('SystemDrive', 'C:')
    if not re.fullmatch(r'[A-Za-z]:', drive): drive = 'C:'
    return str(PureWindowsPath(drive + '\\') / 'BeidPrepReplica_runs')


def request_paths(request, run_root):
    name = Path(request.starter).name
    found = re.fullmatch(r'(.+)_(\d{4})\.rad', name, re.I)
    continuation = bool(found and int(found.group(2)))
    values = {'run folder': str(Path(run_root).expanduser().resolve()),
              'run name': found.group(1) if found else name,
              'solver folder': str(Path(request.solver_root).resolve()) if request.solver_root else None,
              'Engine executable': request.engine_executable}
    if not continuation: values['Starter executable'] = request.starter_executable
    if request.processes > 1: values['MPI executable'] = request.mpi_executable
    # The source directory is read by Python, not the legacy solver. It may be
    # Unicode even when the solver's isolated execution directory cannot be.
    for i, source in enumerate(request.engine_inputs):
        values[f'Engine input {i + 1}'] = Path(source).name
    return values


def ensure_request_paths(request, run_root):
    issues = path_issues(request_paths(request, run_root))
    if issues: raise SolverPathError(issues, safe_root=safe_run_root())


def ensure_snapshot_paths(names):
    issues = path_issues({f'input path {index + 1}': name for index, name in enumerate(names)})
    if issues: raise SolverPathError(issues)
