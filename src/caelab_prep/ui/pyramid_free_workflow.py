"""CAD-to-pyramid-free mesh, portable recovery and reviewed document adoption."""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import numpy as np
from PySide6.QtWidgets import QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QLineEdit, QPushButton

from ..application.pyramid_free import generate_pyramid_free_candidate, load_pyramid_free_candidate, write_calculix_include
from ..application.solver_capabilities import EXPERIMENTAL_SOLID_WEDGE_PROFILE_ID
from .reconstruction_tet_hex import TetHexConversionDialog


class _BoundaryCells(Sequence):
    def __init__(self, arrays):
        self.arrays = arrays
        self.ntri = len(arrays['triangles'])

    def __len__(self):
        return self.ntri + len(self.arrays['quads'])

    def __getitem__(self, index):
        if isinstance(index, slice):
            return [self[i] for i in range(*index.indices(len(self)))]
        if index < 0:
            index += len(self)
        if not 0 <= index < len(self):
            raise IndexError(index)
        name, kind, offset = ('triangles', 'triangle', 0) if index < self.ntri else ('quads', 'quad', self.ntri)
        row = index - offset
        return {'id': index + 1, 'type': kind, 'nodes': self.arrays['node_ids'][self.arrays[name][row]],
                'part_id': int(self.arrays[name + '_tags'][row]), 'resource_id': 'pyramid-free-boundary'}


class PyramidFreeMeshDialog(TetHexConversionDialog):
    """Share cancellation, revision guards, transactional preview and adoption."""
    def __init__(self, host, *, parent=None, enable_preview=True):
        self._controls_ready = False
        super().__init__(host, parent=parent, enable_preview=enable_preview)
        self.candidate_label = 'Pyramid-free CAD mesh'
        self.adoption_success_text = self._text(
            '검토한 Hex8·Wedge6·Tet4를 모두 모델에 적용했습니다. 실행 취소로 복원할 수 있습니다.',
            'Adopted every reviewed Hex8, Wedge6 and Tet4. Undo restores the previous model.')
        self.setWindowTitle(self._text('CAD 혼합 메시 · Hex8 / Wedge6 / Tet4', 'CAD mixed mesh · Hex8 / Wedge6 / Tet4'))
        self.layout().itemAt(0).widget().setText(self._text(
            '닫힌 단일 CAD 솔리드로 피라미드 없는 혼합 메시를 만듭니다. 좌표 단위는 mm입니다. '
            '생성·검사는 별도 프로세스에서 실행되며 완료한 초기 메시와 원 CAD는 자동 보관됩니다.',
            'Generate a pyramid-free mixed mesh from one closed CAD solid, in millimetres. '
            'Generation and checks run in an owned process; completed Tet stages and original CAD are retained.'))
        self.quality_mode.hide()
        controls = self.convert_button.parentWidget().layout()
        form = QFormLayout()
        self.source_path = QLineEdit()
        self.source_path.setObjectName('pyramid_free.source')
        browse = QPushButton(self._text('선택…', 'Browse…'))
        browse.clicked.connect(lambda: self.browse_source())
        self.source_browse = browse
        row = QHBoxLayout()
        row.addWidget(self.source_path, 1)
        row.addWidget(browse)
        form.addRow(self._text('CAD 파일', 'CAD file'), row)
        self.size = QDoubleSpinBox()
        self.size.setDecimals(4)
        self.size.setRange(.0001, 1e7)
        self.size.setValue(5.)
        self.size.setSuffix(' mm')
        form.addRow(self._text('최대 요소 크기', 'Maximum element size'), self.size)
        self.time_limit = QDoubleSpinBox()
        self.time_limit.setRange(10, 3600)
        self.time_limit.setValue(300)
        self.time_limit.setSuffix(' s')
        form.addRow(self._text('계산 제한 시간', 'Computation time limit'), self.time_limit)
        self.boundary_tolerance = QDoubleSpinBox()
        self.boundary_tolerance.setObjectName('pyramid_free.boundary_tolerance')
        self.boundary_tolerance.setDecimals(6)
        self.boundary_tolerance.setRange(0., 1000.)
        self.boundary_tolerance.setValue(0.)
        self.boundary_tolerance.setSuffix(' mm')
        self.boundary_tolerance.setToolTip(self._text(
            '0이면 경계점 이동 수리를 사용하지 않습니다. 양수이면 원 CAD 꼭짓점을 고정하고 이 공차 안에서만 경계점을 움직입니다. 결과에 실제 이동과 CAD 거리를 기록합니다.',
            'Zero disables boundary-node movement. A positive value permits movement within this tolerance while fixing original CAD vertices; actual movement and CAD distances are recorded.'))
        form.addRow(self._text('경계점 수리 허용오차', 'Boundary repair tolerance'), self.boundary_tolerance)
        controls.insertLayout(0, form)
        from .solver_profile import SolverExecutableSelection
        self.solver_selection = SolverExecutableSelection(self)
        controls.insertWidget(1, self.solver_selection)
        self.experimental_property = QPushButton(self._text('선택한 솔버용 속성 만들기', 'Create property for selected solver'))
        self.experimental_property.clicked.connect(self._create_experimental_property)
        controls.insertWidget(2, self.experimental_property)
        self.solver_selection.changed.connect(self._buttons)
        self.export_button = QPushButton(self._text('CalculiX 메시 내보내기…', 'Export CalculiX mesh include…'))
        self.export_button.setToolTip(self._text('재료·조건·해석 단계는 별도로 지정하는 메시 파일입니다.',
                                                'Mesh include; materials, conditions and analysis steps are assigned separately.'))
        self.export_button.clicked.connect(lambda: self.export_calculix())
        controls.insertWidget(4, self.export_button)
        self.property_label.setText(self._text('솔리드 해석 속성', 'Solid property'))
        self.material_label.setText(self._text('재료', 'Material'))
        self.convert_button.setText(self._text('메시 생성…', 'Generate mesh…'))
        self.open_button.setText(self._text('저장된 혼합 메시 열기…', 'Open saved mixed mesh…'))
        self.save_button.setText(self._text('메시와 원본 함께 저장…', 'Save complete package elsewhere…'))
        self.adopt_button.setText(self._text('검토한 모든 요소 적용', 'Adopt all reviewed elements'))
        self.cancel_button.setText(self._text('계산 취소', 'Cancel operation'))
        self.summary.setText(self._text('CAD를 선택하거나 저장된 혼합 메시를 여세요.',
                                       'Choose a CAD file or reopen a complete mixed-mesh package.'))
        self.status.setText('')
        self._controls_ready = True
        self._buttons()

    def _text(self, ko, en):
        return ko if getattr(self.host, 'ui_language', 'en') == 'ko' else en

    def _operation_text(self, operation):
        return {
            'convert': self._text('메시 생성 중… 완료 단계는 자동 보관됩니다.', 'Generating mesh… completed stages are retained.'),
            'load': self._text('원 CAD 경계와 저장 메시의 품질을 확인 중…', 'Checking original CAD boundaries and saved mesh quality…'),
            'save': self._text('원 CAD·초기 메시·완성 메시를 함께 저장 중…', 'Saving original CAD, Tet seed and completed mesh…'),
            'adopt': self._text('요소·해석 속성·좌표 정밀도를 확인하고 적용 중…', 'Checking elements, solver properties and native precision…'),
            'export': self._text('모든 요소와 좌표를 확인하여 CalculiX 메시를 저장 중…', 'Checking and exporting every element to CalculiX…'),
        }[operation]

    def _buttons(self):
        super()._buttons()
        if not self._controls_ready:
            return
        idle = self.task is None
        self.convert_button.setEnabled(idle)
        self.export_button.setEnabled(idle and self.candidate is not None and self.candidate.admissible)
        supported = self.solver_selection.selector.profile_id == EXPERIMENTAL_SOLID_WEDGE_PROFILE_ID
        self.adopt_button.setEnabled(self.adopt_button.isEnabled() and supported)
        self.adopt_button.setToolTip(self._text(
            'Wedge6 질량·응답 검증을 통과한 솔버 프로필을 선택하세요. CalculiX 메시 내보내기는 별도로 사용할 수 있습니다.',
            'Select the solver profile verified for Wedge6 mass and response. CalculiX mesh export is also available.'))
        self.experimental_property.setEnabled(idle and supported and self.candidate is not None)
        self.solver_selection.setEnabled(idle)
        for widget in (self.source_path, self.source_browse, self.size, self.time_limit, self.boundary_tolerance):
            widget.setEnabled(idle)

    def browse_source(self, path=None):
        if self.task is not None:
            return
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, self._text('CAD 열기', 'Open CAD'), '',
                                                'CAD (*.step *.stp *.brep)')
        if path:
            self.source_path.setText(str(Path(path).expanduser().resolve()))

    def convert(self, parent=None):
        if self.task is not None:
            return
        source = Path(self.source_path.text()).expanduser()
        if not source.is_file():
            self.status.setText(self._text('먼저 STEP 또는 BREP 파일을 선택하세요.', 'Choose a STEP or BREP file first.'))
            return
        parent = parent or QFileDialog.getExistingDirectory(self, self._text('완료 단계와 메시 저장 폴더', 'Save mesh and completed stages'))
        if parent:
            size, timeout, tolerance = self.size.value(), self.time_limit.value(), self.boundary_tolerance.value()
            self._start('convert', lambda: generate_pyramid_free_candidate(source, parent, size_mm=size,
                timeout=timeout, boundary_tolerance_mm=tolerance, cancel=self.cancel_event))

    def open_saved(self, path=None):
        if self.task is not None:
            return
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, self._text('저장 메시 열기', 'Open saved mesh'), '', 'Mixed mesh (report.json)')
        if path:
            self._start('load', lambda: load_pyramid_free_candidate(path, cancel=self.cancel_event))

    def _display(self):
        if self.viewport is None:
            return
        c, a = self.candidate, self.candidate.arrays
        used = np.unique(np.concatenate((a['triangles'].ravel(), a['quads'].ravel())))
        from ..application.storage import require_memory
        require_memory(96 * 1024**2 + 256 * len(used)
                       + 900 * (len(a['triangles']) + len(a['quads'])),
                       label='Complete CAD boundary display')
        self.viewport.set_mesh({'document_id': c.mesh_uuid, 'document_epoch': c.mesh_uuid,
            'revision': 0, 'projection_revision': 0, 'resource_revisions': {'pyramid-free-boundary': 0},
            'node_ids': a['node_ids'][used], 'points': a['points'][used], 'node_resources': {},
            'cells': _BoundaryCells(a)})
        self.viewport.render()
        if self.viewport._render_failed:
            raise ValueError(self._text('메시 외피를 표시하지 못했습니다.', 'The complete boundary could not be rendered.'))

    def _adoption_options(self):
        return {'solver_selection': self.solver_selection.selection()}

    def _create_experimental_property(self):
        try:
            if self.task is not None or self.candidate is None or self._candidate_stamp != self._stamp():
                raise ValueError(self._text('현재 모델에서 메시를 다시 여세요.', 'Reopen the candidate in the current model.'))
            selection = self.solver_selection.selection()
            if selection is None:
                raise ValueError(self._text('검증된 솔버 프로필을 먼저 선택하세요.', 'Choose the verified solver profile first.'))
            result = self.session.create_solid_property('Hex8 / Wedge6 / Tet4',
                element_family='solid_wedge6_experimental', solver_selection=selection,
                expected_document_id=self._candidate_stamp[0], expected_revision=self._candidate_stamp[2])
            self.property.addItem('Hex8 / Wedge6 / Tet4', result['card_id'])
            self.property.setCurrentIndex(self.property.findData(result['card_id']))
            self._candidate_stamp = self._stamp()
            self.status.setText(self._text('선택한 솔버에 맞는 해석 속성을 만들었습니다.', 'Created the property for the selected solver.'))
        except Exception as error:
            self.status.setText(str(error))
        self._buttons()

    def export_calculix(self, path=None):
        if self.task is not None or self.candidate is None:
            return
        if path is None:
            path, _ = QFileDialog.getSaveFileName(self, self._text('CalculiX 메시 저장', 'Save CalculiX mesh'), '', 'CalculiX include (*.inp)')
        if path:
            candidate = self.candidate
            self._start('export', lambda: write_calculix_include(candidate, path, cancel=self.cancel_event))

    def _artifact_complete(self, operation, result):
        if operation == 'export':
            return self._text(f'모든 Hex8·Wedge6·Tet4 저장 완료: {result}', f'Saved every Hex8, Wedge6 and Tet4: {result}')
        return self._text(f'원본과 메시 저장 완료: {result}', f'Saved complete source and mesh package: {result}')

    def _show_summary(self):
        c = self.candidate
        self.source_path.setText(next(asset.path for asset in c.assets if asset.kind == 'source'))
        if c.report.get('netgen_size_mm') is not None:
            self.size.setValue(c.report['netgen_size_mm'])
        self.boundary_tolerance.setValue(c.report.get('geometry_provenance', {}).get(
            'requested_tolerance_mm', c.report.get('requested_boundary_tolerance_mm', 0.)))
        q = c.audit['quality']
        counts = ' · '.join(f'{label}: {q[key]["count"]:,}' for label, key in
                            (('Hex8', 'hex8'), ('Wedge6', 'wedge6'), ('Tet4', 'tet4')))
        minimum = min(row['corner_sj'] for row in q.values())
        self.summary.setText(counts + '\n' + self._text(
            f'최소 요소 품질: {minimum:.6g} / 하한 0.025\n'
            f'Tet 품질: {q["tet4"]["minSICN"]:.6g} / 하한 0.08\n'
            f'원 CAD 대비 체적 오차: {100*c.audit["relative_volume_error"]:.4f}%\n'
            f'원 CAD 면 {c.audit["cad_faces"]:,}개를 모두 보존했습니다. 화면에는 전체 외피를 표시합니다.',
            f'Minimum corner Jacobian: {minimum:.6g} / limit 0.025\n'
            f'Tet SICN: {q["tet4"]["minSICN"]:.6g} / limit 0.08\n'
            f'CAD volume error: {100*c.audit["relative_volume_error"]:.4f}%\n'
            f'All {c.audit["cad_faces"]:,} CAD faces retained. Preview shows the complete exterior.'))
        geometry = c.report.get('geometry_provenance')
        if geometry is not None:
            distance = max(geometry['maximum_changed_node_curve_distance_mm'], geometry['maximum_changed_node_face_distance_mm'])
            self.summary.setText(self.summary.text() + '\n' + self._text(
                f'공차 수리 후보: 경계점 {geometry["changed_boundary_nodes_count"]:,}개 이동\n'
                f'변경한 점의 원 CAD 거리 최대 {distance:.6g} mm / 허용 {geometry["requested_tolerance_mm"]:.6g} mm\n'
                '원 CAD 파일과 꼭짓점은 보존했습니다.',
                f'Tolerance-repaired candidate: {geometry["changed_boundary_nodes_count"]:,} boundary nodes moved\n'
                f'Maximum changed-node CAD distance {distance:.6g} mm / permitted {geometry["requested_tolerance_mm"]:.6g} mm\n'
                'Original CAD file and vertices are preserved.'))
        self.status.setText(self._text(f'저장된 메시: {c.folder}', f'Saved mesh: {c.folder}'))
