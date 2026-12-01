"""Download the fixed public CAD comparison inputs into a user-owned directory.

Usage:
    python scripts/reconstruction/download_complex_mesh_inputs.py --output-directory /path/to/inputs

Named-component extraction requires OCP (for example cadquery-ocp-novtk).
Original downloads are cached once, including the shared radial-engine STEP.
Use --cache-directory EXISTING_INPUTS --offline to reproduce from local originals.
Generated model files and complex_inputs_v1.json are replaced on a successful
rerun; source files are never modified. No downloaded code is executed.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import tempfile
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


def filename(value: str) -> str:
    if not value or value in {".", ".."} or Path(value).name != value or "\\" in value:
        raise ValueError("Catalog filenames must be plain filenames, without directory components.")
    return value


@contextmanager
def pending_file(destination: Path):
    descriptor, name = tempfile.mkstemp(prefix=".cad-download-", suffix=destination.suffix,
                                        dir=destination.parent)
    os.close(descriptor)
    path = Path(name)
    try:
        yield path
        path.replace(destination)
    finally:
        path.unlink(missing_ok=True)


@dataclass(frozen=True)
class Source:
    identity: str
    filename: str
    url: str
    expected_bytes: int
    digest: str

    @classmethod
    def from_data(cls, data):
        source = cls(data["id"], filename(data["filename"]), data["download_url"],
                     data["expected_bytes"], data["sha256"])
        if urlsplit(source.url).scheme != "https" or source.expected_bytes <= 0:
            raise ValueError("Each source needs an HTTPS URL and a positive recorded size.")
        if len(source.digest) != 64 or any(c not in "0123456789abcdef" for c in source.digest):
            raise ValueError("The source catalog has an invalid content fingerprint.")
        return source

    def verify(self, path: Path):
        if path.stat().st_size != self.expected_bytes:
            raise ValueError(f"{self.filename}: file size differs from the recorded public input.")
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != self.digest:
            raise ValueError(f"{self.filename}: contents differ from the recorded public input.")


class InputCatalog:
    def __init__(self, path: Path):
        self.data = json.loads(path.read_text(encoding="utf8"))
        if self.data.get("schema_version") != 1:
            raise ValueError("Unsupported CAD input catalog version.")
        entries = [Source.from_data(raw) for raw in self.data["sources"]]
        self.sources = {source.identity: source for source in entries}
        if len(self.sources) != len(entries) or len({s.filename for s in entries}) != len(entries):
            raise ValueError("CAD source identities and cache filenames must be unique.")
        self.models = self.data["models"]
        if len({model["id"] for model in self.models}) != len(self.models):
            raise ValueError("CAD model identities must be unique.")
        outputs = [filename(model["filename"]) for model in self.models]
        if len(set(outputs)) != len(outputs):
            raise ValueError("CAD output filenames must be unique.")
        for model in self.models:
            if model["source_id"] not in self.sources or model["size_mm"] <= 0:
                raise ValueError("Every model needs a known source and positive target size.")
            if model["selection"]["kind"] not in {"whole_original_file", "named_component_definition"}:
                raise ValueError("Unsupported CAD selection method.")


class SourceCache:
    def __init__(self, directory: Path, *, offline=False):
        self.directory = directory
        self.offline = offline
        directory.mkdir(parents=True, exist_ok=True)

    def obtain(self, source: Source) -> Path:
        destination = self.directory / source.filename
        if destination.exists():
            source.verify(destination)
            print(f"Using cached {source.filename}", flush=True)
            return destination
        if self.offline:
            raise FileNotFoundError(f"Offline input missing: {destination}")
        print(f"Downloading {source.filename}", flush=True)
        request = Request(source.url, headers={"User-Agent":"BeidPrep-public-CAD-comparison"})
        with pending_file(destination) as temporary:
            with urlopen(request, timeout=60) as response, temporary.open("wb") as output:
                if urlsplit(response.geturl()).scheme != "https":
                    raise ValueError("The source redirected away from HTTPS.")
                received = 0
                while block := response.read(1024 * 1024):
                    received += len(block)
                    if received > source.expected_bytes:
                        raise ValueError(f"{source.filename}: source is larger than the recorded input.")
                    output.write(block)
            source.verify(temporary)
        return destination


class CadGeometry:
    """Read every STEP root and compare the complete selected component."""

    @staticmethod
    def read(path: Path):
        from OCP.BRep import BRep_Builder
        from OCP.BRepTools import BRepTools
        from OCP.IFSelect import IFSelect_RetDone
        from OCP.STEPControl import STEPControl_Reader
        from OCP.TopoDS import TopoDS_Shape
        if path.suffix.lower() == ".brep":
            shape = TopoDS_Shape()
            if not BRepTools.Read_s(shape, str(path), BRep_Builder()):
                raise ValueError(f"Cannot reopen generated BREP: {path.name}")
            return shape
        reader = STEPControl_Reader()
        if reader.ReadFile(str(path)) != IFSelect_RetDone:
            raise ValueError(f"Cannot reopen generated STEP: {path.name}")
        expected_roots = reader.NbRootsForTransfer()
        transferred_roots = reader.TransferRoots()
        if expected_roots < 1 or transferred_roots != expected_roots:
            raise ValueError(f"{path.name}: transferred {transferred_roots} of {expected_roots} STEP roots.")
        return reader.OneShape()

    @staticmethod
    def measure(shape):
        from OCP.Bnd import Bnd_Box
        from OCP.BRepBndLib import BRepBndLib
        from OCP.BRepGProp import BRepGProp
        from OCP.GProp import GProp_GProps
        from OCP.TopAbs import TopAbs_FACE, TopAbs_SOLID
        from OCP.TopExp import TopExp
        from OCP.TopTools import TopTools_IndexedMapOfShape
        faces, solids = TopTools_IndexedMapOfShape(), TopTools_IndexedMapOfShape()
        TopExp.MapShapes_s(shape, TopAbs_FACE, faces)
        TopExp.MapShapes_s(shape, TopAbs_SOLID, solids)
        bounds = Bnd_Box(); BRepBndLib.AddOptimal_s(shape, bounds)
        volume = 0.0
        for index in range(1, solids.Extent() + 1):
            properties = GProp_GProps()
            BRepGProp.VolumeProperties_s(solids.FindKey(index), properties)
            volume += properties.Mass()
        return {"faces":faces.Extent(), "solids":solids.Extent(),
                "bbox_mm":list(bounds.Get()), "volume_mm3":volume}

    @staticmethod
    def verify(actual, expected, name):
        for key in ("faces", "solids"):
            if actual[key] != expected[key]:
                raise ValueError(f"{name}: selected {key} differ from the fixed comparison input.")
        if any(not math.isclose(a, b, rel_tol=1e-8, abs_tol=1e-5)
               for a, b in zip(actual["bbox_mm"], expected["bbox_mm"], strict=True)):
            raise ValueError(f"{name}: selected component coordinates differ from the fixed input.")
        if not math.isclose(actual["volume_mm3"], expected["volume_mm3"], rel_tol=1e-7, abs_tol=1e-4):
            raise ValueError(f"{name}: selected component volume differs from the fixed input.")


class AssemblyComponents:
    """Retain XCAF component definitions and their original local placements."""

    def __init__(self, source: Path):
        from OCP.IFSelect import IFSelect_RetDone
        from OCP.STEPCAFControl import STEPCAFControl_Reader
        from OCP.TCollection import TCollection_ExtendedString
        from OCP.TDataStd import TDataStd_Name
        from OCP.TDF import TDF_LabelSequence
        from OCP.TDocStd import TDocStd_Document
        from OCP.XCAFDoc import XCAFDoc_DocumentTool
        self.document = TDocStd_Document(TCollection_ExtendedString("Public CAD inputs"))
        reader = STEPCAFControl_Reader(); reader.SetNameMode(True)
        if reader.ReadFile(str(source)) != IFSelect_RetDone or not reader.Transfer(self.document):
            raise ValueError(f"Cannot read source assembly: {source.name}")
        self.tool = XCAFDoc_DocumentTool.ShapeTool_s(self.document.Main())
        labels = TDF_LabelSequence(); self.tool.GetShapes(labels)
        self.definitions = {}
        for index in range(1, labels.Length() + 1):
            label = labels.Value(index); attribute = TDataStd_Name()
            if label.FindAttribute(TDataStd_Name.GetID_s(), attribute):
                self.definitions.setdefault(attribute.Get().ToExtString(), []).append(label)

    def export(self, model, destination: Path):
        from OCP.BRepTools import BRepTools
        from OCP.IFSelect import IFSelect_RetDone
        from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer
        selection = model["selection"]
        labels = self.definitions.get(selection["name"], [])
        if len(labels) != 1:
            raise ValueError(f"{selection['name']}: expected exactly one complete component definition.")
        shape = self.tool.GetShape_s(labels[0])
        transform = shape.Location().Transformation()
        matrix = [[transform.Value(row, col) for col in range(1, 5)] for row in range(1, 4)]
        if any(not math.isclose(a, b, rel_tol=0, abs_tol=1e-10)
               for row, expected in zip(matrix, selection["placement_matrix_3x4"], strict=True)
               for a, b in zip(row, expected, strict=True)):
            raise ValueError(f"{selection['name']}: component-local placement has changed.")
        measured = CadGeometry.measure(shape)
        CadGeometry.verify(measured, model["expected_geometry"], model["id"])
        with pending_file(destination) as temporary:
            if destination.suffix.lower() == ".brep":
                if not BRepTools.Write_s(shape, str(temporary)):
                    raise ValueError("Writing the selected BREP failed.")
            else:
                writer = STEPControl_Writer()
                if writer.Transfer(shape, STEPControl_AsIs) != IFSelect_RetDone or writer.Write(str(temporary)) != IFSelect_RetDone:
                    raise ValueError("Writing the selected STEP failed.")
            reopened = CadGeometry.measure(CadGeometry.read(temporary))
            CadGeometry.verify(reopened, measured, model["id"])
        return reopened


class InputSetBuilder:
    def __init__(self, catalog: InputCatalog, cache: SourceCache, output: Path):
        self.catalog, self.cache, self.output = catalog, cache, output

    def build(self):
        self.output.mkdir(parents=True, exist_ok=True)
        prepared = {}
        for source in self.catalog.sources.values():
            original = self.cache.obtain(source)
            models = [model for model in self.catalog.models if model["source_id"] == source.identity]
            assembly = None
            for model in models:
                destination = self.output / model["filename"]
                if model["selection"]["kind"] == "named_component_definition":
                    if destination.resolve() == original.resolve():
                        raise ValueError("A selected component must not overwrite its original assembly.")
                    if assembly is None:
                        assembly = AssemblyComponents(original)
                    geometry = assembly.export(model, destination)
                else:
                    if destination.resolve() != original.resolve():
                        with pending_file(destination) as temporary:
                            shutil.copyfile(original, temporary)
                            source.verify(temporary)
                    geometry = model["expected_geometry"]
                prepared[model["id"]] = {**model, "path":str(destination.resolve()),
                                          "original_path":str(original.resolve()), "geometry":geometry}
                print(f"Prepared {model['name']}", flush=True)
        manifest = {key:value for key, value in self.catalog.data.items() if key not in {"sources", "models"}}
        manifest["models"] = [prepared[model["id"]] for model in self.catalog.models]
        path = self.output / "complex_inputs_v1.json"
        with pending_file(path) as temporary:
            temporary.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
        return path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-directory", type=Path, required=True)
    parser.add_argument("--cache-directory", type=Path, help="Original-file cache; default: OUTPUT/source-cache")
    parser.add_argument("--offline", action="store_true", help="Require cached originals; make no network requests")
    parser.add_argument("--catalog", type=Path, default=Path(__file__).resolve().parents[2] / "docs/complex-meshing-inputs.json")
    args = parser.parse_args(argv)
    try:
        output = args.output_directory.expanduser().resolve()
        cache_path = (args.cache_directory.expanduser().resolve() if args.cache_directory else output / "source-cache")
        catalog = InputCatalog(args.catalog)
        path = InputSetBuilder(catalog, SourceCache(cache_path, offline=args.offline), output).build()
    except ImportError as error:
        parser.exit(1, f"Named STEP extraction needs OCP in this Python environment (for example cadquery-ocp-novtk): {error}\n")
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"CAD input preparation failed: {error}\n")
    print(f"Ready: {len(catalog.models)} models. Comparison manifest: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
