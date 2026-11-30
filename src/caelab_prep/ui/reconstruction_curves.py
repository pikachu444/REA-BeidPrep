"""Native function editor: all table, graph and digitizer changes remain drafts."""
from __future__ import annotations

from .native_lifecycle import deferred_delete
from pathlib import Path
import re
from PySide6.QtCore import QPointF,QRegularExpression,Qt,Signal
from PySide6.QtGui import QAction,QColor,QImage,QPainter,QPen,QPixmap,QRegularExpressionValidator
from PySide6.QtWidgets import (QCheckBox,QComboBox,QDialog,QDialogButtonBox,QFileDialog,QFormLayout,
    QGraphicsScene,QGraphicsView,QGridLayout,QHBoxLayout,QHeaderView,QLabel,QLineEdit,QPushButton,QSpinBox,
    QSplitter,QTableWidget,QTableWidgetItem,QVBoxLayout,QWidget)
from .widgets.curve import CurveTable,CurvePlot
from ..reconstruction.curves import (AxisReference,CurveError,LinearCalibration,curve_points,parse_xy_text,
    prepare_curve,read_excel_xy,validate_points,workbook_sheets)
from ..reconstruction.curves.data import number
from ..reconstruction.cards import CardDocument,CardRegistry,create_card
from ..reconstruction.cards.session import capture,commit,declared_version


class ExcelCurveDialog(QDialog):
    def __init__(self,parent=None):
        super().__init__(parent);self.setWindowTitle("Import Excel XY values");self.resize(650,570);self.points=None;self._sheets=[]
        layout=QVBoxLayout(self);row=QHBoxLayout();layout.addLayout(row)
        self.path=QLineEdit();self.path.setReadOnly(True);browse=QPushButton("Open workbook…");row.addWidget(self.path,1);row.addWidget(browse)
        form=QFormLayout();layout.addLayout(form);self.sheet=QComboBox();form.addRow("Worksheet",self.sheet)
        self.x_column=QLineEdit("A");self.y_column=QLineEdit("B");form.addRow("X column",self.x_column);form.addRow("Y column",self.y_column)
        self.first_row=QSpinBox();self.last_row=QSpinBox()
        for field in (self.first_row,self.last_row):field.setRange(1,1048576)
        form.addRow("First data row",self.first_row);form.addRow("Last data row",self.last_row)
        self.skip_blank=QCheckBox("Skip rows where both selected cells are blank");self.skip_blank.setChecked(True);layout.addWidget(self.skip_blank)
        self.preview_button=QPushButton("Validate and preview");layout.addWidget(self.preview_button)
        self.preview=QTableWidget(0,2);self.preview.setHorizontalHeaderLabels(["X — supplied values","Y — supplied values"]);self.preview.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch);self.preview.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers);layout.addWidget(self.preview,1)
        self.status=QLabel("Select a sheet and data range. No unit conversion. Formulas use saved calculation values; missing or invalid cached results are rejected.");self.status.setWordWrap(True);layout.addWidget(self.status)
        self.buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel);self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Use XY draft");self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False);layout.addWidget(self.buttons)
        browse.clicked.connect(self.browse);self.sheet.currentIndexChanged.connect(self._sheet_changed);self.preview_button.clicked.connect(self.load_preview)
        for field in (self.x_column,self.y_column):field.textChanged.connect(self._invalidate)
        for field in (self.first_row,self.last_row):field.valueChanged.connect(self._invalidate)
        self.skip_blank.toggled.connect(self._invalidate);self.buttons.accepted.connect(self.accept);self.buttons.rejected.connect(self.reject)

    def _invalidate(self,*_):self.points=None;self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)

    def set_workbook(self,path):
        sheets=workbook_sheets(path);self._sheets=sheets;self.path.setText(str(path));self.sheet.clear();self.sheet.addItems([s["name"] for s in sheets]);self._sheet_changed()

    def browse(self):
        path,_=QFileDialog.getOpenFileName(self,"Open Excel workbook","","Excel (*.xlsx *.xlsm *.xls)")
        if path:
            try:self.set_workbook(path)
            except Exception as exc:self.status.setText(str(exc));self._invalidate()

    def _sheet_changed(self,*_):
        self._invalidate()
        if 0<=self.sheet.currentIndex()<len(self._sheets):self.last_row.setValue(max(1,self._sheets[self.sheet.currentIndex()]["rows"]))

    def load_preview(self):
        self._invalidate()
        try:
            points=read_excel_xy(self.path.text(),sheet=self.sheet.currentText(),x_column=self.x_column.text(),y_column=self.y_column.text(),first_row=self.first_row.value(),last_row=self.last_row.value(),skip_blank_rows=self.skip_blank.isChecked())
            self.preview.setRowCount(min(100,len(points)))
            for row,pair in enumerate(points[:100]):
                for col,value in enumerate(pair):self.preview.setItem(row,col,QTableWidgetItem(repr(value)))
            self.points=points;self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(True)
            self.status.setText(f"Validated all {len(points):,} rows; preview shows the first 100. Values and order are unchanged.");return points
        except Exception as exc:self.status.setText(str(exc));return None


class ImageCanvas(QGraphicsView):
    pointClicked=Signal(object)

    def __init__(self,parent=None):
        super().__init__(parent);self.setScene(QGraphicsScene(self));self.setRenderHint(QPainter.RenderHint.Antialiasing);self.setMinimumSize(430,320);self.setDragMode(QGraphicsView.DragMode.NoDrag);self._image=None;self.markers=[]

    def set_image(self,image):
        if image.isNull():raise CurveError("The selected image could not be decoded")
        self.scene().clear();self.markers=[];self._image=image.copy();self.scene().addPixmap(QPixmap.fromImage(image));self.setSceneRect(0,0,image.width(),image.height());self.fit_image()

    def fit_image(self):
        if self._image is not None:self.fitInView(self.sceneRect(),Qt.AspectRatioMode.KeepAspectRatio)

    def set_markers(self,references,pixels):
        for item in self.markers:self.scene().removeItem(item)
        self.markers=[]
        if self._image is None:return
        radius=max(2,min(self._image.width(),self._image.height())*.006)
        for label,pixel in [*references.items(),*((str(i+1),p) for i,p in enumerate(pixels))]:
            color=QColor("#ffc107" if label in references else "#e53935");x,y=pixel
            marker=self.scene().addEllipse(x-radius,y-radius,radius*2,radius*2,QPen(color,1.5));self.markers.append(marker)
            text=self.scene().addSimpleText(label);text.setBrush(color);text.setFlag(text.GraphicsItemFlag.ItemIgnoresTransformations);text.setPos(x+radius,y-radius);self.markers.append(text)

    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton and self._image is not None:
            p=self.mapToScene(event.position().toPoint())
            if self.sceneRect().contains(p):self.pointClicked.emit((p.x(),p.y()));event.accept();return
        super().mousePressEvent(event)

    def wheelEvent(self,event):
        if self._image is not None:
            factor=1.2 if event.angleDelta().y()>0 else 1/1.2
            if .01<self.transform().m11()*factor<200:self.scale(factor,factor)
            event.accept()
        else:super().wheelEvent(event)


class DigitizerDialog(QDialog):
    def __init__(self,parent=None):
        super().__init__(parent);self.setWindowTitle("Image plot digitizer — linear axes");self.resize(1080,720);self.references={};self.pixels=[];self.points=None;self.mode="X1"
        layout=QVBoxLayout(self);top=QHBoxLayout();layout.addLayout(top)
        self.open_button=QPushButton("Open plot image…");self.fit_button=QPushButton("Fit image");self.path=QLabel("No image selected")
        top.addWidget(self.open_button);top.addWidget(self.fit_button);top.addWidget(self.path,1)
        split=QSplitter();layout.addWidget(split,1);self.canvas=ImageCanvas();split.addWidget(self.canvas);controls=QWidget();right=QVBoxLayout(controls);split.addWidget(controls);split.setSizes([720,330])
        instructions=QLabel("Pick two reference points on X, then two on Y. Enter their data values. Click curve points in increasing X order. Wheel zooms; scroll bars pan. Coordinates use original image pixels.");instructions.setWordWrap(True);right.addWidget(instructions)
        grid=QGridLayout();right.addLayout(grid);self.values={};self.pick_buttons={}
        for row,label in enumerate(("X1","X2","Y1","Y2")):
            button=QPushButton("Pick "+label);edit=QLineEdit("0" if label.endswith("1") else "1");button.clicked.connect(lambda checked=False,label=label:self.set_mode(label));edit.textChanged.connect(self.refresh)
            grid.addWidget(button,row,0);grid.addWidget(edit,row,1);self.values[label]=edit;self.pick_buttons[label]=button
        self.curve_button=QPushButton("Pick curve points");self.curve_button.clicked.connect(lambda:self.set_mode("curve"));right.addWidget(self.curve_button)
        self.undo_button=QPushButton("Undo last point");self.undo_button.clicked.connect(self.undo_last_point);right.addWidget(self.undo_button)
        self.preview=QTableWidget(0,2);self.preview.setHorizontalHeaderLabels(["X","Y"]);self.preview.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers);right.addWidget(self.preview,1)
        self.status=QLabel();self.status.setWordWrap(True);layout.addWidget(self.status)
        self.buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel);self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Use digitized draft");layout.addWidget(self.buttons)
        self.buttons.accepted.connect(self.finish);self.buttons.rejected.connect(self.reject);self.open_button.clicked.connect(self.browse);self.fit_button.clicked.connect(self.canvas.fit_image);self.canvas.pointClicked.connect(self.click_point);self.refresh()

    def set_image(self,image,name="Image"):
        self.canvas.set_image(image);self.path.setText(name);self.references={};self.pixels=[];self.mode="X1";self.refresh()

    def load_image(self,path):self.set_image(QImage(str(path)),Path(path).name)

    def browse(self):
        path,_=QFileDialog.getOpenFileName(self,"Open plot image","","Images (*.png *.jpg *.jpeg *.bmp *.tif *.tiff)")
        if path:
            try:self.load_image(path)
            except Exception as exc:self.status.setText(str(exc))

    def calibration(self):
        if len(self.references)!=4:raise CurveError("Pick both reference points on each axis")
        def axis(a):return AxisReference(self.references[a+"1"],number(self.values[a+"1"].text()),self.references[a+"2"],number(self.values[a+"2"].text()))
        return LinearCalibration(axis("X"),axis("Y"))

    def set_mode(self,mode):self.mode=mode;self.refresh()

    def click_point(self,pixel):
        if self.mode=="curve":
            try:self.calibration().point(pixel)
            except CurveError as exc:self.status.setText(str(exc));return
            self.pixels.append(tuple(pixel))
        else:
            labels=("X1","X2","Y1","Y2","curve");self.references[self.mode]=tuple(pixel);self.mode=labels[labels.index(self.mode)+1]
        self.refresh()

    def undo_last_point(self):
        if self.pixels:self.pixels.pop()
        self.refresh()

    def refresh(self,*_):
        self.points=None;self.canvas.set_markers(self.references,self.pixels);self.undo_button.setEnabled(bool(self.pixels));self.preview.setRowCount(0)
        for label,button in self.pick_buttons.items():button.setText(("● " if self.mode==label else "✓ " if label in self.references else "")+"Pick "+label)
        try:
            calibrated=self.calibration().points(self.pixels);self.preview.setRowCount(len(calibrated))
            for row,pair in enumerate(calibrated):
                for col,value in enumerate(pair):self.preview.setItem(row,col,QTableWidgetItem(f"{value:.12g}"))
            self.points=validate_points(calibrated)
            self.status.setText(f"{len(self.points)} draft points. Linear calibration; no unit conversion. Mode: {self.mode}.")
        except CurveError as exc:self.status.setText(f"Mode: {self.mode}. {exc}")
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(self.points is not None)

    def finish(self):
        self.refresh()
        if self.points is not None:self.accept()


class FunctionTable(CurveTable):
    def paste_text(self,text):
        try:points=parse_xy_text(text)
        except CurveError as exc:
            self._paste_error=True;self._set_status(str(exc),invalid=True);self.apply_button.setEnabled(False);self.revert_button.setEnabled(True);raise
        return super().paste_text("\n".join(f"{x!r}\t{y!r}" for x,y in points))


class NativeFunctionId(QLineEdit):
    """Native ten-digit identity: never silently clamp an existing card ID."""
    def __init__(self,parent=None):
        super().__init__(parent);self.setValidator(QRegularExpressionValidator(QRegularExpression(r"[0-9]{1,10}"),self));self.setMaximumWidth(140)

    def value(self):
        text=self.text().strip()
        if not re.fullmatch(r"[0-9]{1,10}",text) or int(text)<1:raise CurveError("Function ID must be an integer from 1 to 9999999999")
        return int(text)

    def setValue(self,value):
        self.setText(str(value));self.value()


def native_function_id(keyword):
    match=re.match(r"^/FUNCT/([0-9]+)(?:/|$)",keyword,re.I)
    return int(match.group(1)) if match else None


class FunctionCurveDialog(QDialog):
    def __init__(self,host,card_id=None,*,resource_id=None,version=None):
        super().__init__(host);self.host=host;self.session=host.session;self.resource_id=resource_id;self.result=None;self._history=[]
        self.setObjectName("functionCurveDialog");self.setWindowTitle("Function curve — draft");self.resize(1120,760)
        layout=QVBoxLayout(self);top=QHBoxLayout();layout.addLayout(top);self.functions=QComboBox();self.functions.addItem("New function draft",None)
        for item in self.session.list_cards():
            if item["keyword"].split("/")[1].upper()=="FUNCT":self.functions.addItem(f"{item['keyword']} · {item.get('title','')}",item["id"])
        self.load_button=QPushButton("Load / discard current draft");self.version=QSpinBox();self.version.setRange(1,9999);self.version.setValue(version or declared_version(self.session) or 2026)
        top.addWidget(self.functions,1);top.addWidget(self.load_button);top.addWidget(QLabel("Layout version"));top.addWidget(self.version)
        form=QHBoxLayout();layout.addLayout(form);self.native_id=NativeFunctionId();self.title=QLineEdit();self.title.setMaxLength(100)
        form.addWidget(QLabel("Function ID"));form.addWidget(self.native_id);form.addWidget(QLabel("Title"));form.addWidget(self.title,1)
        tools=QHBoxLayout();layout.addLayout(tools);self.excel_button=QPushButton("Import Excel…");self.digitizer_button=QPushButton("Digitize plot image…");self.undo_button=QPushButton("Undo draft change");self.reset_button=QPushButton("Reset original draft")
        for button in (self.excel_button,self.digitizer_button,self.undo_button,self.reset_button):tools.addWidget(button)
        split=QSplitter();layout.addWidget(split,1);self.table=FunctionTable(require_increasing_x=True);self.plot=CurvePlot();split.addWidget(self.table);split.addWidget(self.plot);split.setSizes([430,650])
        self.table.apply_button.setText("Apply to draft");self.table.pointsEdited.connect(self.accept_points);self.table.bind_plot(self.plot,commit=self.accept_points,context=self.context_token,can_edit=self.editable)
        self.table.set_csv_axes("X (native values; no conversion)","Y (native values; no conversion)")
        self.status=QLabel("All edits stay in this draft. Done writes one Undo command. Units are unchanged.");self.status.setWordWrap(True);layout.addWidget(self.status)
        self.buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel);self.done_button=self.buttons.button(QDialogButtonBox.StandardButton.Save);self.done_button.setText("Done — save and close");layout.addWidget(self.buttons)
        self.buttons.accepted.connect(self.finish);self.buttons.rejected.connect(self.reject);self.load_button.clicked.connect(self.load_selected);self.excel_button.clicked.connect(self.import_excel);self.digitizer_button.clicked.connect(self.digitize);self.undo_button.clicked.connect(self.undo_draft);self.reset_button.clicked.connect(self.reset_draft)
        if card_id is not None:self.functions.setCurrentIndex(self.functions.findData(card_id))
        self.load_selected()

    def context_token(self):
        document=self.session.document
        return (getattr(document,"id",None),getattr(document,"revision",None),getattr(self,"target",None))

    def editable(self):
        target=getattr(self,"target",None);document=self.session.document
        return target is not None and document is not None and not target.readonly and not getattr(self.host,"_busy",False) and document.id==target.document_id and document.revision==target.revision

    def load_selected(self):
        try:
            target=capture(self.session,self.functions.currentData(),resource_id=self.resource_id,version=self.version.value());schema=CardRegistry.builtin().get("/FUNCT",target.version)
            if target.card_id is None:
                ids={native_function_id(c["keyword"]) for c in self.session.list_cards()};ids.discard(None)
                native_id=max(ids,default=0)+1
                if native_id>9999999999:
                    native_id=1
                    while native_id in ids:native_id+=1
                card=create_card(schema,{"header.fct_ID":native_id},version=target.version,repeat_counts={"r001":1});card=prepare_curve(card,[(0,0)],native_id=native_id,title="Function")
            else:card=CardDocument(target.source,schema,target.version)
            points=curve_points(card);self.target=target;self.card=card;self._original=points;self._history=[points]
            self.native_id.setValue(next(f.value for f in card.fields if f.path=="header.fct_ID"));self.title.setText(next(f.value for f in card.fields if f.spec.name=="fct_title"));self._original_header=(self.native_id.value(),self.title.text());self.table.set_points(points)
            for widget in (self.table,self.plot,self.excel_button,self.digitizer_button,self.native_id,self.title,self.done_button):widget.setEnabled(not target.readonly)
            self.status.setText("Read-only initial-state include." if target.readonly else "Draft loaded. Table, graph and image edits do not change the model until Done.")
            return card
        except Exception as exc:self.done_button.setEnabled(False);self.status.setText(str(exc));return None

    def accept_points(self,points):
        try:
            points=validate_points(points)
            if not self._history or points!=self._history[-1]:self._history.append(points)
            self.table.set_points(points);self.status.setText(f"{len(points)} draft points. Model unchanged until Done.");return True
        except Exception as exc:self.status.setText(str(exc));return False

    def undo_draft(self):
        if self.table.has_draft():self.table.revert()
        elif len(self._history)>1:self._history.pop();self.table.set_points(self._history[-1])

    def reset_draft(self):
        self._history=[self._original];self.table.set_points(self._original);self.native_id.setValue(self._original_header[0]);self.title.setText(self._original_header[1])

    def import_excel(self):
        dialog=ExcelCurveDialog(self)
        if dialog.exec()==QDialog.DialogCode.Accepted:self.accept_points(dialog.points)

    def digitize(self):
        dialog=DigitizerDialog(self)
        if dialog.exec()==QDialog.DialogCode.Accepted:self.accept_points(dialog.points)

    def finish(self):
        try:
            if getattr(self.host,"_busy",False) or getattr(getattr(self.host,"file_edits",None),"has_draft",lambda:False)() or getattr(getattr(self.host,"modeling",None),"active",False):raise CurveError("Finish the active model operation before applying this function")
            duplicate=any(item["id"]!=self.target.card_id and native_function_id(item["keyword"])==self.native_id.value() for item in self.session.list_cards())
            if duplicate:raise CurveError("That native function ID already exists")
            candidate=prepare_curve(self.card,self.table.points(),native_id=self.native_id.value(),title=self.title.text());self.result=commit(self.session,self.target,candidate)
            self.host.refresh_document(rebuild_viewport=False);self.accept();return self.result
        except Exception as exc:self.status.setText(str(exc));return None


def open_function_curve(host,card_id=None,*,resource_id=None,version=None):
    dialog=FunctionCurveDialog(host,card_id,resource_id=resource_id,version=version)
    if not hasattr(host,"function_curve_dialogs"):host.function_curve_dialogs=[]
    host.function_curve_dialogs.append(dialog)
    dialog.finished.connect(lambda:host.function_curve_dialogs.remove(dialog) if dialog in host.function_curve_dialogs else None)
    dialog.finished.connect(lambda: deferred_delete(dialog));dialog.show();return dialog


def install_curves_action(host):
    action=QAction("Function curve…",host);action.setObjectName("reconstruction.curves")
    def show():
        if host.session.describe().get("document_id"):open_function_curve(host,getattr(host,"_selected_card_id",None) if any(c["id"]==getattr(host,"_selected_card_id",None) and c["keyword"].upper().startswith("/FUNCT/") for c in host.session.list_cards()) else None)
    action.triggered.connect(show);host.command_menus.get("Model",host.command_menus.get("Edit")).addAction(action);host.function_curve_action=action;return action
