"""Finite XY values are kept in their supplied order and units."""
from __future__ import annotations
import bisect
import math

class CurveError(ValueError):pass


def number(value,location="value"):
    if isinstance(value,bool) or value is None:raise CurveError(f"{location}: expected a finite number")
    try:result=float(value.replace("D","E").replace("d","e") if isinstance(value,str) else value)
    except (ValueError,TypeError,OverflowError):raise CurveError(f"{location}: expected a finite number") from None
    if not math.isfinite(result):raise CurveError(f"{location}: expected a finite number")
    return result


def validate_points(points,*,minimum=1,increasing=True):
    result=[]
    for row,pair in enumerate(points,1):
        if len(pair)!=2:raise CurveError(f"Row {row}: exactly two columns are required")
        result.append(tuple(number(v,f"Row {row}, {'XY'[column]}") for column,v in enumerate(pair)))
    if len(result)<minimum:raise CurveError(f"At least {minimum} point(s) are required")
    if increasing and any(a[0]>=b[0] for a,b in zip(result,result[1:])):raise CurveError("X must increase strictly; point order was not changed")
    return tuple(result)


def parse_xy_text(text):
    rows=[]
    for line in text.strip().splitlines():
        rows.append(line.split("\t") if "\t" in line else line.split(",") if "," in line else line.split())
    return validate_points(rows)


def interpolate(points,x):
    """Piecewise linear evaluation within the supplied curve; no extrapolation."""
    points=validate_points(points);x=number(x)
    if not points[0][0]<=x<=points[-1][0]:raise CurveError("Interpolation is restricted to the curve's X interval")
    if len(points)==1:return points[0][1]
    index=max(0,min(len(points)-2,bisect.bisect_right([p[0] for p in points],x)-1))
    a,b=points[index:index+2];fraction=(x-a[0])/(b[0]-a[0])
    return (1-fraction)*a[1]+fraction*b[1]
