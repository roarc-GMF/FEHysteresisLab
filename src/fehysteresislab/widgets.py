"""Small shared widgets."""

from PySide6.QtWidgets import (
    QTableWidget,
    QPushButton,
    QDoubleSpinBox,
    QSpinBox,
    QComboBox,
    QWidget,
    QVBoxLayout,
)
from matplotlib.figure import Figure
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from .figure_export_gui import PublicationToolbar

from .export_schema import english_column


class ColumnTable(QTableWidget):
    """Table whose header labels are shown with their public (exported) column names."""

    def setHorizontalHeaderLabels(self, labels):
        super().setHorizontalHeaderLabels([english_column(v) for v in labels])


def button(text, slot):
    b = QPushButton(text)
    b.clicked.connect(slot)
    return b


def spin(value=0, minimum=-10000000000.0, maximum=10000000000.0, decimals=7):
    w = QDoubleSpinBox()
    w.setDecimals(decimals)
    w.setRange(minimum, maximum)
    w.setValue(value)
    w.setMinimumWidth(65)
    w.setMaximumWidth(140)
    w.setKeyboardTracking(False)
    w.setSingleStep(max(abs(value) * 0.02, 1e-06))
    return w


def integer(value=30, minimum=1, maximum=50000):
    w = QSpinBox()
    w.setRange(minimum, maximum)
    w.setValue(value)
    w.setKeyboardTracking(False)
    return w


def current_scale_control(slot):
    w = QComboBox()
    w.addItem('J (µA/cm²)', False)
    w.addItem('J/f (µC/cm²)', True)
    w.setToolTip(
        'Scales the plot, including models and residuals, using f = 1/T of the analyzed period. Fits and integrated charges are unchanged.'
    )
    w.currentIndexChanged.connect(slot)
    return w


# Fixed on-screen DPI: a user matplotlibrc (e.g. figure.dpi = 200) must not enlarge GUI fonts.
# Exported figures use their own DPI from the figure editor.
SCREEN_DPI = 100


class Plot(QWidget):
    def __init__(self, square=False):
        super().__init__()
        self.square = square
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.figure = Figure(
            figsize=(7, 7) if square else (9, 5),
            dpi=SCREEN_DPI,
            layout='constrained',
            facecolor='white',
        )
        self.canvas = FigureCanvasQTAgg(self.figure)
        self.toolbar = PublicationToolbar(self.canvas, self)
        layout.addWidget(self.toolbar)
        layout.addWidget(self.canvas, 1)

    def axes(self, n=1):
        self.figure.clear()
        axs = self.figure.subplots(1, n, squeeze=False)[0]
        if self.square:
            for ax in axs:
                ax.set_box_aspect(1)
        return axs[0] if n == 1 else axs

    def draw(self):
        self.canvas.draw_idle()
