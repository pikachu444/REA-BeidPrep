"""Optional process provenance and display-only weld/meld polylines."""

from dataclasses import dataclass
from pathlib import Path
import re
import xml.etree.ElementTree as ET
import numpy as np


def read_analysis_log(path):
    text = Path(path).read_text(encoding="utf8", errors="replace")
    patterns = {
        "model": r"Fiber orientation model\s*=\s*(.+)",
        "ci": r"Fiber interaction coefficient \(Ci\)\s*=\s*(\S+)",
        "aspect_ratio": r"Aspect ratio \(L/D\)\s*=\s*(\S+)",
        "closure": r"Closure approximation model option\s*=\s*(.+)",
        "trade_name": r"Trade name\s*(?:=\s*)?(.+)",
        "fibre_weight_pct": r"^\s*Weight\s*=\s*(\S+)",
    }
    result = {"source": str(path), "unknown": []}
    for key, pattern in patterns.items():
        match = re.search(pattern, text, re.M | re.I)
        value = match.group(1).strip() if match else None
        if key in ("ci", "aspect_ratio", "fibre_weight_pct"):
            try:
                value = float(value)
            except (TypeError, ValueError):
                if value and "confidential" in value.lower():
                    result[key + "_confidential"] = True
                value = None
        result[key] = value
        if value is None:
            result["unknown"].append(key)
    d = []
    for index in (1, 2, 3):
        match = re.search(rf"\bD{index}\b\s*=\s*([-+\d.eE]+)", text)
        if match:
            d.append(float(match.group(1)))
    result["diffusion_coefficients"] = d if len(d) == 3 else None
    return result


@dataclass(frozen=True)
class WeldLines:
    points: np.ndarray
    angles_deg: np.ndarray
    polylines: tuple[tuple[int, ...], ...]
    source: str

    def segments(self):
        endpoints = []
        meld = []
        for line in self.polylines:
            for i, j in zip(line[:-1], line[1:]):
                endpoints.append([self.points[i], self.points[j]])
                meld.append((self.angles_deg[i] + self.angles_deg[j]) / 2 >= 135)
        return np.array(endpoints).reshape(-1, 2, 3), np.array(meld, bool)


def read_weld_lines(path, mesh):
    data = Path(path).read_bytes()
    rows = []
    if data.lstrip().startswith(b"<"):
        if b"<!DOCTYPE" in data.upper():
            raise ValueError("DTD declarations are not supported")
        root = ET.fromstring(data)
        datasets = [
            n
            for n in root.iter()
            if n.tag.rsplit("}", 1)[-1] == "Dataset" and n.attrib.get("ID") == "1722"
        ]
        if len(datasets) != 1:
            raise ValueError("choose Moldflow Weld lines dataset 1722")
        for node in datasets[0].iter():
            if node.tag.rsplit("}", 1)[-1] not in ("NodeData", "NodalData"):
                continue
            values = [
                v.text or "" for v in node if v.tag.rsplit("}", 1)[-1] == "DeptValues"
            ]
            parts = " ".join(values).split()
            if len(parts) != 1:
                raise ValueError("weld node must carry one meeting angle")
            angle = float(parts[0])
            rows.append((int(node.attrib["ID"]), np.rad2deg(angle)))
    else:
        text = data.decode("windows-1252")
        if "weld" not in text.lower():
            raise ValueError("text export must identify its Weld lines dataset")
        for line in text.splitlines():
            parts = line.split()
            if len(parts) == 2:
                try:
                    rows.append((int(parts[0]), float(parts[1])))
                except ValueError:
                    continue
    if not rows:
        raise ValueError("weld export contains no angle records")
    coordinates = dict(zip(map(int, mesh.node_ids), mesh.coordinates("mm")))
    points = []
    angles = []
    polylines = []
    current = []
    expected = None

    def flush():
        if expected is not None and len(current) != expected:
            raise ValueError("weld polyline count differs from its marker")
        if current:
            polylines.append(tuple(current))

    for identifier, angle in rows:
        if angle > 1e30:
            flush()
            current = []
            expected = identifier if identifier > 0 else None
            continue
        if identifier not in coordinates:
            raise ValueError(
                f"weld node {identifier} is missing from the Moldflow mesh"
            )
        if not np.isfinite(angle) or not 0 <= angle <= 180:
            raise ValueError("meeting angle must be in [0,180] degrees")
        current.append(len(points))
        points.append(coordinates[identifier])
        angles.append(angle)
    flush()
    return WeldLines(
        np.array(points).reshape(-1, 3), np.array(angles), tuple(polylines), str(path)
    )
