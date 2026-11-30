"""Explicit output-coordinate conversion and native PSD/RMS workbench."""
from pathlib import Path
import csv
import numpy as np
from PySide6.QtWidgets import QWidget,QVBoxLayout,QFormLayout,QComboBox,QPushButton,QCheckBox,QLabel,QSpinBox,QFileDialog
from ..reconstruction.results import ResultError
from ..reconstruction.results.coordinate_frames import field_to_basic
from ..reconstruction.results.spectral import integrate_native_psd,native_frf_rms


class SpectralPanel(QWidget):
    def __init__(self,results):
        super().__init__(results);self.results=results;self.last_record=None;self.last_result=None;self._curve_source=None
        layout=QVBoxLayout(self);form=QFormLayout();layout.addLayout(form)
        self.coordinate_field=QComboBox();form.addRow('출력 좌표계 결과',self.coordinate_field)
        self.coordinate_button=QPushButton('선택 결과를 기본 / 전역 좌표계로 변환');form.addRow(self.coordinate_button);self.coordinate_button.clicked.connect(self.convert_coordinates)
        self.table=QComboBox();form.addRow('네이티브 PSD 테이블 / 케이스',self.table)
        self.method=QComboBox();self.method.addItem('선형 사다리꼴 적분','linear');self.method.addItem('구간별 log–log 정확 적분','loglog');form.addRow('적분법',self.method)
        self.partial=QCheckBox('누락 표본이 있는 행은 NaN으로 유지하고 완전한 행만 계산');form.addRow(self.partial)
        self.cumulative=QCheckBox('누적 RMS 곡선 보존');self.cumulative.setChecked(True);form.addRow(self.cumulative)
        self.calculate_button=QPushButton('전체 주파수 대역 PSD → RMS');form.addRow(self.calculate_button);self.calculate_button.clicked.connect(self.calculate)
        self.frf_table=QComboBox();form.addRow('복소 주파수 응답 테이블',self.frf_table)
        self.randps=QComboBox();form.addRow('입력 RANDPS 세트',self.randps)
        self.interpolation=QComboBox();self.interpolation.addItem('입력 TABRND에 선언된 축 / 외삽','declared');self.interpolation.addItem('원본 관찰: log–log / 끝값 유지','original-loglog');form.addRow('입력 PSD 보간',self.interpolation)
        self.frf_button=QPushButton('복소 응답 + RANDPS → 성분 / Von Mises RMS');form.addRow(self.frf_button);self.frf_button.clicked.connect(self.calculate_frf)
        note=QLabel('모든 네이티브 ID, 레이어, 성분을 유지합니다. PSD/RMS는 변형 벡터나 응력 텐서로 회전하지 않습니다. 성분 PSD만으로 Von Mises RMS를 추정하지 않습니다. 단위가 알려지지 않은 입력은 결과에도 미확인으로 남습니다.');note.setWordWrap(True);form.addRow(note)
        self.status=QLabel('결과를 열고 네이티브 PSD 또는 좌표계 필드를 선택하세요.');self.status.setWordWrap(True);form.addRow(self.status)
        self.row=QSpinBox();self.row.setRange(0,0);form.addRow('네이티브 결과 행 (0부터)',self.row)
        self.component=QComboBox();form.addRow('누적 RMS 성분',self.component)
        from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg,NavigationToolbar2QT
        from matplotlib.figure import Figure
        self.figure=Figure(figsize=(6,3),tight_layout=True);self.canvas=FigureCanvasQTAgg(self.figure);self.axes=self.figure.add_subplot(111)
        layout.addWidget(self.canvas);layout.addWidget(NavigationToolbar2QT(self.canvas,self))
        self.export_button=QPushButton('현재 누적 RMS 곡선 CSV 저장…');layout.addWidget(self.export_button);self.export_button.clicked.connect(self.choose_export)
        self.row.valueChanged.connect(self.draw_curve);self.component.currentIndexChanged.connect(self.draw_curve)

    def refresh(self,frame=None):
        frame=self.results.frame if frame is None else frame;old=self.coordinate_field.currentData();table=self.table.currentData()
        old_frf=self.frf_table.currentData();old_set=self.randps.currentData()
        self.coordinate_field.clear();self.table.clear();self.frf_table.clear();self.randps.clear()
        if frame is not None:
            for name,field in frame.fields.items():
                if field.basis=='nastran-output-coordinate' and field.value_form in ('real','imaginary') and field.components in (('x','y','z'),('xx','yy','zz','xy','yz','zx')):self.coordinate_field.addItem(name,name)
        source=getattr(self.results,'_series_source',None)
        for name,key,case,identity in getattr(source,'tables',()):
            if name.startswith('psd.'):self.table.addItem(f'{name} · Case {key}',(name,str(key)))
            elif np.iscomplexobj(case.data) and int(case.analysis_code)==5 and self.frf_table.findData(name)<0:self.frf_table.addItem(name,name)
        for identity in sorted({int(r['sid']) for r in getattr(source,'random_input',{}).get('randps',())}):self.randps.addItem(str(identity),identity)
        self.frf_table.setCurrentIndex(max(0,self.frf_table.findData(old_frf)));self.randps.setCurrentIndex(max(0,self.randps.findData(old_set)))
        self.coordinate_field.setCurrentIndex(max(0,self.coordinate_field.findData(old)));self.table.setCurrentIndex(max(0,self.table.findData(table)))
        self.coordinate_button.setEnabled(self.coordinate_field.count()>0);self.calculate_button.setEnabled(self.table.count()>0)
        self.frf_button.setEnabled(self.frf_table.count()>0 and self.randps.count()>0)
        if self.last_result is not None and source is not self._curve_source:
            self.last_result=None;self.draw_curve()

    def convert_coordinates(self):
        try:
            if self.results._loading:raise ResultError('BUSY','wait for the current result operation')
            frame=self.results.frame;name=self.coordinate_field.currentData()
            if frame is None or name is None:raise ResultError('FIELD','select a physical output-coordinate vector')
            def work():
                result=field_to_basic(frame,name);return result,name+' · basic',{'operation':'coordinate','source_field':name}
            return self.results._submit('spectral',work)
        except Exception as exc:self.status.setText(str(exc));return None

    def calculate(self):
        try:
            if self.results._loading:raise ResultError('BUSY','wait for the current result operation')
            source=self.results._series_source;selection=self.table.currentData()
            if source is None or selection is None:raise ResultError('PSD','select a native PSD table')
            name,key=selection;method=self.method.currentData();partial=self.partial.isChecked();cumulative=self.cumulative.isChecked()
            def work():
                result=integrate_native_psd(source,name,case_key=key,method=method,cumulative=cumulative,allow_partial=partial)
                selected=result.field_names[0] if result.field_names else next(iter(result.frame.fields),None)
                return result.frame,selected,{'operation':'rms','result':result}
            return self.results._submit('spectral',work)
        except Exception as exc:self.status.setText(str(exc));return None

    def accept_record(self,record):
        self.last_record=record
        if record.get('operation')=='rms':
            result=record['result'];self.last_result=result;self._curve_source=self.results._series_source;self.row.setRange(0,max(0,len(result.table.values)-1));self.component.clear()
            for index,name in enumerate(result.table.components):self.component.addItem(name,index)
            self.status.setText(f'RMS: {len(result.table.values)} native rows · {len(result.frequencies)} frequencies · missing samples {int(result.missing_samples.sum())}')
            self.draw_curve()
        else:self.status.setText('기본 / 전역 좌표계 결과를 추가했습니다. 원본 값과 ID는 유지됩니다.')

    def calculate_frf(self):
        try:
            if self.results._loading:raise ResultError('BUSY','wait for the current result operation')
            source=self.results._series_source;name=self.frf_table.currentData();set_id=self.randps.currentData()
            if source is None or name is None or set_id is None:raise ResultError('PSD','select complex frequency responses and a RANDPS set')
            interpolation=self.interpolation.currentData();partial=self.partial.isChecked();cumulative=self.cumulative.isChecked()
            def work():
                result=native_frf_rms(source,name,set_id=set_id,interpolation=interpolation,cumulative=cumulative,allow_partial=partial)
                selected=next((name for name in result.field_names if name.endswith('von_mises_rms')),result.field_names[0] if result.field_names else next(iter(result.frame.fields),None))
                return result.frame,selected,{'operation':'rms','result':result}
            return self.results._submit('spectral',work)
        except Exception as exc:self.status.setText(str(exc));return None

    def draw_curve(self,*unused):
        self.axes.clear();result=self.last_result;column=self.component.currentData()
        if result is not None and result.cumulative_rms is not None and column is not None:
            row=self.row.value();self.axes.plot(result.frequencies,result.cumulative_rms[:,row,column])
            self.axes.set_title(' · '.join(f'{label}={int(value)}' for label,value in zip(result.table.identity_columns,result.table.identities[row])))
            self.axes.set_xlabel('Frequency ['+result.table.metadata.get('frequency_unit','unknown')+']');self.axes.set_ylabel('RMS ['+result.table.component_units[column]+']');self.axes.grid(True,alpha=.3)
        self.canvas.draw_idle();self.export_button.setEnabled(result is not None and result.cumulative_rms is not None)

    def export_curve(self,path):
        result=self.last_result;column=self.component.currentData()
        if result is None or result.cumulative_rms is None or column is None:raise ResultError('PSD','no cumulative RMS curve is available')
        row=self.row.value()
        with Path(path).open('w',newline='',encoding='utf-8') as stream:
            writer=csv.writer(stream);writer.writerow([*result.table.identity_columns,'frequency','frequency_unit','component','rms','rms_unit'])
            for frequency,value in zip(result.frequencies,result.cumulative_rms[:,row,column]):writer.writerow([*map(int,result.table.identities[row]),format(frequency,'.17g'),result.table.metadata.get('frequency_unit','unknown'),result.table.components[column],format(value,'.17g'),result.table.component_units[column]])

    def choose_export(self):
        path,_=QFileDialog.getSaveFileName(self,'누적 RMS 곡선 저장','','CSV (*.csv)')
        if path:
            try:self.export_curve(path)
            except Exception as exc:self.status.setText(str(exc))
