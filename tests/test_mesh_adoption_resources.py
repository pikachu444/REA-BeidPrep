"""Resource exhaustion and cancellation cannot publish partial native models."""
from threading import Event
import os
from pathlib import Path

import pytest

from caelab_prep.application import PrepSession, storage
from caelab_prep.application import session as session_module
from caelab_prep.application import pyramid_free
from caelab_prep.application.generated_mesh_adoption import GeneratedSolidAdmission
from caelab_prep.application.mesh_adoption_resources import preflight_adoption
from caelab_prep.cae_core import PrepError
from caelab_prep.radioss.deck import DeckResource, _text_lines
from caelab_prep.reconstruction.meshing_process import meshing_cancellation_scope
from test_pyramid_free_application import mixed_package
from test_solid_wedge_profile import wedge_selection


@pytest.mark.skipif(os.name == "nt" or not Path("/proc/self/statm").is_file(), reason="Linux address-space accounting")
def test_available_memory_respects_address_space_headroom(monkeypatch):
    import resource

    page = os.sysconf("SC_PAGE_SIZE")
    current = int(Path("/proc/self/statm").read_text().split()[0]) * page
    monkeypatch.setattr(resource, "getrlimit", lambda which: (current + 8 * 1024**2, resource.RLIM_INFINITY))
    available = storage.available_memory()
    assert 0 <= available <= 8 * 1024**2


def _session(selection):
    session = PrepSession()
    session.new_document("Cancellable native adoption", {"mass": "Mg", "length": "mm", "time": "s"})
    material = session.create_material("Steel", 7.8e-9, 210000., .3)["card_id"]
    prop = session.create_solid_property("Verified mixed solid", element_family="solid_wedge6_experimental",
                                         solver_selection=selection)["card_id"]
    return session, dict(material_id=material, property_id=prop, solver_selection=selection)


def _state(session):
    description = session.describe()
    return (description["revision"], description["can_undo"], description["can_redo"],
            tuple((source.id, source.render(), source.snapshot()) for source in session._deck_resources()),
            frozenset(session._source_paths))


def test_preflight_uses_actual_headroom_without_an_element_count_ceiling(monkeypatch):
    monkeypatch.setattr(storage, "available_memory", lambda: 2**60)
    families = ((4, 3000000, 0), (8, 1000000, 0), (6, 6000000, 1))
    estimate = preflight_adoption(4000000, families, existing_deck_bytes=200000000)
    assert estimate["additional_bytes"] > 10**9
    monkeypatch.setattr(storage, "available_memory", lambda: estimate["additional_bytes"])
    assert preflight_adoption(4000000, families, existing_deck_bytes=200000000) == estimate | {
        "available_memory_bytes": estimate["additional_bytes"]}
    monkeypatch.setattr(storage, "available_memory", lambda: estimate["additional_bytes"] - 1)
    with pytest.raises(PrepError) as failure:
        preflight_adoption(4000000, families, existing_deck_bytes=200000000)
    assert failure.value.code == "insufficient_memory"
    assert failure.value.details["required_bytes"] == estimate["additional_bytes"]


def test_array_candidate_refuses_expansion_before_allocating_native_nodes(mixed_package, monkeypatch):
    candidate = pyramid_free.load_pyramid_free_candidate(mixed_package)
    before = pyramid_free.package_assets(mixed_package)[2]
    monkeypatch.setattr(storage, "available_memory", lambda: 0)
    monkeypatch.setattr(pyramid_free, "MeshNode", lambda *args: pytest.fail("Native graph was allocated before preflight"))
    with pytest.raises(PrepError) as failure:
        candidate.to_native_mesh()
    assert failure.value.code == "insufficient_memory"
    assert pyramid_free.package_assets(mixed_package)[2] == before


def test_materialized_candidate_checks_document_budget_before_validation_or_mutation(
        mixed_package, wedge_selection, monkeypatch):
    native = pyramid_free.load_pyramid_free_candidate(mixed_package).to_native_mesh()
    session, options = _session(wedge_selection)
    before = _state(session)
    monkeypatch.setattr(storage, "available_memory", lambda: 0)
    monkeypatch.setattr(GeneratedSolidAdmission, "read", lambda *a, **k: pytest.fail("Admission started before memory preflight"))
    with pytest.raises(PrepError) as failure:
        session.adopt_mesh_candidate(native, **options)
    assert failure.value.code == "insufficient_memory"
    assert _state(session) == before


@pytest.mark.parametrize("phase", ("remap", "element_writer"))
def test_cancellation_during_native_preparation_preserves_project_and_sources(
        mixed_package, wedge_selection, monkeypatch, phase):
    candidate = pyramid_free.load_pyramid_free_candidate(mixed_package)
    native = candidate.to_native_mesh()
    session, options = _session(wedge_selection)
    before = _state(session)
    assets = pyramid_free.package_assets(mixed_package)[2]
    cancel = Event()
    original = session_module.integer
    calls = 0
    threshold = 10 if phase == "remap" else 2 * len(native.nodes) + len(native.elements) + len(native.parts) + 20

    def cancelling_integer(value, *args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == threshold:
            cancel.set()
        return original(value, *args, **kwargs)

    monkeypatch.setattr(session_module, "integer", cancelling_integer)
    with meshing_cancellation_scope(cancel), pytest.raises(InterruptedError):
        session.adopt_mesh_candidate(native, **options)
    assert calls >= threshold and cancel.is_set()
    assert _state(session) == before
    assert pyramid_free.package_assets(mixed_package)[2] == assets


def test_private_restore_cancellation_is_atomic_and_does_not_poison_later_restore():
    resource = DeckResource(b"/BEGIN\nWorking\n/END\n")
    before = resource.render(), resource.snapshot()
    state = resource.snapshot()
    text = "/NODE\n" + "".join(f"{index:10d}{float(index):20.12g}{0.:20.12g}{0.:20.12g}\n" for index in range(1, 20001))
    state["created"].append({"id": "11111111-1111-1111-1111-111111111111", "text": text})

    class CancelDuringRows:
        calls = 0

        def is_set(self):
            self.calls += 1
            return self.calls >= 6

    cancel = CancelDuringRows()
    with pytest.raises(InterruptedError):
        resource.restore(state, cancel=cancel)
    assert cancel.calls == 6
    assert (resource.render(), resource.snapshot()) == before
    resource.restore(state)
    assert len(next(card.data for card in resource.cards if card.keyword == "/NODE")) == 20000


def test_successful_adoption_reuses_one_verified_admission(mixed_package, wedge_selection, monkeypatch):
    native = pyramid_free.load_pyramid_free_candidate(mixed_package).to_native_mesh()
    session, options = _session(wedge_selection)
    before = _state(session)
    original = GeneratedSolidAdmission.read.__func__
    calls = []

    def record(cls, mesh, **kwargs):
        calls.append(mesh)
        return original(cls, mesh, **kwargs)

    monkeypatch.setattr(GeneratedSolidAdmission, "read", classmethod(record))
    prepared = session._prepare_mesh_adoption(native, **options)
    assert calls == [native]
    assert _state(session) == before
    session._publish_mesh_adoption(prepared, expected_revision=before[0])
    assert session.describe()["element_count"] == len(native.elements)
    assert {row["type"] for row in session.mesh_view()["cells"]} == {"tetra", "hexahedron", "wedge"}
    session.undo()
    assert session.describe()["element_count"] == 0


@pytest.mark.parametrize("text", ("", "\n", "one\r\ntwo\rthree\n", "a\vb\fc\x1cd\x1de\x1ef\x85g\u2028h\u2029", "last"))
def test_streamed_card_validation_preserves_splitlines_semantics(text):
    assert list(_text_lines(text)) == text.splitlines()
