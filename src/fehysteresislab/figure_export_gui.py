"""Publication-figure editor with an isolated preview and serializable settings."""

from __future__ import annotations
import copy
from pathlib import Path
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPixmap, QFont
from PySide6.QtWidgets import (
    QDialog,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QFormLayout,
    QTabWidget,
    QScrollArea,
    QSplitter,
    QLabel,
    QPushButton,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QSpinBox,
    QLineEdit,
    QPlainTextEdit,
    QListWidget,
    QListWidgetItem,
    QColorDialog,
    QFileDialog,
    QFontComboBox,
    QSizePolicy,
)
from matplotlib.backends.backend_qtagg import NavigationToolbar2QT
from .figure_export import (
    FONT_LABELS,
    PALETTES,
    FORMATS,
    populate_settings,
    series_artists,
    annotation_artists,
    validate_settings,
    preview_png,
    save_figure,
)


class ColorField(QWidget):
    changed = Signal()

    def __init__(self, value='#111111'):
        super().__init__()
        box = QHBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        self.edit = QLineEdit(value)
        self.edit.setMaximumWidth(115)
        box.addWidget(self.edit)
        self.choose = QPushButton('Color…')
        box.addWidget(self.choose)
        box.addStretch()
        self.choose.clicked.connect(self.pick)
        self.edit.textChanged.connect(self.changed)

    def text(self):
        return self.edit.text().strip()

    def setText(self, value):
        self.edit.setText(value)

    def pick(self):
        color = QColorDialog.getColor(QColor(self.text()), self, 'Choose color')
        if color.isValid():
            self.setText(color.name())


def number(value=1.0, minimum=0.0, maximum=100.0, decimals=2):
    box = QDoubleSpinBox()
    box.setRange(minimum, maximum)
    box.setDecimals(decimals)
    box.setValue(value)
    box.setKeyboardTracking(False)
    box.setMaximumWidth(125)
    return box


def integer(value=1, minimum=1, maximum=2400):
    box = QSpinBox()
    box.setRange(minimum, maximum)
    box.setValue(value)
    box.setKeyboardTracking(False)
    box.setMaximumWidth(125)
    return box


def combo(items, value=None):
    box = QComboBox()
    for label, data in items:
        box.addItem(label, data)
    index = box.findData(value)
    if index >= 0:
        box.setCurrentIndex(index)
    return box


def checked(text, value):
    box = QCheckBox(text)
    box.setChecked(bool(value))
    return box


def listen(widget, slot):
    if isinstance(widget, ColorField):
        widget.changed.connect(slot)
    elif isinstance(widget, QComboBox):
        widget.currentIndexChanged.connect(slot)
    elif isinstance(widget, QCheckBox):
        widget.toggled.connect(slot)
    elif isinstance(widget, (QDoubleSpinBox, QSpinBox)):
        widget.valueChanged.connect(slot)
    elif isinstance(widget, QPlainTextEdit):
        widget.textChanged.connect(slot)
    else:
        widget.editingFinished.connect(slot)


class PublicationToolbar(NavigationToolbar2QT):
    """The toolbar save button opens the same figure editor."""

    export_callback = None

    def save_figure(self, *args):
        if self.export_callback:
            return self.export_callback()
        parent = self.parentWidget()
        window = parent.window() if parent else None
        settings = getattr(window, 'publication_settings', {})

        def retain(cfg, as_default):
            if window is not None:
                window.publication_settings = cfg

        dialog = FigureExportDialog(self.canvas.figure, settings, window, on_apply=retain)
        return dialog.exec()


class FigureExportDialog(QDialog):
    def __init__(self, source, settings=None, parent=None, on_apply=None, stem='Figure'):
        super().__init__(parent)
        self.setWindowTitle('Publication figure • edit and export')
        self.resize(1320, 900)
        self.setMinimumSize(900, 650)
        self.loading = True
        self.on_apply = on_apply
        self.default_stem = stem
        self.source = copy.deepcopy(source)
        self.settings = populate_settings(source, settings)
        self.entries = series_artists(self.source)
        self.text_entries = annotation_artists(self.source)
        self.series_key = None
        self.axis_key = None
        self.text_key = None
        self.preview_bytes = b''
        self.preview_error = ''
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.update_preview)
        root = QVBoxLayout(self)
        note = QLabel(
            'Edit at the final publication size. Visible data and zoom are preserved; figure styling does not change scientific fits.'
        )
        note.setWordWrap(True)
        root.addWidget(note)
        splitter = QSplitter()
        root.addWidget(splitter, 1)
        self.tabs = QTabWidget()
        self.tabs.setMinimumWidth(390)
        self.tabs.setMaximumWidth(540)
        splitter.addWidget(self.tabs)
        preview = QWidget()
        box = QVBoxLayout(preview)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        box.addWidget(self.summary)
        self.preview = QLabel('Preparing preview…')
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumSize(300, 300)
        self.preview.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.preview.setStyleSheet('background:white;color:#222;border:1px solid #8795a4;')
        box.addWidget(self.preview, 1)
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setStyleSheet('color:#ffb4b4;')
        box.addWidget(self.error)
        self.use_default = checked('Use this general style for other plots', True)
        self.use_default.setToolTip(
            'Shares dimensions, fonts and general styles. Labels, axes and individual series settings remain specific to this view.'
        )
        box.addWidget(self.use_default)
        splitter.addWidget(preview)
        splitter.setSizes([440, 850])
        self.build_figure_tab()
        self.build_fonts_tab()
        self.build_axis_tab()
        self.build_series_tab()
        self.build_annotations_tab()
        buttons = QHBoxLayout()
        root.addLayout(buttons)
        refresh = QPushButton('Refresh preview')
        refresh.clicked.connect(self.update_preview)
        buttons.addWidget(refresh)
        apply = QPushButton('Save figure settings in project')
        apply.clicked.connect(self.apply_settings)
        buttons.addWidget(apply)
        buttons.addStretch()
        self.export_button = QPushButton('Export figure…')
        self.export_button.clicked.connect(self.export_image)
        buttons.addWidget(self.export_button)
        close = QPushButton('Close')
        close.clicked.connect(self.reject)
        buttons.addWidget(close)
        self.loading = False
        self.load_axis()
        self.load_series()
        self.load_annotation()
        self.queue_preview()

    def page(self, title):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        panel = QWidget()
        form = QFormLayout(panel)
        form.setRowWrapPolicy(QFormLayout.WrapLongRows)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        scroll.setWidget(panel)
        self.tabs.addTab(scroll, title)
        return form

    def queue_preview(self, *_):
        if not self.loading:
            self.timer.start(220)

    def build_figure_tab(self):
        cfg = self.settings
        form = self.page('Figure')
        presets = [
            ('Custom', None),
            ('Single column • 8.6 × 6.5 cm', (8.6, 6.5)),
            ('Double column • 17.8 × 12 cm', (17.8, 12.0)),
            ('Square • 8.6 × 8.6 cm', (8.6, 8.6)),
            ('Landscape 4:3 • 16 × 12 cm', (16.0, 12.0)),
            ('Portrait 3:4 • 12 × 16 cm', (12.0, 16.0)),
        ]
        self.preset = combo(presets)
        form.addRow('Size preset', self.preset)
        self.width = number(cfg['width_cm'], 0.5, 60)
        self.height = number(cfg['height_cm'], 0.5, 60)
        self.dpi = integer(cfg['dpi'], 72, 2400)
        self.ratio = checked('Lock aspect ratio', False)
        self.lock_ratio = cfg['width_cm'] / cfg['height_cm']
        for text, w in [
            ('Width (cm)', self.width),
            ('Height (cm)', self.height),
            ('', self.ratio),
            ('Resolution (DPI)', self.dpi),
        ]:
            form.addRow(text, w)
        self.file_format = combo([(k, k) for k in FORMATS], cfg['format'])
        form.addRow('File format', self.file_format)
        self.file_stem = QLineEdit(cfg['file_stem'])
        self.file_stem.setPlaceholderText(self.default_stem)
        form.addRow('Suggested filename', self.file_stem)
        info = QLabel(
            'PDF/SVG retain vector graphics and editable text. PNG/TIFF use the selected DPI. Font sizes are in points at the final physical dimensions.'
        )
        info.setWordWrap(True)
        form.addRow(info)
        self.global_widgets = {}
        for key, text in [
            ('background', 'Background color'),
            ('text_color', 'Text / legend color'),
        ]:
            widget = ColorField(cfg[key])
            self.global_widgets[key] = widget
            form.addRow(text, widget)
        for key, text in [
            ('transparent', 'Transparent background'),
            ('show_titles', 'Show panel titles'),
            ('grid', 'Show grid'),
            ('minor_ticks', 'Minor ticks'),
            ('ticks_inside', 'Inward ticks'),
            ('top_right_ticks', 'Top and right ticks'),
            ('show_regions', 'Show shaded regions / ROIs'),
            ('show_guides', 'Show reference lines'),
            ('show_annotations', 'Show annotations'),
            ('square_axes', 'Square plot area for each panel'),
        ]:
            widget = checked(text, cfg[key])
            self.global_widgets[key] = widget
            form.addRow(widget)
        self.suptitle = QLineEdit(cfg['suptitle'])
        form.addRow('Figure title', self.suptitle)
        self.auto_margins = checked('Automatic margins', cfg['auto_margins'])
        form.addRow(self.auto_margins)
        self.margin_widgets = {}
        for key, text in [
            ('left_mm', 'Left margin (mm)'),
            ('right_mm', 'Right margin (mm)'),
            ('bottom_mm', 'Bottom margin (mm)'),
            ('top_mm', 'Top margin (mm)'),
        ]:
            widget = number(cfg[key], 0, 300, 1)
            widget.setEnabled(not cfg['auto_margins'])
            self.margin_widgets[key] = widget
            form.addRow(text, widget)
        self.width.valueChanged.connect(lambda: self.dimensions_changed('width'))
        self.height.valueChanged.connect(lambda: self.dimensions_changed('height'))
        self.dpi.valueChanged.connect(self.sync_globals)
        self.preset.currentIndexChanged.connect(self.apply_preset)
        self.ratio.toggled.connect(
            lambda *_: setattr(self, 'lock_ratio', self.width.value() / self.height.value())
        )
        for widget in [
            self.file_format,
            self.file_stem,
            self.suptitle,
            self.auto_margins,
            *self.global_widgets.values(),
            *self.margin_widgets.values(),
        ]:
            listen(widget, self.sync_globals)

    def build_fonts_tab(self):
        cfg = self.settings
        form = self.page('Fonts / style')
        self.family = QFontComboBox()
        self.family.setCurrentFont(QFont(cfg['font_family']))
        form.addRow('Font family', self.family)
        self.font_widgets = {}
        for key, label in FONT_LABELS.items():
            w = number(cfg['fonts'][key], 1, 100, 1)
            form.addRow(label + ' (pt)', w)
            self.font_widgets[key] = w
            listen(w, self.sync_globals)
        self.size_widgets = {}
        for key, label in [
            ('line_width', 'Line width (pt)'),
            ('marker_size', 'Marker size (pt)'),
            ('marker_edge_width', 'Marker edge width (pt)'),
            ('error_width', 'Error-bar width (pt)'),
            ('spine_width', 'Spine width (pt)'),
            ('tick_width', 'Tick width (pt)'),
            ('tick_length', 'Tick length (pt)'),
        ]:
            w = number(cfg[key], 0, 100, 2)
            form.addRow(label, w)
            self.size_widgets[key] = w
            listen(w, self.sync_globals)
        self.legend_on = checked('Show legend', cfg['legend'])
        self.legend_frame = checked('Legend frame', cfg['legend_frame'])
        self.legend_columns = integer(cfg['legend_columns'], 1, 12)
        positions = [
            ('Automatic', 'best'),
            ('Upper left', 'upper left'),
            ('Upper right', 'upper right'),
            ('Lower left', 'lower left'),
            ('Lower right', 'lower right'),
            ('Upper center', 'upper center'),
            ('Lower center', 'lower center'),
            ('Center', 'center'),
            ('Outside right', 'outside right'),
        ]
        self.legend_location = combo(positions, cfg['legend_location'])
        for label, w in [
            ('', self.legend_on),
            ('', self.legend_frame),
            ('Legend columns', self.legend_columns),
            ('Legend position', self.legend_location),
        ]:
            form.addRow(label, w)
            listen(w, self.sync_globals)
        self.family.currentFontChanged.connect(self.sync_globals)
        note = QLabel('These sizes apply to all panels. Use Axes and Series to override individual styles.')
        note.setWordWrap(True)
        form.addRow(note)

    def build_axis_tab(self):
        form = self.page('Axes')
        self.axis_combo = combo(
            [
                (
                    f'Panel {i + 1} • {ax.get_ylabel() or ax.get_xlabel() or "eixos"}',
                    str(i),
                )
                for i, ax in enumerate(self.source.axes)
            ]
        )
        form.addRow('Panel to edit', self.axis_combo)
        self.axis_fields = {}
        for key, label in [
            ('xlabel', 'X-axis label'),
            ('ylabel', 'Y-axis label'),
            ('title', 'Panel title'),
            ('legend_title', 'Legend title'),
            ('panel', 'Panel label, e.g. (a)'),
        ]:
            w = QLineEdit()
            form.addRow(label, w)
            self.axis_fields[key] = w
            listen(w, self.sync_axis)
        self.axis_limits = {}
        self.axis_scales = {}
        self.axis_auto = {}
        for letter in ('x', 'y'):
            auto = checked(f'Recalculate {letter.upper()} limits from data', False)
            form.addRow(auto)
            self.axis_auto[letter] = auto
            listen(auto, self.sync_axis)
            row = QWidget()
            layout = QHBoxLayout(row)
            layout.setContentsMargins(0, 0, 0, 0)
            lo = QLineEdit()
            hi = QLineEdit()
            layout.addWidget(lo)
            layout.addWidget(hi)
            form.addRow(f'{letter.upper()} minimum / maximum', row)
            self.axis_limits[letter] = (lo, hi)
            for w in (lo, hi):
                listen(w, self.sync_axis)
            scale = combo(
                [
                    ('Linear', 'linear'),
                    ('Logarithmic', 'log'),
                    ('Symmetric log', 'symlog'),
                ]
            )
            self.axis_scales[letter] = scale
            form.addRow(f'Scale for {letter.upper()}', scale)
            listen(scale, self.sync_axis)
        self.axis_colors = {}
        for key, label in [
            ('xcolor', 'X-axis and tick color'),
            ('ycolor', 'Y-axis and tick color'),
            ('title_color', 'Title color'),
        ]:
            w = ColorField()
            self.axis_colors[key] = w
            form.addRow(label, w)
            listen(w, self.sync_axis)
        self.axis_custom = checked('Override fonts for this panel', False)
        form.addRow(self.axis_custom)
        listen(self.axis_custom, self.sync_axis)
        self.axis_fonts = {}
        for key, label in FONT_LABELS.items():
            if key == 'suptitle':
                continue
            w = number(10, 1, 100, 1)
            form.addRow(label + ' (pt)', w)
            self.axis_fonts[key] = w
            listen(w, self.sync_axis)
        self.axis_legend_visible = checked("Show this panel's legend", True)
        form.addRow(self.axis_legend_visible)
        listen(self.axis_legend_visible, self.sync_axis)
        self.axis_legend_custom = checked('Override legend position and column count', False)
        form.addRow(self.axis_legend_custom)
        listen(self.axis_legend_custom, self.sync_axis)
        self.axis_legend_location = combo(
            [
                (self.legend_location.itemText(i), self.legend_location.itemData(i))
                for i in range(self.legend_location.count())
            ]
        )
        self.axis_legend_columns = integer(1, 1, 12)
        form.addRow('Legend position', self.axis_legend_location)
        form.addRow('Legend columns', self.axis_legend_columns)
        listen(self.axis_legend_location, self.sync_axis)
        listen(self.axis_legend_columns, self.sync_axis)
        self.axis_combo.currentIndexChanged.connect(self.load_axis)

    def build_series_tab(self):
        form = self.page('Curves')
        self.series_list = QListWidget()
        self.series_list.setMaximumHeight(180)
        form.addRow(self.series_list)
        names = {
            'line': 'line',
            'scatter': 'samples',
            'error': 'erros',
            'bar': 'bars',
            'region': 'region',
            'guide': 'reference',
            'map': 'mapa',
            'segments': 'segmentos',
        }
        for entry in self.entries:
            s = self.settings['series'][entry['key']]
            item = QListWidgetItem(f'{s["name"]}  [{names[entry["kind"]]}]')
            item.setData(Qt.UserRole, entry['key'])
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            visible = s['visible'] and (
                self.settings['show_guides']
                if entry['kind'] == 'guide'
                else self.settings['show_regions']
                if entry['kind'] == 'region'
                else True
            )
            item.setCheckState(Qt.Checked if visible else Qt.Unchecked)
            self.series_list.addItem(item)
        self.curve_name = QLineEdit()
        self.curve_legend = checked('Include this series in the legend', True)
        self.curve_custom = checked('Override line and marker sizes for this series', False)
        form.addRow('Legend label', self.curve_name)
        form.addRow(self.curve_legend)
        form.addRow(self.curve_custom)
        self.curve_colors = {}
        for key, label in [
            ('color', 'Line / bar color'),
            ('facecolor', 'Marker fill color'),
            ('edgecolor', 'Marker edge color'),
        ]:
            w = ColorField()
            self.curve_colors[key] = w
            form.addRow(label, w)
            listen(w, self.sync_series)
        self.curve_style = combo(
            [
                ('Solid', '-'),
                ('Dashed', '--'),
                ('Dotted', ':'),
                ('Dash-dot', '-.'),
                ('No line', 'None'),
            ]
        )
        form.addRow('Line style', self.curve_style)
        self.curve_marker = combo(
            [
                ('No markers', 'None'),
                ('Circle', 'o'),
                ('Square', 's'),
                ('Triangle', '^'),
                ('Inverted triangle', 'v'),
                ('Diamond', 'D'),
                ('Cross', '+'),
                ('X', 'x'),
                ('Star', '*'),
                ('Small dot', '.'),
            ]
        )
        form.addRow('Marker shape', self.curve_marker)
        self.curve_hollow = checked('Hollow markers', False)
        form.addRow(self.curve_hollow)
        self.curve_sizes = {}
        for key, label, maximum in [
            ('linewidth', 'Line width (pt)', 100),
            ('markersize', 'Marker size (pt)', 100),
            ('edgewidth', 'Marker edge width (pt)', 100),
            ('errorwidth', 'Error-bar width (pt)', 100),
            ('alpha', 'Opacity', 1),
        ]:
            w = number(1, 0, maximum, 2)
            self.curve_sizes[key] = w
            form.addRow(label, w)
            listen(w, self.sync_series)
        self.curve_every = integer(1, 1, 100000)
        form.addRow('One marker every N samples', self.curve_every)
        self.curve_cmap = combo(
            [
                (name, name)
                for name in (
                    'viridis',
                    'plasma',
                    'inferno',
                    'magma',
                    'cividis',
                    'coolwarm',
                    'RdBu_r',
                    'Greys',
                )
            ]
        )
        form.addRow('Colormap', self.curve_cmap)
        self.palette = combo([(name, name) for name in PALETTES])
        form.addRow('Series palette', self.palette)
        palette_button = QPushButton('Apply palette')
        palette_button.clicked.connect(self.apply_palette)
        form.addRow(palette_button)
        bulk = QPushButton('Apply this style to other series')
        bulk.clicked.connect(self.apply_series_style)
        form.addRow(bulk)
        for w in (
            self.curve_name,
            self.curve_legend,
            self.curve_custom,
            self.curve_style,
            self.curve_marker,
            self.curve_hollow,
            self.curve_every,
            self.curve_cmap,
        ):
            listen(w, self.sync_series)
        self.series_list.currentRowChanged.connect(self.load_series)
        self.series_list.itemChanged.connect(self.series_visibility)
        if self.series_list.count():
            self.series_list.setCurrentRow(0)

    def build_annotations_tab(self):
        form = self.page('Annotations')
        self.annotation_combo = combo(
            [(f'Panel {ai + 1} • {text.get_text()[:50]}', key) for key, ai, text in self.text_entries]
        )
        form.addRow('Annotation to edit', self.annotation_combo)
        self.annotation_visible = checked('Show this text', True)
        form.addRow(self.annotation_visible)
        self.annotation_text = QPlainTextEdit()
        self.annotation_text.setMaximumHeight(150)
        form.addRow('Text', self.annotation_text)
        self.annotation_custom = checked('Override font size', False)
        form.addRow(self.annotation_custom)
        self.annotation_size = number(8, 1, 100, 1)
        form.addRow('Size (pt)', self.annotation_size)
        self.annotation_color = ColorField()
        form.addRow('Color', self.annotation_color)
        for w in (
            self.annotation_visible,
            self.annotation_text,
            self.annotation_custom,
            self.annotation_size,
            self.annotation_color,
        ):
            listen(w, self.sync_annotation)
        self.annotation_combo.currentIndexChanged.connect(self.load_annotation)
        if not self.text_entries:
            note = QLabel(
                'This plot has no annotations. Use Axes to edit titles, labels and panel identifiers.'
            )
            note.setWordWrap(True)
            form.addRow(note)

    def dimensions_changed(self, changed):
        if self.loading:
            return
        if self.ratio.isChecked():
            self.loading = True
            if changed == 'width':
                self.height.setValue(self.width.value() / self.lock_ratio)
            else:
                self.width.setValue(self.height.value() * self.lock_ratio)
            self.loading = False
        self.sync_globals()

    def apply_preset(self, *_):
        size = self.preset.currentData()
        if not size:
            return
        self.loading = True
        self.width.setValue(size[0])
        self.height.setValue(size[1])
        self.lock_ratio = size[0] / size[1]
        self.loading = False
        self.sync_globals()

    def sync_globals(self, *_):
        if self.loading:
            return
        cfg = self.settings
        old_color = cfg['text_color']
        cfg.update(
            width_cm=self.width.value(),
            height_cm=self.height.value(),
            dpi=self.dpi.value(),
            format=self.file_format.currentData(),
            file_stem=self.file_stem.text().strip(),
            suptitle=self.suptitle.text(),
            auto_margins=self.auto_margins.isChecked(),
            font_family=self.family.currentFont().family(),
            legend=self.legend_on.isChecked(),
            legend_frame=self.legend_frame.isChecked(),
            legend_columns=self.legend_columns.value(),
            legend_location=self.legend_location.currentData(),
        )
        cfg['fonts'] = {key: w.value() for key, w in self.font_widgets.items()}
        for key, w in self.global_widgets.items():
            cfg[key] = w.isChecked() if isinstance(w, QCheckBox) else w.text()
        for key, w in self.size_widgets.items():
            cfg[key] = w.value()
        for key, w in self.margin_widgets.items():
            cfg[key] = w.value()
            w.setEnabled(not cfg['auto_margins'])
        self.loading = True
        if old_color != cfg['text_color']:
            for axis in cfg['axes'].values():
                for key in ('xcolor', 'ycolor', 'title_color'):
                    if axis[key] == old_color:
                        axis[key] = cfg['text_color']
            for annotation in cfg['annotations'].values():
                if annotation['color'] == old_color:
                    annotation['color'] = cfg['text_color']
            if self.axis_key is not None:
                for key, w in self.axis_colors.items():
                    w.setText(cfg['axes'][self.axis_key][key])
            if self.text_key is not None:
                self.annotation_color.setText(cfg['annotations'][self.text_key]['color'])
        if self.axis_key is not None and (not self.axis_custom.isChecked()):
            for key, w in self.axis_fonts.items():
                w.setValue(cfg['fonts'][key])
        if self.series_key is not None and (not self.curve_custom.isChecked()):
            for key, global_key in {
                'linewidth': 'line_width',
                'markersize': 'marker_size',
                'edgewidth': 'marker_edge_width',
                'errorwidth': 'error_width',
            }.items():
                self.curve_sizes[key].setValue(cfg[global_key])
        if self.text_key is not None and (not self.annotation_custom.isChecked()):
            self.annotation_size.setValue(cfg['fonts']['annotation'])
        self.loading = False
        self.queue_preview()

    def load_axis(self, *_):
        self.axis_key = self.axis_combo.currentData()
        if self.axis_key is None:
            return
        self.loading = True
        a = self.settings['axes'][self.axis_key]
        for key, w in self.axis_fields.items():
            w.setText(a[key])
        for letter, (lo, hi) in self.axis_limits.items():
            lo.setText(f'{a[letter + "lim"][0]:.10g}')
            hi.setText(f'{a[letter + "lim"][1]:.10g}')
            self.axis_auto[letter].setChecked(a['auto_' + letter])
            self.axis_scales[letter].setCurrentIndex(self.axis_scales[letter].findData(a[letter + 'scale']))
        for key, w in self.axis_colors.items():
            w.setText(a[key])
        self.axis_custom.setChecked(a['custom_fonts'])
        for key, w in self.axis_fonts.items():
            w.setValue((a['fonts'] if a['custom_fonts'] else self.settings['fonts'])[key])
            w.setEnabled(a['custom_fonts'])
        self.axis_legend_visible.setChecked(a['legend_visible'])
        self.axis_legend_custom.setChecked(a['custom_legend'])
        self.axis_legend_columns.setValue(a['legend_columns'])
        self.axis_legend_location.setCurrentIndex(self.axis_legend_location.findData(a['legend_location']))
        self.axis_legend_columns.setEnabled(a['custom_legend'])
        self.axis_legend_location.setEnabled(a['custom_legend'])
        self.loading = False

    def sync_axis(self, *_):
        if self.loading or self.axis_key is None:
            return
        a = self.settings['axes'][self.axis_key]
        try:
            limits = {
                letter: [float(w.text().replace(',', '.')) for w in fields]
                for letter, fields in self.axis_limits.items()
            }
        except ValueError:
            self.error.setText('Enter valid numeric bounds, such as 1000 or 1e3.')
            return
        for key, w in self.axis_fields.items():
            a[key] = w.text()
        for letter, values in limits.items():
            changed = list(a[letter + 'lim']) != values
            scale = self.axis_scales[letter].currentData()
            scale_changed = a[letter + 'scale'] != scale
            if changed:
                a['manual_limits'] = True
            a[letter + 'lim'] = values
            a['auto_' + letter] = self.axis_auto[letter].isChecked()
            a[letter + 'scale'] = self.axis_scales[letter].currentData()
            if changed or scale_changed:
                axis = self.source.axes[int(self.axis_key)]
                shared = getattr(axis, 'get_shared_' + letter + '_axes')()
                for index, other in enumerate(self.source.axes):
                    if other is axis or not shared.joined(axis, other):
                        continue
                    target = self.settings['axes'][str(index)]
                    target[letter + 'lim'] = list(values)
                    target['auto_' + letter] = a['auto_' + letter]
                    target[letter + 'scale'] = scale
                    target['manual_limits'] = True
        for key, w in self.axis_colors.items():
            a[key] = w.text()
        a['custom_fonts'] = self.axis_custom.isChecked()
        a['fonts'] = {
            **self.settings['fonts'],
            **{key: w.value() for key, w in self.axis_fonts.items()},
        }
        a.update(
            legend_visible=self.axis_legend_visible.isChecked(),
            custom_legend=self.axis_legend_custom.isChecked(),
            legend_columns=self.axis_legend_columns.value(),
            legend_location=self.axis_legend_location.currentData(),
        )
        self.axis_legend_columns.setEnabled(a['custom_legend'])
        self.axis_legend_location.setEnabled(a['custom_legend'])
        for w in self.axis_fonts.values():
            w.setEnabled(a['custom_fonts'])
        self.queue_preview()

    def load_series(self, *_):
        item = self.series_list.currentItem()
        self.series_key = item.data(Qt.UserRole) if item else None
        if self.series_key is None:
            return
        self.loading = True
        s = self.settings['series'][self.series_key]
        self.curve_name.setText(s['name'])
        self.curve_legend.setChecked(s['legend'])
        self.curve_custom.setChecked(s['custom_style'])
        for key, w in self.curve_colors.items():
            w.setText(s[key])
        for w, key in (
            (self.curve_style, 'linestyle'),
            (self.curve_marker, 'marker'),
            (self.curve_cmap, 'cmap'),
        ):
            index = w.findData(s[key])
            w.setCurrentIndex(index if index >= 0 else 0)
        self.curve_hollow.setChecked(s['facecolor'] == 'none')
        self.curve_every.setValue(s['every'])
        kind = next((e['kind'] for e in self.entries if e['key'] == self.series_key))
        self.curve_every.setEnabled(kind in ('line', 'scatter'))
        global_keys = {
            'linewidth': 'line_width',
            'markersize': 'marker_size',
            'edgewidth': 'marker_edge_width',
            'errorwidth': 'error_width',
        }
        for key, w in self.curve_sizes.items():
            w.setValue(
                self.settings[global_keys[key]] if key in global_keys and (not s['custom_style']) else s[key]
            )
            w.setEnabled(key == 'alpha' or s['custom_style'])
        self.loading = False

    def sync_series(self, *_):
        if self.loading or self.series_key is None:
            return
        s = self.settings['series'][self.series_key]
        s.update(
            name=self.curve_name.text(),
            legend=self.curve_legend.isChecked(),
            custom_style=self.curve_custom.isChecked(),
            linestyle=self.curve_style.currentData(),
            marker=self.curve_marker.currentData(),
            every=self.curve_every.value(),
            cmap=self.curve_cmap.currentData(),
        )
        colors = {key: w.text() for key, w in self.curve_colors.items()}
        if self.curve_hollow.isChecked():
            colors['facecolor'] = 'none'
        if any((s[key] != value for key, value in colors.items())):
            s['override_colors'] = True
        s.update(colors)
        for key, w in self.curve_sizes.items():
            s[key] = w.value()
            w.setEnabled(key == 'alpha' or s['custom_style'])
        item = self.series_list.currentItem()
        if item:
            self.series_list.blockSignals(True)
            item.setText(s['name'])
            self.series_list.blockSignals(False)
        self.queue_preview()

    def series_visibility(self, item):
        if self.loading:
            return
        s = self.settings['series'][item.data(Qt.UserRole)]
        s['visible'] = item.checkState() == Qt.Checked
        s['override_visibility'] = True
        self.queue_preview()

    def apply_palette(self):
        old_loading = self.loading
        self.loading = True
        try:
            colors = PALETTES[self.palette.currentData()]
            i = 0
            for entry in self.entries:
                if entry['kind'] in ('guide', 'region', 'map'):
                    continue
                s = self.settings['series'][entry['key']]
                color = colors[i % len(colors)]
                s.update(
                    color=color,
                    facecolor='none' if s.get('facecolor') == 'none' else color,
                    edgecolor=color,
                    override_colors=True,
                )
                i += 1
            self.load_series()
        finally:
            self.loading = old_loading
        self.queue_preview()

    def apply_series_style(self):
        if self.series_key is None:
            return
        source = self.settings['series'][self.series_key]
        for entry in self.entries:
            if entry['kind'] in ('guide', 'region', 'map'):
                continue
            target = self.settings['series'][entry['key']]
            for key in (
                'linewidth',
                'markersize',
                'edgewidth',
                'errorwidth',
                'custom_style',
                'linestyle',
                'marker',
                'alpha',
                'every',
            ):
                target[key] = source[key]
        self.queue_preview()

    def load_annotation(self, *_):
        self.text_key = self.annotation_combo.currentData()
        if self.text_key is None:
            return
        self.loading = True
        s = self.settings['annotations'][self.text_key]
        self.annotation_visible.setChecked(s['visible'])
        self.annotation_text.setPlainText(s['text'])
        self.annotation_custom.setChecked(s['custom_font'])
        self.annotation_size.setValue(s['size'] if s['custom_font'] else self.settings['fonts']['annotation'])
        self.annotation_color.setText(s['color'])
        self.loading = False

    def sync_annotation(self, *_):
        if self.loading or self.text_key is None:
            return
        self.settings['annotations'][self.text_key].update(
            text=self.annotation_text.toPlainText(),
            visible=self.annotation_visible.isChecked(),
            custom_font=self.annotation_custom.isChecked(),
            size=self.annotation_size.value(),
            color=self.annotation_color.text(),
        )
        self.queue_preview()

    def update_preview(self, *_):
        self.timer.stop()
        try:
            pixels = validate_settings(self.settings)
            self.preview_bytes = preview_png(
                self.source,
                self.settings,
                max(400, self.preview.width()),
                max(400, self.preview.height()),
            )
            pixmap = QPixmap()
            pixmap.loadFromData(self.preview_bytes)
            self._pixmap = pixmap
            self.resize_preview()
            self.summary.setText(
                f"{self.settings['width_cm']:g} × {self.settings['height_cm']:g} cm · {self.settings['dpi']} DPI · {pixels[0]} × {pixels[1]} px\nReduced preview; fonts and line widths retain the final file's proportions."
            )
            self.error.clear()
            self.preview_error = ''
            self.export_button.setEnabled(True)
        except Exception as exc:
            self.preview_error = str(exc)
            self.error.setText(str(exc))
            self.export_button.setEnabled(False)

    def resize_preview(self):
        if hasattr(self, '_pixmap'):
            self.preview.setPixmap(
                self._pixmap.scaled(self.preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'preview'):
            self.resize_preview()

    def apply_settings(self):
        self.update_preview()
        if self.preview_error:
            return False
        if self.on_apply:
            self.on_apply(copy.deepcopy(self.settings), self.use_default.isChecked())
        self.error.setText('Settings stored in the project. Save the .hlab file to reuse them later.')
        return True

    def export_image(self):
        self.update_preview()
        if self.preview_error:
            return
        filters = 'PNG (*.png);;TIFF (*.tif *.tiff);;PDF (*.pdf);;SVG (*.svg)'
        selected = next((s for s in filters.split(';;') if s.startswith(self.settings['format'])))
        stem = self.settings['file_stem'] or self.default_stem
        path, chosen = QFileDialog.getSaveFileName(
            self,
            'Export figure',
            stem + FORMATS[self.settings['format']],
            filters,
            selected,
        )
        if not path:
            return
        if not Path(path).suffix:
            path += FORMATS[
                next(
                    (key for key in FORMATS if chosen.startswith(key)),
                    self.settings['format'],
                )
            ]
        try:
            save_figure(self.source, path, self.settings)
            extension = Path(path).suffix.lower()
            fmt = {
                '.png': 'PNG',
                '.tif': 'TIFF',
                '.tiff': 'TIFF',
                '.pdf': 'PDF',
                '.svg': 'SVG',
            }[extension]
            self.settings['format'] = fmt
            self.file_format.setCurrentIndex(self.file_format.findData(fmt))
            if self.on_apply:
                self.on_apply(copy.deepcopy(self.settings), self.use_default.isChecked())
            self.error.setText(f'Figure exported: {path}')
        except Exception as exc:
            self.error.setText(str(exc))

    def closeEvent(self, event):
        self.timer.stop()
        super().closeEvent(event)
