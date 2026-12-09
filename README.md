# FEHysteresisLab 1.0.0

[![DOI](https://zenodo.org/badge/github/1489205046.svg)](https://doi.org/10.5281/zenodo.24990347)

FEHysteresisLab is an open-source desktop application written in Python (PySide6) for the analysis of ferroelectric polarization–field (P–E) and current density–field (J–E) hysteresis loops. It extracts single-period loops from time-domain records, computes the switching current by numerical differentiation, separates conductive, dielectric and offset background contributions, fits switching-current peaks with uncertainty estimates, and derives remanent polarization, coercive field, switched charge, energy density and efficiency. A guided review workflow, saved projects and series comparison against frequency, voltage, cycling or user-defined markers support reproducible analysis of large measurement sets. Developed at the Grupo de Materiais Ferroicos, Universidade Federal de São Carlos (UFSCar), Brazil.

1. Install 64-bit Python 3.12 or 3.13 (3.10–3.14 work) and open the FEHysteresisLab folder in VS Code.
2. In the VS Code terminal, run `python install_environment.py` once. On Windows, use `py -3.12` in place of `python` if needed.
3. Run `python run.py` to start FEHysteresisLab.
4. Choose **Project → Open synthetic reference cases**, or use **Project → Import files / ZIP…** (or drop files on the window) to analyse your own measurements.
5. Follow the [user and numerical reference](docs/HysteresisLab_Reference.pdf) to reproduce an example or look up a formula. **Help → User guide** (F1) opens the guides on input format, exported tables and physical parameters.

`python run.py --check` checks the dependencies, recovers the RC reference and renders the interface.

## Troubleshooting on Windows

`DLL load failed while importing QtCore` means that Qt could not load its libraries. Run `python install_environment.py` again: it checks that Qt loads. If it still fails, install the latest Microsoft Visual C++ Redistributable (x64), https://aka.ms/vc14/vc_redist.x64.exe, restart and run the installer again. Qt 6.9 and newer need Windows 10 version 1809 or later; the default environment uses PySide6 6.8.3. 
