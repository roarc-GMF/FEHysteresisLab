"""Integration of the figure editor with the review workflow and .hlab projects."""

import copy, re
from pathlib import Path
from PySide6.QtWidgets import (
    QGroupBox,
    QVBoxLayout,
    QHBoxLayout,
    QCheckBox,
    QLabel,
    QPushButton,
)
from .figure_export import merged_settings, save_figure, FORMATS
from .figure_export_gui import FigureExportDialog, number, integer, combo


class PublicationMixin:
    def publication_targets(self):
        return {
            'curves': (self.render_curves, self.curve_plot, 'Curves'),
            'parameters': (self.render_comparison, self.comp_plot, 'Parameters'),
            'peakfit': (self.render_peak, self.pv_plot, 'Peak_fit'),
            'contributions': (
                self.render_contributions,
                self.contrib_plot,
                'Contributions_reconstruction',
            ),
            'background': (self.render_je, self.je_plot, 'JE_background'),
            'polarization': (self.render_pe, self.pe_plot, 'PE_fits'),
            'period': (self.preview_period, self.period_plot, 'Period'),
        }

    def bind_publication_toolbars(self):
        for key, (_, plot, _) in self.publication_targets().items():
            plot.toolbar.export_callback = lambda k=key: self.export_plot(k)

    def publication_key(self, which):
        widgets = {
            'curves': ('curve_kind', 'curve_axis', 'curve_vary', 'curve_group'),
            'parameters': ('comp_x', 'comp_y', 'comp_group'),
            'peakfit': ('pv_source', 'pv_mode', 'pv_current_scale'),
            'contributions': ('contrib_family', 'contrib_mode'),
            'background': ('bg_mode', 'je_mode', 'je_current_scale'),
        }
        key = (
            which
            + '|'
            + '|'.join(
                (
                    str(
                        getattr(self, k).currentData()
                        if getattr(self, k).currentData() is not None
                        else getattr(self, k).currentIndex()
                    )
                    for k in widgets.get(which, ())
                )
            )
        )
        if which == 'peakfit':
            from .multipeak import enabled

            if self.review() and enabled(self.review()):
                key += '|multipicos'
        return key

    def publication_config(self, which):
        defaults = merged_settings(self.figure_exports.get('defaults'))
        profile = self.figure_exports.get('profiles', {}).get(self.publication_key(which), {})
        if not profile and (not self.figure_exports.get('defaults')):
            from .multipeak import enabled

            multi = (
                which == 'peakfit'
                and self.review()
                and enabled(self.review())
                or (which == 'contributions' and self.contrib_mode.currentData() in ('MPJ', 'MPD'))
                or (which == 'curves' and self.curve_vary.currentData() == 'cycles')
            )
            if multi:
                defaults.update(width_cm=17.2, height_cm=11.5, legend_location='outside right')
        return merged_settings({**defaults, **profile})

    def store_publication_config(self, key, cfg, as_default):
        self.figure_exports.setdefault('profiles', {})[key] = copy.deepcopy(cfg)
        if as_default:
            general = {
                k: copy.deepcopy(v)
                for k, v in cfg.items()
                if k not in ('axes', 'series', 'annotations', 'file_stem', 'suptitle')
            }
            self.figure_exports['defaults'] = general
            for other in self.figure_exports['profiles'].values():
                other.update(copy.deepcopy(general))
        self.refresh_publication_controls()
        self.dirty = True

    def export_plot(self, which):
        render, plot, name = self.publication_targets()[which]
        if not plot.figure.axes:
            render()
        if not plot.figure.axes or not any((ax.has_data() for ax in plot.figure.axes)):
            self.message('Select a curve or computed plot before exporting.', True)
            return
        key = self.publication_key(which)
        dialog = FigureExportDialog(
            plot.figure,
            self.publication_config(which),
            self,
            on_apply=lambda cfg, as_default: self.store_publication_config(key, cfg, as_default),
            stem=name,
        )
        dialog.exec()

    def export_active_figure(self):
        widget = self.tabs.currentWidget()
        for which, tab in [
            ('curves', 'curves_tab'),
            ('parameters', 'comp_tab'),
            ('peakfit', 'pv_tab'),
            ('contributions', 'contributions_tab'),
            ('background', 'je_tab'),
            ('polarization', 'pe_tab'),
            ('period', 'period_tab'),
        ]:
            if widget is getattr(self, tab):
                self.export_plot(which)
                return
        self.export_plot(self.publication_target.currentData())

    def build_publication_controls(self):
        group = QGroupBox('Figure export settings')
        layout = QVBoxLayout(group)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.export_png = QCheckBox('Include figures')
        self.export_png.setChecked(True)
        row.addWidget(self.export_png)
        self.png_checks = {}
        for key, label in [
            ('curves', 'Curves'),
            ('parameters', 'Parameters'),
            ('peakfit', 'Peaks'),
            ('contributions', 'Contributions'),
            ('background', 'J–E background'),
        ]:
            w = QCheckBox(label)
            w.setChecked(True)
            row.addWidget(w)
            self.png_checks[key] = w
        cfg = merged_settings(self.figure_exports.get('defaults'))
        row = QHBoxLayout()
        layout.addLayout(row)
        self.export_width_cm = number(cfg['width_cm'], 0.5, 60)
        self.export_height_cm = number(cfg['height_cm'], 0.5, 60)
        self.export_dpi = integer(cfg['dpi'], 72, 2400)
        self.export_format = combo([(k, k) for k in FORMATS], cfg['format'])
        for text, w in [
            ('Width (cm)', self.export_width_cm),
            ('Height (cm)', self.export_height_cm),
            ('DPI', self.export_dpi),
            ('Format', self.export_format),
        ]:
            row.addWidget(QLabel(text))
            row.addWidget(w)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.publication_target = combo(
            [
                ('Curve series', 'curves'),
                ('Parameters', 'parameters'),
                ('Peak fitting', 'peakfit'),
                ('Contributions', 'contributions'),
                ('J–E background', 'background'),
                ('P–E fits', 'polarization'),
                ('Period', 'period'),
            ]
        )
        row.addWidget(self.publication_target, 1)
        edit = QPushButton('Edit style and preview…')
        edit.clicked.connect(lambda: self.export_plot(self.publication_target.currentData()))
        row.addWidget(edit)
        note = QLabel(
            'Control physical dimensions, fonts, series labels/colors, lines, markers, axes and legends. Export buttons and the toolbar open the same editor. Settings are saved in .hlab projects.'
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        for w in (self.export_width_cm, self.export_height_cm, self.export_dpi):
            w.valueChanged.connect(self.sync_publication_dimensions)
        self.export_format.currentIndexChanged.connect(self.sync_publication_dimensions)
        self.export_layout.addWidget(group)

    def sync_publication_dimensions(self, *_):
        if self.loading:
            return
        values = dict(
            width_cm=self.export_width_cm.value(),
            height_cm=self.export_height_cm.value(),
            dpi=self.export_dpi.value(),
            format=self.export_format.currentData(),
        )
        self.figure_exports.setdefault('defaults', {}).update(values)
        for cfg in self.figure_exports.get('profiles', {}).values():
            cfg.update(values)
        self.dirty = True

    def refresh_publication_controls(self):
        if not hasattr(self, 'export_width_cm'):
            return
        cfg = merged_settings(self.figure_exports.get('defaults'))
        old = self.loading
        self.loading = True
        self.export_width_cm.setValue(cfg['width_cm'])
        self.export_height_cm.setValue(cfg['height_cm'])
        self.export_dpi.setValue(cfg['dpi'])
        self.export_format.setCurrentIndex(self.export_format.findData(cfg['format']))
        self.loading = old

    def save_square(self, plot, path):
        which = next(
            (key for key, (_, p, _) in self.publication_targets().items() if p is plot),
            'curves',
        )
        return save_figure(plot.figure, path, self.publication_config(which))

    def plan_publication_batch(self):
        """Figures that save_publication_batch would write: [(key, relative path)]."""
        planned = []
        for key, (render, plot, name) in self.publication_targets().items():
            if key not in self.png_checks or not self.png_checks[key].isChecked():
                continue
            if not plot.figure.axes:
                render()
            if not plot.figure.axes or not any((ax.has_data() for ax in plot.figure.axes)):
                continue
            cfg = self.publication_config(key)
            default = {
                'curves': 'Current_series',
                'parameters': 'Current_parameters',
                'peakfit': 'Current_peak_fit',
                'contributions': 'Current_contributions',
                'background': 'Current_JE_background',
            }[key]
            stem = cfg.get('file_stem') or default
            stem = re.sub('[<>:"/\\\\|?*]', '_', stem).strip(' .') or default
            planned.append((key, Path('Figures') / (stem + FORMATS[cfg['format']])))
        return planned

    def save_publication_batch(self, folder):
        files = []
        for key, relative in self.plan_publication_batch():
            path = Path(folder) / relative
            path.parent.mkdir(exist_ok=True)
            save_figure(
                self.publication_targets()[key][1].figure,
                path,
                self.publication_config(key),
            )
            files.append(path)
        return files
