# Sequential fitting of a group — FEHysteresisLab 1.0

1. Import files and supply the scale factors, sample area and thickness.
2. Choose a representative reference file. Select and confirm its period.
3. Configure the P–E regions, derivative and moving-average settings, background
   mode and regions, and peak profiles, common regions, seeds, bounds and locks.
4. Choose **Tools → Apply current settings to a group**, or **Fit a group**.
5. Filter by marker, the same containing folder, or their AND/OR combination.
   A marker filter can match all values or one exact numeric value. A blank unit
   means unitless; `*` matches any unit. The target count excludes the reference.
6. Click **Fit matching files**. Each target is read and fitted independently.
   Cancel stops before the next file. An individual optimizer call completes
   before cancellation takes effect.
7. Review results and diagnostics before approving and exporting them.

Existing settings and results of selected targets are replaced. The reference
is retained. The complete review configuration is copied independently for each
file, including P–E regions, background and peak models, exclusions, point
limits, component profiles, constraints and smoothing settings. Fitted parameter
values are recalculated for each measurement, not reused as its result.

The start position is mapped relative to each file's detected phase anchor;
the duration is mapped in units of detected periods. Field-region bounds retain
the same physical kV/cm coordinates. Out-of-record periods and insufficient
regions are reported as failures. Different field ranges may require manual
adjustments. Group selection never changes geometry or input multipliers.

The batch fits remain **unapproved**. A successful numerical fit is not automatic
scientific validation. Failures are listed with filenames; a failing target has
no active stale result. A summary reports completed, failed and unprocessed
files. Save `.hlab` to retain copied settings and subsequent review decisions.
