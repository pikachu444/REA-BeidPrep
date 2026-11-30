"""Independent authored meshes and recorded original geometric observations."""
import json
from pathlib import Path
import numpy as np
import pytest
from caelab_prep.reconstruction.fibre.moldflow import MoldflowMesh
from caelab_prep.reconstruction.fibre.mapping import SolidGeometry
from caelab_prep.reconstruction.fibre.cutout import inspect_cutout, occurrence_mean_edge, contained_mask


def grid(shape, lo=(0, 0, 0), hi=None, *, tetra=False, unit="mm"):
    hi = shape if hi is None else hi
    axes = [np.linspace(a, b, n + 1) for a, b, n in zip(lo, hi, shape)]
    points = np.array([(x, y, z) for z in axes[2] for y in axes[1] for x in axes[0]])
    def index(i, j, k):
        return (k * (shape[1] + 1) + j) * (shape[0] + 1) + i
    cells = []
    for k in range(shape[2]):
        for j in range(shape[1]):
            for i in range(shape[0]):
                corners = (index(i,j,k), index(i+1,j,k), index(i+1,j+1,k), index(i,j+1,k),
                           index(i,j,k+1), index(i+1,j,k+1), index(i+1,j+1,k+1), index(i,j+1,k+1))
                if tetra:
                    # Six tetrahedra around the cube's 0--6 diagonal.
                    for perimeter in ((1,2), (2,3), (3,7), (7,4), (4,5), (5,1)):
                        cells.append(tuple(corners[v] for v in (0,*perimeter,6)))
                else:
                    cells.append(corners)
    return MoldflowMesh(np.arange(len(points))+1, points, np.arange(len(cells))*3+71,
                        ("tetra" if tetra else "hexahedron",)*len(cells), tuple(cells),
                        np.ones(len(cells),dtype=int), unit)


@pytest.fixture(scope="module")
def recorded():
    file = Path(__file__).parent / "fixtures" / "cutout_oracle.json"
    return {case["name"]:case for case in json.loads(file.read_text())["cases"]}


@pytest.mark.parametrize("name,shape,lo,hi,source_shape", [
    ("interior_small", (1,1,1), (5.9,5.9,5.9), (6.1,6.1,6.1), (12,12,12)),
    ("mould_wall", (1,1,1), (0,5.9,5.9), (.2,6.1,6.1), (12,12,12)),
    ("coincident", (2,2,2), (0,0,0), (2,2,2), (2,2,2)),
    ("half", (2,4,4), (0,0,0), (2,4,4), (4,4,4)),
    ("outside", (1,1,1), (8,8,8), (9,9,9), (2,2,2)),
])
def test_original_authored_mesh_cutout_observations(recorded,name,shape,lo,hi,source_shape):
    target,source = grid(shape,lo,hi), grid(source_shape,tetra=True)
    before = source.points.copy(), target.points.copy()
    plan = inspect_cutout(target, source)
    expected = recorded[name]
    assert plan.overlap.ok == expected["overlap"]["ok"]
    assert plan.overlap.fe_covered == pytest.approx(expected["overlap"]["fe_covered"])
    assert plan.overlap.mf_covered == pytest.approx(expected["overlap"]["mf_covered"])
    assert occurrence_mean_edge(target) == pytest.approx(expected["target_edge"])
    assert occurrence_mean_edge(source) == pytest.approx(expected["source_edge"])
    if plan.mode == "submodel":
        assert set(plan.cut_faces) == {(i,tuple(nodes)) for i,nodes in expected["cut_faces"]}
        assert not plan.planes  # A machined specimen does not clip its parent moulding.
    assert len(plan.planes) == len(expected["planes"])
    for actual, reference in zip(plan.planes,expected["planes"]):
        assert actual.normal == pytest.approx(reference["normal"])
        assert actual.offset == pytest.approx(reference["offset"])
        assert actual.n_faces == reference["n_faces"]
        assert actual.area == pytest.approx(reference["area"])
        assert actual.share == pytest.approx(reference["share"])
    np.testing.assert_array_equal(source.points,before[0])
    np.testing.assert_array_equal(target.points,before[1])


def test_mould_wall_is_not_reclassified_as_machined_surface(recorded):
    target = grid((1,1,1),(0,5.9,5.9),(.2,6.1,6.1))
    source = grid((12,12,12),tetra=True)
    geometry = SolidGeometry(target)
    plan = inspect_cutout(target,source,target_geometry=geometry)
    survivors = [(cell,vertices,normal) for cell,vertices,normal,centre in geometry.boundary_faces
                 if (cell,tuple(sorted(vertices))) not in plan.cut_faces]
    assert len(survivors) == 1
    np.testing.assert_array_equal(survivors[0][2],[-1,0,0])


def test_explicit_source_units_and_reused_geometry_give_identical_plan():
    from dataclasses import replace
    source = grid((4,4,4),tetra=True)
    source_m = replace(source,points=source.points/1000,unit="m")
    target = grid((2,4,4))
    a = inspect_cutout(target,source)
    b = inspect_cutout(target,source_m,target_geometry=SolidGeometry(target),source_geometry=SolidGeometry(source_m))
    assert a == b


def test_containment_barycentric_tolerance_is_not_a_bounding_box():
    source = MoldflowMesh(np.arange(1,5),np.eye(4,3,k=-1),np.array([71]),("tetra",),((0,1,2,3),),np.array([1]),"mm")
    actual = contained_mask([[.2,.2,.2],[.9,.9,.9],[-.04,.2,.2],[-.06,.2,.2]],source)
    assert actual.tolist() == [True,False,True,False]


@pytest.mark.parametrize("distance,angle",[(0,30),(1,0),(1,91),(np.inf,30),(1,np.nan)])
def test_invalid_detection_parameters_refuse(distance,angle):
    mesh = grid((1,1,1))
    with pytest.raises(ValueError):
        inspect_cutout(mesh,mesh,distance_factor=distance,angle_limit=angle)


def test_occurrence_mean_is_not_unique_edge_mean():
    source=grid((2,2,2),tetra=True)
    unique=set()
    for row in source.connectivity:
        for i in range(4):
            for j in range(i):
                unique.add(tuple(sorted((row[i],row[j]))))
    unique_mean=np.mean([np.linalg.norm(source.points[a]-source.points[b]) for a,b in unique])
    assert occurrence_mean_edge(source) == pytest.approx(1.2600796553858444)
    assert abs(occurrence_mean_edge(source)-unique_mean) > .01


@pytest.mark.parametrize("angle,expected_warn",[(0,False),(9,False),(30,True)])
def test_original_reflected_fibre_direction_observations(angle,expected_warn):
    from caelab_prep.reconstruction.fibre.moldflow import OrientationData
    from caelab_prep.reconstruction.fibre.cutout import orientation_asymmetry,CutPlane
    source=grid((4,4,4),tetra=True)
    radians=np.deg2rad(angle)
    r=np.array([[np.cos(radians),-np.sin(radians),0],[np.sin(radians),np.cos(radians),0],[0,0,1]])
    base=np.diag([.7,.2,.1]); rotated=r@base@r.T
    values=np.array([base if point[0]<2 else rotated for point in source.centres()])
    result=orientation_asymmetry(source,OrientationData(source.element_ids,values),CutPlane((1.,0.,0.),2.,16,16.,.25))
    assert result["n"] == result["valid_pairs"] == 128
    assert result["median"] == pytest.approx(angle,abs=1e-12)
    assert result["p90"] == pytest.approx(angle,abs=1e-12)
    assert result["warn"] == expected_warn


def test_isotropic_tensors_do_not_claim_symmetry_and_invalid_rows_remain_reported():
    from caelab_prep.reconstruction.fibre.moldflow import OrientationData
    from caelab_prep.reconstruction.fibre.cutout import orientation_asymmetry,CutPlane
    source=grid((4,4,4),tetra=True)
    values=np.tile(np.eye(3)/3,(len(source.element_ids),1,1))
    result=orientation_asymmetry(source,OrientationData(source.element_ids,values),CutPlane((1.,0.,0.),2.,16,16.,.25))
    assert result["status"] == "unavailable" and result["n"] == 0
    assert result["median"] is None and not result["warn"]
    values[:]=np.nan
    result=orientation_asymmetry(source,OrientationData(source.element_ids,values),CutPlane((1.,0.,0.),2.,16,16.,.25))
    assert result["valid_pairs"] == 0 and result["matched"] == 128


def test_reused_geometry_cannot_mix_mesh_ownership():
    a,b=grid((1,1,1)),grid((1,1,1),(5,5,5),(6,6,6))
    with pytest.raises(ValueError,match="belong"):
        inspect_cutout(a,a,target_geometry=SolidGeometry(b))
    with pytest.raises(ValueError,match="belong"):
        contained_mask([[0,0,0]],a,source_geometry=SolidGeometry(b))


def test_memory_refusal_precedes_mesh_or_containment_allocation(monkeypatch):
    from caelab_prep.reconstruction.fibre import cutout
    from caelab_prep.application.storage import ResourceCapacityError
    source=grid((1,1,1))
    def reject(*args,**kwargs):
        raise ResourceCapacityError('RESOURCE_LIMIT','Own capacity fixture')
    monkeypatch.setattr(cutout,'require_memory',reject)
    with pytest.raises(ResourceCapacityError,match='capacity'):
        inspect_cutout(source,source)
    with pytest.raises(ResourceCapacityError,match='capacity'):
        contained_mask([[.2,.2,.2]],source)


def test_mapping_integration_uses_direct_cutout_sample_instead_of_empty_or_fill(recorded):
    from caelab_prep.reconstruction.fibre.mapping import map_solids,map_part
    from caelab_prep.reconstruction.fibre.moldflow import OrientationData
    target=grid((1,1,1),(5.9,5.9,5.9),(6.1,6.1,6.1))
    source=grid((12,12,12),tetra=True)
    orientation=OrientationData(source.element_ids,np.tile(np.diag([.7,.2,.1]),(len(source.element_ids),1,1)))
    plain=map_solids(target,source,orientation)
    inspected=map_part(target,source,orientation)
    assert plain.status.tolist()==['unmatched']
    assert inspected.status.tolist()==['accepted']
    assert inspected.source_ids[0] in set(source.element_ids)
    np.testing.assert_array_equal(inspected.tensors[0],np.diag([.7,.2,.1]))
    assert inspected.provenance['cutout']['cut_faces']==6
    assert inspected.provenance['cutout']['planes']==[]
    assert inspected.provenance['cutout']['overlap']['mf_covered']==pytest.approx(recorded['interior_small']['overlap']['mf_covered'])


def test_mapping_integration_preserves_outward_clip_and_exposes_asymmetry():
    from caelab_prep.reconstruction.fibre.mapping import map_part
    from caelab_prep.reconstruction.fibre.moldflow import OrientationData
    source=grid((4,4,4),tetra=True)
    target=grid((2,4,4))
    centres=source.centres();values=np.array([np.diag([.7,.2,.1]) if p[0]<2 else np.diag([.2,.7,.1]) for p in centres])
    result=map_part(target,source,OrientationData(source.element_ids,values))
    assert (result.status=='accepted').all()
    rows={int(eid):i for i,eid in enumerate(source.element_ids)}
    assert all(centres[rows[int(eid)],0]<2 for eid in result.source_ids)
    assert result.provenance['orientation_asymmetry']['warn']
    assert result.provenance['orientation_asymmetry']['median']==90
    assert result.provenance['cutout']['planes'][0]['normal']==(1.,0.,0.)


def test_absent_orientation_cells_cannot_supply_containment_or_boundary_geometry():
    from caelab_prep.reconstruction.fibre.mapping import map_part
    from caelab_prep.reconstruction.fibre.moldflow import OrientationData
    source=grid((4,4,4),tetra=True)
    target=grid((1,1,1),(3,3,3),(4,4,4))
    selected=source.centres()[:,0]<2
    orientation=OrientationData(source.element_ids[selected],np.tile(np.diag([.7,.2,.1]),(sum(selected),1,1)))
    with pytest.raises(ValueError,match='contained'):
        map_part(target,source,orientation)


def test_warped_hex_polygon_normals_match_original_and_cutout_detector():
    from caelab_prep.reconstruction.fibre.cutout import _boundary_samples
    record=json.loads((Path(__file__).parent/'fixtures/warped_mapping_oracle.json').read_text())
    mesh=MoldflowMesh(np.arange(1,9),np.asarray(record['points']),np.array([71]),
        ('hexahedron',),(tuple(range(8)),),np.array([1]),'mm')
    geometry=SolidGeometry(mesh)
    actual={tuple(sorted(vertices)):normal for cell,vertices,normal,centre in geometry.boundary_faces}
    keys,normals,areas,centres=_boundary_samples(mesh,geometry)
    samples={key[1]:(normal,area,centre) for key,normal,area,centre in zip(keys,normals,areas,centres)}
    for vertices,normal,area,centre in zip(record['face_vertices'],record['normals'],record['areas'],record['sample_centres']):
        key=tuple(sorted(vertices))
        np.testing.assert_allclose(actual[key],normal,rtol=2e-14,atol=1e-15)
        np.testing.assert_allclose(samples[key][0],normal,rtol=2e-14,atol=1e-15)
        assert samples[key][1]==pytest.approx(area)
        np.testing.assert_allclose(samples[key][2],centre,rtol=2e-14,atol=1e-15)
    assert geometry.mean_edge==pytest.approx(record['mean_edge'])
