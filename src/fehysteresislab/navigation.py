"""Step navigation bar: per-file workflow steps and group views, each with a status mark."""

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QBoxLayout,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .status import SYMBOLS, status_color


class StepBar(QWidget):
    """Replaces the tab bar of a QTabWidget with two labeled groups of step buttons.

    groups: [(group title, [(key, page widget, label, tooltip), ...]), ...]
    The QTabWidget keeps its full API (setCurrentWidget, currentIndex...); only its tab bar is hidden.
    """

    def __init__(self, tabs, groups, parent=None):
        super().__init__(parent)
        self.tabs = tabs
        self.buttons = {}
        self.labels = {}
        self.pages = {}
        self.statuses = {}
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        # The two groups sit side by side, or one above the other when the window is narrow
        # (see resizeEvent), so the bar never forces a wide window.
        row = QBoxLayout(QBoxLayout.LeftToRight, self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        row.setSizeConstraint(QLayout.SetNoConstraint)
        self.row = row
        self.group_widgets = []
        self.separators = []
        for gi, (title, steps) in enumerate(groups):
            if gi:
                line = QFrame()
                line.setFrameShape(QFrame.VLine)
                line.setFrameShadow(QFrame.Sunken)
                row.addWidget(line)
                self.separators.append(line)
            holder = QWidget()
            self.group_widgets.append(holder)
            box = QVBoxLayout(holder)
            box.setContentsMargins(0, 0, 0, 0)
            box.setSpacing(2)
            caption = QLabel(title.upper())
            caption.setObjectName('stepGroup')
            box.addWidget(caption)
            buttons = QHBoxLayout()
            buttons.setSpacing(0)
            for key, page, label, tip in steps:
                b = QToolButton()
                b.setObjectName('step')
                b.setCheckable(True)
                b.setToolButtonStyle(Qt.ToolButtonTextOnly)
                b.setText(label)
                b.setToolTip(tip)
                b.clicked.connect(lambda _=False, p=page: self.tabs.setCurrentWidget(p))
                self.group.addButton(b)
                buttons.addWidget(b)
                self.buttons[key] = b
                self.labels[key] = label
                self.pages[key] = page
            box.addLayout(buttons)
            row.addWidget(holder, 0, Qt.AlignLeft | Qt.AlignTop)
        row.addStretch(1)
        tabs.tabBar().hide()
        tabs.currentChanged.connect(self._sync)
        self._sync(tabs.currentIndex())

    def _wide_width(self):
        return sum(g.sizeHint().width() for g in self.group_widgets) + 30 * len(self.group_widgets)

    def minimumSizeHint(self):
        width = max(g.minimumSizeHint().width() for g in self.group_widgets)
        heights = [g.sizeHint().height() for g in self.group_widgets]
        wide = self.row.direction() == QBoxLayout.LeftToRight
        return QSize(width, max(heights) if wide else sum(heights) + self.row.spacing())

    def sizeHint(self):
        wide = self.row.direction() == QBoxLayout.LeftToRight
        if wide:
            return QSize(
                self._wide_width(),
                max(g.sizeHint().height() for g in self.group_widgets),
            )
        return self.minimumSizeHint()

    def resizeEvent(self, event):
        wide = event.size().width() >= self._wide_width()
        direction = QBoxLayout.LeftToRight if wide else QBoxLayout.TopToBottom
        if self.row.direction() != direction:
            self.row.setDirection(direction)
            for line in self.separators:
                line.setVisible(wide)
            self.updateGeometry()
        super().resizeEvent(event)

    def _sync(self, index):
        page = self.tabs.widget(index)
        for key, p in self.pages.items():
            if p is page:
                self.buttons[key].setChecked(True)

    def key_of(self, page):
        return next((k for k, p in self.pages.items() if p is page), None)

    def set_status(self, key, status, detail=''):
        """Show ✓ / ⚠ / ○ / – / ✕ before a step label; None removes the mark."""
        if key not in self.buttons:
            return
        self.statuses[key] = status
        b = self.buttons[key]
        label = self.labels[key]
        if status is None:
            b.setText(label)
            b.setStyleSheet('')
        else:
            b.setText(f'{SYMBOLS[status]}  {label}')
            b.setStyleSheet(f'QToolButton#step:!checked {{ color: {status_color(status)}; }}')
        base = b.toolTip().split('\n\n')[0]
        b.setToolTip(base + (f'\n\n{detail}' if detail else ''))
