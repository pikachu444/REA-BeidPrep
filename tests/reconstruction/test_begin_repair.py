from pathlib import Path
import pytest
from caelab_prep.radioss import DeckResource
from caelab_prep.application import PrepSession
from caelab_prep.reconstruction.adoption import append_generated_cards
from caelab_prep.cae_core import PrepError

BEGIN='/BEGIN\r\nRepaired model\r\n      2026         0\r\n                  Mg                  mm                   s\r\n                  Mg                  mm                   s\r\n'


def test_created_begin_precedes_existing_cards_and_leading_include(tmp_path):
    source=tmp_path/'model.rad';source.write_bytes(b'#RADIOSS STARTER\r\n# retained comment\r\n#include nodes.inc\r\n/MAT/LAW1/1\r\nSteel\r\n             7.8e-09\r\n              210000                 0.3\r\n/END\r\n')
    (tmp_path/'nodes.inc').write_bytes(b'/NODE\r\n         1                   0                   0                   0\r\n')
    session=PrepSession();session.open_rad(source);before=session.document.tokens();original=source.read_bytes()
    append_generated_cards(session,[BEGIN],label='Repair missing BEGIN')
    raw=session._model_resource(None).render()
    assert raw.startswith(b'#RADIOSS STARTER\r\n# retained comment\r\n/BEGIN\r\n')
    assert raw.index(b'/BEGIN')<raw.index(b'#include')<raw.index(b'/MAT')
    assert source.read_bytes()==original
    path=tmp_path/'model.caeprep';session.save_project(path);other=PrepSession();other.open_project(path)
    assert other._model_resource(None).render()==raw
    other.export_rad(tmp_path/'export/model_0000.rad')
    session.undo();assert session.document.tokens()==before
    session.redo();assert session._model_resource(None).render()==raw


def test_begin_repair_refuses_duplicate_and_include_without_mutation():
    for resource in (DeckResource((BEGIN+'/END\r\n').encode()),DeckResource(b'/NODE\n',is_include=True)):
        before=resource.snapshot()
        with pytest.raises(PrepError):resource.inserted_state(BEGIN)
        assert resource.snapshot()==before
    resource=DeckResource(b'/NODE\n/END\n')
    with pytest.raises(PrepError):resource.inserted_states([BEGIN,BEGIN])
