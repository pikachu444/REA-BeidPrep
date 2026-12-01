"""Explicit experimental capability selector using the user's executable fields."""
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..application.solver_capabilities import (EXPERIMENTAL_PYRAMID_LABEL,
    EXPERIMENTAL_PYRAMID_LIMITS, EXPERIMENTAL_PYRAMID_PROFILE_ID, select_solver_profile)


class SolverProfileSelector(QWidget):
    def __init__(self, starter_edit, engine_edit, *, counts=lambda:(1,1), parent=None):
        super().__init__(parent)
        self._starter, self._engine, self._counts = starter_edit, engine_edit, counts
        layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0)
        row=QHBoxLayout();layout.addLayout(row)
        self.profile=QComboBox();self.profile.setObjectName("solver.experimental_profile")
        self.profile.addItem("기본 실행 · Pyramid5 실험 미사용", "")
        self.profile.addItem(EXPERIMENTAL_PYRAMID_LABEL, EXPERIMENTAL_PYRAMID_PROFILE_ID)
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
        self._set_note(EXPERIMENTAL_PYRAMID_LIMITS if selected else
                          "기존 solver 실행을 사용합니다. 실험 Pyramid5가 필요한 모델은 별도 프로필을 선택해야 합니다.")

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
                self._set_note("검증된 실험 Starter·Engine 쌍을 확인했습니다. 실행 직전에 다시 확인합니다.\n"+EXPERIMENTAL_PYRAMID_LIMITS)
        except Exception as exc:
            self._set_note(str(exc)+"\n"+EXPERIMENTAL_PYRAMID_LIMITS)
