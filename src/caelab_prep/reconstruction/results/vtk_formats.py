"""VTK legacy and monolithic VTKHDF result datasets with exact array identity."""
from pathlib import Path
import numpy as np
from .contracts import Provenance,ResultError,ResultField,ResultFrame
from .global_data import global_tables
from .units import coherent_units


def _hdf_dependencies(path):
    import h5py
    with h5py.File(path,"r") as handle:
        seen=set()
        def visit(group):
            if group.id in seen:return
            seen.add(group.id)
            for name in group:
                link=group.get(name,getlink=True)
                if isinstance(link,h5py.ExternalLink):raise ResultError("HDF_DEPENDENCY","external HDF links need explicit dependency authorization")
                item=group[name]
                if isinstance(item,h5py.Group):visit(item)
                elif getattr(item,"is_virtual",False) or item.external:raise ResultError("HDF_DEPENDENCY","external/virtual HDF storage needs explicit dependency authorization")
        visit(handle)


def _reader(path,step=0):
    import vtk
    suffix=Path(path).suffix.lower()
    if suffix==".vtk":
        reader=vtk.vtkDataSetReader()
        for name in ("ReadAllScalarsOn","ReadAllVectorsOn","ReadAllTensorsOn","ReadAllFieldsOn","ReadAllNormalsOn","ReadAllColorScalarsOn","ReadAllTCoordsOn"):getattr(reader,name)()
    elif suffix in {".vtkhdf",".hdf"}:
        _hdf_dependencies(path);reader=vtk.vtkHDFReader();reader.SetStep(step)
    else:raise ResultError("FORMAT","unsupported VTK dataset suffix")
    errors=[];reader.AddObserver("ErrorEvent",lambda *_:errors.append(True));reader.SetFileName(str(path));reader.UpdateInformation();reader.Update()
    if errors:raise ResultError("VTK_READ","VTK rejected the selected dataset")
    return reader


def _frame(reader,provenance,units,declarations):
    import vtk
    from vtk.util.numpy_support import vtk_to_numpy
    dataset=reader.GetOutputDataObject(0)
    if not isinstance(dataset,vtk.vtkDataSet):raise ResultError("DATASET","a single VTK dataset is required")
    if not dataset.GetNumberOfPoints():raise ResultError("EMPTY","VTK contains no point geometry")
    global_data=dataset.GetFieldData()
    if not isinstance(dataset,vtk.vtkUnstructuredGrid):
        append=vtk.vtkAppendFilter();append.MergePointsOff();append.AddInputData(dataset);append.Update();dataset=append.GetOutput()
    points=vtk_to_numpy(dataset.GetPoints().GetData());cells=tuple(tuple(dataset.GetCell(i).GetPointId(j) for j in range(dataset.GetCell(i).GetNumberOfPoints())) for i in range(dataset.GetNumberOfCells()))
    types=np.array([dataset.GetCellType(i) for i in range(len(cells))],dtype=np.uint8);arrays={};fields={};non_numeric=[]
    for association,data in (("node",dataset.GetPointData()),("element",dataset.GetCellData())):
        result={};native_arrays={}
        for index in range(data.GetNumberOfArrays()):
            name=data.GetArrayName(index) or f"unnamed {association} array {index+1}";array=data.GetArray(index)
            if array is None:non_numeric.append((association,name));continue
            if name in result:raise ResultError("FIELDS","duplicate VTK array names are ambiguous")
            result[name]=vtk_to_numpy(array)
            native_arrays[name]=array
        arrays[association]=result
        for name,values in result.items():
            if name in {"NativeNodeId","NODE_ID","node_id","GlobalNodeId","NativeElementId","ELEMENT_ID","GlobalElementId","PART_ID"} or name.startswith("Coverage_"):continue
            declaration=declarations.get(name,{})
            if values.ndim==1:values=values[:,None]
            array=native_arrays[name];components=tuple(array.GetComponentName(i) or f"component{i}" for i in range(values.shape[1]))
            if not any(array.GetComponentName(i) for i in range(values.shape[1])):components=()
            mask=result.get("Coverage_"+name)
            if mask is not None:
                mask=np.asarray(mask).reshape(-1)
                if not np.isin(mask,[0,1]).all():raise ResultError("COVERAGE","coverage flags must be zero or one")
                mask=mask.astype(bool)
            key=name if name not in fields else "element:"+name;quantity=declaration.get("quantity","unknown")
            fields[key]=ResultField(name,association,values,declaration.get("unit",units.get(quantity,"unknown")),quantity,declaration.get("basis","unknown"),tuple(declaration.get("components",components)),mask)
    def ids(association,names):
        for name in names:
            if name in arrays[association]:return np.asarray(arrays[association][name]).reshape(-1),name
        return None,"unavailable"
    node_ids,node_source=ids("node",("NativeNodeId","NODE_ID","node_id","GlobalNodeId"));element_ids,element_source=ids("element",("NativeElementId","ELEMENT_ID","GlobalElementId"));parts,_=ids("element",("PART_ID",))
    global_arrays={};global_names={}
    for index in range(global_data.GetNumberOfArrays()):
        name=global_data.GetArrayName(index) or f"unnamed global array {index+1}";array=global_data.GetArray(index)
        if array is None:
            non_numeric.append(("global",name));text=global_data.GetAbstractArray(index)
            global_arrays[name]=np.array([text.GetVariantValue(i).ToString() for i in range(text.GetNumberOfValues())]);continue
        values=vtk_to_numpy(array)
        if values.ndim==1:values=values[:,None]
        if name in global_arrays:raise ResultError("FIELDS","duplicate global VTK array names are ambiguous")
        global_arrays[name]=values;global_names[name]=tuple(array.GetComponentName(i) for i in range(values.shape[1]))
    tables,global_text=global_tables(global_arrays,component_names=global_names,units=units,declarations=declarations)
    time=None
    for name in ("TimeValue","TIME"):
        array=global_data.GetArray(name)
        if array is not None:
            value=vtk_to_numpy(array).reshape(-1)
            if value.size!=1 or not np.isfinite(value[0]):raise ResultError("TIME","VTK time must be a finite scalar")
            time=float(value[0]);break
    if time is None and dataset.GetInformation().Has(vtk.vtkDataObject.DATA_TIME_STEP()):time=float(dataset.GetInformation().Get(vtk.vtkDataObject.DATA_TIME_STEP()))
    return ResultFrame(points,cells,types,fields,provenance,time,node_ids,element_ids,parts,node_source,element_source,units.get("length","unknown"),units.get("time","unknown"),"unknown",{"non_numeric_arrays":tuple(non_numeric),"global_text_arrays":global_text},tables)


class VTKSource:
    def __init__(self,path,*,units=None,declarations=None):
        import vtk
        self.path=str(Path(path).resolve());self.units=coherent_units(units or {});self.declarations=declarations or {}
        self.provenance=Provenance.of(path,"VTK/dataset",vtk.vtkVersion.GetVTKVersion());reader=_reader(self.path)
        self.count=max(1,reader.GetNumberOfSteps()) if hasattr(reader,"GetNumberOfSteps") else 1
        self.descriptors=[{"step_index":index} for index in range(self.count)]
        self._first=_frame(reader,self.provenance,self.units,self.declarations)

    def __len__(self):return self.count

    def frame(self,index):
        if not 0<=index<len(self):raise ResultError("FRAME","VTK step index is outside the dataset")
        frame=self._first if index==0 else _frame(_reader(self.path,index),self.provenance,self.units,self.declarations)
        if Provenance.of(self.path,self.provenance.reader,self.provenance.reader_version).sha256!=self.provenance.sha256:raise ResultError("SOURCE_CHANGED","VTK changed after source opening")
        return frame


def read_vtk_dataset(path,*,units=None,declarations=None,frame_index=0):
    if Path(path).suffix.lower() in {'.vtkhdf','.hdf'}:
        from .animation_cache import is_animation_cache,AnimationCacheSource
        if is_animation_cache(path):return AnimationCacheSource(path).frame(frame_index)
    return VTKSource(path,units=units,declarations=declarations).frame(frame_index)
