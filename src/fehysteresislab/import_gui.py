"""Import dialogs: units, geometry and decimal separator; explicit column selection with a preview."""

import copy
from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QFormLayout,
    QLineEdit,
    QComboBox,
    QLabel,
    QDialogButtonBox,
    QMessageBox,
    QWidget,
)
from .models import ImportConfig
from PySide6.QtWidgets import (
    QTableWidget,
    QTableWidgetItem,
    QCheckBox,
    QHeaderView,
)


class ColumnMappingDialog(QDialog):
    def __init__(self, source, layout, parent=None, reuse=False):
        super().__init__(parent)
        self.setWindowTitle('Choose data columns')
        self.resize(820, 520)
        box = QVBoxLayout(self)
        label = QLabel(
            f'{source.name} — {layout.count} columns. Choose three different columns; the others will be ignored.'
        )
        label.setWordWrap(True)
        box.addWidget(label)
        form = QFormLayout()
        box.addLayout(form)
        self.selectors = {}
        mapping = source.config.column_mapping or {}
        for key, text in [
            ('time', 'Time'),
            ('field', 'Electric field'),
            ('polarization', 'Charge density D (≈ P)'),
        ]:
            combo = QComboBox()
            combo.addItem('Choose a column…', None)
            for index, name in enumerate(layout.labels):
                combo.addItem(f'{index + 1}: {name}', index)
            combo.setCurrentIndex(max(0, combo.findData(mapping.get(key))))
            form.addRow(text, combo)
            self.selectors[key] = combo
        preview = QTableWidget(min(8, len(layout.rows)), layout.count)
        preview.setHorizontalHeaderLabels([f'{i + 1}: {name}' for i, name in enumerate(layout.labels)])
        preview.setEditTriggers(QTableWidget.NoEditTriggers)
        preview.setSelectionMode(QTableWidget.NoSelection)
        for row, (_, cells) in enumerate(layout.rows[:8]):
            for col, value in enumerate(cells):
                preview.setItem(row, col, QTableWidgetItem(value))
        preview.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        box.addWidget(preview, 1)
        self.status = QLabel()
        self.status.setWordWrap(True)
        box.addWidget(self.status)
        self.reuse = QCheckBox('Use this selection for remaining files with the same header and column count')
        self.reuse.setChecked(True)
        self.reuse.setVisible(reuse)
        box.addWidget(self.reuse)
        note = QLabel(
            'Scale factors and sample geometry are set in Import settings. Header units do not apply automatic conversions.'
        )
        note.setWordWrap(True)
        box.addWidget(note)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Ok).setText('Use selected columns')
        if reuse:
            self.buttons.button(QDialogButtonBox.Cancel).setText('Skip this file')
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        box.addWidget(self.buttons)
        for combo in self.selectors.values():
            combo.currentIndexChanged.connect(self.refresh)
        self.refresh()

    def mapping(self):
        return {key: combo.currentData() for key, combo in self.selectors.items()}

    def refresh(self, *_):
        values = list(self.mapping().values())
        valid = None not in values and len(set(values)) == 3
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(valid)
        self.status.setText(
            'Ready to import the three selected columns.'
            if valid
            else 'Select a different column for each quantity.'
        )


def configure_import_columns(sources, parent):
    """Ask once per approved layout; cancellation skips only that file."""
    from .io import inspect_columns

    accepted, notes, mappings = [], [], {}
    for source in sources:
        if source.config.column_mapping is not None:
            accepted.append(source)
            continue
        try:
            layout = inspect_columns(source)
        except ValueError:
            # Other invalid inputs remain visible and report their actual error on opening.
            accepted.append(source)
            continue
        if layout.count > 3:
            if layout.signature in mappings:
                source.config.column_mapping = copy.deepcopy(mappings[layout.signature])
            else:
                dialog = ColumnMappingDialog(source, layout, parent, reuse=True)
                if dialog.exec() != QDialog.Accepted:
                    notes.append(f'Skipped {source.name}: column selection canceled.')
                    continue
                source.config.column_mapping = dialog.mapping()
                if dialog.reuse.isChecked():
                    mappings[layout.signature] = dialog.mapping()
        accepted.append(source)
    return accepted, notes


class GeometryDialog(QDialog):
    AREA_UNITS = {'m²': 1000000.0, 'cm²': 100.0, 'mm²': 1.0, 'µm²': 1e-06}
    LENGTH_UNITS = {'m': 1000000000.0, 'mm': 1000000.0, 'µm': 1000.0, 'nm': 1.0}

    def __init__(self, config, parent=None, scope=False, sources=None):
        """Import settings. `sources` (files about to be imported) prefill geometry from their markers."""
        super().__init__(parent)
        self.setWindowTitle('Import settings — units and sample geometry')
        self.resize(760, 560)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        layout.addLayout(form)
        self.fields = {}
        self.column_mapping = copy.deepcopy(config.column_mapping)
        self.fields['sample'] = QLineEdit(config.sample)
        self.fields['sample'].setPlaceholderText('Optional sample name shared by the imported files')
        form.addRow('Sample name', self.fields['sample'])
        for key, label, units, default in [
            ('area_mm2', 'Electrode area', self.AREA_UNITS, 'mm²'),
            ('thickness_nm', 'Sample thickness', self.LENGTH_UNITS, 'nm'),
        ]:
            row = QWidget()
            box = QHBoxLayout(row)
            box.setContentsMargins(0, 0, 0, 0)
            value = QLineEdit('' if getattr(config, key) is None else f'{getattr(config, key):g}')
            value.setPlaceholderText('Required positive value')
            unit = QComboBox()
            unit.addItems(list(units))
            unit.setCurrentText(default)
            self.fields[key] = value
            setattr(self, key + '_unit', unit)
            box.addWidget(value)
            box.addWidget(unit)
            form.addRow(label, row)
        self.use_markers = QCheckBox("Use each file's 'area' and 'thickness' markers when present")
        self.use_markers.setChecked(bool(getattr(config, 'geometry_from_markers', False)))
        self.use_markers.setToolTip(
            'Files with "# area = 22.44 mm2" and "# thickness = 750 nm" comment lines use their own geometry; '
            'the values above apply to files without these markers.'
        )
        form.addRow('', self.use_markers)
        self.geometry_note = QLabel('')
        self.geometry_note.setWordWrap(True)
        self.geometry_note.setObjectName('tip')
        form.addRow('', self.geometry_note)
        for key, label in [
            ('time_gain', 'Time × factor → seconds'),
            ('voltage_gain', 'Electric field × factor → V/m'),
            ('charge_gain', 'Charge density D (≈ P) × factor → C/m²'),
        ]:
            self.fields[key] = QLineEdit(f'{getattr(config, key):g}')
            form.addRow(label, self.fields[key])
        self.decimal = QComboBox()
        self.decimal.addItem('Point (1.25)', '.')
        self.decimal.addItem('Comma (1,25) — columns separated by tab, semicolon or spaces', ',')
        self.decimal.setCurrentIndex(max(0, self.decimal.findData(getattr(config, 'decimal', '.'))))
        form.addRow('Decimal separator in the files', self.decimal)
        self.scope = QComboBox()
        self.scope.addItems(['Current file', 'Selected files', 'All files'])
        if scope:
            form.addRow('Apply to', self.scope)
        note = QLabel(
            'Three-column files use time, electric field and charge density D (≈ P), in that order. '
            'For files with extra columns, choose the three data columns in the next dialog. '
            'Multiply each selected column by its factor to obtain SI units. Examples: ms → s: 1e−3; '
            'kV/cm → V/m: 1e5; µC/cm² → C/m²: 0.01. Geometry is used for derived voltage, charge and '
            'capacitance; it does not rescale the supplied field or charge density.'
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept_checked)
        box.rejected.connect(self.reject)
        layout.addWidget(box)
        if sources:
            self.prefill_from_markers(sources)

    def prefill_from_markers(self, sources):
        from .io import files_geometry

        found = files_geometry(sources)
        if not found:
            return
        values = list(found.values())
        missing = len(sources) - len(found)
        same = all(v == values[0] for v in values)
        first = values[0]
        for key, units in (
            ('area_mm2', self.AREA_UNITS),
            ('thickness_nm', self.LENGTH_UNITS),
        ):
            if key in first and not self.fields[key].text().strip():
                unit = (
                    'mm²'
                    if key == 'area_mm2'
                    else ('mm' if first[key] >= 1e5 else 'µm' if first[key] >= 1e3 else 'nm')
                )
                getattr(self, key + '_unit').setCurrentText(unit)
                self.fields[key].setText(f'{first[key] / units[unit]:g}')
        if same and not missing:
            text = f'All {len(found)} file(s) declare the same geometry in their markers; it was filled in above.'
        else:
            self.use_markers.setChecked(True)
            text = (
                f'{len(found)} of {len(sources)} file(s) declare their geometry in markers'
                + (', with different values' if not same else '')
                + '. Each of these files will use its own markers; the values above apply to the others.'
            )
        self.geometry_note.setText(text)

    def config(self):
        values = {key: w.text().strip() for key, w in self.fields.items()}
        cfg = ImportConfig(
            sample=values['sample'],
            area_mm2=float(values['area_mm2'].replace(',', '.'))
            * self.AREA_UNITS[self.area_mm2_unit.currentText()],
            thickness_nm=float(values['thickness_nm'].replace(',', '.'))
            * self.LENGTH_UNITS[self.thickness_nm_unit.currentText()],
            time_gain=float(values['time_gain'].replace(',', '.')),
            voltage_gain=float(values['voltage_gain'].replace(',', '.')),
            charge_gain=float(values['charge_gain'].replace(',', '.')),
            voltage_mode='coluna_E',
            polarization_source='coluna_P',
            decimal=self.decimal.currentData(),
            geometry_from_markers=self.use_markers.isChecked(),
        )
        cfg.column_mapping = copy.deepcopy(self.column_mapping)
        cfg.validate()
        return cfg

    def accept_checked(self):
        try:
            self.config()
            self.accept()
        except (ValueError, TypeError) as exc:
            QMessageBox.warning(self, 'Check import settings', str(exc))
