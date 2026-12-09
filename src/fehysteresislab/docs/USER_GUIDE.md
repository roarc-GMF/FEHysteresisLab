# FEHysteresisLab 1.0

Analyze ferroelectric hysteresis (P–E) and current-density (J–E) curves through an
auditable, per-file workflow. Launch with `python run.py`; install the isolated
environment first with `python install_environment.py`. Run `python run.py --check`
for the test suite.

1. Import the data described in [Input format](IMPORT_FORMAT.md): **Import folder**,
   **Project → Import files / ZIP**, or drop files, folders or ZIP archives on the
   window. Three-column files use time, electric field and charge density D (≈ P) in
   order. For additional columns, choose these quantities from a preview. Enter the
   geometry and input multipliers; files that declare `area` and `thickness`
   markers can use their own geometry. **Project → Open synthetic reference cases** opens
   the synthetic examples (`examples/reference_cases`). The measured PMN–PT series in
   `examples/real_examples` is opened with **Project → Open project…** or imported from
   its `raw_data` folder.
2. **Period**: review the time record and select one complete measured period. Confirm it.
3. **P–E fits**: review and apply the fit regions. Pr comes from a branch intercept; Ec
   from a fitted zero crossing. Psat is an extrapolated high-field tail intercept, not
   a direct measurement of intrinsic spontaneous polarization.
4. **J–E background**: fit background terms outside the switching regions. Standard
   branch lines, a joint σ/ε/J₀ model and optional advanced backgrounds are available.
5. **Peak fitting** (optional): fit one or more symmetric or asymmetric pseudo-Voigt
   peaks per branch. Components are fitted simultaneously in a common region.
6. **Contributions** and **Diagnostics**: inspect residuals, contributions, time
   integrals, reconstructed loops, closure and warnings.
7. **Curves** and **Parameters**: compare the checked files against field, frequency,
   accumulated cycles or any explicit numeric marker.
8. **Validate and approve** each file, then **Export** tables or figures. Batch fitting
   is documented in [Fitting a group](BATCH_FITTING.md).

## Working in the interface

- **Steps.** The bar above the plots groups the steps of the *current file* (Period to
  Diagnostics) and the views of *all checked files* (Curves, Parameters, Export). Each
  step of the current file shows its state: ✓ done, ⚠ needs attention (hover for the
  reason), ○ pending, – optional and not used, ✕ file unavailable.
- **File list.** Click a file to open it; check it to include it in comparisons and
  exports. The Stage column summarizes each file (new, pending, ready, check fits,
  warnings, approved, changed); hover over it for the details.
- **Removing files.** Highlight files or folders (Ctrl+click selects several) and use
  **Remove…**, the Del key while the list has focus, or the right-click menu. Only the
  project entries and their review settings are removed; files on disk are never
  deleted. **Edit → Undo** restores them.
- **Undo and redo.** Ctrl+Z / Ctrl+Shift+Z undo period confirmations, region and
  setting edits of a file, and file removals. Quick successive edits of one control
  share one step.
- **Keyboard.** Ctrl+Enter validates and approves; Alt+← / Alt+→ open the previous and
  next file; Ctrl+1…9 jump to a step; F1 opens this guide. The full list is in
  **Help → User guide → Keyboard shortcuts**.
- **Preferences** kept between sessions: recent projects (**Project → Open recent**),
  the last folders used, window size and layout, the theme (**View → Theme**, dark or
  light) and whether the notes panel is open.
- **Notes.** The panel at the bottom keeps free-text notes per file; it can be
  collapsed and shows the first line when closed.
- **Problems.** Errors are written to a log file. **Help → Copy diagnostic report**
  copies the versions and the last log lines for a bug report; **Help → Open log
  folder** shows the file.

## Quantities and interpretation

Plots use s, kV/cm, µC/cm² and µA/cm². The supplied column is the measured charge
density D (≈ P for a ferroelectric with negligible linear contribution); plots and
model arrays keep the symbol D, and exported parameters use P names (Pr, Psat, Pmax).
J is dD/dt. Changing geometry does not rescale imported E or D.

For a joint background, J = σE + ε0 εr dE/dt + J0 in consistent SI units.
Effective capacitance uses the manually supplied A/d. Independent advanced
backgrounds identify total background only, not separate conduction and
permittivity. Shared models assume a memoryless background between branches.
Model parameters alone do not identify a transport mechanism.

Peak charge is the temporal integral of J, not the unconverted J–E area.
Models extend to measured branch field extrema. Extrapolation outside the fit
region is flagged. A stable sum can coexist with unresolved individual
components; individual charges are then unavailable. η_L is a Lorentzian height
fraction, not a physical phase fraction. AICc/BIC comparisons are nominal when
differentiation or filtering correlates noise. The component number is selected
by the user; physical assignments require independent evidence.

Time integrals retain nonclosure. The signed measured work and the geometric
closing-segment correction are separate calculations. Apparent cycle dissipation
uses the geometrically closed area only when closure tests pass. It is not a
substitute for demonstrating periodic steady state. The energy-storage efficiency
η = W_recoverable / W_charging uses the same apparent integrals, per branch and from
the mean energies; it is unavailable when either energy is. Energy estimates and fit
standard errors do not include all instrument, geometry, calibration or model
selection uncertainties. ROI sensitivity is a diagnostic, not a confidence
interval. J/f and smoothing in the Curves tab change display only.

## Figures and exports

Use each plot's **Edit / export figure** button or toolbar save action. The same
editor controls physical dimensions, DPI, axes, fonts, lines, symbols, palette
and legend position. Legends start outside the axes; the export editor can move
them inside. Palettes can be applied repeatedly. User labels, annotations,
sample names and notes are preserved verbatim. On-screen plots use a fixed
resolution, so a personal Matplotlib configuration does not change the interface;
exported figures use the DPI chosen in the editor.

PNG/TIFF use the chosen DPI; PDF/SVG retain vectors and editable text. Save .hlab
to retain data, geometry, multipliers, markers, fit regions and figure profiles.
Table headers, generated diagnostics and filenames are in English. Tables use
standard quoted TSV fields, preserving colors and other strings containing #
when loaded with a standard CSV/TSV reader. Stable internal project identifiers
remain compatible with the existing model code; public table names are defined in
`src/fehysteresislab/export_schema.py`.

Dependency tables contain only the selected axis, physical values from the
chosen parameter family and adjacent standard errors. One text file is written
per dependency, series and family. **Preview files** lists them before writing;
dependency axes without values in any checked file are disabled, and existing files
are replaced only after confirmation. Unselected markers, filenames, identifiers,
folder paths, approval flags and fit configuration are omitted. The combined
summary and peak/background diagnostics are optional and off by default.
See [Exported tables](EXPORT_FORMAT.md) for the table layout and export options.

This edition contains P–E and J–E processing. Harmonic analysis is excluded.
