import numpy as np
import pytest
from caelab_prep.reconstruction.fibre.moldflow import (
    MoldflowMesh,
    OrientationData,
    read_pat,
    read_orientation_xml,
)
from caelab_prep.reconstruction.fibre.mapping import (
    map_solids,
    fill_connected,
    LayeredWall,
)
from caelab_prep.reconstruction.fibre.tensors import (
    principal_axes,
    fibre_segments,
    profile_average,
    validate_orientation,
)


def cube_mesh(offset=0.0, unit="mm", scale=1.0):
    p = (
        np.array(
            [
                [0, 0, 0],
                [1, 0, 0],
                [1, 1, 0],
                [0, 1, 0],
                [0, 0, 1],
                [1, 0, 1],
                [1, 1, 1],
                [0, 1, 1],
            ],
            float,
        )
        * scale
        + offset
    )
    return MoldflowMesh(
        np.arange(1, 9),
        p,
        np.array([10]),
        ("hexahedron",),
        (tuple(range(8)),),
        np.array([1]),
        unit,
    )


def test_pat_packet_walk_and_units(tmp_path):
    path = tmp_path / "mesh.pat"
    lines = ["25 0 0 1", "synthetic tetra"]
    for i, p in enumerate([[0, 0, 0], [0.001, 0, 0], [0, 0.001, 0], [0, 0, 0.001]], 1):
        lines.extend([f"1 {i} 0 2", " ".join(f"{v:.8E}" for v in p), "1G 6 0 0 000000"])
    lines += ["2 9 5 2", "4 0 7 0 0 0 0", "1 2 3 4", "99 0 0 0"]
    path.write_text("\n".join(lines))
    mesh = read_pat(path, unit="m")
    assert mesh.connectivity == ((0, 1, 2, 3),) and mesh.properties.tolist() == [7]
    np.testing.assert_allclose(mesh.coordinates()[1], [1, 0, 0])
    assert mesh.element_ids.tolist() == [9]
    path.write_text("\n".join(lines).replace("1 2 3 4", "1 2 3 99"))
    with pytest.raises(ValueError, match="missing node"):
        read_pat(path, unit="m")


def xml_text(dataset, blocks):
    text = f'<MoldflowXMLDocument><Dataset Name="Orientation" ID="{dataset}"><DataType>ELDT</DataType><NumberOfComponents>6</NumberOfComponents>'
    for name, value, records in blocks:
        text += f'<Block><IndpVar Name="{name}" Value="{value}"/><Data>'
        for eid, values in records:
            text += f'<ElementData ID="{eid}"><DeptValues>{" ".join(map(str,values))}</DeptValues></ElementData>'
        text += "</Data></Block>"
    return text + "</Dataset></MoldflowXMLDocument>"


def test_xml_3d_layered_component_order_and_invalid_ids(tmp_path):
    path = tmp_path / "orientation.xml"
    a = [0.6, 0.3, 0.1, 0.02, 0.03, 0.04]
    b = [0.2, 0.7, 0.1, 0, 0, 0]
    path.write_text(xml_text(4009, [("Time", 0, [(10, b)]), ("Time", 1, [(10, a)])]))
    field = read_orientation_xml(path)
    assert field.block_time == 1
    assert field.tensors[0, 0, 2] == 0.03 and field.tensors[0, 1, 2] == 0.04
    path.write_text(
        xml_text(
            4010,
            [
                ("Normalized thickness", 1, [(10, a), (20, b)]),
                ("Normalized thickness", -1, [(20, b), (10, a)]),
            ],
        )
    )
    layered = read_orientation_xml(path)
    assert layered.element_ids.tolist() == [
        10,
        20,
    ] and layered.layer_positions.tolist() == [-1, 1]
    np.testing.assert_allclose(layered.tensors[0, 0], layered.tensors[0, 1])
    path.write_text(xml_text(4021, [("Time", 1, [(10, a)])]))
    with pytest.raises(ValueError, match="not an element"):
        read_orientation_xml(path)
    path.write_text(xml_text(4009, [("Time", 1, [(10, a), (10, b)])]))
    with pytest.raises(ValueError, match="duplicate"):
        read_orientation_xml(path)


def test_mapping_same_mesh_units_shift_far_and_bad_tensor():
    target = cube_mesh()
    source = cube_mesh(unit="m", scale=0.001)
    a = np.diag([0.7, 0.2, 0.1])[None]
    orientation = OrientationData(np.array([10]), a)
    mapped = map_solids(target, source, orientation)
    assert mapped.status.tolist() == ["accepted"] and mapped.source_ids.tolist() == [10]
    np.testing.assert_allclose(mapped.tensors, a)
    far = map_solids(cube_mesh(offset=20), source, orientation)
    assert far.status.tolist() == ["unmatched"] and np.isnan(far.tensors).all()
    invalid = map_solids(
        target, source, OrientationData(np.array([10]), np.diag([1, 1, 1])[None])
    )
    assert (
        invalid.report()["unmatched"] == 1 and invalid.provenance["source_invalid"] == 1
    )


def test_connected_fill_is_synchronous_and_never_crosses_disconnected_regions():
    a = np.full((5, 3, 3), np.nan)
    a[0] = np.diag([0.8, 0.1, 0.1])
    a[3] = np.diag([0.2, 0.7, 0.1])
    state = np.array(["accepted", "unmatched", "unmatched", "accepted", "unmatched"])
    out, status = fill_connected(a, state, [(0, 1), (1, 2), (2, 3)])
    np.testing.assert_allclose(out[1], a[0])
    np.testing.assert_allclose(out[2], a[3])
    assert status.tolist() == ["accepted", "filled", "filled", "accepted", "unmatched"]
    assert np.isnan(out[4]).all() and np.isnan(a[1]).all()


def test_orientation_validation_axes_and_signless_glyphs():
    a = np.array(
        [
            np.diag([0.7, 0.2, 0.1]),
            np.eye(3) / 3,
            np.diag([1.1, -0.1, 0]),
            np.diag([0.3, 0.3, 0.3]),
        ]
    )
    valid, reason = validate_orientation(a)
    assert valid.tolist() == [True, True, False, False]
    assert reason.tolist() == ["accepted", "accepted", "not_psd", "trace"]
    axes = principal_axes(a)
    assert axes.degenerate[1, 0] and not axes.degenerate[0, 0]
    assert np.linalg.det(axes.axes[0]) == pytest.approx(1)
    indices, segments = fibre_segments(np.zeros((4, 3)), a, 1, scale=2, density=1)
    assert indices.tolist() == [0]
    np.testing.assert_allclose(segments[0], [[-1, 0, 0], [1, 0, 0]])


def test_depth_integral_and_paired_dd_wall():
    z = np.array([-1.0, 0.0, 1.0])
    profile = np.array(
        [np.diag([0.8, 0.1, 0.1]), np.diag([0.2, 0.7, 0.1]), np.diag([0.8, 0.1, 0.1])]
    )
    np.testing.assert_allclose(
        profile_average(z, profile, -1, 1), np.diag([0.5, 0.4, 0.1])
    )
    np.testing.assert_allclose(
        profile_average(z, profile, -0.5, 0.5), np.diag([0.35, 0.55, 0.1])
    )
    cube = cube_mesh()
    conn = ((0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7))
    wall = MoldflowMesh(
        cube.node_ids,
        cube.points,
        np.arange(1, 5),
        ("triangle",) * 4,
        conn,
        np.ones(4, int),
        "mm",
    )
    data = OrientationData(np.arange(1, 5), np.tile(profile, (4, 1, 1, 1)), z, 4010)
    mapper = LayeredWall(wall, data)
    assert np.isfinite(mapper.height).all()
    mapped = mapper.map_solids(cube)
    assert mapped.status.tolist() == ["accepted"]
    np.testing.assert_allclose(mapped.tensors[0], np.diag([0.5, 0.4, 0.1]), atol=1e-12)


def test_mixed_shell_part_refused():
    mesh = cube_mesh()
    shell = MoldflowMesh(
        mesh.node_ids,
        mesh.points,
        np.array([1]),
        ("quad",),
        ((0, 1, 2, 3),),
        np.array([1]),
        "mm",
    )
    with pytest.raises(ValueError, match="solid part"):
        map_solids(
            shell, mesh, OrientationData(np.array([10]), np.diag([0.7, 0.2, 0.1])[None])
        )
