"""Main window: file list, step navigation, project files and per-file review state."""

from __future__ import annotations
import copy, sys
from pathlib import Path
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QMenu,
    QToolButton,
    QApplication,
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QTabWidget,
    QComboBox,
    QCheckBox,
    QFileDialog,
    QMessageBox,
    QPlainTextEdit,
    QDialog,
)
from .models import Project, ImportConfig
from .io import discover, ColumnSelectionRequired, inspect_columns
from .import_gui import ColumnMappingDialog, configure_import_columns
from .workflow import (
    read_signal,
    default_review,
    save_session,
    load_session,
)
from .background_gui import BackgroundMixin
from .contributions_gui import ContributionsMixin
from .publication_gui import PublicationMixin
from .multipeak_gui import MultiPeakMixin
from .batch_gui import BatchMixin
from .formatting import format_frequency
from .theme import install_theme
from .navigation import StepBar
from .status import (
    SYMBOLS,
    attention_warnings,
    file_stage,
    stage_tooltip,
    status_color,
    step_status,
)
from . import settings as app_settings
from .logs import (
    diagnostic_report,
    install_excepthook,
    log_error,
    log_folder,
    setup_logging,
)
from . import __version__, APP_NAME

from .widgets import ColumnTable, button, spin, integer, current_scale_control, Plot  # noqa: F401
from .import_gui import GeometryDialog  # noqa: F401  (re-exported for tests and callers)
from .period_gui import PeriodMixin
from .fits_gui import FitsMixin
from .peak_gui import PeakMixin
from .comparison_gui import ComparisonMixin
from .export_gui import ExportMixin


ICON_PATH = Path(__file__).resolve().parent / 'FEHysteresisLab.ico'


def app_icon():
    from PySide6.QtGui import QIcon

    return QIcon(str(ICON_PATH)) if ICON_PATH.is_file() else QIcon()


def examples_dir():
    """Packaged examples: next to the source tree, or inside a PyInstaller bundle."""
    candidates = [Path(__file__).resolve().parents[2] / 'examples']
    if getattr(sys, '_MEIPASS', None):
        candidates.insert(0, Path(sys._MEIPASS) / 'examples')
    return next((c for c in candidates if c.is_dir()), candidates[-1])


class WorkflowWindow(
    PeriodMixin,
    FitsMixin,
    PeakMixin,
    ComparisonMixin,
    ExportMixin,
    BatchMixin,
    MultiPeakMixin,
    PublicationMixin,
    BackgroundMixin,
    ContributionsMixin,
    QMainWindow,
):
    def __init__(self, project=None, reviews=None, selected=None):
        super().__init__()
        install_theme(app_settings.value('theme', 'dark'))
        self.project = project or Project()
        self.reviews = reviews or {}
        self.results = {}
        self.signals = {}
        self.selected = set(selected or [])
        self.current_uid = None
        self.current_signal = None
        self.loading = False
        self.dirty = False
        self.project_path = None
        self.pe_widgets = []
        self.je_widgets = []
        self.legacy = None
        self.invalid = set()
        self.stage_notes = {}
        self.items = {}
        self.undo_stack = []
        self.redo_stack = []
        self._undo_time = 0.0
        self.pv_preview = None
        self.figure_exports = copy.deepcopy(
            getattr(self.project, 'workflow_view_state', {}).get('figure_exports', {})
        )
        self.setWindowTitle(f'{APP_NAME} {__version__}')
        self.setWindowIcon(app_icon())
        self.setAcceptDrops(True)
        self.resize(1600, 940)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.preview_period)
        self._build()
        self.bind_publication_toolbars()
        self.populate_tree()
        self.refresh_marker_choices()
        self.restore_layout()
        self.statusBar().showMessage(
            'Import a data folder (or drop files here) or open an example. '
            'Each record has its own period and fitting regions.'
        )

    # ------------------------------------------------------------------ layout
    def _build(self):
        self.build_menus()
        root = QWidget()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        top = QHBoxLayout()
        outer.addLayout(top)
        top.addWidget(button('Import folder', self.import_folder))
        top.addWidget(button('Open project', self.open_project))
        top.addWidget(button('Save project', self.save_project))
        top.addWidget(button('Import settings', self.geometry))
        top.addWidget(button('Fit a group…', self.batch_dialog))
        top.addStretch()
        self.version_label = QLabel(f'v{__version__}')
        self.version_label.setToolTip(f'Application source folder:\n{Path(__file__).resolve().parent.parent}')
        top.addWidget(self.version_label)
        top.addWidget(button('Manual', self.open_manual))
        self.main_splitter = splitter = QSplitter()
        outer.addWidget(splitter, 1)
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        leftlabel = QLabel('FILES • click to inspect; check to compare/export')
        leftlabel.setWordWrap(True)
        ll.addWidget(leftlabel)
        left.setMinimumWidth(260)
        left.setMaximumWidth(520)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(['Folder / file', 'Stage'])
        self.tree.setTextElideMode(Qt.ElideMiddle)
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.tree_menu)
        self.tree.itemClicked.connect(self.choose_item)
        self.tree.itemChanged.connect(self.checked_item)
        self.tree.addAction(self.tree_remove_action)
        ll.addWidget(self.tree, 1)
        row = QHBoxLayout()
        row.addWidget(button('Select all', lambda: self.check_all(True)))
        row.addWidget(button('Clear selection', lambda: self.check_all(False)))
        self.remove_button = button('Remove…', self.remove_selected)
        self.remove_button.setToolTip(
            'Remove the highlighted files or folders from the project (Del). Files on disk are not deleted.'
        )
        row.addWidget(self.remove_button)
        ll.addLayout(row)
        self.fileinfo = QLabel('No file is open.')
        self.fileinfo.setWordWrap(True)
        ll.addWidget(self.fileinfo)
        ll.addWidget(button('Choose data columns…', self.choose_columns))
        self.approval_status = QLabel('Confirm a period to begin the review.')
        self.approval_status.setWordWrap(True)
        ll.addWidget(self.approval_status)
        self.approve = button('Validate and approve file →', self.approve_current)
        self.approve.setToolTip('Validate every fit of this file and approve it (Ctrl+Enter).')
        self.approve.setEnabled(False)
        ll.addWidget(self.approve)
        nav = QHBoxLayout()
        previous = button('← Previous file', self.previous_file)
        previous.setToolTip('Open the previous file without approving this one (Alt+←).')
        following = button('Next file →', self.next_file)
        following.setToolTip('Open the next file without approving this one (Alt+→).')
        nav.addWidget(previous)
        nav.addWidget(following)
        ll.addLayout(nav)
        splitter.addWidget(left)
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget()
        self.steps_host = QVBoxLayout()
        rl.addLayout(self.steps_host)
        rl.addWidget(self.tabs, 1)
        splitter.addWidget(right)
        splitter.setSizes([350, 1100])
        splitter.setStretchFactor(1, 1)
        self.tabs.currentChanged.connect(self.tab_changed)
        self.period_tab, self.period_layout = self.new_tab('Period')
        controls = QHBoxLayout()
        self.period_layout.addLayout(controls)
        self.start = spin(0, 0, 1000000000.0, 10)
        self.period = spin(0.001, 1e-10, 100000000.0, 10)
        for label, w in [('Start t₀ (s)', self.start), ('Period T (s)', self.period)]:
            controls.addWidget(QLabel(label))
            controls.addWidget(w)
        controls.addWidget(button('−T', lambda: self.shift_period(-1)))
        controls.addWidget(button('+T', lambda: self.shift_period(1)))
        controls.addWidget(button('Restore suggestion', self.reset_period))
        self.center = QComboBox()
        self.center.addItem('Center = (max + min)/2', 'midrange')
        self.center.addItem('Center = temporal mean', 'mean')
        self.center.addItem('Preserve vertical origin', 'none')
        controls2 = QHBoxLayout()
        self.period_layout.addLayout(controls2)
        controls2.addWidget(self.center)
        self.click_start = QCheckBox('Click the time trace to select t₀')
        self.click_start.setChecked(True)
        controls2.addWidget(self.click_start)
        controls2.addStretch()
        controls2.addWidget(button('Confirm period → P–E fits', self.commit_period))
        self.period_label = QLabel(
            'Left: the full record; the shaded interval is the selected period (click the trace to move t₀). '
            'Right: the centered loop of that period.'
        )
        self.period_label.setWordWrap(True)
        self.period_layout.addWidget(self.period_label)
        self.period_plot = Plot()
        self.period_layout.addWidget(self.period_plot, 1)
        self.period_plot.canvas.mpl_connect('button_press_event', self.time_click)
        for w in [self.start, self.period]:
            w.valueChanged.connect(self.period_edited)
        self.center.currentIndexChanged.connect(self.period_edited)
        self.build_fit_tabs()
        self.build_peak_tab()
        self.build_contributions_tab()
        self.diagnostics_tab, diagnostics_layout = self.new_tab('Diagnostics')
        diagnostics_layout.addWidget(
            button(
                'Test ROI sensitivity (width ±20% and point count)',
                self.run_sensitivity,
            )
        )
        self.quality = QPlainTextEdit()
        self.quality.setReadOnly(True)
        diagnostics_layout.addWidget(self.quality)
        self.build_comparison_tabs()
        self.build_export_tab()
        self.build_navigation()
        self.build_notes(outer)

    def build_menus(self):
        project = self.menuBar().addMenu('Project')
        for name, slot, shortcut in [
            ('Import data folder…', self.import_folder, 'Ctrl+I'),
            ('Import files / ZIP…', self.import_files, None),
            ('Open project…', self.open_project, 'Ctrl+O'),
        ]:
            project.addAction(self.action(name, slot, shortcut))
        self.recent_menu = project.addMenu('Open recent')
        self.recent_menu.aboutToShow.connect(self.fill_recent_menu)
        project.addSeparator()
        for name, slot, shortcut in [
            ('Save project', self.save_project, 'Ctrl+S'),
            ('Save as…', lambda: self.save_project(True), 'Ctrl+Shift+S'),
        ]:
            project.addAction(self.action(name, slot, shortcut))
        project.addSeparator()
        project.addAction(
            self.action(
                'Open synthetic reference cases',
                lambda: self.open_shipped_examples('reference_cases'),
            )
        )
        edit = self.menuBar().addMenu('Edit')
        self.undo_action = self.action('Undo', self.undo, 'Ctrl+Z')
        self.redo_action = self.action('Redo', self.redo, 'Ctrl+Shift+Z')
        self.redo_action.setShortcuts(['Ctrl+Shift+Z', 'Ctrl+Y'])
        edit.addAction(self.undo_action)
        edit.addAction(self.redo_action)
        edit.addSeparator()
        remove = self.action('Remove highlighted files from project…', self.remove_selected, 'Del')
        # Del acts only while the file tree has focus, so Delete in text fields keeps working.
        remove.setShortcutContext(Qt.WidgetShortcut)
        self.tree_remove_action = remove
        edit.addAction(remove)
        self.update_undo_actions()
        review = self.menuBar().addMenu('Review')
        review.addAction(self.action('Validate and approve file', self.approve_current, 'Ctrl+Return'))
        review.addAction(self.action('Previous file', self.previous_file, 'Alt+Left'))
        review.addAction(self.action('Next file', self.next_file, 'Alt+Right'))
        self.step_menu = review.addMenu('Go to step')
        tools = self.menuBar().addMenu('Tools')
        tools.addAction(self.action('Apply current settings to a group…', self.batch_dialog))
        tools.addAction(self.action('Import settings…', self.geometry))
        tools.addAction(self.action('Identifier markers…', self.identifier_markers))
        view = self.menuBar().addMenu('View')
        theme_menu = view.addMenu('Theme')
        self.theme_actions = {}
        group = QActionGroup(self)
        for key, label in [('dark', 'Dark'), ('light', 'Light')]:
            a = QAction(label, self, checkable=True)
            a.setChecked(key == app_settings.value('theme', 'dark'))
            a.triggered.connect(lambda _=False, k=key: self.set_theme(k))
            group.addAction(a)
            theme_menu.addAction(a)
            self.theme_actions[key] = a
        helpmenu = self.menuBar().addMenu('Help')
        helpmenu.addAction(self.action('User guide and references', self.open_manual, 'F1'))
        helpmenu.addSeparator()
        helpmenu.addAction(self.action('Copy diagnostic report (for bug reports)', self.copy_diagnostics))
        helpmenu.addAction(self.action('Open log folder', self.open_log_folder))

    def action(self, name, slot, shortcut=None):
        a = QAction(name, self)
        a.triggered.connect(lambda _=False: slot())
        if shortcut:
            a.setShortcut(shortcut)
        return a

    def build_navigation(self):
        groups = [
            (
                'Current file',
                [
                    (
                        'period',
                        self.period_tab,
                        'Period',
                        'Choose and confirm one measured period.',
                    ),
                    (
                        'pe',
                        self.pe_tab,
                        'P–E fits',
                        'Pr, Ec and extrapolated Psat from the hysteresis loop.',
                    ),
                    (
                        'je',
                        self.je_tab,
                        'J–E background',
                        'Background current outside the switching regions.',
                    ),
                    (
                        'peaks',
                        self.pv_tab,
                        'Peak fitting',
                        'Optional pseudo-Voigt switching peaks.',
                    ),
                    (
                        'contributions',
                        self.contributions_tab,
                        'Contributions',
                        'Reconstructed loops and current contributions.',
                    ),
                    (
                        'diagnostics',
                        self.diagnostics_tab,
                        'Diagnostics',
                        'Closure, warnings and ROI sensitivity.',
                    ),
                ],
            ),
            (
                'All checked files',
                [
                    (
                        'curves',
                        self.curves_tab,
                        'Curves',
                        'Overlay curves of the checked files.',
                    ),
                    (
                        'parameters',
                        self.comp_tab,
                        'Parameters',
                        'Parameters versus field, frequency or markers.',
                    ),
                    ('export', self.export_tab, 'Export', 'Write tables and figures.'),
                ],
            ),
        ]
        self.stepbar = StepBar(self.tabs, groups)
        self.steps_host.addWidget(self.stepbar)
        for i, (_, steps) in enumerate(groups):
            if i:
                self.step_menu.addSeparator()
            for key, page, label, _ in steps:
                n = 1 + sum(len(s) for _, s in groups[:i]) + [k for k, *_ in steps].index(key)
                self.step_menu.addAction(
                    self.action(label, lambda p=page: self.tabs.setCurrentWidget(p), f'Ctrl+{n}')
                )
        self.refresh_steps()

    def build_notes(self, outer):
        box = QVBoxLayout()
        box.setSpacing(2)
        self.notes_toggle = QToolButton()
        self.notes_toggle.setObjectName('notesToggle')
        self.notes_toggle.setCheckable(True)
        self.notes_toggle.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.notes_toggle.setArrowType(Qt.RightArrow)
        self.notes_toggle.toggled.connect(self.toggle_notes)
        box.addWidget(self.notes_toggle)
        self.notes = QPlainTextEdit()
        self.notes.setPlaceholderText('File notes (saved in the project)')
        self.notes.setMaximumHeight(80)
        self.notes.textChanged.connect(self.notes_changed)
        box.addWidget(self.notes)
        outer.addLayout(box)
        expanded = str(app_settings.value('notes_expanded', 'false')).lower() == 'true'
        self.notes_toggle.setChecked(expanded)
        self.toggle_notes(expanded)

    def toggle_notes(self, expanded):
        self.notes.setVisible(expanded)
        self.notes_toggle.setArrowType(Qt.DownArrow if expanded else Qt.RightArrow)
        app_settings.set_value('notes_expanded', bool(expanded))
        self.update_notes_label()

    def update_notes_label(self):
        if not hasattr(self, 'notes_toggle'):
            return
        text = self.notes.toPlainText().strip()
        first = text.splitlines()[0] if text else ''
        if self.notes.isVisible():
            label = 'File notes'
        elif first:
            label = 'File notes: ' + (first if len(first) <= 110 else first[:107] + '…')
        else:
            label = 'File notes (empty)'
        self.notes_toggle.setText(label)

    def restore_layout(self):
        """Restore the last window rectangle only if it still fits on a connected screen."""
        from PySide6.QtCore import QRect
        from PySide6.QtGui import QGuiApplication

        rect = app_settings.value('window/rect')
        if isinstance(rect, QRect) and rect.isValid():
            screen = QGuiApplication.screenAt(rect.center())
            if screen is not None and screen.availableGeometry().contains(rect):
                self.setGeometry(rect)
        if str(app_settings.value('window/maximized', 'false')).lower() == 'true':
            self.setWindowState(self.windowState() | Qt.WindowMaximized)
        state = app_settings.value('window/splitter')
        if state is not None:
            self.main_splitter.restoreState(state)

    def save_layout(self):
        app_settings.set_value('window/rect', self.normalGeometry())
        app_settings.set_value('window/maximized', self.isMaximized())
        app_settings.set_value('window/splitter', self.main_splitter.saveState())

    def set_theme(self, name):
        install_theme(name)
        app_settings.set_value('theme', name)
        for key, a in self.theme_actions.items():
            a.setChecked(key == name)
        self.refresh_steps()
        self.refresh_file_status()

    # ------------------------------------------------------------- status marks
    def refresh_steps(self):
        if not hasattr(self, 'stepbar'):
            return
        uid = self.current_uid
        review = self.reviews.get(uid) if uid else None
        result = self.results.get(uid) if uid else None
        if uid is None:
            for key in ('period', 'pe', 'je', 'peaks', 'contributions', 'diagnostics'):
                self.stepbar.set_status(key, None)
            return
        statuses = step_status(review, result, uid in self.invalid)
        details = {}
        if result is not None:
            bad = result.fits[result.fits.status != 'ok'] if not result.fits.empty else result.fits
            details['pe'] = '\n'.join(f'{r.parametro}: {r.status}' for r in bad.itertuples())
            details['diagnostics'] = '\n'.join(attention_warnings(result))
        for key, status in statuses.items():
            self.stepbar.set_status(key, status, details.get(key, ''))

    def set_stage_note(self, uid, note):
        if uid is None:
            return
        if note:
            self.stage_notes[uid] = note
        else:
            self.stage_notes.pop(uid, None)
        self.refresh_file_status(uid)

    def refresh_file_status(self, uid=None):
        uids = [uid] if uid else list(self.items)
        for u in uids:
            item = self.items.get(u)
            if item is None:
                continue
            status, text = file_stage(
                self.reviews.get(u),
                self.results.get(u),
                u in self.invalid,
                self.stage_notes.get(u),
            )
            old = self.loading
            self.loading = True
            item.setText(1, f'{SYMBOLS[status]} {text}')
            item.setForeground(1, QBrush(QColor(status_color(status))))
            tip = stage_tooltip(
                self.reviews.get(u),
                self.results.get(u),
                u in self.invalid,
                self.stage_notes.get(u),
            )
            item.setToolTip(1, tip or text)
            self.loading = old

    def message(self, text, error=False):
        self.statusBar().showMessage(text, 15000)
        if error:
            log_error(text)
            QMessageBox.warning(self, APP_NAME, text)

    def source(self):
        return next((s for s in self.project.sources if s.uid == self.current_uid), None)

    def review(self):
        return self.reviews.get(self.current_uid)

    def result(self):
        return self.results.get(self.current_uid)

    def populate_tree(self):
        from .io import source_cycle_count

        self.loading = True
        self.tree.clear()
        self.items = {}
        self.folder_items = {}
        for source in self.project.sources:
            origin = source.origin.replace('\\', '/')
            folder = origin.rsplit('/', 1)[0]
            if folder not in self.folder_items:
                label = Path(folder).name or folder
                item = QTreeWidgetItem(self.tree, [label, ''])
                item.setToolTip(0, folder)
                item.setExpanded(True)
                item.setFlags(item.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsAutoTristate)
                self.folder_items[folder] = item
            cycles = source_cycle_count(source)
            label = source.name + (f' • {cycles:g} cycles' if cycles is not None else '')
            item = QTreeWidgetItem(self.folder_items[folder], [label, ''])
            item.setData(0, Qt.UserRole, source.uid)
            item.setToolTip(0, source.origin)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(0, Qt.Checked if source.uid in self.selected else Qt.Unchecked)
            self.items[source.uid] = item
        self.loading = False
        self.refresh_file_status()
        if self.current_uid in self.items:
            self.tree.setCurrentItem(self.items[self.current_uid])

    def checked_item(self, item, column):
        if self.loading or column != 0:
            return
        uid = item.data(0, Qt.UserRole)
        if uid:
            if item.checkState(0) == Qt.Checked:
                self.selected.add(uid)
            else:
                self.selected.discard(uid)
            self.dirty = True
            if self.tabs.currentWidget() in (self.curves_tab, self.comp_tab):
                self.render_comparison()
                self.render_curves()
            elif self.tabs.currentWidget() is self.export_tab:
                self.refresh_export_availability()

    def check_all(self, checked):
        self.loading = True
        for uid, item in self.items.items():
            item.setCheckState(0, Qt.Checked if checked else Qt.Unchecked)
        self.selected = set(self.items) if checked else set()
        self.loading = False
        self.dirty = True
        self.render_comparison()
        self.render_curves()

    def choose_item(self, item, column=0):
        uid = item.data(0, Qt.UserRole)
        if uid and len(self.tree.selectedItems()) <= 1:
            self.select_source(uid)

    # ---------------------------------------------------------- remove files
    def highlighted_uids(self, items=None):
        """Files under the highlighted tree items (a folder item stands for all its files)."""
        uids = []
        for item in items if items is not None else self.tree.selectedItems():
            uid = item.data(0, Qt.UserRole)
            children = [item.child(i) for i in range(item.childCount())]
            for u in [uid] if uid else [c.data(0, Qt.UserRole) for c in children]:
                if u and u not in uids:
                    uids.append(u)
        return uids

    def tree_menu(self, pos):
        item = self.tree.itemAt(pos)
        if item is not None and item not in self.tree.selectedItems():
            self.tree.setCurrentItem(item)
        uids = self.highlighted_uids()
        menu = QMenu(self)
        uid = item.data(0, Qt.UserRole) if item is not None else None
        if uid:
            menu.addAction('Open', lambda: self.select_source(uid))
        if uids:
            menu.addAction('Check for comparison/export', lambda: self.set_checked(uids, True))
            menu.addAction('Uncheck', lambda: self.set_checked(uids, False))
            menu.addSeparator()
            n = len(uids)
            label = f'Remove {n} file{"s" if n > 1 else ""} from project…'
            menu.addAction(label, self.remove_selected)
        if menu.actions():
            menu.exec(self.tree.viewport().mapToGlobal(pos))

    def set_checked(self, uids, checked):
        self.loading = True
        for u in uids:
            if u in self.items:
                self.items[u].setCheckState(0, Qt.Checked if checked else Qt.Unchecked)
                (self.selected.add if checked else self.selected.discard)(u)
        self.loading = False
        self.dirty = True
        self.render_comparison()
        self.render_curves()

    def remove_selected(self):
        uids = self.highlighted_uids()
        if not uids:
            self.message('Highlight files or folders in the file list first (Ctrl+click selects several).')
            return
        names = [s.name for s in self.project.sources if s.uid in uids]
        listing = '\n'.join(names[:12]) + (f'\n… and {len(names) - 12} more' if len(names) > 12 else '')
        reply = QMessageBox.question(
            self,
            'Remove from project',
            f'Remove {len(names)} file(s) and their review settings from this project?\n\n{listing}\n\n'
            'The files on disk are not deleted. You can undo this with Edit → Undo.',
            QMessageBox.Yes | QMessageBox.Cancel,
            QMessageBox.Cancel,
        )
        if reply == QMessageBox.Yes:
            self.remove_sources(uids)

    def remove_sources(self, uids):
        uids = [u for u in uids if any(s.uid == u for s in self.project.sources)]
        if not uids:
            return
        order = [s.uid for s in self.project.sources]
        snapshot = dict(
            kind='remove',
            entries=[
                (
                    order.index(s.uid),
                    s,
                    self.reviews.get(s.uid),
                    s.uid in self.selected,
                    s.uid in self.invalid,
                )
                for s in self.project.sources
                if s.uid in uids
            ],
        )
        self.undo_stack.append(snapshot)
        self.redo_stack.clear()
        self._drop_sources(uids)
        self.message(f'{len(uids)} file(s) removed from the project. Edit → Undo restores them.')

    def _drop_sources(self, uids):
        uids = set(uids)
        order = [s.uid for s in self.project.sources]
        following = None
        if self.current_uid in uids:
            i = order.index(self.current_uid)
            following = next((u for u in order[i + 1 :] + order[:i][::-1] if u not in uids), None)
        self.project.sources = [s for s in self.project.sources if s.uid not in uids]
        for store in (self.reviews, self.results, self.signals, self.stage_notes):
            for u in uids:
                store.pop(u, None)
        self.selected -= uids
        self.invalid -= uids
        self.dirty = True
        if self.current_uid in uids:
            self.current_uid = None
            self.current_signal = None
        self.populate_tree()
        self.refresh_marker_choices()
        if following:
            self.tree.setCurrentItem(self.items[following])
            self.select_source(following)
        elif not self.project.sources:
            self.fileinfo.setText('No file is open.')
            self.clear_current_plots('Import data or open a project.')
            self.update_approval_state()
        self.render_comparison()
        self.render_curves()
        self.update_undo_actions()

    # -------------------------------------------------------------- undo/redo
    def push_undo(self, coalesce=True):
        """Snapshot the current file's review before an edit.

        Quick successive edits of controls (e.g. holding a spin-box arrow) share one undo step;
        explicit actions such as confirming a period always get their own step.
        """
        import time

        uid, review = self.current_uid, self.review()
        if uid is None or review is None or self.loading:
            return
        now = time.monotonic()
        top = self.undo_stack[-1] if self.undo_stack else None
        if (
            coalesce
            and top
            and top['kind'] == 'review'
            and top.get('coalesce')
            and top['uid'] == uid
            and now - self._undo_time < 0.8
        ):
            self._undo_time = now
            return
        self._undo_time = now
        self.undo_stack.append(dict(kind='review', uid=uid, review=copy.deepcopy(review), coalesce=coalesce))
        del self.undo_stack[:-100]
        self.redo_stack.clear()
        self.update_undo_actions()

    def _apply_snapshot(self, snap, target):
        """Apply an undo/redo snapshot and push its inverse onto target."""
        if snap['kind'] == 'review':
            uid = snap['uid']
            if not any(s.uid == uid for s in self.project.sources):
                return
            target.append(dict(kind='review', uid=uid, review=copy.deepcopy(self.reviews.get(uid))))
            self.reviews[uid] = copy.deepcopy(snap['review'])
            self.results.pop(uid, None)
            self.pv_preview = None
            self.dirty = True
            self.tree.setCurrentItem(self.items[uid])
            self.select_source(uid)
            self.refresh_file_status(uid)
        elif snap['kind'] == 'remove':
            entries = sorted(snap['entries'], key=lambda e: e[0])
            for index, source, review, checked, invalid in entries:
                self.project.sources.insert(min(index, len(self.project.sources)), source)
                if review is not None:
                    self.reviews[source.uid] = review
                if checked:
                    self.selected.add(source.uid)
                if invalid:
                    self.invalid.add(source.uid)
            target.append(dict(kind='readd', entries=snap['entries']))
            self.dirty = True
            self.populate_tree()
            self.refresh_marker_choices()
            self.tree.setCurrentItem(self.items[entries[0][1].uid])
            self.select_source(entries[0][1].uid)
        elif snap['kind'] == 'readd':
            target.append(dict(kind='remove', entries=snap['entries']))
            self._drop_sources([e[1].uid for e in snap['entries']])
        self.update_undo_actions()

    def undo(self):
        if self.undo_stack:
            self._apply_snapshot(self.undo_stack.pop(), self.redo_stack)
            self.message('Undone.')

    def redo(self):
        if self.redo_stack:
            self._apply_snapshot(self.redo_stack.pop(), self.undo_stack)
            self.message('Redone.')

    def update_undo_actions(self):
        if hasattr(self, 'undo_action'):
            self.undo_action.setEnabled(bool(self.undo_stack))
            self.redo_action.setEnabled(bool(self.redo_stack))

    # ---------------------------------------------------- drag and drop, recent
    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls() and any(u.isLocalFile() for u in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        event.acceptProposedAction()
        projects = [p for p in paths if p.lower().endswith('.hlab')]
        if projects:
            self.load_path(projects[0])
        elif paths:
            self.import_paths(paths)

    def fill_recent_menu(self):
        self.recent_menu.clear()
        recent = app_settings.recent_projects()
        for path in recent:
            self.recent_menu.addAction(Path(path).name, lambda p=path: self.load_path(p)).setToolTip(path)
        if recent:
            self.recent_menu.addSeparator()
            self.recent_menu.addAction('Clear list', app_settings.clear_recent_projects)
        else:
            self.recent_menu.addAction('No recent projects').setEnabled(False)

    def select_source(self, uid):
        self.timer.stop()
        source = next((s for s in self.project.sources if s.uid == uid), None)
        if source is None:
            return
        self.current_uid = uid
        self.pv_preview = None
        try:
            try:
                signal = self.signals.get(uid) or read_signal(source)
            except ColumnSelectionRequired as exc:
                dialog = ColumnMappingDialog(source, exc.layout, self)
                if dialog.exec() != QDialog.Accepted:
                    self.current_signal = None
                    self.approve.setEnabled(False)
                    self.set_stage_note(uid, 'choose columns')
                    self.clear_current_plots()
                    self.message('Column selection canceled. Use Choose data columns to configure this file.')
                    return
                source.config.column_mapping = dialog.mapping()
                self.dirty = True
                signal = read_signal(source)
            self.signals[uid] = signal
            self.current_signal = signal
            self.invalid.discard(uid)
            if self.stage_notes.get(uid) in (
                'choose data columns',
                'geometry changed',
                'unavailable / configure',
            ):
                self.stage_notes.pop(uid, None)
            if uid not in self.reviews:
                self.reviews[uid] = default_review(signal)
            review = self.reviews[uid]
            self.loading = True
            self.start.setRange(float(signal.data.t_s.iloc[0]), float(signal.data.t_s.iloc[-1]))
            self.start.setValue(review.start)
            self.period.setValue(review.period)
            self.start.setSingleStep(max(signal.period / 500, 1e-10))
            self.period.setSingleStep(max(signal.period / 1000, 1e-10))
            self.center.setCurrentIndex(self.center.findData(review.center))
            self.derivative.setValue(review.derivative_window)
            self.moving.setValue(review.moving_window)
            self.notes.setPlainText(review.notes)
            self.build_regions()
            self.restore_peak_controls()
            self.restore_background_controls()
            self.loading = False
            d = signal.thickness_nm
            thickness = (
                f'{d / 1000000.0:g} mm' if d and d >= 100000.0 else f'{d:g} nm' if d else 'not provided'
            )
            cycles = signal.metadata.get('cycle_count')
            cycling = f'\nAccumulated cycles: {cycles:g}' if cycles is not None else ''
            self.fileinfo.setText(
                f'{source.name}\n{signal.metadata["sample"]}\nSuggested T = {signal.period:.8g} s ({format_frequency(1 / signal.period)})\n{len(signal.data):,} samples • d = {thickness} • A = {signal.area_mm2} mm²'
                + cycling
            )
            if uid not in self.results and review.period_confirmed:
                self.compute()
            self.update_approval_state()
            self.preview_period()
            self.render_current()
            self.message(
                'Select and confirm a period. Review the suggested fitting regions.'
                if not review.period_confirmed
                else 'Settings restored for this file.'
            )
        except Exception as exc:
            self.loading = False
            self.current_signal = None
            self.invalid.add(uid)
            self.approve.setEnabled(False)
            self.fileinfo.setText(f'{source.name}\n{exc}')
            self.set_stage_note(uid, 'unavailable')
            self.update_approval_state()
            self.clear_current_plots()
            self.message(str(exc), True)

    def clear_current_plots(
        self,
        text='File unavailable. Check the data columns, scale factors and sample geometry.',
    ):
        for plot in [
            self.period_plot,
            self.pe_plot,
            self.je_plot,
            self.pv_plot,
            self.contrib_plot,
        ]:
            ax = plot.axes()
            ax.text(0.5, 0.5, text, transform=ax.transAxes, ha='center')
            ax.set_axis_off()
            plot.draw()
        self.quality.clear()

    def import_folder(self):
        folder = QFileDialog.getExistingDirectory(
            self, 'Select the main data folder', app_settings.last_folder()
        )
        if folder:
            app_settings.remember_folder(folder)
            self.import_paths([folder])

    def import_files(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            'Select data files or ZIP archives',
            app_settings.last_folder(),
            'Data (*.dat *.txt *.csv *.tsv *.zip);;All files (*)',
        )
        if paths:
            app_settings.remember_folder(paths[0])
            self.import_paths(paths)

    def import_paths(self, paths, config=None):
        try:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                sources, notes = discover(paths, config or ImportConfig())
            finally:
                QApplication.restoreOverrideCursor()
        except Exception as exc:
            self.message(str(exc), True)
            return
        if config is None:
            if not sources:
                self.message('No .dat, .txt, .csv or .tsv data files were found there.', True)
                return
            dialog = GeometryDialog(ImportConfig(), self, sources=sources)
            if dialog.exec() != QDialog.Accepted:
                return
            config = dialog.config()
            for source in sources:
                source.config = copy.deepcopy(config)
        try:
            known = {s.uid for s in self.project.sources}
            added = [s for s in sources if s.uid not in known]
            added, column_notes = configure_import_columns(added, self)
            notes.extend(column_notes)
            self.project.sources.extend(added)
            self.project.import_notes.extend(notes)
            self.populate_tree()
            self.refresh_marker_choices()
            self.dirty = True
            self.message(
                f'{len(added)} new files; {len(column_notes)} skipped by column selection. Invalid data will be flagged when opened.'
            )
            if added:
                self.select_source(added[0].uid)
        except Exception as exc:
            self.message(str(exc), True)

    def choose_columns(self):
        source = self.source()
        if source is None:
            self.message('Open a file first.')
            return
        try:
            dialog = ColumnMappingDialog(source, inspect_columns(source), self)
            if dialog.exec() != QDialog.Accepted:
                return
            source.config.column_mapping = dialog.mapping()
            self.signals.pop(source.uid, None)
            self.results.pop(source.uid, None)
            self.reviews.pop(source.uid, None)
            self.dirty = True
            self.select_source(source.uid)
        except ValueError as exc:
            self.message(str(exc), True)

    def geometry(self):
        source = self.source()
        if source is None:
            self.message('Import data or open a file first.')
            return
        dialog = GeometryDialog(source.config, self, scope=True)
        if dialog.exec() != QDialog.Accepted:
            return
        target = (
            {self.current_uid}
            if dialog.scope.currentIndex() == 0
            else self.selected
            if dialog.scope.currentIndex() == 1
            else set(self.items)
        )
        for s in self.project.sources:
            if s.uid in target:
                cfg = dialog.config()
                cfg.column_mapping = copy.deepcopy(s.config.column_mapping)
                s.config = cfg
                self.signals.pop(s.uid, None)
                self.results.pop(s.uid, None)
                self.reviews.pop(s.uid, None)
                self.set_stage_note(s.uid, 'geometry changed')
        self.dirty = True
        if self.current_uid in target:
            self.select_source(self.current_uid)

    def notes_changed(self):
        self.update_notes_label()
        if not self.loading and self.review():
            self.review().notes = self.notes.toPlainText()
            self.dirty = True
            if self.result():
                self.result().summary['notas_usuario'] = self.review().notes

    def view_state(self):
        return (
            {
                name: getattr(self, name).currentData()
                for name in [
                    'curve_kind',
                    'curve_vary',
                    'curve_group',
                    'curve_sample',
                    'curve_axis',
                    'residual_method',
                    'comp_x',
                    'metric_family',
                    'comp_y',
                    'comp_group',
                    'sample_filter',
                    'contrib_family',
                    'contrib_mode',
                    'je_current_scale',
                    'pv_current_scale',
                ]
            }
            | {
                'curve_smoothing': self.curve_smoothing.value(),
                'figure_exports': copy.deepcopy(self.figure_exports),
            }
            | ({'group_across_folders': True} if self.comp_across.isChecked() else {})
            | (
                {'identifier_markers': list(identifiers)}
                if (
                    identifiers := (getattr(self.project, 'workflow_view_state', {}) or {}).get(
                        'identifier_markers'
                    )
                )
                is not None
                else {}
            )
        )

    def restore_view_state(self, state):
        self.figure_exports = copy.deepcopy((state or {}).get('figure_exports', {}))
        self.refresh_publication_controls()
        if not state:
            return
        self.ensure_selected_results()
        self.refresh_marker_choices()
        self.refresh_metrics()
        for name in [
            'curve_kind',
            'curve_vary',
            'curve_sample',
            'curve_axis',
            'residual_method',
            'comp_x',
            'metric_family',
            'sample_filter',
        ]:
            widget = getattr(self, name)
            index = widget.findData(state.get(name))
            if index >= 0:
                widget.setCurrentIndex(index)
        self.refresh_metrics()
        self.render_comparison()
        self.render_curves()
        for name in ['curve_group', 'comp_y', 'comp_group']:
            widget = getattr(self, name)
            index = widget.findData(state.get(name))
            if index >= 0:
                widget.setCurrentIndex(index)
        self.curve_smoothing.setValue(state.get('curve_smoothing', 1))
        self.render_comparison()
        self.render_curves()
        for name in ['contrib_family', 'contrib_mode']:
            widget = getattr(self, name)
            index = widget.findData(state.get(name))
            if index >= 0:
                widget.setCurrentIndex(index)
        for name in ['je_current_scale', 'pv_current_scale']:
            widget = getattr(self, name)
            index = widget.findData(state.get(name, False))
            if index >= 0:
                widget.setCurrentIndex(index)
        self.render_contributions()

    def approve_current(self):
        r = self.review()
        if not r:
            return
        if not r.period_confirmed:
            self.message('Confirm a period first.')
            return
        if not self.advanced_peaks_ready():
            return
        try:
            result = self.compute()
        except Exception as exc:
            self.message(str(exc), True)
            return
        bad = result.fits[result.fits.status != 'ok']
        r.fits_confirmed = len(result.fits) == 6 and bad.empty
        r.baseline_confirmed = bool(
            result.summary.get('BG_status') == 'ok'
            if self.bg_mode.currentData() != 'off'
            else len(result.baselines) == 2 and result.baselines.status.eq('ok').all()
        )
        result.summary['ajustes_confirmados'] = r.fits_confirmed
        result.summary['fundo_confirmado'] = r.baseline_confirmed
        if not (r.fits_confirmed and r.baseline_confirmed):
            r.approved = False
            self.update_approval_state()
            detail = '; '.join((str(x.parametro) + ': ' + str(x.status) for x in bad.itertuples()))
            self.approval_status.setText('Review: ' + (detail or 'J–E background unavailable.'))
            self.message('Review the invalid fits: ' + (detail or 'J–E background unavailable.'))
            self.tabs.setCurrentWidget(self.pe_tab if not r.fits_confirmed else self.je_tab)
            self.render_current()
            return
        r.approved = True
        result.summary['aprovado'] = True
        self.update_approval_state()
        self.items[self.current_uid].setCheckState(0, Qt.Checked)
        self.selected.add(self.current_uid)
        self.dirty = True
        order = [s.uid for s in self.project.sources]
        i = order.index(self.current_uid)
        for uid in order[i + 1 :] + order[:i]:
            if uid not in self.invalid and (not (uid in self.reviews and self.reviews[uid].approved)):
                self.tree.setCurrentItem(self.items[uid])
                self.select_source(uid)
                self.tabs.setCurrentWidget(self.period_tab)
                return
        self.tabs.setCurrentWidget(self.curves_tab)
        self.message('All files have been reviewed. Compare curves and select the results to export.')

    def next_file(self, step=1):
        if not self.project.sources:
            return
        order = [s.uid for s in self.project.sources]
        index = (order.index(self.current_uid) + step) % len(order) if self.current_uid in order else 0
        uid = order[index]
        self.tree.setCurrentItem(self.items[uid])
        self.select_source(uid)
        self.tabs.setCurrentWidget(self.period_tab)

    def previous_file(self):
        self.next_file(-1)

    def render_current(self):
        if not self.current_signal:
            return
        self.render_pe()
        self.render_je()
        self.render_peak()
        self.render_contributions()
        self.fill_fit_values()

    def update_approval_state(self):
        if not hasattr(self, 'approve'):
            return
        r = self.review()
        ready = bool(self.current_signal is not None and r and r.period_confirmed)
        self.approve.setEnabled(ready)
        self.refresh_steps()
        self.refresh_file_status(self.current_uid)
        if not ready:
            text = 'Confirm a period to begin the review.'
        elif r.approved:
            text = 'Record approved. Changing a region requires validation again.'
        else:
            text = 'Suggested regions may be accepted without editing. Validate and approve checks every fit before proceeding.'
        self.approval_status.setText(text)

    def tab_changed(self, index):
        widget = self.tabs.widget(index)
        for name, render in [
            ('curves_tab', self.render_curves),
            ('comp_tab', self.render_comparison),
            ('pe_tab', self.render_pe),
            ('je_tab', self.render_je),
            ('pv_tab', self.render_peak),
            ('contributions_tab', self.render_contributions),
        ]:
            if widget is not None and widget is getattr(self, name, None):
                render()
                break
        if widget is not None and widget is getattr(self, 'export_tab', None):
            self.refresh_export_availability()

    def maybe_save(self):
        if not self.dirty:
            return True
        reply = QMessageBox.question(
            self,
            'Save changes?',
            'The project has unsaved changes.',
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
            QMessageBox.Save,
        )
        if reply == QMessageBox.Cancel:
            return False
        return self.save_project() if reply == QMessageBox.Save else True

    def save_project(self, save_as=False):
        path = self.project_path
        if save_as or path is None:
            default = path or Path(app_settings.last_folder('project') or '.') / 'analysis.hlab'
            path, _ = QFileDialog.getSaveFileName(
                self, 'Save portable project', str(default), 'Project (*.hlab)'
            )
            if not path:
                return False
        try:
            if not str(path).lower().endswith('.hlab'):
                path = str(path) + '.hlab'
            self.sync_regions()
            save_session(self.project, self.reviews, path, self.selected, self.view_state())
            self.project_path = Path(path)
            self.dirty = False
            app_settings.add_recent_project(path)
            app_settings.remember_folder(path, 'project')
            self.message(f'Project saved: {path}')
            return True
        except Exception as exc:
            self.message(str(exc), True)
            return False

    def open_project(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            'Open project',
            app_settings.last_folder('project'),
            'Project (*.hlab)',
        )
        if path:
            app_settings.remember_folder(path, 'project')
            self.load_path(path)

    def load_path(self, path):
        if not self.maybe_save():
            return
        try:
            project, reviews, selected = load_session(path)
            self.project = project
            self.reviews = reviews
            self.selected = selected
            self.results = {}
            self.signals = {}
            self.stage_notes = {}
            self.undo_stack.clear()
            self.redo_stack.clear()
            self.update_undo_actions()
            self.current_uid = None
            self.current_signal = None
            self.invalid = set()
            self.reset_comparison_choices()
            self.project_path = Path(path)
            if 'examples' not in Path(path).resolve().parts:
                app_settings.add_recent_project(path)
            self.populate_tree()
            self.dirty = False
            if project.sources:
                self.select_source(project.sources[0].uid)
            self.restore_view_state(getattr(project, 'workflow_view_state', {}))
            self.message(
                'Project opened. Review period selection and fitting regions before interpreting the results.'
                if not reviews
                else 'Project and settings restored.'
            )
        except Exception as exc:
            self.message(str(exc), True)

    def open_shipped_examples(self, group):
        path = examples_dir() / group / (group + '.hlab')
        if not path.is_file():
            self.message(
                'The packaged example project is missing. Extract the full software archive before opening examples.',
                True,
            )
            return
        self.load_path(path)

    def open_peak_demo(self):
        if not self.maybe_save():
            return
        from .demo import peak_demo_project

        self.project = peak_demo_project()
        self.reviews = {}
        self.results = {}
        self.signals = {}
        self.selected = {s.uid for s in self.project.sources}
        self.invalid = set()
        self.pv_preview = None
        for source in self.project.sources:
            signal = read_signal(source)
            review = default_review(signal)
            review.period_confirmed = review.fits_confirmed = review.baseline_confirmed = True
            review.notes = 'SYNTHETIC DATA. Illustrative regions; these are not experimental measurements.'
            review.peak_fit = {
                'source': 'branches',
                'window': 7,
                'support': 'branch',
                'branches': {
                    '1': dict(mode='fit', lo=50.0, hi=700.0, n=400),
                    '-1': dict(mode='fit', lo=-700.0, hi=-50.0, n=400),
                },
            }
            self.reviews[source.uid] = review
            self.signals[source.uid] = signal
        self.current_uid = None
        self.current_signal = None
        self.project_path = None
        self.reset_comparison_choices()
        self.populate_tree()
        self.select_source(self.project.sources[1].uid)
        self.dirty = False
        self.tabs.setCurrentWidget(self.pv_tab)
        self.message(
            'SYNTHETIC example: pseudo-Voigt peaks, RC background and nonlinear sinh(E) current. Inspect the reconstructed loop as well.'
        )

    def open_manual(self):
        from .help import HelpDialog

        page = {
            id(self.export_tab): 'EXPORT_FORMAT.md',
            id(self.comp_tab): 'PHYSICAL_PARAMETERS.md',
        }.get(id(self.tabs.currentWidget()), 'USER_GUIDE.md')
        shortcuts = []
        for menu in self.menuBar().findChildren(QMenu):
            for a in menu.actions():
                if a.shortcut().toString() and a.text():
                    shortcuts.append((a.text().replace('&', ''), a.shortcut().toString()))
        HelpDialog(self, page, dict.fromkeys(shortcuts), f'{APP_NAME} — guide and references').exec()

    def copy_diagnostics(self):
        QApplication.clipboard().setText(diagnostic_report())
        self.message('Diagnostic report copied to the clipboard. Paste it into your e-mail or issue.')

    def open_log_folder(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        folder = log_folder()
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def closeEvent(self, event):
        if self.maybe_save():
            self.save_layout()
            worker = getattr(self, '_multi_worker', None)
            if worker is not None:
                worker.cancel_event.set()
                worker.wait()
            event.accept()
        else:
            event.ignore()


def launch(project=None, demo=False, project_path=None):
    app = QApplication.instance() or QApplication(sys.argv)
    setup_logging()
    app.setApplicationName(APP_NAME)
    app.setWindowIcon(app_icon())
    app.setOrganizationName(app_settings.ORGANIZATION)
    reviews = {}
    selected = set()
    if project_path:
        project, reviews, selected = load_session(project_path)
    elif demo:
        example_path = examples_dir() / 'reference_cases' / 'reference_cases.hlab'
        project, reviews, selected = load_session(example_path)
    window = WorkflowWindow(project, reviews, selected)
    install_excepthook(lambda text: window.message(text, True))
    window.project_path = Path(project_path) if project_path else None
    window.show()
    if window.project.sources:
        window.select_source(window.project.sources[0].uid)
    window.restore_view_state(getattr(window.project, 'workflow_view_state', {}))
    return app.exec()
