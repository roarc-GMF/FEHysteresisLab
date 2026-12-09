"""Session log in the user's application-data folder, and a diagnostic report for bug reports."""

import logging
import logging.handlers
import platform
import sys
import traceback
from pathlib import Path

LOGGER_NAME = 'fehysteresislab'
log = logging.getLogger(LOGGER_NAME)
_log_file = None


def log_folder():
    from PySide6.QtCore import QStandardPaths

    base = QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation)
    return Path(base or Path.home() / '.fehysteresislab') / 'logs'


def setup_logging():
    """Rotating log file (3 × 1 MB). Safe to call more than once."""
    global _log_file
    if _log_file is not None:
        return _log_file
    folder = log_folder()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        _log_file = folder / 'fehysteresislab.log'
        handler = logging.handlers.RotatingFileHandler(
            _log_file, maxBytes=1_000_000, backupCount=3, encoding='utf-8'
        )
    except OSError:
        _log_file = None
        return None
    handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    from . import APP_NAME, __version__

    log.info(
        '%s %s started on %s, Python %s',
        APP_NAME,
        __version__,
        platform.platform(),
        platform.python_version(),
    )
    return _log_file


def log_file():
    return _log_file


def log_error(text):
    """Log a user-facing error; inside an `except` block the traceback is logged too."""
    exc = sys.exc_info()
    if exc[0] is not None:
        log.error('%s\n%s', text, ''.join(traceback.format_exception(*exc)))
    else:
        log.error('%s', text)


def install_excepthook(show):
    """Log uncaught exceptions (e.g. in Qt slots) and show them instead of failing silently."""

    def hook(kind, value, tb):
        log.error(
            'Uncaught exception\n%s',
            ''.join(traceback.format_exception(kind, value, tb)),
        )
        try:
            show(f'Unexpected error: {value}')
        except Exception:
            pass

    sys.excepthook = hook


def diagnostic_report(lines=200):
    from importlib.metadata import PackageNotFoundError, version

    from . import APP_NAME, __version__

    packages = []
    for name in (
        'numpy',
        'pandas',
        'scipy',
        'matplotlib',
        'PySide6-Essentials',
        'shiboken6',
    ):
        try:
            packages.append(f'{name} {version(name)}')
        except PackageNotFoundError:
            packages.append(f'{name} (not found)')
    text = [
        f'{APP_NAME} {__version__}',
        f'Python {platform.python_version()} ({sys.executable})',
        f'Platform {platform.platform()}',
        'Packages: ' + ', '.join(packages),
        f'Log file: {_log_file or "not available"}',
        '',
    ]
    if _log_file and Path(_log_file).is_file():
        tail = Path(_log_file).read_text(encoding='utf-8', errors='replace').splitlines()[-lines:]
        text.append('Last log lines:')
        text.extend(tail)
    return '\n'.join(text)
