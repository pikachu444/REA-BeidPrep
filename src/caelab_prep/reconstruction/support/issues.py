"""Offline reference index for issues documented by the upstream application.

Summaries and review advice are independently written. A row does not assert
that the same problem exists, has been reproduced, or has been fixed in Replica.
"""

from __future__ import annotations

from copy import deepcopy
from functools import lru_cache
from importlib import resources
import json


class IssueCatalogueError(ValueError):
    """The installed offline reference resource is absent or invalid."""


_CATEGORY_ORDER = (
    "CAD import",
    "Midsurface",
    "Meshing",
    "Elements",
    "Cards",
    "Export",
    "Fibre",
    "Results",
    "Program",
)
_ROW_FIELDS = frozenset(
    {
        "id",
        "category",
        "summary",
        "review_advice",
        "pdf_pages",
        "scope",
        "replica_status",
    }
)
# Documented identifiers/page references are technical facts, independent of
# the prose in the reference manual. This also prevents partial resource loads.
_EXPECTED_PAGES = {
    "P15": (102,),
    "P82": (104,),
    "P184": (104,),
    "P243": (104,),
    "P270": (106,),
    "P320": (105,),
    "P386": (102,),
    "P406": (105,),
    "P422": (103,),
    "P456": (102,),
    "P482": (103,),
    "P511": (103,),
    "P519": (102,),
    "P521": (103,),
    "P526": (103,),
    "P537": (104,),
    "P545": (104,),
    "P546": (104,),
    "P547": (104,),
    "P553": (105,),
    "P556": (105,),
    "P560": (103,),
    "P564": (103,),
    "P569": (102,),
    "P571": (103,),
    "P574": (103,),
    "P586": (102,),
    "P587": (102,),
    "P605": (104,),
    "P608": (104,),
    "P609": (106,),
    "P610": (105,),
    "P611": (106,),
    "P612": (105,),
    "P613": (104,),
    "P615": (105,),
    "P617": (105,),
    "P620": (104,),
    "P621": (102,),
    "P623": (104,),
    "P624": (104,),
    "P626": (102,),
    "P627": (102,),
    "P628": (104,),
    "P642": (
        103,
        163,
    ),
    "P644": (105,),
    "P645": (103,),
    "P646": (105,),
    "P650": (103,),
    "P671": (102,),
    "P673": (103,),
    "P675": (102,),
    "P676": (106,),
    "P680": (104,),
    "P681": (103,),
}


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise IssueCatalogueError(
                "Known-issues resource contains a duplicate JSON key."
            )
        result[key] = value
    return result


def _resource_text():
    try:
        return (
            resources.files(__package__)
            .joinpath("known_issues.json")
            .read_text(encoding="utf-8")
        )
    except (OSError, UnicodeError) as exc:
        raise IssueCatalogueError(
            "The offline known-issues resource cannot be read."
        ) from exc


def _validate(document):
    if not isinstance(document, dict) or set(document) != {"schema_version", "issues"}:
        raise IssueCatalogueError(
            "Known-issues resource has an unrecognized document structure."
        )
    if type(document["schema_version"]) is not int or document["schema_version"] != 1:
        raise IssueCatalogueError("Known-issues resource schema is unsupported.")
    rows = document["issues"]
    if not isinstance(rows, list):
        raise IssueCatalogueError("Known-issues resource must contain an issue list.")
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != _ROW_FIELDS:
            raise IssueCatalogueError(
                "Known-issues resource contains an invalid issue structure."
            )
        identity = row["id"]
        if (
            not isinstance(identity, str)
            or identity not in _EXPECTED_PAGES
            or identity in seen
        ):
            raise IssueCatalogueError(
                "Known-issues resource contains an unknown or repeated issue ID."
            )
        seen.add(identity)
        if row["category"] not in _CATEGORY_ORDER:
            raise IssueCatalogueError(
                f"Known-issues resource has an unknown area for {identity}."
            )
        for field, limit in (("summary", 600), ("review_advice", 900)):
            value = row[field]
            if (
                not isinstance(value, str)
                or not value.strip()
                or value != value.strip()
                or len(value) > limit
            ):
                raise IssueCatalogueError(
                    f"Known-issues resource has invalid {field} text for {identity}."
                )
        pages = row["pdf_pages"]
        if (
            not isinstance(pages, list)
            or any(type(page) is not int for page in pages)
            or tuple(pages) != _EXPECTED_PAGES[identity]
        ):
            raise IssueCatalogueError(
                f"Known-issues resource has an invalid page reference for {identity}."
            )
        if (
            row["scope"] != "upstream_documented_reference"
            or row["replica_status"] != "not_inferred"
        ):
            raise IssueCatalogueError(
                f"Known-issues resource has an invalid reference-status declaration for {identity}."
            )
    if seen != set(_EXPECTED_PAGES):
        raise IssueCatalogueError(
            "Known-issues resource is incomplete; all 55 documented IDs are required."
        )
    return tuple(sorted(rows, key=lambda row: int(row["id"][1:])))


@lru_cache(maxsize=1)
def _catalogue():
    try:
        document = json.loads(_resource_text(), object_pairs_hook=_unique_object)
    except (json.JSONDecodeError, UnicodeError) as exc:
        raise IssueCatalogueError(
            "The offline known-issues resource is not valid JSON."
        ) from exc
    return _validate(document)


def known_issues() -> tuple[dict, ...]:
    """Return all 55 references in numeric ID order, detached from cached data."""
    return deepcopy(_catalogue())


def categories() -> tuple[str, ...]:
    """Return documented areas in the reference manual's order."""
    _catalogue()  # An invalid or missing resource is an error, not an empty index.
    return _CATEGORY_ORDER


def search_issues(query: str = "", area: str | None = None) -> tuple[dict, ...]:
    """Filter offline references by area and case-insensitive search terms.

    Whitespace separates terms; every term must occur somewhere in the ID,
    area, summary, review advice, or page numbers. An empty query matches all.
    Area names are case-insensitive. Unknown nonempty areas are explicit errors.
    Returned rows are independent copies; searching does not alter the index.
    """
    if not isinstance(query, str):
        raise TypeError("Known-issue search text must be a string.")
    if area is not None and not isinstance(area, str):
        raise TypeError("Known-issue area must be a string or None.")
    area = area.strip().casefold() if area else ""
    if area and area not in {value.casefold() for value in _CATEGORY_ORDER}:
        raise ValueError("Unknown known-issue area.")
    terms = query.casefold().split()
    result = []
    for row in _catalogue():
        if area and row["category"].casefold() != area:
            continue
        text = " ".join(
            (
                row["id"],
                row["category"],
                row["summary"],
                row["review_advice"],
                " ".join(map(str, row["pdf_pages"])),
            )
        ).casefold()
        if all(term in text for term in terms):
            result.append(row)
    return deepcopy(tuple(result))
