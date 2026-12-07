"""Explicit experimental capability selector using the user's executable fields."""
from PySide6.QtCore import QSettings, Signal
from PySide6.QtWidgets import QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from ..application.solver_capabilities import (EXPERIMENTAL_PYRAMID_LABEL,
    EXPERIMENTAL_PYRAMID_LIMITS, EXPERIMENTAL_PYRAMID_PROFILE_ID, select_solver_profile,
    EXPERIMENTAL_SOLID_WEDGE_LABEL, EXPERIMENTAL_SOLID_WEDGE_LIMITS, EXPERIMENTAL_SOLID_WEDGE_PROFILE_ID)


class SolverProfileSelector(QWidget):
    selectionChanged = Signal()
    def __init__(self, starter_edit, engine_edit, *, counts=lambda:(1,1), parent=None):
        super().__init__(parent)
        self._starter, self._engine, self._counts = starter_edit, engine_edit, counts
        layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0)
        row=QHBoxLayout();layout.addLayout(row)
        self.profile=QComboBox();self.profile.setObjectName("solver.experimental_profile")
        self.profile.addItem("기본 실행 · 실험 solid 미사용", "")
        self.profile.addItem(EXPERIMENTAL_PYRAMID_LABEL, EXPERIMENTAL_PYRAMID_PROFILE_ID)
        self.profile.addItem(EXPERIMENTAL_SOLID_WEDGE_LABEL, EXPERIMENTAL_SOLID_WEDGE_PROFILE_ID)
        row.addWidget(self.profile,1)
        self.verify_button=QPushButton("실험 실행 파일 확인");row.addWidget(self.verify_button)
        self.note=QLabel();self.note.setWordWrap(True);layout.addWidget(self.note)
        self.profile.currentIndexChanged.connect(self._changed)
        starter_edit.textChanged.connect(self._changed);engine_edit.textChanged.connect(self._changed)
        self.verify_button.clicked.connect(self._verify)
        self._changed()

    @property
    def profile_id(self):
        return self.profile.currentData() or ""

    def set_profile_id(self, profile_id):
        index=self.profile.findData(profile_id or "")
        self.profile.setCurrentIndex(max(0,index))

    def _changed(self, *_):
        selected=bool(self.profile_id)
        self.verify_button.setVisible(selected)
        self._set_note(self._limits() if selected else
                          "기존 solver 실행을 사용합니다. 실험 solid가 필요한 모델은 해당 프로필을 선택해야 합니다.")
        self.selectionChanged.emit()

    def _limits(self):
        return (EXPERIMENTAL_SOLID_WEDGE_LIMITS if self.profile_id == EXPERIMENTAL_SOLID_WEDGE_PROFILE_ID
                else EXPERIMENTAL_PYRAMID_LIMITS)

    def _set_note(self, text):
        self.note.setText(text)
        self._fit_note()

    def _fit_note(self):
        height = self.note.heightForWidth(max(1, self.note.width()))
        lines = self.note.text().count("\n") + 1
        self.note.setMinimumHeight(max(height, lines * self.note.fontMetrics().lineSpacing()))
        self.layout().invalidate()
        self.setMinimumHeight(self.layout().minimumSize().height())
        self.updateGeometry()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_note()

    def selection(self):
        if not self.profile_id:return None
        processes,threads=self._counts()
        return select_solver_profile(self.profile_id,self._starter.text(),self._engine.text(),
                                     processes=processes,threads=threads)

    def _verify(self):
        try:
            if self.selection() is not None:
                self._set_note("검증된 실험 Starter·Engine 쌍을 확인했습니다. 실행 직전에 다시 확인합니다.\n"+self._limits())
        except Exception as exc:
            self._set_note(str(exc)+"\n"+self._limits())
        self.selectionChanged.emit()


class SolverExecutableSelection(QWidget):
    """The same explicit profile and executable choices in adoption/export."""
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        from ..product_identity import product_settings
        self.settings = product_settings("runtime", factory=QSettings)
        self.starter = QLineEdit(str(self.settings.value("solver/starter_exe", "")))
        self.engine = QLineEdit(str(self.settings.value("solver/engine_exe", "")))
        layout = QVBoxLayout(self); layout.setContentsMargins(0, 0, 0, 0)
        self.selector = SolverProfileSelector(self.starter, self.engine, parent=self)
        layout.addWidget(self.selector)
        self.paths = QWidget(); form = QFormLayout(self.paths)
        form.setContentsMargins(0, 0, 0, 0)
        for title, edit in (("Starter", self.starter), ("Engine", self.engine)):
            row = QHBoxLayout(); row.addWidget(edit, 1)
            button = QPushButton("찾기…")
            button.clicked.connect(lambda _=False, field=edit: self._browse(field))
            row.addWidget(button); form.addRow(title, row)
        layout.addWidget(self.paths)
        self.selector.selectionChanged.connect(self._changed)
        self._changed()

    def _changed(self):
        self.paths.setVisible(bool(self.selector.profile_id))
        self.changed.emit()

    def _browse(self, field):
        path, _ = QFileDialog.getOpenFileName(self, "실험 solver 실행 파일", field.text(), "모든 파일 (*)")
        if path: field.setText(path)

    def selection(self):
        selected = self.selector.selection()
        if selected is not None:
            self.settings.setValue("solver/starter_exe", selected.starter_executable)
            self.settings.setValue("solver/engine_exe", selected.engine_executable)
        return selected

    def set_selection(self, selected):
        if selected is None:
            self.selector.set_profile_id("")
        else:
            self.starter.setText(selected.starter_executable)
            self.engine.setText(selected.engine_executable)
            self.selector.set_profile_id(selected.profile_id)
