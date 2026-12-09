# Simple text exports — FEHysteresisLab 1.0

In **Export**, choose the parameter families and dependency axes to write.
For one marker comparison, select that marker and clear the other dependency
checkboxes. Select the measurements to include using the file-tree checkboxes.
Axes for which no checked file has a value are disabled. **Preview files** lists
the tables and figures that the current choices would write, with their folders,
without writing anything. When the chosen folder already contains files with the
same names, they are replaced only after confirmation.

Each dependency, series and parameter family produces one UTF-8 text file.
Files are tab-separated, with a decimal point and units in the column names.
The first line is the column header. There is no metadata block or extra
readme file. Column names remain in English.

The columns are:

1. The selected X axis: for example `marker_magnetic_field_mT` or `f_Hz`.
2. The physical parameters belonging to that family, each immediately followed
   by its standard-error column (`_se`).

For example, a **Fields and bias** file exported against magnetic field has:

```text
marker_magnetic_field_mT
Ec_positive_kVcm                 Ec_positive_se_kVcm
Ec_negative_kVcm                 Ec_negative_se_kVcm
Ec_half_width_kVcm               Ec_half_width_se_kVcm
E_bias_convention_kVcm           E_bias_convention_se_kVcm
Delta_abs_Ec_kVcm                Delta_abs_Ec_se_kVcm
Delta_abs_Pr_uCcm2               Delta_abs_Pr_se_uCcm2
Delta_abs_Psat_uCcm2             Delta_abs_Psat_se_uCcm2
```

The example lists paired columns vertically for readability; the actual file
has one horizontal header row and one row per measurement, ordered by X.
Repeated X values remain separate rows. Missing axis values are excluded from
that dependency. Different samples, folders, fixed markers or units retain
separate series and output files. Series identity is in the filename; internal
identifiers and grouping fields are not repeated as data columns.

Only the chosen marker is included in its dependency file. Other markers,
source paths, file identifiers, approval flags, peak status, background model
configuration and unrelated frequency/voltage fields are omitted.

`NaN` means unavailable or not estimated; it does not mean zero. Errors are
conditional standard errors from the selected model and region. They do not
include all calibration, geometry, instrumental or model-choice uncertainties.
Quantities that do not have an estimated uncertainty retain a `NaN` error.
Fit diagnostics and scientific limitations remain accessible in the interface
and in the saved `.hlab` project.

## Optional additional outputs

- **Combined parameter table**: explicitly adds `physical_parameters_summary.txt`
  with the selected axes and families only. It has no internal metadata columns.
- **Additional peak diagnostics**: writes the detailed parameter, component,
  covariance, model, fit-sample and reconstruction tables when available.
- **Additional advanced-background diagnostics**: writes the detailed model,
  coefficient, comparison and curve tables when available.
- **Include figures**: independently controls figure export using the saved
  figure styles.

The combined table and diagnostic tables are off by default. Save `.hlab` to
retain raw data, chosen columns, markers, geometry, scale factors, fit settings
and review state.
