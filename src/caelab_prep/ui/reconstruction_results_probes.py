"""Native result entity callouts and pinned model/selection information."""
from dataclasses import replace
import numpy as np
from PySide6.QtCore import Qt,QAbstractTableModel,QModelIndex
from PySide6.QtWidgets import QWidget,QVBoxLayout,QFormLayout,QHBoxLayout,QComboBox,QLineEdit,QPushButton,QListWidget,QListWidgetItem,QLabel,QSpinBox,QCheckBox,QColorDialog,QGroupBox,QTableView,QSplitter
from PySide6.QtGui import QColor
from ..reconstruction.results import ResultError
from ..reconstruction.results.probes import ProbeStyle,read_entity,format_value,entity_row


class ProbeValuesModel(QAbstractTableModel):
    def __init__(self,parent=None):super().__init__(parent);self.rows=[];self.style=ProbeStyle()
    def set_reading(self,reading,style):self.beginResetModel();self.rows=[] if reading is None else reading['values'];self.style=style;self.endResetModel()
    def rowCount(self,parent=QModelIndex()):return 0 if parent.isValid() else len(self.rows)
    def columnCount(self,parent=QModelIndex()):return 0 if parent.isValid() else 6
    def data(self,index,role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or role not in {Qt.ItemDataRole.DisplayRole,Qt.ItemDataRole.ToolTipRole}:return None
        row=self.rows[index.row()]
        if role==Qt.ItemDataRole.ToolTipRole:return f"native={row['native_value']!r}; coverage={row['covered']}; basis={row['basis']}; quantity={row['quantity']}"
        return (row['field'],row['component'],format_value(row['value'],self.style.number_format),row['unit'],row['representation'],'covered' if row['covered'] else 'not covered')[index.column()]
    def headerData(self,section,orientation,role=Qt.ItemDataRole.DisplayRole):
        if role!=Qt.ItemDataRole.DisplayRole:return None
        return ('결과','성분','값','단위','표현','Coverage')[section] if orientation==Qt.Orientation.Horizontal else str(section+1)


class ProbePanel(QWidget):
    def __init__(self,dialog):
        super().__init__(dialog);self.dialog=dialog;self.style=ProbeStyle(filled=True);self.pins=[];self.selected=None;self.info_pinned=False;self._last_frame=None;self._callouts=[];self._info_actor=None
        outer=QVBoxLayout(self);split=QSplitter();outer.addWidget(split)
        controls=QWidget();form=QFormLayout(controls);self.mode=QComboBox();self.mode.addItem('절점','node');self.mode.addItem('요소','element');form.addRow('클릭 대상',self.mode)
        self.namespace=QComboBox();self.namespace.addItem('전체 · 고유한 ID만',None);form.addRow('요소 ID 구분',self.namespace)
        self.native_id=QLineEdit();self.native_id.setPlaceholderText('원본 정수 ID');row=QHBoxLayout();row.addWidget(self.native_id);self.add_button=QPushButton('추가');row.addWidget(self.add_button);form.addRow('번호로 추가',row)
        self.picking=QCheckBox('3D에서 클릭해 추가');form.addRow(self.picking);self.picking.toggled.connect(dialog.probe.setChecked);dialog.probe.toggled.connect(self.picking.setChecked)
        self.pin_list=QListWidget();self.pin_list.setMinimumHeight(110);form.addRow('현재 Callout',self.pin_list)
        buttons=QHBoxLayout();self.remove_button=QPushButton('선택 제거');self.hide_button=QPushButton('선택 중지');self.clear_button=QPushButton('모두 지우기')
        for button in (self.remove_button,self.hide_button,self.clear_button):buttons.addWidget(button)
        form.addRow(buttons)
        display=QGroupBox('Display');self.display=display;display.setCheckable(True);display.setChecked(False);display_outer=QVBoxLayout(display);settings=QWidget();style_form=QFormLayout(settings);display_outer.addWidget(settings);settings.hide();display.toggled.connect(settings.setVisible);form.addRow(display)
        self.font_size=QSpinBox();self.font_size.setRange(8,40);self.font_size.setValue(13);self.number_format=QLineEdit('{:.4g}');style_form.addRow('글자 크기',self.font_size);style_form.addRow('숫자 형식',self.number_format)
        self.font_color=QPushButton('글자 색…');self.background_color=QPushButton('배경 색…');style_form.addRow(self.font_color,self.background_color)
        self.filled=QCheckBox('배경 채우기');self.filled.setChecked(self.style.filled);self.box=QCheckBox('글자 테두리');self.box.setChecked(True);self.show_id=QCheckBox('원본 ID 표시');self.show_id.setChecked(True)
        for widget in (self.filled,self.box,self.show_id):style_form.addRow(widget)
        self.apply_button=QPushButton('표시 설정 적용');style_form.addRow(self.apply_button)
        self.info=QLabel();self.info.setWordWrap(True);self.info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse);form.addRow('현재 정보',self.info)
        info_buttons=QHBoxLayout();self.pin_info=QPushButton('Info 고정');self.unpin_info=QPushButton('Info 고정 해제');info_buttons.addWidget(self.pin_info);info_buttons.addWidget(self.unpin_info);form.addRow(info_buttons)
        split.addWidget(controls);right=QWidget();right_layout=QVBoxLayout(right);self.readout=QLabel('실제 절점 또는 요소를 선택하세요.');self.readout.setWordWrap(True);right_layout.addWidget(self.readout)
        self.values_model=ProbeValuesModel(self);self.values_view=QTableView();self.values_view.setModel(self.values_model);self.values_view.setColumnWidth(0,260);right_layout.addWidget(self.values_view,1);split.addWidget(right);split.setSizes([370,740])
        self.add_button.clicked.connect(self.add_by_id);self.native_id.returnPressed.connect(self.add_by_id);self.pin_list.currentRowChanged.connect(self.select_pin);self.remove_button.clicked.connect(self.remove_selected);self.hide_button.clicked.connect(lambda:self.picking.setChecked(False));self.clear_button.clicked.connect(self.clear)
        self.apply_button.clicked.connect(self.apply_style);self.font_color.clicked.connect(lambda:self.choose_color(False));self.background_color.clicked.connect(lambda:self.choose_color(True));self.pin_info.clicked.connect(lambda:self.set_info_pin(True));self.unpin_info.clicked.connect(lambda:self.set_info_pin(False))

    def add_by_id(self):
        try:
            text=self.native_id.text().strip()
            if not text or text.lstrip('-').isdigit() is False:raise ResultError('IDS','enter a native integer ID')
            self.add(self.mode.currentData(),native_id=int(text),namespace=self.namespace.currentData() if self.mode.currentData()=='element' else None)
        except Exception as exc:self.dialog.status.setText(str(exc))

    def add(self,kind,*,native_id=None,row=None,namespace=None):
        frame=self.dialog.frame
        if frame is None:raise ResultError('FRAME','open a result first')
        index=entity_row(frame,kind,native_id=native_id,row=row,namespace=namespace);ids=frame.node_ids if kind=='node' else frame.element_ids
        native=(None if ids is None else int(ids[index])) if kind=='node' else frame.native_element_id(index)
        namespace=frame.element_namespace(index) if kind=='element' else None
        key=(kind,(namespace,native) if namespace is not None and native is not None else native,index if native is None else None)
        if key not in self.pins:self.pins.append(key)
        self.sync_list(key);self.dialog.render_frame()

    def sync_list(self,key=None):
        key=self.selected if key is None else key;self.pin_list.blockSignals(True);self.pin_list.clear()
        for kind,native,row in self.pins:
            label=f'{native[0]} {native[1]}' if isinstance(native,tuple) else str(native)
            item=QListWidgetItem(f'{kind} {label}' if native is not None else f'{kind}: row {row} (native ID unavailable)');self.pin_list.addItem(item)
        index=self.pins.index(key) if key in self.pins else (0 if self.pins else -1);self.pin_list.setCurrentRow(index);self.pin_list.blockSignals(False);self.select_pin(index)

    def select_pin(self,index):
        self.selected=self.pins[index] if 0<=index<len(self.pins) else None;self.refresh_reading()

    def remove_selected(self):
        if self.selected in self.pins:self.pins.remove(self.selected)
        self.sync_list();self.dialog.render_frame()

    def clear(self):
        self.pins.clear();self.selected=None;self.picking.setChecked(False);self.sync_list();self.dialog.render_frame()

    def reset_source(self):
        self.pins.clear();self.selected=None;self.info_pinned=False;self.sync_list()

    def frame_changed(self,frame):
        if self._last_frame is not None and self._last_frame is not frame:self.pins=[key for key in self.pins if key[1] is not None]
        selected=self.namespace.currentData();self.namespace.clear();self.namespace.addItem('전체 · 고유한 ID만',None)
        for name in frame.element_namespace_names:self.namespace.addItem(name,name)
        index=self.namespace.findData(selected);self.namespace.setCurrentIndex(max(0,index))
        self._last_frame=frame;self.sync_list()

    def _reading(self,key,points=None,include_values=True):
        kind,native,row=key
        namespace,native=native if isinstance(native,tuple) else (None,native)
        return read_entity(self.dialog.frame,kind,native_id=native,row=row,namespace=namespace,display_points=points,include_values=include_values)

    def refresh_reading(self,points=None):
        if self.selected is None:self.values_model.set_reading(None,self.style);self.readout.setText('실제 절점 또는 요소를 선택하세요.');return
        try:
            reading=self._reading(self.selected,points);self.values_model.set_reading(reading,self.style)
            coords=', '.join(format_value(v,self.style.number_format) for v in reading['coordinates']);display=', '.join(format_value(v,self.style.number_format) for v in reading['display_coordinates'])
            identity=f"{reading['native_namespace'] or reading['kind']} {reading['native_id']}" if reading['native_id'] is not None else f"{reading['kind']} native ID unavailable (raw {reading['raw_native_id']})"
            self.readout.setText(f"{identity}\n원본 좌표 ({coords}) [{reading['length_unit']}]\n표시 좌표 ({display}) [{reading['length_unit']}]\nPART/property {reading['part_id']} · material {reading['material_ids']} · {len(reading['values'])} result components")
        except ResultError as exc:self.values_model.set_reading(None,self.style);self.readout.setText(str(exc))

    def apply_style(self):
        try:
            self.style=replace(self.style,font_size=self.font_size.value(),number_format=self.number_format.text(),filled=self.filled.isChecked(),box=self.box.isChecked(),show_id=self.show_id.isChecked())
            self.dialog.render_frame()
        except Exception as exc:self.dialog.status.setText(str(exc))

    def choose_color(self,background):
        initial=self.style.background_color if background else self.style.font_color;color=QColorDialog.getColor(QColor.fromRgbF(*initial),self)
        if color.isValid():
            if background:self.style=replace(self.style,background_color=(color.redF(),color.greenF(),color.blueF()),filled=True);self.filled.setChecked(True)
            else:self.style=replace(self.style,font_color=(color.redF(),color.greenF(),color.blueF()))
            self.dialog.render_frame()

    def set_info_pin(self,enabled):self.info_pinned=bool(enabled);self.dialog.render_frame()

    def render_props(self,points,masks,display_field):
        import vtk
        d=self.dialog;frame=d.frame;props=[];self._callouts=[]
        for key in self.pins:
            try:reading=self._reading(key,points,include_values=False)
            except ResultError:continue
            row=reading['row'];shown=masks.nodes[row] if reading['kind']=='node' else masks.elements[row]
            if not shown:continue
            identifier=((reading['native_namespace']+' ') if reading['native_namespace'] else '')+str(reading['native_id']) if reading['native_id'] is not None else 'ID unavailable'
            text=(reading['kind']+' '+identifier+'\n') if self.style.show_id else ''
            if display_field is not None and display_field.association==reading['kind']:
                value=display_field.values[row,0].item() if display_field.coverage[row] else None
                native_field=frame.fields.get(d.field.currentData());component=d.component.currentData()
                if native_field is not None and native_field.association==reading['kind'] and isinstance(component,int) and not (d.nodal_average.isChecked() and native_field.association=='element'):
                    value=native_field.values[row,component].item() if native_field.coverage[row] else None
                text+=format_value(value,self.style.number_format)+f' [{display_field.unit}]'
            else:text+='('+', '.join(format_value(v,self.style.number_format) for v in reading['display_coordinates'])+f") [{reading['length_unit']}]"
            actor=vtk.vtkCaptionActor2D();actor.SetCaption(text);actor.SetAttachmentPoint(reading['display_coordinates']);actor.BorderOff();actor.LeaderOn();actor.ThreeDimensionalLeaderOff();actor.PickableOff();actor.UseBoundsOff();actor.GetTextActor().SetTextScaleModeToNone()
            prop=actor.GetCaptionTextProperty();prop.SetFontSize(self.style.font_size);prop.SetColor(*self.style.font_color);prop.SetBold(False);prop.SetItalic(False);prop.SetShadow(False);prop.SetFrame(self.style.box);prop.SetFrameColor(*self.style.font_color);prop.SetBackgroundColor(*self.style.background_color);prop.SetBackgroundOpacity(1. if self.style.filled else 0.)
            props.append(actor);self._callouts.append(actor)
        case=frame.metadata.get('op2',{});kind=case.get('step_kind','time')
        value=frame.time if kind=='time' else case.get('step_value')
        unit=frame.time_unit if kind=='time' else (f'1/({frame.time_unit})' if kind=='frequency' and frame.time_unit!='unknown' else 'unknown' if kind=='frequency' else '')
        step=kind if value is None else f'{kind} {format_value(value,self.style.number_format)} {unit}'.strip()
        summary=f"{len(frame.points):,} nodes · {len(frame.cells):,} elements\nVisible {int(masks.nodes.sum()):,} nodes · {int(masks.elements.sum()):,} elements\nCase {case.get('subcase','unknown')} · {step}\nField {d.field.currentData() or 'geometry'}\nProbes {len(self.pins)} · selected {self.selected[:2] if self.selected else 'none'}"
        if frame.element_id_coverage is not None and not frame.element_id_coverage.all():
            summary+=f"\nNative element IDs {int(frame.element_id_coverage.sum()):,} · anonymous display cells {int((~frame.element_id_coverage).sum()):,}"
        self.info.setText(summary);self._info_actor=None
        if self.info_pinned:
            actor=vtk.vtkTextActor();actor.SetInput(summary);actor.SetPosition(12,12);actor.PickableOff();actor.UseBoundsOff();prop=actor.GetTextProperty();prop.SetFontSize(12);prop.SetColor(1,1,1);prop.SetBackgroundColor(0,0,0);prop.SetBackgroundOpacity(.6);props.append(actor);self._info_actor=actor
        self.refresh_reading(points);return props
