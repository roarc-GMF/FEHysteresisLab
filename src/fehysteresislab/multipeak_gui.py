"""Per-component editor and cancellable execution of the simultaneous fit."""

from __future__ import annotations
import copy, json, threading
from dataclasses import asdict
import numpy as np
import pandas as pd
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QWidget,
    QGroupBox,
    QVBoxLayout,
    QHBoxLayout,
    QFormLayout,
    QGridLayout,
    QLabel,
    QPushButton,
    QCheckBox,
    QComboBox,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QDialog,
    QDialogButtonBox,
    QLineEdit,
    QColorDialog,
    QMessageBox,
    QProgressDialog,
)
from matplotlib.widgets import SpanSelector
from .multipeak import (
    new_component,
    compare_models,
    computation_context,
    FitCancelled,
    COLORS,
)
from .peakfit import configuration, extended_models
from .physical import current_scale
from .widgets import ColumnTable


class ComponentDialog(QDialog):
    def __init__(self, component, parent=None):
        super().__init__(parent)
        self.component = copy.deepcopy(component)
        self.fields = {}
        self.setWindowTitle('Component parameters')
        self.resize(690, 460)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        layout.addLayout(form)
        self.name = QLineEdit(component.get('name', 'Peak'))
        form.addRow('Figure label', self.name)
        self.color = QLineEdit(component.get('color', COLORS[0]))
        row = QWidget()
        hl = QHBoxLayout(row)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.addWidget(self.color)
        b = QPushButton('Choose color…')
        b.clicked.connect(self.pick_color)
        hl.addWidget(b)
        form.addRow('Color', row)
        self.shape = QComboBox()
        self.shape.addItem('Symmetric pseudo-Voigt', 'pv')
        self.shape.addItem('Asymmetric pseudo-Voigt (split)', 'split')
        self.shape.setCurrentIndex(self.shape.findData(component.get('shape', 'pv')))
        form.addRow('Profile', self.shape)
        self.polarity = QComboBox()
        self.polarity.addItem('Positive', 1)
        self.polarity.addItem('Negative', -1)
        self.polarity.setCurrentIndex(self.polarity.findData(component.get('polarity', 1)))
        form.addRow('Amplitude polarity', self.polarity)
        grid = QGridLayout()
        layout.addLayout(grid)
        for col, label in enumerate(['Parameter', 'Initial', 'Minimum', 'Maximum', 'Fix']):
            grid.addWidget(QLabel(label), 0, col)
        for i, (key, label) in enumerate(
            [
                ('height', 'Height |J| (µA/cm²)'),
                ('center', 'Center (kV/cm)'),
                ('fwhm', 'Total FWHM (kV/cm)'),
                ('eta', 'Lorentzian η'),
                ('asym', 'Right / left width ratio'),
            ],
            1,
        ):
            grid.addWidget(QLabel(label), i, 0)
            fields = []
            for col, suffix in enumerate(['', '_min', '_max'], 1):
                val = component.get(key + suffix)
                w = QLineEdit('' if val is None else f'{val:.10g}')
                w.setPlaceholderText('Automatic' if key == 'height' else '')
                grid.addWidget(w, i, col)
                fields.append(w)
            fixed = QCheckBox()
            fixed.setChecked(component.get('fixed', {}).get(key, False))
            grid.addWidget(fixed, i, 4)
            self.fields[key] = (*fields, fixed)
        note = QLabel(
            'Center bounds lie within the common branch region. FWHM must respect sampling resolution. Components may share η. Asymmetry applies only to split profiles.'
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.accepted.connect(self.validate)
        box.rejected.connect(self.reject)
        layout.addWidget(box)

    def pick_color(self):
        color = QColorDialog.getColor(parent=self)
        if color.isValid():
            self.color.setText(color.name())

    def values(self):
        from matplotlib.colors import is_color_like

        out = copy.deepcopy(self.component)
        out.update(
            name=self.name.text().strip() or 'Peak',
            color=self.color.text().strip(),
            shape=self.shape.currentData(),
            polarity=self.polarity.currentData(),
            fixed={},
        )
        if not is_color_like(out['color']):
            raise ValueError('Choose a valid color.')
        for key, (value, lo, hi, fixed) in self.fields.items():
            for suffix, w in [('', value), ('_min', lo), ('_max', hi)]:
                text = w.text().strip().replace(',', '.')
                number = float(text) if text else None
                if number is None and (not (key == 'height' and suffix in ('', '_max'))):
                    raise ValueError('Enter values for ' + key + '.')
                if number is not None and (not np.isfinite(number)):
                    raise ValueError('Use finite values.')
                out[key + suffix] = number
            low, high = (out[key + '_min'], out[key + '_max'])
            initial = out[key]
            if high is not None and low > high:
                raise ValueError('Minimum exceeds maximum: ' + key)
            if fixed.isChecked() and initial is None:
                raise ValueError('Enter a value before fixing it: ' + key)
            if initial is not None and (initial < low or (high is not None and initial > high)):
                raise ValueError('Initial value lies outside its bounds: ' + key)
            out['fixed'][key] = fixed.isChecked()
        if (
            out['height_min'] < 0
            or out['fwhm_min'] < 0
            or out['fwhm'] <= 0
            or (out['eta_min'] < 0)
            or (out['eta_max'] > 1)
            or (out['asym_min'] <= 0)
        ):
            raise ValueError('Check the physical bounds on height, width, η and asymmetry.')
        return out

    def validate(self):
        try:
            self.values()
            self.accept()
        except (ValueError, TypeError) as exc:
            QMessageBox.warning(self, 'Check component settings', str(exc))


class MultiPanel(QGroupBox):
    def __init__(self, owner, target):
        super().__init__('Fit multiple peaks per branch')
        self.owner = owner
        self.target = target
        self.restoring = False
        self.setCheckable(True)
        self.setChecked(False)
        outer = QVBoxLayout(self)
        self.body = QWidget()
        outer.addWidget(self.body)
        layout = QVBoxLayout(self.body)
        layout.setContentsMargins(0, 0, 0, 0)
        self.body.hide()
        self.toggled.connect(self.body.setVisible)
        note = QLabel(
            'One common region and one auxiliary background for the sum. Each component has its own center, width, bounds and fixed parameters.'
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.shared = QCheckBox('Share η')
        row.addWidget(self.shared)
        row.addWidget(QLabel('Starting points'))
        self.starts = QSpinBox()
        self.starts.setRange(1, 30)
        self.starts.setValue(6)
        row.addWidget(self.starts)
        self.shared.setToolTip(
            'A useful initial constraint for a broad peak with a shoulder; sharing can be disabled.'
        )
        self.starts.setToolTip(
            'Number of starting conditions used to assess stability. The fit can be cancelled.'
        )
        self.table = ColumnTable(0, 4)
        self.table.setHorizontalHeaderLabels(['Enabled / name', 'Center', 'FWHM', 'Profile'])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setMaximumHeight(170)
        layout.addWidget(self.table)
        row = QHBoxLayout()
        layout.addLayout(row)
        for text, slot in [
            ('+', self.add),
            ('Remove', self.remove),
            ('Parameters…', self.edit),
        ]:
            b = QPushButton(text)
            b.clicked.connect(slot)
            row.addWidget(b)
        self.click = QPushButton('Add by clicking the J–E plot')
        self.click.setCheckable(True)
        self.click.toggled.connect(self.arm_click)
        layout.addWidget(self.click)
        row = QHBoxLayout()
        layout.addLayout(row)
        b = QPushButton('Compare 1 / asymmetric / N')
        b.clicked.connect(lambda: owner.compare_multi_models(self.sign(), self.maxmodels.value()))
        row.addWidget(b)
        self.maxmodels = QSpinBox()
        self.maxmodels.setRange(2, 6)
        self.maxmodels.setValue(3)
        self.maxmodels.setToolTip('Maximum symmetric components for comparison')
        row.addWidget(self.maxmodels)
        self.table.itemDoubleClicked.connect(lambda *_: self.edit())
        self.table.itemChanged.connect(self.changed_enabled)
        self.toggled.connect(self.toggle)
        self.shared.toggled.connect(self.settings)
        self.starts.valueChanged.connect(self.settings)
        target.currentIndexChanged.connect(self.restore)

    def sign(self):
        return int(self.target.currentData() or 1)

    def branch(self):
        return (
            configuration(self.owner.review())['branches'][str(self.sign())] if self.owner.review() else None
        )

    def restore(self, *_):
        b = self.branch()
        self.restoring = True
        try:
            self.setChecked(bool(b and b.get('multi')))
            self.shared.setChecked(bool(b and b.get('shared_eta', False)))
            self.starts.setValue(int(b.get('starts', 6)) if b else 6)
            comps = b.get('components', []) if b else []
            self.table.setRowCount(len(comps))
            for i, s in enumerate(comps):
                item = QTableWidgetItem(s.get('name', s['id']))
                item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
                item.setCheckState(Qt.Checked if s.get('enabled', True) else Qt.Unchecked)
                self.table.setItem(i, 0, item)
                for j, value in enumerate(
                    [
                        f'{s["center"]:.5g}',
                        f'{s["fwhm"]:.5g}',
                        'Asymmetric' if s.get('shape') == 'split' else 'PV',
                    ],
                    1,
                ):
                    self.table.setItem(i, j, QTableWidgetItem(value))
            if comps:
                self.table.selectRow(0)
            self.click.setChecked(False)
        finally:
            self.restoring = False

    def toggle(self, checked):
        if self.restoring or self.owner.loading or (not self.owner.review()):
            return
        b = self.branch()
        b['multi'] = checked
        if checked:
            b['mode'] = 'fit'
            if not b.get('components'):
                b['components'] = [self.owner.seed_component(self.sign(), b)]
            if self.owner.bg_mode.currentData() != 'off':
                old = self.owner.loading
                self.owner.loading = True
                self.owner.bg_refine.setChecked(False)
                self.owner.loading = old
        self.owner.commit_multi_branch(self.sign(), b)

    def settings(self, *_):
        if self.restoring or self.owner.loading or (not self.owner.review()):
            return
        b = self.branch()
        b.update(shared_eta=self.shared.isChecked(), starts=self.starts.value())
        self.owner.commit_multi_branch(self.sign(), b)

    def add(self, checked=False, center=None):
        b = self.branch()
        if not b:
            return
        comps = b.setdefault('components', [])
        ids = {s['id'] for s in comps}
        index = 1
        while f'p{index}' in ids:
            index += 1
        if center is None:
            center = b['lo'] + (b['hi'] - b['lo']) * (len(comps) + 1) / (len(comps) + 2)
        comps.append(new_component(b, self.sign(), center, index))
        b.update(multi=True, mode='fit')
        self.owner.commit_multi_branch(self.sign(), b)
        self.table.selectRow(len(comps) - 1)

    def remove(self):
        b = self.branch()
        i = self.table.currentRow()
        if b and 0 <= i < len(b.get('components', [])):
            b['components'].pop(i)
            self.owner.commit_multi_branch(self.sign(), b)

    def edit(self):
        b = self.branch()
        i = self.table.currentRow()
        if not b or not 0 <= i < len(b.get('components', [])):
            return
        dlg = ComponentDialog(b['components'][i], self.owner)
        if dlg.exec() == QDialog.Accepted:
            b['components'][i] = dlg.values()
            self.owner.commit_multi_branch(self.sign(), b)
            self.table.selectRow(i)

    def changed_enabled(self, item):
        if self.restoring or item.column() != 0:
            return
        b = self.branch()
        b['components'][item.row()]['enabled'] = item.checkState() == Qt.Checked
        self.owner.commit_multi_branch(self.sign(), b)

    def arm_click(self, active):
        if self.restoring:
            return
        if active:
            self.owner._multi_click_panel = self
            self.owner.message('Click the initial peak center inside the selected branch ROI.')
        elif getattr(self.owner, '_multi_click_panel', None) is self:
            self.owner._multi_click_panel = None


class FitWorker(QThread):
    result_ready = Signal(object)
    failed = Signal(str)
    progress = Signal(str)

    def __init__(self, task, parent=None):
        super().__init__(parent)
        self.task = task
        self.cancel_event = threading.Event()

    def run(self):
        try:
            with computation_context(self.cancel_event, self.progress.emit):
                result = self.task()
            if not self.cancel_event.is_set():
                self.result_ready.emit(result)
        except FitCancelled:
            pass
        except Exception as exc:
            self.failed.emit(str(exc))


class MultiPeakMixin:
    def open_multi_demo(self):
        if not self.maybe_save():
            return
        from .demo import multi_demo_project
        from .workflow import read_signal, default_review

        self.project = multi_demo_project()
        self.reviews = {}
        self.results = {}
        self.signals = {}
        self.selected = {s.uid for s in self.project.sources}
        self.invalid = set()
        self.pv_preview = None
        for source in self.project.sources:
            signal = read_signal(source)
            review = default_review(signal)
            self.signals[source.uid] = signal
            review.period_confirmed = True
            review.background_fit = dict(
                mode='paired',
                degree=1,
                epsilon_degree=0,
                n=600,
                margin=0.02,
                refine=False,
                manual_regions=False,
                exclusions={
                    '1': dict(enabled=True, lo=-100, hi=850),
                    '-1': dict(enabled=True, lo=-850, hi=100),
                },
            )
            branches = {}
            for sign in (1, -1):
                b = dict(
                    mode='fit',
                    lo=-100 if sign == 1 else -850,
                    hi=850 if sign == 1 else 100,
                    n=500,
                    baseline='zero',
                    polarity=sign,
                    multi=True,
                    shared_eta=True,
                    starts=6,
                    components=[],
                )
                centers = (
                    [300] if 'asymmetric' in source.name else [180, 410 if 'shoulder' in source.name else 550]
                )
                for i, center in enumerate(centers, 1):
                    s = new_component(b, sign, sign * center, i)
                    s['fwhm'] = (
                        300 if len(centers) == 1 else 330 if 'shoulder' in source.name and i == 1 else 180
                    )
                    b['components'].append(s)
                branches[str(sign)] = b
            review.peak_fit = dict(source='background', window=1, branches=branches)
            self.reviews[source.uid] = review
        self.current_uid = None
        self.current_signal = None
        self.project_path = None
        self.reset_comparison_choices()
        self.populate_tree()
        self.select_source(self.project.sources[0].uid)
        self.dirty = False
        self.tabs.setCurrentWidget(self.pv_tab)
        self.message(
            'SYNTHETIC examples: separated peaks, a shoulder and one asymmetric peak. Edit components or compare models in Peak fitting.'
        )

    def build_multi_controls(self, left):
        self.multi_panel = MultiPanel(self, self.pv_target)
        left.addWidget(self.multi_panel)
        left.removeWidget(self.multi_panel)
        left.insertWidget(left.indexOf(self.pv_editor), self.multi_panel)
        self.bg_multi_panel = MultiPanel(self, self.bg_target)
        self.bg_options.layout().insertWidget(3, self.bg_multi_panel)
        self._multi_worker = None
        self._multi_click_panel = None
        self.pv_plot.canvas.mpl_connect('button_press_event', self.multi_click)
        self.je_plot.canvas.mpl_connect('button_press_event', self.multi_click)

    def restore_multi_controls(self):
        for name in ('multi_panel', 'bg_multi_panel'):
            if hasattr(self, name):
                getattr(self, name).restore()
        if hasattr(self, 'pv_widgets') and self.review():
            cfg = configuration(self.review())
            for sign, widgets in self.pv_widgets.items():
                multi = bool(cfg['branches'][sign].get('multi'))
                field = widgets['polarity']
                field.setVisible(not multi)
                parent = field.parentWidget()
                label = parent.layout().labelForField(field)
                if label is not None:
                    label.setVisible(not multi)
                widgets['mode'].setItemText(
                    widgets['mode'].findData('fit'),
                    'Fit component sum' if multi else 'Fit a pseudo-Voigt peak',
                )

    def seed_component(self, sign, b):
        s = new_component(b, sign)
        result = self.result()
        if result is None and self.pv_preview and (self.pv_preview[0] == self.current_uid):
            result = self.pv_preview[1]
        if result is not None and (not result.peak_fits.empty):
            rows = result.peak_fits[result.peak_fits.ramo == sign]
            if not rows.empty:
                row = rows.iloc[0]
                if np.isfinite(row.get('E_centro_kVcm', np.nan)):
                    s.update(
                        center=float(row.E_centro_kVcm),
                        height=abs(float(row.altura_uAcm2)),
                        fwhm=float(row.FWHM_kVcm),
                        eta=float(row.eta_L),
                    )
                    return s
        if self.current_signal:
            from .workflow import extract_loop

            c = result.curve if result is not None else extract_loop(self.current_signal, self.review())[0]
            col = {
                'branches': 'J_residual_ramos_uAcm2',
                'joint': 'J_residual_conjunto_uAcm2',
                'background': 'J_bg_residual_uAcm2',
            }[configuration(self.review())['source']]
            part = c[(c.ramo == sign) & (c.E_kVcm >= b['lo']) & (c.E_kVcm <= b['hi'])]
            col = col if col in c else 'J_uAcm2'
            if not part.empty and np.isfinite(part[col]).any():
                s['center'] = float(part.loc[(s['polarity'] * part[col]).idxmax(), 'E_kVcm'])
        return s

    def commit_multi_branch(self, sign, b):
        if not self.review():
            return
        self.sync_peak_controls()
        self.review().peak_fit['branches'][str(sign)] = copy.deepcopy(b)
        widgets = self.pv_widgets[str(sign)]
        old = self.loading
        self.loading = True
        widgets['mode'].setCurrentIndex(widgets['mode'].findData(b['mode']))
        if self.bg_mode.currentData() != 'off':
            self.pv_source.setCurrentIndex(self.pv_source.findData('background'))
        self.loading = old
        self.peak_edited()
        self.restore_multi_controls()
        self.render_je()

    def multi_click(self, event):
        panel = getattr(self, '_multi_click_panel', None)
        if (
            panel is None
            or not panel.click.isChecked()
            or event.button != 1
            or (event.inaxes is None)
            or (event.xdata is None)
        ):
            return
        plot = self.pv_plot if panel is self.multi_panel else self.je_plot
        if event.canvas is not plot.canvas or str(plot.toolbar.mode):
            return
        b = panel.branch()
        if not b['lo'] <= event.xdata <= b['hi']:
            self.message('The initial center must lie inside the common ROI. Drag or edit that region first.')
            return
        panel.click.setChecked(False)
        panel.add(center=float(event.xdata))

    def run_multi_job(self, task, kind):
        if self._multi_worker is not None:
            self.message('A fit is running. Wait for completion or cancel it.')
            return
        worker = FitWorker(task, self)
        self._multi_worker = worker
        self._multi_job_kind = kind
        self._multi_job_uid = self.current_uid
        self._multi_job_signature = json.dumps(asdict(self.review()), sort_keys=True, default=str)
        dialog = QProgressDialog('Preparing simultaneous fit…', 'Cancel', 0, 0, self)
        dialog.setWindowTitle('Multi-peak fit')
        dialog.setWindowModality(Qt.WindowModal)
        dialog.setMinimumDuration(0)
        dialog.setAutoClose(False)
        dialog.canceled.connect(worker.cancel_event.set)
        worker.progress.connect(dialog.setLabelText)
        worker.result_ready.connect(self.multi_job_result)
        worker.failed.connect(lambda text: self.message(text, True))
        worker.finished.connect(self.multi_job_finished)
        self._multi_progress = dialog
        dialog.show()
        worker.start()

    def run_multi_analysis(self):
        from .workflow import analyze_review

        self.sync_regions()
        signal = copy.deepcopy(self.current_signal)
        review = copy.deepcopy(self.review())
        self.run_multi_job(lambda: analyze_review(signal, review), 'fit')

    def multi_job_finished(self):
        worker = self._multi_worker
        if worker is None:
            return
        if worker.cancel_event.is_set():
            self.message('Fit cancelled. Settings and preview remain available.')
        self._multi_progress.close()
        self._multi_progress.deleteLater()
        worker.deleteLater()
        self._multi_worker = None
        pending = getattr(self, '_multi_comparison_pending', None)
        self._multi_comparison_pending = None
        if pending is not None:
            self.show_multi_comparison(*pending)

    def multi_job_result(self, value):
        if (
            self.current_uid != self._multi_job_uid
            or json.dumps(asdict(self.review()), sort_keys=True, default=str) != self._multi_job_signature
        ):
            self.message('The file or settings changed during computation. Apply again.')
            return
        if self._multi_job_kind == 'compare':
            self._multi_comparison_pending = value
            return
        result = value
        result.review = self.review()
        advanced = self.bg_mode.currentData() != 'off'
        ok = (
            result.summary.get('BG_status') == 'ok'
            if advanced
            else len(result.baselines) == 2 and bool((result.baselines.status == 'ok').all())
        )
        self.review().baseline_confirmed = bool(ok)
        result.summary['fundo_confirmado'] = bool(ok)
        comparison = self.review().peak_fit.get('comparison', [])
        if comparison:
            result.peak_comparison = pd.DataFrame(comparison)
        self.results[self.current_uid] = result
        self.pv_preview = None
        self.dirty = True
        self.update_approval_state()
        self.refresh_metrics()
        self.update_quality()
        self.fill_fit_values()
        self.render_je()
        self.render_peak()
        self.render_contributions()
        self.render_curves()
        self.render_comparison()
        self.stage_notes.pop(self.current_uid, None)
        self.refresh_file_status(self.current_uid)
        self.message(
            'Simultaneous fit completed. Review the sum and each component before interpreting charges.'
        )

    def compare_multi_models(self, sign, max_peaks):
        if not self.review() or self.result() is None:
            self.message('Apply background and peak fits before model comparison.')
            return
        self.sync_peak_controls()
        curve = self.result().curve.copy(deep=True)
        review = copy.deepcopy(self.review())

        def task():
            table, candidates = compare_models(curve, review, sign, max_peaks)
            return (sign, table, candidates)

        self.run_multi_job(task, 'compare')

    def show_multi_comparison(self, sign, table, candidates):
        dlg = QDialog(self)
        dlg.setWindowTitle(f'Model comparison • branch {sign:+}')
        dlg.resize(1080, 520)
        layout = QVBoxLayout(dlg)
        note = QLabel(
            'All candidates use the same measured samples, ROI, filtering and fixed background. AICc/BIC are nominal criteria because differentiation and filtering can correlate noise. A lower BIC does not establish distinct physical mechanisms.'
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        keys = [
            'modelo',
            'N_livres',
            'N_usado',
            'RMSE_uAcm2',
            'AICc',
            'BIC',
            'Delta_BIC',
            'componentes_resolvidos',
            'status',
        ]
        view = ColumnTable(len(table), len(keys))
        view.setHorizontalHeaderLabels(keys)
        view.setSelectionBehavior(QTableWidget.SelectRows)
        view.setEditTriggers(QTableWidget.NoEditTriggers)
        layout.addWidget(view)
        for i, row in enumerate(table.to_dict('records')):
            for j, key in enumerate(keys):
                val = row.get(key, '—')
                view.setItem(
                    i,
                    j,
                    QTableWidgetItem(f'{val:.5g}' if isinstance(val, (float, np.floating)) else str(val)),
                )
        view.resizeColumnsToContents()
        view.selectRow(int(table.BIC.fillna(np.inf).argmin()))
        box = QDialogButtonBox(QDialogButtonBox.Close)
        use = box.addButton('Use selected model', QDialogButtonBox.AcceptRole)
        layout.addWidget(box)
        box.rejected.connect(dlg.reject)

        def adopt():
            i = view.currentRow()
            if i < 0 or not np.isfinite(table.iloc[i].get('BIC', np.nan)):
                return
            self.commit_multi_branch(sign, candidates[i])
            records = table.copy()
            records['ramo'] = sign
            self.review().peak_fit['comparison'] = records.replace({np.nan: None}).to_dict('records')
            dlg.accept()

        use.clicked.connect(adopt)
        dlg.exec()

    def render_multi_peak(self):
        from .workflow import extract_loop

        self.pv_table.setHorizontalHeaderLabels(['Branch', 'Sum status', 'Components'])
        old = getattr(self, 'pv_span', None)
        if old is not None:
            old.set_active(False)
            old.disconnect_events()
        self.pv_span = None
        ax = self.pv_plot.axes()
        result = self.result()
        stale = result is None
        if stale and self.pv_preview and (self.pv_preview[0] == self.current_uid):
            result = self.pv_preview[1]
        cfg = configuration(self.review())
        source = cfg['source']
        column = {
            'branches': 'J_residual_ramos_uAcm2',
            'joint': 'J_residual_conjunto_uAcm2',
            'background': 'J_bg_residual_uAcm2',
        }[source]
        scale, label = current_scale(self.review().period, self.pv_current_scale.currentData())
        details = []
        mode = self.pv_mode.currentData()
        if stale and mode == 'errors':
            self._select_peak_current()
            mode = 'current'
        c = (
            result.curve
            if result is not None
            else extract_loop(self.current_signal, self.review())[0]
            if self.current_signal
            else None
        )
        if c is not None:
            for sign, color in [(1, '#17658a'), (-1, '#cc6e2e')]:
                part = c[c.ramo == sign].sort_values('E_kVcm')
                available = column in c and np.isfinite(part[column]).any()
                col = column if available else 'J_uAcm2'
                if mode == 'current':
                    ax.plot(
                        part.E_kVcm,
                        part[col] * scale,
                        color=color,
                        lw=0.8,
                        alpha=0.65,
                        label=f'{("Residual" if available else "Measured J; background pending")} {sign:+}',
                    )
            if result is not None and (not stale):
                pts = result.peak_fit_points
                if mode == 'errors' and (not pts.empty):
                    for sign, color in [(1, '#17658a'), (-1, '#cc6e2e')]:
                        p = pts[pts.ramo == sign]
                        ax.scatter(
                            p.E_kVcm,
                            p.residuo_ajuste_uAcm2 * scale,
                            s=8,
                            color=color,
                            label=f'Residual {sign:+}',
                        )
                elif mode == 'current':
                    ext = extended_models(c, result.peak_fits, self.review().period)
                    comps = result.peak_components
                    if not ext.empty:
                        for (sign, cid), p in ext.groupby(['ramo', 'pico_id'], sort=False):
                            is_sum = cid == 'soma'
                            rows = (
                                comps[(comps.ramo == sign) & (comps.pico_id == cid)]
                                if not comps.empty
                                else comps
                            )
                            row = rows.iloc[0] if not rows.empty else {}
                            resolved = bool(p.resolvido.iloc[0])
                            color = (
                                ('#172b4d' if sign == 1 else '#733d48')
                                if is_sum
                                else row.get('cor', COLORS[0])
                            )
                            text = (
                                f'Sum {sign:+}'
                                if is_sum
                                else f'{row.get("nome", cid)} ({sign:+})'
                                + (' • uncertain' if not resolved else '')
                            )
                            (line,) = ax.plot(
                                p.E_kVcm,
                                p.J_pico_pv_uAcm2 * scale,
                                color=color,
                                lw=2.0 if is_sum else 1.3,
                                ls='--',
                                alpha=1.0 if resolved or is_sum else 0.65,
                                label=text,
                            )
                            line.set_gid(f'multipico:{sign}:{cid}')
                            if resolved:
                                (inside,) = ax.plot(
                                    p.E_kVcm,
                                    np.where(p.dentro_ROI, p.J_pico_pv_uAcm2 * scale, np.nan),
                                    color=color,
                                    lw=2.0 if is_sum else 1.3,
                                    label='_nolegend_',
                                )
                                inside.set_gid(f'multipico:{sign}:{cid}:ROI')
                            if is_sum and cfg['branches'][str(sign)].get('baseline', 'zero') != 'zero':
                                ax.plot(
                                    p.E_kVcm,
                                    np.where(
                                        p.dentro_ROI,
                                        p.J_modelo_local_uAcm2 * scale,
                                        np.nan,
                                    ),
                                    ':',
                                    color=color,
                                    label=f'Sum and auxiliary background {sign:+}',
                                )
                    if not pts.empty:
                        ax.scatter(
                            pts.E_kVcm,
                            pts.J_ajuste_filtrada_uAcm2 * scale,
                            s=6,
                            color='.35',
                            alpha=0.25,
                            label='Measured fit samples',
                        )
                for i, sign in enumerate((1, -1)):
                    rows = result.peak_fits[result.peak_fits.ramo == sign]
                    row = rows.iloc[0] if not rows.empty else {}
                    for j, value in enumerate(
                        (
                            f'Branch {sign:+}',
                            row.get('status', 'pending'),
                            f'{row.get("N_componentes_resolvidos", 0)}/{row.get("N_componentes", 0)} resolved',
                        )
                    ):
                        self.pv_table.setItem(i, j, QTableWidgetItem(str(value)))
                    details.append(f'Branch {sign:+}: {row.get("status", "pending")}')
                for row in result.peak_components.to_dict('records'):
                    q = row['Q_modelo_ramo_uCcm2']
                    details.append(
                        f'{row["nome"]} ({row["ramo"]:+}): center {row["E_centro_kVcm"]:.5g}; FWHM {row["FWHM_kVcm"]:.5g}; η={row["eta_L"]:.4g}\nModel charge = {q:.6g} µC/cm²; outside ROI: {100 * row["fracao_carga_fora_ROI"]:.2g}%\n{row["status"]}'
                    )
                details.append(
                    'Charges use measured time. Unresolved components remain model estimates only. Closure is not forced. Standard errors are local and conditional on model and noise.'
                )
            else:
                for i, sign in enumerate((1, -1)):
                    for j, value in enumerate(
                        (
                            f'Branch {sign:+}',
                            'settings pending',
                            len(cfg['branches'][str(sign)].get('components', [])),
                        )
                    ):
                        self.pv_table.setItem(i, j, QTableWidgetItem(str(value)))
            if mode == 'current':
                b = cfg['branches'][str(self.pv_target.currentData())]
                ax.axvspan(
                    b['lo'],
                    b['hi'],
                    alpha=0.13,
                    color='#e0aa43',
                    label='Common ROI of the selected branch',
                )
                self.pv_span = SpanSelector(
                    ax,
                    self.span_peak,
                    'horizontal',
                    useblit=True,
                    props={'alpha': 0.17, 'facecolor': '#d77b2f'},
                    interactive=True,
                )
                if stale:
                    for s in b.get('components', []):
                        if not s.get('enabled', True):
                            continue
                        ax.axvline(
                            s['center'],
                            color=s.get('color', COLORS[0]),
                            lw=0.8,
                            ls=':',
                            label=s.get('name', s['id']) + ' • initial estimate',
                        )
        self.pv_status.setText(
            'Pending settings: drag the common range, add components and apply the fit.'
            if stale
            else 'Sum and components were fitted simultaneously. Review correlations, stability and extrapolation before interpreting individual peaks.'
        )
        self.pv_details.setPlainText('\n\n'.join(details))
        ax.set(
            xlabel='E (kV/cm)',
            ylabel=label if mode == 'current' else label.replace('J', 'J residual', 1),
            title='Simultaneous peak decomposition'
            if mode == 'current'
            else 'Data − component sum and auxiliary background',
        )
        ax.axhline(0, color='.6', lw=0.6)
        ax.grid(alpha=0.2)
        if ax.get_legend_handles_labels()[0]:
            ax.legend(fontsize=8, loc='upper left', bbox_to_anchor=(1.02, 1), borderaxespad=0)
        self.pv_plot.draw()
