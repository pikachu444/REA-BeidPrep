"""Make common section frames, shaded source surfaces and uniform Tet sections from HexMe VTKs."""

import argparse
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
import mmap
import os
from pathlib import Path

import numpy as np


MANIFEST = Path(__file__).resolve().parents[2] / "docs/research/adaptive-hex/hexme-uniform-catalog.json"


def _json(path, data):
    stage = path.with_suffix(".part.json")
    stage.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf8")
    stage.replace(path)


def _lines_at(data, marker):
    index = data.find(b"\n" + marker)
    if index < 0:
        raise ValueError(f"Missing VTK section {marker!r}")
    end = data.find(b"\n", index+1)
    return index+1, end+1, data[index+1:end].split()


def _verify(path, entry):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(4 << 20):
            h.update(block)
    if path.stat().st_size != entry["bytes"] or h.hexdigest() != entry["sha256"]:
        raise ValueError(f"Input differs from the pinned HexMe artifact {path.name}")


def _points(data):
    if b"\nASCII\nDATASET UNSTRUCTURED_GRID\n" not in data[:128]:
        raise ValueError("Expected an original ASCII HexMe unstructured grid")
    _, start, header = _lines_at(data, b"POINTS ")
    end, begins, cell_header = _lines_at(data, b"CELLS ")
    n = int(header[1])
    xyz = np.fromstring(data[start:end], dtype=np.float64, sep=" ")
    if len(xyz) != 3*n or not np.isfinite(xyz).all():
        raise ValueError("Incomplete or non-finite HexMe coordinates")
    return xyz.reshape(-1, 3), begins, int(cell_header[1])


def _tet_samples(data, start_cells, end_cells):
    start = data.find(b"\n4 ", start_cells-1, end_cells)
    if start < 0:
        raise ValueError("No actual Tet in input")
    start += 1
    offsets = np.linspace(start, end_cells-256 if end_cells-start>256 else start, 2048, dtype=np.int64)
    rows = []
    for offset in offsets:
        pos = start if offset == start else data.find(b"\n", int(offset), end_cells) + 1
        if pos <= 0:
            continue
        line = data[pos:data.find(b"\n", pos, end_cells)].split()
        if len(line) == 5 and line[0] == b'4':
            rows.append([int(n) for n in line[1:]])
    if not rows:
        raise ValueError("Could not choose an interior material witness")
    return np.asarray(rows, dtype=np.int64)


def _sign(v):
    return -v if v[np.argmax(np.abs(v))] < 0 else v


def _frame(xyz, tets):
    """Place a wide section through an actual, positive-volume material cell."""
    probe = xyz[::max(1, len(xyz)//24000)]
    _, dirs = np.linalg.eigh(np.cov(probe.T))
    u, middle, short = [_sign(dirs[:, i]) for i in (2, 1, 0)]
    normal = short + .073 * middle + .041 * u
    normal /= np.linalg.norm(normal)
    u -= np.dot(u, normal) * normal
    u /= np.linalg.norm(u)
    v = np.cross(normal, u)
    p = xyz[tets]
    vectors = p[:, 1:] - p[:, :1]
    positive = np.abs(np.einsum("ij,ij->i", vectors[:,0],np.cross(vectors[:,1],vectors[:,2]))) > 0
    p, tets = p[positive], tets[positive]
    if not len(tets):
        raise ValueError("No positive-volume source Tet witness")
    depth = p @ normal
    centers = p.mean(axis=1)
    depths = depth.mean(axis=1)
    trials = np.quantile(depths, np.linspace(.21, .79, 17))
    distance = np.abs(trials - np.median(depths)) / max(float(np.ptp(depths)), np.finfo(float).tiny)
    hit = np.sum((depth.min(axis=1)[:,None] < trials) & (depth.max(axis=1)[:,None] > trials), axis=0)
    level = trials[np.argmax(hit * (1 - .30*distance))]
    best = np.argmin(np.abs(depths - level))
    return centers[best], np.asarray([u, v, normal]), tets[best]


def prepare_frame(job):
    entry, source, target = job
    source = Path(source)
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)
    spec = entry["official_uniform_tets"]
    _verify(source, spec)
    with source.open("rb") as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
        xyz, start_cells, count = _points(data)
        end_cells = _lines_at(data, b"CELL_TYPES ")[0]
        tets = _tet_samples(data, start_cells, end_cells)
        origin, axes, witness = _frame(xyz, tets)
    frame = {"mesh_id": entry["id"], "origin": origin.tolist(), "axes": axes.tolist(),
             "bounds": [*xyz.min(axis=0).tolist(), *xyz.max(axis=0).tolist()],
             "units": "original published VTK coordinate units", "source_url": spec["url"],
             "source_file": spec["name"], "source_sha256": spec["sha256"], "source_bytes": spec["bytes"],
             "points": len(xyz), "vtk_cell_count": count, "witness_tet_node_indices": witness.tolist(),
             "orientation": "Rows u,v,n. Project (x-origin) on u,v; n is the cutting-plane normal.",
             "plane_method": "Slightly oblique shortest PCA axis; section occupancy estimated on real Tet samples; origin inside an actual Tet."}
    _json(target/"frame.json", frame)
    return entry["id"]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("official", type=Path, help="Folder containing the uniform official VTKs")
    p.add_argument("output", type=Path)
    p.add_argument("--phase", choices=("frames", "assets", "all"), default="all")
    p.add_argument("--workers", type=int, choices=(1, 2), default=1)
    p.add_argument("--id", action="append", help="Restrict to named original source ID(s)")
    args = p.parse_args()
    entries = json.loads(MANIFEST.read_text(encoding="utf8"))["models"]
    if args.id:
        if set(args.id) - {e["id"] for e in entries}:
            raise ValueError("Unknown original CAD identifier")
        entries = [e for e in entries if e["id"] in args.id]
    jobs = [(e, args.official/e["official_uniform_tets"]["name"], args.output/e["id"]) for e in entries]
    for phase in (("frames", "assets") if args.phase=="all" else (args.phase,)):
        task = prepare_frame if phase == "frames" else prepare_assets
        # The largest official VTK alone is 913 MB. Run it serially independent
        # of parallel processing of the small and medium inputs.
        standard = [job for job in jobs if job[0]["official_uniform_tets"]["bytes"] < 350_000_000]
        large = [job for job in jobs if job not in standard]
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            for key in pool.map(task, standard):
                print(phase, key, flush=True)
        for job in large:
            print(phase, task(job), flush=True)


def _read_cells(data, begin, end, arity, count, n_points):
    result = np.empty((count, arity), np.int32) if arity in (3, 4) else None
    made = 0
    while begin < end:
        stop = min(begin + (4 << 20), end)
        if stop < end:
            stop = data.find(b"\n", stop, end) + 1 or end
        block = np.fromstring(data[begin:stop], dtype=np.int32, sep=" ")
        begin = stop
        if not len(block):
            break
        if len(block) % (arity + 1):
            raise ValueError("Truncated VTK connectivity record")
        block = block.reshape(-1, arity + 1)
        if np.any(block[:, 0] != arity) or block[:, 1:].min() < 0 or block[:, 1:].max() >= n_points:
            raise ValueError("Invalid HexMe VTK cell arity or reference")
        if result is not None:
            result[made:made+len(block)] = block[:, 1:]
        made += len(block)
    if made != count:
        raise ValueError("VTK cell family count differs from its connectivity")
    return result


def _source_cells(data, start, total_count, n_points):
    end, type_begin, type_header = _lines_at(data, b"CELL_TYPES ")
    type_end, meta_begin, meta_header = _lines_at(data, b"CELL_DATA ")
    types = np.fromstring(data[type_begin:type_end], dtype=np.uint8, sep=" ")
    if len(types) != total_count or int(type_header[1]) != total_count or int(meta_header[1]) != total_count:
        raise ValueError("VTK cell inventory mismatch")
    rows = np.r_[0, np.flatnonzero(types[1:] != types[:-1]) + 1, total_count]
    arities = {1: 1, 3: 2, 5: 3, 10: 4}
    kinds = [int(types[i]) for i in rows[:-1]]
    if sorted(set(kinds)) != kinds or 5 not in kinds or 10 not in kinds or set(kinds)-set(arities):
        raise ValueError("Expected tagged HexMe points, lines, triangles, and tetrahedra in source order")
    begins = [data.find(b"\n" + str(arities[k]).encode() + b" ", start-1, end)+1 for k in kinds]
    if min(begins) < start or begins != sorted(begins):
        raise ValueError("HexMe cell types do not delimit their original cell blocks")
    blocks = {}
    for kind, a, b, first, last in zip(kinds, begins, begins[1:]+[end], rows, rows[1:]):
        blocks[kind] = _read_cells(data, a, b, arities[kind], int(last-first), n_points)
    face_index = kinds.index(5)
    need = rows[face_index+1]
    second = data.find(b"\n", meta_begin)
    third = data.find(b"\n", second+1)
    if data[meta_begin:second].split()[:3] != [b"SCALARS", b"CellEntityIds", b"int"] or data[second+1:third].strip() != b"LOOKUP_TABLE default":
        raise ValueError("Original VTK has no CAD entity IDs")
    start = third+1
    tags = []
    have = 0
    while have < need:
        stop = min(start+(1 << 20), len(data))
        if stop < len(data):
            stop = data.find(b"\n", stop)+1 or len(data)
        chunk = np.fromstring(data[start:stop], dtype=np.int32, sep=" ")
        if not len(chunk):
            raise ValueError("Incomplete CAD entity IDs")
        tags.append(chunk)
        have += len(chunk)
        start = stop
    cad_tags = np.concatenate(tags)[rows[face_index]:need]
    return blocks[5], cad_tags, blocks[10], {str(k):int(b-a) for k,a,b in zip(kinds, rows, rows[1:])}


def _exterior(xyz, triangles, cad_tags, tets):
    """Keep tagged original triangles with exactly one Tet owner; orient out of material."""
    triples = np.sort(triangles, axis=1)
    dtype = np.dtype([("a", "<i4"), ("b", "<i4"), ("c", "<i4")])
    as_keys = lambda rows: np.ascontiguousarray(rows, dtype="<i4").view(dtype).ravel()
    keys = as_keys(triples)
    order = np.argsort(keys)
    sorted_keys = keys[order]
    if np.any(sorted_keys[1:] == sorted_keys[:-1]):
        raise ValueError("Duplicate CAD triangle node set in the published source")
    surface_nodes = np.zeros(len(xyz), bool)
    surface_nodes[triangles.ravel()] = True
    hits = np.zeros(len(triangles), np.int32)
    apex = np.full(len(triangles), -1, np.int32)
    volume = 0.
    for start in range(0, len(tets), 65000):
        batch = tets[start:start+65000]
        points = xyz[batch]
        edge = points[:, 1:] - points[:, :1]
        volume += float(np.abs(np.einsum("ij,ij->i", edge[:,0],np.cross(edge[:,1],edge[:,2]))).sum())/6
        marked = surface_nodes[batch]
        near = marked.sum(axis=1)>=3
        subset, marked = batch[near], marked[near]
        for i in range(4):
            other = [j for j in range(4) if j!=i]
            rows = subset[np.all(marked[:, other], axis=1)]
            if not len(rows):
                continue
            possible = as_keys(np.sort(rows[:, other], axis=1))
            where = np.minimum(np.searchsorted(sorted_keys, possible), len(sorted_keys)-1)
            valid = possible == sorted_keys[where]
            indices = order[where[valid]]
            np.add.at(hits, indices, 1)
            apex[indices] = rows[valid, i]
    if np.any((hits < 1) | (hits > 2)):
        raise ValueError("Tagged CAD triangle has no unambiguous source Tet incidence")
    external = hits == 1
    surface = triangles[external].copy()
    face_tags = cad_tags[external]
    p = xyz[surface]
    normals = np.cross(p[:,1]-p[:,0], p[:,2]-p[:,0])
    backwards = np.einsum("ij,ij->i", normals, xyz[apex[external]]-p[:,0])>0
    surface[backwards] = surface[backwards, ::-1]
    center = xyz[surface[0,0]]
    pa,pb,pc = (xyz[surface[:,j]] - center for j in range(3))
    skin_volume = np.einsum("ij,ij->",pa,np.cross(pb,pc))/6
    relative_error = abs(float(skin_volume) - volume)/volume
    if relative_error > 5e-6:
        raise ValueError(f"Tagged one-owner shell does not enclose the Tet volume: {relative_error}")
    return surface, face_tags, {"outside_triangles":len(surface), "shared_cad_triangles":int(np.sum(hits==2)),
                                "tet_volume":volume, "oriented_skin_volume":float(skin_volume),
                                "relative_volume_difference":relative_error}


def _unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), np.finfo(float).tiny)


def _render_surface(xyz, tris, cad, frame, output):
    """Orthographic, depth-tested source triangles; normals interpolate only on the same CAD tag."""
    from PIL import Image
    u,v,n = np.asarray(frame["axes"])
    view = _unit(.54*u - .64*v + 1.15*n)
    right = _unit(u-np.dot(u, view)*view)
    up = _unit(np.cross(view, right))
    light = _unit(-.49*right + .71*up + .72*view)
    half_vector = _unit(light + view)
    unit_normals = np.cross(xyz[tris[:,1]]-xyz[tris[:,0]], xyz[tris[:,2]]-xyz[tris[:,0]])
    # A node shared by two separate CAD faces has two independent normals.
    keys = (tris.astype(np.int64) << 32) + cad.astype(np.int64)[:,None]
    _, indices = np.unique(keys.ravel(), return_inverse=True)
    sums = np.zeros((indices.max()+1, 3))
    np.add.at(sums, indices, np.repeat(unit_normals, 3, axis=0))
    smooth = _unit(sums)
    diffuse = np.maximum(smooth @ light, 0)
    specular = np.maximum(smooth @ half_vector, 0)**26
    intensity = .47 + .58*diffuse + .22*specular
    front = unit_normals @ view > 0
    visible = tris[front]
    luminance = intensity[indices.reshape(-1,3)[front]]
    width, height, factor = 512, 384, 2
    w,h = width*factor,height*factor
    local = (xyz-np.asarray(frame["origin"])) @ np.asarray([right, -up, view]).T
    outside = local[np.unique(tris)]
    lo,hi = outside[:,:2].min(axis=0),outside[:,:2].max(axis=0)
    scale = min(.88*w/(hi[0]-lo[0]), .86*h/(hi[1]-lo[1]))
    local[:,:2] = (local[:,:2] - (lo+hi)/2)*scale + [w/2,h/2]
    points = local[visible]
    z = points[:,:,2]
    x,y = points[:,:,0],points[:,:,1]
    x0,y0 = np.maximum(np.ceil(x.min(1)-.5).astype(int),0),np.maximum(np.ceil(y.min(1)-.5).astype(int),0)
    x1,y1 = np.minimum(np.floor(x.max(1)-.5).astype(int),w-1),np.minimum(np.floor(y.max(1)-.5).astype(int),h-1)
    widths = np.maximum(x1-x0+1,0)
    area = widths*np.maximum(y1-y0+1,0)
    ends = np.cumsum(area, dtype=np.int64)
    depthbuf = np.full(w*h, -np.inf)
    colors = np.zeros((w*h,4), np.uint8)
    first=0
    color = np.array([116.,153.,164.])
    while first<len(area):
        end = min(len(area), max(first+1, int(np.searchsorted(ends, (ends[first-1] if first else 0)+260000, side="right"))))
        which = np.repeat(np.arange(first,end), area[first:end])
        if len(which):
            delta = np.arange(len(which)) - np.repeat(np.cumsum(area[first:end])-area[first:end],area[first:end])
            px,py = x0[which]+delta%widths[which], y0[which]+delta//widths[which]
            a,b,c = (x[which,j] for j in range(3))
            d,e,f = (y[which,j] for j in range(3))
            den = (e-f)*(a-c)+(c-b)*(d-f)
            with np.errstate(divide="ignore",invalid="ignore"):
                w0 = ((e-f)*(px+.5-c)+(c-b)*(py+.5-f))/den
                w1 = ((f-d)*(px+.5-c)+(a-c)*(py+.5-f))/den
            w2 = 1-w0-w1
            inside = (w0>=-1e-10)&(w1>=-1e-10)&(w2>=-1e-10)
            ids = (py*w+px)[inside]
            bary = np.column_stack((w0[inside],w1[inside],w2[inside]))
            face = which[inside]
            distance = np.einsum("ij,ij->i",bary,z[face])
            np.maximum.at(depthbuf,ids,distance)
            seen = distance == depthbuf[ids]
            bright = np.einsum("ij,ij->i",bary[seen],luminance[face[seen]])
            colors[ids[seen],:3] = np.clip(bright[:,None]*color,0,255).astype(np.uint8)
            colors[ids[seen],3]=255
        first=end
    image=Image.fromarray(colors.reshape(h,w,4)).resize((width,height),Image.Resampling.LANCZOS)
    if image.getchannel("A").getbbox() is None:
        raise ValueError("The shaded source surface is blank")
    image.save(output, format="PNG", optimize=True)
    return {"width":width,"height":height,"orthographic_view_towards_camera":view.tolist(),"image_x_axis":right.tolist(),
            "image_y_axis_up":up.tolist(),"method":"Supersampled orthographic z-buffer of original one-owner faces with normals averaged within each CAD tag."}


def prepare_assets(job):
    from hexme_gallery_section import save_section
    entry, source, target = job
    target=Path(target)
    frame=json.loads((target/"frame.json").read_text(encoding="utf8"))
    spec=entry["official_uniform_tets"]
    if frame["source_sha256"] != spec["sha256"]:
        raise ValueError("Frame was produced from a different source")
    source=Path(source)
    _verify(source,spec)
    with source.open("rb") as stream, mmap.mmap(stream.fileno(),0,access=mmap.ACCESS_READ) as data:
        xyz, begin, count = _points(data)
        triangles,cad,tets,counts = _source_cells(data,begin,count,len(xyz))
    surface,tags,skin = _exterior(xyz,triangles,cad,tets)
    render = _render_surface(xyz,surface,tags,frame,target/"surface.part.png")
    output=target/"reference.part.npz"
    section_count=save_section(xyz,{4:tets},frame,output)
    if not section_count:
        raise ValueError("The material-witness plane missed the original Tet mesh")
    (target/"surface.part.png").replace(target/"surface.png")
    output.replace(target/"reference.npz")
    _json(target/"meta.json",{"mesh_id":entry["id"],"official_vtk_file":spec["name"],"official_vtk_sha256":spec["sha256"],
          "official_vtk_bytes":spec["bytes"],"official_vtk_url":spec["url"],"points":len(xyz), "vtk_cells_by_type":counts,
          "tetrahedra":len(tets),"tagged_triangles":len(triangles),"exterior_cad_face_tags":np.unique(tags).tolist(),
          "shell_method":"Original author-tagged triangle records, retained only if matched to exactly one Tet face; checked oriented shell flux against the sum of all Tet volumes.",
          "shell":skin,"render":render,"section_polygon_count":section_count,"section_family":4,
          "section_cell_index":"Zero-based row among all official source tetrahedra."})
    return entry["id"]


if __name__ == "__main__":
    main()
