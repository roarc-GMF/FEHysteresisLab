"""Dark and light application themes with explicit contrast, independent of the native palette.

The plot area stays white in both themes so that curves and exported figures look the same.
Apply before building controls and Matplotlib toolbars.
"""

from pathlib import Path
from string import Template
from tempfile import TemporaryDirectory

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

THEMES = {
    'dark': dict(
        text='#edf3fa',
        window='#141f30',
        panel='#19273a',
        bar='#1c2a3e',
        base='#0d1727',
        view='#0f1b2d',
        alt='#1c2b40',
        button='#2c405a',
        button_text='#f4f8fc',
        hover='#365675',
        accent='#245f8c',
        accent_text='#ffffff',
        focus='#7dd3fc',
        pressed_border='#b6e6ff',
        border='#526b86',
        input_border='#7187a1',
        button_border='#728ba7',
        disabled='#a3b1c3',
        disabled_bg='#202e41',
        disabled_border='#455a73',
        tip='#bac9da',
        group_title='#d4e9fb',
        tab='#203149',
        tab_text='#dce6f1',
        tab_selected='#294d70',
        header='#2c405a',
        grid='#445b76',
        menu_border='#425873',
        separator='#526882',
        tooltip='#28425f',
        tooltip_border='#91b3d2',
        scroll='#142237',
        handle='#728ba7',
        handle_hover='#9bc5e8',
        chunk='#256d96',
        popup='#17253a',
        status_text='#dce7f4',
        link='#7dd3fc',
        link_visited='#c4b5fd',
        placeholder='#afbdd0',
        bright='#ffb4b4',
        light='#728ba7',
        midlight='#526b86',
        mid='#425873',
        dark='#0a111d',
        shadow='#050a12',
        step_group='#9fb4cc',
    ),
    'light': dict(
        text='#14202e',
        window='#eef2f6',
        panel='#f7f9fb',
        bar='#e3e9f0',
        base='#ffffff',
        view='#ffffff',
        alt='#f1f5f9',
        button='#ffffff',
        button_text='#14202e',
        hover='#e2ecf6',
        accent='#1d5f91',
        accent_text='#ffffff',
        focus='#1d72b8',
        pressed_border='#0f4c75',
        border='#b7c3d0',
        input_border='#9aa9b9',
        button_border='#9aa9b9',
        disabled='#7b8794',
        disabled_bg='#e9edf1',
        disabled_border='#c8d1da',
        tip='#4b5b6b',
        group_title='#1d3d5c',
        tab='#e3e9f0',
        tab_text='#2b3a4a',
        tab_selected='#ffffff',
        header='#e3e9f0',
        grid='#d5dde5',
        menu_border='#c8d1da',
        separator='#c8d1da',
        tooltip='#ffffff',
        tooltip_border='#9aa9b9',
        scroll='#eef2f6',
        handle='#a9b6c4',
        handle_hover='#7b8ea3',
        chunk='#1d72b8',
        popup='#ffffff',
        status_text='#2b3a4a',
        link='#1d5f91',
        link_visited='#6b46c1',
        placeholder='#7b8794',
        bright='#b91c1c',
        light='#ffffff',
        midlight='#e3e9f0',
        mid='#b7c3d0',
        dark='#8795a3',
        shadow='#5b6773',
        step_group='#4b5b6b',
    ),
}

STYLESHEET = Template("""
QWidget {
    color: $text; background-color: $window;
    font-family: 'Segoe UI', 'DejaVu Sans', sans-serif; font-size: 10pt;
    selection-color: $accent_text; selection-background-color: $accent;
}
QMainWindow, QDialog { background-color: $window; color: $text; }
QLabel { background-color: transparent; color: $text; }
QLabel#tip { color: $tip; font-size: 9pt; }
QLabel#stepGroup { color: $step_group; font-size: 8pt; font-weight: 700; letter-spacing: 1px; }
QLabel#stat { color: $focus; font-size: 16pt; font-weight: 600; }
QWidget:disabled, QLabel:disabled { color: $disabled; }
QMenuBar, QMenu, QToolBar { background-color: $bar; color: $text; border: 1px solid $menu_border; }
QMenuBar::item { background-color: transparent; color: $text; padding: 5px 9px; }
QMenuBar::item:selected, QMenu::item:selected { background-color: $accent; color: $accent_text; }
QMenu::item { background-color: transparent; color: $text; padding: 6px 23px; }
QMenu::item:disabled { color: $disabled; }
QMenu::separator { height: 1px; background-color: $separator; margin: 4px 8px; }
QPushButton, QToolButton {
    color: $button_text; background-color: $button;
    border: 1px solid $button_border; border-radius: 4px; padding: 7px 11px;
}
QPushButton:hover, QToolButton:hover { background-color: $hover; border-color: $focus; }
QPushButton:pressed, QToolButton:pressed, QToolButton:checked {
    color: $accent_text; background-color: $accent; border-color: $pressed_border;
}
QPushButton:focus, QToolButton:focus { border: 2px solid $focus; }
QPushButton:disabled, QToolButton:disabled {
    color: $disabled; background-color: $disabled_bg; border-color: $disabled_border;
}
QPushButton#primary { color: $accent_text; background-color: $accent; font-weight: 600; }
QToolButton#step { padding: 6px 10px; border-radius: 0; margin-right: 1px; }
QToolButton#step:checked { font-weight: 600; border-bottom: 3px solid $focus; }
QToolButton#notesToggle { border: none; background-color: transparent; padding: 3px 4px; text-align: left; }
QToolButton#notesToggle:hover { background-color: $hover; }
QLineEdit, QAbstractSpinBox, QComboBox, QPlainTextEdit, QTextEdit, QTextBrowser {
    color: $text; background-color: $base; border: 1px solid $input_border; border-radius: 3px;
    selection-color: $accent_text; selection-background-color: $accent;
}
QLineEdit, QAbstractSpinBox, QComboBox { padding: 3px 6px; min-height: 21px; }
QLineEdit:focus, QAbstractSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus, QTextEdit:focus {
    border: 1px solid $focus;
}
QLineEdit:disabled, QAbstractSpinBox:disabled, QComboBox:disabled {
    color: $disabled; background-color: $disabled_bg; border-color: $disabled_border;
}
QComboBox QAbstractItemView {
    color: $text; background-color: $popup; border: 1px solid $input_border;
    selection-color: $accent_text; selection-background-color: $accent;
}
QCheckBox, QRadioButton { color: $text; background-color: transparent; spacing: 7px; }
QCheckBox:disabled, QRadioButton:disabled { color: $disabled; }
QCheckBox::indicator, QRadioButton::indicator { width: 16px; height: 16px; }
QTabWidget::pane { background-color: $panel; border: 1px solid $border; }
QTabBar::tab {
    color: $tab_text; background-color: $tab; border: 1px solid $border; padding: 8px 10px; margin-right: 2px;
}
QTabBar::tab:selected { color: $text; background-color: $tab_selected; border-bottom: 3px solid $focus; }
QTabBar::tab:hover { background-color: $hover; }
QTreeView, QListView, QTableView {
    color: $text; background-color: $view; alternate-background-color: $alt;
    border: 1px solid $border; gridline-color: $grid;
    selection-color: $accent_text; selection-background-color: $accent;
}
QAbstractItemView::item:selected { color: $accent_text; background-color: $accent; }
QAbstractItemView::item:hover { background-color: $hover; }
QHeaderView::section, QTableCornerButton::section {
    color: $text; background-color: $header; border: 1px solid $border; padding: 5px; font-weight: 600;
}
QGroupBox {
    color: $text; background-color: $panel; border: 1px solid $border;
    border-radius: 5px; margin-top: 12px; padding: 10px 8px 8px;
}
QGroupBox::title { color: $group_title; subcontrol-origin: margin; left: 10px; padding: 0 5px; }
QSplitter::handle { background-color: $border; }
QStatusBar { color: $status_text; background-color: $bar; border-top: 1px solid $border; }
QStatusBar QLabel { color: $status_text; background-color: transparent; }
QStatusBar::item { border: none; }
QToolTip { color: $text; background-color: $tooltip; border: 1px solid $tooltip_border; padding: 5px; }
QProgressBar {
    color: $text; background-color: $base; border: 1px solid $input_border; border-radius: 3px;
    text-align: center;
}
QProgressBar::chunk { background-color: $chunk; }
QScrollBar:vertical { background-color: $scroll; width: 13px; margin: 0; }
QScrollBar:horizontal { background-color: $scroll; height: 13px; margin: 0; }
QScrollBar::handle { background-color: $handle; border-radius: 4px; min-height: 24px; min-width: 24px; }
QScrollBar::handle:hover { background-color: $handle_hover; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background-color: $scroll; }
QScrollArea { border: none; }
""")

# Kept for compatibility with code that imported the original constant.
DARK_STYLESHEET = STYLESHEET.substitute(THEMES['dark'])

_ICON_DIRECTORY = None
_ICON_STYLES = {}
CURRENT_THEME = 'dark'


def _control_icons(name):
    """Small SVG glyphs for arrows and check boxes, written to a temporary folder."""
    global _ICON_DIRECTORY
    if name in _ICON_STYLES:
        return _ICON_STYLES[name]
    t = THEMES[name]
    if _ICON_DIRECTORY is None:
        _ICON_DIRECTORY = TemporaryDirectory(prefix='fehysteresislab_theme_')
    root = Path(_ICON_DIRECTORY.name) / name
    root.mkdir(exist_ok=True)
    arrow = t['text']
    box_border = '#b6cadf' if name == 'dark' else '#6b7b8c'
    drawings = {
        'up': f'<path fill="{arrow}" d="M3 10 L8 5 L13 10 Z"/>',
        'down': f'<path fill="{arrow}" d="M3 6 L8 11 L13 6 Z"/>',
        'unchecked': f'<rect x="1" y="1" width="14" height="14" rx="2" fill="{t["base"]}" '
        f'stroke="{box_border}" stroke-width="1.5"/>',
        'checked': f'<rect x="1" y="1" width="14" height="14" rx="2" fill="{t["accent"]}" stroke="{t["focus"]}" '
        'stroke-width="1.5"/><path d="M4 8 L7 11 L12 5" fill="none" stroke="#ffffff" stroke-width="2" '
        'stroke-linecap="round" stroke-linejoin="round"/>',
        'partial': f'<rect x="1" y="1" width="14" height="14" rx="2" fill="{t["accent"]}" stroke="{t["focus"]}" '
        'stroke-width="1.5"/><path d="M4 8 H12" stroke="#ffffff" stroke-width="2" stroke-linecap="round"/>',
    }
    urls = {}
    for key, body in drawings.items():
        path = root / (key + '.svg')
        path.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 16 16">'
            + body
            + '</svg>',
            encoding='utf-8',
        )
        urls[key] = path.as_posix()
    css = f"""
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{
    background-color: {t['button']}; border: 1px solid {t['button_border']}; width: 17px;
}}
QAbstractSpinBox::up-arrow {{ image: url("{urls['up']}"); width: 12px; height: 12px; }}
QAbstractSpinBox::down-arrow {{ image: url("{urls['down']}"); width: 12px; height: 12px; }}
QComboBox::drop-down {{ background-color: {t['button']}; border-left: 1px solid {t['button_border']}; width: 19px; }}
QComboBox::down-arrow {{ image: url("{urls['down']}"); width: 12px; height: 12px; }}
"""
    # QGroupBox is included so that checkable group boxes show a visible box.
    for selector in ['QCheckBox', 'QGroupBox', 'QTreeView', 'QListView', 'QTableView']:
        css += f"""
{selector}::indicator {{ width: 16px; height: 16px; }}
{selector}::indicator:unchecked {{ image: url("{urls['unchecked']}"); }}
{selector}::indicator:checked {{ image: url("{urls['checked']}"); }}
{selector}::indicator:indeterminate {{ image: url("{urls['partial']}"); }}
"""
    _ICON_STYLES[name] = css
    return css


def install_theme(name='dark', app=None):
    """Apply the 'dark' or 'light' theme to the whole application."""
    global CURRENT_THEME
    app = app or QApplication.instance()
    if app is None:
        return
    name = name if name in THEMES else 'dark'
    t = THEMES[name]
    app.setStyle('Fusion')
    palette = QPalette()
    roles = {
        QPalette.ColorRole.Window: t['window'],
        QPalette.ColorRole.WindowText: t['text'],
        QPalette.ColorRole.Base: t['view'],
        QPalette.ColorRole.AlternateBase: t['alt'],
        QPalette.ColorRole.Text: t['text'],
        QPalette.ColorRole.Button: t['button'],
        QPalette.ColorRole.ButtonText: t['button_text'],
        QPalette.ColorRole.Highlight: t['accent'],
        QPalette.ColorRole.HighlightedText: t['accent_text'],
        QPalette.ColorRole.ToolTipBase: t['tooltip'],
        QPalette.ColorRole.ToolTipText: t['text'],
        QPalette.ColorRole.Link: t['link'],
        QPalette.ColorRole.LinkVisited: t['link_visited'],
        QPalette.ColorRole.BrightText: t['bright'],
        QPalette.ColorRole.PlaceholderText: t['placeholder'],
        QPalette.ColorRole.Light: t['light'],
        QPalette.ColorRole.Midlight: t['midlight'],
        QPalette.ColorRole.Mid: t['mid'],
        QPalette.ColorRole.Dark: t['dark'],
        QPalette.ColorRole.Shadow: t['shadow'],
    }
    for group in [
        QPalette.ColorGroup.Active,
        QPalette.ColorGroup.Inactive,
        QPalette.ColorGroup.Disabled,
    ]:
        for role, color in roles.items():
            palette.setColor(group, role, QColor(color))
    for role in [
        QPalette.ColorRole.WindowText,
        QPalette.ColorRole.Text,
        QPalette.ColorRole.ButtonText,
    ]:
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(t['disabled']))
    palette.setColor(
        QPalette.ColorGroup.Disabled,
        QPalette.ColorRole.Button,
        QColor(t['disabled_bg']),
    )
    app.setPalette(palette)
    app.setStyleSheet(STYLESHEET.substitute(t) + _control_icons(name))
    CURRENT_THEME = name


def install_dark_theme(app=None):
    """Compatibility wrapper for the original dark theme."""
    install_theme('dark', app)
