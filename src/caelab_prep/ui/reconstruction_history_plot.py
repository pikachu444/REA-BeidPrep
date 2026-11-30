"""Native typed plot windows and pixel-nearest recorded point annotations."""
from PySide6.QtWidgets import QWidget,QHBoxLayout,QLineEdit,QLabel,QPushButton,QCheckBox
from ..reconstruction.results import ResultError
from ..reconstruction.results.plot_queries import parse_range,fit_visible_y,nearest_recorded


class HistoryPlotControls(QWidget):
    def __init__(self,dialog):
        super().__init__(dialog);self.dialog=dialog;self.probes=[]
        layout=QHBoxLayout(self);layout.setContentsMargins(0,0,0,0)
        self.x_range=QLineEdit();self.y_range=QLineEdit()
        for label,widget in [('X 범위',self.x_range),('Y 범위',self.y_range)]:widget.setPlaceholderText('자동 / 0 – 20');layout.addWidget(QLabel(label));layout.addWidget(widget)
        self.apply=QPushButton('적용');self.fit_y=QPushButton('Fit Y');self.reset=QPushButton('Reset');self.probe=QCheckBox('기록점 Probe');self.clear=QPushButton('Clear probes')
        for widget in (self.apply,self.fit_y,self.reset,self.probe,self.clear):layout.addWidget(widget)
        self.apply.clicked.connect(dialog.draw_history);self.x_range.returnPressed.connect(dialog.draw_history);self.y_range.returnPressed.connect(dialog.draw_history);self.fit_y.clicked.connect(self.fit_visible);self.reset.clicked.connect(self.reset_ranges);self.clear.clicked.connect(lambda:self.clear_probes());self.probe.toggled.connect(self.probe_mode)
        dialog.two_cursors.toggled.connect(lambda checked:self.probe.setChecked(False) if checked else None)

    def ranges(self):
        ranges=parse_range(self.x_range.text()),parse_range(self.y_range.text())
        for bounds,log in zip(ranges,(self.dialog.x_log.isChecked(),self.dialog.y_log.isChecked())):
            if bounds is not None and log and bounds[0]<=0:raise ResultError('LOG_AXIS','typed logarithmic limits must be positive')
        return ranges

    def reset_ranges(self):self.x_range.clear();self.y_range.clear();self.dialog.draw_history()

    def fit_visible(self):
        try:
            self.ranges()
            x_limits=self.dialog.axes.get_xlim()
            bounds=fit_visible_y([(x,y) for c,x,y in getattr(self.dialog,'_history_plot_data',())],x_limits,log=self.dialog.y_log.isChecked())
            previous=self.y_range.text()
            text=f'{bounds[0]:.6g} – {bounds[1]:.6g}'
            try:bounds=parse_range(text)
            except ResultError:text=f'{bounds[0]:.17g} – {bounds[1]:.17g}'
            self.y_range.setText(text);self.y_range.setCursorPosition(0)
            if not self.dialog.draw_history(view_limits=(x_limits,bounds)):self.y_range.setText(previous)
        except Exception as exc:self.dialog.status.setText(str(exc))

    def probe_mode(self,enabled):
        if enabled:
            self.dialog.two_cursors.setChecked(False)
            mode=str(self.dialog.toolbar.mode).lower()
            if 'pan' in mode:self.dialog.toolbar.pan()
            elif 'zoom' in mode:self.dialog.toolbar.zoom()
            self.dialog.status.setText('곡선의 실제 기록점 근처를 클릭하세요. 중간값을 보간하지 않습니다.')

    def probe_at(self,event):
        lines=getattr(self.dialog,'_history_plot_data',())
        selections=getattr(self.dialog,'_history_probe_rows',{})
        samples=[]
        for i,(curve,x,y) in enumerate(lines):
            rows=selections[id(curve)][0];samples.append((i,x[rows],y[rows]))
        answer=nearest_recorded(samples,(event.x,event.y),self.dialog.axes.transData.transform,pixel_ratio=getattr(self.dialog.canvas,'device_pixel_ratio',1.) or 1.)
        if answer is None:self.dialog.status.setText('클릭한 위치 근처에 기록점이 없습니다.');return None
        curve,x,y=lines[answer['key']];rows,y_rows,x_rows=selections[id(curve)];selected=answer['sample'];plot_row=int(rows[selected]);native_row=int(y_rows[selected])
        self.probes.append((curve,plot_row));self.dialog.draw_history(preserve_view=True)
        label=f'recorded sample {native_row}' if x_rows is None else f'recorded X sample {int(x_rows[selected])}, Y sample {native_row}'
        answer.update(plot_sample=plot_row,sample=native_row,x_sample=None if x_rows is None else int(x_rows[selected]))
        self.dialog.status.setText(f'{curve.display_name} · {label}: x={answer["x"]:.17g}, y={answer["y"]:.17g} [{curve.unit}]')
        return answer

    def annotate(self):
        self._annotations=[];lines=getattr(self.dialog,'_history_plot_data',())
        retained=[]
        for curve,sample in self.probes:
            if not any(curve is c for c in self.dialog.curves):continue
            retained.append((curve,sample));line=next(((x,y) for c,x,y in lines if c is curve),None)
            if line is None or sample>=len(line[0]):continue
            x,y=line[0][sample],line[1][sample]
            annotation=self.dialog.axes.annotate(f'{curve.display_name}\nx={x:.7g}, y={y:.7g}',(x,y),xytext=(12,12),textcoords='offset points',fontsize=8,bbox={'boxstyle':'round','facecolor':'white','alpha':.85},arrowprops={'arrowstyle':'->'})
            self.dialog.axes.plot([x],[y],marker='o',markersize=4,color='red');self._annotations.append(annotation)
        self.probes=retained

    def clear_probes(self,*,preserve_view=True):self.probes.clear();self.dialog.draw_history(preserve_view=preserve_view)
