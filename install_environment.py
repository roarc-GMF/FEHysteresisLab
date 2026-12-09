#!/usr/bin/env python3
"""Create a local environment: python install_environment.py."""

from pathlib import Path
from datetime import datetime
import os, platform, subprocess, sys

QT_CHECK = 'from PySide6 import QtCore, QtGui, QtWidgets; print("Qt", QtCore.qVersion())'
# Tried in order when the pinned Qt (requirements.txt) cannot be loaded here.
QT_FALLBACKS = [] if sys.version_info[:2] < (3, 14) else ['6.10.3']


def qt_loads(python, env):
    result = subprocess.run([str(python), '-c', QT_CHECK], env=env, capture_output=True, text=True)
    output = (result.stdout + result.stderr).strip()
    return result.returncode == 0, output.splitlines()[-1] if output else ''


def windows_report():
    if os.name != 'nt':
        return ''
    build = sys.getwindowsversion().build
    lines = [f'Windows build {build} ({platform.platform()})']
    if build < 17763:
        lines.append('Qt 6.9 and newer need Windows 10 version 1809 (build 17763) or later.')
    return '\n'.join(lines)


def main():
    root = Path(__file__).resolve().parent
    if not (3, 10) <= sys.version_info[:2] < (3, 15) or platform.architecture()[0] != '64bit':
        print('Use 64-bit CPython 3.10–3.14 (3.12 or 3.13 recommended).', file=sys.stderr)
        return 1
    env = os.environ.copy()
    for key in (
        'PYTHONHOME',
        'PYTHONPATH',
        'QT_PLUGIN_PATH',
        'QT_QPA_PLATFORM_PLUGIN_PATH',
        'QML2_IMPORT_PATH',
        'QML_IMPORT_PATH',
    ):
        env.pop(key, None)
    target = root / '.venv'
    if target.exists():
        backup = root / '.environments' / datetime.now().strftime('backup_%Y%m%d_%H%M%S_%f')
        backup.parent.mkdir(exist_ok=True)
        target.rename(backup)
        print(f'Previous environment preserved at {backup}')
    try:
        subprocess.run([sys.executable, '-m', 'venv', str(target)], env=env, check=True)
        python = target / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
        subprocess.run(
            [str(python), '-m', 'pip', 'install', '--upgrade', 'pip'],
            env=env,
            check=True,
        )
        subprocess.run(
            [
                str(python),
                '-m',
                'pip',
                'install',
                '-r',
                str(root / 'requirements.txt'),
            ],
            env=env,
            check=True,
        )
        ok, detail = qt_loads(python, env)
        for version in QT_FALLBACKS:
            if ok:
                break
            print(f'Qt could not be loaded ({detail}). Trying PySide6 {version}…')
            pins = [f'PySide6-Essentials=={version}', f'shiboken6=={version}']
            installed = subprocess.run([str(python), '-m', 'pip', 'install', *pins], env=env)
            if installed.returncode == 0:
                ok, detail = qt_loads(python, env)
        if not ok:
            print(
                f'Qt still cannot be loaded: {detail}\n{windows_report()}\n'
                'Install the latest Microsoft Visual C++ Redistributable (x64): '
                'https://aka.ms/vc14/vc_redist.x64.exe, restart, and run this installer again. '
                'If Windows is older than Windows 10 version 1809, update Windows. See README.md.',
                file=sys.stderr,
            )
            return 1
        print(detail)
        subprocess.run([str(python), '-m', 'pip', 'check'], env=env, check=True)
        subprocess.run([str(python), str(root / 'src' / 'cli.py'), '--check'], env=env, check=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        print(
            f'Environment setup failed: {exc}. See README.md.',
            file=sys.stderr,
        )
        return 1
    print('Environment ready. Start with: python run.py')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
