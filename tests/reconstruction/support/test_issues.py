import json
import socket
from collections import Counter
from importlib import resources

import pytest

from caelab_prep.reconstruction.support import issues

EXPECTED_PAGES = {
    **dict.fromkeys(
        "P15 P386 P456 P519 P569 P586 P587 P621 P626 P627 P671 P675".split(), (102,)
    ),
    **dict.fromkeys(
        "P422 P482 P511 P521 P526 P560 P564 P571 P574 P645 P650 P673 P681".split(),
        (103,),
    ),
    **dict.fromkeys(
        "P82 P184 P243 P537 P545 P546 P547 P605 P608 P613 P620 P623 P624 P628 P680".split(),
        (104,),
    ),
    **dict.fromkeys(
        "P320 P406 P553 P556 P610 P612 P615 P617 P644 P646".split(), (105,)
    ),
    **dict.fromkeys("P270 P609 P611 P676".split(), (106,)),
    "P642": (103, 163),
}
ROW_FIELDS = {
    "id",
    "category",
    "summary",
    "review_advice",
    "pdf_pages",
    "scope",
    "replica_status",
}


@pytest.fixture(autouse=True)
def clear_private_resource_cache():
    issues._catalogue.cache_clear()
    yield
    issues._catalogue.cache_clear()


def resource_document():
    return json.loads(
        resources.files("caelab_prep.reconstruction.support")
        .joinpath("known_issues.json")
        .read_text(encoding="utf-8")
    )


def test_every_documented_identifier_and_page_is_present_once():
    rows = issues.known_issues()
    assert isinstance(rows, tuple) and len(rows) == 55
    assert {row["id"]: tuple(row["pdf_pages"]) for row in rows} == EXPECTED_PAGES
    assert [row["id"] for row in rows] == sorted(
        EXPECTED_PAGES, key=lambda value: int(value[1:])
    )
    assert Counter(row["category"] for row in rows) == {
        "CAD import": 1,
        "Midsurface": 9,
        "Meshing": 17,
        "Elements": 9,
        "Cards": 5,
        "Export": 4,
        "Fibre": 4,
        "Results": 2,
        "Program": 4,
    }
    assert issues.categories() == (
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


def test_reference_scope_is_explicit_and_source_only_fields_are_absent():
    document = resource_document()
    assert set(document) == {"schema_version", "issues"}
    for row in issues.known_issues():
        assert set(row) == ROW_FIELDS
        assert row["scope"] == "upstream_documented_reference"
        assert row["replica_status"] == "not_inferred"
        assert row["summary"] and row["review_advice"]
        assert row["summary"].isascii() and row["review_advice"].isascii()
    # The installed document is an independent reference index, not the source
    # research manifest or a copied vendor description/body payload.
    keys = set(document) | set().union(*(set(row) for row in document["issues"]))
    assert keys.isdisjoint(
        {
            "description_ko",
            "observed_runtime",
            "policy",
            "raw_text",
            "vendor_body",
            "source_text",
            "html",
            "protected_body",
        }
    )


def test_search_terms_categories_pages_and_empty_results():
    assert issues.search_issues() == issues.known_issues()
    assert issues.search_issues("  ", area="") == issues.known_issues()
    assert [r["id"] for r in issues.search_issues("  p642  REMESHING ")] == ["P642"]
    assert {r["id"] for r in issues.search_issues("104 TETRA10")} == {"P184", "P243"}
    assert [r["id"] for r in issues.search_issues("direction", area="  cards ")] == [
        "P608"
    ]
    assert [r["id"] for r in issues.search_issues("quality seam")] == ["P626"]
    assert [r["id"] for r in issues.search_issues("LAW25")] == ["P547"]
    assert [r["id"] for r in issues.search_issues("TETRA10", area="Fibre")] == ["P617"]
    assert [r["id"] for r in issues.search_issues("RBE2")] == ["P642"]
    assert len(issues.search_issues(area="MEShing")) == 17
    assert issues.search_issues("P642", area="Cards") == ()
    assert issues.search_issues("no-such-reference-999999") == ()


def test_returned_rows_and_nested_pages_cannot_modify_the_cached_index():
    rows = issues.known_issues()
    rows[0]["summary"] = "changed by a caller"
    rows[0]["pdf_pages"].append(999)
    found = issues.search_issues("P642")
    found[0]["pdf_pages"].clear()
    found[0]["replica_status"] = "fixed"
    assert issues.known_issues()[0]["summary"] != "changed by a caller"
    assert issues.known_issues()[0]["pdf_pages"] == [102]
    assert issues.search_issues("P642")[0]["pdf_pages"] == [103, 163]
    assert issues.search_issues("P642")[0]["replica_status"] == "not_inferred"


def test_loading_and_searching_have_no_network_dependency(monkeypatch):
    def deny_network(*args, **kwargs):
        raise AssertionError("Offline reference lookup attempted a network operation")

    monkeypatch.setattr(socket, "socket", deny_network)
    monkeypatch.setattr(socket, "create_connection", deny_network)
    assert len(issues.known_issues()) == 55
    assert issues.search_issues("P680")[0]["id"] == "P680"
    assert len(issues.categories()) == 9


@pytest.mark.parametrize(
    "query,area,error",
    [
        (None, None, TypeError),
        (1, None, TypeError),
        ("", 1, TypeError),
        ("", "not-an-area", ValueError),
    ],
)
def test_invalid_search_arguments_are_explicit(query, area, error):
    with pytest.raises(error):
        issues.search_issues(query, area)


@pytest.mark.parametrize(
    "kind",
    [
        "bad-json",
        "duplicate-json-key",
        "wrong-root",
        "extra-root-field",
        "unsupported-version",
        "boolean-version",
        "missing-id",
        "duplicate-id",
        "unknown-id",
        "wrong-pages",
        "boolean-page",
        "wrong-category",
        "missing-row-field",
        "vendor-field",
        "blank-summary",
        "nontext-advice",
        "wrong-scope",
        "claimed-replica-fix",
    ],
)
def test_malformed_resource_is_refused_without_partial_catalogue(monkeypatch, kind):
    document = resource_document()
    row = document["issues"][0]
    if kind == "bad-json":
        raw = "{not json"
    elif kind == "duplicate-json-key":
        raw = '{"schema_version":1,"schema_version":1,"issues":[]}'
    else:
        if kind == "wrong-root":
            document = []
        elif kind == "extra-root-field":
            document["vendor_body"] = "unexpected source payload"
        elif kind == "unsupported-version":
            document["schema_version"] = 2
        elif kind == "boolean-version":
            document["schema_version"] = True
        elif kind == "missing-id":
            document["issues"].pop()
        elif kind == "duplicate-id":
            document["issues"].append(dict(row))
        elif kind == "unknown-id":
            row["id"] = "P99999"
        elif kind == "wrong-pages":
            row["pdf_pages"] = [104]
        elif kind == "boolean-page":
            row["pdf_pages"] = [True]
        elif kind == "wrong-category":
            row["category"] = "Unknown area"
        elif kind == "missing-row-field":
            row.pop("scope")
        elif kind == "vendor-field":
            row["description_ko"] = "unexpected source field"
        elif kind == "blank-summary":
            row["summary"] = " "
        elif kind == "nontext-advice":
            row["review_advice"] = ["not a text field"]
        elif kind == "wrong-scope":
            row["scope"] = "replica_verified_bug"
        elif kind == "claimed-replica-fix":
            row["replica_status"] = "fixed"
        raw = json.dumps(document)
    monkeypatch.setattr(issues, "_resource_text", lambda: raw)
    for operation in (issues.known_issues, issues.search_issues, issues.categories):
        with pytest.raises(issues.IssueCatalogueError):
            operation()


def test_missing_packaged_resource_has_a_clear_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(issues.resources, "files", lambda package: tmp_path)
    with pytest.raises(issues.IssueCatalogueError, match="cannot be read"):
        issues.known_issues()
