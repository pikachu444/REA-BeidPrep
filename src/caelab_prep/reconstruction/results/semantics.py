"""Radioss history variable identities, reconstructed from numerical contracts.

The node/rbody/section ordinals and display dimensions were independently
evaluated against the original helper. Raw binary impulse channels gain one
time power here; their derivative has the helper's display dimensions.
No executable vendor implementation is embedded in this module.
"""
from __future__ import annotations


_NODE = ("DX DY DZ VX VY VZ AX AY AZ VRX VRY VRZ ARX ARY ARZ X Y Z TEMP".split()
         + [f"D{axis}_{mode:03d}" for mode in range(1,201) for axis in "XYZ"]
         + "REACX REACY REACZ REACXX REACYY REACZZ DRX DRY DRZ PEXT APINCHX APINCHY APINCHZ VPINCHX VPINCHY VPINCHZ DPINCHX DPINCHY DPINCHZ".split())
_RBODY = "FX FY FZ MX MY MZ RX RY RZ FXI FYI FZI MXI MYI MZI".split()
_SECTION = "FNX FNY FNZ FTX FTY FTZ M1 M2 M3 WORK DFX DFY DFZ DF2 WORKR DMX DMY DMZ DM2 KIN KINR DMVX DMVY DMVZ DKIN DMVRX DMVRY DMVRZ DKINR TFEXT MX MY MZ F1 F2 F3 CX CY CZ".split()
_BRICK = {2:"SX",3:"SY",4:"SZ",5:"SXY",6:"SYZ",7:"SXZ"}


def variable_contract(kind,code):
    """Return name, raw dimensions and raw measure; retain unknown codes."""
    if kind=="sectio":kind="section"
    table={"node":_NODE,"rbody":_RBODY,"section":_SECTION}.get(kind,())
    name=table[code-1] if 1<=code<=len(table) else _BRICK.get(code,f"var{code}") if kind=="brick" else f"var{code}"
    dims,measure={},"raw"
    if kind=="node":
        if name.startswith(("DX","DY","DZ","DPINCH")) or name in {"X","Y","Z"}:dims={"L":1}
        elif name in {"VX","VY","VZ"} or name.startswith("VPINCH"):dims={"L":1,"T":-1}
        elif name in {"AX","AY","AZ"} or name.startswith("APINCH"):dims={"L":1,"T":-2}
        elif name.startswith("VR"):dims={"A":1,"T":-1}
        elif name.startswith("AR"):dims={"A":1,"T":-2}
        elif name.startswith("DR"):dims={"A":1}
        elif name.startswith("REAC"):
            dims={"F":1,"T":1}
            if name in {"REACXX","REACYY","REACZZ"}:dims["L"]=1
            measure="angular_impulse" if "L" in dims else "impulse"
    elif kind=="rbody":
        if name in _RBODY and name.startswith(("F","M")):
            dims={"F":1,"T":1}
            if name.startswith("M"):dims["L"]=1
            measure="angular_impulse" if "L" in dims else "impulse"
        elif name in {"RX","RY","RZ"}:dims={"A":1}
    elif kind=="section":
        if name in {"FNX","FNY","FNZ","FTX","FTY","FTZ","F1","F2","F3"}:dims,measure={"F":1,"T":1},"impulse"
        elif name in {"M1","M2","M3","MX","MY","MZ"}:dims,measure={"F":1,"L":1,"T":1},"angular_impulse"
        elif name in {"WORK","WORKR","KIN","KINR"}:dims={"E":1}
        elif name in {"CX","CY","CZ"}:dims={"L":1}
    elif kind=="brick" and code in _BRICK:dims={"F":1,"L":-2}
    return name,dims,measure


def quantity_for(dimensions,measure="raw"):
    if measure in {"impulse","angular_impulse"}:return measure
    quantities=[({"L":1},"length"),({"L":1,"T":-1},"velocity"),({"L":1,"T":-2},"acceleration"),
                ({"A":1},"angle"),({"A":1,"T":-1},"angular_velocity"),({"A":1,"T":-2},"angular_acceleration"),
                ({"F":1,"L":-2},"stress"),({"F":1},"force"),({"F":1,"L":1},"moment"),
                ({"M":1},"mass"),({"E":1},"energy"),({"T":1},"time"),({"F":1,"T":1},"momentum")]
    return next((q for d,q in quantities if d==dimensions),"unknown")


def named_contract(kind,name):
    """Physical dimensions for explicit binary global/part names only."""
    dims={}
    if kind=="global":
        if name.endswith("_energy") or name in {"external_work","plastic_work"}:dims={"E":1}
        elif name.endswith("_momentum"):dims={"F":1,"T":1}
        elif name in {"mass","added_mass","inlet_mass","outlet_mass"}:dims={"M":1}
        elif name=="time_step":dims={"T":1}
    elif kind in {"part","subset"}:
        if name in {"IE","KE","HE"}:dims={"E":1}
        elif name=="MASS":dims={"M":1}
        elif name in {"XMOM","YMOM","ZMOM"}:dims={"F":1,"T":1}
        elif name in {"XCG","YCG","ZCG"}:dims={"L":1}
        elif name in {"VX","VY","VZ"}:dims={"L":1,"T":-1}
    return dims


def channel_semantics(kind,code,units):
    name,dims,measure=variable_contract(kind,code)
    quantity=quantity_for(dims,measure)
    return name,quantity,dims,measure,units.get(quantity,"unknown")
