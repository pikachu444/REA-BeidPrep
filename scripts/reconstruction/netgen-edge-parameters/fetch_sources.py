"""Fetch immutable public Netgen/BeidPrep patch revisions, verify and apply.

Only writes into a new --output directory. The downloaded LGPL sources are
external build inputs, not part of our application's implementation.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import subprocess


def git(directory, *args):
    return subprocess.run(['git', '-C', str(directory), *args], check=True,
                          text=True, stdout=subprocess.PIPE).stdout.strip()


def checkout(destination, specification):
    destination.mkdir()
    git(destination, 'init', '--quiet')
    # Pinned patch hashes must survive Git for Windows' user autocrlf setting.
    git(destination, 'config', 'core.autocrlf', 'false')
    git(destination, 'config', 'core.eol', 'lf')
    git(destination, 'remote', 'add', 'origin', specification['url'])
    git(destination, 'fetch', '--depth', '1', 'origin', specification['commit'])
    git(destination, 'checkout', '--quiet', '--detach', 'FETCH_HEAD')
    assert git(destination, 'rev-parse', 'HEAD') == specification['commit']


def fetch(output, lock_path):
    lock = json.loads(lock_path.read_text())
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    patch_repo = output / 'beidprep-netgen-patches'
    checkout(patch_repo, lock['patches'])
    for item in lock['patches']['files']:
        body = (patch_repo / item['path']).read_bytes()
        assert hashlib.sha256(body).hexdigest() == item['sha256'], item['path']
        assert hashlib.sha1(b'blob '+str(len(body)).encode()+b'\0'+body).hexdigest() == item['git_blob_sha1'], item['path']
    upstream = output / 'netgen-src'
    checkout(upstream, lock['upstream'])
    git(upstream, 'submodule', 'update', '--init', '--recursive', '--depth', '1')
    applied = []
    for item in lock['patches']['files']:
        path = str(patch_repo / item['path'])
        git(upstream, 'apply', '--check', path)
        git(upstream, 'apply', path)
        applied.append(item['path'])
    result = {'upstream_commit': lock['upstream']['commit'],
              'patch_commit': lock['patches']['commit'],
              'patch_sha256_verified': True, 'applied_in_order': applied,
              'submodules': git(upstream, 'submodule', 'status', '--recursive').splitlines()}
    (output / 'fetch-result.json').write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--lock', type=Path, default=Path(__file__).with_name('source-lock.json'))
    args = parser.parse_args()
    fetch(args.output, args.lock)
