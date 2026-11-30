"""Native model-symbol visibility, diagnostics and color controls."""
from PySide6.QtCore import QObject,QTimer,Signal,Qt
from PySide6.QtGui import QAction,QColor
from PySide6.QtWidgets import QCheckBox,QColorDialog,QComboBox,QDialog,QHBoxLayout,QHeaderView,QLabel,QPushButton,QTableWidget,QTableWidgetItem,QTextEdit,QVBoxLayout
from ..reconstruction.symbols import read_session
from ..reconstruction.symbols.core import COLORS,FAMILIES


class SymbolsController(QObject):
    changed=Signal()
    def __init__(self,host):
        super().__init__(host);self.host=host;self.symbols=();self.visible={};self.colors={};self.error='';self.compact=False;self.labels=True;self._stamp=None;self.overlay=None;self._closed=False
        viewport=getattr(host,'viewport',None)
        if viewport is not None and hasattr(viewport,'_renderer'):
            from ..reconstruction.symbols.render import SymbolOverlay
            self.overlay=SymbolOverlay(viewport._renderer,viewport._widget.GetRenderWindow())
        self.timer=QTimer(self);self.timer.setInterval(300);self.timer.timeout.connect(self.refresh);self.timer.start();self.refresh(force=True)
        host.destroyed.connect(self.shutdown)

    def shutdown(self):
        if self._closed:return
        self._closed=True;self.timer.stop()
        overlay=self.overlay;self.overlay=None
        widget=getattr(getattr(self.host,'viewport',None),'_widget',None)
        if overlay:overlay.close(release_graphics=not getattr(widget,'_native_finalized',False))
        self.symbols=();self.visible.clear();self.colors.clear()

    def _unavailable(self):
        widget=getattr(getattr(self.host,'viewport',None),'_widget',None)
        return self._closed or getattr(self.host,'_closed',False) or getattr(widget,'_native_finalized',False)

    def refresh(self,force=False):
        if self._unavailable():self.shutdown();return
        document=self.host.session.document
        stamp=(getattr(document,'id',None),getattr(document,'revision',None))
        if not force and stamp==self._stamp:return
        if self._stamp and stamp[0]!=self._stamp[0]:self.visible.clear();self.colors.clear()
        try:self.symbols=read_session(self.host.session) if document is not None else ();self.error=''
        except Exception as exc:self.symbols=();self.error=str(exc)
        self._stamp=stamp;keys={s.key for s in self.symbols}
        self.visible={key:self.visible.get(key,False) for key in keys};self.colors={key:value for key,value in self.colors.items() if key in keys}
        self.redraw();self.changed.emit()

    def redraw(self):
        if self._unavailable():self.shutdown();return
        if self.overlay:
            try:
                self.overlay.set_symbols(self.symbols,self.visible,self.colors,self.compact,self.labels)
                self.overlay.window.Render()
            except (ValueError,RuntimeError) as exc:self.error=str(exc)

    def set_visible(self,key,value):
        if key in self.visible:self.visible[key]=bool(value);self.redraw();self.changed.emit()

    def set_all(self,value):
        self.visible={key:bool(value) for key in self.visible};self.redraw();self.changed.emit()

    def isolate(self,key):
        self.visible={k:k==key for k in self.visible};self.redraw();self.changed.emit()

    def set_color(self,key,color):
        if not QColor(color).isValid():raise ValueError('A valid display color is required.')
        self.colors[key]=QColor(color).name();self.redraw();self.changed.emit()


class SymbolsDialog(QDialog):
    def __init__(self,host,controller=None):
        super().__init__(host);self.host=host;self.controller=controller or SymbolsController(host);self.setObjectName('modelSymbolsDialog');self.setWindowTitle('Model symbols');self.resize(1000,640);self._populating=False
        layout=QVBoxLayout(self);description=QLabel('Directions use the first nonzero function value and its scale. ± means the function changes sign. Glyph size is visual; native magnitudes and units are listed below.');description.setWordWrap(True);layout.addWidget(description)
        tools=QHBoxLayout();layout.addLayout(tools);self.family=QComboBox();self.family.addItems(['All families',*FAMILIES]);tools.addWidget(self.family)
        for text,callback in [('Show all',lambda:self.controller.set_all(True)),('Hide all',lambda:self.controller.set_all(False)),('Isolate selected',self.isolate),('Color…',self.color),('Refresh',lambda:self.controller.refresh(force=True))]:
            button=QPushButton(text);button.clicked.connect(callback);tools.addWidget(button)
        options=QHBoxLayout();layout.addLayout(options);self.compact=QCheckBox('Compact groups (one symbol and every target dot)');self.labels=QCheckBox('Labels');self.labels.setChecked(True);options.addWidget(self.compact);options.addWidget(self.labels);options.addStretch()
        self.table=QTableWidget(0,7);self.table.setHorizontalHeaderLabels(['Visible','Native card','Title','Targets','First magnitude','Unit','Status']);self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows);self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers);self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents);self.table.horizontalHeader().setSectionResizeMode(6,QHeaderView.ResizeMode.Stretch);layout.addWidget(self.table,1)
        self.details=QTextEdit();self.details.setReadOnly(True);self.details.setMaximumHeight(120);layout.addWidget(self.details);self.status=QLabel();self.status.setWordWrap(True);layout.addWidget(self.status)
        self.family.currentTextChanged.connect(self.populate);self.table.itemChanged.connect(self.toggle);self.table.itemSelectionChanged.connect(self.detail);self.compact.toggled.connect(self.options);self.labels.toggled.connect(self.options);self.controller.changed.connect(self.populate);self.populate()

    def reject(self):
        # prepare_host_close marks owned dialogs before finalizing the viewport.
        # Closing this panel alone keeps the user's visible symbol overlay.
        if getattr(self,'_native_close_requested',False):self.controller.shutdown()
        super().reject()

    def selected(self):
        item=self.table.item(self.table.currentRow(),0)
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else None

    def populate(self,*_):
        selected=self.selected();self._populating=True;self.table.setRowCount(0);family=self.family.currentText();shown=[]
        for symbol in self.controller.symbols:
            if family!='All families' and symbol.card.family!=family:continue
            row=self.table.rowCount();self.table.insertRow(row);shown.append(symbol)
            visible=QTableWidgetItem();visible.setData(Qt.ItemDataRole.UserRole,symbol.key);visible.setFlags(Qt.ItemFlag.ItemIsEnabled|Qt.ItemFlag.ItemIsSelectable|Qt.ItemFlag.ItemIsUserCheckable);visible.setCheckState(Qt.CheckState.Checked if self.controller.visible.get(symbol.key) else Qt.CheckState.Unchecked);self.table.setItem(row,0,visible)
            messages=[symbol.diagnostic,*symbol.warnings]
            if symbol.missing_nodes:messages.append(f'{len(symbol.missing_nodes)} missing or ambiguous node IDs')
            targets=f'{len(symbol.node_ids)} nodes'+(f' / {len(symbol.segments)} segments' if symbol.kind=='pressure' else '')
            values=[f'{symbol.card.keyword}/{symbol.card.native_id}',symbol.card.title,targets,f'{symbol.initial_magnitude:.12g}' if symbol.kind not in ('support','wall') and not symbol.diagnostic else '—',symbol.unit,'; '.join(m for m in messages if m) or 'Resolved']
            for col,value in enumerate(values,1):self.table.setItem(row,col,QTableWidgetItem(value))
            if symbol.key==selected:self.table.selectRow(row)
        self._populating=False
        refused=sum(bool(s.diagnostic) for s in self.controller.symbols)
        self.status.setText(self.controller.error or f'{len(self.controller.symbols)} cards; {refused} unresolved. '+('3D viewport unavailable; native definitions remain inspectable.' if self.controller.overlay is None else 'Symbols do not change native cards or mesh selection.'))
        self.detail()

    def detail(self):
        key=self.selected();symbol=next((s for s in self.controller.symbols if s.key==key),None)
        if symbol is None:self.details.clear();return
        lines=[f'{symbol.card.keyword}/{symbol.card.native_id}',f'UUID: {symbol.card.card_id}',f'Target nodes: {len(symbol.node_ids)}']
        if symbol.code:lines.append('Constrained translations / rotations: '+symbol.code)
        if symbol.direction is not None:lines.append('Global unit direction: '+', '.join(f'{x:.9g}' for x in symbol.direction))
        if symbol.missing_nodes:lines.append('Missing or ambiguous nodes: '+', '.join(map(str,symbol.missing_nodes)))
        if symbol.wall:lines.append('Wall: '+str({k:v.tolist() if hasattr(v,'tolist') else v for k,v in symbol.wall.items()}))
        lines.extend([symbol.diagnostic,*symbol.warnings]);self.details.setPlainText('\n'.join(v for v in lines if v))

    def toggle(self,item):
        if not self._populating and item.column()==0:self.controller.set_visible(item.data(Qt.ItemDataRole.UserRole),item.checkState()==Qt.CheckState.Checked)

    def isolate(self):
        key=self.selected()
        if key is not None:self.controller.isolate(key)

    def color(self):
        key=self.selected()
        if key is None:return
        symbol=next(s for s in self.controller.symbols if s.key==key);color=QColorDialog.getColor(QColor(self.controller.colors.get(key,COLORS.get(symbol.kind,'#475569'))),self)
        if color.isValid():self.controller.set_color(key,color.name())

    def options(self):
        self.controller.compact=self.compact.isChecked();self.controller.labels=self.labels.isChecked();self.controller.redraw()


def install_symbols_action(host):
    if hasattr(host,'symbols_action'):return host.symbols_action
    action=QAction('Model symbols…',host);action.setObjectName('reconstruction.symbols')
    def show():
        if not hasattr(host,'symbols_controller'):host.symbols_controller=SymbolsController(host)
        if not hasattr(host,'symbols_dialog'):host.symbols_dialog=SymbolsDialog(host,host.symbols_controller)
        host.symbols_controller.refresh(force=True);host.symbols_dialog.show();host.symbols_dialog.raise_();return host.symbols_dialog
    action.triggered.connect(show);host.command_menus.get('View',host.command_menus.get('Model')).addAction(action);host.symbols_action=action;return action
