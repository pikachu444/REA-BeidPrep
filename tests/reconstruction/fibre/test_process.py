import numpy as np
import pytest

from caelab_prep.reconstruction.fibre.moldflow import MoldflowMesh
from caelab_prep.reconstruction.fibre.process import read_analysis_log, read_weld_lines


def mesh():
    return MoldflowMesh(
        np.array([10, 20, 30, 40]),
        np.array([[0, 0, 0], [0.001, 0, 0], [0, 0.001, 0], [0, 0, 0.001]]),
        np.array([1]),
        ("tetra",),
        ((0, 1, 2, 3),),
        np.array([1]),
        "m",
    )


def test_optional_process_metadata_never_supplies_missing_defaults(tmp_path):
    path = tmp_path / "analysis.log"
    path.write_text(
        "Fiber orientation model = RSC\nFiber interaction coefficient (Ci) = confidential\nAspect ratio (L/D) = 20\nClosure approximation model option = IBOF\nTrade name = Synthetic\nWeight = 30\nD1 = 1.0e-3\nD2 = 0.02\nD3 = 3e-2\n"
    )
    report = read_analysis_log(path)
    assert report["ci"] is None and report["ci_confidential"]
    assert report["aspect_ratio"] == 20 and report["fibre_weight_pct"] == 30
    assert report["diffusion_coefficients"] == [0.001, 0.02, 0.03]
    path.write_text("No process records")
    report = read_analysis_log(path)
    assert report["diffusion_coefficients"] is None and len(report["unknown"]) == 6


def test_weld_marker_counts_use_positions_not_native_node_ids(tmp_path):
    path = tmp_path / "weld.nod"
    path.write_text(
        "Weld lines\n-1 1e36\n10 90\n20 120\n3 1e36\n20 130\n30 140\n40 160\n"
    )
    result = read_weld_lines(path, mesh())
    segments, meld = result.segments()
    assert result.polylines == ((0, 1), (2, 3, 4))
    np.testing.assert_allclose(segments[0], [[0, 0, 0], [1, 0, 0]])
    assert meld.tolist() == [False, True, True]


def test_xml_weld_angles_are_radians_and_meld_boundary_is_inclusive(tmp_path):
    path = tmp_path / "weld.xml"
    path.write_text(
        '<MoldflowXMLDocument><Dataset ID="1722">'
        + "".join(
            f'<NodeData ID="{n}"><DeptValues>{a}</DeptValues></NodeData>'
            for n, a in [(2, 1e36), (10, np.pi * 0.75), (20, np.pi * 0.75)]
        )
        + "</Dataset></MoldflowXMLDocument>"
    )
    result = read_weld_lines(path, mesh())
    assert result.segments()[1].tolist() == [True]


@pytest.mark.parametrize(
    "rows,message",
    [("3 1e36\n10 90\n20 90", "count"), ("10 181", "angle"), ("99 90", "missing")],
)
def test_weld_invalid_records_are_rejected(tmp_path, rows, message):
    path = tmp_path / "weld.nod"
    path.write_text("Weld lines\n" + rows)
    with pytest.raises(ValueError, match=message):
        read_weld_lines(path, mesh())
