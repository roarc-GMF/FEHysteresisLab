"""Sequential fitting with explicit marker and folder filters."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QFormLayout,
    QComboBox,
    QCheckBox,
    QLineEdit,
    QLabel,
    QDialogButtonBox,
    QProgressDialog,
    QApplication,
    QMessageBox,
)
from .markers import marker_catalog
from .batch import batch_targets, copied_review
from .workflow import read_signal, analyze_review


class BatchMixin:
    def batch_dialog(self):
        if not self.source() or not self.review() or (not self.review().period_confirmed):
            self.message(
                'Select a reference file and confirm its period before fitting a group.',
                True,
            )
            return
        dialog = QDialog(self)
        dialog.setWindowTitle('Fit files using the current settings')
        dialog.resize(650, 420)
        layout = QVBoxLayout(dialog)
        form = QFormLayout()
        layout.addLayout(form)
        marker = QComboBox()
        marker.addItem('No marker filter', None)
        for key in sorted({k for k, u in marker_catalog(self.project.sources)}):
            marker.addItem(key, key)
        value = QLineEdit()
        value.setPlaceholderText('Leave blank to match any value')
        unit = QLineEdit()
        unit.setPlaceholderText('Blank matches unitless values; * matches any unit')
        folder = QCheckBox('Same folder as the reference file')
        folder.setChecked(True)
        combine = QComboBox()
        combine.addItem('Match marker AND folder', 'and')
        combine.addItem('Match marker OR folder', 'or')
        form.addRow('Marker', marker)
        form.addRow('Marker value', value)
        form.addRow('Marker unit', unit)
        form.addRow(folder)
        form.addRow('Combine filters', combine)
        note = QLabel(
            'Copies period selection, centering, filtering, P–E fit regions and point limits, background models and regions, and all peak models, bounds and constraints. The period is mapped by phase and cycle position; field regions retain their physical bounds. Each file is fitted independently. Results remain unapproved for review. Existing target reviews and results are replaced.'
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        count = QLabel()
        layout.addWidget(count)

        def targets():
            val = float(value.text().strip()) if value.text().strip() else None
            return batch_targets(
                self.project.sources,
                self.source(),
                marker.currentData(),
                val,
                None if unit.text().strip() == '*' else unit.text().strip(),
                folder.isChecked(),
                combine.currentData(),
            )

        def refresh(*_):
            try:
                count.setText(f'{len(targets())} target file(s), excluding the reference.')
            except ValueError:
                count.setText('Enter a valid numeric marker value.')

        for w in [marker, combine]:
            w.currentIndexChanged.connect(refresh)
        for w in [value, unit]:
            w.textChanged.connect(refresh)
        folder.toggled.connect(refresh)
        refresh()
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText('Fit matching files')

        def accept():
            try:
                targets()
                dialog.accept()
            except ValueError as exc:
                QMessageBox.warning(dialog, 'Check marker value', str(exc))

        buttons.accepted.connect(accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() != QDialog.Accepted:
            return
        self.run_batch(targets())

    def run_batch(self, targets):
        reference_signal = self.current_signal
        reference_review = self.review()
        progress = QProgressDialog('Fitting files sequentially…', 'Cancel', 0, len(targets), self)
        progress.setWindowModality(Qt.WindowModal)
        progress.setMinimumDuration(0)
        completed = []
        errors = []
        self.batch_running = True
        try:
            for i, source in enumerate(targets):
                progress.setValue(i)
                progress.setLabelText(f'{i + 1}/{len(targets)} — {source.name}')
                QApplication.processEvents()
                if progress.wasCanceled():
                    break
                try:
                    signal = read_signal(source)
                    review = copied_review(reference_review, reference_signal, signal)
                    result = analyze_review(signal, review)
                    self.signals[source.uid] = signal
                    self.reviews[source.uid] = review
                    self.results[source.uid] = result
                    self.selected.add(source.uid)
                    completed.append(source.uid)
                except Exception as exc:
                    self.results.pop(source.uid, None)
                    if source.uid in self.reviews:
                        self.reviews[source.uid].invalidate()
                    errors.append({'file': source.name, 'error': str(exc)})
            self.project.errors.extend(errors)
            self.dirty = True
            self.populate_tree()
            self.refresh_marker_choices()
            self.refresh_metrics()
        finally:
            self.batch_running = False
            progress.close()
        self.batch_report = errors
        text = f'{len(completed)} file(s) fitted; {len(errors)} failed; {len(targets) - len(completed) - len(errors)} not processed. Results require review.'
        if errors:
            text += '\n' + '\n'.join((f'{e["file"]}: {e["error"]}' for e in errors[:10]))
        self.message(text, bool(errors))
        return (completed, errors)
