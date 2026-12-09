# Input format — FEHysteresisLab 1.0

The canonical format has three numeric columns, in this order:

| Column | Quantity | Target input unit (after its multiplier) | Plot unit |
| --- | --- | --- | --- |
| 1 | Time | s | s |
| 2 | Electric field | V/m | kV/cm |
| 3 | Charge density D ≈ P (measured charge per area) | C/m² | µC/cm² |

Use UTF-8 and tab, space, comma or semicolon separators. Numbers use a decimal point
by default; a decimal comma can be chosen in Import settings (see below).
At least 80 finite points and strictly increasing time are required. Record at
least one complete period; several periods are preferable for period detection.
Files may also contain additional columns: select the time, electric-field and
polarization columns in the import dialog. Only these three selected columns
must contain finite numeric values; other columns are ignored.
Fewer than three columns, inconsistent row widths, missing selected values and
nonfinite selected values are rejected.
Rows are never silently removed, sorted or repaired. The file extension may be
.dat, .txt, .csv or .tsv; the data contract is identical for every extension.
Folders and ZIP files may contain many files in this same format.

One optional text header is accepted. Recommended names for the canonical format:

```text
time_s  electric_field_V_per_m  polarization_C_per_m2
```

Other comments start with `#`. For example, a complete file begins as follows
(and continues with the remaining measured samples):

```text
# Synthetic example; not an experimental measurement
# cycle = 5000
# magnetic_field = 10 mT
# electric_field = 5000 V/m
# frequency = 7000 Hz
# temperature = 300 K
time_s  electric_field_V_per_m  polarization_C_per_m2
0.000000000000e+00  0.000000000000e+00  0.000000000000e+00
1.190476190476e-07  1.666666666667e+01  3.676587301587e-07
```

Complete, directly importable files are in `examples/`; the short excerpt above
only illustrates the syntax and is not a complete periodic acquisition.

## Files with additional columns

After entering geometry and scale factors, **Choose data columns** shows each
column's number, header (when present) and the first eight data rows. Select
three distinct columns for time, electric field and polarization. No physical
column is chosen automatically for a file with more than three columns.

For example, a five-column table may be ordered as follows:

```text
Time (s)\tCH1 (V)\tCH2 (V)\tElectric field (V/m)\tPolarization (C/m2)
```

Select columns **1, 4 and 5**, respectively. The two monitor channels are ignored.
Header names containing spaces require tab, comma or semicolon delimiters.
For a table without a header, the dialog labels its columns by number.

The dialog can reuse the chosen columns for remaining files with the same
header and column count. Clear that option when layouts with the same headers
need different interpretation. **Skip this file** cancels that file's import.
The original bytes and each file's column selection are saved in `.hlab`.
Use **Choose data columns…** beside the file list to revise a choice; doing so
clears that file's previous period and fitting settings. Geometry-only edits
retain each file's own column selection, including when applied to all files.

The selection does not convert channel voltages into E or P. Select columns
that represent electric field and polarization, then apply the appropriate
scale factors. Header units never trigger an automatic conversion.
For command-line batch import, use `--columns 1 4 5` (one-based numbers in the
order time, field, polarization). Interactive selection is provided by the GUI.

## Input multipliers

The Import settings dialog has one multiplier for each input column. The
multiplied values must be SI values. Multipliers default to one.

| Original column unit | Multiplier | Result |
| --- | --- | --- |
| ms | 1e-3 | seconds |
| µs | 1e-6 | seconds |
| kV/cm | 1e5 | V/m |
| V/cm | 100 | V/m |
| µC/cm² | 0.01 | C/m² |

The internal plot conversions then use `E_plot = E_SI / 1e5`,
`D_plot = P_SI * 100`. Current density is the temporal derivative of the supplied
polarization, with the selected derivative settings. It is displayed in µA/cm².
Column names describe the target units. They never trigger automatic unit
inference; only the explicit multipliers affect the numeric data.

## Decimal comma

Files exported with a decimal comma (`1,25`), common in spreadsheets set to Portuguese
and other locales, are read when **Decimal separator in the files** is set to
**Comma** in Import settings (CLI: `--decimal-comma`). Columns must then be separated
by tabs, semicolons or spaces, never by commas. The choice is explicit and stored with
each file: with a decimal comma a point is rejected, and with a decimal point a comma
is rejected with a message that suggests the setting. Numbers are never guessed.

## Manual geometry

Enter a positive electrode area and sample thickness for each import batch.
The dialog accepts m², cm², mm² and µm² for area; m, mm, µm and nm for thickness.
Enter `um` as the ASCII equivalent of `µm` when describing units outside the GUI.
The GUI unit selector uses the `µ` symbol. Geometry is stored in the project and
can be changed later through Import settings for the current, selected or all
files. A later import can use different geometry.

### Geometry markers

A file may declare its own geometry with two optional markers:

```text
# area = 22.44 mm2
# thickness = 750 nm
```

Area units: `m2`, `cm2`, `mm2`, `um2` (also written `mm²`, `µm²` or `mm^2`). Thickness
units: `m`, `mm`, `um`/`µm`, `nm`. When the files about to be imported contain these
markers, the Import settings dialog fills in the geometry fields. If the files differ,
**Use each file's 'area' and 'thickness' markers when present** is selected: each file
then uses its own markers, and the values in the dialog apply to files without them
(CLI: `--geometry-from-markers`). The option is stored per file in the project. These
markers remain ordinary numeric markers as well, so thickness can be a comparison axis.

Geometry does not renormalize the supplied field or polarization. It is used
when needed: `V = E*d`, `Q = P*A`, and `C = ε0*εr*A/d`. A multilayer thickness
produces an average field across the full stack. No reference-capacitor voltage
channels are accepted in the publication version.

## Numeric markers

Canonical syntax: `# parameter_name = numeric_value optional_unit`.
Names start with an ASCII letter and contain letters, digits or underscores.
Names are case-insensitive and stored in lowercase. Scientific notation is
accepted. A colon is also accepted (`# cycle: 5000`), but examples use `=`.
Each marker must have a finite numeric value. Duplicate names are rejected.
Use separate comment lines for multiple markers. Ordinary free-text comments
must not look like a malformed marker assignment.

Arbitrary markers, such as `magnetic_field`, `electric_field`, `temperature` or
`pressure`, appear as comparison axes and export options. Units are preserved
as supplied. `10 mT` and `10 T` are distinct unit categories; the program does
not merge or automatically convert arbitrary marker units. Omit the unit for
unitless markers. Marker values are metadata, never substitutes for measured
field, time, polarization, scale factors or geometry.

Identifier markers, such as `dataset_id`, keep series apart but are not offered as
comparison or export axes, and appear in series labels only when two series would
otherwise share a label. By default a marker named `id` or ending in `_id` is an
identifier; **Tools → Identifier markers…** changes this for a project.

Special markers:

- `cycle`: nonnegative integer; no unit or `cycle`/`cycles`; accumulated treatment cycles. It is
  distinct from the periods recorded in the acquisition.
- `frequency`: positive nominal frequency, with Hz, kHz or MHz (Hz if omitted).
  It assists period detection; the analyzed frequency remains `1/T`.
- `voltage`: optional nominal group voltage, in V, mV or kV. It is not inferred
  from filenames and is separate from voltage derived from E and thickness.

For a marker comparison, the program holds sample name, containing folder,
other marker values and other marker units fixed. Only the selected marker
varies. A common sample name can be entered during import. Without one, the
containing folder supplies the sample name. Missing markers are excluded from
that marker's comparison; no values are invented.

With **Across folders** checked, the containing folder no longer separates series; a
folder-derived sample name is then ignored as well (a name entered at import still
applies). Progress markers (`cycle`, `elapsed_time`) record when a file was taken in a
sequence and advance together: on a `cycle` or `elapsed_time` axis, and on the
accumulated-cycle axis, neither of them splits a series.

## Migration from earlier development versions

Earlier five-column tables containing time, E and P can now be imported directly
by choosing their columns. Instrument-specific preprocessing remains necessary
when E or P must be calculated from voltage monitor channels. Old `.hlab` files
can restore their manifest and review settings; an embedded multi-column table
without a saved mapping asks for its columns when opened. Geometry and input
scale factors must still be supplied correctly.
Both example `.hlab` projects shipped with 1.0 use the new format. Each folder
contains the exact manual geometry and scale settings in its README.

## Recommended header for acquisition programs

An acquisition program can write files that import without any manual setting:
SI columns in the canonical order, a decimal point, and the geometry and nominal
conditions as markers. For example:

```text
# Sample KNN on Pt/Si, top electrode Pt
# sample_id = 12
# frequency = 100 Hz
# voltage = 20 V
# area = 0.0314 mm2
# thickness = 400 nm
# temperature = 300 K
time_s	electric_field_V_per_m	polarization_C_per_m2
0.000000e+00	0.000000e+00	0.000000e+00
```

Markers must be numeric, so free text such as the sample name goes in an ordinary
comment whose first word is not followed by `=` or `:` (as in the first line above),
or in the containing folder name; `sample_id` is an identifier marker. Import with all
multipliers equal to one and **Use each file's 'area' and 'thickness' markers**.
Instrument-specific conversion (for example, from oscilloscope channel voltages and a
reference capacitor or integrator to E and D) must be done before writing the file.
