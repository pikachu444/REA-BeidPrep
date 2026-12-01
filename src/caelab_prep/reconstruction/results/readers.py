"""Native result readers with explicit identity, time, association and provenance."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import re
import numpy as np

from .contracts import HistoryCurve, HistoryDataset, Provenance, ResultError, ResultField, ResultFrame
from .semantics import channel_semantics, named_contract, quantity_for
from .units import coherent_units


_CELL_TYPES = {"vertex": 1, "line": 3, "triangle": 5, "quad": 9, "tetra": 10,
               "hexahedron": 12, "wedge": 13, "pyramid": 14, "line3": 21,
               "triangle6": 22, "quad8": 23, "tetra10": 24, "hexahedron20": 25,
               "wedge15": 26, "pyramid13": 27, "quad9": 28, "hexahedron27": 29}

RADIOSS_ANIMATION_TOPOLOGY_VERSION = 1


def _radioss_animation_cells(cells, kinds):
    """Decode the native eight-slot Tet pattern, only at Radioss boundaries."""
    if len(cells) != len(kinds):
        raise ResultError("SHAPE", "animation topology and type counts differ")
    normalized, types, count = None, np.asarray(kinds), 0
    for index, (row, kind) in enumerate(zip(cells, kinds)):
        if kind == 12 and len(row) == 8:
            # OpenCourant cb760c2 hm_read_solid.F and parsors.F write
            # (a,a,d,d,b,c,c,b). dparrws.F recognizes these same four pairs.
            # This is a format rule, not a generic distinct-node heuristic.
            tetra = (row[0], row[4], row[5], row[2])
            if (row[0] == row[1] and row[2] == row[3] and
                    row[4] == row[7] and row[5] == row[6] and len(set(tetra)) == 4):
                if normalized is None:
                    normalized, types = list(cells), types.copy()
                normalized[index], types[index] = tetra, 10
                count += 1
    return tuple(cells if normalized is None else normalized), types, count


def _meshio():
    try:
        import meshioplusplus
    except ImportError as exc:
        raise ResultError("DEPENDENCY", "meshioplusplus 20.0.0 or newer is required for Radioss binary results") from exc
    return meshioplusplus


def _unchanged(provenance):
    after = Provenance.of(provenance.path, provenance.reader, provenance.reader_version)
    if after.sha256 != provenance.sha256:
        raise ResultError("SOURCE_CHANGED", provenance.path)


def _field(name, association, values, units, declarations, components=()):
    declaration = declarations.get(name, {})
    quantity = declaration.get("quantity", "unknown")
    basis = declaration.get("basis", "unknown")
    unit = declaration.get("unit", units.get(quantity, "unknown"))
    return ResultField(name, association, values, unit, quantity, basis,
                       tuple(declaration.get("components", components)))


def read_vtu(path, *, units=None, declarations=None, geometry_state="unknown", check_cancelled=None):
    """Read ASCII, inline binary, compressed and raw-appended VTU.

    IDs are never invented. Global IDs retain their explicit provenance and are
    not silently equated to the preprocessing model's solver IDs.
    """
    from . import _vtk_reader
    units, declarations = coherent_units(units or {}), declarations or {}
    provenance = Provenance.of(path, "replica-vtu/workbench", "1")
    grid = _vtk_reader.read_vtu(path, entity=None, check_cancelled=check_cancelled)
    fields = {}
    for association, arrays in (("node", grid.point_data), ("element", grid.cell_data)):
        for name, values in arrays.items():
            if name.startswith("Coverage_") or name in {"NativeNodeId", "NODE_ID", "node_id", "GlobalNodeId",
                                                       "NativeElementId", "ELEMENT_ID", "GlobalElementId", "PART_ID"}:
                continue
            key = name if name not in fields else f"element:{name}"
            components = grid.component_names.get((association,name),grid.component_names.get(name, ()))
            components = tuple(v if isinstance(v,str) and v else f"component{i}" for i,v in enumerate(components)) if any(components) else ()
            f = _field(name, association, values, units, declarations, components)
            coverage = arrays.get("Coverage_" + name)
            if coverage is not None:
                mask = np.asarray(coverage).reshape(-1)
                if not np.isin(mask, [0, 1]).all():
                    raise ResultError("COVERAGE", name)
                f = replace(f, coverage=mask.astype(bool))
            fields[key] = f
    node_source = next((n for n in ("NativeNodeId", "NODE_ID", "node_id", "GlobalNodeId") if n in grid.point_data), "unavailable")
    cell_source = next((n for n in ("NativeElementId", "ELEMENT_ID", "GlobalElementId") if n in grid.cell_data), "unavailable")
    parts = grid.cell_data.get("PART_ID")
    _unchanged(provenance)
    from .global_data import global_tables
    tables,text=global_tables(grid.field_data,component_names={key[1]:value for key,value in grid.component_names.items() if isinstance(key,tuple) and key[0]=="global"},units=units,declarations=declarations)
    return ResultFrame(grid.points, grid.cells, grid.cell_types, fields, provenance, grid.time,
                       grid.node_ids, grid.element_ids, None if parts is None else parts.reshape(-1),
                       node_source, cell_source, units.get("length", "unknown"), units.get("time", "unknown"), geometry_state,{"global_text_arrays":text},tables)


def read_animation(path, *, units=None, declarations=None):
    """Read a Radioss A### binary directly; no external converter executable."""
    m = _meshio()
    provenance = Provenance.of(path, "meshioplusplus/radioss_anim", m.__version__)
    mesh = m.read(path, file_format="radioss_anim")
    units = coherent_units(units or {})
    declarations = dict(declarations or {})
    declarations.setdefault("Displacement", {"quantity": "displacement", "basis": "global", "unit": units.get("length", "unknown"), "components": ("x", "y", "z")})
    declarations.setdefault("Velocity", {"quantity": "velocity", "basis": "global", "unit": units.get("velocity", "unknown"), "components": ("x", "y", "z")})
    declarations.setdefault("Von Mises", {"quantity": "stress", "unit": units.get("stress", "unknown")})
    # Binary animation tensor ordering is documented by the reader. A basis
    # is deliberately not assigned: shells and solids can have different axes.
    declarations.setdefault("Stress", {"quantity": "stress", "unit": units.get("stress", "unknown"),
                                        "components": ("xx", "yy", "zz", "xy", "yz", "zx")})
    cells, kinds, namespaces = [], [], []
    namespace_names = ('radioss:1D', 'radioss:2D', 'radioss:3D', 'radioss:SPH')
    for block in mesh.cells:
        if block.type not in _CELL_TYPES:
            raise ResultError("CELL_TYPE", f"unsupported animation topology {block.type}; no cells were discarded")
        cells.extend(tuple(map(int, row)) for row in block.data)
        kinds.extend([_CELL_TYPES[block.type]] * len(block.data))
        namespace = 0 if block.type in {'line', 'line3'} else 1 if block.type in {
            'triangle', 'triangle6', 'quad', 'quad8', 'quad9'} else 3 if block.type == 'vertex' else 2
        namespaces.extend([namespace] * len(block.data))
    cells, kinds, tetra_collapses = _radioss_animation_cells(cells, kinds)
    fields = {n: _field(n, "node", v, units, declarations) for n, v in mesh.point_data.items() if n != "radioss:node_id"}
    cell_data = {}
    for name, blocks in mesh.cell_data.items():
        if len(blocks) != len(mesh.cells) or any(len(a) != len(c.data) for a, c in zip(blocks, mesh.cells)):
            raise ResultError("COVERAGE", f"incomplete animation cell field {name}")
        cell_data[name] = np.concatenate(blocks)
        if name not in {"radioss:element_id", "radioss:part"}:
            key = name if name not in fields else "element:" + name
            fields[key] = _field(name, "element", cell_data[name], units, declarations)
    def scalar(name):
        value = mesh.field_data.get(name)
        return None if value is None else float(np.asarray(value).reshape(-1)[0])
    node_ids = mesh.point_data.get("radioss:node_id")
    elem_ids = cell_data.get("radioss:element_id")
    _unchanged(provenance)
    return ResultFrame(mesh.points, tuple(cells), np.asarray(kinds), fields, provenance, scalar("meshio:time"),
                       None if node_ids is None else np.asarray(node_ids).reshape(-1),
                       None if elem_ids is None else np.asarray(elem_ids).reshape(-1),
                       cell_data.get("radioss:part"), "radioss:node_id" if node_ids is not None else "unavailable",
                       "radioss:element_id" if elem_ids is not None else "unavailable",
                       units.get("length", "unknown"), units.get("time", "unknown"), "deformed",
                       {"displacement_uses_coordinate_units": True,"alive_field":"radioss:alive",
                        "radioss_tetra4_animation_collapses": tetra_collapses,
                        "radioss_animation_topology_version": RADIOSS_ANIMATION_TOPOLOGY_VERSION,
                        "part_names":{str(region.tag):region.name for region in mesh.regions if getattr(region,"kind",None)=="cell"},
                        'element_identity_note': 'Native IDs are family-qualified; zero IDs are anonymous animation display cells, retained without solver identity.'},
                       element_namespaces=np.asarray(namespaces, dtype=np.uint8), element_namespace_names=namespace_names,
                       element_id_coverage=None if elem_ids is None else np.asarray(elem_ids).reshape(-1) != 0)


def read_frame(path, **kwargs):
    path = Path(path)
    if path.suffix.lower() == ".vtu":
        return read_vtu(path, **kwargs)
    if path.suffix.lower()==".op2":
        from .op2 import read_op2
        return read_op2(path,**kwargs)
    if path.suffix.lower() in {".vtk",".vtkhdf"}:
        from .vtk_formats import read_vtk_dataset
        return read_vtk_dataset(path,**kwargs)
    if re.search(r"A\d{3}$", path.name, re.I):
        return read_animation(path, **kwargs)
    raise ResultError("FORMAT", f"no frame reader registered for {path.name}")


def read_history(path, *, units=None, requested=None, max_samples=None):
    """Read all T01/T02/T03 binary groups, preserving unrecognized variable codes.

    The optional requested set contains complete output channel names. Binary
    titles are not supplied by meshio++; that limitation remains in provenance.
    """
    m = _meshio()
    units = coherent_units(units or {})
    provenance = Provenance.of(path, "meshioplusplus/radioss_th", m.__version__,
                               ("Binary titles/date are unavailable from this reader; no display names were guessed.",))
    times, columns, specs = [], {}, {}
    layout = None
    native_factors=None
    for time, mesh in m.read_sequence(path, file_format="radioss_th"):
        if max_samples is not None and len(times) >= max_samples:
            raise ResultError("LIMIT", "history sample limit exceeded")
        values = {}
        factors=mesh.field_data.get("radioss_th:unit_factors")
        factors=None if factors is None else tuple(float(v) for v in np.asarray(factors).reshape(-1))
        if not times:native_factors=factors
        elif factors!=native_factors:raise ResultError("SCHEMA_CHANGED","native unit factors changed between steps")
        for key, raw in mesh.field_data.items():
            if not key.startswith("radioss_th:") or key.endswith((":ids", ":variables", ":unit_factors")):
                continue
            chunks = key.split(":")
            if (len(chunks) == 3 and chunks[1] == "global") or (len(chunks) == 4 and chunks[1] in {"part", "subset"}):
                values[key] = float(np.asarray(raw).reshape(-1)[0])
                dims=named_contract(chunks[1],chunks[-1]);quantity=quantity_for(dims)
                specs[key] = dict(entity_kind=chunks[1], entity_id=None if chunks[1] == "global" else int(chunks[2]), variable_code=chunks[-1],dimensions=dims,quantity=quantity,unit=units.get(quantity,"unknown"))
                continue
            if len(chunks) != 3:
                continue
            ids, codes = mesh.field_data.get(key+":ids"), mesh.field_data.get(key+":variables")
            if ids is None or codes is None:
                raise ResultError("IDS", f"missing native group identity for {key}")
            raw = np.asarray(raw)
            if raw.shape != (len(ids), len(codes)):
                raise ResultError("SHAPE", key)
            for i, entity in enumerate(ids):
                for j, code in enumerate(codes):
                    variable, quantity, dims, measure, unit = channel_semantics(chunks[1], int(code), units)
                    name = f"{key}:{int(entity)}:{variable}"
                    values[name] = float(raw[i, j])
                    specs[name] = dict(entity_kind="section" if chunks[1]=="sectio" else chunks[1], group_id=int(chunks[2]), entity_id=int(entity),
                                       variable_code=int(code), quantity=quantity, dimensions=dims, measure=measure, unit=unit)
        if requested is not None:
            missing = set(requested)-values.keys()
            if missing: raise ResultError("CHANNEL", f"missing channels: {sorted(missing)}")
            values = {key: values[key] for key in requested}
        if layout is None: layout = tuple(values)
        if set(values) != set(layout): raise ResultError("SCHEMA_CHANGED", "history channels changed between steps")
        times.append(time)
        for key in layout: columns.setdefault(key, []).append(values[key])
    if not times: raise ResultError("EMPTY", "history contains no complete samples")
    _unchanged(provenance)
    curves = tuple(HistoryCurve(key, times, values, (provenance,), time_unit=units.get("time", "unknown"), unit_context=units, **specs[key])
                   for key, values in columns.items())
    return HistoryDataset(curves, provenance, provenance.notes,{"native_unit_factors":native_factors,"unit_declarations":tuple(sorted(units.items()))})


def read_history_series(paths,*,expected_hashes=None,**kwargs):
    """Join consecutive Engine histories; conflicting overlaps are never hidden."""
    datasets=[read_history(path,**kwargs) for path in paths]
    if not datasets:raise ResultError("EMPTY","no history files selected")
    expected={str(Path(p).resolve()):digest for p,digest in (expected_hashes or {}).items()}
    curves={}
    for data in datasets:
        provenance=data.provenance
        if provenance.path in expected and expected[provenance.path]!=provenance.sha256:raise ResultError("SOURCE_CHANGED",provenance.path)
        for current in data.curves:
            if current.name not in curves:curves[current.name]=current;continue
            previous=curves[current.name]
            signature=lambda c:(c.entity_kind,c.entity_id,c.group_id,c.variable_code,c.unit,c.time_unit,dict(c.dimensions),c.measure)
            if signature(previous)!=signature(current):raise ResultError("SCHEMA_CHANGED",current.name)
            offset=0
            if current.time[0]==previous.time[-1]:
                if current.values[0]!=previous.values[-1]:raise ResultError("OVERLAP",f"conflicting shared boundary for {current.name}")
                offset=1
            elif current.time[0]<previous.time[-1]:raise ResultError("OVERLAP",f"history segments overlap for {current.name}")
            curves[current.name]=replace(previous,time=np.r_[previous.time,current.time[offset:]],values=np.r_[previous.values,current.values[offset:]],
                provenance=tuple(dict.fromkeys((*previous.provenance,*current.provenance))),operations=(*previous.operations,"concatenate consecutive history segment"))
    if kwargs.get("max_samples") is not None and any(len(c.time)>kwargs["max_samples"] for c in curves.values()):raise ResultError("LIMIT","combined history sample limit exceeded")
    return HistoryDataset(tuple(curves.values()),datasets[0].provenance,tuple(dict.fromkeys(note for d in datasets for note in d.notes)),
                          {"sources":tuple((d.provenance.path,d.provenance.sha256) for d in datasets),"segment_count":len(datasets),"segment_metadata":tuple(dict(d.metadata) for d in datasets)})
