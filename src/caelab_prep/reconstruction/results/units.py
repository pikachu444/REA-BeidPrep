"""Small, explicit engineering-unit algebra; no magnitude-based inference."""
from __future__ import annotations
import ast
import math
import re
from .contracts import ResultError


_BASE={"kg":(1,{"M":1}),"g":(.001,{"M":1}),"mg":(1e-6,{"M":1}),"t":(1000,{"M":1}),"Mg":(1000,{"M":1}),
       "m":(1,{"L":1}),"mm":(.001,{"L":1}),"cm":(.01,{"L":1}),"um":(1e-6,{"L":1}),"inch":(.0254,{"L":1}),
       "s":(1,{"T":1}),"ms":(.001,{"T":1}),"us":(1e-6,{"T":1}),"min":(60,{"T":1}),
       "rad":(1,{"A":1}),"deg":(math.pi/180,{"A":1}),
       "N":(1,{"M":1,"L":1,"T":-2}),"Pa":(1,{"M":1,"L":-1,"T":-2}),"J":(1,{"M":1,"L":2,"T":-2})}
for _name in ("N","Pa","J"):
    for _prefix,_factor in (("k",1000),("M",1e6),("G",1e9)):
        _BASE[_prefix+_name]=(_BASE[_name][0]*_factor,dict(_BASE[_name][1]))


def parse_unit(text):
    """Return SI multiplier and base dimensions for supported unit expressions."""
    def combine(a,b,sign):
        factor=a[0]*(b[0]**sign);dims=dict(a[1])
        for key,power in b[1].items():dims[key]=dims.get(key,0)+sign*power
        return factor,{k:v for k,v in dims.items() if v}
    def walk(node):
        if isinstance(node,ast.Name) and node.id in _BASE:return _BASE[node.id]
        if isinstance(node,ast.Constant) and type(node.value) is int and node.value==1:return 1.,{}
        if isinstance(node,ast.BinOp) and isinstance(node.op,(ast.Mult,ast.Div)):return combine(walk(node.left),walk(node.right),1 if isinstance(node.op,ast.Mult) else -1)
        if isinstance(node,ast.BinOp) and isinstance(node.op,ast.Pow):
            sign=-1 if isinstance(node.right,ast.UnaryOp) and isinstance(node.right.op,ast.USub) else 1
            power=node.right.operand if sign==-1 else node.right
            if not isinstance(power,ast.Constant) or type(power.value) is not int or abs(power.value)>12:raise ValueError("invalid unit power")
            factor,dims=walk(node.left);exponent=sign*power.value
            return factor**exponent,{k:v*exponent for k,v in dims.items() if v*exponent}
        raise ValueError("unsupported unit expression")
    try:
        normalized=re.sub(r"\bin\b","inch",str(text).replace("^","**").replace("µ","u"))
        factor,dims=walk(ast.parse(normalized,mode="eval").body)
        if not math.isfinite(factor) or factor<=0:raise ValueError("invalid factor")
        return factor,dict(dims)
    except (SyntaxError,ValueError,OverflowError,TypeError,ZeroDivisionError) as exc:raise ResultError("UNITS",f"unsupported unit: {text}") from exc


def conversion_factor(source,target):
    a,ad=parse_unit(source);b,bd=parse_unit(target)
    if ad!=bd:raise ResultError("UNITS",f"incompatible units: {source} and {target}")
    return a/b


def coherent_units(declarations):
    """Complete quantities only when all three base units are explicitly known."""
    result=dict(declarations)
    m,L,t=(result.get(key,"unknown") for key in ("mass","length","time"))
    if "unknown" in (m,L,t):return result
    for name,expected in ((m,{"M":1}),(L,{"L":1}),(t,{"T":1})):
        if parse_unit(name)[1]!=expected:raise ResultError("UNITS","invalid mass/length/time declaration")
    expressions={"force":f"{m}*{L}/{t}^2","moment":f"{m}*{L}^2/{t}^2","energy":f"{m}*{L}^2/{t}^2",
                 "stress":f"{m}/({L}*{t}^2)","impulse":f"{m}*{L}/{t}","angular_impulse":f"{m}*{L}^2/{t}",
                 "momentum":f"{m}*{L}/{t}","velocity":f"{L}/{t}","acceleration":f"{L}/{t}^2",
                 "angle":"rad","angular_velocity":f"rad/{t}","angular_acceleration":f"rad/{t}^2"}
    labels={"force":("N","kN","MN"),"stress":("Pa","kPa","MPa","GPa"),"energy":("J","kJ","MJ"),
            "moment":("N*m","kN*m"),"impulse":("N*s","kN*s"),"angular_impulse":("N*m*s","kN*m*s"),"momentum":("N*s","kN*s")}
    for quantity,expression in expressions.items():
        for label in labels.get(quantity,()):
            if math.isclose(conversion_factor(expression,label),1,rel_tol=1e-12):expression=label;break
        if result.get(quantity,"unknown")=="unknown":result[quantity]=expression
    return result
