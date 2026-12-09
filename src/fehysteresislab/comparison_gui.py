"""Curves and Parameters tabs: series of curves and parameter dependencies."""

from __future__ import annotations
import numpy as np
from PySide6.QtWidgets import (
    QHBoxLayout,
    QVBoxLayout,
    QLabel,
    QComboBox,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
)
from .workflow import (
    read_signal,
    analyze_review,
)
from .physical import (
    FAMILIES,
    METRICS,
    METRIC_BY_KEY,
    series_groups,
    curve_data,
    CURRENT_CURVES,
)
from .formatting import format_frequency, frequency_axis

from .widgets import button, integer, Plot

COLORS = ['#17658a', '#cc6e2e', '#668538', '#9b507e', '#4d78b7', '#b94d55']


class ComparisonMixin:
    def build_comparison_tabs(self):
        self.curves_tab, self.curves_layout = self.new_tab('Curves')
        row = QHBoxLayout()
        self.curves_layout.addLayout(row)
        self.curve_kind = QComboBox()
        for text, key in [
            ('Centered hysteresis', 'PE'),
            ('Current J versus E', 'JE'),
            ('Current J/f versus E', 'JE_F'),
            ('Total model and measured current • J', 'TOTAL'),
            ('Total model and measured current • J/f', 'TOTAL_F'),
            ('Residual current', 'JRES'),
            ('Residual J/f', 'JRES_F'),
            ('Reintegrated residual', 'RESINT'),
            ('Conduction-corrected D', 'NO_COND'),
        ]:
            self.curve_kind.addItem(text, key)
        for text, key in [
            ('Centered integrated conduction', 'DCOND'),
            ('Centered integrated dielectric contribution', 'DDIEL'),
        ]:
            self.curve_kind.addItem(text, key)
        for text, key in [
            ('Pseudo-Voigt peaks J–E', 'PVJ'),
            ('Loop reconstructed from PV peaks', 'PVINT'),
            ('Remaining current after peak subtraction', 'PVREST'),
            ('Reintegrated post-peak remainder', 'PVRESTINT'),
            ('PV peaks and dielectric contribution', 'PVDIEL'),
        ]:
            self.curve_kind.addItem(text, key)
        for text, key in [
            ('Advanced-background residual J–E', 'BGJ'),
            ('Reintegrated advanced residual', 'BGINT'),
            ('D corrected for g(E) • advanced background', 'BGLEAK'),
            ('Advanced background g(E)', 'BGCOND'),
        ]:
            self.curve_kind.addItem(text, key)
        for text, key in [
            ('Pseudo-Voigt peaks J/f', 'PVJ_F'),
            ('Post-peak remainder J/f', 'PVREST_F'),
            ('Advanced-background residual J/f', 'BGJ_F'),
            ('Advanced background g(E)/f', 'BGCOND_F'),
        ]:
            self.curve_kind.addItem(text, key)
        self.curve_vary = QComboBox()
        self.curve_vary.addItem('Vary amplitude • fixed frequency', 'voltage')
        self.curve_vary.addItem('Vary frequency • same amplitude series', 'frequency')
        self.curve_vary.addItem('Vary accumulated cycles', 'cycles')
        row.addWidget(self.curve_kind)
        row.addWidget(self.curve_vary)
        row.addStretch()
        row.addWidget(button('Edit / export figure…', lambda: self.export_plot('curves')))
        row = QHBoxLayout()
        self.curves_layout.addLayout(row)
        self.curve_sample = QComboBox()
        self.curve_sample.addItem('All samples', None)
        self.curve_group = QComboBox()
        self.curve_group.setMinimumContentsLength(24)
        self.curve_group.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        row.addWidget(self.curve_sample)
        row.addWidget(QLabel('Series'))
        row.addWidget(self.curve_group, 1)
        self.curve_approved = QCheckBox('Approved only')
        row.addWidget(self.curve_approved)
        self.curve_across = QCheckBox('Across folders')
        row.addWidget(self.curve_across)
        row = QHBoxLayout()
        self.curves_layout.addLayout(row)
        self.curve_axis = QComboBox()
        self.curve_axis.addItem('E (kV/cm)', 'field')
        self.curve_axis.addItem('Derived V (V)', 'voltage')
        self.curve_smoothing = integer(1, 1, 9999)
        self.curve_smoothing.setMaximumWidth(100)
        self.residual_method = QComboBox()
        self.residual_method.addItem('Individual branch backgrounds', 'branches')
        self.residual_method.addItem('Joint model', 'joint')
        row.addWidget(QLabel('Horizontal axis'))
        row.addWidget(self.curve_axis)
        row.addWidget(QLabel('Visual moving average (points)'))
        row.addWidget(self.curve_smoothing)
        row.addWidget(self.residual_method)
        row.addStretch()
        self.curve_label = QLabel('Choose a series. Smoothing in this tab does not change fitted parameters.')
        self.curve_label.setWordWrap(True)
        self.curves_layout.addWidget(self.curve_label)
        self.curve_plot = Plot(square=True)
        self.curves_layout.addWidget(self.curve_plot, 1)
        for w in [
            self.curve_kind,
            self.curve_vary,
            self.curve_group,
            self.curve_sample,
            self.curve_axis,
            self.residual_method,
        ]:
            w.currentIndexChanged.connect(self.render_curves)
        self.curve_smoothing.valueChanged.connect(self.render_curves)
        self.curve_approved.toggled.connect(self.render_curves)
        self.comp_tab, self.comp_layout = self.new_tab('Parameters')
        row = QHBoxLayout()
        self.comp_layout.addLayout(row)
        self.comp_x = QComboBox()
        for text, key in [
            ('Group voltage (V)', 'V_grupo_V'),
            ('Measured field amplitude (kV/cm)', 'Emax_kVcm'),
            ('Measured frequency (Hz)', 'f_Hz'),
            ('Voltage amplitude calculated from E and d (V)', 'V_amplitude_medida_V'),
            ('Accumulated cycle count', 'ciclo_acumulado'),
        ]:
            self.comp_x.addItem(text, key)
        self.metric_family = QComboBox()
        for key, label in FAMILIES.items():
            self.metric_family.addItem(label, key)
        self.comp_y = QComboBox()
        self.comp_y.setMinimumContentsLength(22)
        self.comp_y.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        row.addWidget(self.comp_x)
        row.addWidget(self.metric_family)
        row.addWidget(self.comp_y, 1)
        row = QHBoxLayout()
        self.comp_layout.addLayout(row)
        self.sample_filter = QComboBox()
        self.sample_filter.addItem('All samples', None)
        self.comp_group = QComboBox()
        self.comp_group.setMinimumContentsLength(24)
        self.comp_group.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.only_approved = QCheckBox('Approved only')
        self.comp_errors = QCheckBox('Error bars: 1 SE')
        self.comp_errors.setChecked(True)
        row.addWidget(self.sample_filter)
        row.addWidget(QLabel('Series'))
        row.addWidget(self.comp_group, 1)
        row.addWidget(self.only_approved)
        self.comp_across = QCheckBox('Across folders')
        row.addWidget(self.comp_across)
        row.addWidget(self.comp_errors)
        tip = (
            'Form series across folders: files of the same sample at the same nominal value are grouped even '
            'when they are in different folders (for example, one folder per voltage). '
            'Off: series never mix folders, which keeps different samples apart when they share a name.'
        )
        for box in (self.curve_across, self.comp_across):
            box.setToolTip(tip)
            box.toggled.connect(self.set_group_across_folders)
        row = QHBoxLayout()
        self.comp_layout.addLayout(row)
        self.comp_label = QLabel(
            'Groups use explicit markers and folder identity (see Across folders). Frequency without a marker is the measured one, rounded to 3 significant figures.'
        )
        self.comp_label.setWordWrap(True)
        row.addWidget(self.comp_label, 1)
        row.addWidget(button('Edit / export figure…', lambda: self.export_plot('parameters')))
        self.comp_plot = Plot(square=True)
        self.comp_layout.addWidget(self.comp_plot, 1)
        self.metric_family.currentIndexChanged.connect(self.metrics_changed)
        for w in [self.comp_x, self.comp_y, self.comp_group, self.sample_filter]:
            w.currentIndexChanged.connect(self.render_comparison)
        self.only_approved.toggled.connect(self.render_comparison)
        self.comp_errors.toggled.connect(self.render_comparison)
        self.refresh_metrics()

    @staticmethod
    def fill_choices(widget, items, default=None):
        previous = widget.currentData()
        widget.blockSignals(True)
        widget.clear()
        for label, value in items:
            widget.addItem(label, value)
        index = widget.findData(previous)
        if index < 0:
            index = widget.findData(default)
        widget.setCurrentIndex(max(0, index))
        widget.blockSignals(False)

    def refresh_marker_choices(self):
        """Offer every non-identifier marker of the loaded files as a comparison and export axis."""
        from .markers import marker_catalog, set_identifier_markers

        state = getattr(self.project, 'workflow_view_state', {}) or {}
        set_identifier_markers(state.get('identifier_markers'))
        across = bool(state.get('group_across_folders'))
        if hasattr(self, 'comp_across') and self.comp_across.isChecked() != across:
            self.loading, previous = True, self.loading
            self.set_group_across_folders(across)
            self.loading = previous
        wanted = {}
        for key, unit in marker_catalog(self.project.sources, include_identifiers=False):
            wanted['marker:' + key + ':' + unit] = key.replace('_', ' ').capitalize() + (
                f' ({unit})' if unit else ''
            )
        for widget in [self.curve_vary, self.comp_x]:
            for i in reversed(range(widget.count())):
                tag = widget.itemData(i)
                if isinstance(tag, str) and tag.startswith('marker:') and tag not in wanted:
                    widget.removeItem(i)
            for tag, label in wanted.items():
                if widget.findData(tag) < 0:
                    widget.addItem(label, tag)
        if hasattr(self, 'export_marker_layout'):
            for tag in [t for t in self.export_axes if t.startswith('marker:') and t not in wanted]:
                box = self.export_axes.pop(tag)
                self.export_marker_layout.removeWidget(box)
                box.deleteLater()
            for tag, label in wanted.items():
                if tag not in self.export_axes:
                    box = QCheckBox(label)
                    box.setChecked(True)
                    self.export_marker_layout.addWidget(box)
                    self.export_axes[tag] = box

    def set_group_across_folders(self, enabled):
        from .markers import set_group_across_folders

        enabled = bool(enabled)
        for box in (self.curve_across, self.comp_across):
            if box.isChecked() != enabled:
                box.blockSignals(True)
                box.setChecked(enabled)
                box.blockSignals(False)
        set_group_across_folders(enabled)
        state = getattr(self.project, 'workflow_view_state', None)
        if state is None:
            state = self.project.workflow_view_state = {}
        if enabled:
            state['group_across_folders'] = True
        else:
            state.pop('group_across_folders', None)
        if not self.loading:
            self.dirty = True
        self.render_comparison()
        self.render_curves()

    def identifier_markers(self):
        """Let the user choose which markers only identify datasets (not comparison axes)."""
        from .markers import identifier_markers, is_identifier, marker_catalog

        keys = sorted({k for k, _ in marker_catalog(self.project.sources)})
        if not keys:
            self.message('The loaded files have no numeric markers.')
            return
        dialog = QDialog(self)
        dialog.setWindowTitle('Identifier markers')
        layout = QVBoxLayout(dialog)
        note = QLabel(
            'Identifier markers keep series apart but are not offered as comparison or export axes, '
            'and appear in series labels only when needed to tell two series apart. '
            'By default, markers named "id" or ending in "_id" are identifiers.'
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        boxes = {}
        for key in keys:
            box = QCheckBox(key)
            box.setChecked(is_identifier(key))
            layout.addWidget(box)
            boxes[key] = box
        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel | QDialogButtonBox.RestoreDefaults
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        restore = buttons.button(QDialogButtonBox.RestoreDefaults)
        restore.clicked.connect(
            lambda: [b.setChecked(k == 'id' or k.endswith('_id')) for k, b in boxes.items()]
        )
        layout.addWidget(buttons)
        if dialog.exec() != QDialog.Accepted:
            return
        chosen = sorted(k for k, b in boxes.items() if b.isChecked())
        defaults = sorted(k for k in keys if k == 'id' or k.endswith('_id'))
        state = getattr(self.project, 'workflow_view_state', None)
        if state is None:
            state = self.project.workflow_view_state = {}
        if chosen == defaults and identifier_markers() is None:
            state.pop('identifier_markers', None)
        else:
            state['identifier_markers'] = chosen
        self.dirty = True
        self.refresh_marker_choices()
        self.render_comparison()
        self.render_curves()

    def refresh_metrics(self):
        if self.loading or not hasattr(self, 'comp_y'):
            return
        self.loading = True
        try:
            family = self.metric_family.currentData()
            choices = [
                (m.label + (f' ({m.unit})' if m.unit else ''), m.key) for m in METRICS if m.family == family
            ]
            self.fill_choices(self.comp_y, choices, 'Pr_semiabertura_fit_uCcm2')
            samples = sorted({str(r.summary.get('amostra', 'Unnamed')) for r in self.results.values()})
            items = [('All samples', None)] + [(s, s) for s in samples]
            self.fill_choices(self.sample_filter, items)
            self.fill_choices(self.curve_sample, items)
        finally:
            self.loading = False

    def metrics_changed(self, *_):
        self.refresh_metrics()
        self.render_comparison()

    def ensure_selected_results(self):
        for uid in self.selected:
            review = self.reviews.get(uid)
            if uid not in self.results and review and review.period_confirmed:
                source = next((s for s in self.project.sources if s.uid == uid), None)
                if source:
                    try:
                        signal = self.signals.get(uid) or read_signal(source)
                        self.signals[uid] = signal
                        self.results[uid] = analyze_review(signal, review)
                    except Exception as exc:
                        self.project.errors.append({'id': uid, 'erro': str(exc)})
        if hasattr(self, 'refresh_file_status'):
            self.refresh_file_status()

    def filtered_results(self, curves=False):
        sample = (self.curve_sample if curves else self.sample_filter).currentData()
        approved = (self.curve_approved if curves else self.only_approved).isChecked()
        return [
            r
            for uid, r in self.results.items()
            if uid in self.selected
            and (sample is None or r.summary['amostra'] == sample)
            and (not approved or self.reviews[uid].approved)
        ]

    def render_comparison(self, *_):
        if self.loading or not hasattr(self, 'comp_plot'):
            return
        self.ensure_selected_results()
        self.refresh_marker_choices()
        self.refresh_metrics()
        results = self.filtered_results()
        xkey = self.comp_x.currentData()
        key = self.comp_y.currentData()
        metric = METRIC_BY_KEY.get(key)
        groups = series_groups(
            results,
            xkey
            if xkey.startswith('marker:')
            else 'cycles'
            if xkey == 'ciclo_acumulado'
            else 'frequency'
            if xkey == 'f_Hz'
            else 'voltage',
        )
        self.fill_choices(
            self.comp_group,
            [('All series', None)] + [(g['label'], k) for k, g in groups.items()],
        )
        chosen = self.comp_group.currentData()
        ax = self.comp_plot.axes()
        count = 0
        missing = 0
        for i, (gid, group) in enumerate(groups.items()):
            if chosen is not None and chosen != gid:
                continue
            if not metric:
                continue
            data = sorted(group['results'], key=lambda r: r.summary.get(xkey, np.inf))
            x = np.array([r.summary.get(xkey, np.nan) for r in data], dtype=float)
            y = np.array([r.summary.get(key, np.nan) for r in data], dtype=float)
            se = np.array(
                [r.summary.get(metric.error, np.nan) if metric.error else np.nan for r in data],
                dtype=float,
            )
            good = np.isfinite(x) & np.isfinite(y)
            if xkey == 'f_Hz':
                good &= x > 0
            if not good.any():
                continue
            color = COLORS[i % len(COLORS)]
            ax.plot(x[good], y[good], '-o', ms=4, lw=1.2, color=color, label=group['label'])
            err = good & np.isfinite(se) & (se >= 0)
            if self.comp_errors.isChecked() and err.any():
                ax.errorbar(
                    x[err],
                    y[err],
                    yerr=se[err],
                    fmt='none',
                    ecolor=color,
                    capsize=3,
                    lw=1,
                )
            count += int(good.sum())
            missing += int((good & ~err).sum())
        xlabel = {
            'V_grupo_V': 'Nominal group voltage (V)',
            'Emax_kVcm': 'Measured E amplitude (kV/cm)',
            'V_amplitude_medida_V': 'Voltage amplitude calculated from E and d (V)',
            'ciclo_acumulado': 'Accumulated cycle count',
            'f_Hz': 'Measured frequency (Hz)',
        }.get(xkey, '')
        if xkey.startswith('marker:'):
            xlabel = self.comp_x.currentText()
        ylabel = metric.label + (f' ({metric.unit})' if metric.unit else '') if metric else ''
        ax.set(xlabel=xlabel, ylabel=ylabel)
        if xkey == 'f_Hz':
            ax.set_xscale('log')
            frequency_axis(ax)
            ax.set_xlabel('Frequency')
        if count:
            ax.legend(fontsize=7, loc='upper left', bbox_to_anchor=(1.02, 1), borderaxespad=0)
        else:
            ax.text(
                0.5,
                0.5,
                'Select analyzed files and choose a series and parameter.',
                transform=ax.transAxes,
                ha='center',
                wrap=True,
            )
        ax.grid(alpha=0.2)
        self.comp_plot.draw()
        grouping = (
            'Accumulated cycles come from the cycle marker, not from the periods in the time record.'
            if xkey == 'ciclo_acumulado'
            else 'Series are defined by explicit numeric markers and folder identity.'
            if any((r.signal.metadata.get('source_format') == 'bulk_legacy' for r in results))
            else 'Series use explicit markers and folder identity.'
        )
        self.comp_label.setText(
            f'{count} measurements. {grouping} Errors: one SE where available; {missing} sample(s) without an error estimate.'
        )

    def render_curves(self, *_):
        if self.loading or not hasattr(self, 'curve_plot'):
            return
        self.ensure_selected_results()
        self.refresh_marker_choices()
        self.refresh_metrics()
        results = self.filtered_results(True)
        vary = self.curve_vary.currentData()
        groups = series_groups(results, vary)
        self.fill_choices(self.curve_group, [(g['label'], k) for k, g in groups.items()])
        selected = self.curve_group.currentData()
        group = groups.get(selected)
        kind = self.curve_kind.currentData()
        method = self.residual_method.currentData()
        window = self.curve_smoothing.value()
        axis = self.curve_axis.currentData()
        base_kind = kind[:-2] if kind.endswith('_F') else kind
        self.residual_method.setEnabled(base_kind in ['JRES', 'RESINT'])
        ax = self.curve_plot.axes()
        count = 0
        skipped = []
        if group:
            bulk = any((not np.isfinite(r.summary.get('V_grupo_V', np.nan)) for r in group['results']))
            sortkey = (
                vary
                if vary.startswith('marker:')
                else 'ciclo_acumulado'
                if vary == 'cycles'
                else ('Emax_kVcm' if bulk else 'V_grupo_V')
                if vary == 'voltage'
                else 'f_grupo_Hz'
            )
            for i, result in enumerate(
                sorted(group['results'], key=lambda r: r.summary.get(sortkey, np.inf))
            ):
                try:
                    x, y = curve_data(result, kind, window, method, axis)
                except ValueError as exc:
                    skipped.append(str(exc))
                    continue
                s = result.summary
                value = s[sortkey]
                label = (
                    f'{value:g} cycles'
                    if vary == 'cycles'
                    else f'{value:.4g} kV/cm'
                    if vary == 'voltage' and bulk
                    else f'{value:g} V'
                    if vary == 'voltage'
                    else format_frequency(value)
                )
                if vary.startswith('marker:'):
                    label = f'{value:g} {vary.split(":", 2)[2]}'.strip()
                if vary == 'cycles':
                    from matplotlib import colormaps

                    color = colormaps['viridis'](0.08 + 0.8 * i / max(1, len(group['results']) - 1))
                else:
                    color = COLORS[i % len(COLORS)]
                if base_kind == 'TOTAL':
                    _, measured = curve_data(
                        result,
                        'JE_F' if kind.endswith('_F') else 'JE',
                        window,
                        method,
                        axis,
                    )
                    (measured_line,) = ax.plot(
                        x,
                        measured,
                        '.',
                        ms=3,
                        markevery=max(1, len(x) // 450),
                        alpha=0.6,
                        color=color,
                        label=label + ' • experimental',
                    )
                    measured_line.set_gid(result.signal.source.uid + ':experimental')
                (line,) = ax.plot(
                    x,
                    y,
                    lw=1.5 if base_kind == 'TOTAL' else 1.2,
                    color=color,
                    label=label + ' • background + peaks' if base_kind == 'TOTAL' else label,
                )
                line.set_gid(result.signal.source.uid + (':modelo_total' if base_kind == 'TOTAL' else ''))
                count += 1
        current = base_kind in CURRENT_CURVES
        ylabel = (
            ('J/f (µC/cm²)' if kind.endswith('_F') else 'J (µA/cm²)')
            if current
            else 'Integrated residual D (µC/cm²)'
            if kind in ('RESINT', 'BGINT')
            else 'Conduction-corrected D (µC/cm²)'
            if kind in ('NO_COND', 'BGLEAK')
            else 'Reconstructed, centered D (µC/cm²)'
            if kind.startswith('PV')
            else 'Centered D (µC/cm²)'
        )
        ax.set(
            xlabel='E (kV/cm)' if axis == 'field' else 'Derived voltage (V)',
            ylabel=ylabel,
            title=group['label'] if group else 'Choose a series',
        )
        ax.axhline(0, color='.7', lw=0.6)
        ax.axvline(0, color='.7', lw=0.6)
        ax.grid(alpha=0.2)
        if count:
            ax.legend(
                fontsize=8,
                ncol=2 if count > 7 else 1,
                loc='upper left',
                bbox_to_anchor=(1.02, 1),
                borderaxespad=0,
            )
        else:
            ax.text(
                0.5,
                0.5,
                'Select analyzed files and choose a group.',
                transform=ax.transAxes,
                ha='center',
                wrap=True,
            )
        self.curve_plot.draw()
        info = f'{count} curves; display moving average = {window} sample(s).'
        if vary == 'cycles':
            info += " Legend values are accumulated treatment cycles from each file's cycle marker."
        if kind.endswith('_F'):
            info += ' J/f uses f = 1/T of each analyzed period in Hz. It does not alter fits or automatically remove leakage.'
        if kind in ('DCOND', 'DDIEL'):
            info += ' Each integrated contribution is centered at its midrange for display. Original integrals and closure are retained.'
        elif base_kind == 'TOTAL':
            info += ' Total model overlaid on filtered measured current. Includes any extended auxiliary background; pending fits are not replaced by zero.'
        elif kind == 'RESINT':
            info += ' The selected background includes the dielectric response. Its residual is not necessarily pure ferroelectric polarization. Closure is not forced.'
        elif kind == 'NO_COND':
            info += ' Removes σE and J₀ and retains the dielectric term. Closure is not forced.'
        elif kind.startswith('PV'):
            info += " Models extend to each branch's measured field extrema. Reconstruction can be partial; check branch statuses. Closure is not forced."
        elif kind.startswith('BG'):
            info += ' Advanced backgrounds are effective and model dependent. g(E) includes the offset. Conduction/dielectric separation requires a shared model. Closure is not forced.'
        else:
            info += ' Display smoothing does not change fitted parameters.'
        if skipped:
            info += ' ' + '; '.join(dict.fromkeys(skipped))
        self.curve_label.setText(info)

    def reset_comparison_choices(self):
        for widget in [
            self.comp_group,
            self.curve_group,
            self.sample_filter,
            self.curve_sample,
        ]:
            widget.blockSignals(True)
            widget.clear()
            widget.blockSignals(False)
