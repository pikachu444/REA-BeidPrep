"""Saved Netgen boundary selection, generation and existing candidate review."""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, QThreadPool, Qt
from PySide6.QtWidgets import QFileDialog, QLabel

from ..application.netgen_hybrid import (generate_hybrid_from_netgen_boundary,
                                         read_saved_netgen_hybrid_candidate)
from ..reconstruction.cad_mesh_archive import CadMeshArchive
from .mesh_workflow import MeshCandidateDialog
from .shell import FileTask


class NetgenBoundaryHybridDialog(MeshCandidateDialog):
    """Reuse the established part review, material/property and adoption flow.

    Loading/generating is transactional: a failure or cancellation retains the
    previous valid candidate and preview. A document change discards late results.
    """
    def __init__(self, session, parent=None, *, enable_viewport=True, language=None, theme_mode=None):
        self._boundary_ready = False
        self.archive = None
        self.archive_path = None
        self._operation = None
        self._pending_path = None
        self.worker_timeout = 400.
        super().__init__(session, parent, enable_viewport=enable_viewport, language=language,
                         theme_mode=theme_mode, initial_source_kind="hybrid_hex_core")
        self.boundary_summary = QLabel()
        self.boundary_summary.setWordWrap(True)
        self.boundary_summary.setTextFormat(Qt.PlainText)
        self.form.insertRow(3, self.boundary_summary)
        with QSignalBlocker(self.hybrid_topology):
            for key in ("auto", "single"):
                self.hybrid_topology.removeItem(self.hybrid_topology.findData(key))
            self.hybrid_topology.setCurrentIndex(self.hybrid_topology.findData("assembly"))
        self.core_size.setText("3")
        self.boundary_size.setText("3")
        self.source.setReadOnly(True)
        self._boundary_ready = True
        self._labels()
        self._running(False)

    def _labels(self):
        if not self._boundary_ready:
            return
        ko = self._ko()
        self.setWindowTitle("저장된 CAD 경계로 하이브리드 메시" if ko else "Hybrid from saved CAD boundary")
        self.source_kind.hide()
        self._source_kind_label.hide()
        self.source_unit.hide()
        self._source_unit_label.hide()
        self.source_label.setText("저장된 Netgen 경계" if ko else "Saved Netgen boundary")
        self._boundary_size_label.setText("Tet 내부 크기 상한" if ko else "Tet interior size limit")
        self.boundary_size.setPlaceholderText("양수 내부 크기장 상한" if ko else "Positive volume size-field limit")
        self.generate_button.setText("저장 경계로 생성" if ko else "Generate from saved boundary")
        self.open_button.setText("저장된 결과 열기…" if ko else "Open saved hybrid result…")
        for index in range(self.hybrid_topology.count()):
            independent = self.hybrid_topology.itemData(index) == "independent"
            self.hybrid_topology.setItemText(index,
                ("독립 부품 — 접촉/중첩 유지" if independent else "기존 공유 경계 유지") if ko else
                ("Independent parts — retain contacts/overlap" if independent else "Preserve existing conformal interfaces"))
        self.pick_hint.setText(
            "저장된 삼각형 경계와 원형을 검증한 뒤 코어와 체적을 생성합니다. 원래 표면의 크기와 분할은 유지됩니다."
            if ko else "Verify the saved triangular boundary and original CAD, then build the core and volume. The saved surface remains fixed.")
        if self.archive is None:
            self.boundary_summary.setText("저장 패키지의 archive.json 또는 report.json을 선택하세요." if ko else
                                          "Choose archive.json or report.json from a saved CAD mesh package.")

    def apply_ui_language(self, lang):
        super().apply_ui_language(lang)
        self._labels()

    def _source_controls(self):
        super()._source_controls()
        self._labels()

    def _running(self, value):
        super()._running(value)
        if self._boundary_ready:
            self.source_kind.setEnabled(False)
            self.source_unit.setEnabled(False)
            self.generate_button.setEnabled(not value and self.archive is not None)

    def _sync_adoption(self):
        super()._sync_adoption()
        if self.candidate is not None and any(self.session.describe().get(key) != self._stamp.get(key)
                for key in ("document_id", "revision", "document_epoch")):
            self.adopt_button.setEnabled(False)

    def _session_changed(self, event):
        super()._session_changed(event)
        if not self._adopting and self._task is not None and hasattr(self, "_pending_stamp") and any(
                event.get(key) != self._pending_stamp.get(key) for key in ("document_id", "revision", "document_epoch")):
            self._cancel.set()
        self._sync_adoption()

    def _start(self, function):
        if self._adopting or self._reviewing:
            return super()._start(function)
        if self._task is not None:
            return False
        self._pending_stamp = self.session.describe()
        self._cancel.clear()
        self.error.clear()
        self._running(True)
        task = self._task = FileTask(function)
        task.signals.complete.connect(self._completed)
        task.signals.failed.connect(self._failed)
        self.error.setText("읽기·검사 중…" if self._ko() else "Reading and checking…")
        QThreadPool.globalInstance().start(task)
        return True

    def browse_source(self, path=None):
        if self._task is not None:
            return False
        if not isinstance(path, (str, Path)):
            path, _ = QFileDialog.getOpenFileName(self, "Open saved Netgen CAD boundary", "",
                                                "Saved CAD mesh (archive.json report.json)")
        if not path:
            return False
        self._operation, self._pending_path = "boundary", str(Path(path).expanduser().resolve())
        selected = self._pending_path
        return self._start(lambda: CadMeshArchive.load(selected, self._cancel))

    def generate(self):
        if self.archive is None or self._task is not None:
            return False
        try:
            settings = dict(core_size=self.core_size.numeric_value(), tet_size=self.boundary_size.numeric_value(),
                safety_margin=self.safety_margin.numeric_value(), allow_tet_fallback=self.allow_tet_fallback.isChecked(),
                adaptive_core=self.adaptive_core.isChecked(),
                interface_policy="independent" if self.hybrid_topology.currentData() == "independent" else "conformal",
                length_unit=self.archive.mesh.report["coordinate_unit"], timeout=self.worker_timeout)
            source, output = self.archive_path, self.output.text().strip()
            if not output:
                raise ValueError("Choose a folder for the complete result and resumable checkpoints.")
        except Exception as error:
            self._show_error(error)
            return False
        self._operation = "generate"
        started = self._start(lambda: generate_hybrid_from_netgen_boundary(source, output,
                                                cancel_event=self._cancel, **settings))
        if started:
            self.error.setText("생성 중 — 완료 경계·부품 단계는 재개용으로 저장됩니다." if self._ko() else
                               "Generating — completed boundary and part stages are saved for resuming.")
        return started

    def open_candidate(self, path=None):
        if self._task is not None:
            return False
        if not isinstance(path, (str, Path)):
            path, _ = QFileDialog.getOpenFileName(self, "Open saved boundary-hybrid result", "", "Hybrid result (report.json)")
        if not path:
            return False
        self._operation = "recover"
        boundary, output = self.archive_path, self.output.text().strip()
        return self._start(lambda: read_saved_netgen_hybrid_candidate(path, output,
            boundary_package=boundary, cancel_event=self._cancel))

    def _completed(self, value):
        if self._adopting or self._reviewing:
            return super()._completed(value)
        self._task = None
        self._running(False)
        if self._closing:
            return super().reject()
        current = self.session.describe()
        changed = any(current.get(key) != self._pending_stamp.get(key) for key in ("document_id", "revision", "document_epoch"))
        if changed or self._cancel.is_set():
            self.error.setText("문서가 변경되었거나 작업이 취소되어 새 결과를 적용하지 않았습니다." if self._ko() else
                               "The document changed or the operation was cancelled. The new result was not applied.")
            return
        if self._operation == "boundary":
            mesh = value.mesh
            if len(mesh.quads) or set(mesh.report["selected_face_ids"]) != set(range(mesh.report["face_count"])):
                self._show_error("Select a complete triangular boundary of closed CAD solids.")
                return
            if mesh.report["solid_count"] < 1:
                self._show_error("The saved boundary has no closed CAD solid.")
                return
            self._invalidate_candidate()
            self.archive, self.archive_path = value, self._pending_path
            with QSignalBlocker(self.source):
                self.source.setText(self.archive_path)
            report = mesh.report
            note = ("원래 생성 설정 미기록" if self._ko() else "Original generation settings were not recorded") if value.options is None else (
                "원래 생성 설정 보존" if self._ko() else "Original generation settings retained")
            self.boundary_summary.setText(f"{report['solid_count']:,} solids · {report['face_count']:,} CAD faces · "
                f"{len(mesh.triangles):,} fixed triangles · {report['coordinate_unit']}\n{note}")
            self.summary.setText("저장 경계를 불러왔습니다. 새 체적 메시를 생성하거나 저장된 결과를 여세요." if self._ko() else
                                 "Saved boundary loaded. Generate a new volume mesh or open a saved result.")
            self.error.clear()
            self._running(False)
            return
        old, stamp = self.candidate, dict(self._stamp)
        selections = [(box, box.currentData()) for box in (self.material, self.section, self.local_entity)]
        try:
            self.present_candidate(value)
            self.error.clear()
        except Exception as error:
            try:
                if old is not None:
                    self.present_candidate(old)
                    self._stamp = stamp
                    for box, selected in selections:
                        with QSignalBlocker(box):
                            box.setCurrentIndex(box.findData(selected))
                    self.highlight_entity()
                else:
                    self._invalidate_candidate()
            except Exception:
                self._invalidate_candidate()
            self._show_error(error)
        self._running(False)

    def _failed(self, error):
        if self._adopting or self._reviewing:
            return super()._failed(error)
        self._task = None
        self._running(False)
        if self._closing:
            return super().reject()
        self._show_error(error)

    def _present_candidate(self, candidate):
        super()._present_candidate(candidate)
        request = json.loads(next(Path(a.path) for a in candidate.native.assets if a.kind == "request").read_text())
        for edit, key in ((self.core_size, "core_size"), (self.boundary_size, "tet_size"), (self.safety_margin, "safety_margin")):
            with QSignalBlocker(edit):
                edit.setText(str(request.get(key, request["core_size"] if key == "tet_size" else 0.)))
        with QSignalBlocker(self.adaptive_core):
            self.adaptive_core.setChecked(request.get("adaptive_core", False))
        with QSignalBlocker(self.allow_tet_fallback):
            self.allow_tet_fallback.setChecked(request["allow_tet_fallback"])
        with QSignalBlocker(self.source):
            self.source.setText(self.archive_path or "")
        if {cell.element_type for cell in candidate.native.elements} == {4}:
            self.summary.setText(
                f"{len(candidate.native.nodes):,} nodes · {len(candidate.native.elements):,} Tet4 · {len(candidate.native.parts):,} solids\n"
                + ("명시적 순수 Tet4 대체 결과 · Hex8 0 · Pyramid5 0" if self._ko() else
                   "Explicit pure Tet4 fallback · Hex8 0 · Pyramid5 0")
                + ("\n" + self._independent_assembly_notice() if self.hybrid_topology.currentData() == "independent" else ""))
        self._labels()
