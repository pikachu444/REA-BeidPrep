"""Pinned public inputs for disposable Windows evaluation; no vendor files bundled."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import zipfile

INSTALLER_URL = 'https://beidersim.com/download'
INSTALLER_SHA256 = 'dcb5b195b1b789f277701d454d5d1799128e322288de6875e17ebb89b5e0916f'
APPLICATION_SHA256 = 'd5bc241f5e11d7eebf67036d48b46627d9cb964c6eb9d2602d254a90304b283d'
TUTORIAL_URL = 'https://beidersim.com/download/tutorials'
TUTORIAL_SHA256 = 'ab675218286f77b2a7de10581b26bc08baeadb4cb3e0cb48f272d2206d10a055'
ALLOWED_HOSTS = {'beidersim.com', 'pub-3d346e5fed0845b883a9ed3f431dd593.r2.dev'}


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def download(url, target, expected):
    import requests
    from urllib.parse import urlsplit
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_file() and digest(target) == expected:
        return {'url': url, 'sha256': expected, 'bytes': target.stat().st_size}
    with requests.get(url, stream=True, timeout=(30, 120)) as response:
        response.raise_for_status()
        if any(urlsplit(item.url).scheme != 'https' or urlsplit(item.url).hostname not in ALLOWED_HOSTS
               for item in [*response.history, response]):
            raise ValueError('Public download redirected outside the published source')
        with target.open('wb') as output:
            for chunk in response.iter_content(1024 * 1024):
                output.write(chunk)
        actual = digest(target)
        if actual != expected:
            raise ValueError(f'Public release changed: expected {expected}, received {actual}')
        return {'url': url, 'final_url': response.url, 'sha256': actual, 'bytes': target.stat().st_size}


def tutorials(work):
    work = Path(work)
    archive = work / 'tutorials-2.0b.zip'
    receipt = download(TUTORIAL_URL, archive, TUTORIAL_SHA256)
    root = work / 'tutorials'
    # Only the two documented workflows are needed; keep the original names and bytes.
    with zipfile.ZipFile(archive) as source:
        for item in source.infolist():
            name = PurePosixPath(item.filename)
            if len(name.parts) < 3 or name.parts[:2] not in (
                ('BeidPrep_tutorial_files', '01_Getting_started'),
                ('BeidPrep_tutorial_files', '12_Fibre_module'),
            ):
                continue
            if name.is_absolute() or '..' in name.parts or '\\' in item.filename or ':' in item.filename:
                raise ValueError('Unsafe tutorial archive member')
            if item.is_dir():
                continue
            target = root.joinpath(*name.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with source.open(item) as inp, target.open('wb') as out:
                shutil.copyfileobj(inp, out)
    return root / 'BeidPrep_tutorial_files', receipt


def mesh_inventory(path):
    """Count native source identities, keeping connectivity in the comparison digest."""
    groups = {'nodes': [], 'solids': [], 'shells': []}
    family = ''
    for line in Path(path).read_text(encoding='latin1').splitlines():
        if line.startswith('/'):
            family = line.strip('/').split('/')[0].upper()
            continue
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        kind = ('nodes' if family == 'NODE' else 'solids' if family in {'BRICK','TETRA4','TETRA'}
                else 'shells' if family in {'SHELL','SH3N','SH4N'} else None)
        if kind:
            if kind == 'nodes':
                node = int(line[:10])
                xyz = [float(line[10 + 20*i:30 + 20*i].replace('D','E').replace('d','e')) for i in range(3)]
                groups[kind].append(str(node) + ':' + ','.join(value.hex() for value in xyz))
            else:
                groups[kind].append(','.join(str(int(line[i:i+10])) for i in range(0,len(line.rstrip()),10) if line[i:i+10].strip()))
    return {key: {'count': len(rows), 'sha256': hashlib.sha256('\n'.join(sorted(rows)).encode()).hexdigest()}
            for key, rows in groups.items()}


def write_json(path, value):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding='utf-8')
