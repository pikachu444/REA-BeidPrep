"""Replay explicit CAD-bound Gmsh size fields across native process restarts.

An MSH checkpoint does not retain the background field graph. Keep this small
JSON plan in ``producer['active_size_fields']`` and install it after importing
the same source CAD, merging its checkpoint and restoring its size options.
The caller still owns input MSH binding, meshing, deadlines and mesh audits.

Only point-distance and sampled CAD-curve-distance gradients are supported.
``Distance.Sampling`` is preserved explicitly: a sampled curve distance is
not an exact continuous CAD-distance bound. These are requested size fields,
not guarantees on the final element edge lengths. Installation is intended
for a fresh controlled process without an unrecorded size callback or fields.

Primary API: https://gmsh.info/doc/texinfo/gmsh.html#t10
and the ``gmsh/model/mesh/field`` reference in the same official manual.
"""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import importlib.util
import json
import math
from pathlib import Path
import re


SCHEMA = "rea.gmsh-size-fields.v1"
SIZE_OPTIONS = ("Mesh.MeshSizeMin", "Mesh.MeshSizeMax", "Mesh.MeshSizeFactor",
                "Mesh.MeshSizeFromPoints", "Mesh.MeshSizeFromCurvature",
                "Mesh.MeshSizeExtendFromBoundary")
MAX_RECIPES = 128
MAX_CURVES = 64
MAX_SAMPLING = 4096


def _encoded(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, allow_nan=False).encode("utf-8")


def plan_sha256(value):
    """Hash canonical JSON, independent of indentation and dictionary order."""
    return sha256(_encoded(value)).hexdigest()


def _sha(value, name):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError(f"{name} must be a lowercase SHA256")
    return value


def _number(value, name, *, positive=False):
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value) or (positive and value <= 0)):
        raise ValueError(f"{name} must be a finite {'positive ' if positive else ''}number")
    return float(value)


def _options(value):
    if not isinstance(value, dict) or set(value) != set(SIZE_OPTIONS):
        raise ValueError("Record every supported size option, without unknown keys")
    result = {key: _number(value[key], key) for key in SIZE_OPTIONS}
    if (result["Mesh.MeshSizeMax"] <= 0 or result["Mesh.MeshSizeMin"] < 0
            or result["Mesh.MeshSizeMin"] > result["Mesh.MeshSizeMax"]
            or result["Mesh.MeshSizeFactor"] <= 0
            or result["Mesh.MeshSizeFromCurvature"] < 0
            or result["Mesh.MeshSizeFromPoints"] not in (0, 1)
            or result["Mesh.MeshSizeExtendFromBoundary"] not in (0, 1, 2)):
        raise ValueError("Invalid recorded size options")
    return result


def _recipe(value, maximum_size, curve_ids):
    if not isinstance(value, dict):
        raise ValueError("A size recipe must be an object")
    common = {"id", "kind", "minimum_size_mm", "growth"}
    specific = {"point_distance": {"point_mm"},
                "curve_distance": {"curves", "sampling"}}
    kind = value.get("kind")
    if kind not in specific or set(value) != common | specific[kind]:
        raise ValueError("Unsupported size recipe or unknown recipe keys")
    identity = value["id"]
    if not isinstance(identity, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}", identity):
        raise ValueError("Recipe identifiers must be short plain identifiers")
    size = _number(value["minimum_size_mm"], "minimum_size_mm", positive=True)
    growth = _number(value["growth"], "growth")
    if size > maximum_size or not 0 <= growth <= 4:
        raise ValueError("Recipe size or growth exceeds the supported range")
    result = dict(id=identity, kind=kind, minimum_size_mm=size, growth=growth)
    if kind == "point_distance":
        point = value["point_mm"]
        if not isinstance(point, (list, tuple)) or len(point) != 3:
            raise ValueError("A point recipe requires three physical millimetre coordinates")
        result["point_mm"] = [_number(v, "point_mm") for v in point]
    else:
        curves = value["curves"]
        if (not isinstance(curves, (list, tuple)) or not 1 <= len(curves) <= MAX_CURVES
                or any(isinstance(v, bool) or not isinstance(v, int) or v <= 0 for v in curves)
                or len(set(curves)) != len(curves) or not set(curves) <= curve_ids):
            raise ValueError("Recipe curves must be distinct existing source-CAD curve tags")
        sampling = value["sampling"]
        if isinstance(sampling, bool) or not isinstance(sampling, int) or not 2 <= sampling <= MAX_SAMPLING:
            raise ValueError("Curve distance sampling must be an integer from 2 to 4096")
        result.update(curves=sorted(curves), sampling=sampling)
    return result


def _domain_curves(domain):
    try:
        _encoded(domain)
        curves = domain["inventory"]["1"]
    except (TypeError, KeyError, ValueError) as error:
        raise ValueError("Expected a finite source CAD domain record") from error
    if (not isinstance(curves, list) or len(curves) != len(set(curves))
            or any(isinstance(v, bool) or not isinstance(v, int) or v <= 0 for v in curves)):
        raise ValueError("Invalid source domain curve inventory")
    return set(curves)


def validate_plan(value, *, source_sha256, domain, size_options):
    """Validate exact source/domain/profile binding before any native mutation."""
    keys = {"schema", "source_sha256", "domain_sha256", "size_options", "recipes", "history"}
    if not isinstance(value, dict) or set(value) != keys or value["schema"] != SCHEMA:
        raise ValueError("Unsupported size field plan schema")
    expected_source = _sha(source_sha256, "source_sha256")
    if value["source_sha256"] != expected_source or value["domain_sha256"] != plan_sha256(domain):
        raise ValueError("Size field plan belongs to a different source CAD/domain")
    options = _options(size_options)
    if _options(value["size_options"]) != options:
        raise ValueError("Size field plan belongs to a different size profile")
    curves = _domain_curves(domain)
    raw = value["recipes"]
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_RECIPES:
        raise ValueError("Size recipe count is outside the bounded budget")
    recipes = [_recipe(r, options["Mesh.MeshSizeMax"], curves) for r in raw]
    if len({r["id"] for r in recipes}) != len(recipes):
        raise ValueError("Duplicate recipe identity")
    if len({c for r in recipes for c in r.get("curves", [])}) > MAX_CURVES:
        raise ValueError("Combined curve field budget exceeded")
    history = value["history"]
    if not isinstance(history, list) or not 1 <= len(history) <= 128:
        raise ValueError("Invalid size recipe lineage")
    for entry in history:
        if not isinstance(entry, dict) or set(entry) != {"previous_plan_sha256", "added_ids", "replaced_ids"}:
            raise ValueError("Invalid size recipe history entry")
        if entry["previous_plan_sha256"] is not None:
            _sha(entry["previous_plan_sha256"], "previous_plan_sha256")
        for key in ("added_ids", "replaced_ids"):
            names = entry[key]
            if (not isinstance(names, list) or len(names) != len(set(names))
                    or any(not isinstance(n, str) for n in names)):
                raise ValueError("Invalid size recipe history identifiers")
    return dict(schema=SCHEMA, source_sha256=expected_source, domain_sha256=plan_sha256(domain),
                size_options=options, recipes=recipes, history=deepcopy(history))


def make_plan(*, source_sha256, domain, size_options, recipes, previous=None, replace_ids=()):
    """Append fields or explicitly replace named fields; retain all others.

    No implicit reconstruction from old free-form logs is attempted. A legacy
    producer without ``active_size_fields`` needs an explicit initial plan.
    """
    options = _options(size_options)
    curves = _domain_curves(domain)
    if not isinstance(recipes, (list, tuple)) or not recipes:
        raise ValueError("An explicit nonempty recipe update is required")
    new = [_recipe(r, options["Mesh.MeshSizeMax"], curves) for r in recipes]
    if len({r["id"] for r in new}) != len(new):
        raise ValueError("Duplicate new recipe identity")
    if not isinstance(replace_ids, (list, tuple)) or len(set(replace_ids)) != len(replace_ids):
        raise ValueError("Explicit replacement identifiers must be distinct")
    replacement = set(replace_ids)
    if previous is None:
        if replacement:
            raise ValueError("Cannot replace a field without its previous plan")
        old, history, previous_hash = [], [], None
    else:
        old_plan = validate_plan(previous, source_sha256=source_sha256, domain=domain, size_options=options)
        old, history, previous_hash = old_plan["recipes"], old_plan["history"], plan_sha256(previous)
    old_ids, new_ids = {r["id"] for r in old}, {r["id"] for r in new}
    if replacement != old_ids & new_ids:
        raise ValueError("Every replaced recipe must be explicitly named and supplied")
    combined = [r for r in old if r["id"] not in replacement] + new
    history = [*history, dict(previous_plan_sha256=previous_hash,
                              added_ids=sorted(new_ids-old_ids), replaced_ids=sorted(replacement))]
    result = dict(schema=SCHEMA, source_sha256=source_sha256, domain_sha256=plan_sha256(domain),
                  size_options=options, recipes=combined, history=history)
    return validate_plan(result, source_sha256=source_sha256, domain=domain, size_options=options)


def producer_with_plan(producer, plan):
    """Retain the complete producer and its other history while attaching a plan."""
    if producer.get("source_sha256") != plan.get("source_sha256"):
        raise ValueError("Producer and field plan refer to different CAD sources")
    previous = producer.get("active_size_fields")
    if previous is not None and previous != plan:
        if plan["history"][-1]["previous_plan_sha256"] != plan_sha256(previous):
            raise ValueError("The new active plan does not extend the producer's current plan")
    result = deepcopy(producer)
    result["active_size_fields"] = deepcopy(plan)
    return result


def _batches():
    path = Path(__file__).with_name("gmsh_surface_batches.py")
    spec = importlib.util.spec_from_file_location("_size_fields_batches", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def install_plan(gmsh, plan, *, source_path, check=None):
    """Install a validated plan in the caller's original-CAD native model.

    Configure the plan's six size options first. Existing fields are refused
    rather than silently overwritten. The source must already be imported by
    the caller; source bytes, domain and effective size options are rechecked.
    This function adds no CAD entities, nodes or elements and never meshes.
    """
    check = check or (lambda: None)
    check()
    source_hash = _batches().digest(Path(source_path))
    domain = _batches().domain_record(gmsh.model)
    options = {key: gmsh.option.getNumber(key) for key in SIZE_OPTIONS}
    validated = validate_plan(plan, source_sha256=source_hash, domain=domain, size_options=options)
    field = gmsh.model.mesh.field
    if len(field.list()):
        raise ValueError("Unrecorded native size fields already exist; use a fresh controlled model")
    created, output_fields = [], []
    try:
        for recipe in validated["recipes"]:
            check()
            if recipe["kind"] == "point_distance":
                x, y, z = recipe["point_mm"]
                expression = f"Sqrt((x-({x:.17g}))^2+(y-({y:.17g}))^2+(z-({z:.17g}))^2)"
            else:
                distance = field.add("Distance")
                created.append(distance)
                field.setNumbers(distance, "CurvesList", recipe["curves"])
                field.setNumber(distance, "Sampling", recipe["sampling"])
                expression = f"F{distance}"
            tag = field.add("MathEval")
            created.append(tag)
            field.setString(tag, "F", f"{recipe['minimum_size_mm']:.17g}+{recipe['growth']:.17g}*({expression})")
            output_fields.append(tag)
        minimum = field.add("Min")
        created.append(minimum)
        field.setNumbers(minimum, "FieldsList", output_fields)
        check()
        if _batches().digest(Path(source_path)) != source_hash:
            raise ValueError("Source CAD bytes changed while installing the size field plan")
        field.setAsBackgroundMesh(minimum)
    except BaseException as original_error:
        # No background switch occurs before every recipe is installed and
        # all preconditions pass. Remove only this call's fields on failure.
        failures = []
        for tag in reversed(created):
            try:
                field.remove(tag)
            except BaseException as cleanup_error:
                failures.append((int(tag), str(cleanup_error)))
        if failures:
            raise RuntimeError(f"Size field installation failed and cleanup was incomplete: {failures}") from original_error
        raise
    return dict(plan_sha256=plan_sha256(validated), source_sha256=source_hash,
                domain_sha256=validated["domain_sha256"], size_options=options,
                recipe_ids=[r["id"] for r in validated["recipes"]],
                created_field_tags=list(map(int, created)), background_field_tag=int(minimum),
                CAD_and_mesh_mutated=False,
                curve_distance_scope="Sampled native Distance field with recorded Sampling; not a continuous-distance bound")
