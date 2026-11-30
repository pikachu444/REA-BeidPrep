"""Preserve numeric global arrays independently of mesh entity counts."""
import numpy as np
from .contracts import ResultError,ResultTable


def global_tables(arrays,*,component_names=None,units=None,declarations=None):
    names=component_names or {};units=units or {};declarations=declarations or {};tables={};text={}
    for name,raw in arrays.items():
        values=np.asarray(raw)
        if values.dtype.kind not in "biuf":text[name]=tuple(map(str,values.reshape(-1)));continue
        if values.ndim==0:values=values.reshape(1,1)
        elif values.ndim==1:values=values[:,None]
        if values.ndim!=2:raise ResultError("SHAPE","global VTK arrays require rows and components")
        key="FieldData:"+name
        components=tuple(value or f"component{i}" for i,value in enumerate(names.get(name,()))) or tuple(f"component{i}" for i in range(values.shape[1]))
        declaration=declarations.get(key,declarations.get(name,{}));quantity=declaration.get("quantity","unknown")
        unit=declaration.get("unit",units.get(quantity,"unknown"))
        tables[key]=ResultTable(key,np.arange(len(values),dtype=np.int64)[:,None],("row_index",),values,components,(unit,)*values.shape[1],
            {"association":"global","identity_source":"array row index; not a native entity ID","native_array":name})
    return tables,text
