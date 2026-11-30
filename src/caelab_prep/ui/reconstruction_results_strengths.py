"""Explicit allowable-strength drafts and native result-derived contours."""
from dataclasses import asdict,replace
import json
import os
from pathlib import Path
import tempfile
import numpy as np
from PySide6.QtWidgets import QWidget,QVBoxLayout,QFormLayout,QHBoxLayout,QComboBox,QLineEdit,QLabel,QPushButton,QCheckBox,QFileDialog,QScrollArea,QTableWidget,QTableWidgetItem,QAbstractItemView
from ..reconstruction.results import ResultError
from ..reconstruction.results.strengths import Allowables,isotropic_safety_factor,orthotropic_fields,orientation_from_mapping,strength_record,geometry_identity,strength_scope,weld_retention,evaluate_strength_profile,merge_strength_fields


class StrengthsPanel(QWidget):
    def __init__(self,results):
        super().__init__(results);self.results=results;self.last_record=None;self.profiles=[]
        outer=QVBoxLayout(self);scroll=QScrollArea();scroll.setWidgetResizable(True);content=QWidget();form=QFormLayout(content);self._form_layout=form;scroll.setWidget(content);outer.addWidget(scroll)
        self.stress=QComboBox();form.addRow('응력 결과',self.stress)
        self.scope=QComboBox();form.addRow('계산 대상',self.scope)
        self.form=QComboBox();self.form.addItems(['isotropic','orthotropic']);form.addRow('재료 강도 모델',self.form)
        self.unit=QComboBox();self.unit.setEditable(True);self.unit.addItems(['unknown','Pa','MPa','GPa']);form.addRow('허용강도 단위',self.unit)
        self.declare_vm=QCheckBox('선택한 미확인 스칼라를 Von Mises 응력으로 명시');form.addRow(self.declare_vm)
        self.declare_unit=QCheckBox('미확인 응력 단위도 위 허용강도 단위로 명시');form.addRow(self.declare_unit)
        self.source=QLineEdit();form.addRow('재료 이름 / 강도 출처',self.source)
        self.values={};labels={'yield_t':'인장 항복강도','yield_c':'압축 항복강도','x_t':'섬유방향 인장강도 Xt','x_c':'섬유방향 압축강도 Xc','y_t':'횡방향 인장강도 Yt','y_c':'횡방향 압축강도 Yc','s_12':'평면 전단강도 S12','s45':'45° 인장강도 (S12 미입력 시)','weld':'용접부 강도','kc_fibre':'압축 가정 계수 Xc/Xt','kc_trans':'압축 가정 계수 Yc/Yt'}
        for name,label in labels.items():
            edit=QLineEdit('1' if name.startswith('kc_') else '');edit.setPlaceholderText('미입력');self.values[name]=edit;form.addRow(label,edit)
        self.criterion=QComboBox();self.criterion.addItem('Tsai–Hill','hill');self.criterion.addItem('Tsai–Wu','wu');form.addRow('섬유 파손 조건',self.criterion)
        self.blend=QCheckBox('배향 고유값에 따라 강도를 연속 보간');self.blend.setChecked(True);form.addRow(self.blend)
        self.cut=QLineEdit('0.4');form.addRow('단계 전환 λ1 (연속 보간 해제 시)',self.cut)
        self.orientation=QComboBox();self.orientation.addItem('현재 모델의 섬유 배향 매핑','mapping');self.orientation.addItem('명시한 균일 전역 섬유축','uniform');form.addRow('섬유 배향',self.orientation)
        self.axis=QLineEdit('1 0 0');form.addRow('균일 섬유축 X Y Z',self.axis)
        self.lambda1=QLineEdit('1');form.addRow('균일 배향 고유값 λ1',self.lambda1)
        self.weld_angle=QComboBox();form.addRow('요소 용접각 (도 단위로 명시)',self.weld_angle)
        weld_note=QLabel('용접각을 선택하면 모든 강도 성분에 0°:0.4 → 135°:0.7 → 180°:1.0의 계수를 적용합니다. 각도가 없는 요소에는 저감을 적용하지 않습니다.');weld_note.setWordWrap(True);form.addRow(weld_note)
        note=QLabel('강도와 응력 단위는 같아야 하며 자동 변환하지 않습니다. 등방 안전율 = 인장 항복강도 / Von Mises (상한 1000). 압축 항복강도는 보존되지만 이 식에는 쓰이지 않습니다. 섬유 조건은 σ11, σ22, τ12의 2차원 판정이며, 전역 응력과 검증된 배향이 필요합니다. 모드 해석의 절대 안전율은 계산하지 않습니다.');note.setWordWrap(True);form.addRow(note)
        self.resolved=QLabel('강도를 입력한 뒤 계산하세요.');self.resolved.setWordWrap(True);form.addRow(self.resolved)
        self.profile_table=QTableWidget(0,6);self.profile_table.setHorizontalHeaderLabels(['대상','재료 / 출처','모델','단위','상태','응력 결과']);self.profile_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows);self.profile_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers);self.profile_table.setMaximumHeight(180);form.addRow('재료별 프로필',self.profile_table)
        profile_buttons=QHBoxLayout();self.profile_add=QPushButton('현재 입력 추가 / 갱신');self.profile_edit=QPushButton('선택 프로필 편집');self.profile_remove=QPushButton('선택 삭제')
        for widget in (self.profile_add,self.profile_edit,self.profile_remove):profile_buttons.addWidget(widget)
        form.addRow(profile_buttons);self.profile_add.clicked.connect(self.add_profile);self.profile_edit.clicked.connect(self.edit_profile);self.profile_remove.clicked.connect(self.remove_profile)
        self.profile_compute=QPushButton('모든 프로필 계산 → 통합 안전율');self.profile_compute.setEnabled(False);outer.addWidget(self.profile_compute);self.profile_compute.clicked.connect(self.calculate_profiles)
        self.calculate_button=QPushButton('안전율 계산 후 등고선 표시');outer.addWidget(self.calculate_button)
        row=QHBoxLayout();self.save_button=QPushButton('허용강도 JSON 저장…');self.load_button=QPushButton('허용강도 JSON 열기…');row.addWidget(self.save_button);row.addWidget(self.load_button);outer.addLayout(row)
        self._orthotropic_rows=[self.criterion,self.blend,self.cut,self.orientation,self.axis,self.lambda1,self.weld_angle,weld_note]
        self.calculate_button.clicked.connect(self.calculate);self.save_button.clicked.connect(self.choose_save);self.load_button.clicked.connect(self.choose_load)
        self.form.currentIndexChanged.connect(self.enabled_state);self.orientation.currentIndexChanged.connect(self.enabled_state);self.enabled_state()

    def enabled_state(self):
        iso=self.form.currentText()=='isotropic'
        for name,widget in self.values.items():self._form_layout.setRowVisible(widget,name.startswith('yield_') if iso else not name.startswith('yield_'))
        for widget in self._orthotropic_rows:self._form_layout.setRowVisible(widget,not iso)
        for widget in (self.criterion,self.blend,self.cut,self.orientation,self.weld_angle):widget.setEnabled(not iso)
        for widget in (self.axis,self.lambda1):widget.setEnabled(not iso and self.orientation.currentData()=='uniform')
        self.declare_vm.setEnabled(iso)

    def refresh(self):
        frame=self.results.frame;old=self.stress.currentData();scope=self.scope.currentData();weld=self.weld_angle.currentData();self.stress.clear();self.scope.clear();self.weld_angle.clear();self.weld_angle.addItem('용접 저감 없음',None)
        self.scope.addItem('전체 결과 요소',None)
        if frame is not None:
            for name,field in frame.fields.items():
                if field.association=='element' and (field.quantity in {'stress','unknown'}) and field.value_form=='real':self.stress.addItem(name,name)
                if field.association=='element' and field.values.shape[1]==1 and field.unit in {'unknown','deg'}:self.weld_angle.addItem(name,name)
            if frame.part_ids is not None:
                kind=frame.metadata.get('part_id_source','native PART')
                for part in np.unique(frame.part_ids):self.scope.addItem(f'{kind} {int(part)}',int(part))
            materials=sorted({mid for row in range(len(frame.cells)) for mid in frame.element_material_ids(row)})
            for mid in materials:self.scope.addItem(f"{frame.metadata.get('material_id_source','native material')} {mid}",f'material:{mid}')
        self.stress.setCurrentIndex(max(0,self.stress.findData(old)));self.scope.setCurrentIndex(max(0,self.scope.findData(scope)))
        self.weld_angle.setCurrentIndex(max(0,self.weld_angle.findData(weld)))

    def allowables(self):
        values={key:(float(edit.text().replace('D','E').replace('d','e')) if edit.text().strip() else None) for key,edit in self.values.items()}
        for key in ('kc_fibre','kc_trans'):
            if values[key] is None:values[key]=1.
        result=Allowables(form=self.form.currentText(),unit=self.unit.currentText().strip(),source=self.source.text(),**values);result.resolve();return result

    def draft_record(self):
        frame=self.results.frame
        if frame is None or self.stress.currentData() is None:raise ResultError('FIELD','select an element stress result')
        allow=self.allowables();record=strength_record(frame,allow,field_name=self.stress.currentData(),scope=self.scope.currentData(),criterion='von_mises' if allow.form=='isotropic' else self.criterion.currentData())
        axis=[float(v) for v in self.axis.text().replace(',',' ').split()]
        record.update(orientation=self.orientation.currentData(),axis=axis,lambda1=float(self.lambda1.text()),blend=self.blend.isChecked(),cut=float(self.cut.text()),declare_vm=self.declare_vm.isChecked(),declare_unit=self.declare_unit.isChecked(),weld_angle_field=self.weld_angle.currentData())
        self.validate_record(record)
        field=frame.fields[record['stress_field']]
        override=self.results._unit_overrides.get((field.association,field.name))
        if field.unit=='unknown' and override:record['declared_stress_unit']=override
        record['stress_unit']=field.unit if field.unit!='unknown' else override or (allow.unit if record['declare_unit'] else 'unknown')
        return record

    def _calculate_records(self,records,*,combined):
        d=self.results
        if d._loading:raise ResultError('BUSY','wait for the current result operation')
        frame=d.frame;records=json.loads(json.dumps(records,allow_nan=False));assigned=np.zeros(len(frame.cells),bool)
        for record in records:
            self.validate_record(record);mask=strength_scope(frame,record['scope'])
            if combined and np.any(mask&assigned):raise ResultError('MATERIAL','material profile scopes overlap')
            assigned|=mask
        mapping_input=None
        if any(r['allowables']['form']=='orthotropic' and r['orientation']=='mapping' for r in records):
            fibre=getattr(d.parent(),'_reconstruction_fibre_dialog',None)
            if fibre is None or fibre.mesh is None or fibre.mapping is None:raise ResultError('ORIENTATION','open the fibre tool and complete a mapping for the same model first')
            fibre._stamp.require_current(fibre.session);mapping_input=(fibre.mesh,fibre.mapping,d.displacement.currentData())
        def work():
            computed=(evaluate_strength_profile(frame,r,mapping_input=mapping_input,unit_override=r.get('declared_stress_unit')) for r in records)
            if combined:return merge_strength_fields(frame,records,computed)
            record=records[0];derived=next(computed)
            if not any(f.coverage.any() for f in derived):raise ResultError('COVERAGE','no valid stress/orientation rows exist in the selected scope')
            fields=dict(frame.fields);selected=None
            for result in derived:
                if record['scope'] is not None:result=replace(result,name=result.name+f" [scope {record['scope']}]")
                fields[result.name]=result
                if result.quantity=='safety_factor':selected=result.name
            metadata=dict(frame.metadata);metadata['strength_calculation']=record
            return replace(frame,fields=fields,metadata=metadata),selected,record
        d.play.setChecked(False);d._submit('strengths',work)

    def calculate(self):
        try:
            record=self.draft_record();resolved=Allowables(**record['allowables']).resolve();assumed=', '.join(k for k,v in resolved.assumed.items() if v) or '없음'
            self.resolved.setText(f"{resolved.state} · 가정한 항목: {assumed}\n"+', '.join(f'{k}={v:.7g}' for k,v in resolved.values.items()))
            self._calculate_records([record],combined=False)
        except Exception as exc:self.results.status.setText(str(exc))

    def add_profile(self):
        try:
            record=self.draft_record();existing=[r for r in self.profiles if r['scope']!=record['scope']]
            used=strength_scope(self.results.frame,record['scope'])
            for other in existing:
                self.validate_record(other)
                if np.any(used&strength_scope(self.results.frame,other['scope'])):raise ResultError('MATERIAL','profile scopes overlap; remove or edit the earlier assignment')
            self.profiles=[*existing,record];self.refresh_profiles()
            self.resolved.setText('프로필 초안을 저장했습니다. 전체 계산 전에는 결과가 변경되지 않습니다.')
        except Exception as exc:self.results.status.setText(str(exc))

    def refresh_profiles(self):
        self.profile_table.setRowCount(len(self.profiles))
        for row,record in enumerate(self.profiles):
            allow=Allowables(**record['allowables']);resolved=allow.resolve();scope='전체' if record['scope'] is None else str(record['scope'])
            columns=(scope,allow.source or allow.form,allow.form,allow.unit,resolved.state,record['stress_field'])
            for column,value in enumerate(columns):self.profile_table.setItem(row,column,QTableWidgetItem(str(value)))
        self.profile_compute.setEnabled(bool(self.profiles))

    def remove_profile(self):
        row=self.profile_table.currentRow()
        if 0<=row<len(self.profiles):self.profiles.pop(row);self.refresh_profiles()

    def edit_profile(self):
        row=self.profile_table.currentRow()
        if 0<=row<len(self.profiles):
            try:self.apply_record(self.profiles[row])
            except Exception as exc:self.results.status.setText(str(exc))

    def calculate_profiles(self):
        try:
            if not self.profiles:raise ResultError('STRENGTH','add at least one material profile')
            self._calculate_records(self.profiles,combined=True)
        except Exception as exc:self.results.status.setText(str(exc))

    def save(self,path):
        frame=self.results.frame
        if frame is None:raise ResultError('FRAME','open a result before saving strengths')
        record=self.draft_record()
        for profile in self.profiles:self.validate_record(profile)
        record['profiles']=self.profiles
        payload=(json.dumps(record,indent=2,allow_nan=False)+'\n').encode();path=Path(path)
        fd,tmp=tempfile.mkstemp(prefix='.'+path.name+'.',dir=path.parent)
        try:
            with os.fdopen(fd,'wb') as stream:stream.write(payload);stream.flush();os.fsync(stream.fileno())
            os.replace(tmp,path)
        finally:
            if os.path.exists(tmp):os.unlink(tmp)

    def validate_record(self,data):
        frame=self.results.frame
        if not isinstance(data,dict) or data.get('schema')!=1:raise ResultError('STRENGTH','unsupported strength record')
        if frame is None or data.get('source_sha256')!=frame.provenance.sha256:raise ResultError('SOURCE_CHANGED','strength record belongs to a different result file')
        if data.get('geometry_sha256')!=geometry_identity(frame,version=data.get('geometry_schema',1)):raise ResultError('SOURCE_CHANGED','strength record geometry, units or referenced source has changed')
        allow=Allowables(**data['allowables']);allow.resolve()
        if self.stress.findData(data.get('stress_field'))<0 or self.scope.findData(data.get('scope'))<0:raise ResultError('FIELD','saved stress field or native scope is unavailable')
        if self.weld_angle.findData(data.get('weld_angle_field'))<0:raise ResultError('FIELD','saved weld-angle field is unavailable')
        # Validate every value before touching draft widgets.
        orientation=data.get('orientation','mapping');axis=data.get('axis','1 0 0');lam=float(data.get('lambda1',1));cut=float(data.get('cut',.4))
        if orientation not in {'mapping','uniform'} or not isinstance(data.get('blend',True),bool) or not np.isfinite([lam,cut]).all() or not 1/3<=lam<=1 or not 1/3<=cut<=1:raise ResultError('ORIENTATION','invalid saved orientation controls')
        axis=' '.join(map(str,axis)) if isinstance(axis,list) else axis
        numbers=np.asarray([float(v) for v in axis.split()])
        if numbers.shape!=(3,) or not np.isfinite(numbers).all() or not np.any(numbers):raise ResultError('ORIENTATION','invalid saved axis')
        if data.get('criterion') not in {'hill','wu','von_mises'} or any(not isinstance(data.get(key,False),bool) for key in ('declare_vm','declare_unit')):raise ResultError('STRENGTH','invalid saved criterion or scalar declaration')
        if data.get('criterion') not in ({'von_mises'} if allow.form=='isotropic' else {'hill','wu'}):raise ResultError('STRENGTH','saved criterion does not match the material model')
        if data.get('declared_stress_unit') is not None and (not isinstance(data['declared_stress_unit'],str) or not data['declared_stress_unit'].strip()):raise ResultError('UNITS','invalid saved stress unit declaration')
        return allow,orientation,axis,lam,cut

    def apply_record(self,data):
        allow,orientation,axis,lam,cut=self.validate_record(data)
        self.form.setCurrentText(allow.form);self.unit.setCurrentText(allow.unit);self.source.setText(allow.source)
        for name,widget in self.values.items():value=getattr(allow,name);widget.setText('' if value is None else format(value,'.17g'))
        self.stress.setCurrentIndex(self.stress.findData(data['stress_field']));self.scope.setCurrentIndex(self.scope.findData(data['scope']))
        self.criterion.setCurrentIndex(max(0,self.criterion.findData(data.get('criterion'))));self.orientation.setCurrentIndex(self.orientation.findData(orientation));self.axis.setText(axis);self.lambda1.setText(str(lam));self.cut.setText(str(cut));self.blend.setChecked(data.get('blend',True))
        self.declare_vm.setChecked(data.get('declare_vm',False))
        self.declare_unit.setChecked(data.get('declare_unit',False) or data.get('declared_stress_unit')==allow.unit)
        self.weld_angle.setCurrentIndex(self.weld_angle.findData(data.get('weld_angle_field')))
        self.resolved.setText('허용강도 초안을 읽었습니다. 계산 전에는 결과가 변경되지 않습니다.')

    def load(self,path):
        data=json.loads(Path(path).read_text());self.validate_record(data)
        profiles=data.get('profiles',[])
        if not isinstance(profiles,list):raise ResultError('STRENGTH','saved profiles must be a list')
        assigned=np.zeros(len(self.results.frame.cells),bool)
        for record in profiles:
            self.validate_record(record);mask=strength_scope(self.results.frame,record['scope'])
            if np.any(assigned&mask):raise ResultError('MATERIAL','saved material profiles overlap')
            assigned|=mask
        self.apply_record(data);self.profiles=profiles;self.refresh_profiles()

    def choose_save(self):
        path,_=QFileDialog.getSaveFileName(self,'허용강도 저장','','JSON (*.json)')
        if path:
            try:self.save(path)
            except Exception as exc:self.results.status.setText(str(exc))

    def choose_load(self):
        path,_=QFileDialog.getOpenFileName(self,'허용강도 열기','','JSON (*.json)')
        if path:
            try:self.load(path)
            except Exception as exc:self.results.status.setText(str(exc))
