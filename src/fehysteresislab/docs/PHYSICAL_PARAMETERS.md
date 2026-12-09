# Physical parameter index — FEHysteresisLab 1.0

Internal identifiers are stable for model and project compatibility. Public
exports use the English column names below. Units refer to reported values.
Each exported value has a neighboring standard-error column; NaN means the
uncertainty was not estimated. Formulas and interpretation are in USER_GUIDE.md.

| Public column | Quantity | Unit |
| --- | --- | --- |
| `Pr_positive_uCcm2` | Pr+ | µC/cm² |
| `Pr_negative_uCcm2` | Pr− | µC/cm² |
| `Pr_half_width_uCcm2` | Pr — half-width | µC/cm² |
| `Psat_positive_uCcm2` | Extrapolated Psat+ | µC/cm² |
| `Psat_negative_uCcm2` | Extrapolated Psat− | µC/cm² |
| `Psat_half_width_uCcm2` | Extrapolated Psat — half-width | µC/cm² |
| `Ec_positive_kVcm` | Ec+ | kV/cm |
| `Ec_negative_kVcm` | Ec− | kV/cm |
| `Ec_half_width_kVcm` | Ec — half-width | kV/cm |
| `Pmax_uCcm2` | Pmax = (Dmax − Dmin)/2 | µC/cm² |
| `E_bias_convention_kVcm` | Internal bias = −(Ec+ + Ec−)/2 | kV/cm |
| `Delta_abs_Ec_kVcm` | Asymmetry |Ec+| − |Ec−| | kV/cm |
| `Delta_abs_Pr_uCcm2` | Asymmetry |Pr+| − |Pr−| | µC/cm² |
| `Delta_abs_Psat_uCcm2` | Asymmetry |Psat+| − |Psat−| | µC/cm² |
| `W_charging_positive_Jcm3` | Apparent charging energy (+) | J/cm³ |
| `W_charging_negative_Jcm3` | Apparent charging energy (−) | J/cm³ |
| `W_charging_mean_Jcm3` | Apparent charging energy (mean of ± branches) | J/cm³ |
| `W_recoverable_positive_Jcm3` | Apparent recoverable energy (+) | J/cm³ |
| `W_recoverable_negative_Jcm3` | Apparent recoverable energy (−) | J/cm³ |
| `W_recoverable_mean_Jcm3` | Apparent recoverable energy (mean of ± branches) | J/cm³ |
| `W_dissipated_apparent_Jcm3` | Apparent dissipated energy — bipolar cycle | J/cm³ |
| `energy_efficiency_positive_pct` | Energy efficiency η = W_recoverable/W_charging (+) | % |
| `energy_efficiency_negative_pct` | Energy efficiency η = W_recoverable/W_charging (−) | % |
| `energy_efficiency_mean_pct` | Energy efficiency η from the mean energies | % |
| `sigma_joint_Sm` | Conductivity σ — joint fit | S/m |
| `epsilon_r_joint` | Relative permittivity εᵣ — J–E | dimensionless |
| `C_joint_pF` | Effective capacitance — J–E | pF |
| `J0_joint_uAcm2` | Current-density offset J₀ | µA/cm² |
| `J_background_sigma_apparent_Sm_positive` | Apparent σ — increasing sweep | S/m |
| `J_background_sigma_apparent_Sm_negative` | Apparent σ — decreasing sweep | S/m |
| `PV_E_center_kVcm_positive` | Peak center field (+ / increasing) | kV/cm |
| `PV_height_uAcm2_positive` | Signed peak height (+ / increasing) | µA/cm² |
| `PV_FWHM_kVcm_positive` | FWHM (+ / increasing) | kV/cm |
| `PV_eta_L_positive` | Lorentzian height fraction (+ / increasing) | dimensionless |
| `PV_duration_FWHM_s_positive` | Time span across the FWHM (+ / increasing) | s |
| `PV_Q_peak_ROI_uCcm2_positive` | Peak charge within the ROI (+ / increasing) | µC/cm² |
| `PV_Q_peak_branch_extrapolated_uCcm2_positive` | Peak charge extended to the branch (+ / increasing) | µC/cm² |
| `PV_Q_remainder_branch_uCcm2_positive` | Signed remaining charge (+ / increasing) | µC/cm² |
| `PV_Q_remainder_absolute_branch_uCcm2_positive` | Absolute remaining charge (+ / increasing) | µC/cm² |
| `PV_J_remainder_maxabs_uAcm2_positive` | Maximum absolute remaining current density (+ / increasing) | µA/cm² |
| `PV_W_remainder_branch_Jcm3_positive` | Signed work of the remainder (+ / increasing) | J/cm³ |
| `PV_E_center_kVcm_negative` | Peak center field (− / decreasing) | kV/cm |
| `PV_height_uAcm2_negative` | Signed peak height (− / decreasing) | µA/cm² |
| `PV_FWHM_kVcm_negative` | FWHM (− / decreasing) | kV/cm |
| `PV_eta_L_negative` | Lorentzian height fraction (− / decreasing) | dimensionless |
| `PV_duration_FWHM_s_negative` | Time span across the FWHM (− / decreasing) | s |
| `PV_Q_peak_ROI_uCcm2_negative` | Peak charge within the ROI (− / decreasing) | µC/cm² |
| `PV_Q_peak_branch_extrapolated_uCcm2_negative` | Peak charge extended to the branch (− / decreasing) | µC/cm² |
| `PV_Q_remainder_branch_uCcm2_negative` | Signed remaining charge (− / decreasing) | µC/cm² |
| `PV_Q_remainder_absolute_branch_uCcm2_negative` | Absolute remaining charge (− / decreasing) | µC/cm² |
| `PV_J_remainder_maxabs_uAcm2_negative` | Maximum absolute remaining current density (− / decreasing) | µA/cm² |
| `PV_W_remainder_branch_Jcm3_negative` | Signed work of the remainder (− / decreasing) | J/cm³ |
| `PV_D_amplitude_uCcm2` | Amplitude of the peak-reconstructed loop | µC/cm² |
| `PV_Q_imbalance_cycle_uCcm2` | Net peak charge per cycle | µC/cm² |
| `PV_Q_remainder_cycle_uCcm2` | Net remaining charge per cycle | µC/cm² |
| `PV_Q_remainder_absolute_cycle_uCcm2` | Absolute remaining charge per cycle | µC/cm² |
| `PV_W_remainder_cycle_Jcm3` | Signed work of the remainder per cycle | J/cm³ |
| `BG_sigma_E0_Sm` | Differential σ at E=0 — advanced background | S/m |
| `BG_epsilon_r_E0` | εᵣ at E=0 — advanced background | dimensionless |
| `BG_C_E0_pF` | C at E=0 — advanced background | pF |
| `BG_J0_uAcm2` | g(0) offset — advanced background | µA/cm² |
| `BG_Q_g_absolute_uCcm2` | Absolute charge of g(E) per cycle | µC/cm² |
| `BG_W_g_Jcm3` | Signed work of g(E) per cycle | J/cm³ |
| `BG_Q_residual_absolute_uCcm2` | Absolute residual charge — advanced background | µC/cm² |
| `BG_Q_residual_cycle_uCcm2` | Residual charge imbalance — advanced background | µC/cm² |
