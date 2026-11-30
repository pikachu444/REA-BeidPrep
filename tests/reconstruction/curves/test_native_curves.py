import pytest
from caelab_prep.application import PrepSession
from caelab_prep.reconstruction.cards import CardRegistry,CardDocument
from caelab_prep.reconstruction.cards.session import capture,commit
from caelab_prep.reconstruction.curves import prepare_curve,curve_points


def test_native_comments_crlf_precision_resize_and_one_undo(tmp_path):
    before=("/BEGIN\r\ncurve source\r\n      2026\r\n                  kg                  mm                  ms\r\n"
            "                  kg                  mm                  ms\r\n/FUNCT/12\r\nMeasured force\r\n# keep experimental source comment\r\n"
            +f"{0.:20g}{0.:20g}\r\n"+f"{1.:20g}{5.:20g}\r\n"+"# keep end note\r\n/END\r\n")
    source=tmp_path/"source.rad";source.write_bytes(before.encode("latin1"));session=PrepSession();session.open_rad(source)
    identity=next(c["id"] for c in session.list_cards() if c["keyword"]=="/FUNCT/12");target=capture(session,identity);card=CardDocument(target.source,CardRegistry.builtin().get("/FUNCT",2026),2026)
    same=prepare_curve(card,curve_points(card));assert same.text==card.text
    points=((0,0),(.125,1.2345678901234567),(1,5))
    changed=prepare_curve(card,points);commit(session,target,changed)
    rendered=session.document.resources[target.resource_id].render()
    assert rendered.count(b"# keep experimental source comment")==1 and rendered.count(b"# keep end note")==1
    assert rendered.replace(b"\r\n",b"").find(b"\n")==-1
    actual=CardDocument(session.card_text(identity),card.schema,card.version)
    for a,b in zip(curve_points(actual),points):assert a==pytest.approx(b,rel=1e-14,abs=1e-15)
    session.undo();assert session.document.resources[target.resource_id].render()==before.encode("latin1")
