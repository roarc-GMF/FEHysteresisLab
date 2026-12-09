"""Manual window: the Markdown guides shipped with the package, rendered with an index."""

from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QListWidget,
    QTextBrowser,
    QVBoxLayout,
)

DOCS = Path(__file__).resolve().parent / 'docs'
PAGES = [
    ('USER_GUIDE.md', 'User guide'),
    ('IMPORT_FORMAT.md', 'Input format and markers'),
    ('EXPORT_FORMAT.md', 'Exported tables'),
    ('PHYSICAL_PARAMETERS.md', 'Physical parameters'),
    ('BATCH_FITTING.md', 'Fitting a group'),
    ('#shortcuts', 'Keyboard shortcuts'),
]


def page_text(name, shortcuts=()):
    if name == '#shortcuts':
        rows = '\n'.join(f'| {label} | `{keys}` |' for label, keys in shortcuts)
        return (
            '# Keyboard shortcuts\n\n| Action | Keys |\n| --- | --- |\n'
            + rows
            + '\n\nDel removes the highlighted files only while the file list has focus. '
            'Files can also be dropped on the window: data files, folders and ZIP archives are imported; '
            'a .hlab file is opened.\n'
        )
    path = DOCS / name
    if not path.is_file():
        return f'# {name}\n\nThis guide was not found next to the program ({path}).'
    return path.read_text(encoding='utf-8')


class HelpDialog(QDialog):
    def __init__(
        self,
        parent=None,
        page='USER_GUIDE.md',
        shortcuts=(),
        title='Guide and references',
    ):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(1100, 800)
        self.shortcuts = list(shortcuts)
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        layout.addLayout(row, 1)
        self.index = QListWidget()
        self.index.setMaximumWidth(240)
        for _, label in PAGES:
            self.index.addItem(label)
        row.addWidget(self.index)
        self.browser = QTextBrowser()
        self.browser.setOpenLinks(False)
        self.browser.anchorClicked.connect(self.follow)
        row.addWidget(self.browser, 1)
        box = QDialogButtonBox(QDialogButtonBox.Close)
        box.rejected.connect(self.reject)
        layout.addWidget(box)
        self.index.currentRowChanged.connect(self.show_page)
        names = [n for n, _ in PAGES]
        self.index.setCurrentRow(names.index(page) if page in names else 0)

    def show_page(self, row):
        if 0 <= row < len(PAGES):
            self.browser.setMarkdown(page_text(PAGES[row][0], self.shortcuts))

    def follow(self, url: QUrl):
        target = Path(url.path()).name
        names = [n for n, _ in PAGES]
        if target in names:
            self.index.setCurrentRow(names.index(target))
        elif url.scheme() in ('http', 'https', 'mailto'):
            from PySide6.QtGui import QDesktopServices

            QDesktopServices.openUrl(url)
