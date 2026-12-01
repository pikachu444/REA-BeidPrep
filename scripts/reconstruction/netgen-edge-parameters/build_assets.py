"""Offline installer assets, including every independently locked patch."""
from pathlib import PurePosixPath


def resource_names(lock):
    names = ['build.py', 'build_assets.py', 'fetch_sources.py', 'requirements.txt',
             'source-lock.json', 'LICENSE.LGPL-2.1']
    for patch in [lock['independent_wrapper'], *lock.get('independent_runtime_patches', [])]:
        name = patch['path']
        if PurePosixPath(name).name != name or '\\' in name or not name.endswith('.patch'):
            raise ValueError('A local runtime patch must be a simple filename')
        names.append(name)
    if len(set(names)) != len(names):
        raise ValueError('Duplicate geometry build asset')
    return names
