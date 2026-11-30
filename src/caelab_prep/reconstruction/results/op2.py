"""Nastran OP2 load cases with embedded or explicitly paired FEM/BDF geometry.

Uses the public pyNastran reader, retaining integration/corner rows as separate
fields. No averaging, unit conversion or local-coordinate relabeling is implicit.
"""
from __future__ import annotations
from pathlib import Path
import re
import numpy as np
from .contracts import Provenance,ResultError,ResultField,ResultFrame,ResultTable
from .units import coherent_units

_TOPOLOGY={"CTRIA3":(3,5),"CTRIA6":(6,22),"CQUAD4":(4,9),"CQUAD8":(8,23),"CQUAD9":(9,28),
    "CTRIAR":(3,5),"CQUADR":(4,9),"CONM1":(1,1),"CONM2":(1,1),
    "CSHEAR":(4,9),"CONROD":(2,3),"CROD":(2,3),"CTUBE":(2,3),"CBAR":(2,3),"CBEAM":(2,3),"CBUSH":(2,3),"CVISC":(2,3),
    "CELAS1":(2,3),"CELAS2":(2,3),"CDAMP1":(2,3),"CDAMP2":(2,3),"CMASS1":(2,3),"CMASS2":(2,3),
    "CTETRA":{4:10,10:24},"CHEXA":{8:12,20:25},"CPENTA":{6:13,15:26},"CPYRAM":{5:14,13:27}}
_NODAL={"displacements":("Displacement","displacement"),"velocities":("Velocity","velocity"),
    "accelerations":("Acceleration","acceleration"),"spc_forces":("SPC reaction","force"),
    "mpc_forces":("MPC reaction","force"),"load_vectors":("Applied force","force"),"eigenvectors":("Eigenvector","modal_displacement")}
_SCALAR_ELEMENTS={"CELAS3","CELAS4","CDAMP3","CDAMP4","CMASS3","CMASS4"}
_SPRING_DAMPER={"CELAS1","CELAS2","CDAMP1","CDAMP2","CMASS1","CMASS2"}
_STATISTICS={'psd':'power_spectral_density','rms':'rms','crm':'rms','no':'zero_crossing_rate','ato':'autocorrelation'}


def _statistic(name):
    prefix,separator,base=name.partition('.')
    return (prefix,base) if separator and prefix in _STATISTICS else ('',name)


def _statistical_unit(unit,statistic,units):
    time=units.get('time','unknown')
    if statistic=='no':return f'1/({time})' if time!='unknown' else 'unknown'
    if unit=='unknown':return unit
    if statistic=='psd':return f'({unit})^2/(1/({time}))' if time!='unknown' else 'unknown'
    if statistic=='ato':return f'({unit})^2'
    return unit


def _native_rows(case,step):
    for attr,columns in (("node_gridtype",("node_id","grid_type")),("element_node",("element_id","node_id")),
                         ("element_layer",("element_id","layer_id")),("node_element",("node_id","element_id"))):
        ids=getattr(case,attr,None)
        if isinstance(ids,np.ndarray):return (ids[step] if ids.ndim==3 else ids),columns,attr
    ids=getattr(case,"element",None)
    if isinstance(ids,np.ndarray):return (ids[step] if ids.ndim==2 else ids)[:,None],("element_id",),"element"
    return None,(),None


def _column_unit(name,header,units):
    statistic,base=_statistic(name)
    if statistic:
        base=('stress.'+base) if base.endswith('_stress') else ('strain.'+base) if base.endswith('_strain') else base
        return _statistical_unit(_column_unit(base,header,units),statistic,units)
    if header.startswith('native_column_'):return 'unknown'
    if name in _NODAL and header in {"t1","t2","t3","r1","r2","r3"}:
        quantity=_NODAL[name][1]
        if header.startswith("t"):return units.get("length" if quantity=="displacement" else quantity,"unknown")
        if quantity=="displacement":return "rad"
        if quantity=="force":return units.get("moment","unknown")
        if quantity in {"velocity","acceleration"}:
            time_unit=units.get("time","unknown")
            return f"rad/{time_unit}"+("^2" if quantity=="acceleration" else "") if time_unit!="unknown" else "unknown"
        return "unknown"
    if header=="fiber_distance":return units.get("length","unknown")
    if header=="angle":return "deg"
    if header=="percent":return "%"
    if header.startswith("MS_"):return "1"
    if name.startswith("strain_energy."):
        return units.get("energy" if header in {"strain_energy","strain_energy_real","strain_energy_imaginary"} else "stress" if header=="strain_energy_density" else "unknown","unknown")
    if name.startswith("stress."):return units.get("stress","unknown")
    if name.startswith("strain."):return "1"
    return "unknown"


def _step_key(case,index):
    value=float(case._times[index]);value=None if int(case.analysis_code)==1 or not np.isfinite(value) else value
    return (int(case.isubcase),int(case.analysis_code),index,value)


def _geometry_sources(path,log,guard=None):
    """Resolve all native INCLUDE targets before the BDF reader can open them."""
    from pyNastran.bdf.bdf_interface.include_file import get_include_filename
    found={}
    def visit(path,stack=()):
        path=Path(path).resolve()
        if guard is not None:guard(path)
        if path in stack:raise ResultError("INCLUDE","cyclic FEM/BDF INCLUDE")
        if path in found:return
        found[path]=Provenance.of(path,"pyNastran/BDF input","1")
        lines=path.read_text(encoding="latin1").splitlines();index=0
        while index<len(lines):
            line=lines[index];index+=1;match=re.match(r"^[ \t]*INCLUDE\b(.*)",line,re.I)
            if not match:continue
            fragment=match.group(1).strip();records=[line]
            quote=fragment[0] if fragment and fragment[0] in {"'",'"'} else None
            if quote:
                while sum(record.count(quote) for record in records)<2:
                    if index==len(lines):raise ResultError("INCLUDE","unterminated FEM/BDF INCLUDE")
                    records.append(lines[index]);index+=1
            target=get_include_filename(log,records,[str(path.parent)],{},source_filename=str(path),write_env_on_error=False)
            visit(target,(*stack,path))
    visit(path);return tuple(found.values())


class OP2Source:
    def __init__(self,path,*,geometry_path=None,units=None,file_guard=None):
        try:
            import pyNastran
            from pyNastran.op2.op2_geom import read_op2_geom
            from pyNastran.bdf.bdf import read_bdf
            from cpylog import SimpleLogger
        except ImportError as exc:raise ResultError("DEPENDENCY","pyNastran is required for OP2 results") from exc
        self.path=str(Path(path).resolve());self.units=coherent_units(units or {})
        self.provenance=Provenance.of(path,"pyNastran/OP2",pyNastran.__version__)
        log=SimpleLogger(level="error")
        self.model=read_op2_geom(self.path,debug=False,log=log,xref=False)
        self.dependencies=[]
        if geometry_path is not None:
            self.dependencies=list(_geometry_sources(geometry_path,log,file_guard))
            geometry=read_bdf(str(geometry_path),xref=False,debug=False,log=log)
            # Result geometry requires coordinate/property/material references;
            # unrelated load-case RANDPS references must not prevent display.
            geometry.cross_reference(xref_loads=False,xref_constraints=False,xref_aero=False,xref_sets=False,xref_optimization=False)
        else:
            geometry=self.model
            geometry.cross_reference(xref_loads=False,xref_constraints=False,xref_aero=False,xref_sets=False,xref_optimization=False)
        elements={**geometry.elements,**geometry.masses}
        self.scalar_ids=set(geometry.spoints)
        if not (geometry.nodes or self.scalar_ids) or not elements:raise ResultError("GEOMETRY","OP2 contains no mesh; select the matching FEM/BDF geometry file")
        self.node_ids=np.array(sorted(geometry.nodes),dtype=np.int64)
        self._nodes={int(n):i for i,n in enumerate(self.node_ids)}
        self.points=np.array([geometry.nodes[int(n)].get_position() for n in self.node_ids],dtype=float).reshape(-1,3)
        self.cd=np.array([geometry.nodes[int(n)].Cd() for n in self.node_ids],dtype=np.int64)
        from .coordinate_frames import snapshot_output_coordinates
        self.output_coordinates=snapshot_output_coordinates(geometry,self.node_ids)
        from .spectral import snapshot_random_input
        self.random_input=snapshot_random_input(geometry)
        from .rigids import snapshot_nastran_rigids
        self.rigid_constraints,self.rigid_diagnostics=snapshot_nastran_rigids(geometry)
        cells=[];types=[];parts=[];spatial_ids=[];self.nonspatial_elements={};self._all_elements=set(elements);self.display_topology_notes={}
        for eid,element in sorted(elements.items()):
            nodes=[n for n in element.node_ids if n is not None]
            if element.type in _SCALAR_ELEMENTS or (element.type in _SPRING_DAMPER and any(n in self.scalar_ids for n in nodes)):
                self.nonspatial_elements[eid]={"type":element.type,"node_ids":tuple(nodes)};continue
            topology=_TOPOLOGY.get(element.type)
            if topology is None:raise ResultError("CELL_TYPE",f"unsupported Nastran element {element.type}; no elements were discarded")
            if isinstance(topology,dict):kind=topology.get(len(nodes))
            else:
                count,kind=topology
                if count!=len(nodes):kind=None
            # A grounded scalar spring has one physical endpoint; do not invent
            # a second GRID at the origin to draw it.
            if element.type in _SPRING_DAMPER and len(nodes)==1:kind=1
            if kind is None and element.type in {"CQUAD8","CTRIA6"}:
                raw=element.node_ids;corners=4 if element.type=="CQUAD8" else 3
                if all(n in self._nodes for n in raw[:corners]):
                    order=(0,4,1,5,2,6,3,7) if corners==4 else (0,3,1,4,2,5)
                    nodes=[raw[j] for j in order if raw[j] is not None];kind=7
                    self.display_topology_notes[eid]={"native_type":element.type,"native_node_ids":tuple(raw),
                        "display":"polygon through supplied GRID points; optional missing midside points are not invented"}
            if kind is None or any(n not in self._nodes for n in nodes):raise ResultError("CONNECTIVITY",f"incomplete connectivity for element {eid}")
            cells.append(tuple(self._nodes[n] for n in nodes));types.append(kind);parts.append(int(getattr(element,"pid",None) or 0));spatial_ids.append(eid)
        self.element_ids=np.array(spatial_ids,dtype=np.int64);self._elements={int(n):i for i,n in enumerate(self.element_ids)}
        self.cells=tuple(cells);self.cell_types=np.array(types,dtype=np.uint8);self.part_ids=np.array(parts,dtype=np.int64)
        self.element_material_ids={}
        for eid,pid in zip(spatial_ids,parts):
            element=elements[eid];prop=geometry.properties.get(pid)
            ids=getattr(prop,'material_ids',None) if prop is not None else None
            if ids is None:ids=[getattr(prop,'mid',None)] if prop is not None else [getattr(element,'mid',None)]
            self.element_material_ids[eid]=tuple(sorted(set(int(mid) for mid in ids if isinstance(mid,(int,np.integer)) and mid>0)))
        self.tables=[];self.unmapped=[];keys={};statistics={}
        for name in self.model.get_table_types():
            result=self.model.get_result(name)
            if not isinstance(result,dict):continue
            for table_key,case in result.items():
                data=getattr(case,"data",None)
                if not isinstance(data,np.ndarray) or data.ndim!=3:continue
                identities,columns,identity=_native_rows(case,0)
                if identities is None:
                    self.unmapped.append({"table":name,"key":repr(table_key),"reason":"result row identity is not yet mapped"});continue
                self.tables.append((name,table_key,case,identity))
                for index in range(data.shape[0]):
                    key=_step_key(case,index);keys.setdefault(key,case);statistics.setdefault(key,set()).add(_statistic(name)[0])
        if not keys:raise ResultError("RESULTS","the OP2 contains no supported result rows")
        self.keys=tuple(sorted(keys,key=lambda key:(key[0],key[1],key[2],key[3] or 0.)))
        self.descriptors=[]
        for subcase,analysis,index,value in self.keys:
            case=keys[(subcase,analysis,index,value)]
            stats=statistics[(subcase,analysis,index,value)];summary=bool(stats) and stats<= {'rms','no'}
            self.descriptors.append({"subcase":subcase,"analysis_code":analysis,"step_index":index,"step_value":value,
                "title":str(getattr(case,"title","")),"subtitle":str(getattr(case,"subtitle","")),
                "time":value if analysis==6 else None,"step_kind":'random summary' if summary else 'lag' if stats=={'ato'} else {1:"static",2:"mode",5:"frequency",6:"time",9:"complex mode"}.get(analysis,"analysis step"),
                "statistics":tuple(sorted(stats-{''})),"native_step_value":value})
            if summary:self.descriptors[-1]['step_value']=None
        for provenance in (self.provenance,*self.dependencies):
            if Provenance.of(provenance.path,provenance.reader,provenance.reader_version).sha256!=provenance.sha256:raise ResultError("SOURCE_CHANGED","an OP2 or paired geometry changed during loading")

    def __len__(self):return len(self.keys)

    def frame(self,index):
        if not 0<=index<len(self):raise ResultError("FRAME","OP2 frame index is outside its load cases")
        key=self.keys[index];fields={};locations={};native_tables={};output_coordinates={};complex_groups={}
        repeated={name for name,_,_,_ in self.tables if sum(other==name for other,_,_,_ in self.tables)>1}
        def put(name,association,values,quantity="unknown",basis="unknown",components=(),unit=None,value_form='real'):
            if name in fields:raise ResultError("FIELDS","OP2 field names are ambiguous")
            unit=unit or ("1" if quantity=="strain" else "rad" if quantity=="rotation" else self.units.get("length" if quantity=="displacement" else quantity,"unknown"))
            added=[]
            if np.iscomplexobj(values):
                for suffix,array in (("real",values.real),("imaginary",values.imag),("magnitude",abs(values)),("phase_deg",np.angle(values,deg=True))):
                    form={"magnitude":"component_magnitude","phase_deg":"component_phase"}.get(suffix,suffix)
                    fields[name+" · "+suffix]=ResultField(name+" · "+suffix,association,array,"deg" if suffix=="phase_deg" else unit,quantity,basis,components,value_form=form)
                    added.append(name+" · "+suffix)
                complex_groups[name]={form:label for form,label in zip(('real','imaginary','component_magnitude','component_phase'),added)}
            else:fields[name]=ResultField(name,association,values,unit,quantity,basis,components,value_form=value_form);added.append(name)
            return tuple(added)
        for name,table_key,case,identity in self.tables:
            statistic,base_name=_statistic(name);statistical_form=_STATISTICS.get(statistic,'real')
            step=key[2]
            if step>=case.data.shape[0] or _step_key(case,step)!=key:continue
            data=case.data[step];native_headers=tuple(case.get_headers());headers=native_headers;prefix=name if name not in repeated else f"{name} [{table_key!s}]"
            if type(case).__name__=='ComplexStrainEnergyArray' and data.shape[1]==4:
                # pyNastran's add_sort1/write_f06 preserve these four native
                # columns, while its get_headers currently advertises three.
                headers=('strain_energy_real','strain_energy_imaginary','percent','strain_energy_density')
            elif len(headers)!=data.shape[1]:
                headers=tuple(f'native_column_{i+1}' for i in range(data.shape[1]))
            identities,id_columns,_=_native_rows(case,step)
            if identities.ndim!=2 or len(identities)!=len(data):raise ResultError("IDS","OP2 native result row identities are inconsistent")
            units=tuple(_column_unit(name,h,self.units) for h in headers)
            physical_name=('stress.'+base_name) if base_name.endswith('_stress') and statistic else ('strain.'+base_name) if base_name.endswith('_strain') and statistic else base_name
            meta={"native_table":name,"native_case_key":str(table_key),"identity_kind":identity,"statistic":statistic,
                "response_units":tuple(_column_unit(physical_name,h,self.units) for h in headers),
                "frequency_unit":f'1/({self.units["time"]})' if self.units.get('time','unknown')!='unknown' else 'unknown'}
            if headers!=native_headers:meta.update(advertised_headers=native_headers,column_contract='complex strain energy native real/imaginary/percent/density' if type(case).__name__=='ComplexStrainEnergyArray' else 'native positions preserved; semantic column mapping unavailable')
            if identity=="node_gridtype":
                meta["row_unit_overrides"]={int(i):("unknown",)*len(headers) for i,n in enumerate(identities[:,0]) if int(n) in self.scalar_ids}
                meta["row_kinds"]=tuple("SPOINT" if int(n) in self.scalar_ids else "GRID" for n in identities[:,0])
            labels=getattr(case,"element_names",None)
            if isinstance(labels,np.ndarray):meta["row_labels"]=tuple(map(str,labels[step] if labels.ndim==2 else labels))
            if name.startswith("strain_energy."):
                meta["row_kinds"]=tuple("total" if int(v)==100000000 else "padding" if int(v)==0 else "element" for v in identities[:,0])
            representations=(("",data,statistical_form),) if not np.iscomplexobj(data) else ((" · real",data.real,"real"),(" · imaginary",data.imag,"imaginary"),(" · magnitude",abs(data),"component_magnitude"),(" · phase_deg",np.angle(data,deg=True),"component_phase"))
            for suffix,array,form in representations:
                table_name=prefix+suffix
                table_meta={**meta,"value_form":form}
                if form=="component_phase":table_meta["row_unit_overrides"]={}
                native_tables[table_name]=ResultTable(table_name,identities,id_columns,array,headers,("deg",)*len(headers) if form=="component_phase" else units,table_meta)
            if identity=="node_gridtype":
                ids=identities[:,0];missing=set(map(int,ids))-self._nodes.keys()-self.scalar_ids
                if missing:raise ResultError("IDS",f"OP2 nodal table {name} contains IDs absent from the selected geometry")
                spatial=np.array([int(n) in self._nodes for n in ids]);rows=np.array([self._nodes[int(n)] for n in ids[spatial]],dtype=np.int64)
                values=np.full((len(self.node_ids),data.shape[1]),np.nan,dtype=data.dtype);values[rows]=data[spatial]
                basis="global" if np.all(self.cd[rows]==0) else "nastran-output-coordinate"
                if base_name in _NODAL and data.shape[1]==6:
                    title,quantity=_NODAL[base_name]
                    if statistic:title+=' · '+statistic.upper()
                    put(title,"node",values[:,:3],quantity,basis,("x","y","z"),units[0],statistical_form)
                    rotational_quantity="moment" if quantity=="force" else "rotation" if quantity=="displacement" else "unknown"
                    put(title+" rotation/moment","node",values[:,3:],rotational_quantity,basis,("x","y","z"),units[3],statistical_form)
                else:put(prefix,"node",values,components=headers,value_form=statistical_form)
                continue
            # Grid-point forces have separate contributions per connected element
            # and TOTAL/APPLIED/SPC labels. Retain these rows, never average them.
            if identity=="node_element":continue
            if identities.shape[1]==1:identities=np.c_[identities[:,0],np.zeros(len(data),dtype=np.int64)]
            quantity="stress" if physical_name.startswith("stress.") else "strain" if physical_name.startswith("strain.") else "force" if physical_name.startswith("force.") else "unknown"
            cid=getattr(case,"element_cid",None);cid_map={}
            if isinstance(cid,np.ndarray) and cid.ndim==2 and cid.shape[1]==2:
                for eid,value in cid:
                    if int(eid) in cid_map and cid_map[int(eid)]!=int(value):raise ResultError('COORDINATE','conflicting native element output coordinate IDs')
                    cid_map[int(eid)]=int(value)
            covered_eids=set(map(int,identities[:,0]))
            basis='global' if cid_map and covered_eids<=cid_map.keys() and all(cid_map[eid]==0 for eid in covered_eids) else 'nastran-output-coordinate' if cid_map else 'unknown'
            slots={};seen={}
            for source_row,(element,node,*_) in enumerate(identities):
                if int(element) not in self._elements:
                    if int(element) in self.nonspatial_elements or (name.startswith("strain_energy.") and int(element) in {0,100000000}):continue
                    raise ResultError("IDS",f"OP2 result element {element} is absent from the selected geometry")
                ordinal=seen.get(int(element),0);seen[int(element)]=ordinal+1
                label=f"layer {int(node)}" if identity=="element_layer" else "centroid" if int(node)==0 and ordinal==0 else f"row {ordinal+1}"
                array,native_points=slots.setdefault(label,(np.full((len(self.element_ids),data.shape[1]),np.nan,dtype=data.dtype),np.full(len(self.element_ids),-1,dtype=np.int64)))
                row=self._elements[int(element)];array[row]=data[source_row];native_points[row]=int(node)
            for label,(values,native_points) in slots.items():
                base=prefix+" · "+label;locations[base]=tuple(map(int,native_points))
                # Native rows can mix fiber distance, angles and stress/strain;
                # give each scalar its own unit rather than relabel the row.
                put(base,"element",values,basis=basis,components=headers,value_form=statistical_form)
                for column,header in enumerate(headers):
                    kind="length" if header=="fiber_distance" else quantity if quantity in {"stress","strain"} else "unknown"
                    put(base+" · "+header,"element",values[:,column],kind,basis,components=(header,),unit=_column_unit(name,header,self.units),value_form=statistical_form)
                tensor_names=("oxx","oyy","ozz","txy","tyz","txz") if quantity=="stress" else ("exx","eyy","ezz","exy","eyz","exz")
                if set(tensor_names)<=set(headers):
                    tensor_fields=put(base+" tensor","element",values[:,[headers.index(n) for n in tensor_names]],quantity,basis,("xx","yy","zz","xy","yz","zx"),_column_unit(name,tensor_names[0],self.units),statistical_form)
                    if cid_map:
                        coordinate_ids=np.array([cid_map.get(int(eid),-2147483648) for eid in self.element_ids],np.int64)
                        points=np.full((len(self.element_ids),3),np.nan);point_source=[]
                        for row,(eid,coordinate,node) in enumerate(zip(self.element_ids,coordinate_ids,native_points)):
                            definition=self.output_coordinates['systems'].get(int(coordinate))
                            if definition and definition['kind']=='R':points[row]=0.;point_source.append('rectangular basis is independent of evaluation point')
                            elif identity=='element_node' and int(node)>0 and int(node) in self._nodes:points[row]=self.points[self._nodes[int(node)]];point_source.append('native result GRID position')
                            else:point_source.append('evaluation point is not established by native row identity')
                        from .contracts import frozen_array
                        contract={'element_ids':frozen_array(self.element_ids),'coordinate_ids':frozen_array(coordinate_ids),'evaluation_points':frozen_array(points),'point_source':tuple(point_source),'native_points':tuple(map(int,native_points))}
                        for field_name in tensor_fields:output_coordinates[field_name]=contract
        descriptor=self.descriptors[index]
        return ResultFrame(self.points,self.cells,self.cell_types,fields,self.provenance,descriptor["time"],self.node_ids,self.element_ids,self.part_ids,
            "Nastran GRID","Nastran element",self.units.get("length","unknown"),self.units.get("time","unknown"),"reference",
            {"op2":descriptor,"dependencies":tuple(self.dependencies),"part_id_source":"Nastran property ID",
             "element_material_ids":dict(self.element_material_ids),"material_id_source":"Nastran MID",
             "nastran_output_coordinates":self.output_coordinates,
             "rigid_constraints":self.rigid_constraints,"rigid_diagnostics":self.rigid_diagnostics,
             "field_output_coordinates":output_coordinates,
             "complex_field_groups":complex_groups,
             "displacement_uses_coordinate_units":True,
             "nonspatial_elements":dict(self.nonspatial_elements),"scalar_point_ids":tuple(sorted(self.scalar_ids)),
             "display_topology_notes":dict(self.display_topology_notes),
             "unmapped_tables":tuple(self.unmapped),"field_native_points":locations},native_tables)


def read_op2(path,*,geometry_path=None,frame_index=0,units=None,file_guard=None):return OP2Source(path,geometry_path=geometry_path,units=units,file_guard=file_guard).frame(frame_index)
