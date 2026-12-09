# FEHysteresisLab 1.0

1. Install 64-bit Python 3.12 or 3.13 (3.10–3.14 work) and open the FEHysteresisLab folder in VS Code.
2. In the VS Code terminal, run `python install_environment.py` once. On Windows, use `py -3.12` in place of `python` if needed.
3. Run `python run.py` to start FEHysteresisLab.
4. Choose **Project → Open synthetic reference cases**, or use **Project → Import files / ZIP…** (or drop files on the window) to analyse your own measurements.
5. Follow the [user and numerical reference](docs/HysteresisLab_Reference.pdf) to reproduce an example or look up a formula. **Help → User guide** (F1) opens the guides on input format, exported tables and physical parameters.

`python run.py --check` checks the dependencies, recovers the RC reference and renders the interface.

## Troubleshooting on Windows

`DLL load failed while importing QtCore` means that Qt could not load its libraries. Run `python install_environment.py` again: it checks that Qt loads. If it still fails, install the latest Microsoft Visual C++ Redistributable (x64), https://aka.ms/vc14/vc_redist.x64.exe, restart and run the installer again. Qt 6.9 and newer need Windows 10 version 1809 or later; the default environment uses PySide6 6.8.3. 
