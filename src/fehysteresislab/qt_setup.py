"""Qt preparation without importing NumPy or Qt; also used by the isolated diagnostics."""

import importlib.util
import os
from pathlib import Path

_DLL_HANDLES = []


def prepare_qt():
    os.environ['QT_API'] = 'pyside6'
    if os.name == 'nt':
        # Own taskbar identity, so Windows shows the FEHysteresisLab icon instead of Python's.
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('UFSCar.FEHysteresisLab.1')
        except (AttributeError, OSError):
            pass
        for key in [
            'QT_PLUGIN_PATH',
            'QT_QPA_PLATFORM_PLUGIN_PATH',
            'QML2_IMPORT_PATH',
            'QML_IMPORT_PATH',
        ]:
            os.environ.pop(key, None)
        spec = importlib.util.find_spec('PySide6')
        if spec and spec.submodule_search_locations and hasattr(os, 'add_dll_directory'):
            root = Path(next(iter(spec.submodule_search_locations)))
            for path in [root, root / 'Qt' / 'bin']:
                if path.is_dir():
                    _DLL_HANDLES.append(os.add_dll_directory(str(path)))


def dependency_error(exc):
    """Message for a failed import, with the details that identify Qt DLL problems on Windows."""
    import platform
    import sys
    from importlib.metadata import PackageNotFoundError, version

    try:
        qt = version('PySide6-Essentials')
    except PackageNotFoundError:
        qt = 'not installed'
    lines = [
        f'Missing dependency: {exc}',
        '',
        f'Python {platform.python_version()} at {sys.executable}; PySide6-Essentials {qt}.',
    ]
    if os.name == 'nt':
        build = sys.getwindowsversion().build
        lines.append(f'Windows build {build}.')
        if 'DLL load failed' in str(exc):
            lines += [
                '',
                'Qt could not load its libraries. Usually one of these fixes it:',
                '  1. Run "python install_environment.py" again: it tests Qt and installs a compatible version.',
                '  2. Install the latest Microsoft Visual C++ Redistributable (x64), restart Windows:',
                '     https://aka.ms/vc14/vc_redist.x64.exe',
                '  3. Qt 6.9 and newer need Windows 10 version 1809 (build 17763) or later'
                + (' — this computer is older.' if build < 17763 else '.'),
                'Do not copy individual DLL files between folders.',
            ]
    lines += [
        '',
        'Install or repair the environment: python install_environment.py',
        'Then start: python run.py',
    ]
    return '\n'.join(lines)
