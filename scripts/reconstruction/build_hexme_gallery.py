"""Render explicitly sourced, common-plane HexMe sections in original coordinates."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy.ndimage import distance_transform_edt

from hexme_gallery_section import save_section

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from caelab_prep.adapters.msh_worker import read_msh

CATALOG = ROOT / "docs/research/adaptive-hex/hexme-uniform-catalog.json"
FILL = {4: "#ccd7e2", 5: "#70bfb2", 6: "#a58bb6", 7: "#f2bc65"}
EDGE = {4: "#688093", 5: "#26716f", 6: "#786389", 7: "#946730"}
ALERT = "#d64d77"
INK, MUTED = "#18334a", "#526778"
BG, PAPER = "#edf2f5", "#ffffff"
PANEL_W, PANEL_H = 626, 343


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def font(size, bold=False):
    # Pillow resolves font names using the system's installed DejaVu family.
    return ImageFont.truetype("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf", size)


def hybrid_cut(folder, frame, frame_hash):
    meta = read(folder / "meta.json")
    if meta["status"] != "mixed":
        return None
    msh = folder / meta["mesh_path"]
    if digest(msh) != meta["mesh_sha256"]:
        raise ValueError(f"MSH differs from its reopened product record: {msh}")
    output = folder / "section.npz"
    provenance = folder / "section-source.json"
    key = {"mesh_sha256": meta["mesh_sha256"], "frame_sha256": frame_hash}
    if output.is_file() and provenance.is_file() and read(provenance) == key:
        return output
    data = read_msh(msh)
    tags = np.asarray(data["nodes"]["ids"])
    order = np.argsort(tags)
    ordered_tags = tags[order]
    coordinates = np.asarray(data["nodes"]["coordinates"])[order]
    grouped = {}
    for block in data["blocks"]:
        if block["dimension"] != 3:
            continue
        conn = np.array(block["connectivity"])
        idx = np.searchsorted(ordered_tags, conn)
        if not np.array_equal(ordered_tags[idx], conn):
            raise ValueError("Missing MSH node")
        grouped.setdefault(block["element_type"], []).append(idx)
    blocks = {key: np.concatenate(values) for key, values in grouped.items()}
    names = {4: "tet4", 5: "hex8", 6: "prism6", 7: "pyramid5"}
    if {names[k]: len(b) for k, b in blocks.items()} != meta["measurements"]["elements"]:
        raise ValueError("Rendered volume inventory differs from the product report")
    save_section(coordinates, blocks, frame, output)
    provenance.write_text(json.dumps(key), encoding="utf8")
    return output


class Section:
    def __init__(self, path):
        with np.load(path, allow_pickle=False) as data:
            self.xy = data["vertices"]
            offsets = data["offsets"]
            self.family = data["family"]
            self.quality = data["scaled_jacobian"] if "scaled_jacobian" in data else None
        if offsets[0] != 0 or offsets[-1] != len(self.xy) or len(offsets) != len(self.family) + 1:
            raise ValueError(f"Inconsistent section offsets: {path}")
        if not len(self.family) or np.any(np.diff(offsets) < 3):
            raise ValueError(f"Empty or invalid section: {path}")
        self.polys = np.split(self.xy, offsets[1:-1])
        self.bounds = np.r_[self.xy.min(axis=0), self.xy.max(axis=0)]
        self.poly_min = np.minimum.reduceat(self.xy, offsets[:-1], axis=0)
        self.poly_max = np.maximum.reduceat(self.xy, offsets[:-1], axis=0)

    def visible(self, bounds):
        return np.flatnonzero(np.all(self.poly_max >= bounds[:2], axis=1) &
                              np.all(self.poly_min <= bounds[2:], axis=1))


def xy_transform(size, bounds, pad=4):
    span = np.maximum(bounds[2:] - bounds[:2], np.finfo(float).tiny)
    scale = min((size[0] - 2*pad) / span[0], (size[1] - 2*pad) / span[1])
    midpoint = (bounds[2:] + bounds[:2]) / 2
    return lambda xy: (xy - midpoint) * [scale, -scale] + np.asarray(size) / 2, scale


def detail_window(section):
    # Select an interior material patch directly from the occupied source plane.
    # Its centre and magnification are reused verbatim for every element family.
    size = (400, 400)
    bounds = section.bounds
    transform, scale = xy_transform(size, bounds, 6)
    mask = Image.new("L", size)
    draw = ImageDraw.Draw(mask)
    for poly in section.polys:
        draw.polygon([tuple(p) for p in transform(poly)], fill=255)
    dist = distance_transform_edt(np.asarray(mask) != 0)
    iy, ix = np.unravel_index(dist.argmax(), dist.shape)
    centre = (bounds[:2]+bounds[2:])/2 + np.array([ix+.5-size[0]/2, size[1]/2-iy-.5])/scale
    half = max(.5, .68*dist[iy,ix])/scale
    # In multi-million-cell source meshes a geometrically small patch can
    # still contain thousands of elements. Zoom until individual edges read.
    for _ in range(24):
        window = np.r_[centre-half, centre+half]
        if len(section.visible(window)) <= 160:
            break
        half *= .72
    return window


def slice_image(section, bounds, size, *, highlight=None, dense=False):
    # Render above display resolution and downsample so even thin real cells
    # remain visible. Clipping is performed by the bounded raster canvas.
    factor = 2
    canvas = Image.new("RGB", (size[0]*factor, size[1]*factor), PAPER)
    draw = ImageDraw.Draw(canvas)
    to_px, _ = xy_transform(canvas.size, bounds, 4*factor)
    visible = section.visible(bounds)
    for i in visible:
        family = int(section.family[i])
        poly = [tuple(pair) for pair in to_px(section.polys[i])]
        fill = ALERT if section.quality is not None and section.quality[i] < .1 else FILL[family]
        # Keep source and pure-Hex edges softer on dense full cross-sections.
        edge = "#9caebc" if dense and family == 4 else "#499189" if dense and family == 5 else EDGE[family]
        draw.polygon(poly, fill=fill, outline=edge, width=1 if dense else factor)
    # Bounds can be square inside a rectangular panel. Crop straddling cells
    # at the actual view window before padding the surrounding canvas.
    (left, bottom), (right, top) = to_px(np.asarray(bounds).reshape(2, 2))
    clipped = Image.new("RGB", canvas.size, PAPER)
    rect = (max(0, int(np.floor(left))), max(0, int(np.floor(top))),
            min(canvas.width, int(np.ceil(right))), min(canvas.height, int(np.ceil(bottom))))
    clipped.paste(canvas.crop(rect), rect[:2])
    canvas = clipped
    draw = ImageDraw.Draw(canvas)
    if highlight is not None:
        (x0, y1), (x1, y0) = to_px(highlight.reshape(2,2))
        draw.rectangle((x0,y0,x1,y1), outline="#284e6b", width=factor*2)
    return canvas.resize(size, Image.Resampling.LANCZOS)


def intersects_window(poly, bounds):
    # Clip a convex, projected cell to the four sides. Positive area excludes a
    # cell that simply touches the corner of the selected display window.
    for axis, edge, inside in ((0, bounds[0], 1), (0, bounds[2], -1),
                               (1, bounds[1], 1), (1, bounds[3], -1)):
        if len(poly) < 3:
            return False
        kept = []
        a = poly[-1]
        for b in poly:
            da, db = inside*(a[axis]-edge), inside*(b[axis]-edge)
            if (da < 0) != (db < 0):
                kept.append(a + da/(da-db)*(b-a))
            if db >= 0:
                kept.append(b)
            a = b
        poly = np.asarray(kept)
    if len(poly) < 3:
        return False
    q = poly - poly.mean(axis=0)
    area = abs(np.dot(q[:,0], np.roll(q[:,1],-1)) - np.dot(q[:,1], np.roll(q[:,0],-1)))
    return area > 16*np.finfo(float).eps*np.max(np.abs(q))**2


def human_count(n):
    return f"{n:,}"


def panel(name, sub):
    img = Image.new("RGB", (PANEL_W, PANEL_H), PAPER)
    draw = ImageDraw.Draw(img)
    draw.text((18, 12), name, font=font(21, True), fill=INK)
    draw.text((18, 42), sub, font=font(16), fill=MUTED)
    return img


def image_fit(canvas, picture, area):
    picture = picture.convert("RGBA")
    box = picture.getchannel("A").getbbox()
    if box:
        picture = picture.crop(box)
    picture.thumbnail((area[2]-area[0], area[3]-area[1]), Image.Resampling.LANCZOS)
    off = (int((area[0]+area[2]-picture.width)/2), int((area[1]+area[3]-picture.height)/2))
    canvas.paste(picture, off, picture)


def section_panel(name, sub, section, full, zoom, detail_only):
    canvas = panel(name, sub)
    if detail_only:
        img = slice_image(section, zoom, (PANEL_W-34, PANEL_H-80))
        canvas.paste(img, (17, 66))
    else:
        main = slice_image(section, full, (402, 256), highlight=zoom, dense=len(section.family)>2500)
        detail = slice_image(section, zoom, (194, 190), dense=False)
        canvas.paste(main, (10, 77))
        canvas.paste(detail, (423, 105))
        draw = ImageDraw.Draw(canvas)
        draw.rectangle((423, 104, 616, 295), outline="#a8bcc7")
        draw.text((425, 76), "Box enlarged", font=font(14), fill=MUTED)
    return canvas


def extent(sections):
    records = np.stack([s.bounds for s in sections.values()])
    return np.r_[np.min(records[:,:2], axis=0), np.max(records[:,2:], axis=0)]


def save_image(image, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, "WEBP", quality=88, method=5)


def render(entry, work, out, *, local_whole=False):
    name = entry["id"]
    source = work / "input" / name
    frame_path = source / "frame.json"
    frame, frame_hash, reference = read(frame_path), digest(frame_path), read(source / "meta.json")
    if frame["source_sha256"] != entry["official_uniform_tets"]["sha256"] or reference["official_vtk_sha256"] != frame["source_sha256"]:
        raise ValueError(f"Incorrect official source: {name}")
    paths = {"reference": source / "reference.npz"}
    pure_folder = work / "pure" / name
    pure = read(pure_folder / "meta.json")
    if pure["status"] == "available":
        paths["pure"] = pure_folder / "section.npz"
        if pure["frame_sha256"] != frame_hash or digest(paths["pure"]) != pure["section_sha256"]:
            raise ValueError(f"Incorrect pure Hex section: {name}")
    hybrid_folder = work / "hybrid" / name
    hybrid = read(hybrid_folder / "meta.json")
    if hybrid["source_sha256"] != entry["cad"]["sha256"]:
        raise ValueError(f"Incorrect hybrid CAD: {name}")
    cut = hybrid_cut(hybrid_folder, frame, frame_hash)
    if cut is not None:
        paths["hybrid"] = cut
    sections = {k: Section(p) for k,p in paths.items()}
    if len(sections["reference"].family) != reference["section_polygon_count"]:
        raise ValueError("Official VTK section count mismatch")
    full = extent(sections)
    zoom = detail_window(sections["reference"])
    detail = not local_whole and entry["cad_license_as_declared"] not in {"Public Domain", "Apache 2.0"}
    labels = {
        "reference": ("Official Tet4", f'{human_count(reference["tetrahedra"])} volume cells'),
    }
    if "pure" in sections:
        labels["pure"] = ("Adaptive pure Hex8", f'{human_count(pure["hex8"])} Hex8   /   minimum SJ {pure["minimum_scaled_jacobian"]:.4f}')
    if "hybrid" in sections:
        m = hybrid["measurements"]
        labels["hybrid"] = ("CAD hybrid replay", f'{100*m["hex_fraction"]:.2f}% Hex by volume   /   {m["method"]}')
    tiles = []
    if not detail:
        ext = panel("Exterior of the official Tet mesh", f'{human_count(reference["shell"]["outside_triangles"])} exterior triangles')
        with Image.open(source / "surface.png") as skin:
            image_fit(ext, skin, (12,68,PANEL_W-12,PANEL_H-14))
        tiles.append(ext)
    for key, section in sections.items():
        tiles.append(section_panel(*labels[key], section, full, zoom, detail))
    if len(tiles) == 3:
        facts = panel("Model measurements", "Values refer to the whole 3D mesh")
        facts_draw = ImageDraw.Draw(facts)
        if pure["status"] == "available":
            pure_note = f'{pure["below_limit"]:,} of {pure["hex8"]:,} below SJ 0.1'
        else:
            pure_note = "No verified pure-Hex output"
        if hybrid["status"] == "mixed":
            mix_note = f'{100*hybrid["measurements"]["cad_volume_error"]:.3f}% CAD volume error'
        else:
            mix_note = "No mixed mesh met the CAD and quality checks"
        for j, (label, val) in enumerate((("Pure Hex8",pure_note),("CAD hybrid replay",mix_note))):
            y = 92+j*92
            facts_draw.text((20,y), label, font=font(16,True), fill=MUTED)
            facts_draw.text((20,y+24), val, font=font(19), fill=INK)
        tiles.append(facts)
    # A single large panel is retained when only the measured Tet detail exists.
    cols = 1 if len(tiles)==1 else 2
    rows = (len(tiles)+cols-1)//cols
    width = cols*(PANEL_W+10) + 10
    height = 69 + rows*(PANEL_H+10) + 49
    img = Image.new("RGB", (width,height), BG)
    draw = ImageDraw.Draw(img)
    draw.text((15,8), name, font=font(26, True), fill=INK)
    view = "Same interior detail" if detail else "Same physical section"
    draw.text((16,40), f'{entry["category"].capitalize()}   /   {view}', font=font(16), fill=MUTED)
    for i, tile in enumerate(tiles):
        col, row = i%cols, i//cols
        img.paste(tile, (10+col*(PANEL_W+10),68+row*(PANEL_H+10)))
    y = height-34
    x = 16
    for label, color in [("Tet4", FILL[4]),("Hex8",FILL[5]),("Pyramid5",FILL[7]),("Pure Hex SJ < 0.1",ALERT)]:
        draw.rectangle((x,y+4,x+13,y+17), fill=color)
        draw.text((x+19,y), label, font=font(15), fill=INK)
        x += int(draw.textlength(label,font=font(15)))+41
    final = out / "images" / (name+".webp")
    save_image(img, final)
    # Preview shows the most informative available real mesh, large enough to
    # distinguish elements on a phone; full images stay on each model page.
    priority = next(key for key in ("hybrid","pure","reference") if key in sections)
    thumb = slice_image(sections[priority], zoom if detail else full, (280,160), dense=True)
    thumb_canvas = Image.new("RGB", (280,179), PAPER)
    thumb_canvas.paste(thumb, (0, 0))
    ImageDraw.Draw(thumb_canvas).text((8,159), {"hybrid":"Hybrid","pure":"Pure Hex8","reference":"Tet4"}[priority] +
                                      ("  /  detail" if detail else "  /  section"), font=font(13,True), fill=INK)
    preview = out / "previews" / (name+".webp")
    save_image(thumb_canvas, preview)
    inventory = {}
    for key, section in sections.items():
        inventory[key] = {str(int(t)): int(np.count_nonzero(section.family == t)) for t in np.unique(section.family)}
    record = {"id":name, "view":"detail" if detail else "whole", "frame_sha256":frame_hash,
              "origin":frame["origin"], "axes":frame["axes"], "common_bounds_uv":full.tolist(),
              "detail_bounds_uv":zoom.tolist(), "section_families":inventory, "official_vtk_sha256":reference["official_vtk_sha256"],
              "pure_connectivity_sha256":pure.get("connectivity_sha256"), "pure_cell_sj_sha256":pure.get("quality_sha256"),
              "source_cad_sha256":hybrid["source_sha256"], "hybrid_replay_msh_sha256":hybrid.get("mesh_sha256"),
              "section_counts":{k:len(sections[k].family) if k in sections else None for k in ("reference","pure","hybrid")},
              "image":"images/"+final.name, "image_sha256":digest(final), "preview_sha256":digest(preview)}
    shown = {}
    below = None
    for key, section in sections.items():
        if detail:
            displayed = [i for i in section.visible(zoom) if intersects_window(section.polys[i],zoom)]
        else:
            displayed = np.arange(len(section.family))
        shown[key] = len(displayed)
        if key == "pure":
            below = int(np.sum(section.quality[displayed] < .1))
    record["displayed_counts"] = shown
    record["displayed_pure_below_limit"] = below
    dist = work / ("render-local" if local_whole else "render")
    dist.mkdir(parents=True, exist_ok=True)
    (dist/(name+".json")).write_text(json.dumps(record, indent=2)+"\n")
    return record


def overviews(entries, out):
    for category in ("simple","nasty","industrial"):
        group = [e for e in entries if e["category"] == category]
        cols = 4
        tile = (250, 179)
        rows = (len(group)+cols-1)//cols
        mosaic = Image.new("RGB", (cols*tile[0],55+rows*tile[1]), BG)
        draw = ImageDraw.Draw(mosaic)
        draw.text((11,9), f"HexMe  /  {category.capitalize()}  /  {len(group)} models",
                  font=font(25,True),fill=INK)
        for i,e in enumerate(group):
            x,y = (i%cols)*tile[0], 52+(i//cols)*tile[1]
            with Image.open(out/"previews"/(e["id"]+".webp")) as thumb:
                preview = thumb.resize((tile[0]-8,145),Image.Resampling.LANCZOS)
                mosaic.paste(preview,(x+4,y))
            draw.text((x+8,y+147),e["id"],font=font(14,True),fill=INK)
        save_image(mosaic,out/("overview-"+category+".webp"))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("work", type=Path, help="Folder containing input, pure and hybrid subfolders")
    p.add_argument("output", type=Path)
    p.add_argument("--id", action="append", help="Render just this model; repeatable")
    p.add_argument("--local-whole", action="store_true", help="Render whole views of rights-dependent source geometries locally")
    opts = p.parse_args()
    entries = read(CATALOG)["models"]
    if opts.id and set(opts.id)-{e["id"] for e in entries}:
        p.error("Unknown HexMe model ID")
    for e in entries:
        if not opts.id or e["id"] in opts.id:
            row = render(e, opts.work, opts.output, local_whole=opts.local_whole)
            print(row["id"], row["view"], row["section_counts"], flush=True)
    if not opts.id:
        overviews(entries, opts.output)
        dist = opts.work / ("render-local" if opts.local_whole else "render")
        rows = [read(dist/(e["id"]+".json")) for e in entries]
        (opts.output/"sections.json").write_text(json.dumps(rows,indent=2)+"\n", encoding="utf8")


if __name__ == "__main__":
    main()
