"""Compare measured baseline and patched benchmark outputs, never infer parity."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compare(baseline, patched_one, patched_two, output):
    runs = {'baseline': baseline, 'patched_threads_1': patched_one, 'patched_threads_2': patched_two}
    data = {name: json.loads((path/'results.json').read_text()) for name, path in runs.items()}
    artifact_integrity = {
        name: all(digest(path/filename) == expected for filename, expected in data[name]['artifacts'].items())
        for name, path in runs.items()
    }
    fixtures = []
    for name in ['plate_with_hole', 'box']:
        input_hashes = {key: digest(path/f'{name}.step') for key, path in runs.items()}
        mesh_hashes = {key: digest(path/f'{name}.mesh.json') for key, path in runs.items()}
        fixtures.append({
            'name': name,
            'input_step_sha256': input_hashes,
            'all_inputs_identical': len(set(input_hashes.values())) == 1,
            'mesh_json_sha256': mesh_hashes,
            'baseline_vs_patched_byte_identical': mesh_hashes['baseline'] == mesh_hashes['patched_threads_1'],
            'patched_threads_1_vs_2_byte_identical': mesh_hashes['patched_threads_1'] == mesh_hashes['patched_threads_2'],
            'statistics': {key: next(f for f in record['fixtures'] if f['name'] == name) for key, record in data.items()},
        })
    result = {
        'scope': 'Two synthetic STEP fixtures, baseline PyPI wheel versus locally built exact upstream plus eight public patches',
        'artifact_integrity': artifact_integrity,
        'all_run_geometry_checks_passed': all(r['all_checks_passed'] for r in data.values()),
        'fixtures': fixtures,
        'limits': [
            'Tested OCC 7.8.1, whereas public patch README specifies 7.7.2.',
            'The wheel and local build differ in build settings; this does not isolate the effect of patches.',
            'Thread-count invariance is measured only for these two inputs at facethreads=1 and 2.',
            'facetimeout=10 was accepted; timeout cleanup was not triggered or validated.',
            'PyOCC wrapper conversion and complex CAD robustness were not tested.',
            'No application adapter, GUI integration, or BeidPrep equivalence is claimed.',
            'Reported single-run timing is diagnostic, not a performance benchmark.',
        ],
    }
    result['comparison_checks_passed'] = (all(artifact_integrity.values()) and
        result['all_run_geometry_checks_passed'] and
        all(f['all_inputs_identical'] and f['patched_threads_1_vs_2_byte_identical'] for f in fixtures))
    output.write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k != 'fixtures'}, indent=2))
    if not result['comparison_checks_passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--patched-one', type=Path, required=True)
    parser.add_argument('--patched-two', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    compare(args.baseline, args.patched_one, args.patched_two, args.output)
