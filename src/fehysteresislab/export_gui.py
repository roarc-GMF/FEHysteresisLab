"""Export tab and diagnostics: tables, figures and ROI sensitivity."""

from __future__ import annotations
from pathlib import Path
from PySide6.QtWidgets import (
    QHBoxLayout,
    QMessageBox,
    QVBoxLayout,
    QGridLayout,
    QLabel,
    QCheckBox,
    QFileDialog,
    QPlainTextEdit,
    QGroupBox,
)
from .workflow import (
    roi_sensitivity,
)
from .physical import (
    FAMILIES,
    available_axes,
    export_dependencies,
    plan_dependency_exports,
)
from . import settings as app_settings
from .peakfit import export_peak_details
from .background import export_background_details
from .export_schema import export_frame


from .widgets import button


class ExportMixin:
    def build_export_tab(self):
        self.export_tab, self.export_layout = self.new_scroll_tab('Export')
        note = QLabel(
            'One text table per selected dependency, series and parameter family: X first, then physical values and their standard errors. Units are included in the column names.'
        )
        note.setWordWrap(True)
        self.export_layout.addWidget(note)
        group = QGroupBox('Parameter families')
        grid = QGridLayout(group)
        self.export_checks = {}
        for i, (key, label) in enumerate(FAMILIES.items()):
            w = QCheckBox(label)
            w.setChecked(True)
            grid.addWidget(w, i // 3, i % 3)
            self.export_checks[key] = w
        self.export_layout.addWidget(group)
        group = QGroupBox('Dependencies — one file per group and family')
        box = QVBoxLayout(group)
        self.export_axes = {}
        for key, label in [
            ('V_grupo_V', 'Vary nominal voltage at fixed frequency'),
            ('Emax_kVcm', 'Vary measured field at fixed frequency'),
            ('f_Hz', 'Vary frequency within the same amplitude series'),
            ('ciclo_acumulado', 'Accumulated-cycle dependence'),
        ]:
            w = QCheckBox(label)
            w.setChecked(True)
            box.addWidget(w)
            self.export_axes[key] = w
        self.export_layout.addWidget(group)
        self.export_marker_layout = box
        self.export_summary = QCheckBox(
            'Also export one combined parameter table (selected axes and families only)'
        )
        self.export_layout.addWidget(self.export_summary)
        self.export_pv = QCheckBox(
            'Additional peak diagnostics: parameters, models, fit samples and reconstructed curves'
        )
        self.export_layout.addWidget(self.export_pv)
        self.export_bg = QCheckBox(
            'Additional advanced-background diagnostics: samples, coefficients and curves'
        )
        self.export_layout.addWidget(self.export_bg)
        self.export_only_approved = QCheckBox('Export approved files only')
        self.export_layout.addWidget(self.export_only_approved)
        self.build_publication_controls()
        note = QLabel(
            'Missing errors are NaN. Energy estimates do not receive invented uncertainties. Display smoothing does not change exported parameters. Save .hlab to preserve signals and regions.'
        )
        note.setWordWrap(True)
        self.export_layout.addWidget(note)
        row = QHBoxLayout()
        preview = button('Preview files', self.preview_export)
        preview.setToolTip('List the files that the current choices would write, without writing them.')
        row.addWidget(preview)
        row.addWidget(button('Export tables and figures…', self.export_selection), 1)
        self.export_layout.addLayout(row)
        self.export_log = QPlainTextEdit()
        self.export_log.setReadOnly(True)
        self.export_log.setMinimumHeight(140)
        self.export_layout.addWidget(self.export_log, 1)
        self.export_only_approved.toggled.connect(lambda *_: self.refresh_export_availability())

    def export_results_selected(self):
        """Results of the checked files that pass the approval filter."""
        self.ensure_selected_results()
        results = []
        for uid, result in self.results.items():
            if uid not in self.selected:
                continue
            review = self.reviews[uid]
            if self.export_only_approved.isChecked() and (not review.approved):
                continue
            results.append(result)
        return results

    def refresh_export_availability(self):
        """Disable dependency axes that have no value in any checked file."""
        if not hasattr(self, 'export_axes'):
            return
        results = self.export_results_selected()
        available = set(available_axes(results, list(self.export_axes))) if results else set(self.export_axes)
        for axis, box in self.export_axes.items():
            ok = axis in available
            box.setEnabled(ok)
            tip = box.toolTip().split('\n\n')[0] if box.toolTip() else ''
            box.setToolTip(
                tip if ok else (tip + '\n\n' if tip else '') + 'No checked file has values for this axis.'
            )

    def export_plan(self, results):
        """[(relative path, description)] for the current export choices."""
        families = [key for key, chk in self.export_checks.items() if chk.isChecked()]
        axes = [key for key, chk in self.export_axes.items() if chk.isChecked() and chk.isEnabled()]
        plan = [
            (path, 'table')
            for path, _ in plan_dependency_exports(results, families, axes, self.export_summary.isChecked())
        ]
        if self.export_pv.isChecked():
            plan.append(
                (
                    Path('Peak_diagnostics') / '…',
                    'detailed peak tables (when available)',
                )
            )
        if self.export_bg.isChecked():
            plan.append(
                (
                    Path('Background_diagnostics') / '…',
                    'detailed background tables (when available)',
                )
            )
        if self.export_png.isChecked():
            plan.extend((path, 'figure') for _, path in self.plan_publication_batch())
        return plan

    def preview_export(self):
        results = self.export_results_selected()
        if not results:
            self.export_log.setPlainText('No checked file has a confirmed and analyzed period.')
            return
        try:
            plan = self.export_plan(results)
        except ValueError as exc:
            self.export_log.setPlainText(str(exc))
            return
        tables = sum(1 for _, kind in plan if kind == 'table')
        figures = sum(1 for _, kind in plan if kind == 'figure')
        self.export_log.setPlainText(
            f'Preview: {tables} table(s) and {figures} figure(s) from {len(results)} measurement(s).\n'
            + '\n'.join(
                f'{path.as_posix()}' + ('' if kind in ('table', 'figure') else f'  ({kind})')
                for path, kind in plan
            )
        )

    def export_selection(self):
        self.ensure_selected_results()
        results = []
        for uid, result in self.results.items():
            if uid not in self.selected:
                continue
            review = self.reviews[uid]
            if self.export_only_approved.isChecked() and (not review.approved):
                continue
            result.summary.update(
                aprovado=review.approved,
                ajustes_confirmados=review.fits_confirmed,
                fundo_confirmado=review.baseline_confirmed,
            )
            results.append(result)
        families = [key for key, chk in self.export_checks.items() if chk.isChecked()]
        axes = [key for key, chk in self.export_axes.items() if chk.isChecked() and chk.isEnabled()]
        if not results:
            self.message('Select files with a confirmed and analyzed period.', True)
            return
        if not families:
            self.message('Choose at least one parameter family.', True)
            return
        if not axes and not (
            self.export_summary.isChecked()
            or self.export_pv.isChecked()
            or self.export_bg.isChecked()
            or self.export_png.isChecked()
        ):
            self.message(
                'Choose a dependency axis, an additional table or a figure to export.',
                True,
            )
            return
        folder = QFileDialog.getExistingDirectory(
            self, 'Choose an export folder', app_settings.last_folder('export')
        )
        if not folder:
            return
        app_settings.remember_folder(folder, 'export')
        try:
            existing = [
                p
                for p, kind in self.export_plan(results)
                if kind in ('table', 'figure') and (Path(folder) / p).exists()
            ]
        except ValueError:
            existing = []
        if existing:
            reply = QMessageBox.question(
                self,
                'Replace existing files?',
                f'{len(existing)} file(s) in this folder will be replaced, for example:\n'
                + '\n'.join(p.as_posix() for p in existing[:8]),
                QMessageBox.Yes | QMessageBox.Cancel,
                QMessageBox.Cancel,
            )
            if reply != QMessageBox.Yes:
                return
        try:
            files = export_dependencies(
                results,
                folder,
                families,
                axes,
                include_summary=self.export_summary.isChecked(),
            )
            if self.export_pv.isChecked():
                files.extend(export_peak_details(results, folder))
            if self.export_bg.isChecked():
                files.extend(export_background_details(results, folder))
            if self.export_png.isChecked():
                files.extend(self.save_publication_batch(folder))
            skipped = len(self.selected) - len(results)
            self.export_log.setPlainText(
                f'{len(files)} files exported; {len(results)} measurements; {skipped} selected file(s) lack results or were excluded by the approval filter.\n'
                + '\n'.join((str(p) for p in files))
            )
            self.message(
                f'Export completed: tables grouped by series and family, and figures using the selected style. {len(results)} measurements.'
            )
        except Exception as exc:
            self.message(str(exc), True)

    def run_sensitivity(self):
        result = self.result()
        if not result:
            self.message('Apply the fits before testing ROI sensitivity.')
            return
        try:
            frame = roi_sensitivity(result)
            self.quality.setPlainText(
                'Diagnostic perturbations; these are not confidence intervals.\n'
                + export_frame(
                    frame[
                        [
                            'tipo',
                            'parametro',
                            'fator_largura',
                            'fator_N',
                            'valor_referencia',
                            'valor',
                            'diferenca',
                        ]
                    ]
                ).to_string(index=False)
            )
            self.message('Sensitivity results are ready for text export.')
        except Exception as exc:
            self.message(str(exc), True)

    def update_quality(self):
        result = self.result()
        if not result:
            return
        s = result.summary
        self.quality.setPlainText(
            f'D closure: {s["fechamento_D_rel"]:.2%} | E closure: {s["fechamento_E_rel"]:.2%} | period deviation: {s["desvio_T_sugerido_rel"]:.2%}\nPath work = {s["W_caminho_assinado_Jcm3"]:.6g} J/cm³; geometrically closed work = {s["W_ciclo_fechado_assinado_Jcm3"]:.6g} J/cm³.\nWarnings and limitations:\n'
            + '\n'.join(('• ' + w for w in result.warnings))
        )
