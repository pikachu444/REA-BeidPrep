"""Reviewable export diagnostics and explicit minimal-card repairs."""

from ..cards import CardRegistry, CardDocument
from ..cards.model import CardError
from .append import _version
from .native import validate_readonly
from ..adoption import append_generated_cards
from ...radioss.modeling import native_identity, title


def export_diagnostics(session):
    rows = []
    definitions = set()
    references = []
    groups = {}
    registry = CardRegistry.builtin()
    version = _version(session)
    for resource in session._deck_resources():
        state = resource.snapshot()
        edited = (
            set(state.get("patches", {}))
            | set(state.get("replaced", {}))
            | {c["id"] for c in state.get("created", [])}
        )
        for card in resource.cards:
            if card.keyword.upper() in ("/BEGIN", "/END"):
                continue
            context = {
                "resource_id": resource.id,
                "card_id": card.id,
                "keyword": card.keyword,
                "path": resource.name,
                "line": card.start + 1,
            }
            identity = native_identity(card.keyword)
            if identity:
                definitions.add(identity)
            try:
                schema = registry.get(card.keyword, version)
                document = CardDocument(
                    "".join(resource.lines[card.start : card.stop]), schema, version
                )
            except (CardError, ValueError) as exc:
                if card.id in edited:
                    rows.append(
                        {
                            **context,
                            "severity": "unproven",
                            "code": "unverified_text_edit",
                            "message": str(exc),
                        }
                    )
                continue
            if card.id in edited and any(
                document.lines[i].strip()
                and not document.lines[i].lstrip().startswith(("#", "$"))
                for i in document.unmodeled_lines
            ):
                rows.append(
                    {
                        **context,
                        "severity": "unproven",
                        "code": "unverified_text_edit",
                        "message": "Edited rows are outside the available typed card schema.",
                    }
                )
            for field in document.fields:
                if field.error:
                    rows.append(
                        {
                            **context,
                            "severity": "error",
                            "code": "invalid_field",
                            "field": field.path,
                            "message": field.error,
                        }
                    )
                    continue
                if (
                    card.keyword.upper().startswith("/PART/")
                    and field.spec.reference in ("MAT", "PROP")
                    and field.value in (None, 0)
                ):
                    rows.append(
                        {
                            **context,
                            "severity": "warning",
                            "code": "missing_assignment",
                            "field": field.path,
                            "message": f"Assign an existing {field.spec.reference} definition to this part before solving.",
                        }
                    )
                if field.spec.reference and field.value not in (None, 0):
                    value = int(field.value)
                    if value < 0 and field.spec.negative_semantics == "literal":
                        continue
                    key = (field.spec.reference, abs(value))
                    if field.spec.role == "identity":
                        definitions.add(key)
                    elif field.spec.role == "reference":
                        references.append((key, context, field.path))
            if card.keyword.startswith("/GRNOD/NODE/"):
                groups[("GRNOD", int(card.keyword.split("/")[3]))] = sum(
                    f.spec.reference == "NODE" and bool(f.value)
                    for f in document.fields
                )
            for field in document.fields:
                if (
                    field.spec.name.lower() in ("thick", "thickness")
                    and field.value is not None
                    and float(field.value) <= 0
                ):
                    rows.append(
                        {
                            **context,
                            "severity": "warning",
                            "code": "zero_thickness",
                            "field": field.path,
                            "message": "Assign a positive physical thickness before solving.",
                        }
                    )
    for key, context, field in references:
        if key not in definitions:
            rows.append(
                {
                    **context,
                    "severity": "error",
                    "code": "dangling_reference",
                    "namespace": key[0],
                    "id": key[1],
                    "field": field,
                    "message": f"{key[0]} {key[1]} has no definition in the open model.",
                }
            )
        elif key in groups and groups[key] == 0:
            rows.append(
                {
                    **context,
                    "severity": "error",
                    "code": "required_empty_group",
                    "namespace": key[0],
                    "id": key[1],
                    "field": field,
                    "message": "A referenced node group is empty.",
                }
            )
    for item in session.diagnostics():
        if item.get("unresolved_include"):
            rows.append({**item, "severity": "error"})
    if not any(c["keyword"].upper() == "/BEGIN" for c in session.list_cards()):
        rows.append(
            {
                "severity": "error",
                "code": "missing_begin",
                "message": "Create a BEGIN card and declare units.",
            }
        )
    try:
        validate_readonly(session)
    except Exception as exc:
        rows.append(
            {
                "severity": "error",
                "code": "readonly_initial_state",
                "message": str(exc),
                "non_overridable": True,
            }
        )
    return rows


def create_missing_parts(session, assignments):
    """Assignments explicitly supply native property/material IDs; none guessed."""
    known = {
        int(c["keyword"].split("/")[2])
        for c in session.list_cards()
        if c["keyword"].upper().startswith("/PART/")
    }
    required = {
        c.get("part_id")
        for c in session.mesh_view()["cells"]
        if c.get("part_id") is not None
    } - known
    if set(assignments) != required:
        raise ValueError(
            "Supply explicit property/material assignments for exactly the missing part IDs"
        )
    definitions = {
        identity
        for c in session.list_cards()
        if (identity := native_identity(c["keyword"])) is not None
    }
    from ..adoption import PROPERTY_FAMILIES_BY_DIMENSION

    prop_families = {
        native_identity(c["keyword"])[1]: c["keyword"].upper().split("/")[2]
        for c in session.list_cards()
        if c["keyword"].upper().startswith("/PROP/") and native_identity(c["keyword"])
    }
    cells = session.mesh_view()["cells"]
    texts = []
    for pid, (prop, mat) in assignments.items():
        if ("PROP", prop) not in definitions or ("MAT", mat) not in definitions:
            raise ValueError("Choose existing native property and material IDs")
        dimensions = {
            2 if c["type"] in ("triangle", "quad") else 1 if c["type"] == "line" else 3
            for c in cells
            if c.get("part_id") == pid
        }
        if (
            len(dimensions) != 1
            or next(iter(dimensions)) in PROPERTY_FAMILIES_BY_DIMENSION
            and prop_families[prop]
            not in PROPERTY_FAMILIES_BY_DIMENSION[next(iter(dimensions))]
        ):
            raise ValueError(
                "The selected property is incompatible with the missing part element dimension"
            )
        texts.append(f"/PART/{pid}\nRepaired part {pid}\n{prop:10d}{mat:10d}{0:10d}\n")
    return append_generated_cards(
        session, texts, label="Create missing part assignments"
    )


def create_begin(session, name, units, *, version=2026):
    if any(c["keyword"].upper() == "/BEGIN" for c in session.list_cards()):
        raise ValueError("The model already has a BEGIN card")
    if type(version) is not int or version not in (140, *range(2017, 2027)):
        raise ValueError("Choose a supported explicit deck version")
    supported = {
        "mass": ("Mg", "kg", "g"),
        "length": ("mm", "cm", "m"),
        "time": ("s", "ms"),
    }
    if set(units) != set(supported) or any(
        units[k] not in choices for k, choices in supported.items()
    ):
        raise ValueError("Declare mass, length and time explicitly")
    row = "".join(f"{units[k]:>20}" for k in ("mass", "length", "time"))
    return append_generated_cards(
        session,
        [f"/BEGIN\n{title(name)}\n{version:10d}{0:10d}\n{row}\n{row}\n"],
        label="Create missing BEGIN and declared units",
    )
