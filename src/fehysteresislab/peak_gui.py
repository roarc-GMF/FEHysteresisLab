"""Peak fitting tab: pseudo-Voigt peaks of the J–E switching current."""

from __future__ import annotations
import copy
import numpy as np
import pandas as pd
from PySide6.QtWidgets import (
    QWidget,
    QHBoxLayout,
    QLabel,
    QComboBox,
    QTableWidgetItem,
    QPlainTextEdit,
    QFormLayout,
    QStackedWidget,
)
from matplotlib.widgets import SpanSelector
from .workflow import (
    extract_loop,
)
from .physical import (
    current_scale,
)
from .peakfit import configuration as peak_configuration, extended_models
from .multipeak import enabled as multi_enabled

COLORS = ['#17658a', '#cc6e2e', '#668538', '#9b507e', '#4d78b7', '#b94d55']


from .widgets import button, spin, integer, current_scale_control


class PeakMixin:
    def build_peak_tab(self):
        self.pv_tab, self.pv_layout = self.new_tab('Peak fitting')
        self.pv_splitter, left, self.pv_plot = self.fit_panel(self.pv_layout)
        self.pv_plot.square = True
        self.pv_status = QLabel()
        self.pv_status.setWordWrap(True)
        self.pv_status.setStyleSheet(
            'QLabel {color: #edf3fa; background: #203149; padding: 8px; border: 1px solid #526b86;}'
        )
        self.pv_plot.layout().insertWidget(1, self.pv_status)
        scale_row = QWidget()
        scale_layout = QHBoxLayout(scale_row)
        scale_layout.setContentsMargins(4, 2, 4, 2)
        scale_layout.addWidget(QLabel('Plot scale'))
        self.pv_current_scale = current_scale_control(self.render_peak)
        scale_layout.addWidget(self.pv_current_scale)
        scale_layout.addStretch()
        self.pv_plot.layout().insertWidget(2, scale_row)
        note = QLabel(
            'Fit J–E peaks here. Select a branch, set its peak status and drag its common fitting range. Advanced-background ranges can also be defined in J–E background.'
        )
        note.setWordWrap(True)
        left.addWidget(note)
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.WrapLongRows)
        left.addLayout(form)
        self.pv_source = QComboBox()
        self.pv_source.addItem('Individual branch backgrounds', 'branches')
        self.pv_source.addItem('Joint σ / ε / J₀ background', 'joint')
        self.pv_source.addItem('Advanced g(E) / ε or independent background', 'background')
        self.pv_window = integer(1, 1, 99999)
        self.pv_window.setToolTip(
            'Additional moving averaging of the fitted residual, separately for each branch. Does not alter the J–E background. One disables additional averaging.'
        )
        form.addRow('Residual source', self.pv_source)
        form.addRow('Additional fit moving average', self.pv_window)
        self.pv_target = QComboBox()
        self.pv_target.addItem('Increasing branch (+)', 1)
        self.pv_target.addItem('Decreasing branch (−)', -1)
        left.addWidget(QLabel('Branch / common fitting range'))
        left.addWidget(self.pv_target)
        self.pv_editor = QStackedWidget()
        left.addWidget(self.pv_editor)
        self.pv_widgets = {}
        for sign in (1, -1):
            panel = QWidget()
            f = QFormLayout(panel)
            f.setContentsMargins(0, 8, 0, 8)
            f.setRowWrapPolicy(QFormLayout.WrapLongRows)
            mode = QComboBox()
            for label, key in [
                ('Do not analyze this branch', 'off'),
                ('Fit a pseudo-Voigt peak', 'fit'),
                ('No visible peak', 'none'),
            ]:
                mode.addItem(label, key)
            lo = spin(-300)
            hi = spin(300)
            n = integer(400, 0, 50000)
            local = QComboBox()
            for label, key in [
                ('No local background', 'zero'),
                ('Auxiliary constant', 'constant'),
                ('Auxiliary linear background', 'linear'),
            ]:
                local.addItem(label, key)
            polarity = QComboBox()
            polarity.addItem('Positive peak', 1)
            polarity.addItem('Negative peak', -1)
            polarity.setCurrentIndex(polarity.findData(sign))
            for label, w in [
                ('Status', mode),
                ('Minimum fit field (kV/cm)', lo),
                ('Maximum fit field (kV/cm)', hi),
                ('Fit samples N (0 = all)', n),
                ('Auxiliary background', local),
                ('Peak polarity', polarity),
            ]:
                f.addRow(label, w)
            self.pv_widgets[str(sign)] = dict(mode=mode, lo=lo, hi=hi, n=n, baseline=local, polarity=polarity)
            self.pv_editor.addWidget(panel)
            for w in [mode, local, polarity]:
                w.currentIndexChanged.connect(self.peak_edited)
            for w in [lo, hi, n]:
                w.valueChanged.connect(self.peak_edited)
        self.pv_target.currentIndexChanged.connect(self.pv_editor.setCurrentIndex)
        self.pv_target.currentIndexChanged.connect(self.edit_peaks)
        self.build_multi_controls(left)
        self.pv_mode = QComboBox()
        for label, key in [
            ('Signal and fitted model', 'current'),
            ('Fit residuals within the ROI', 'errors'),
        ]:
            self.pv_mode.addItem(label, key)
        left.addWidget(QLabel('Display'))
        left.addWidget(self.pv_mode)
        self.pv_mode.currentIndexChanged.connect(self.render_peak)
        self.pv_table = self.result_table(2, ['Branch', 'Status', 'Center / FWHM'])
        left.addWidget(self.pv_table)
        self.pv_details = QPlainTextEdit()
        self.pv_details.setReadOnly(True)
        self.pv_details.setMinimumHeight(165)
        self.pv_details.setMaximumHeight(290)
        left.addWidget(self.pv_details)
        note = QLabel(
            'ηL is the Lorentzian height fraction. The auxiliary background stays in the remainder. No visible peak does not mean zero polarization. A pseudo-Voigt profile alone does not identify a physical mechanism.'
        )
        note.setWordWrap(True)
        left.addWidget(note)
        left.addStretch()
        self.pv_edit = button('Edit J–E peaks', self.edit_peaks)
        left.footer.addWidget(self.pv_edit)
        left.footer.addWidget(button('Apply peak fit', self.apply_peak))
        left.footer.addWidget(button('Edit / export figure…', lambda: self.export_plot('peakfit')))
        left.footer.addWidget(
            button(
                'View contributions / reconstruction →',
                lambda: self.tabs.setCurrentWidget(self.contributions_tab),
            )
        )
        self.pv_source.currentIndexChanged.connect(self.peak_edited)
        self.pv_window.valueChanged.connect(self.peak_edited)

    def restore_peak_controls(self):
        if not self.review():
            return
        old = self.loading
        self.loading = True
        cfg = peak_configuration(self.review())
        self.pv_source.setCurrentIndex(self.pv_source.findData(cfg['source']))
        self.pv_window.setValue(cfg['window'])
        for sign, widgets in self.pv_widgets.items():
            branch = cfg['branches'][sign]
            for key in ['mode', 'baseline', 'polarity']:
                widgets[key].setCurrentIndex(widgets[key].findData(branch[key]))
            for key in ['lo', 'hi', 'n']:
                widgets[key].setValue(branch[key])
        self.loading = old
        self.restore_multi_controls()

    def sync_peak_controls(self):
        if not self.review() or not hasattr(self, 'pv_widgets'):
            return
        cfg = copy.deepcopy(self.review().peak_fit or {})
        branches = cfg.setdefault('branches', {})
        for sign, widgets in self.pv_widgets.items():
            branches.setdefault(sign, {}).update(
                {
                    key: w.currentData() if isinstance(w, QComboBox) else w.value()
                    for key, w in widgets.items()
                }
            )
        cfg.update(
            source=self.pv_source.currentData(),
            window=self.pv_window.value(),
            support='branch',
        )
        self.review().peak_fit = cfg

    def peak_edited(self, *_):
        if self.loading or not self.review():
            return
        self.push_undo()
        self.update_background_visibility()
        previous = self.result()
        if previous:
            self.pv_preview = (self.current_uid, previous)
        self.sync_peak_controls()
        self.review().approved = False
        self.dirty = True
        self.review().peak_fit.pop('comparison', None)
        self.restore_advanced_peak_controls()
        self.results.pop(self.current_uid, None)
        self.update_approval_state()
        self.set_stage_note(self.current_uid, 'changed')
        self.render_peak()
        self.restore_multi_controls()

    def span_peak(self, lo, hi):
        if hi <= lo or not self.review():
            return
        widgets = self.pv_widgets[str(self.pv_target.currentData())]
        old = self.loading
        self.loading = True
        widgets['lo'].setValue(lo)
        widgets['hi'].setValue(hi)
        widgets['mode'].setCurrentIndex(widgets['mode'].findData('fit'))
        self.loading = old
        self.peak_edited()
        self.message('Fit region changed. The model still extends to the branch field extrema.')

    def _select_peak_current(self):
        blocked = self.pv_mode.blockSignals(True)
        try:
            self.pv_mode.setCurrentIndex(self.pv_mode.findData('current'))
        finally:
            self.pv_mode.blockSignals(blocked)

    def edit_peaks(self, *_):
        if self.loading:
            return
        toolbar = self.pv_plot.toolbar
        mode = str(toolbar.mode)
        if mode == 'pan/zoom':
            toolbar.pan()
        elif mode == 'zoom rect':
            toolbar.zoom()
        self._select_peak_current()
        self.render_peak()

    def apply_peak(self):
        if not self.current_signal:
            return
        if not self.review().period_confirmed:
            self.message('Confirm a period first.')
            return
        if not self.review().baseline_confirmed or (
            self.bg_mode.currentData() != 'off' and self.bg_refine.isChecked()
        ):
            self.apply_je()
            self.render_peak()
            self.render_contributions()
            return
        if multi_enabled(self.review()):
            self.run_multi_analysis()
            return
        try:
            result = self.compute()
            self.pv_preview = None
            self.dirty = True
            self.render_peak()
            self.render_contributions()
            self.render_curves()
            self.render_comparison()
            if result.summary.get('PV_reconstrucao_disponivel'):
                self.message('Peaks fitted. Inspect fit quality, extrapolation and reconstruction imbalance.')
            elif not result.peak_fits.empty:
                self.message(
                    'Reconstruction unavailable. Check each branch status; peak regions remain editable in J–E.'
                )
            else:
                self.message('Pseudo-Voigt fitting is disabled for both branches.')
        except Exception as exc:
            self.message(str(exc), True)

    def render_peak(self, *_):
        if self.loading or not hasattr(self, 'pv_plot'):
            return
        if self.review() and multi_enabled(self.review()):
            self.render_multi_peak()
            return
        self.pv_table.setHorizontalHeaderLabels(['Branch', 'Status', 'Center / FWHM'])
        jscale, jlabel = current_scale(
            self.review().period if self.review() else 1.0,
            self.pv_current_scale.currentData(),
        )
        result = self.result()
        stale = result is None
        if result is None and self.pv_preview and (self.pv_preview[0] == self.current_uid):
            result = self.pv_preview[1]
        previous_span = getattr(self, 'pv_span', None)
        if previous_span is not None:
            previous_span.set_active(False)
            previous_span.disconnect_events()
        self.pv_span = None
        ax = self.pv_plot.axes()
        mode = self.pv_mode.currentData()
        details = []
        if mode not in ('current', 'errors'):
            self._select_peak_current()
            mode = 'current'
        if result is None:
            self._select_peak_current()
            self.pv_status.setText(
                'Measured-current preview. Set the regions and click Apply to recompute the background and peaks.'
            )
            if self.current_signal:
                try:
                    preview, _ = extract_loop(self.current_signal, self.review())
                    ax.plot(
                        preview.E_kVcm,
                        preview.J_uAcm2 * jscale,
                        label='Measured J • background pending',
                        color=COLORS[0],
                    )
                    ax.set(xlabel='E (kV/cm)', ylabel=jlabel, title='Define peak regions')
                    self.pv_span = SpanSelector(
                        ax,
                        self.span_peak,
                        'horizontal',
                        useblit=True,
                        props={'alpha': 0.17, 'facecolor': '#d77b2f'},
                        interactive=True,
                    )
                except ValueError as exc:
                    ax.text(
                        0.5,
                        0.5,
                        str(exc),
                        transform=ax.transAxes,
                        ha='center',
                        wrap=True,
                    )
            for i, sign in enumerate((1, -1)):
                for j, value in enumerate(
                    (
                        'Increasing' if sign == 1 else 'Decreasing',
                        'waiting for J–E background',
                        '—',
                    )
                ):
                    self.pv_table.setItem(i, j, QTableWidgetItem(value))
            self.pv_details.clear()
            self.pv_plot.draw()
            return
        c = result.curve
        source = self.pv_source.currentData()
        column = {
            'branches': 'J_residual_ramos_uAcm2',
            'joint': 'J_residual_conjunto_uAcm2',
            'background': 'J_bg_residual_uAcm2',
        }.get(source, '')
        notice = ''
        if mode != 'current':
            if stale:
                notice = 'Settings changed. Edit the J–E ranges and click Apply peak fit to recompute.'
            elif mode == 'errors':
                if result.peak_fit_points.empty:
                    notice = (
                        'No fitted points yet. Set a range and enable peak fitting for the selected branch.'
                    )
            if notice:
                self._select_peak_current()
                mode = 'current'
                details.append(notice)
        residual_available = {
            sign: column in c and np.isfinite(c.loc[c.ramo == sign, column]).any() for sign in (1, -1)
        }
        if not all(residual_available.values()):
            missing = 'The selected background is unavailable. Apply it in the J–E tab. The measured current below has not been background-subtracted.'
            notice = (notice + ' ' + missing).strip()
            details.append(missing)
        self.pv_status.setText(
            notice
            or (
                'Settings changed. Edit the J–E ranges and apply the peak fit again.'
                if stale
                else 'Select a branch, drag its fitting range and apply. Contributions and reconstruction are in Contributions.'
                if mode == 'current'
                else 'Choose Edit J–E peaks to return to region selection.'
            )
        )
        if mode == 'current':
            for sign, color in [(1, COLORS[0]), (-1, COLORS[1])]:
                part = c[c.ramo == sign].sort_values('E_kVcm')
                if residual_available[sign]:
                    ax.plot(
                        part.E_kVcm,
                        part[column] * jscale,
                        color='.72',
                        lw=0.6,
                        label=f'Measured residual {sign:+}',
                    )
                elif 'J_uAcm2' in part:
                    ax.plot(
                        part.E_kVcm,
                        part.J_uAcm2 * jscale,
                        color=color,
                        lw=0.8,
                        label=f'Measured J {sign:+} (without background subtraction)',
                    )
                if not stale and 'J_pv_suave_uAcm2' in part:
                    ax.plot(
                        part.E_kVcm,
                        part.J_pv_suave_uAcm2 * jscale,
                        color=color,
                        lw=1.1,
                        label=f'Filtered residual {sign:+}',
                    )
                    ax.plot(
                        part.E_kVcm,
                        part.J_pv_resto_uAcm2 * jscale,
                        color=color,
                        alpha=0.55,
                        lw=0.8,
                        label=f'Remainder {sign:+}',
                    )
            if not stale and (not result.peak_fits.empty):
                ext = extended_models(c, result.peak_fits, result.review.period)
                for sign, color in [(1, '#a52637'), (-1, '#6a3b93')]:
                    part = ext[ext.ramo == sign] if not ext.empty else ext
                    if part.empty:
                        continue
                    ax.plot(
                        part.E_kVcm,
                        part.J_pico_pv_uAcm2 * jscale,
                        '--',
                        color=color,
                        lw=1.6,
                        label=f'PV {sign:+} to branch field extrema',
                    )
                    ax.plot(
                        part.E_kVcm,
                        np.where(part.dentro_ROI, part.J_pico_pv_uAcm2 * jscale, np.nan),
                        color=color,
                        lw=2.2,
                    )
                    ax.plot(
                        part.E_kVcm,
                        np.where(part.dentro_ROI, part.J_modelo_local_uAcm2 * jscale, np.nan),
                        ':',
                        color='#303030',
                        lw=1.1,
                        label=f'PV and local background {sign:+} (ROI)',
                    )
                pts = result.peak_fit_points
                if not pts.empty:
                    ax.scatter(
                        pts.E_kVcm,
                        pts.J_ajuste_filtrada_uAcm2 * jscale,
                        s=7,
                        color='#353535',
                        alpha=0.45,
                        label='Fit samples',
                    )
            widgets = self.pv_widgets[str(self.pv_target.currentData())]
            ax.axvspan(
                widgets['lo'].value(),
                widgets['hi'].value(),
                color='#e0aa43',
                alpha=0.14,
                label='ROI of the selected branch',
            )
            ax.set(ylabel=jlabel, title='Fitted peak and remaining current')
            self.pv_span = SpanSelector(
                ax,
                self.span_peak,
                'horizontal',
                useblit=True,
                props={'alpha': 0.17, 'facecolor': '#d77b2f'},
                interactive=True,
            )
        elif mode == 'errors':
            if not stale and (not result.peak_fit_points.empty):
                for sign, color in [(1, COLORS[0]), (-1, COLORS[1])]:
                    part = result.peak_fit_points[result.peak_fit_points.ramo == sign]
                    ax.scatter(
                        part.E_kVcm,
                        part.residuo_ajuste_uAcm2 * jscale,
                        s=8,
                        color=color,
                        label=f'Branch {sign:+}',
                    )
            ax.set(
                ylabel=jlabel.replace('J', 'Residual J', 1),
                title='Measured residual − local model within ROI',
            )
        if stale:
            details.append('Settings changed. Previous results are inactive until recomputed.')
            cfg = peak_configuration(self.review())
            for i, sign in enumerate((1, -1)):
                branch_mode = cfg['branches'][str(sign)]['mode']
                state = {
                    'fit': 'fit pending • apply',
                    'none': 'no peak declared • apply',
                    'off': 'not analyzed',
                }[branch_mode]
                for j, value in enumerate(('Increasing' if sign == 1 else 'Decreasing', state, '—')):
                    self.pv_table.setItem(i, j, QTableWidgetItem(value))
                details.append(('Increasing' if sign == 1 else 'Decreasing') + ': ' + state)
        else:
            for i, sign in enumerate((1, -1)):
                self.pv_table.setItem(i, 0, QTableWidgetItem('Increasing' if sign == 1 else 'Decreasing'))
                rows = (
                    result.peak_fits[result.peak_fits.ramo == sign]
                    if not result.peak_fits.empty
                    else pd.DataFrame()
                )
                if rows.empty:
                    self.pv_table.setItem(i, 1, QTableWidgetItem('not analyzed'))
                    self.pv_table.setItem(i, 2, QTableWidgetItem('—'))
                    continue
                row = rows.iloc[0]
                self.pv_table.setItem(i, 1, QTableWidgetItem(str(row.status)))
                self.pv_table.setItem(
                    i,
                    2,
                    QTableWidgetItem(
                        f'{row.get("E_centro_kVcm", np.nan):.4g} / {row.get("FWHM_kVcm", np.nan):.4g}'
                        if row.get('resolvido')
                        else '—'
                    ),
                )
                details.append(f'Branch {sign:+}: {row.status}')
                if row.get('resolvido'):
                    details.extend(
                        [
                            f'  Peak J = {row.altura_uAcm2:.6g} ± {row.get("altura_se_uAcm2", np.nan):.2g} µA/cm²',
                            f'  Center E = {row.E_centro_kVcm:.6g} ± {row.get("E_centro_se_kVcm", np.nan):.2g} kV/cm',
                            f'  FWHM = {row.FWHM_kVcm:.6g} ± {row.get("FWHM_se_kVcm", np.nan):.2g} kV/cm; ηL = {row.eta_L:.4g}',
                            f'  ROI charge/area = {row.Q_pico_ROI_uCcm2:.6g} µC/cm²',
                            f'  Extended branch charge/area = {row.Q_pico_ramo_extrapolado_uCcm2:.6g} ± {row.get("Q_pico_ramo_extrapolado_se_uCcm2", np.nan):.2g} µC/cm²',
                            f'  Time span across FWHM = {row.duracao_FWHM_s:.6g} s; R² = {row.R2:.5g}; N = {row.N_usado}',
                        ]
                    )
                if np.isfinite(row.get('Q_restante_ramo_uCcm2', np.nan)):
                    details.append(
                        f'  Signed remaining charge = {row.Q_restante_ramo_uCcm2:.6g}; absolute = {row.Q_restante_absoluta_ramo_uCcm2:.6g} µC/cm²'
                    )
                if row.get('observacoes') and isinstance(row.observacoes, str):
                    details.append('  ' + row.observacoes)
            if 'PV_Q_desbalanco_ciclo_uCcm2' in result.summary:
                details.append(
                    f'Net peak charge per cycle = {result.summary["PV_Q_desbalanco_ciclo_uCcm2"]:.6g} µC/cm² (retained).'
                )
        self.pv_details.setPlainText('\n'.join(details))
        ax.set_xlabel('E (kV/cm)')
        ax.axhline(0, color='.6', lw=0.6)
        ax.grid(alpha=0.2)
        if ax.get_legend_handles_labels()[0]:
            ax.legend(fontsize=7, loc='upper left', bbox_to_anchor=(1.02, 1), borderaxespad=0)
        self.pv_plot.draw()
