"""Native Qt result contours, animation, deformation and time-history tools."""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import replace
from pathlib import Path
import queue
import threading
import textwrap
import numpy as np

from PySide6.QtCore import Qt, QTimer, QAbstractTableModel, QModelIndex, QSize, QLocale
from PySide6.QtGui import QAction, QImage, QPainter, QGuiApplication, QDoubleValidator
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog,
    QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton,
    QScrollArea, QSlider, QSpinBox, QSplitter, QTabWidget, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget, QAbstractItemView, QApplication, QTableView, QGroupBox)

from ..reconstruction.results import (ResultError, read_frame, read_history, read_history_series, combine, derivative,
    integral, impulse_to_force, scale_offset, statistics, export_csv, xy, value_at,
    validate_log_axis, derived_tensor, convert_units)
from ..reconstruction.results.units import coherent_units
from ..reconstruction.results.visibility import visibility
from ..reconstruction.results.postprocess import threshold_cells, nodal_average, nodes_of_cells, envelope
from ..reconstruction.results.playback import fraction, deformation_auto_scale
from ..reconstruction.results.vectors import vector_layers
from ..reconstruction.results.section import Section, rendered_cell_mask
from ..reconstruction.results.numeric import normalized_direction


def _number(value=0, low=-1e15, high=1e15):
    widget=QDoubleSpinBox();widget.setRange(low,high);widget.setDecimals(7);widget.setValue(value)
    return widget


class ResultNumber(QDoubleSpinBox):
    """Finite result values across solver unit scales, with exponent entry."""
    def __init__(self,value=0):
        super().__init__();limit=np.finfo(float).max
        self.setDecimals(323);self.setRange(-limit,limit);self.setValue(value)
        self._validator=QDoubleValidator(-limit,limit,17,self)
        self._validator.setNotation(QDoubleValidator.Notation.ScientificNotation)
        locale=QLocale.c();locale.setNumberOptions(QLocale.NumberOption.RejectGroupSeparator);self._validator.setLocale(locale)
    def textFromValue(self,value):return format(value,'.17g')
    def valueFromText(self,text):return float(text.replace('D','E').replace('d','e'))
    def validate(self,text,pos):
        if not hasattr(self,'_validator'):return super().validate(text,pos)
        state,_,pos=self._validator.validate(text.replace('D','E').replace('d','e'),pos)
        return state,text,pos
    def sizeHint(self):return QSize(120,super().sizeHint().height())
    def minimumSizeHint(self):return QSize(90,super().minimumSizeHint().height())


def _vtk_interactor(parent):
    """Use a real QVTK surface, including a Qt paint path for offscreen QPA.

    The Qt offscreen platform cannot composite VTK's native child window. This
    follows the existing Prep viewport's framebuffer-to-QImage paint path.
    """
    import vtk
    from vtkmodules.qt.QVTKRenderWindowInteractor import QVTKRenderWindowInteractor
    if QGuiApplication.platformName()!="offscreen":return QVTKRenderWindowInteractor(parent)
    class OffscreenInteractor(QVTKRenderWindowInteractor):
        def paintEngine(self):return QWidget.paintEngine(self)
        def resizeEvent(self,event):
            if getattr(self,'_native_finalized',False):return
            width,height=max(1,self.width()),max(1,self.height())
            self._RenderWindow.SetSize(width,height);self._Iren.SetSize(width,height)
        def paintEvent(self,event):
            if getattr(self,'_native_finalized',False):return
            from vtk.util.numpy_support import vtk_to_numpy
            window=self.GetRenderWindow();window.SetSize(max(1,self.width()),max(1,self.height()));window.Render()
            capture=vtk.vtkWindowToImageFilter();capture.SetInput(window);capture.SetInputBufferTypeToRGB();capture.ReadFrontBufferOff();capture.Update()
            data=capture.GetOutput();width,height,_=data.GetDimensions();scalars=data.GetPointData().GetScalars()
            if scalars is None or not width or not height:return
            rgb=np.flipud(vtk_to_numpy(scalars).reshape(height,width,3)).copy()
            image=QImage(rgb.data,width,height,width*3,QImage.Format.Format_RGB888)
            painter=QPainter(self);painter.drawImage(self.rect(),image);painter.end()
    widget=OffscreenInteractor(parent)
    window=vtk.vtkRenderWindow();window.SetOffScreenRendering(1);window.SetSize(640,480)
    widget._RenderWindow=window;widget._Iren.SetRenderWindow(window)
    widget.setAttribute(Qt.WidgetAttribute.WA_PaintOnScreen,False);widget.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent,False)
    return widget


from .native_lifecycle import NativeDialog


class NativeResultTableModel(QAbstractTableModel):
    """Read values on demand; do not construct one Qt item per numeric cell."""
    def __init__(self,parent=None):super().__init__(parent);self.table=None
    def set_table(self,table):self.beginResetModel();self.table=table;self.endResetModel()
    def rowCount(self,parent=QModelIndex()):return 0 if parent.isValid() or self.table is None else len(self.table.values)
    def columnCount(self,parent=QModelIndex()):
        if parent.isValid() or self.table is None:return 0
        return self.table.identities.shape[1]+self.table.values.shape[1]+bool(self.table.metadata.get("row_labels"))+bool(self.table.metadata.get("row_kinds"))
    def data(self,index,role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or self.table is None or role not in {Qt.ItemDataRole.DisplayRole,Qt.ItemDataRole.ToolTipRole}:return None
        t=self.table;row,col=index.row(),index.column();n=t.identities.shape[1]
        if col<n:return str(int(t.identities[row,col]))
        col-=n
        if col<t.values.shape[1]:
            value=str(t.values[row,col].item());units=t.metadata.get("row_unit_overrides",{}).get(row,t.component_units)
            return value+f" [{units[col]}]" if role==Qt.ItemDataRole.ToolTipRole or units[col]!=t.component_units[col] else value
        col-=t.values.shape[1]
        for key in ("row_labels","row_kinds"):
            if key in t.metadata:
                if col==0:return str(t.metadata[key][row])
                col-=1
    def headerData(self,section,orientation,role=Qt.ItemDataRole.DisplayRole):
        if role!=Qt.ItemDataRole.DisplayRole or self.table is None:return None
        if orientation==Qt.Orientation.Vertical:return str(section+1)
        t=self.table;headers=list(t.identity_columns)+[f"{name} [{unit}]" for name,unit in zip(t.components,t.component_units)]
        headers += [key for key in ("row_labels","row_kinds") if key in t.metadata]
        return headers[section]


class ResultsDialog(NativeDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("해석 결과 · 시간이력")
        self.setObjectName("reconstructionResultsDialog")
        self.resize(1160,760)
        self.frame=None;self.paths=[];self.frame_index=0;self.curves=[];self._cache=OrderedDict();self._times={};self._expected_hashes={};self._unit_overrides={};self._geometry_override=None
        self._answers=queue.Queue();self._generation=0;self._loading=False;self._closed=False;self._cursor=[]
        self._load_jobs={}
        self._hidden_parts=set();self._alive_choice=None;self._series_source=None
        self._synthetic_active=False;self._pose_factor=1.
        self._section_initialized=False
        layout=QVBoxLayout(self)
        units=QHBoxLayout()
        self.mass_unit=QComboBox();self.mass_unit.addItems(["unknown","kg","g","mg","Mg","t"])
        self.length_unit=QComboBox();self.length_unit.addItems(["unknown","mm","m","cm"])
        self.time_unit=QComboBox();self.time_unit.addItems(["unknown","s","ms","us"])
        self.stress_unit=QComboBox();self.stress_unit.addItems(["unknown","Pa","MPa","GPa"])
        units.addWidget(QLabel("열 파일의 단위"))
        for text,widget in [("질량",self.mass_unit),("길이",self.length_unit),("시간",self.time_unit),("응력",self.stress_unit)]:
            units.addWidget(QLabel(text));units.addWidget(widget)
        units.addStretch();layout.addLayout(units)
        self.tabs=QTabWidget();layout.addWidget(self.tabs,1)
        self.status=QLabel("결과 파일을 열어 등고선 또는 시간이력을 확인하세요.");self.status.setWordWrap(True);layout.addWidget(self.status)
        self._build_frames();self._build_history();self._build_native_tables()
        from .reconstruction_results_strengths import StrengthsPanel
        self.strengths_panel=StrengthsPanel(self);self.tabs.addTab(self.strengths_panel,'허용강도 · 안전율')
        from .reconstruction_results_probes import ProbePanel
        self.probe_panel=ProbePanel(self);self.tabs.addTab(self.probe_panel,'선택값 · Info')
        from .reconstruction_results_spectral import SpectralPanel
        self.spectral_panel=SpectralPanel(self);self.tabs.addTab(self.spectral_panel,'좌표계 · PSD/RMS')
        self.poll=QTimer(self);self.poll.setInterval(30);self.poll.timeout.connect(self._poll);self.poll.start()
        self.play_timer=QTimer(self);self.play_timer.timeout.connect(self._advance)
        self.finished.connect(self._finish)

    def units(self):
        length,time=self.length_unit.currentText(),self.time_unit.currentText()
        units={"mass":self.mass_unit.currentText(),"length":length,"time":time,"stress":self.stress_unit.currentText()}
        if length!="unknown" and time!="unknown":
            units.update(velocity=f"{length}/{time}",acceleration=f"{length}/{time}^2")
        return coherent_units(units)

    def _build_frames(self):
        import vtk
        tab=QWidget();outer=QVBoxLayout(tab);row=QHBoxLayout()
        self.open_frames_button=QPushButton("결과 프레임 열기…");row.addWidget(self.open_frames_button)
        self.open_op2_button=QPushButton("OP2 + FEM…");row.addWidget(self.open_op2_button)
        self.previous=QPushButton("◀");self.next=QPushButton("▶");self.play=QPushButton("재생");self.play.setCheckable(True)
        for b in (self.previous,self.next,self.play):row.addWidget(b)
        self.fps=QSpinBox();self.fps.setRange(1,99);self.fps.setValue(10);row.addWidget(self.fps);row.addWidget(QLabel("fps"))
        self.reverse=QCheckBox("역방향");self.loop=QCheckBox("반복");row.addWidget(self.reverse);row.addWidget(self.loop)
        self.slider=QSlider(Qt.Orientation.Horizontal);self.slider.setRange(0,0);row.addWidget(self.slider,1)
        self.frame_label=QLabel("프레임 없음");row.addWidget(self.frame_label);outer.addLayout(row)
        from .reconstruction_results_live import LiveCacheControls
        self.live_results=LiveCacheControls(self);outer.addWidget(self.live_results)
        splitter=QSplitter();outer.addWidget(splitter,1)
        controls=QWidget();form=QFormLayout(controls)
        self.field=QComboBox();self.component=QComboBox();form.addRow("등고선",self.field);form.addRow("성분",self.component)
        self.field_unit=QLineEdit();self.field_unit.setPlaceholderText("파일에 단위가 없으면 직접 입력");form.addRow("등고선 단위",self.field_unit)
        self.tensor_layout=QCheckBox("6성분 순서: xx yy zz xy yz zx");form.addRow(self.tensor_layout)
        self.engineering=QCheckBox("공학 전단 변형률");form.addRow(self.engineering)
        self.nodal_average=QCheckBox("절점 평균 · 연결 요소 동일 가중치");form.addRow(self.nodal_average)
        self.nodal_average.setToolTip("요소 결과의 파트 경계를 포함해 연결 요소 값을 평균합니다. 원본 요소 결과는 유지됩니다.")
        self.threshold_enabled=QCheckBox("임계값으로 요소 표시");form.addRow(self.threshold_enabled)
        self.threshold_low=ResultNumber();self.threshold_high=ResultNumber(1)
        form.addRow("임계값 최솟값",self.threshold_low);form.addRow("임계값 최댓값",self.threshold_high)
        self.threshold_outside=QCheckBox("범위 밖 요소 · Outside");form.addRow(self.threshold_outside)
        self.threshold_auto=QPushButton("임계값을 현재 값 범위로");form.addRow(self.threshold_auto)
        self.threshold_enabled.setToolTip("절점 결과는 연결 절점 중 하나라도 범위 안이면 요소를 표시합니다. Outside는 요소 판정을 반전합니다.")
        self.auto_range=QCheckBox("자동 색상 범위");self.auto_range.setChecked(True);form.addRow(self.auto_range)
        self.clim_low=ResultNumber();self.clim_high=ResultNumber(1);form.addRow("최솟값",self.clim_low);form.addRow("최댓값",self.clim_high)
        self.edges=QCheckBox("요소 모서리");form.addRow(self.edges)
        self.vector_enabled=QGroupBox("벡터 · 변위 / 반력");self.vector_enabled.setCheckable(True);self.vector_enabled.setChecked(False)
        vector_outer=QVBoxLayout(self.vector_enabled);vector_body=QWidget();vector_outer.addWidget(vector_body);vector_form=QFormLayout(vector_body);vector_form.setContentsMargins(0,0,0,0)
        self.vector_field=QComboBox();self.vector_field.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon);self.vector_field.setMinimumContentsLength(8);vector_form.addRow("벡터 값",self.vector_field)
        self.vector_scale=ResultNumber(1);self.vector_scale.setMinimum(0);vector_form.addRow("길이 배율",self.vector_scale)
        self.vector_resultant=QCheckBox("합성 벡터");self.vector_resultant.setChecked(True);vector_form.addRow(self.vector_resultant)
        self.vector_uniform=QCheckBox("동일 길이 · 방향만 표시");vector_form.addRow(self.vector_uniform)
        vector_axes=QWidget();axes_layout=QHBoxLayout(vector_axes);axes_layout.setContentsMargins(0,0,0,0);self.vector_axes=[]
        for label in ("X","Y","Z"):
            check=QCheckBox(label);check.setChecked(True);axes_layout.addWidget(check);self.vector_axes.append(check)
        vector_form.addRow("방향",vector_axes)
        self.vector_context=QCheckBox("모델 함께 표시");self.vector_context.setChecked(True);vector_form.addRow(self.vector_context)
        self.vector_labels=QCheckBox("큰 값 순으로 숫자 표시");vector_form.addRow(self.vector_labels)
        self.vector_label_count=QSpinBox();self.vector_label_count.setRange(1,200);self.vector_label_count.setValue(50);vector_form.addRow("표시 개수",self.vector_label_count)
        self.vector_font_size=QSpinBox();self.vector_font_size.setRange(8,40);self.vector_font_size.setValue(12);vector_form.addRow("글자 크기",self.vector_font_size)
        self.vector_status=QLabel("길이는 시각화용입니다. 색상·숫자는 원래 크기입니다.");self.vector_status.setWordWrap(True);vector_form.addRow(self.vector_status)
        vector_apply=QPushButton("벡터 표시 적용");vector_apply.clicked.connect(self.render_frame);vector_form.addRow(vector_apply)
        vector_body.hide();self.vector_enabled.toggled.connect(vector_body.setVisible);self.vector_enabled.toggled.connect(lambda:self.render_frame());form.addRow(self.vector_enabled)
        self.section_enabled=QGroupBox("단면 · 고정된 공간 평면");self.section_enabled.setCheckable(True);self.section_enabled.setChecked(False)
        section_outer=QVBoxLayout(self.section_enabled);section_body=QWidget();section_outer.addWidget(section_body);section_form=QFormLayout(section_body);section_form.setContentsMargins(0,0,0,0)
        self.section_axis=QComboBox();self.section_axis.addItems(["X","Y","Z","임의 법선"]);self.section_axis.setCurrentIndex(2);section_form.addRow("법선 방향",self.section_axis)
        self.section_normal=[ResultNumber(0),ResultNumber(0),ResultNumber(1)]
        for axis,number in zip('XYZ',self.section_normal):section_form.addRow("법선 "+axis,number)
        self.section_position=ResultNumber();section_form.addRow("평면 위치",self.section_position)
        self.section_flip=QCheckBox("반대쪽 유지 · Flip");section_form.addRow(self.section_flip)
        self.section_slab=QCheckBox("두 평면 사이 · Slab");section_form.addRow(self.section_slab)
        self.section_width=ResultNumber(1);self.section_width.setMinimum(0);section_form.addRow("슬래브 폭",self.section_width)
        self.section_show_plane=QCheckBox("절단 평면 표시");self.section_show_plane.setChecked(True);section_form.addRow(self.section_show_plane)
        self.section_center_button=QPushButton("모델 중앙 / 기본 폭");section_form.addRow(self.section_center_button)
        section_apply=QPushButton("단면 표시 적용");section_form.addRow(section_apply)
        self.section_status=QLabel();self.section_status.setWordWrap(True);section_form.addRow(self.section_status)
        section_body.hide();self.section_enabled.toggled.connect(section_body.setVisible);self.section_enabled.toggled.connect(lambda:self.render_frame());form.addRow(self.section_enabled)
        self.section_center_button.clicked.connect(self._section_center);section_apply.clicked.connect(self.render_frame)
        self.section_slab.toggled.connect(lambda checked:self.section_flip.setEnabled(not checked))
        self.part_list=QListWidget();self.part_list.setMaximumHeight(110);form.addRow("표시 파트",self.part_list)
        parts_row=QWidget();parts_layout=QHBoxLayout(parts_row);parts_layout.setContentsMargins(0,0,0,0)
        self.show_parts=QPushButton("모두 표시");self.hide_parts=QPushButton("모두 숨김")
        parts_layout.addWidget(self.show_parts);parts_layout.addWidget(self.hide_parts);form.addRow(parts_row)
        self.activity=QComboBox();self.activity.addItem("제거 판정 없음",None);form.addRow("활성 요소 값 ≠ 0",self.activity)
        self.erosion=QComboBox()
        for label,key in (("제거 요소 숨김","hide"),("제거 요소 표시","show"),("제거 요소 반투명","ghost")):self.erosion.addItem(label,key)
        form.addRow("요소 제거",self.erosion);self.visibility_label=QLabel();self.visibility_label.setWordWrap(True);form.addRow(self.visibility_label)
        self.displacement=QComboBox();form.addRow("변위 벡터",self.displacement)
        self.declare_displacement=QCheckBox("선택 벡터를 전역 변위로 사용");form.addRow(self.declare_displacement)
        self.geometry=QComboBox();self.geometry.addItem("좌표 상태 미확인","unknown");self.geometry.addItem("원형 좌표","reference");self.geometry.addItem("이미 변형된 좌표","deformed");form.addRow("파일 좌표",self.geometry)
        self.geometry.activated.connect(lambda index:setattr(self,"_geometry_override",self.geometry.itemData(index)))
        self.warp=_number(0,0,1e8);self.warp.setSingleStep(1);form.addRow("변형 배율",self.warp)
        self.normalize_warp=QCheckBox("정규화 · 99% 변위 → 모델 크기의 5%");form.addRow(self.normalize_warp)
        self.auto_warp=QPushButton("정규화 1× 변형");form.addRow(self.auto_warp)
        axis_widget=QWidget();axis_layout=QHBoxLayout(axis_widget);axis_layout.setContentsMargins(0,0,0,0);self.warp_axes=[]
        for label in ("X","Y","Z"):
            check=QCheckBox(label);check.setChecked(True);axis_layout.addWidget(check);self.warp_axes.append(check)
        form.addRow("변형 방향",axis_widget)
        self.undeformed=QCheckBox("원형 윤곽선");form.addRow(self.undeformed)
        self.synthetic_steps=QSpinBox();self.synthetic_steps.setRange(2,100);self.synthetic_steps.setValue(10);form.addRow("정적/모드 프레임 수",self.synthetic_steps)
        self.synthetic_slider=QSlider(Qt.Orientation.Horizontal);self.synthetic_slider.setRange(0,9);form.addRow("정적/모드 변형 위치",self.synthetic_slider)
        self.synthetic_label=QLabel();self.synthetic_label.setWordWrap(True);form.addRow(self.synthetic_label)
        self.envelope_cases=QListWidget();self.envelope_cases.setMaximumHeight(100);form.addRow("정적 포락선 케이스",self.envelope_cases)
        self.envelope_absolute=QCheckBox("절댓값 최댓값");self.envelope_absolute.setChecked(True);form.addRow(self.envelope_absolute)
        self.envelope_button=QPushButton("선택 케이스 포락선 계산");form.addRow(self.envelope_button)
        apply=QPushButton("표시 적용");form.addRow(apply)
        fit=QPushButton("화면 맞춤");form.addRow(fit)
        self.probe=QCheckBox("클릭으로 선택값 확인");form.addRow(self.probe)
        probe_settings=QPushButton('절점/요소 Probe · Info…');form.addRow(probe_settings);probe_settings.clicked.connect(lambda:self.tabs.setCurrentWidget(self.probe_panel))
        isolation=QHBoxLayout();self.isolate_part=QPushButton('선택 파트 격리 / 해제');self.part_material=QPushButton('선택 파트 Material…');isolation.addWidget(self.isolate_part);isolation.addWidget(self.part_material);form.addRow(isolation)
        self.isolate_part.clicked.connect(self._isolate_selected_part);self.part_material.clicked.connect(self._open_part_material)
        save=QPushButton("현재 결과 PNG 저장…");form.addRow(save)
        for combo in (self.field,self.component,self.displacement,self.activity,self.geometry):
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon);combo.setMinimumContentsLength(10)
        self.rigid_visible=QCheckBox('강체 연결 · 1D 요소 표시');self.rigid_visible.setChecked(True);form.addRow(self.rigid_visible)
        self.rigid_status=QLabel();self.rigid_status.setWordWrap(True);form.addRow(self.rigid_status)
        scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setWidget(controls);scroll.setMinimumWidth(320);splitter.addWidget(scroll)
        self.vtk_widget=_vtk_interactor(tab);splitter.addWidget(self.vtk_widget);splitter.setSizes([340,780])
        self.renderer=vtk.vtkRenderer();self.renderer.SetBackground(.13,.15,.19)
        self.vtk_widget.GetRenderWindow().AddRenderer(self.renderer)
        self.vtk_widget.SetInteractorStyle(vtk.vtkInteractorStyleTrackballCamera())
        self.vtk_widget.Initialize()
        self.vtk_widget.GetRenderWindow().GetInteractor().AddObserver("LeftButtonPressEvent",self._pick)
        self.tabs.addTab(tab,"등고선 · 변형 · 애니메이션")
        self.open_frames_button.clicked.connect(self._choose_frames)
        self.open_op2_button.clicked.connect(self._choose_op2)
        self.previous.clicked.connect(lambda:self._step(-1))
        self.next.clicked.connect(self._advance);self.slider.valueChanged.connect(self.select_frame)
        self.play.toggled.connect(self._toggle_play);self.fps.valueChanged.connect(lambda:self.play_timer.setInterval(max(1,1000//self.fps.value())))
        self.field.currentIndexChanged.connect(self._components)
        self.component.currentIndexChanged.connect(lambda:self.render_frame())
        apply.clicked.connect(self.render_frame);fit.clicked.connect(self.fit);save.clicked.connect(self._save_frame)
        self.field_unit.editingFinished.connect(self._set_field_unit)
        self.edges.toggled.connect(lambda:self.render_frame())
        self.rigid_visible.toggled.connect(lambda:self.render_frame())
        self.part_list.itemChanged.connect(self._part_toggled)
        self.show_parts.clicked.connect(lambda:self.set_visibility(hidden_parts=[]))
        self.hide_parts.clicked.connect(lambda:self.set_visibility(hidden_parts=list(np.unique(self.frame.part_ids)) if self.frame is not None and self.frame.part_ids is not None else []))
        self.activity.activated.connect(lambda index:self._activity_changed())
        self.erosion.currentIndexChanged.connect(lambda:self.render_frame())
        self.nodal_average.toggled.connect(lambda:self.render_frame())
        self.threshold_enabled.toggled.connect(lambda:self.render_frame())
        self.threshold_outside.toggled.connect(lambda:self.render_frame())
        self.threshold_auto.clicked.connect(self._threshold_auto)
        self.envelope_button.clicked.connect(self._envelope)
        self.auto_warp.clicked.connect(self._auto_warp)
        self.synthetic_steps.valueChanged.connect(self._synthetic_steps_changed)
        self.synthetic_slider.valueChanged.connect(self._synthetic_pose)

    def _choose_frames(self):
        paths,_=QFileDialog.getOpenFileNames(self,"결과 프레임 선택","","결과 (*.vtu *.vtk *.vtkhdf *.op2 *A*);;모든 파일 (*)")
        if paths:self.load_frames(paths)

    def _choose_op2(self):
        path,_=QFileDialog.getOpenFileName(self,"Nastran OP2 선택","","OP2 (*.op2)")
        if not path:return
        geometry,_=QFileDialog.getOpenFileName(self,"대응 FEM/BDF 선택 — 취소하면 OP2 내장 형상 사용",str(Path(path).parent),"Nastran (*.fem *.bdf *.nas *.dat);;모든 파일 (*)")
        self.load_frames([path],geometry_path=geometry or None)

    def _submit(self,kind,work):
        self.live_results.follow.setChecked(False)
        self._generation+=1;generation=self._generation;self._loading=True
        job={"kind":kind,"done":threading.Event(),"cancel_requested":False,"error":None,"settled":False}
        self._load_jobs[generation]=job
        for old in list(self._load_jobs)[:-256]:
            if self._load_jobs[old]["done"].is_set():self._load_jobs.pop(old,None)
        self.status.setText("결과를 읽는 중입니다…")
        def run():
            try:answer=work();error=None
            except Exception as exc:answer=None;error=str(exc)
            job["error"]=error;job["done"].set()
            self._answers.put((generation,kind,answer,error))
        job["thread"]=threading.Thread(target=run,daemon=True)
        job["thread"].start()
        return generation

    def _poll(self):
        while not self._answers.empty():
            generation,kind,answer,error=self._answers.get()
            job=self._load_jobs.get(generation)
            if job is not None:job["settled"]=True
            if generation!=self._generation or self._closed:continue
            self._loading=False
            if error:self.status.setText(error);self.play.setChecked(False);continue
            if kind=="series":
                source,frame=answer;self._series_source=source;self.paths=[source.path]*len(source)
                self.slider.blockSignals(True);self.slider.setRange(0,len(source)-1);self.slider.setValue(0);self.slider.blockSignals(False)
                self.frame_index=0;self._cache[0]=frame;self._times[0]=frame.time;self.set_frame(frame,reset_camera=True)
                self.live_results.attach(source,pinned=source.path in self._expected_hashes)
            elif kind=="frame":
                self._cache[self.frame_index]=answer
                while len(self._cache)>3:self._cache.popitem(last=False)
                self._times[self.frame_index]=answer.time
                self.set_frame(answer,reset_camera=self.frame is None)
            elif kind=="envelope":
                frame,name=answer;self.set_frame(frame);self.field.setCurrentIndex(self.field.findData(name));self.render_frame()
                if not self._render_error:self.status.setText("선택한 정적 케이스의 포락선 · 원본 케이스 값은 유지됩니다.")
            elif kind=="strengths":
                frame,name,record=answer;self.set_frame(frame);self.field.setCurrentIndex(self.field.findData(name));self.render_frame()
                self.strengths_panel.last_record=record
                if not self._render_error:self.status.setText('허용강도 계산 결과 · 원본 응력값은 유지됩니다.');self.tabs.setCurrentIndex(0)
            elif kind=='spectral':
                frame,name,record=answer;self.set_frame(frame);self.field.setCurrentIndex(self.field.findData(name));self.render_frame();self.spectral_panel.accept_record(record)
            else:self.set_history(answer)

    def cancel_loading(self,generation):
        job=self._load_jobs.get(generation)
        if job is None or job["settled"]:return False
        job["cancel_requested"]=True
        if generation==self._generation:self._generation+=1;self._loading=False;self.play.setChecked(False)
        return True

    def load_frames(self,paths,*,expected_hashes=None,geometry_path=None,file_guard=None):
        self.live_results.reset();self._generation+=1;self._loading=False
        self.play.setChecked(False)
        self.paths=[str(Path(p).resolve()) for p in paths];self._cache.clear();self._times.clear();self.frame=None
        self._unit_overrides.clear();self._geometry_override=None
        self._hidden_parts.clear();self._alive_choice=None
        self._series_source=None
        self._section_initialized=False
        self.probe_panel.reset_source()
        self._expected_hashes={str(Path(p).resolve()):digest for p,digest in (expected_hashes or {}).items()}
        self.slider.blockSignals(True);self.slider.setRange(0,max(0,len(paths)-1));self.slider.setValue(0);self.slider.blockSignals(False)
        if len(self.paths)==1 and Path(self.paths[0]).suffix.lower() in {".op2",".vtkhdf"}:
            from ..reconstruction.results.op2 import OP2Source
            from ..reconstruction.results.vtk_formats import VTKSource
            path=self.paths[0];units=self.units();expected=self._expected_hashes.get(path)
            def load_op2():
                if Path(path).suffix.lower()=='.op2':source=OP2Source(path,geometry_path=geometry_path,units=units,file_guard=file_guard)
                else:
                    from ..reconstruction.results.animation_cache import AnimationCacheSource,is_animation_cache
                    source=AnimationCacheSource(path) if is_animation_cache(path) else VTKSource(path,units=units)
                source=self._check_receipt(source,expected)
                from ..reconstruction.results.animation_cache import AnimationCacheSource
                return source,source.frame(0,expected_sha256=expected) if isinstance(source,AnimationCacheSource) else source.frame(0)
            self._submit("series",load_op2)
        elif self.paths:self.select_frame(0)

    def select_frame(self,index):
        if not self.paths or not 0<=index<len(self.paths):return
        self.live_results.follow.setChecked(False)
        self.frame_index=index;self.slider.blockSignals(True);self.slider.setValue(index);self.slider.blockSignals(False)
        if index in self._cache:
            self._generation+=1;self._loading=False;self.set_frame(self._cache[index]);return
        path=self.paths[index];units=self.units();expected=self._expected_hashes.get(path)
        source=self._series_source
        def read_selected():
            from ..reconstruction.results.animation_cache import AnimationCacheSource
            if isinstance(source,AnimationCacheSource):return source.frame(index,expected_sha256=expected)
            return self._check_receipt(source.frame(index) if source else read_frame(path,units=units),expected)
        self._submit("frame",read_selected)

    @staticmethod
    def _check_receipt(result,expected):
        if expected is not None and result.provenance.sha256!=expected:raise ResultError("SOURCE_CHANGED","저장된 실행 이후 결과 파일이 변경되었습니다.")
        return result

    def set_frame(self,frame,reset_camera=False):
        old=self.field.currentData();old_displacement=self.displacement.currentData();self.frame=frame
        self.probe_panel.frame_changed(frame)
        self._synthetic_active=False;self._pose_factor=1.
        self.field.blockSignals(True);self.field.clear();self.field.addItem("형상만",None)
        for name,f in frame.fields.items():self.field.addItem(f"{name} · {'절점' if f.association=='node' else '요소'}",name)
        index=self.field.findData(old);self.field.setCurrentIndex(max(0,index));self.field.blockSignals(False)
        self.displacement.clear();self.displacement.addItem("없음",None)
        for name,f in frame.fields.items():
            if f.association=="node" and f.values.shape[1]==3:self.displacement.addItem(name,name)
        known=next((n for n,f in frame.fields.items() if f.quantity=="displacement"),None)
        choice=old_displacement if self.displacement.findData(old_displacement)>0 else known
        if choice:self.displacement.setCurrentIndex(self.displacement.findData(choice))
        old_vector=self.vector_field.currentData();self.vector_field.clear()
        for name,value in frame.fields.items():
            if value.association=="node" and value.values.shape[1]==3 and value.basis=="global" and value.value_form in {"real","imaginary"}:self.vector_field.addItem(name,name)
        self.vector_field.setCurrentIndex(max(0,self.vector_field.findData(old_vector)))
        self.geometry.setCurrentIndex(self.geometry.findData(self._geometry_override or frame.geometry_state))
        self._visibility_controls()
        self._envelope_case_controls()
        if not self._section_initialized:self._section_center(render=False);self._section_initialized=True
        mode=self._playback_mode();synthetic=mode in {"static","modal"}
        self.synthetic_steps.setEnabled(synthetic);self.synthetic_slider.setEnabled(synthetic)
        self.synthetic_label.setText("정적 변형 보간 · 물리 시간이 아닙니다." if mode=="static" else "모드의 양·음 방향 진동 · 물리 시간이 아닙니다." if mode=="modal" else "")
        self._components();self.render_frame(reset_camera=reset_camera)
        self._update_frame_label()
        if not self._render_error:
            note=f" · 비공간 요소 {len(frame.metadata.get('nonspatial_elements',{}))}개는 원본 결과 표에 보존" if frame.metadata.get("nonspatial_elements") else ""
            if frame.metadata.get("display_topology_notes"):note+=f" · 중간 절점 생략 요소 {len(frame.metadata['display_topology_notes'])}개는 제공 절점의 다각형으로 표시"
            if frame.element_id_coverage is not None and not frame.element_id_coverage.all():
                note+=f" · 원본 요소 ID {int(frame.element_id_coverage.sum()):,}개 · ID 없는 표시 셀 {int((~frame.element_id_coverage).sum()):,}개"
            self.status.setText(f"{len(frame.points):,} 절점 · {len(frame.cells):,} 요소 · {Path(frame.provenance.path).name}"+note)
        old_table=self.native_table_choice.currentData();self.native_table_choice.blockSignals(True);self.native_table_choice.clear()
        for name,table in frame.tables.items():self.native_table_choice.addItem(f"{name} · {len(table.values):,} rows",name)
        self.native_table_choice.setCurrentIndex(max(0,self.native_table_choice.findData(old_table)));self.native_table_choice.blockSignals(False);self._select_native_table()
        if self.curves:self.draw_history()
        self.strengths_panel.refresh()
        self.spectral_panel.refresh(frame)

    def _update_frame_label(self):
        frame=self.frame
        if frame is None:return
        t="시간 미상" if frame.time is None else f"t={frame.time:.7g} {frame.time_unit}"
        self.frame_label.setText(f"{self.frame_index+1}/{max(1,len(self.paths))} · {t}")
        if "op2" in frame.metadata:
            op2=frame.metadata["op2"];self.frame_label.setText(f"{self.frame_index+1}/{len(self.paths)} · Case {op2['subcase']} · {op2['step_kind']} {op2['step_value'] if op2['step_value'] is not None else ''}")

    def _visibility_controls(self):
        f=self.frame;old_part=self.part_list.currentItem().data(Qt.ItemDataRole.UserRole) if self.part_list.currentItem() is not None else None;self.part_list.blockSignals(True);self.part_list.clear()
        if f.part_ids is not None:
            names=f.metadata.get("part_names",{})
            for part,count in zip(*np.unique(f.part_ids,return_counts=True)):
                native=int(part);label=names.get(str(native),"");item=QListWidgetItem(f"{native} {label} · {count:,}")
                item.setData(Qt.ItemDataRole.UserRole,native);item.setCheckState(Qt.CheckState.Unchecked if native in self._hidden_parts else Qt.CheckState.Checked);self.part_list.addItem(item)
                if native==old_part:self.part_list.setCurrentItem(item)
        self.part_list.blockSignals(False)
        for widget in (self.part_list,self.show_parts,self.hide_parts):widget.setEnabled(f.part_ids is not None)
        self.activity.blockSignals(True);self.activity.clear();self.activity.addItem("제거 판정 없음",None)
        for name,field in f.fields.items():
            if field.association=="element" and field.values.shape[1]==1:self.activity.addItem(name,name)
        chosen=f.metadata.get("alive_field") if self._alive_choice is None else self._alive_choice
        self.activity.setCurrentIndex(max(0,self.activity.findData(chosen)));self.activity.blockSignals(False)

    def _part_toggled(self,item):
        part=item.data(Qt.ItemDataRole.UserRole)
        if item.checkState()==Qt.CheckState.Checked:self._hidden_parts.discard(part)
        else:self._hidden_parts.add(part)
        self.render_frame()

    def _activity_changed(self):self._alive_choice=self.activity.currentData() or "";self.render_frame()

    def _isolate_selected_part(self):
        item=self.part_list.currentItem()
        if self.frame is None or self.frame.part_ids is None or item is None:return
        part=int(item.data(Qt.ItemDataRole.UserRole));all_parts=set(map(int,np.unique(self.frame.part_ids)));isolation=all_parts-{part}
        self.set_visibility(hidden_parts=[] if self._hidden_parts==isolation else isolation)

    def _open_part_material(self):
        try:
            item=self.part_list.currentItem()
            if self.frame is None or item is None:raise ResultError('SELECTION','select a result PART/property row')
            part=int(item.data(Qt.ItemDataRole.UserRole));members=self.frame.metadata.get('element_material_ids',{})
            rows=np.flatnonzero(self.frame.part_ids==part);mids=set()
            if self.frame.element_ids is not None:
                for row in rows:mids.update(self.frame.element_material_ids(row))
            panel=self.strengths_panel;scope=f'material:{next(iter(mids))}' if len(mids)==1 else part
            index=panel.scope.findData(scope)
            if index<0:raise ResultError('MATERIAL','the selected native material scope is unavailable')
            panel.scope.setCurrentIndex(index);self.tabs.setCurrentWidget(panel)
            existing=next((record for record in panel.profiles if record['scope']==scope),None)
            if existing is not None:panel.apply_record(existing)
            if len(mids)!=1:self.status.setText('이 PART/property의 단일 material ID가 확인되지 않아 명시한 property 범위로 강도를 설정합니다.')
        except Exception as exc:self.status.setText(str(exc))

    def set_visibility(self,*,hidden_parts=None,erosion=None,alive_field=None):
        if self.frame is None:raise ResultError("FRAME","no result frame is loaded")
        parts=self._hidden_parts if hidden_parts is None else set(int(v) for v in hidden_parts)
        mode=self.erosion.currentData() if erosion is None else erosion
        field=self.activity.currentData() if alive_field is None else alive_field or None
        visibility(self.frame,hidden_parts=parts,erosion=mode,alive_field=field)
        self._hidden_parts=set(parts)
        if alive_field is not None:self._alive_choice=alive_field
        self._visibility_controls();self.erosion.blockSignals(True);self.erosion.setCurrentIndex(self.erosion.findData(mode));self.erosion.blockSignals(False);self.render_frame()
        if self._render_error:raise ResultError("VIEW","the requested visibility could not be rendered")

    @staticmethod
    def _extract_grid(grid,mask):
        if mask.all():return grid
        import vtk
        rows=np.flatnonzero(mask)
        extract=vtk.vtkExtractCells();extract.SetInputData(grid);extract.SetCellIds(rows,len(rows));extract.Update();return extract.GetOutput()

    def _components(self):
        old=self.component.currentData();self.component.blockSignals(True);self.component.clear()
        if self.frame is not None and self.field.currentData() is not None:
            f=self.frame.fields[self.field.currentData()]
            self.field.setToolTip(f.name)
            self.field_unit.setText(self._unit_overrides.get((f.association,f.name),"" if f.unit=="unknown" else f.unit))
            for i in range(f.values.shape[1]):self.component.addItem(f.components[i] if f.components else str(i),i)
            if f.values.shape[1]>1 and f.value_form in {"real","imaginary","component_magnitude","rms"}:self.component.addItem("크기","magnitude")
            if f.values.shape[1] in {6,9} and f.value_form in {"real","imaginary"}:
                self.component.addItem("Von Mises","von_mises");self.component.addItem("최대 주응력/주값","principal")
            index=self.component.findData(old);self.component.setCurrentIndex(max(0,index))
        self.component.blockSignals(False)
        self.render_frame()

    def _set_field_unit(self):
        if self.frame is not None and self.field.currentData() is not None:
            f=self.frame.fields[self.field.currentData()]
            self._unit_overrides[(f.association,f.name)]=self.field_unit.text().strip()
        self.render_frame()

    def _scalar_field(self,frame=None,*,name=None,component=None,average=True):
        frame=self.frame if frame is None else frame
        name=self.field.currentData() if name is None else name
        if name is None:raise ResultError("FIELD","등고선 값을 먼저 선택하세요.")
        field=frame.fields[name];component=self.component.currentData() if component is None else component
        if self.field_unit.text().strip():field=replace(field,unit=self.field_unit.text().strip())
        if component in {"von_mises","principal"}:
            if not field.components and self.tensor_layout.isChecked() and field.values.shape[1]==6:field=replace(field,components=("xx","yy","zz","xy","yz","zx"))
            if not field.components:raise ResultError("COMPONENTS","텐서 성분 순서를 확인하세요.")
            field=derived_tensor(field,component,engineering_shear=self.engineering.isChecked())
        else:
            scalar=field.scalar(component if component is not None else 0)
            label=str(component) if not isinstance(component,int) or not field.components else field.components[component]
            field=replace(field,name=f"{field.name} [{label}]" if field.values.shape[1]>1 else field.name,values=scalar,components=())
        if average and self.nodal_average.isChecked() and field.association=="element":field=nodal_average(frame,field)
        return field

    def _threshold_auto(self):
        try:
            field=self._scalar_field();values=field.scalar(0);values=values[np.isfinite(values)]
            if not len(values):raise ResultError("COVERAGE","선택 성분에 유효한 값이 없습니다.")
            self.threshold_low.setValue(float(values.min()));self.threshold_high.setValue(float(values.max()));self.render_frame()
        except Exception as exc:self.status.setText(str(exc))

    def _envelope_case_controls(self):
        source=self._series_source;descriptors=getattr(source,"descriptors",())
        previous={self.envelope_cases.item(i).data(Qt.ItemDataRole.UserRole):self.envelope_cases.item(i).checkState() for i in range(self.envelope_cases.count())}
        self.envelope_cases.clear()
        for index,descriptor in enumerate(descriptors):
            if descriptor.get("analysis_code")!=1:continue
            item=QListWidgetItem(f"Case {descriptor['subcase']}");item.setData(Qt.ItemDataRole.UserRole,index)
            item.setFlags(item.flags()|Qt.ItemFlag.ItemIsUserCheckable);item.setCheckState(previous.get(index,Qt.CheckState.Checked));self.envelope_cases.addItem(item)
        self.envelope_button.setEnabled(bool(self.envelope_cases.count()))

    def _envelope(self):
        try:
            if self._loading:raise ResultError("BUSY","결과를 읽는 중입니다.")
            indices=[self.envelope_cases.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.envelope_cases.count()) if self.envelope_cases.item(i).checkState()==Qt.CheckState.Checked]
            if not indices:raise ResultError("ENVELOPE","정적 케이스를 선택하세요.")
            source=self._series_source;name=self.field.currentData();component=self.component.currentData()
            if name is None:raise ResultError("FIELD","등고선 값을 먼저 선택하세요.")
            # Capture only plain values on the GUI thread. Reader workers never
            # access QWidget state or modify the displayed document.
            active_field=self.frame.fields[name]
            unit=self._unit_overrides.get((active_field.association,active_field.name),"")
            tensor_layout=self.tensor_layout.isChecked();engineering=self.engineering.isChecked();absolute=self.envelope_absolute.isChecked()
            def work():
                frames=[];fields=[]
                for index in indices:
                    frame=source.frame(index)
                    if frame.metadata.get("op2",{}).get("analysis_code")!=1:raise ResultError("ENVELOPE","only static cases can form this envelope")
                    if name not in frame.fields:raise ResultError("FIELD","selected result is missing from one case")
                    field=frame.fields[name]
                    if unit and field.unit=="unknown":field=replace(field,unit=unit)
                    if component in {"von_mises","principal"}:
                        if not field.components and tensor_layout and field.values.shape[1]==6:field=replace(field,components=("xx","yy","zz","xy","yz","zx"))
                        field=derived_tensor(field,component,engineering_shear=engineering)
                        if component=='principal':field=replace(field,values=field.scalar(0),components=('maximum',))
                    else:field=replace(field,values=field.scalar(component if component is not None else 0),components=())
                    frames.append(frame);fields.append(field)
                result=envelope(frames,fields,absolute=absolute);base=frames[0];values=dict(base.fields);values[result.name]=result
                metadata=dict(base.metadata);metadata["derived_envelope"]={"cases":indices,"absolute":absolute,"source_hashes":tuple(f.provenance.sha256 for f in frames)}
                return replace(base,fields=values,metadata=metadata),result.name
            self.play.setChecked(False);self._submit("envelope",work)
        except Exception as exc:self.status.setText(str(exc))

    def render_frame(self,*_,reset_camera=False):
        if self.frame is None:return
        self._render_error=None;self._rendered_frame=None;self._pick_actors=[]
        try:
            import vtk
            from vtk.util.numpy_support import numpy_to_vtk,numpy_to_vtkIdTypeArray
            f=self.frame;points=f.points
            hidden=self._hidden_parts&set(int(v) for v in np.unique(f.part_ids)) if f.part_ids is not None else set()
            masks=visibility(f,hidden_parts=hidden,erosion=self.erosion.currentData(),alive_field=self.activity.currentData())
            if not self.rigid_visible.isChecked():
                keep=~np.isin(f.cell_types,[3,21]);shown=masks.elements&keep;contour=masks.contour_elements&keep
                masks=replace(masks,elements=shown,nodes=nodes_of_cells(f,shown),contour_elements=contour,contour_nodes=nodes_of_cells(f,contour),ghost_elements=masks.ghost_elements&keep)
            display_field=self._scalar_field(f) if self.field.currentData() is not None else None
            if self.threshold_enabled.isChecked():
                if display_field is None:raise ResultError("FIELD","임계값에 사용할 등고선을 선택하세요.")
                keep=threshold_cells(f,display_field.scalar(0),display_field.association,self.threshold_low.value(),self.threshold_high.value(),outside=self.threshold_outside.isChecked())
                shown=masks.elements&keep;contour=masks.contour_elements&keep
                masks=replace(masks,elements=shown,nodes=nodes_of_cells(f,shown),contour_elements=contour,contour_nodes=nodes_of_cells(f,contour),ghost_elements=masks.ghost_elements&keep)
            self.visible_element_mask=masks.elements;self.visible_node_mask=masks.nodes
            self.visibility_label.setText(f"표시 {int(masks.elements.sum()):,}/{len(f.cells):,} · 제거 {masks.eroded_count:,} · 판정 미상 {masks.activity_unknown_count:,}")
            if self.warp.value()!=0:
                displacement=self.displacement.currentData()
                if displacement is None:raise ResultError("DISPLACEMENT","변위 벡터를 선택하세요.")
                if self.declare_displacement.isChecked():
                    fields=dict(f.fields);fields[displacement]=replace(fields[displacement],quantity="displacement",basis="global",unit=self.length_unit.currentText())
                    f=replace(f,fields=fields,length_unit=self.length_unit.currentText(),geometry_state=self.geometry.currentData())
                vectors=f.fields[displacement].values.copy()
                for axis,check in enumerate(self.warp_axes):
                    if not check.isChecked():vectors[:,axis]=0
                # Recover reference coordinates using the full native vector
                # before restricting displayed directions.
                reference=f.coordinates(displacement,0)
                factor=self.warp.value()*(deformation_auto_scale(reference,vectors) if self.normalize_warp.isChecked() else 1.)*self._pose_factor
                points=reference+factor*vectors
            grid=vtk.vtkUnstructuredGrid();p=vtk.vtkPoints();p.SetData(numpy_to_vtk(points,deep=True));grid.SetPoints(p)
            offsets=np.r_[0,np.cumsum([len(c) for c in f.cells],dtype=np.int64)]
            flat=np.fromiter((i for cell in f.cells for i in cell),dtype=np.int64)
            cells=vtk.vtkCellArray();cells.SetData(numpy_to_vtkIdTypeArray(offsets,deep=True),numpy_to_vtkIdTypeArray(flat,deep=True))
            grid.SetCells(numpy_to_vtk(f.cell_types,deep=True),cells)
            original_nodes=numpy_to_vtkIdTypeArray(np.arange(len(points),dtype=np.int64),deep=True);original_nodes.SetName("__replica_node_row");grid.GetPointData().AddArray(original_nodes)
            original_cells=numpy_to_vtkIdTypeArray(np.arange(len(f.cells),dtype=np.int64),deep=True);original_cells.SetName("__replica_cell_row");grid.GetCellData().AddArray(original_cells)
            planes=[];section=None
            before_section_masks=masks
            if self.section_enabled.isChecked():
                section=self._section();planes=section.vtk_planes()
                retained=rendered_cell_mask(self._extract_grid(grid,masks.elements),planes,len(f.cells))
                shown=masks.elements&retained;contour=masks.contour_elements&retained;kept_nodes=section.keeps(points)
                masks=replace(masks,elements=shown,nodes=nodes_of_cells(f,shown)&kept_nodes,contour_elements=contour,contour_nodes=nodes_of_cells(f,contour),ghost_elements=masks.ghost_elements&retained)
                self.visible_element_mask=masks.elements;self.visible_node_mask=masks.nodes
                self.section_status.setText(f"좌표 단위 {f.length_unit} · 유지 요소 {int(shown.sum())}/{len(f.cells)} · 변형된 형상에 고정 공간 평면 적용")
            mapper=vtk.vtkDataSetMapper();mapper.SetInputData(grid);name=self.field.currentData();title=""
            for plane in planes:mapper.AddClippingPlane(plane)
            if name is None:mapper.ScalarVisibilityOff()
            else:
                field=display_field;scalar=field.scalar(0)
                scalar_scope=masks.contour_nodes if field.association=="node" else masks.contour_elements
                finite=scalar[np.isfinite(scalar)&scalar_scope]
                if not len(finite) and scalar_scope.any():raise ResultError("COVERAGE","선택 성분에 유효한 값이 없습니다.")
                if not len(finite):finite=np.array([0.,1.])
                lo,hi=(float(finite.min()),float(finite.max())) if self.auto_range.isChecked() else (self.clim_low.value(),self.clim_high.value())
                if lo==hi and self.auto_range.isChecked():lo-=max(1,abs(lo))*1e-6;hi+=max(1,abs(hi))*1e-6
                if lo>=hi:raise ResultError("RANGE","색상 최솟값이 최댓값보다 작아야 합니다.")
                array=numpy_to_vtk(scalar,deep=True);array.SetName("result")
                if field.association=="node":grid.GetPointData().SetScalars(array);mapper.SetScalarModeToUsePointData()
                else:grid.GetCellData().SetScalars(array);mapper.SetScalarModeToUseCellData()
                lut=vtk.vtkLookupTable();lut.SetHueRange(.667,0);lut.SetNanColor(.55,.55,.55,1);lut.SetRange(lo,hi);lut.Build()
                mapper.SetLookupTable(lut);mapper.SetScalarRange(lo,hi)
                title="\n".join(textwrap.wrap(field.name.rsplit(' · ',1)[-1],24))+f"\n[{field.unit}]"
                if not scalar_scope.any():title=""
            mapper.SetInputData(self._extract_grid(grid,masks.contour_elements))
            actor=vtk.vtkActor();actor.SetMapper(mapper);actor.GetProperty().SetColor(.72,.78,.86);actor.GetProperty().SetEdgeVisibility(self.edges.isChecked())
            vector_props=self._vector_props(f,points,masks,section) if self.vector_enabled.isChecked() else []
            model_context=not self.vector_enabled.isChecked() or self.vector_context.isChecked()
            self.renderer.RemoveAllViewProps()
            if model_context:self.renderer.AddActor(actor)
            if model_context and self.undeformed.isChecked() and self.displacement.currentData() is not None:
                reference=f.coordinates(self.displacement.currentData(),0)
                reference_grid=vtk.vtkUnstructuredGrid();reference_grid.DeepCopy(grid)
                reference_points=vtk.vtkPoints();reference_points.SetData(numpy_to_vtk(reference,deep=True));reference_grid.SetPoints(reference_points)
                outline_mapper=vtk.vtkDataSetMapper();outline_mapper.SetInputData(self._extract_grid(reference_grid,before_section_masks.elements));outline_mapper.ScalarVisibilityOff()
                for plane in planes:outline_mapper.AddClippingPlane(plane)
                outline=vtk.vtkActor();outline.SetMapper(outline_mapper);outline.GetProperty().SetRepresentationToWireframe();outline.GetProperty().SetColor(.5,.5,.5);outline.GetProperty().SetOpacity(.4);self.renderer.AddActor(outline)
            if model_context and masks.ghost_elements.any():
                ghost_mapper=vtk.vtkDataSetMapper();ghost_mapper.SetInputData(self._extract_grid(grid,masks.ghost_elements));ghost_mapper.ScalarVisibilityOff()
                for plane in planes:ghost_mapper.AddClippingPlane(plane)
                ghost=vtk.vtkActor();ghost.SetMapper(ghost_mapper);ghost.GetProperty().SetColor(.65,.65,.68);ghost.GetProperty().SetOpacity(.2);ghost.GetProperty().SetEdgeVisibility(self.edges.isChecked());self.renderer.AddActor(ghost)
            if title and model_context:
                legend=vtk.vtkScalarBarActor();legend.SetLookupTable(mapper.GetLookupTable());legend.SetTitle(title);legend.SetNumberOfLabels(5)
                for text in (legend.GetTitleTextProperty(),legend.GetLabelTextProperty()):text.SetItalic(False);text.SetShadow(False);text.SetBold(False)
                legend.SetWidth(.16);legend.SetHeight(.65);legend.SetPosition(.82,.16);self.renderer.AddViewProp(legend)
            for prop in vector_props:self.renderer.AddViewProp(prop)
            if section is not None and self.section_show_plane.isChecked():
                for prop in self._section_plane_props(section,points):self.renderer.AddViewProp(prop)
            self._rigid_actor=None
            from ..reconstruction.results.rigids import rigid_links
            links=rigid_links(f,points,visible_nodes=masks.nodes) if self.rigid_visible.isChecked() else None
            diagnostics=list(f.metadata.get('rigid_diagnostics',())) if links is None else list(links.diagnostics)
            if links is not None and len(links.edges):
                poly=vtk.vtkPolyData();locations=vtk.vtkPoints();locations.SetData(numpy_to_vtk(links.points,deep=True));poly.SetPoints(locations)
                lines=vtk.vtkCellArray();lines.SetData(numpy_to_vtkIdTypeArray(np.arange(0,2*len(links.edges)+1,2,dtype=np.int64),deep=True),numpy_to_vtkIdTypeArray(links.edges.reshape(-1),deep=True));poly.SetLines(lines)
                rigid_mapper=vtk.vtkPolyDataMapper();rigid_mapper.SetInputData(poly);rigid_mapper.ScalarVisibilityOff()
                for plane in planes:rigid_mapper.AddClippingPlane(plane)
                if display_field is not None and display_field.association=='node':
                    values=numpy_to_vtk(display_field.scalar(0)[links.node_rows],deep=True);values.SetName('result');poly.GetPointData().SetScalars(values);rigid_mapper.SetLookupTable(mapper.GetLookupTable());rigid_mapper.SetScalarRange(mapper.GetScalarRange());rigid_mapper.ScalarVisibilityOn()
                rigid_actor=vtk.vtkActor();rigid_actor.SetMapper(rigid_mapper);rigid_actor.GetProperty().SetColor(.85,.1,.1);rigid_actor.GetProperty().SetLineWidth(1.5);rigid_actor.PickableOff();self.renderer.AddActor(rigid_actor);self._rigid_actor=rigid_actor
            self._rigid_links=links
            self.rigid_status.setText(f"Native 1D {int(np.isin(f.cell_types,[3,21]).sum())} · constraint links {0 if links is None else len(links.edges)}"+('\n'+'\n'.join(diagnostics) if diagnostics else ''))
            self._grid=grid
            self._pick_actors=[actor] if model_context else []
            if model_context and masks.ghost_elements.any():self._pick_actors.append(ghost)
            if hasattr(self,'probe_panel'):
                for prop in self.probe_panel.render_props(points,masks,display_field):self.renderer.AddViewProp(prop)
            if not hasattr(self,"_camera_ready"):
                camera=self.renderer.GetActiveCamera();camera.SetPosition(1,-1,1);camera.SetFocalPoint(0,0,0);camera.SetViewUp(0,0,1)
            if reset_camera or not hasattr(self,"_camera_ready"):self.renderer.ResetCamera();self._camera_ready=True
            self.vtk_widget.GetRenderWindow().Render()
            self.vtk_widget.update();self._rendered_frame=self.frame
        except Exception as exc:self._render_error=str(exc);self._pick_actors=[];self.status.setText(str(exc))

    def _vector_props(self,frame,points,masks,section=None):
        import vtk
        from vtk.util.numpy_support import numpy_to_vtk,numpy_to_vtkIdTypeArray
        name=self.vector_field.currentData()
        if name is None:raise ResultError("VECTOR","전역 좌표계의 절점 벡터가 없습니다.")
        field=frame.fields[name];visible=masks.contour_nodes if section is None else masks.contour_nodes&section.keeps(points)
        layers,metadata=vector_layers(frame,field,visible,axes=tuple(check.isChecked() for check in self.vector_axes),resultant=self.vector_resultant.isChecked(),uniform=self.vector_uniform.isChecked(),scale=self.vector_scale.value())
        self._vector_layers=layers;self._vector_metadata=metadata;props=[];labels=[];legend_lut=None
        for layer in layers:
            if not len(layer.rows):continue
            poly=vtk.vtkPolyData();locations=vtk.vtkPoints();locations.SetData(numpy_to_vtk(points[layer.rows],deep=True));poly.SetPoints(locations)
            direction=numpy_to_vtk(layer.directions,deep=True);direction.SetName("vector_direction");poly.GetPointData().AddArray(direction)
            values=numpy_to_vtk(layer.magnitudes,deep=True);values.SetName("vector_magnitude");poly.GetPointData().AddArray(values)
            rows=numpy_to_vtkIdTypeArray(layer.rows,deep=True);rows.SetName("__replica_node_row");poly.GetPointData().AddArray(rows)
            arrow=vtk.vtkArrowSource();mapper=vtk.vtkGlyph3DMapper();mapper.SetInputData(poly);mapper.SetSourceConnection(arrow.GetOutputPort());mapper.SetOrientationArray("vector_direction");mapper.SetOrientationModeToDirection();mapper.SetScaleArray("vector_direction");mapper.SetScaleModeToScaleByMagnitude();mapper.SetScaleFactor(1.)
            if section is not None:
                for plane in section.vtk_planes():mapper.AddClippingPlane(plane)
            actor=vtk.vtkActor();actor.SetMapper(mapper)
            if layer.color is not None:mapper.ScalarVisibilityOff();actor.GetProperty().SetColor(*layer.color)
            else:
                lo,hi=float(layer.magnitudes.min()),float(layer.magnitudes.max())
                if lo==hi:lo=0.;hi=hi or 1.
                lut=vtk.vtkLookupTable();lut.SetHueRange(.667,0);lut.SetRange(lo,hi);lut.Build()
                mapper.SetScalarModeToUsePointFieldData();mapper.SelectColorArray("vector_magnitude");mapper.SetLookupTable(lut);mapper.SetScalarRange(lo,hi);legend_lut=lut
            props.append(actor)
            if self.vector_labels.isChecked():
                for index in np.argsort(-layer.magnitudes,kind="stable")[:self.vector_label_count.value()]:labels.append((layer.magnitudes[index],int(layer.rows[index]),points[layer.rows[index]]+layer.directions[index],layer.label))
        if legend_lut is not None:
            legend=vtk.vtkScalarBarActor();legend.SetLookupTable(legend_lut);legend.SetTitle("Vector magnitude\n["+field.unit+"]");legend.SetNumberOfLabels(5);legend.SetWidth(.15);legend.SetHeight(.45);legend.SetPosition(.02,.05);props.append(legend)
        for value,row,point,component in sorted(labels,key=lambda item:-item[0])[:self.vector_label_count.value()]:
            if section is not None and not section.keeps([point])[0]:continue
            label=vtk.vtkBillboardTextActor3D();native=str(int(frame.node_ids[row])) if frame.node_ids is not None else "ID ?"
            label.SetInput(f"{native}: {value:.4g}"+(f" |{component}|" if component!="resultant" else ""));label.SetPosition(point);label.GetTextProperty().SetFontSize(self.vector_font_size.value());label.GetTextProperty().SetColor(1,1,1);props.append(label)
        cap="동일 길이" if self.vector_uniform.isChecked() else f"길이만 {metadata['visual_cap_magnitude']:.5g}에서 제한"
        self.vector_status.setText(f"길이 기준 {metadata['reference_magnitude']:.5g} [{field.unit}] · {cap}\n값 미상 {metadata['missing_count']} · 색상/숫자는 원래 크기")
        return props

    def _section(self):
        axis=self.section_axis.currentIndex();normal=tuple(number.value() for number in self.section_normal) if axis==3 else tuple(float(index==axis) for index in range(3))
        return Section(normal,self.section_position.value(),self.section_width.value() if self.section_slab.isChecked() else None,self.section_flip.isChecked())

    def _section_center(self,*_,render=True):
        if self.frame is None:return
        try:
            section=self._section();normal=normalized_direction(section.normal)
            if normal is None:raise ResultError("SECTION","0이 아닌 법선을 입력하세요.")
            points=self.frame.points;center=(points.min(axis=0)+points.max(axis=0))/2
            self.section_position.setValue(float(center@normal));self.section_width.setValue(.1*float(np.linalg.norm(np.ptp(points,axis=0))))
            if render:self.render_frame()
        except Exception as exc:self.status.setText(str(exc))

    @staticmethod
    def _section_plane_props(section,points):
        import vtk
        center=(points.min(axis=0)+points.max(axis=0))/2;size=float(np.linalg.norm(np.ptp(points,axis=0))) or 1.;props=[]
        for origin,normal in section.planes():
            middle=center+np.dot(origin-center,normal)*normal;axis=np.eye(3)[np.argmin(np.abs(normal))];u=np.cross(normal,axis);u/=np.linalg.norm(u);v=np.cross(normal,u)
            plane=vtk.vtkPlaneSource();plane.SetOrigin(middle-size*.6*(u+v));plane.SetPoint1(middle+size*.6*(u-v));plane.SetPoint2(middle+size*.6*(-u+v))
            mapper=vtk.vtkPolyDataMapper();mapper.SetInputConnection(plane.GetOutputPort());actor=vtk.vtkActor();actor.SetMapper(mapper);actor.GetProperty().SetColor(1,.8,.2);actor.GetProperty().SetOpacity(.12);actor.PickableOff();actor.UseBoundsOff();props.append(actor)
        return props

    def fit(self):
        self.renderer.ResetCamera();self.vtk_widget.GetRenderWindow().Render()

    def _playback_mode(self):
        if self.frame is None:return "none"
        if "derived_envelope" in self.frame.metadata:return "envelope"
        code=self.frame.metadata.get("op2",{}).get("analysis_code")
        if code==1:return "static"
        if code==2:return "modal"
        if self.frame.time is not None:return "transient"
        return "none"

    def _auto_warp(self):
        self.normalize_warp.setChecked(True);self.warp.setValue(1);self.render_frame()

    def _synthetic_steps_changed(self,steps):
        self.synthetic_slider.setRange(0,steps-1)
        if self._synthetic_active:self._synthetic_pose(self.synthetic_slider.value())

    def _synthetic_pose(self,index):
        mode=self._playback_mode()
        if mode not in {"static","modal"}:return
        self._pose_factor=fraction(mode,index,self.synthetic_steps.value());self._synthetic_active=True
        if self.warp.value()==0:self.normalize_warp.setChecked(True);self.warp.setValue(1)
        self.synthetic_label.setText(f"{index+1}/{self.synthetic_steps.value()} · 변형 계수 {self._pose_factor:.5g} · 물리 시간 아님")
        self.render_frame()

    def _step(self,direction):
        if self._loading:return
        mode=self._playback_mode()
        if mode in {"static","modal"}:
            self.synthetic_slider.setValue(max(0,min(self.synthetic_slider.maximum(),self.synthetic_slider.value()+direction)))
        elif self.paths:self.select_frame(max(0,min(len(self.paths)-1,self.frame_index+direction)))

    def _advance(self):
        if self._loading:return
        direction=-1 if self.reverse.isChecked() else 1;mode=self._playback_mode()
        synthetic=mode in {"static","modal"}
        current=self.synthetic_slider.value() if synthetic else self.frame_index
        maximum=self.synthetic_slider.maximum() if synthetic else len(self.paths)-1
        if maximum<0:return
        target=current+direction
        if not 0<=target<=maximum:
            if not self.loop.isChecked():self.play.setChecked(False);return
            target=maximum if direction<0 else 0
        if synthetic:
            self.synthetic_slider.setValue(target)
        else:self.select_frame(target)

    def _toggle_play(self,enabled):
        if enabled:self.live_results.follow.setChecked(False)
        self.play.setText("일시정지" if enabled else "재생")
        if not enabled:self.play_timer.stop();return
        mode=self._playback_mode()
        if mode not in {"static","modal","transient"}:
            self.status.setText("이 결과에는 재생할 물리 프레임 또는 정적/모드 변위가 없습니다.");self.play.setChecked(False);return
        if mode in {"static","modal"}:
            if self.displacement.currentData() is None:self.status.setText("변위 벡터를 선택하세요.");self.play.setChecked(False);return
            index=self.synthetic_slider.maximum() if self.reverse.isChecked() else 0
            self.synthetic_slider.blockSignals(True);self.synthetic_slider.setValue(index);self.synthetic_slider.blockSignals(False);self._synthetic_pose(index)
            if self._render_error:self.play.setChecked(False);return
        elif self.paths:
            if not self.reverse.isChecked() and self.frame_index==len(self.paths)-1:self.select_frame(0)
            elif self.reverse.isChecked() and self.frame_index==0:self.select_frame(len(self.paths)-1)
        self.play_timer.start(max(1,1000//self.fps.value()))

    def _pick(self,interactor,event):
        if not self.probe.isChecked() or self.frame is None or getattr(self,"_rendered_frame",None) is not self.frame or self._render_error:return
        import vtk
        kind=self.probe_panel.mode.currentData();x,y=interactor.GetEventPosition();picker=vtk.vtkPointPicker() if kind=='node' else vtk.vtkCellPicker();picker.SetTolerance(.015)
        picker.PickFromListOn()
        for actor in getattr(self,'_pick_actors',()):picker.AddPickList(actor)
        picker.Pick(x,y,0,self.renderer)
        index=picker.GetPointId() if kind=='node' else picker.GetCellId()
        dataset=picker.GetDataSet()
        if index>=0 and dataset is not None:
            original=dataset.GetPointData().GetArray("__replica_node_row") if kind=='node' else dataset.GetCellData().GetArray('__replica_cell_row')
            if original is None or index>=original.GetNumberOfTuples():return
            picked_index=index;index=int(original.GetValue(index))
            # Section clipping creates new intersection vertices and interpolates
            # point attributes. Those points are not native result nodes.
            if kind=='node' and (index<0 or index>=len(self.frame.points) or not np.array_equal(dataset.GetPoint(picked_index),self._grid.GetPoint(index))):return
        else:return
        count=len(self.frame.points) if kind=='node' else len(self.frame.cells)
        if 0<=index<count:
            if kind=='node' and self.section_enabled.isChecked() and hasattr(self,"_grid") and not self._section().keeps([self._grid.GetPoint(index)])[0]:return
            self.probe_panel.add(kind,row=index)
            ids=self.frame.node_ids if kind=='node' else self.frame.element_ids
            identifier=(None if ids is None else int(ids[index])) if kind=='node' else self.frame.native_element_id(index)
            self.status.setText(f"{kind} {identifier if identifier is not None else 'ID 미상'} · 실제 결과 행 {index}")
            if identifier is not None:
                for i,c in enumerate(self.curves):
                    if c.entity_kind==kind and c.entity_id==identifier:self.curve_list.item(i).setCheckState(Qt.CheckState.Checked)

    def _save_frame(self):
        path,_=QFileDialog.getSaveFileName(self,"결과 이미지 저장","result.png","PNG (*.png)")
        if path:self.save_frame_png(path)

    def save_frame_png(self,path):
        import vtk
        capture=vtk.vtkWindowToImageFilter();capture.SetInput(self.vtk_widget.GetRenderWindow());capture.Update()
        writer=vtk.vtkPNGWriter();writer.SetFileName(str(path));writer.SetInputConnection(capture.GetOutputPort());writer.Write()

    def _build_history(self):
        from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg,NavigationToolbar2QT
        from matplotlib.figure import Figure
        tab=QWidget();outer=QVBoxLayout(tab);row=QHBoxLayout()
        self.open_history_button=QPushButton("시간이력 열기…");row.addWidget(self.open_history_button)
        self.filter=QLineEdit();self.filter.setPlaceholderText("곡선 이름 검색");row.addWidget(self.filter,1)
        self.csv_button=QPushButton("표시 곡선 CSV…");row.addWidget(self.csv_button)
        copy=QPushButton("그래프 복사");row.addWidget(copy);outer.addLayout(row)
        split=QSplitter();outer.addWidget(split,1)
        controls=QWidget();left=QVBoxLayout(controls)
        self.curve_list=QListWidget();self.curve_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection);left.addWidget(self.curve_list,1)
        form=QFormLayout();left.addLayout(form)
        self.math=QComboBox();self.math.addItems(["미분","적분","힘/모멘트로 변환","합","차","평균","곱","비","크기","배율/이동","단위 변환","최솟값 포락선","최댓값 포락선"]);form.addRow("선택 곡선 계산",self.math)
        self.scale=_number(1);self.offset=_number();form.addRow("배율",self.scale);form.addRow("이동",self.offset)
        self.unit_controls=QWidget();unit_form=QFormLayout(self.unit_controls);unit_form.setContentsMargins(0,0,0,0)
        self.new_value_unit=QLineEdit();self.new_time_unit=QLineEdit();self.time_factor=_number(1,1e-12,1e12);self.time_factor.setDecimals(12)
        unit_form.addRow("변환 후 값 단위",self.new_value_unit);unit_form.addRow("시간 변환 배율",self.time_factor);unit_form.addRow("변환 후 시간 단위",self.new_time_unit)
        form.addRow(self.unit_controls);self.unit_controls.hide();self.math.currentIndexChanged.connect(lambda index:self.unit_controls.setVisible(index==10))
        self.math_button=QPushButton("계산 곡선 추가");form.addRow(self.math_button)
        remove=QPushButton("선택 곡선 제거");form.addRow(remove)
        self.x_curve=QComboBox();self.x_curve.addItem("시간",None);form.addRow("X축",self.x_curve)
        self.x_log=QCheckBox("X 로그");self.y_log=QCheckBox("Y 로그");form.addRow(self.x_log,self.y_log)
        self.legend=QCheckBox("범례");self.legend.setChecked(True);form.addRow(self.legend)
        self.plot_title=QLineEdit("Time history");form.addRow("그래프 제목",self.plot_title)
        self.two_cursors=QCheckBox("두 지점 차이 확인");form.addRow(self.two_cursors)
        split.addWidget(controls)
        plot=QWidget();right=QVBoxLayout(plot)
        self.figure=Figure(figsize=(7,4),tight_layout=True);self.canvas=FigureCanvasQTAgg(self.figure);self.axes=self.figure.add_subplot(111)
        self.toolbar=NavigationToolbar2QT(self.canvas,self);right.addWidget(self.toolbar);right.addWidget(self.canvas,1)
        from .reconstruction_history_plot import HistoryPlotControls
        self.history_controls=HistoryPlotControls(self);right.addWidget(self.history_controls)
        self.statistics_table=QTableWidget(0,6);self.statistics_table.setHorizontalHeaderLabels(["곡선","최솟값","최댓값","평균","RMS","최대 시각"]);self.statistics_table.setMaximumHeight(160);right.addWidget(self.statistics_table)
        self.statistics_table.setColumnWidth(0,210)
        stats_copy=QPushButton("통계 복사");right.addWidget(stats_copy);split.addWidget(plot);split.setSizes([300,820])
        self.tabs.addTab(tab,"시간이력 · 곡선 계산")
        self.open_history_button.clicked.connect(self._choose_history)
        self.curve_list.itemChanged.connect(lambda:self.draw_history());self.filter.textChanged.connect(self._filter)
        self.math_button.clicked.connect(self.apply_math);remove.clicked.connect(self.remove_curves)
        for widget in (self.x_log,self.y_log,self.legend):widget.toggled.connect(lambda:self.draw_history())
        self.x_curve.currentIndexChanged.connect(lambda:self.history_controls.clear_probes(preserve_view=False));self.plot_title.editingFinished.connect(self.draw_history)
        self.csv_button.clicked.connect(self._export_history);copy.clicked.connect(lambda:QApplication.clipboard().setPixmap(self.canvas.grab()))
        stats_copy.clicked.connect(self._copy_statistics);self.canvas.mpl_connect("button_press_event",self._plot_click)

    def _build_native_tables(self):
        tab=QWidget();layout=QVBoxLayout(tab)
        self.native_table_choice=QComboBox();layout.addWidget(self.native_table_choice)
        label=QLabel("원본 결과 행과 ID를 그대로 표시합니다. SPOINT, 비공간 요소, 적분점, 층, 합계 행을 표시 형상에 억지로 대응하지 않습니다.");label.setWordWrap(True);layout.addWidget(label)
        self.native_table_model=NativeResultTableModel(self);self.native_table_view=QTableView();self.native_table_view.setModel(self.native_table_model)
        self.native_table_view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows);self.native_table_view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection);layout.addWidget(self.native_table_view,1)
        copy=QPushButton("선택 행 복사");copy.clicked.connect(self._copy_native_rows);layout.addWidget(copy)
        self.native_table_choice.currentIndexChanged.connect(self._select_native_table);self.tabs.addTab(tab,"원본 결과 표")

    def _select_native_table(self):
        name=self.native_table_choice.currentData();table=self.frame.tables.get(name) if self.frame is not None else None
        self.native_table_model.set_table(table)

    def _copy_native_rows(self):
        model=self.native_table_model;rows=sorted(i.row() for i in self.native_table_view.selectionModel().selectedRows())
        if not rows:return
        columns=range(model.columnCount());lines=["\t".join(model.headerData(c,Qt.Orientation.Horizontal) for c in columns)]
        lines.extend("\t".join(model.data(model.index(r,c)) for c in columns) for r in rows)
        QApplication.clipboard().setText("\n".join(lines))

    def _choose_history(self):
        paths,_=QFileDialog.getOpenFileNames(self,"시간이력 선택","","Radioss 시간이력 (*T*);;모든 파일 (*)")
        if paths:self.load_history_files(sorted(paths))

    def load_history(self,path,*,expected_sha256=None):
        self.play.setChecked(False)
        units=self.units();self._submit("history",lambda:self._check_receipt(read_history(path,units=units),expected_sha256))

    def load_history_files(self,paths,*,expected_hashes=None):
        self.play.setChecked(False);units=self.units();paths=tuple(paths)
        self._submit("history",lambda:read_history_series(paths,units=units,expected_hashes=expected_hashes))

    def set_history(self,dataset):
        self.history_controls.probes.clear();self.history_controls._annotations=[];self.history_controls.x_range.clear();self.history_controls.y_range.clear();self._cursor=[]
        self._history_plot_data=[];self._history_probe_rows={};self.axes.clear();self.canvas.draw_idle();self.statistics_table.setRowCount(0)
        self.curves=list(dataset.curves);self.curve_list.blockSignals(True);self.curve_list.clear()
        for i,c in enumerate(self.curves):self._add_curve_item(c,checked=i<3)
        self.curve_list.blockSignals(False);self._x_choices();drawn=self.draw_history();self.tabs.setCurrentIndex(1)
        count=dataset.metadata.get("segment_count",1)
        if drawn:self.status.setText(f"{len(self.curves)} 곡선 · {len(self.curves[0].time) if self.curves else 0} 시각 · {count}개 파일 · {Path(dataset.provenance.path).name}")

    def _add_curve_item(self,curve,checked=True):
        item=QListWidgetItem(curve.display_name);item.setFlags(item.flags()|Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked);self.curve_list.addItem(item)

    def _x_choices(self):
        if self.x_curve.currentData() is not None:self.history_controls.probes.clear()
        self.x_curve.blockSignals(True);self.x_curve.clear();self.x_curve.addItem("시간",None)
        for i,c in enumerate(self.curves):self.x_curve.addItem(c.display_name,i)
        self.x_curve.blockSignals(False)

    def _filter(self,text):
        for i,c in enumerate(self.curves):self.curve_list.item(i).setHidden(text.casefold() not in c.display_name.casefold())

    def checked_curves(self):
        return [c for i,c in enumerate(self.curves) if self.curve_list.item(i).checkState()==Qt.CheckState.Checked]

    def draw_history(self,*,preserve_view=False,view_limits=None):
        try:
            curves=self.checked_curves();x_index=self.x_curve.currentData();ranges=self.history_controls.ranges();plotted=[];probe_rows={}
            if view_limits is not None:ranges=view_limits
            elif preserve_view:ranges=(self.axes.get_xlim(),self.axes.get_ylim())
            if x_index is None and len({c.time_unit for c in curves})>1:raise ResultError("UNITS","같은 시간 단위로 변환한 곡선을 선택하세요.")
            for c in curves:
                if x_index is None:
                    x,y=c.time,c.values;rows=np.arange(len(x),dtype=np.int64);probe_rows[id(c)]=(rows,rows,None)
                else:
                    x_source=self.curves[x_index];paired=xy(x_source,c);x,y=paired["x"],paired["y"]
                    # The drawn XY polyline can include aligned/interpolated
                    # vertices. Recorded-point probing requires a native sample
                    # in both channels at this exact time.
                    times=paired["time"];rows=np.flatnonzero(np.isin(times,c.time)&np.isin(times,x_source.time))
                    probe_rows[id(c)]=(rows,np.searchsorted(c.time,times[rows]),np.searchsorted(x_source.time,times[rows]))
                visible=np.ones(len(x),bool)
                for values,bounds in zip((x,y),ranges):
                    if bounds is not None:visible&=(values>=bounds[0])&(values<=bounds[1])
                if self.x_log.isChecked():validate_log_axis(x[visible])
                if self.y_log.isChecked():validate_log_axis(y[visible])
                plotted.append((c,x,y))
            self.axes.clear();self._history_plot_data=plotted;self._history_probe_rows=probe_rows
            self.axes.set_xscale("log" if self.x_log.isChecked() else "linear");self.axes.set_yscale("log" if self.y_log.isChecked() else "linear")
            if ranges[0] is not None:self.axes.set_xlim(*ranges[0])
            if ranges[1] is not None:self.axes.set_ylim(*ranges[1])
            for c,x,y in plotted:self.axes.plot(x,y,label=c.display_name)
            self.axes.set_title(self.plot_title.text());self.axes.grid(True,alpha=.3)
            self.axes.set_xlabel(f"time [{curves[0].time_unit}]" if curves and x_index is None else (self.curves[x_index].display_name if x_index is not None else "time"))
            if curves:self.axes.set_ylabel(curves[0].unit if len({c.unit for c in curves})==1 else "mixed units")
            if curves and self.legend.isChecked():self.axes.legend(fontsize=7,loc="best")
            if x_index is None and self._history_matches_frame(curves):self.axes.axvline(self.frame.time,color="red",linewidth=.8)
            self.history_controls.annotate()
            self.canvas.draw_idle();self.statistics_table.setRowCount(len(curves))
            for row,c in enumerate(curves):
                s=statistics(c)
                values=[c.display_name,s["minimum"],s["maximum"],s["sample_mean"],s["sample_rms"],s["maximum_time"]]
                for col,value in enumerate(values):self.statistics_table.setItem(row,col,QTableWidgetItem(str(value) if col==0 else f"{value:.7g}"))
            return True
        except Exception as exc:self.status.setText(str(exc));return False

    def apply_math(self):
        try:
            selected=[self.curves[self.curve_list.row(i)] for i in self.curve_list.selectedItems()]
            if not selected:raise ResultError("SELECTION","계산할 곡선을 선택하세요.")
            op=self.math.currentIndex()
            if op in (0,1,2,9,10):
                if op==10 and (not self.new_value_unit.text().strip() or not self.new_time_unit.text().strip()):raise ResultError("UNITS","변환 후 값과 시간 단위를 입력하세요.")
                function={0:derivative,1:integral,2:impulse_to_force,9:lambda c:scale_offset(c,self.scale.value(),self.offset.value()),
                          10:lambda c:replace(convert_units(c,value_factor=self.scale.value(),time_factor=self.time_factor.value(),unit=self.new_value_unit.text().strip(),time_unit=self.new_time_unit.text().strip()),name=f"{c.display_name} [{self.new_value_unit.text().strip()}]")}[op]
                derived=[function(c) for c in selected]
            else:derived=[combine(selected,{3:"sum",4:"difference",5:"mean",6:"product",7:"ratio",8:"magnitude",11:"minimum",12:"maximum"}[op])]
            self.curve_list.blockSignals(True)
            if op==10 and any(c.time_unit!=derived[0].time_unit for c in self.checked_curves()):
                for i in range(self.curve_list.count()):self.curve_list.item(i).setCheckState(Qt.CheckState.Unchecked)
            for c in derived:self.curves.append(c);self._add_curve_item(c)
            self.curve_list.blockSignals(False);self._x_choices();self.draw_history()
            self.status.setText(f"계산 곡선 {len(derived)}개를 추가했습니다.")
        except Exception as exc:self.status.setText(str(exc))

    def remove_curves(self):
        rows=sorted((self.curve_list.row(i) for i in self.curve_list.selectedItems()),reverse=True)
        self.curve_list.blockSignals(True)
        for row in rows:self.curves.pop(row);self.curve_list.takeItem(row)
        self.curve_list.blockSignals(False);self._x_choices();self.draw_history()

    def _export_history(self):
        path,_=QFileDialog.getSaveFileName(self,"표시 곡선 저장","curves.csv","CSV (*.csv)")
        if path:
            try:export_csv(self.checked_curves(),path);self.status.setText("곡선을 저장했습니다.")
            except Exception as exc:self.status.setText(str(exc))

    def _copy_statistics(self):
        rows=[[self.statistics_table.horizontalHeaderItem(c).text() for c in range(self.statistics_table.columnCount())]]
        rows += [[self.statistics_table.item(r,c).text() for c in range(self.statistics_table.columnCount())] for r in range(self.statistics_table.rowCount())]
        QApplication.clipboard().setText("\n".join("\t".join(row) for row in rows))

    def _plot_click(self,event):
        if event.inaxes!=self.axes or event.xdata is None:return
        try:
            if self.toolbar.mode:return
            if self.history_controls.probe.isChecked():self.history_controls.probe_at(event)
            elif self.two_cursors.isChecked() and self.x_curve.currentData() is None:
                self._cursor=(self._cursor+[float(event.xdata)])[-2:]
                if len(self._cursor)==2:
                    c=self.checked_curves()[0];a,b=self._cursor
                    self.status.setText(f"Δt={b-a:.7g} {c.time_unit} · Δy={value_at(c,b)-value_at(c,a):.7g} {c.unit}")
            elif self.x_curve.currentData() is None:
                available=[(i,t) for i,t in self._times.items() if t is not None] if self._history_matches_frame(self.checked_curves()) else []
                if available:self.select_frame(min(available,key=lambda pair:abs(pair[1]-event.xdata))[0])
                else:
                    c=self.checked_curves()[0];self.status.setText(f"t={event.xdata:.7g} · {value_at(c,event.xdata):.7g} {c.unit}")
        except (ValueError,IndexError) as exc:self.status.setText(str(exc))

    def _history_matches_frame(self,curves):
        # Only link native files with the same run stem and declared time unit.
        # Merely sharing numeric time coordinates does not establish identity.
        import re
        if not curves or self.frame is None or self.frame.time is None or self.frame.time_unit=="unknown":return False
        frame_path=Path(self.frame.provenance.path)
        stem=re.sub(r"A\d{3}$","",frame_path.name)
        if stem==frame_path.name:return False
        return all(c.time_unit==self.frame.time_unit and c.provenance and all(
            Path(p.path).parent==frame_path.parent and re.sub(r"T\d{2}$","",Path(p.path).name)==stem
            for p in c.provenance) for c in curves)

    def _finish(self,*_):
        self.live_results.reset()
        for job in self._load_jobs.values():
            if not job["settled"]:job["cancel_requested"]=True
        self._closed=True;self._generation+=1;self.poll.stop();self.play_timer.stop()
        from .native_lifecycle import finalize_vtk
        finalize_vtk(self.vtk_widget)


def install_results_actions(host):
    host.reconstruction_results_dialog=None
    def open_dialog(tab=0):
        dialog=host.reconstruction_results_dialog
        if dialog is None:
            dialog=ResultsDialog(host);host.reconstruction_results_dialog=dialog
            dialog.finished.connect(lambda:setattr(host,"reconstruction_results_dialog",None));dialog.finished.connect(dialog.deleteLater)
        dialog.tabs.setCurrentIndex(tab);dialog.show();dialog.raise_();dialog.activateWindow()
    actions=[]
    for title,identifier,tab in [("결과 등고선 · 애니메이션…","reconstruction.results",0),("시간이력 · 곡선 계산…","reconstruction.history",1)]:
        action=QAction(title,host);action.setObjectName(identifier);action.triggered.connect(lambda checked=False,index=tab:open_dialog(index));host.command_menus["View"].addAction(action);actions.append(action)
    host.reconstruction_results_actions=tuple(actions)
    return tuple(actions)
