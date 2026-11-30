"""Independent raw identity and diagnostic-versus-admission boundary checks."""
import numpy as np
import pytest
from caelab_prep.application import PrepSession
from caelab_prep.reconstruction.adoption import append_generated_cards
from caelab_prep.reconstruction.tetra_diagnostic_session import capture_surface,select_surface_cells
from caelab_prep.reconstruction.tetra_diagnostics import SurfaceBody,DiagnosticCancelled,collect_surface_diagnostics

X=np.array([[0.,0,0],[1.,0,0],[0.,1,0],[0.,0,1]])
T=np.array([[0,2,1],[0,1,3],[0,3,2],[1,2,3]])


def native_two_families():
    session=PrepSession();session.new_document('Independent native identities',{'mass':'Mg','length':'mm','time':'s'})
    nodes='/NODE\n'+''.join(f'{i:10d}{x:20g}{y:20g}{z:20g}\n' for i,(x,y,z) in enumerate(X,1))
    row=lambda values:''.join(f'{v:10d}' for v in values)+'\n'
    append_generated_cards(session,[nodes,'/SH3N/1\n'+row((1,1,2,3)),'/SHELL/1\n'+row((1,1,2,3,4))])
    return session


def test_numeric_selection_cannot_balance_missing_id_with_ambiguous_other_id():
    session=native_two_families();before=session.document.tokens();view=session.mesh_view()
    assert [(c['id'],c['formulation']) for c in view['cells']]==[(1,'SH3N'),(1,'SHELL')]
    with pytest.raises(ValueError,match='identity|resource|family|ambiguous|missing'):
        select_surface_cells(view,selection={'kind':'element','ids':[1,2]})
    assert session.document.tokens()==before


def test_exact_family_selection_keeps_one_native_row():
    session=native_two_families();view=session.mesh_view();cell=view['cells'][0]
    rows=select_surface_cells(view,selection={'kind':'element','refs':[{'resource_id':cell['resource_id'],'local_id':1,'formulation':'SH3N'}]})
    assert len(rows)==1 and rows[0]['formulation']=='SH3N'
    with pytest.raises(ValueError,match='ambiguous'):
        select_surface_cells(view,selection={'kind':'element','refs':[{'resource_id':cell['resource_id'],'local_id':1}]})


@pytest.mark.parametrize('same_coordinates',[False,True])
def test_capture_rejects_duplicate_native_node_rows_independent_of_coordinates(same_coordinates):
    session=native_two_families();position=X[0] if same_coordinates else [99.,0,0]
    append_generated_cards(session,['/NODE\n'+f'{1:10d}'+''.join(f'{v:20g}' for v in position)+'\n'])
    before=session.document.tokens()
    with pytest.raises(ValueError,match='exactly one native definition'):capture_surface(session)
    assert session.document.tokens()==before


def test_same_id_duplicate_body_diagnostic_does_not_bypass_standard_admission():
    from caelab_prep.reconstruction.netgen_fill import _surface_regions
    report=collect_surface_diagnostics(X,[SurfaceBody('A',T),SurfaceBody('B',T)])
    # The original-style boundary crossing diagnostic does not claim a volume
    # overlap proof; the actual Standard admission must still reject this case.
    assert report.ready
    with pytest.raises(ValueError,match='overlap|orient|interface'):_surface_regions(X,T,np.full(len(T),3,np.uint64))


def test_dense_duplicate_inner_loop_checks_cancellation_before_finishing():
    points=np.zeros((78,3));triangles=np.arange(78).reshape(-1,3);calls=0
    def cancel():
        nonlocal calls
        calls+=1
        return calls>=200
    with pytest.raises(DiagnosticCancelled):collect_surface_diagnostics(points,[SurfaceBody('dense',triangles)],cancel=cancel)
    assert calls==200


def test_dense_location_resource_refusal_cannot_publish_ready_report(monkeypatch):
    import caelab_prep.reconstruction.tetra_diagnostics as module
    calls=[]
    def budget(amount,*,label):
        calls.append((amount,label))
        if 'Additional surface diagnostic records' in label:raise MemoryError('Own incremental memory admission refusal')
    monkeypatch.setattr(module,'require_memory',budget)
    with pytest.raises(MemoryError,match='incremental memory'):
        collect_surface_diagnostics(np.zeros((78,3)),[SurfaceBody('dense',np.arange(78).reshape(-1,3))])
    assert len(calls)>=2
