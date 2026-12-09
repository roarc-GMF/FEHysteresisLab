"""Per-user preferences kept between sessions (recent projects, folders, window layout, theme)."""

from pathlib import Path

from PySide6.QtCore import QSettings

ORGANIZATION = 'FEHysteresisLab'
APPLICATION = 'FEHysteresisLab'
MAX_RECENT = 8


def app_settings():
    # An INI file in the user's configuration folder on every platform (also on Windows,
    # instead of the registry), so that QSettings.setPath can redirect it, e.g. in tests.
    return QSettings(QSettings.IniFormat, QSettings.UserScope, ORGANIZATION, APPLICATION)


def _as_list(value):
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value else []
    return [str(v) for v in value]


def recent_projects():
    """Existing recent project files, most recent first."""
    return [p for p in _as_list(app_settings().value('recent_projects')) if Path(p).is_file()]


def add_recent_project(path):
    path = str(Path(path).resolve())
    items = [p for p in recent_projects() if p != path]
    app_settings().setValue('recent_projects', [path] + items[: MAX_RECENT - 1])


def clear_recent_projects():
    app_settings().setValue('recent_projects', [])


def last_folder(kind='data'):
    value = app_settings().value(f'last_folder/{kind}', '')
    return value if value and Path(value).is_dir() else ''


def remember_folder(path, kind='data'):
    path = Path(path)
    folder = path if path.is_dir() else path.parent
    if folder.is_dir():
        app_settings().setValue(f'last_folder/{kind}', str(folder))


def value(key, default=None):
    return app_settings().value(key, default)


def set_value(key, data):
    app_settings().setValue(key, data)
