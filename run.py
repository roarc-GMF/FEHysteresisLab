#!/usr/bin/env python3
"""Launch with the isolated environment when installed."""

from pathlib import Path
import os, subprocess, sys


def main():
    root = Path(__file__).resolve().parent
    python = root / '.venv' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    if not python.is_file():
        python = Path(sys.executable)
    env = os.environ.copy()
    for name in (
        'PYTHONHOME',
        'QT_PLUGIN_PATH',
        'QT_QPA_PLATFORM_PLUGIN_PATH',
        'QML2_IMPORT_PATH',
        'QML_IMPORT_PATH',
    ):
        env.pop(name, None)
    env['QT_API'] = 'pyside6'
    env['PYTHONUTF8'] = '1'
    return subprocess.call([str(python), str(root / 'src' / 'cli.py'), *sys.argv[1:]], cwd=root, env=env)


if __name__ == '__main__':
    raise SystemExit(main())
