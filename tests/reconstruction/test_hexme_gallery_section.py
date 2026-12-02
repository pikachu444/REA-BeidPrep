from pathlib import Path
import sys

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/reconstruction"))
from hexme_gallery_section import save_section


def cut(tmp_path, points, cells, origin, axes=np.eye(3)):
    output = tmp_path / "cut.npz"
    count = save_section(points, cells, {"origin": origin, "axes": axes}, output)
    with np.load(output) as archive:
        offsets = archive["offsets"]
        assert len(offsets) == count + 1
        arr = archive["vertices"]
        return [arr[a:b] for a, b in zip(offsets, offsets[1:])], archive["cell_index"], archive["family"]


def area(poly):
    return abs(np.dot(poly[:,0], np.roll(poly[:,1],-1))
               - np.dot(poly[:,1], np.roll(poly[:,0],-1))) / 2


def test_two_hexes_share_one_coplanar_face(tmp_path):
    xy = np.array([[0,0],[1,0],[1,1],[0,1]])
    points = np.concatenate([np.column_stack([xy, np.full(4, z)]) for z in (0,1,2)])
    cells = {5: np.array([range(8), range(4,12)])}
    polys, indices, kind = cut(tmp_path, points, cells, [0,0,1])
    assert len(polys) == 1 and area(polys[0]) == pytest.approx(1)
    assert indices.tolist() == [0] and kind.tolist() == [5]
    assert not cut(tmp_path, points, cells, [0,0,3])[0]


@pytest.mark.parametrize("family,points,target", [
    (4, [[0,0,0],[1,0,0],[0,1,0],[0,0,1]], .125),
    (7, [[0,0,0],[1,0,0],[1,1,0],[0,1,0],[.5,.5,1]], .25),
])
def test_rigid_motion_preserves_section_area_and_indices(tmp_path, family, points, target):
    angle = np.deg2rad(40)
    axes = np.array([[1,0,0],[0,np.cos(angle),np.sin(angle)],[0,-np.sin(angle),np.cos(angle)]])
    offset = [23,-17,14]
    points = np.array(points) @ axes + offset
    origin = np.array([0,0,.5]) @ axes + offset
    polys, indices, types = cut(tmp_path, points, {family:np.arange(len(points))[None,:]}, origin, axes)
    assert [area(p) for p in polys] == pytest.approx([target])
    assert indices.tolist() == [0] and types.tolist() == [family]


def test_single_tangent_vertex_yields_no_face_and_invalid_family_is_explicit(tmp_path):
    pts = np.array([[0,0,0],[1,0,0],[0,1,0],[0,0,1]])
    cells = {4:np.array([[0,1,2,3]])}
    assert not cut(tmp_path, pts, cells, [0,0,1])[0]
    with pytest.raises(ValueError, match="Unsupported volume"):
        cut(tmp_path, pts, {11: cells[4]}, [0,0,.2])
