"""P–E fit and J–E background tabs: fit regions, fits and their plots."""

from __future__ import annotations
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QSplitter,
    QComboBox,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QFormLayout,
    QGroupBox,
    QScrollArea,
    QStackedWidget,
)
from matplotlib.widgets import SpanSelector
from .workflow import (
    extract_loop,
    suggest_regions,
    suggest_baselines,
    analyze_review,
    FIT_KEYS,
    draw_result,
)
from .physical import (
    current_scale,
    center_visual,
)
from .multipeak import enabled as multi_enabled

COLORS = ['#17658a', '#cc6e2e', '#668538', '#9b507e', '#4d78b7', '#b94d55']


from .widgets import ColumnTable, button, spin, integer, current_scale_control, Plot


class FitsMixin:
    def new_tab(self, title):
        w = QWidget()
        layout = QVBoxLayout(w)
        self.tabs.addTab(w, title)
        return (w, layout)

    def new_scroll_tab(self, title):
        """A tab whose content scrolls, so a tall page never forces a tall window."""
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        inner = QWidget()
        layout = QVBoxLayout(inner)
        scroll.setWidget(inner)
        self.tabs.addTab(scroll, title)
        return (scroll, layout)

    def fit_panel(self, layout):
        splitter = QSplitter(Qt.Horizontal)
        layout.addWidget(splitter, 1)
        host = QWidget()
        host.setMinimumWidth(300)
        host.setMaximumWidth(520)
        host_layout = QVBoxLayout(host)
        host_layout.setContentsMargins(0, 0, 0, 0)
        header = QVBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        host_layout.addLayout(header)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        host_layout.addWidget(scroll, 1)
        panel = QWidget()
        controls = QVBoxLayout(panel)
        scroll.setWidget(panel)
        controls.header = header
        controls.scroll = scroll
        controls.footer = host_layout
        splitter.addWidget(host)
        plot = Plot()
        plot.setMinimumWidth(330)
        splitter.addWidget(plot)
        splitter.setSizes([385, 750])
        splitter.setStretchFactor(1, 1)
        return (splitter, controls, plot)

    def result_table(self, rows, labels):
        table = ColumnTable(rows, len(labels))
        table.setHorizontalHeaderLabels(labels)
        table.verticalHeader().hide()
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        table.horizontalHeader().setStretchLastSection(True)
        table.setSelectionBehavior(QTableWidget.SelectRows)
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        table.setFixedHeight(41 + rows * 31)
        return table

    def build_fit_tabs(self):
        self.pe_tab, self.pe_layout = self.new_tab('P–E fits')
        self.pe_splitter, left, self.pe_plot = self.fit_panel(self.pe_layout)
        note = QLabel(
            'Review the suggested regions. Valid regions may be accepted as provided; adjust only the ranges that need correction.'
        )
        note.setWordWrap(True)
        left.addWidget(note)
        self.pe_target = QComboBox()
        self.pe_target.addItems(FIT_KEYS)
        left.addWidget(QLabel('Parameter to edit'))
        left.addWidget(self.pe_target)
        self.pe_editor = QStackedWidget()
        left.addWidget(self.pe_editor)
        self.pe_target.currentIndexChanged.connect(self.pe_editor.setCurrentIndex)
        self.pe_table = self.result_table(6, ['Parameter', 'Value ± SE', 'R² / N'])
        left.addWidget(self.pe_table)
        self.pe_table.cellClicked.connect(lambda row, col: self.pe_target.setCurrentIndex(row))
        left.footer.addWidget(button('Suggest regions', self.reset_regions))
        left.footer.addWidget(button('Confirm all P–E fits', self.apply_pe))
        left.footer.addWidget(button('Go to J–E →', lambda: self.tabs.setCurrentWidget(self.je_tab)))
        note = QLabel(
            'D = aE + b; Pr = b; Ec = −b/a. Psat is the extrapolated high-field tail intercept. SE is conditional on the fit and ROI.'
        )
        note.setWordWrap(True)
        left.addWidget(note)
        left.addStretch()
        self.je_tab, self.je_layout = self.new_tab('J–E background')
        self.je_splitter, left, self.je_plot = self.fit_panel(self.je_layout)
        filters = QWidget()
        filter_row = QHBoxLayout(filters)
        filter_row.setContentsMargins(4, 2, 4, 2)
        self.derivative = integer(9, 1, 99999)
        self.derivative.setSingleStep(2)
        self.moving = integer(1, 1, 99999)
        self.derivative.setMaximumWidth(90)
        self.moving.setMaximumWidth(90)
        for text, tip, w in [
            (
                'Derivative (pts)',
                'Savitzky–Golay derivative window, in samples',
                self.derivative,
            ),
            (
                'Moving avg.',
                'Moving-average window applied to J, in samples',
                self.moving,
            ),
        ]:
            label = QLabel(text)
            label.setToolTip(tip)
            filter_row.addWidget(label)
            filter_row.addWidget(w)
        self.je_plot.layout().insertWidget(1, filters)
        self.derivative.setToolTip('1 disables Savitzky–Golay smoothing. The window must be odd.')
        self.je_mode = QComboBox()
        self.je_mode.addItems(
            [
                'Current and backgrounds',
                'Joint separation',
                'Residual and peaks',
                'Integrated contributions',
                'Fit residuals',
            ]
        )
        self.je_mode.hide()
        self.je_mode.currentIndexChanged.connect(self.render_je)
        self.je_fit_view = QComboBox()
        self.je_fit_view.addItems(['Data / model', 'Residuals'])
        self.je_fit_view.setToolTip('Display the fitted model or residuals at the samples used for fitting.')
        self.je_fit_view.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        filter_row.addWidget(self.je_fit_view)
        self.je_fit_view.currentIndexChanged.connect(self.select_je_fit_view)
        self.je_current_scale = current_scale_control(self.render_je)
        self.je_current_scale.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        filter_row.addWidget(self.je_current_scale)
        filter_row.addStretch(1)
        note = QLabel(
            'Use two nonswitching edge regions per branch. Defaults use 5% of the field span at each edge, excluding the final 1%. Branch model: J = kE + b. Joint model: J = σE + ε₀εᵣ dE/dt + J₀.'
        )
        note.setWordWrap(True)
        left.addWidget(note)
        self.je_legacy_note = note
        self.je_default_regions = button('Use edge defaults • trim 1%', self.reset_linear_regions)
        left.addWidget(self.je_default_regions)
        self.je_default_regions.setToolTip(
            'Updates only the four linear-background regions. P–E and peak settings are retained. Click Apply afterwards.'
        )
        self.je_target = QComboBox()
        self.je_target.addItems(
            [
                'Increasing branch • negative tail',
                'Increasing branch • positive tail',
                'Decreasing branch • negative tail',
                'Decreasing branch • positive tail',
            ]
        )
        left.addWidget(self.je_target)
        self.je_editor = QStackedWidget()
        left.addWidget(self.je_editor)
        self.je_target.currentIndexChanged.connect(self.je_editor.setCurrentIndex)
        self.je_table = self.result_table(2, ['Branch', 'k / b', 'R² / N'])
        left.addWidget(self.je_table)
        self.peak_limits = {}
        peaks = QGroupBox('Peak search regions (kV/cm)')
        pf = QFormLayout(peaks)
        for sign, label in [(1, 'Increasing'), (-1, 'Decreasing')]:
            lo = spin(-300)
            hi = spin(300)
            self.peak_limits[str(sign)] = (lo, hi)
            row = QWidget()
            box = QHBoxLayout(row)
            box.setContentsMargins(0, 0, 0, 0)
            box.addWidget(lo)
            box.addWidget(hi)
            pf.addRow(label, row)
            for w in [lo, hi]:
                w.valueChanged.connect(lambda *_: self.invalidate('baseline'))
        self.je_peak_group = peaks
        left.addWidget(peaks)
        self.build_background_controls(left)
        left.footer.addWidget(button('Apply background and peak fits', self.apply_je))
        left.footer.addWidget(button('Inspect peak fits →', lambda: self.tabs.setCurrentWidget(self.pv_tab)))
        left.footer.addWidget(
            button(
                'View contributions →',
                lambda: self.tabs.setCurrentWidget(self.contributions_tab),
            )
        )
        self.je_label = QLabel('Apply the background fit to display parameters.')
        self.je_label.setWordWrap(True)
        self.je_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        left.addWidget(self.je_label)
        left.addStretch()
        for w in [self.derivative, self.moving]:
            w.valueChanged.connect(lambda *_: self.invalidate('baseline'))

    def build_regions(self):
        r = self.review()
        if not r:
            return
        old = self.loading
        self.loading = True
        self.pe_widgets = []
        self.je_widgets = []
        for stack in [self.pe_editor, self.je_editor]:
            while stack.count():
                widget = stack.widget(0)
                stack.removeWidget(widget)
                widget.deleteLater()
        for i, key in enumerate(FIT_KEYS):
            cfg = r.rois.get(key)
            panel = QWidget()
            form = QFormLayout(panel)
            form.setContentsMargins(0, 8, 0, 8)
            if cfg:
                combo = QComboBox()
                combo.addItem('Increasing', 1)
                combo.addItem('Decreasing', -1)
                combo.setCurrentIndex(combo.findData(cfg['branch']))
                lo = spin(cfg['lo'])
                hi = spin(cfg['hi'])
                n = integer(cfg['n'], 3)
                for label, w in [
                    ('Branch', combo),
                    ('Minimum E (kV/cm)', lo),
                    ('Maximum E (kV/cm)', hi),
                    ('Fit samples N', n),
                ]:
                    form.addRow(label, w)
                self.pe_widgets.append((key, combo, lo, hi, n))
                combo.currentIndexChanged.connect(lambda *_: self.invalidate('fits'))
                for w in [lo, hi, n]:
                    w.valueChanged.connect(lambda *_: self.invalidate('fits'))
            self.pe_editor.addWidget(panel)
            self.pe_table.setItem(i, 0, QTableWidgetItem(key))
        for sign in [1, -1]:
            for j, cfg in enumerate(r.baselines.get(str(sign), [])):
                panel = QWidget()
                form = QFormLayout(panel)
                form.setContentsMargins(0, 8, 0, 8)
                lo = spin(cfg['lo'])
                hi = spin(cfg['hi'])
                n = integer(cfg['n'], 3)
                for label, w in [
                    ('Minimum E (kV/cm)', lo),
                    ('Maximum E (kV/cm)', hi),
                    ('Fit samples N', n),
                ]:
                    form.addRow(label, w)
                self.je_editor.addWidget(panel)
                self.je_widgets.append((str(sign), j, lo, hi, n))
                for w in [lo, hi, n]:
                    w.valueChanged.connect(lambda *_: self.invalidate('baseline'))
            bounds = r.peak_rois.get(str(sign), [-300, 300])
            self.peak_limits[str(sign)][0].setValue(bounds[0])
            self.peak_limits[str(sign)][1].setValue(bounds[1])
        self.pe_editor.setCurrentIndex(self.pe_target.currentIndex())
        self.je_editor.setCurrentIndex(self.je_target.currentIndex())
        self.loading = old

    def sync_regions(self):
        r = self.review()
        if not r:
            return
        for key, branch, lo, hi, n in self.pe_widgets:
            r.rois[key] = {
                'lo': lo.value(),
                'hi': hi.value(),
                'n': n.value(),
                'branch': branch.currentData(),
            }
        for sign, j, lo, hi, n in self.je_widgets:
            r.baselines[sign][j] = {
                'lo': lo.value(),
                'hi': hi.value(),
                'n': n.value(),
                'branch': int(sign),
            }
        r.derivative_window = self.derivative.value()
        r.moving_window = self.moving.value()
        for sign, (lo, hi) in self.peak_limits.items():
            r.peak_rois[sign] = [lo.value(), hi.value()]
        self.sync_peak_controls()
        self.sync_background_controls()

    def invalidate(self, stage):
        if self.loading or not self.review():
            return
        self.push_undo()
        self.review().invalidate(stage)
        self.sync_regions()
        self.dirty = True
        if stage in ('period', 'baseline'):
            self.review().peak_fit.pop('comparison', None)
        self.pv_preview = None
        self.results.pop(self.current_uid, None)
        self.set_stage_note(self.current_uid, 'changed')
        self.update_approval_state()
        self.statusBar().showMessage(
            'Settings changed. Click Apply or Validate and approve to recompute the fits.'
        )

    def reset_regions(self):
        if not self.current_signal:
            return
        try:
            c, _ = extract_loop(self.current_signal, self.review())
            suggest_regions(c, self.review())
            self.build_regions()
            self.restore_peak_controls()
            self.restore_background_controls()
            self.invalidate('fits')
            self.review().baseline_confirmed = False
            self.compute()
            self.render_current()
        except Exception as exc:
            self.message(str(exc), True)

    def reset_linear_regions(self):
        if not self.current_signal:
            return
        try:
            self.sync_regions()
            c, _ = extract_loop(self.current_signal, self.review())
            suggest_baselines(c, self.review())
            self.build_regions()
            self.invalidate('baseline')
            self.render_je()
            self.render_peak()
            self.render_contributions()
            self.message(
                'Suggested linear-background regions: 5% of each edge, excluding the final 1%. Review the bounds and click Apply background.'
            )
        except Exception as exc:
            self.message(str(exc), True)

    def compute(self):
        if not self.current_signal:
            return None
        self.sync_regions()
        r = self.review()
        result = analyze_review(self.current_signal, r)
        self.results[self.current_uid] = result
        self.stage_notes.pop(self.current_uid, None)
        self.update_approval_state()
        self.refresh_metrics()
        self.update_quality()
        return result

    def apply_pe(self):
        if not self.current_signal:
            return
        if not self.review().period_confirmed:
            self.message('Confirm the selected period first.', True)
            return
        try:
            result = self.compute()
            ok = len(result.fits) == 6 and (result.fits.status == 'ok').all()
            self.review().fits_confirmed = bool(ok)
            result.summary['ajustes_confirmados'] = bool(ok)
            self.update_approval_state()
            self.dirty = True
            self.render_pe()
            self.fill_fit_values()
            self.refresh_file_status(self.current_uid)
            self.message(
                'P–E fits applied. Inspect crossings, intercepts and warnings.'
                if ok
                else 'Some regions have too few measured samples. Review the table and warnings.'
            )
        except Exception as exc:
            self.message(str(exc), True)

    def apply_je(self):
        if not self.current_signal:
            return
        if not self.review().period_confirmed:
            self.message('Confirm the selected period first.', True)
            return
        try:
            for sign, (lo, hi) in self.peak_limits.items():
                if lo.value() >= hi.value():
                    raise ValueError('The peak-region maximum must exceed its minimum.')
            if not self.advanced_peaks_ready():
                return
            self.sync_regions()
            if multi_enabled(self.review()):
                self.run_multi_analysis()
                return
            result = self.compute()
            ok = (
                result.summary.get('BG_status') == 'ok'
                if self.bg_mode.currentData() != 'off'
                else len(result.baselines) == 2 and (result.baselines.status == 'ok').all()
            )
            self.review().baseline_confirmed = bool(ok)
            result.summary['fundo_confirmado'] = bool(ok)
            self.update_approval_state()
            self.dirty = True
            self.render_je()
            self.render_peak()
            self.render_contributions()
            self.fill_fit_values()
            self.refresh_file_status(self.current_uid)
            self.message('Background fitted. Inspect σ, ε, branch differences and residual peaks.')
        except Exception as exc:
            self.message(str(exc), True)

    def fill_fit_values(self):
        result = self.result()
        if not result:
            return
        for i, key in enumerate(FIT_KEYS):
            row = result.fits[result.fits.parametro == key]
            if row.empty:
                continue
            row = row.iloc[0]
            self.pe_table.setItem(
                i,
                1,
                QTableWidgetItem(f'{row.get("valor", np.nan):.5g} ± {row.get("erro_padrao", np.nan):.2g}'),
            )
            quality = (
                f'R²={row.get("R2", np.nan):.4g}; N={row.get("n_usado", 0)}'
                if row.status == 'ok'
                else row.status
            )
            self.pe_table.setItem(i, 2, QTableWidgetItem(quality))
        for i, sign in enumerate([1, -1]):
            self.je_table.setItem(i, 0, QTableWidgetItem('Increasing' if sign == 1 else 'Decreasing'))
            row = result.baselines[result.baselines.ramo == sign]
            if row.empty:
                continue
            row = row.iloc[0]
            self.je_table.setItem(
                i,
                1,
                QTableWidgetItem(f'{row.get("a", np.nan):.4g} / {row.get("b", np.nan):.4g}'),
            )
            self.je_table.setItem(
                i,
                2,
                QTableWidgetItem(
                    f'R²={row.get("R2", np.nan):.4g}; N={row.get("n_usado", 0)}'
                    if row.status == 'ok'
                    else row.status
                ),
            )

    def render_pe(self):
        result = self.result()
        ax = self.pe_plot.axes()
        if result:
            draw_result(ax, result, 'PE')
            for _, row in result.fits.iterrows():
                if row.get('status') == 'ok':
                    ax.scatter(
                        row.valor if str(row.parametro).startswith('Ec') else 0,
                        0 if str(row.parametro).startswith('Ec') else row.valor,
                        s=32,
                        marker='x',
                        zorder=8,
                    )
            self.fill_fit_values()
        elif self.current_signal:
            try:
                c, _ = extract_loop(self.current_signal, self.review())
                ax.plot(c.E_kVcm, c.D_uCcm2, color=COLORS[0])
                ax.set(
                    xlabel='E (kV/cm)',
                    ylabel='D (µC/cm²)',
                    title='Preview • apply fits to update the lines',
                )
                ax.grid(alpha=0.2)
            except Exception as exc:
                ax.text(0.5, 0.5, str(exc), transform=ax.transAxes, ha='center')
        else:
            ax.text(
                0.5,
                0.5,
                'Confirm the period or apply the changed fit settings.',
                transform=ax.transAxes,
                ha='center',
            )
        self.pe_span = SpanSelector(
            ax,
            self.span_pe,
            'horizontal',
            useblit=True,
            props={'alpha': 0.2, 'facecolor': '#d77b2f'},
            interactive=True,
        )
        self.pe_plot.draw()

    def span_pe(self, lo, hi):
        if hi <= lo or not self.pe_widgets:
            return
        key = self.pe_target.currentText()
        for name, _, a, b, _ in self.pe_widgets:
            if name == key:
                a.setValue(lo)
                b.setValue(hi)
                break
        self.message(f'Region for {key} changed. Click Apply P–E fits.')

    def span_je(self, lo, hi):
        if hi <= lo or not self.je_widgets:
            return
        row = self.je_target.currentIndex()
        _, _, a, b, _ = self.je_widgets[row]
        a.setValue(lo)
        b.setValue(hi)
        self.message('Background region changed. Apply the background and peak fits to recompute.')

    def render_je(self, *_):
        if self.loading:
            return
        if hasattr(self, 'bg_mode') and self.je_mode.currentIndex() >= 5:
            self.render_background()
            return
        previous = getattr(self, 'je_span', None)
        if previous is not None:
            previous.set_active(False)
            previous.disconnect_events()
        result = self.result()
        ax = self.je_plot.axes()
        mode = self.je_mode.currentIndex()
        jscale, jlabel = current_scale(
            self.review().period if self.review() else 1.0,
            self.je_current_scale.currentData(),
        )
        if not result:
            try:
                if self.current_signal:
                    c, _ = extract_loop(self.current_signal, self.review())
                    ax.plot(c.E_kVcm, c.J_uAcm2 * jscale, color=COLORS[0])
                    ax.set(
                        xlabel='E (kV/cm)',
                        ylabel=jlabel,
                        title='Preview • select regions and apply the background',
                    )
                    self.je_span = SpanSelector(
                        ax,
                        self.span_je,
                        'horizontal',
                        useblit=True,
                        props={'alpha': 0.18, 'facecolor': '#d77b2f'},
                        interactive=True,
                    )
                else:
                    ax.text(
                        0.5,
                        0.5,
                        'Select a file and confirm its period.',
                        transform=ax.transAxes,
                        ha='center',
                    )
            except Exception as exc:
                ax.text(0.5, 0.5, str(exc), transform=ax.transAxes, ha='center')
            self.je_plot.draw()
            return
        c = result.curve
        if mode == 0:
            ax.plot(
                c.E_kVcm,
                c.J_uAcm2 * jscale,
                color=COLORS[0],
                lw=1.2,
                label='Filtered J',
            )
            for sign, color in [(1, COLORS[1]), (-1, COLORS[2])]:
                part = c[c.ramo == sign]
                ax.plot(
                    part.E_kVcm,
                    part.J_fundo_ramos_uAcm2 * jscale,
                    color=color,
                    lw=2,
                    label=f'Branch background {sign:+}',
                )
                pts = result.baseline_points
                if not pts.empty:
                    pts = pts[pts.ramo == sign]
                    ax.scatter(pts.E_kVcm, pts.J_uAcm2 * jscale, color=color, s=12)
        elif mode == 1:
            ax.plot(c.E_kVcm, c.J_uAcm2 * jscale, color='.7', label='Filtered J')
            for i, (col, label) in enumerate(
                [
                    ('J_cond_conjunto_uAcm2', 'Conduction σE'),
                    ('J_diel_conjunto_uAcm2', 'Dielectric ε₀εᵣ dE/dt'),
                    ('J_offset_conjunto_uAcm2', 'Offset J₀'),
                    ('J_residual_conjunto_uAcm2', 'Joint-model residual'),
                ]
            ):
                if col in c:
                    ax.plot(c.E_kVcm, c[col] * jscale, lw=1, color=COLORS[i], label=label)
        elif mode == 2:
            ax.plot(
                c.E_kVcm,
                c.J_residual_ramos_uAcm2 * jscale,
                label='Residual • independent branch backgrounds',
                color=COLORS[0],
            )
            if 'J_residual_conjunto_uAcm2' in c:
                ax.plot(
                    c.E_kVcm,
                    c.J_residual_conjunto_uAcm2 * jscale,
                    label='Residual • joint background',
                    color=COLORS[1],
                    lw=0.8,
                )
            for row in result.peaks.to_dict('records'):
                if np.isfinite(row.get('E_pico_kVcm', np.nan)):
                    ax.scatter(row['E_pico_kVcm'], row['J_pico_uAcm2'] * jscale, s=40, zorder=5)
            for sign, (lo, hi) in self.peak_limits.items():
                ax.axvspan(
                    lo.value(),
                    hi.value(),
                    alpha=0.045,
                    color=COLORS[0 if sign == '1' else 1],
                )
        elif mode == 3:
            ax.plot(c.E_kVcm, c.D_uCcm2, label='Measured, centered D', color='.6')
            for i, (col, label) in enumerate(
                [
                    ('D_cond_integrada_uCcm2', 'Integrated conduction'),
                    ('D_diel_integrada_uCcm2', 'Integrated dielectric contribution'),
                    ('D_residual_centrada_uCcm2', 'Integrated, centered residual'),
                ]
            ):
                if col in c:
                    ax.plot(
                        c.E_kVcm,
                        center_visual(c[col]),
                        label=label + ' and centered',
                        color=COLORS[i],
                    )
        else:
            pts = result.baseline_points
            if not pts.empty:
                for sign, color in [(1, COLORS[0]), (-1, COLORS[1])]:
                    part = pts[pts.ramo == sign]
                    ax.scatter(
                        part.E_kVcm,
                        part.residuo_uAcm2 * jscale,
                        s=15,
                        color=color,
                        label=f'Branch {sign:+}',
                    )
        ax.set(
            xlabel='E (kV/cm)',
            ylabel='D (µC/cm²)'
            if mode == 3
            else jlabel.replace('J', 'Residual J', 1)
            if mode == 4
            else jlabel,
        )
        ax.grid(alpha=0.2)
        ax.axhline(0, color='.6', lw=0.7)
        if ax.get_legend_handles_labels()[0]:
            ax.legend(fontsize=8, loc='upper left', bbox_to_anchor=(1.02, 1), borderaxespad=0)
        if mode in [0, 1, 2, 4]:
            self.je_span = SpanSelector(
                ax,
                self.span_je,
                'horizontal',
                useblit=True,
                props={'alpha': 0.18, 'facecolor': '#d77b2f'},
                interactive=True,
            )
        s = result.summary
        self.je_label.setText(
            f'Joint fit (value ± SE):\nσ = {s.get("sigma_conjunto_Sm", np.nan):.5g} ± {s.get("sigma_conjunto_se_Sm", np.nan):.2g} S/m;\nεᵣ = {s.get("epsilon_r_conjunto", np.nan):.5g} ± {s.get("epsilon_r_conjunto_se", np.nan):.2g};\nC = {s.get("C_conjunto_pF", np.nan):.5g} ± {s.get("C_conjunto_se_pF", np.nan):.2g} pF;\nJ₀ = {s.get("J0_conjunto_uAcm2", np.nan):.5g} µA/cm². Moving average: {self.moving.value()} samples ≈ {self.moving.value() * np.median(np.diff(c.t_s)):.4g} s.'
        )
        self.je_plot.draw()
        self.fill_fit_values()

    def select_je_fit_view(self, *_):
        if self.loading:
            return
        advanced = self.bg_mode.currentData() != 'off'
        self.je_mode.setCurrentIndex(
            (10 if advanced else 4) if self.je_fit_view.currentIndex() == 1 else 5 if advanced else 0
        )
