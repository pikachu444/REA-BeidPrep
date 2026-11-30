"""Prepare a typed native /FUNCT card without mutating the document."""
from .data import CurveError,validate_points


def curve_points(card):
    if card.keyword!="/FUNCT":raise CurveError("Select a /FUNCT card")
    pairs={}
    for field in card.fields:
        if field.spec.name in {"X","Y"}:
            row=field.path.rsplit(".",1)[0];pairs.setdefault(row,{})[field.spec.name]=field.value
    return validate_points([(v.get("X"),v.get("Y")) for v in pairs.values()])


def prepare_curve(card,points,*,native_id=None,title=None):
    if card.keyword!="/FUNCT":raise CurveError("Select a /FUNCT card")
    points=validate_points(points)
    row=next((r for r in card.schema.rows if {f.name for f in r.fields}>={"X","Y"}),None)
    if row is None:raise CurveError("The native function format has no XY rows")
    values={f"{row.key}[{index}].{axis}":value for index,pair in enumerate(points) for axis,value in zip(("X","Y"),pair)}
    if native_id is not None:values["header.fct_ID"]=native_id
    if title is not None:values[next(f.path for f in card.fields if f.spec.name=="fct_title")]=title
    if card.repeat_counts.get(row.key)==len(points):return card.edit(values)
    return card.rebuild(values,repeat_counts={**card.repeat_counts,row.key:len(points)})
