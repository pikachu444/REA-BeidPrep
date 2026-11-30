"""Independent, Qt-free result contracts. Unknown metadata stays unknown."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Mapping
import hashlib
import numpy as np


class ResultError(ValueError):
    def __init__(self, code: str, detail: str):
        self.code = code
        super().__init__(f"{code}: {detail}")


def frozen_array(value, *, dtype=None, ndim=None):
    data = np.array(value, dtype=dtype, copy=True)
    if ndim is not None and data.ndim != ndim:
        raise ResultError("SHAPE", f"expected {ndim} dimensions, got {data.shape}")
    if data.dtype.kind not in "biuf":
        raise ResultError("DTYPE", "numeric arrays are required")
    # A bytes-backed view cannot be made writable by resetting NumPy flags.
    return np.frombuffer(data.tobytes(), dtype=data.dtype).reshape(data.shape)


def _ids(values, size, label, *, unique=True):
    if values is None:
        return None
    data = np.asarray(values)
    if data.ndim != 1 or len(data) != size or data.dtype.kind not in "iu":
        raise ResultError("IDS", f"{label} must have one integer per entity")
    if unique and len(np.unique(data)) != size:
        raise ResultError("IDS", f"{label} must be unique")
    return frozen_array(data)


@dataclass(frozen=True)
class Provenance:
    path: str
    sha256: str
    reader: str
    reader_version: str
    notes: tuple[str, ...] = ()

    @classmethod
    def of(cls, path, reader, version, notes=()):
        path = Path(path).resolve()
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        return cls(str(path), digest.hexdigest(), reader, version, tuple(notes))


@dataclass(frozen=True)
class ResultField:
    name: str
    association: str
    values: np.ndarray
    unit: str = "unknown"
    quantity: str = "unknown"
    basis: str = "unknown"
    components: tuple[str, ...] = ()
    coverage: np.ndarray | None = None
    value_form: str = "real"

    def __post_init__(self):
        if self.association not in {"node", "element"}:
            raise ResultError("ASSOCIATION", self.association)
        if self.value_form not in {"real", "imaginary", "component_magnitude", "component_phase", "power_spectral_density", "rms", "zero_crossing_rate", "autocorrelation"}:
            raise ResultError("COMPONENTS", "unknown complex result representation")
        values = np.asarray(self.values)
        if values.ndim == 1:
            values = values[:, None]
        if values.ndim != 2 or values.shape[1] < 1:
            raise ResultError("SHAPE", f"invalid field {self.name}")
        object.__setattr__(self, "values", frozen_array(values))
        if self.components and len(self.components) != values.shape[1]:
            raise ResultError("COMPONENTS", self.name)
        # A shell tensor can contain available in-plane components and NaNs
        # for unavailable out-of-plane components. Keep each available value.
        valid = np.isfinite(values).any(axis=1)
        if self.coverage is not None:
            mask = np.asarray(self.coverage)
            if mask.shape != valid.shape or mask.dtype.kind != "b":
                raise ResultError("COVERAGE", self.name)
            valid &= mask
        object.__setattr__(self, "coverage", frozen_array(valid))

    def scalar(self, component=0):
        if component == "magnitude":
            if self.value_form in {'power_spectral_density','zero_crossing_rate','autocorrelation'}:
                raise ResultError('COMPONENTS','a statistical component table has no physical Euclidean magnitude')
            values = np.hypot.reduce(self.values, axis=1)
        else:
            index = self.components.index(component) if isinstance(component, str) else component
            if type(index) is not int or not 0 <= index < self.values.shape[1]:
                raise ResultError("COMPONENTS", str(component))
            values = self.values[:, index].astype(float)
        result = np.array(values, dtype=float, copy=True)
        result[~self.coverage] = np.nan
        result.setflags(write=False)
        return result


@dataclass(frozen=True)
class ResultTable:
    """Native result rows, including scalar DOFs, layers and summary records.

    Identity columns are integers, retained independently of the display mesh.
    Repeated identities are valid (for example beam stations or shell layers).
    """
    name: str
    identities: np.ndarray
    identity_columns: tuple[str, ...]
    values: np.ndarray
    components: tuple[str, ...]
    component_units: tuple[str, ...] = ()
    metadata: Mapping = field(default_factory=dict)

    def __post_init__(self):
        ids=np.asarray(self.identities);values=np.asarray(self.values)
        if ids.ndim!=2 or ids.dtype.kind not in "iu" or len(self.identity_columns)!=ids.shape[1]:
            raise ResultError("IDS", "native table identity columns are inconsistent")
        if values.ndim!=2 or len(ids)!=len(values) or len(self.components)!=values.shape[1]:
            raise ResultError("SHAPE", "native table result columns are inconsistent")
        units=self.component_units or ("unknown",)*values.shape[1]
        if len(units)!=values.shape[1]:raise ResultError("UNITS", "one unit per native table column is required")
        object.__setattr__(self,"identities",frozen_array(ids))
        object.__setattr__(self,"values",frozen_array(values))
        object.__setattr__(self,"component_units",tuple(units))
        object.__setattr__(self,"metadata",MappingProxyType(dict(self.metadata)))


@dataclass(frozen=True)
class ResultFrame:
    points: np.ndarray
    cells: tuple[tuple[int, ...], ...]
    cell_types: np.ndarray
    fields: Mapping[str, ResultField]
    provenance: Provenance
    time: float | None = None
    node_ids: np.ndarray | None = None
    element_ids: np.ndarray | None = None
    part_ids: np.ndarray | None = None
    node_id_source: str = "unavailable"
    element_id_source: str = "unavailable"
    length_unit: str = "unknown"
    time_unit: str = "unknown"
    geometry_state: str = "unknown"
    metadata: Mapping = field(default_factory=dict)
    tables: Mapping[str, ResultTable] = field(default_factory=dict)
    element_namespaces: np.ndarray | None = None
    element_namespace_names: tuple[str, ...] = ()
    element_id_coverage: np.ndarray | None = None

    def __post_init__(self):
        points = frozen_array(self.points, dtype=float, ndim=2)
        if points.shape[1:] != (3,) or not np.isfinite(points).all():
            raise ResultError("GEOMETRY", "finite Nx3 points required")
        if any(np.asarray(c).dtype.kind not in "iu" for c in self.cells):
            raise ResultError("CONNECTIVITY", "indices must be integers")
        cells = tuple(tuple(int(i) for i in cell) for cell in self.cells)
        raw_kinds = np.asarray(self.cell_types)
        if raw_kinds.dtype.kind not in "iu" or np.any(raw_kinds < 0) or np.any(raw_kinds > 255):
            raise ResultError("CELL_TYPE", "invalid VTK cell types")
        kinds = frozen_array(self.cell_types, dtype=np.uint8, ndim=1)
        if len(kinds) != len(cells) or any(not c or min(c) < 0 or max(c) >= len(points) for c in cells):
            raise ResultError("CONNECTIVITY", "invalid local connectivity")
        fields = dict(self.fields)
        for key, value in fields.items():
            count = len(points) if value.association == "node" else len(cells)
            if len(value.values) != count:
                raise ResultError("SHAPE", f"field {key} does not cover its association")
        if self.time is not None and not np.isfinite(self.time):
            raise ResultError("TIME", "physical time must be finite")
        if self.geometry_state not in {"reference", "deformed", "unknown"}:
            raise ResultError("GEOMETRY", self.geometry_state)
        object.__setattr__(self, "points", points)
        object.__setattr__(self, "cells", cells)
        object.__setattr__(self, "cell_types", kinds)
        object.__setattr__(self, "fields", MappingProxyType(fields))
        object.__setattr__(self, "node_ids", _ids(self.node_ids, len(points), "node IDs"))
        element_ids = _ids(self.element_ids, len(cells), "element IDs", unique=False)
        namespaces = self.element_namespaces
        names = tuple(self.element_namespace_names)
        if namespaces is not None:
            namespaces = np.asarray(namespaces)
            if (namespaces.shape != (len(cells),) or namespaces.dtype.kind not in 'iu'
                    or not names or any(not isinstance(name, str) or not name for name in names)
                    or len(set(names)) != len(names) or np.any(namespaces < 0) or np.any(namespaces >= len(names))):
                raise ResultError('IDS', 'one declared native element namespace per cell is required')
            namespaces = frozen_array(namespaces)
        elif names:
            raise ResultError('IDS', 'native element namespace names have no per-cell assignment')
        coverage = self.element_id_coverage
        if coverage is not None:
            coverage = np.asarray(coverage)
            if coverage.shape != (len(cells),) or coverage.dtype.kind != 'b':
                raise ResultError('IDS', 'one native element identity coverage flag per cell is required')
            if element_ids is None and np.any(coverage):
                raise ResultError('IDS', 'covered native identities require a stored ID array')
            coverage = frozen_array(coverage)
        if element_ids is not None:
            valid = np.ones(len(cells), bool) if coverage is None else coverage
            selected = element_ids[valid]
            if namespaces is None:
                duplicate = len(np.unique(selected)) != len(selected)
            else:
                groups = namespaces[valid]
                order = np.lexsort((selected, groups))
                selected, groups = selected[order], groups[order]
                duplicate = np.any((selected[1:] == selected[:-1]) & (groups[1:] == groups[:-1]))
            if duplicate: raise ResultError('IDS', 'covered element IDs must be unique within their native namespace')
        object.__setattr__(self, 'element_ids', element_ids)
        object.__setattr__(self, 'element_namespaces', namespaces)
        object.__setattr__(self, 'element_namespace_names', names)
        object.__setattr__(self, 'element_id_coverage', coverage)
        if self.part_ids is not None:
            parts = frozen_array(self.part_ids, ndim=1)
            if len(parts) != len(cells) or parts.dtype.kind not in "iu":
                raise ResultError("IDS", "part ID coverage")
            object.__setattr__(self, "part_ids", parts)
        object.__setattr__(self, "metadata", MappingProxyType(dict(self.metadata)))
        if any(not isinstance(table,ResultTable) for table in self.tables.values()):raise ResultError("TABLE", "native result table required")
        object.__setattr__(self, "tables", MappingProxyType(dict(self.tables)))

    def element_namespace(self, row):
        return None if self.element_namespaces is None else self.element_namespace_names[int(self.element_namespaces[row])]

    def native_element_id(self, row):
        if self.element_ids is None or self.element_id_coverage is not None and not self.element_id_coverage[row]:
            return None
        return int(self.element_ids[row])

    def element_identity_keys(self):
        """Exact qualified keys; display cells without native IDs remain absent."""
        return tuple(None if self.native_element_id(row) is None else
                     (self.element_namespace(row), self.native_element_id(row)) for row in range(len(self.cells)))

    def display_link_mask(self):
        """Known anonymous Radioss 1D display links, never generic ID-less cells."""
        if self.element_ids is None or self.element_id_coverage is None or self.element_namespaces is None or 'radioss:1D' not in self.element_namespace_names:
            return np.zeros(len(self.cells),bool)
        family=self.element_namespace_names.index('radioss:1D')
        return (self.element_namespaces==family)&(self.element_ids==0)&~self.element_id_coverage

    def element_material_ids(self, row):
        native = self.native_element_id(row)
        if native is None: return ()
        material = self.fields.get('radioss:material')
        if material is not None and material.association == 'element' and material.values.shape[1] == 1:
            value = material.values[row, 0]
            return (int(value),) if material.coverage[row] and np.isfinite(value) and value > 0 and value == int(value) else ()
        if self.element_namespaces is not None: return ()
        return tuple(self.metadata.get('element_material_ids', {}).get(native, ()))

    def coordinates(self, displacement: str, scale: float):
        """Display deformation without altering stored coordinates or values."""
        f = self.fields[displacement]
        if f.value_form not in {"real","imaginary"}:
            raise ResultError("DISPLACEMENT", "component magnitudes or phases are not a physical displacement vector")
        if f.association != "node" or f.values.shape[1] != 3 or not f.coverage.all() or not np.isfinite(f.values).all():
            raise ResultError("DISPLACEMENT", "a complete nodal vector is required")
        if f.quantity != "displacement" or f.basis != "global":
            raise ResultError("DISPLACEMENT", "global displacement semantics must be declared")
        native_compatible = self.metadata.get("displacement_uses_coordinate_units") is True
        if (self.length_unit == "unknown" and not native_compatible) or f.unit != self.length_unit:
            raise ResultError("UNITS", "coordinate and displacement units must match")
        if self.geometry_state == "unknown" or not np.isfinite(scale):
            raise ResultError("GEOMETRY", "declare reference/deformed geometry and finite scale")
        reference = self.points - f.values if self.geometry_state == "deformed" else self.points
        return frozen_array(reference + float(scale) * f.values)


@dataclass(frozen=True)
class HistoryCurve:
    name: str
    time: np.ndarray
    values: np.ndarray
    provenance: tuple[Provenance, ...] = ()
    quantity: str = "unknown"
    unit: str = "unknown"
    time_unit: str = "unknown"
    dimensions: Mapping[str, int] = field(default_factory=dict)
    entity_kind: str | None = None
    entity_id: int | None = None
    group_id: int | None = None
    variable_code: int | str | None = None
    measure: str = "raw"
    operations: tuple[str, ...] = ()
    unit_context: Mapping[str,str] = field(default_factory=dict)

    def __post_init__(self):
        t = frozen_array(self.time, dtype=float, ndim=1)
        y = frozen_array(self.values, dtype=float, ndim=1)
        if len(t) == 0 or t.shape != y.shape or not np.isfinite(t).all() or not np.isfinite(y).all():
            raise ResultError("HISTORY", "finite, nonempty equal-length samples required")
        if np.any(np.diff(t) <= 0):
            raise ResultError("TIME", "sample coordinates must increase strictly")
        if any(type(v) is not int for v in self.dimensions.values()):
            raise ResultError("UNITS", "dimension exponents must be integers")
        object.__setattr__(self, "time", t)
        object.__setattr__(self, "values", y)
        object.__setattr__(self, "dimensions", MappingProxyType({k: v for k, v in self.dimensions.items() if v}))
        object.__setattr__(self,"unit_context",MappingProxyType(dict(self.unit_context)))

    @property
    def display_name(self):
        if not self.name.startswith("radioss_th:"):
            return self.name
        parts = self.name.split(":")
        if self.entity_kind == "global":
            return "Whole model · " + parts[-1].replace("_", " ")
        label = f"{(self.entity_kind or 'Object').title()} {self.entity_id} · {parts[-1]}"
        return label + (f" (group {self.group_id})" if self.group_id is not None else "")


@dataclass(frozen=True)
class HistoryDataset:
    curves: tuple[HistoryCurve, ...]
    provenance: Provenance
    notes: tuple[str, ...] = ()
    metadata: Mapping = field(default_factory=dict)

    def __post_init__(self):
        object.__setattr__(self,"metadata",MappingProxyType(dict(self.metadata)))
