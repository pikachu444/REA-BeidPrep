from pathlib import Path
import json
import shutil
from threading import Event
from zipfile import ZipFile

import pytest

from caelab_prep.application.adaptive_hybrid_selection import (
    CartesianHybridStrategy, HybridMeshPortfolio, HybridMeshingRequest, generate_adaptive_hybrid_hex,
)
from caelab_prep.cae_core.errors import PrepError


PACKAGE = (Path(__file__).resolve().parents[1] / 'docs/mesher-evidence/2026-12-02'
           / 'cavity-repair/meshes/REA_M8_S6_S26_meshes.zip')


def s6_request(**options):
    return HybridMeshingRequest('mm', 14.4529889534618, boundary_size=8.67179337207708, **options)


class SavedStrategy:
    """A strategy written by the host application, without inheriting a product class."""

    def __init__(self, path, name):
        self.path = path
        self.name = name

    def supports(self, request):
        return request.safety_margin == 0

    def generate(self, source, directory, request, *, timeout, cancel_event):
        assert 0 < timeout <= request.timeout
        package = directory / 'candidate'
        shutil.copytree(self.path, package)
        return package / 'report.json'


@pytest.fixture(scope='module')
def archives(tmp_path_factory):
    pytest.importorskip('gmsh')
    destination = tmp_path_factory.mktemp('hexme-s6')
    with ZipFile(PACKAGE) as archive:
        for member in archive.namelist():
            if member.startswith('i13o_s6/'):
                archive.extract(member, destination)
    root = destination / 'i13o_s6'
    return (SavedStrategy(next(root.glob('hybrid-*')), 'cartesian_archive'),
            SavedStrategy(next(root.glob('field-hex-*')), 'hxt_archive'))


@pytest.mark.parametrize(('floor', 'method', 'hexes'), [(.025, 'hxt_archive', 3631), (.03, 'cartesian_archive', 22)])
def test_external_strategies_use_the_callers_quality_and_measured_volume(archives, tmp_path, floor, method, hexes):
    from caelab_prep.application.generated_mesh_adoption import GeneratedSolidAdmission, read_generated_solid_candidate
    source = archives[0].path / 'source.step'
    request = s6_request(min_scaled_jacobian=floor)
    candidate = HybridMeshPortfolio(archives, ()).generate(source, tmp_path, request)
    selection = candidate.core_audit['method_selection']
    assert selection['selected'] == method
    assert selection['attempts'][1]['status'] == ('mixed' if floor == .025 else 'rejected')
    assert candidate.quality['hex8']['count'] == hexes
    reopened = read_generated_solid_candidate(candidate.report_path)
    assert reopened.native == candidate.native
    admission = GeneratedSolidAdmission.read(reopened.native, solver_adoption=False)
    assert str(source.resolve()) in admission.original_input_paths
    assert admission.source_original_path == json.loads((archives[0].path / 'report.json').read_text())['source_original_path']
    assert list(tmp_path.iterdir()) == [candidate.report_path.parent]


@pytest.mark.parametrize('defect', ['wrong_volume', 'missing_sicn', 'null_sicn', 'null_audit', 'missing_aspect'])
def test_fallback_does_not_publish_a_falsified_quality_report(archives, tmp_path, defect):
    class Misreported(SavedStrategy):
        def generate(self, *args, **kwargs):
            report = super().generate(*args, **kwargs)
            record = json.loads(report.read_text())
            row = record['quality']['hex8']
            if defect == 'wrong_volume':
                row['volume'] *= 2
            elif defect == 'missing_sicn':
                del row['minimum_sicn']
            elif defect == 'null_sicn':
                row['minimum_sicn'] = None
            elif defect == 'missing_aspect':
                del row['max_edge_aspect_ratio']
            else:
                record['core_audit'] = None
            report.write_text(json.dumps(record))
            return report

    primary = Misreported(archives[1].path, 'misreported')
    result = HybridMeshPortfolio((primary,), (archives[0],)).generate(
        archives[0].path / 'source.step', tmp_path, s6_request())
    selection = result.core_audit['method_selection']
    assert selection['selected'] == archives[0].name
    assert selection['attempts'][0]['status'] == 'rejected'


def test_cancelled_or_foreign_packages_do_not_overwrite_existing_results(archives, tmp_path):
    external = archives[0].path / 'report.json'
    before = external.read_bytes()

    class Borrowed(SavedStrategy):
        def generate(self, *args, **kwargs):
            return external

    portfolio = HybridMeshPortfolio((Borrowed(external.parent, 'external'),), ())
    source = external.parent / 'source.step'
    request = s6_request()
    with pytest.raises(PrepError) as error:
        portfolio.generate(source, tmp_path, request)
    assert error.value.code == 'hybrid_methods_exhausted'
    cancelled = Event()
    cancelled.set()
    with pytest.raises(PrepError) as error:
        portfolio.generate(source, tmp_path, request, cancel_event=cancelled)
    assert error.value.code == 'cancelled'
    assert external.read_bytes() == before
    assert not list(tmp_path.iterdir())


def test_nonpositive_size_and_unavailable_strategy_fail_before_meshing(archives, tmp_path):
    with pytest.raises(PrepError, match='positive'):
        HybridMeshingRequest('mm', 0.)
    with pytest.raises(PrepError, match='No strategy'):
        HybridMeshPortfolio(archives, ()).generate(archives[0].path / 'source.step', tmp_path,
                                                   s6_request(safety_margin=1.))
    assert not list(tmp_path.iterdir())


def test_saved_mesh_with_different_requested_sizes_is_rejected(archives, tmp_path):
    with pytest.raises(PrepError) as caught:
        HybridMeshPortfolio(archives, ()).generate(archives[0].path / 'source.step', tmp_path,
                                                  HybridMeshingRequest('mm', .01))
    assert caught.value.code == 'hybrid_methods_exhausted'
    assert all('sizes' in row['reason'] for row in caught.value.details['attempts'])
    assert not list(tmp_path.iterdir())


def test_real_default_entry_point_honours_cartesian_clearance(tmp_path):
    from test_adaptive_hybrid_core import _box
    pytest.importorskip('gmsh')
    source = _box(tmp_path / 'input.brep')
    result = generate_adaptive_hybrid_hex(source, tmp_path / 'result', length_unit='mm', core_size=1.,
                                         boundary_size=.8, safety_margin=.05)
    audit = result.core_audit['method_selection']
    assert audit['selected'] == CartesianHybridStrategy().name
    assert [row['method'] for row in audit['attempts']] == ['cartesian']
    assert result.quality['hex8']['count'] > 0
