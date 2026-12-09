"""Optional advanced-background controls; computed only when Apply is clicked."""

from __future__ import annotations
import numpy as np
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QFormLayout,
    QGroupBox,
    QComboBox,
    QCheckBox,
    QLabel,
    QPushButton,
    QSpinBox,
    QDoubleSpinBox,
    QStackedWidget,
)
from matplotlib.widgets import SpanSelector
from .background import configuration
from .physical import current_scale


class BackgroundMixin:
    def update_background_visibility(self):
        active = self.bg_mode.currentData() != 'off'
        self.bg_options.setVisible(active)
        self.bg_epsilon_degree.setEnabled(self.bg_mode.currentData() == 'paired')
        from .multipeak import enabled

        multi = bool(self.review() and enabled(self.review()))
        if hasattr(self, 'bg_peak_box'):
            self.bg_peak_box.setVisible(active and (self.bg_refine.isChecked() or multi))
        for w in [self.je_target, self.je_editor]:
            w.setVisible(not active or self.bg_manual.isChecked())
        for w in [
            self.je_table,
            self.je_legacy_note,
            self.je_default_regions,
            self.je_peak_group,
        ]:
            w.setVisible(not active)
        if hasattr(self, 'pv_widgets'):
            joint = active and self.bg_refine.isChecked() and (self.pv_source.currentData() == 'background')
            self.pv_window.setEnabled(not joint)
            self.pv_source.setEnabled(not joint)
            old = self.loading
            self.loading = True
            for widgets in self.pv_widgets.values():
                widgets['baseline'].setEnabled(not joint)
                if joint:
                    widgets['baseline'].setCurrentIndex(widgets['baseline'].findData('zero'))
            self.loading = old

    def build_background_controls(self, left):
        self.bg_box = QGroupBox('J–E background model')
        layout = QVBoxLayout(self.bg_box)
        self.bg_mode = QComboBox()
        self.bg_mode.setObjectName('tipo_ajuste_je')
        for label, key in [
            ('Standard • linear background', 'off'),
            ('Advanced • g(E) + dielectric', 'paired'),
            ('Advanced • independent branches', 'independent'),
        ]:
            self.bg_mode.addItem(label, key)
        self.bg_mode.setToolTip(
            'The standard mode uses linear branch backgrounds. Advanced models are optional and configured per record.'
        )
        layout.addWidget(self.bg_mode)
        self.bg_hint = QLabel('Select the model and click Apply background and peak fits.')
        self.bg_hint.setWordWrap(True)
        layout.addWidget(self.bg_hint)
        self.bg_pick_button = QPushButton('Select ranges on plot')
        self.bg_pick_button.clicked.connect(self.select_background_regions)
        layout.addWidget(self.bg_pick_button)
        left.header.addWidget(self.bg_box)
        self.je_controls_scroll = left.scroll
        self.bg_options = QGroupBox('Advanced background settings')
        options = QVBoxLayout(self.bg_options)
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.WrapLongRows)
        options.addLayout(form)
        self.bg_degree = QSpinBox()
        self.bg_degree.setRange(1, 5)
        self.bg_degree.setValue(3)
        self.bg_epsilon_degree = QSpinBox()
        self.bg_epsilon_degree.setRange(0, 2)
        self.bg_n = QSpinBox()
        self.bg_n.setRange(0, 10000)
        self.bg_n.setValue(600)
        self.bg_margin = QDoubleSpinBox()
        self.bg_margin.setRange(0, 19)
        self.bg_margin.setDecimals(1)
        self.bg_margin.setValue(2.0)
        for label, w in [
            ('Background polynomial degree', self.bg_degree),
            ('ε(E) degree; 0 = constant', self.bg_epsilon_degree),
            ('Background N per branch; 0 = all', self.bg_n),
            ('Exclude turning points (% of field span)', self.bg_margin),
        ]:
            form.addRow(label, w)
        self.bg_manual = QCheckBox('Use manual J–E regions and N')
        options.addWidget(self.bg_manual)
        self.bg_manual.setToolTip(
            'Each manual region retains its sample limit. Background N applies an additional per-branch limit.'
        )
        self.bg_refine = QCheckBox('Refine background and peaks jointly')
        options.insertWidget(0, self.bg_refine)
        self.bg_refine.setToolTip(
            'Define peaks on the measured current before the first fit. Click Apply to calculate the initial background and joint refinement together.'
        )
        self.bg_peak_box = QGroupBox('1. Define peak ranges before applying')
        pick = QVBoxLayout(self.bg_peak_box)
        hint = QLabel(
            'Drag a range or enter its limits. Set No visible peak when appropriate. This range is also excluded from the initial background fit.'
        )
        hint.setWordWrap(True)
        pick.addWidget(hint)
        self.bg_peak_stack = QStackedWidget()
        pick.addWidget(self.bg_peak_stack)
        self.bg_peak_widgets = {}
        for sign, label in [
            ('1', 'Increasing branch (+)'),
            ('-1', 'Decreasing branch (−)'),
        ]:
            group = QGroupBox(label)
            pf = QFormLayout(group)
            pf.setRowWrapPolicy(QFormLayout.WrapLongRows)
            mode = QComboBox()
            for text, key in [
                ('Define this branch', 'off'),
                ('Fit peak', 'fit'),
                ('No visible peak', 'none'),
            ]:
                mode.addItem(text, key)
            lo = QDoubleSpinBox()
            hi = QDoubleSpinBox()
            for w, value in [(lo, -300), (hi, 300)]:
                w.setRange(-1000000000.0, 1000000000.0)
                w.setDecimals(7)
                w.setValue(value)
                w.setKeyboardTracking(False)
            n = QSpinBox()
            n.setRange(0, 50000)
            n.setValue(400)
            polarity = QComboBox()
            polarity.addItem('Positive', 1)
            polarity.addItem('Negative', -1)
            polarity.setCurrentIndex(polarity.findData(int(sign)))
            for text, w in [
                ('Status', mode),
                ('Minimum E (kV/cm)', lo),
                ('Maximum E (kV/cm)', hi),
                ('Peak N; 0 = all', n),
                ('Polarity', polarity),
            ]:
                pf.addRow(text, w)
            self.bg_peak_stack.addWidget(group)
            self.bg_peak_widgets[sign] = dict(mode=mode, lo=lo, hi=hi, n=n, polarity=polarity)
            for w in [mode, polarity]:
                w.currentIndexChanged.connect(lambda *_, s=sign: self.advanced_peak_edited(s))
            for w in [lo, hi, n]:
                w.valueChanged.connect(lambda *_, s=sign: self.advanced_peak_edited(s))
        options.insertWidget(1, self.bg_peak_box)
        self.bg_exclusions = {}
        for sign, label in [
            ('1', 'Exclude increasing-branch peak'),
            ('-1', 'Exclude decreasing-branch peak'),
        ]:
            check = QCheckBox(label)
            check.setChecked(True)
            options.addWidget(check)
            row = QWidget()
            hl = QHBoxLayout(row)
            hl.setContentsMargins(0, 0, 0, 0)
            lo = QDoubleSpinBox()
            hi = QDoubleSpinBox()
            for w, value in [(lo, -300), (hi, 300)]:
                w.setRange(-1000000000.0, 1000000000.0)
                w.setDecimals(3)
                w.setValue(value)
                w.setKeyboardTracking(False)
                hl.addWidget(w)
            options.addWidget(row)
            self.bg_exclusions[sign] = (check, lo, hi)
        self.bg_target = QComboBox()
        self.bg_target.addItem('Drag range: increasing branch', '1')
        self.bg_target.addItem('Drag range: decreasing branch', '-1')
        options.insertWidget(1, self.bg_target)
        self.bg_target.currentIndexChanged.connect(self.bg_peak_stack.setCurrentIndex)
        copy = QPushButton('Copy peak ranges to background exclusions')
        copy.clicked.connect(self.copy_background_exclusions)
        options.addWidget(copy)
        note = QLabel(
            'Shared model: outside peak regions, branch averages estimate g(E) and rate-normalized differences estimate ε. This assumes a memoryless background and does not identify transport mechanisms.'
        )
        note.setWordWrap(True)
        options.addWidget(note)
        export = QPushButton('Edit / export J–E figure…')
        export.clicked.connect(lambda: self.export_plot('background'))
        options.addWidget(export)
        self.bg_options.hide()
        left.addWidget(self.bg_options)
        self.bg_mode.currentIndexChanged.connect(self.background_mode_changed)
        for w in [self.bg_degree, self.bg_epsilon_degree, self.bg_n, self.bg_margin]:
            w.valueChanged.connect(self.background_edited)
        for w in [self.bg_manual, self.bg_refine]:
            w.toggled.connect(self.background_edited)
        for check, lo, hi in self.bg_exclusions.values():
            check.toggled.connect(self.background_edited)
            lo.valueChanged.connect(self.background_edited)
            hi.valueChanged.connect(self.background_edited)
        self.bg_target.currentIndexChanged.connect(
            lambda *_: self.render_je() if self.je_mode.currentIndex() >= 5 else None
        )
        for label in [
            'Advanced • background and total model',
            'Advanced • branch g(E) comparison',
            'Advanced • estimated permittivity',
            'Advanced • residual current',
            'Advanced • reconstructed loops',
            'Advanced • model residuals',
        ]:
            self.je_mode.addItem(label)

    def select_background_view(self):
        active = self.bg_mode.currentData() != 'off'
        error = hasattr(self, 'je_fit_view') and self.je_fit_view.currentIndex() == 1
        self.je_mode.setCurrentIndex((10 if active else 4) if error else 5 if active else 0)

    def select_background_regions(self, *_):
        if self.loading:
            return
        toolbar = self.je_plot.toolbar
        mode = str(toolbar.mode)
        if mode == 'pan/zoom':
            toolbar.pan()
        elif mode == 'zoom rect':
            toolbar.zoom()
        self.je_fit_view.setCurrentIndex(0)
        self.select_background_view()
        self.render_je()

    def background_mode_changed(self, *_):
        if self.loading:
            return
        if (
            self.review()
            and self.bg_mode.currentData() != 'off'
            and (self.review().background_fit.get('mode', 'off') == 'off')
        ):
            old = self.loading
            self.loading = True
            self.bg_refine.setChecked(True)
            self.pv_source.setCurrentIndex(self.pv_source.findData('background'))
            self.pv_window.setValue(1)
            self.loading = old
            self.restore_advanced_peak_controls()
        self.background_edited()
        self.select_background_view()
        self.je_controls_scroll.verticalScrollBar().setValue(0)
        self.render_je()

    def restore_background_controls(self):
        if not self.review():
            return
        old = self.loading
        self.loading = True
        cfg = configuration(self.review())
        self.bg_mode.setCurrentIndex(self.bg_mode.findData(cfg['mode']))
        self.bg_degree.setValue(cfg['degree'])
        self.bg_epsilon_degree.setValue(cfg['epsilon_degree'])
        self.bg_n.setValue(cfg['n'])
        self.bg_margin.setValue(100 * cfg['margin'])
        self.bg_manual.setChecked(cfg['manual_regions'])
        self.bg_refine.setChecked(cfg['refine'])
        for sign, (check, lo, hi) in self.bg_exclusions.items():
            ex = cfg['exclusions'][sign]
            check.setChecked(ex['enabled'])
            lo.setValue(ex['lo'])
            hi.setValue(ex['hi'])
        self.restore_advanced_peak_controls()
        self.update_background_visibility()
        self.select_background_view()
        self.loading = old

    def restore_advanced_peak_controls(self):
        if not hasattr(self, 'pv_widgets') or not hasattr(self, 'bg_peak_widgets'):
            return
        old = self.loading
        self.loading = True
        try:
            for sign, widgets in self.bg_peak_widgets.items():
                for key, w in widgets.items():
                    source = self.pv_widgets[sign][key]
                    if isinstance(w, QComboBox):
                        w.setCurrentIndex(w.findData(source.currentData()))
                    else:
                        w.setValue(source.value())
        finally:
            self.loading = old
        if self.bg_mode.currentData() != 'off':
            labels = {'off': 'definir', 'fit': 'ajustar', 'none': 'no peak'}
            states = [
                ('Increasing' if s == '1' else 'Decreasing') + ': ' + labels[w['mode'].currentData()]
                for s, w in self.bg_peak_widgets.items()
            ]
            self.bg_hint.setText(' | '.join(states) + '.')

    def advanced_peak_edited(self, sign):
        if self.loading or not self.review():
            return
        old = self.loading
        self.loading = True
        try:
            widgets = self.bg_peak_widgets[str(sign)]
            target = self.pv_widgets[str(sign)]
            for key, w in widgets.items():
                if isinstance(w, QComboBox):
                    target[key].setCurrentIndex(target[key].findData(w.currentData()))
                else:
                    target[key].setValue(w.value())
            self.pv_source.setCurrentIndex(self.pv_source.findData('background'))
            self.pv_window.setValue(1)
            target['baseline'].setCurrentIndex(target['baseline'].findData('zero'))
            check, lo, hi = self.bg_exclusions[str(sign)]
            check.setChecked(widgets['mode'].currentData() != 'none')
            lo.setValue(widgets['lo'].value())
            hi.setValue(widgets['hi'].value())
        finally:
            self.loading = old
        self.restore_advanced_peak_controls()
        self.background_edited()
        self.render_je()
        self.restore_multi_controls()

    def advanced_peaks_ready(self):
        if self.bg_mode.currentData() == 'off' or not self.bg_refine.isChecked():
            return True
        pending = []
        for sign, widgets in self.pv_widgets.items():
            if widgets['mode'].currentData() == 'off':
                pending.append('crescente' if sign == '1' else 'decrescente')
            elif widgets['mode'].currentData() == 'fit' and widgets['lo'].value() >= widgets['hi'].value():
                pending.append(('crescente' if sign == '1' else 'decrescente') + ' (invalid bounds)')
        if pending:
            text = (
                'Define before applying: '
                + ', '.join(pending)
                + '. Drag a range or select No visible peak. To fit the background only, disable Fit background and peaks together.'
            )
            self.bg_hint.setText(text)
            self.message(text)
            self.tabs.setCurrentWidget(self.je_tab)
            self.render_je()
            return False
        return True

    def sync_background_controls(self):
        if not self.review() or not hasattr(self, 'bg_mode'):
            return
        self.review().background_fit = dict(
            mode=self.bg_mode.currentData(),
            degree=self.bg_degree.value(),
            epsilon_degree=self.bg_epsilon_degree.value(),
            n=self.bg_n.value(),
            margin=self.bg_margin.value() / 100.0,
            manual_regions=self.bg_manual.isChecked(),
            refine=self.bg_refine.isChecked(),
            exclusions={
                sign: dict(enabled=check.isChecked(), lo=lo.value(), hi=hi.value())
                for sign, (check, lo, hi) in self.bg_exclusions.items()
            },
        )

    def background_edited(self, *_):
        if self.loading:
            return
        self.update_background_visibility()
        if not self.review():
            return
        if self.bg_refine.isChecked() and self.bg_mode.currentData() != 'off':
            old = self.loading
            self.loading = True
            self.pv_source.setCurrentIndex(self.pv_source.findData('background'))
            self.pv_window.setValue(1)
            self.loading = old
        self.update_background_visibility()
        self.invalidate('baseline')

    def copy_background_exclusions(self):
        if not self.review():
            return
        old = self.loading
        self.loading = True
        for sign, (check, lo, hi) in self.bg_exclusions.items():
            widgets = self.pv_widgets[sign]
            lo.setValue(widgets['lo'].value())
            hi.setValue(widgets['hi'].value())
            check.setChecked(widgets['mode'].currentData() != 'none')
        self.loading = old
        self.background_edited()
        self.render_je()

    def span_background(self, lo, hi):
        if hi <= lo or not self.review():
            return
        from .peakfit import configuration as peak_configuration

        multi = peak_configuration(self.review())['branches'][str(self.bg_target.currentData())].get(
            'multi', False
        )
        if self.bg_refine.isChecked() or multi:
            sign = self.bg_target.currentData()
            widgets = self.bg_peak_widgets[sign]
            old = self.loading
            self.loading = True
            widgets['mode'].setCurrentIndex(widgets['mode'].findData('fit'))
            widgets['lo'].setValue(lo)
            widgets['hi'].setValue(hi)
            self.loading = old
            self.advanced_peak_edited(sign)
            self.message(
                'Peak and initial exclusion regions defined. Select the other branch, then click Apply once.'
            )
            return
        check, a, b = self.bg_exclusions[self.bg_target.currentData()]
        old = self.loading
        self.loading = True
        check.setChecked(True)
        a.setValue(lo)
        b.setValue(hi)
        self.loading = old
        self.background_edited()
        self.render_je()
        self.message(
            'Exclusion changed. Apply the background to recompute; models still extend to measured field extrema.'
        )

    def render_background(self):
        from .workflow import extract_loop

        previous = getattr(self, 'je_span', None)
        if previous is not None:
            previous.set_active(False)
            previous.disconnect_events()
        ax = self.je_plot.axes()
        result = self.result()
        mode = self.je_mode.currentIndex()
        if result is not None:
            c = result.curve
        elif self.current_signal is not None:
            try:
                c, _ = extract_loop(self.current_signal, self.review())
            except ValueError as exc:
                ax.text(0.5, 0.5, str(exc), transform=ax.transAxes, ha='center')
                self.je_plot.draw()
                return
        else:
            ax.text(0.5, 0.5, 'Select a file.', transform=ax.transAxes, ha='center')
            self.je_plot.draw()
            return
        jscale, jlabel = current_scale(self.review().period, self.je_current_scale.currentData())
        colors = {1: '#17658a', -1: '#cc6e2e'}
        valid = result is not None and result.summary.get('BG_status') == 'ok'

        def branches(column, label, style='-', lw=1.0):
            if column not in c:
                return
            for sign in (1, -1):
                part = c[c.ramo == sign].sort_values('E_kVcm')
                ax.plot(
                    part.E_kVcm,
                    part[column] * jscale,
                    style,
                    color=colors[sign],
                    lw=lw,
                    label=f'{label} {sign:+}',
                )

        if mode == 5:
            branches('J_uAcm2', 'Measured J', lw=0.75)
            if valid:
                branches('J_bg_fundo_uAcm2', 'Background', '--', 1.8)
                if result.summary.get('BG_refinado'):
                    branches('J_bg_modelo_total_uAcm2', 'Background and peak', ':', 1.6)
                pts = result.background_points
                if not pts.empty:
                    p = pts[pts.BG_regiao_fundo]
                    ax.scatter(
                        p.E_kVcm,
                        p.J_uAcm2 * jscale,
                        s=9,
                        color='#303030',
                        alpha=0.45,
                        label='Background fit samples',
                    )
            ax.set_title('Shared / independent background • excluded regions')
        elif mode in (6, 7):
            if valid:
                pairs = result.background_pairs
                factor = jscale if mode == 6 else 1.0
                col = 'g_estimado_uAcm2' if mode == 6 else 'epsilon_r_estimado'
                if not pairs.empty and result.summary.get('BG_modo') == 'paired':
                    ax.scatter(
                        pairs.E_kVcm,
                        pairs[col] * factor,
                        s=8,
                        color='.5',
                        alpha=0.55,
                        label='Paired-branch estimate • interpolated',
                    )
                key = 'J_bg_g_uAcm2' if mode == 6 else 'epsilon_r_bg'
                if key in c:
                    part = c[c.ramo == 1].sort_values('E_kVcm')
                    ax.plot(
                        part.E_kVcm,
                        part[key] * factor,
                        color='#17658a',
                        lw=2,
                        label='Shared model',
                    )
                else:
                    ax.text(
                        0.5,
                        0.85,
                        'Independent mode: physical separation unavailable.',
                        transform=ax.transAxes,
                        ha='center',
                        wrap=True,
                    )
            ax.set_title(
                'g(E) includes the J₀ offset'
                if mode == 6
                else 'Effective differential permittivity • memoryless assumption'
            )
        elif mode == 8:
            branches('J_bg_residual_uAcm2', 'Residual')
            ax.set_title('Measured J − advanced background')
        elif mode == 9:
            for col, label, color in [
                ('D_uCcm2', 'Centered measurement', '.65'),
                ('D_bg_sem_g_centrada_uCcm2', 'Corrected for g(E)', '#cc6e2e'),
                ('D_bg_residual_centrada_uCcm2', 'Reintegrated residual', '#17658a'),
                ('D_pv_picos_centrada_uCcm2', 'Fitted peaks', '#842e6b'),
            ]:
                if col in c:
                    ax.plot(c.E_kVcm, c[col], label=label, color=color, lw=1.4)
            ax.set_title('Time integration • closure not forced')
        else:
            if valid:
                p = result.background_points
                for sign in (1, -1):
                    part = p[p.ramo == sign]
                    ax.scatter(
                        part.E_kVcm,
                        part.J_bg_erro_modelo_uAcm2 * jscale,
                        s=9,
                        color=colors[sign],
                        label=f'Branch {sign:+}',
                    )
            ax.set_title('Model residuals at the measured fit samples')
        if mode in (5, 6, 7, 8):
            for sign, (check, lo, hi) in self.bg_exclusions.items():
                if check.isChecked():
                    ax.axvspan(lo.value(), hi.value(), color=colors[int(sign)], alpha=0.07)
            self.je_span = SpanSelector(
                ax,
                self.span_background,
                'horizontal',
                useblit=True,
                props={'alpha': 0.18, 'facecolor': '#d77b2f'},
                interactive=True,
            )
        if not valid:
            text = (
                'Settings changed: apply the background.'
                if result is None
                else str(result.summary.get('BG_status', 'Enable and apply the advanced background.'))
            )
            ax.text(
                0.5,
                0.96,
                text,
                transform=ax.transAxes,
                ha='center',
                va='top',
                color='#a52637',
                wrap=True,
            )
        if valid:
            s = result.summary
            self.je_label.setText(
                f'Background {s["BG_modo"]} • '
                + ('refined jointly with peaks' if s['BG_refinado'] else 'fitted outside peak regions')
                + f'\nMeasured N = {s["BG_N_usado"]}; RMSE = {s["BG_RMSE_uAcm2"]:.4g} µA/cm².'
                + (
                    f'\nDifferential σ at E=0 = {s.get("BG_sigma_E0_Sm", np.nan):.4g} S/m; εᵣ(E=0) = {s.get("BG_epsilon_r_E0", np.nan):.4g}.'
                    if s['BG_modo'] == 'paired'
                    else '\nσ and ε are unavailable in independent mode.'
                )
                + '\nValues are effective and conditional on the selected background.'
            )
        ax.set(
            xlabel='E (kV/cm)',
            ylabel='Centered D (µC/cm²)'
            if mode == 9
            else 'Effective differential εᵣ'
            if mode == 7
            else jlabel,
        )
        if mode != 7:
            ax.axhline(0, color='.6', lw=0.6)
        ax.grid(alpha=0.2)
        if ax.get_legend_handles_labels()[0]:
            ax.legend(fontsize=7, loc='upper left', bbox_to_anchor=(1.02, 1), borderaxespad=0)
        self.je_plot.draw()

    def open_background_demo(self):
        from .demo import background_demo_project
        from .workflow import read_signal, default_review

        if not self.maybe_save():
            return
        self.project = background_demo_project()
        self.reviews = {}
        self.results = {}
        self.signals = {}
        self.selected = {s.uid for s in self.project.sources}
        self.invalid = set()
        self.pv_preview = None
        for source in self.project.sources:
            signal = read_signal(source)
            r = default_review(signal)
            r.period_confirmed = r.fits_confirmed = r.baseline_confirmed = True
            r.notes = 'SYNTHETIC EXAMPLE: C = 500 pF; G = 1 µS; cubic conduction and PV peaks. These are not experimental measurements.'
            r.peak_fit = dict(
                source='background',
                window=1,
                branches={
                    '1': dict(mode='fit', lo=30.0, hi=750.0, n=400, baseline='zero'),
                    '-1': dict(mode='fit', lo=-750.0, hi=-30.0, n=400, baseline='zero'),
                },
            )
            r.background_fit = dict(
                mode='paired',
                degree=3,
                epsilon_degree=0,
                n=400,
                refine=True,
                exclusions={
                    '1': dict(enabled=True, lo=0.0, hi=800.0),
                    '-1': dict(enabled=True, lo=-800.0, hi=0.0),
                },
            )
            self.reviews[source.uid] = r
            self.signals[source.uid] = signal
        self.current_uid = None
        self.current_signal = None
        self.project_path = None
        self.reset_comparison_choices()
        self.populate_tree()
        self.select_source(self.project.sources[1].uid)
        self.dirty = False
        self.je_mode.setCurrentIndex(5)
        self.tabs.setCurrentWidget(self.je_tab)
        self.message(
            'SYNTHETIC DATA: shared background and jointly fitted peaks. Inspect the steps using the J–E plot selector.'
        )
