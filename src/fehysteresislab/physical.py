"""Physical quantities, nominal groups and dependency tables for Origin.

Groups come from folders, names and headers, never from the rounded measured field.
Missing errors stay NaN; experimental noise is not inferred from a single loop.
"""

from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
import hashlib, re
import numpy as np
import pandas as pd
from scipy.integrate import cumulative_trapezoid
from scipy.ndimage import uniform_filter1d
from .export_schema import english_column
from .formatting import format_frequency

EPS0 = 8.8541878128e-12
FAMILIES = {
    'polarizacao': 'Polarization',
    'campo_bias': 'Fields and bias',
    'energia': 'Energy',
    'fundo_JE': 'J–E background',
    'picos_pv': 'Pseudo-Voigt peaks',
    'residuo_pv': 'Post-peak remainder',
    'fundo_avancado': 'Advanced J–E background',
}


@dataclass(frozen=True)
class Metric:
    key: str
    label: str
    unit: str
    family: str
    error: str = ''
    output: str = ''

    @property
    def column(self):
        return self.output or self.key.replace('_fit_', '_')

    @property
    def error_column(self):
        name = self.column
        parts = name.rsplit('_', 1)
        if len(parts) == 2 and parts[1] in {
            'uCcm2',
            'kVcm',
            'Sm',
            'pF',
            'Jcm3',
            'graus',
            'pct',
            'uAcm2',
        }:
            return parts[0] + '_se_' + parts[1]
        return name + '_se'


METRICS = []
for prefix, word, unit in [
    ('Pr', 'Pr', 'uCcm2'),
    ('Psat', 'Extrapolated Psat', 'uCcm2'),
    ('Ec', 'Ec', 'kVcm'),
]:
    family = 'campo_bias' if prefix == 'Ec' else 'polarizacao'
    display_unit = 'kV/cm' if prefix == 'Ec' else 'µC/cm²'
    for suffix, sign in [('mais', '+'), ('menos', '−')]:
        key = f'{prefix}_{suffix}_fit_{unit}'
        METRICS.append(
            Metric(
                key,
                f'{word}{sign}',
                display_unit,
                family,
                f'{prefix}_{suffix}_fit_se_{unit}',
            )
        )
    key = f'{prefix}_semiabertura_fit_{unit}'
    METRICS.append(Metric(key, f'{word} — half-width', display_unit, family, key + '_se'))
METRICS.extend(
    [
        Metric('Pmax_uCcm2', 'Pmax = (Dmax − Dmin)/2', 'µC/cm²', 'polarizacao'),
        Metric(
            'E_bias_convencao_kVcm',
            'Internal bias = −(Ec+ + Ec−)/2',
            'kV/cm',
            'campo_bias',
            'E_bias_convencao_kVcm_se',
        ),
        Metric(
            'Delta_abs_Ec_kVcm',
            'Asymmetry |Ec+| − |Ec−|',
            'kV/cm',
            'campo_bias',
            'Delta_abs_Ec_kVcm_se',
        ),
        Metric(
            'Delta_abs_Pr_uCcm2',
            'Asymmetry |Pr+| − |Pr−|',
            'µC/cm²',
            'campo_bias',
            'Delta_abs_Pr_uCcm2_se',
        ),
        Metric(
            'Delta_abs_Psat_uCcm2',
            'Asymmetry |Psat+| − |Psat−|',
            'µC/cm²',
            'campo_bias',
            'Delta_abs_Psat_uCcm2_se',
        ),
    ]
)
for name, label in [
    ('armazenada', 'Apparent charging energy'),
    ('recuperavel', 'Apparent recoverable energy'),
]:
    for suffix, sign in [
        ('mais', '+'),
        ('menos', '−'),
        ('media', 'mean of ± branches'),
    ]:
        METRICS.append(Metric(f'W_{name}_{suffix}_Jcm3', f'{label} ({sign})', 'J/cm³', 'energia'))
METRICS.append(
    Metric(
        'W_dissipada_aparente_Jcm3',
        'Apparent dissipated energy — bipolar cycle',
        'J/cm³',
        'energia',
    )
)
for suffix, sign in [
    ('mais', '+'),
    ('menos', '−'),
    ('media', 'from the mean energies'),
]:
    METRICS.append(
        Metric(
            f'eta_energia_{suffix}_pct',
            f'Energy efficiency η = Wrec/Wcharging ({sign})',
            '%',
            'energia',
        )
    )
METRICS.extend(
    [
        Metric(
            'sigma_conjunto_Sm',
            'Conductivity σ — joint fit',
            'S/m',
            'fundo_JE',
            'sigma_conjunto_se_Sm',
        ),
        Metric(
            'epsilon_r_conjunto',
            'Relative permittivity εᵣ — J–E',
            '',
            'fundo_JE',
            'epsilon_r_conjunto_se',
        ),
        Metric(
            'C_conjunto_pF',
            'Effective capacitance — J–E',
            'pF',
            'fundo_JE',
            'C_conjunto_se_pF',
        ),
        Metric(
            'J0_conjunto_uAcm2',
            'Current-density offset J₀',
            'µA/cm²',
            'fundo_JE',
            'J0_conjunto_se_uAcm2',
        ),
        Metric(
            'J_fundo_sigma_aparente_Sm_mais',
            'Apparent σ — increasing sweep',
            'S/m',
            'fundo_JE',
            'sigma_ramo_mais_se_Sm',
        ),
        Metric(
            'J_fundo_sigma_aparente_Sm_menos',
            'Apparent σ — decreasing sweep',
            'S/m',
            'fundo_JE',
            'sigma_ramo_menos_se_Sm',
        ),
    ]
)
for suffix, label in [('mais', '+ / increasing'), ('menos', '− / decreasing')]:
    for name, word, unit, error in [
        ('E_centro_kVcm', 'Peak center field', 'kV/cm', 'E_centro_se_kVcm'),
        ('altura_uAcm2', 'Signed peak height', 'µA/cm²', 'altura_se_uAcm2'),
        ('FWHM_kVcm', 'FWHM', 'kV/cm', 'FWHM_se_kVcm'),
        ('eta_L', 'Lorentzian height fraction', '', 'eta_L_se'),
        ('duracao_FWHM_s', 'Time span across the FWHM', 's', ''),
        (
            'Q_pico_ROI_uCcm2',
            'Peak charge within the ROI',
            'µC/cm²',
            'Q_pico_ROI_se_uCcm2',
        ),
        (
            'Q_pico_ramo_extrapolado_uCcm2',
            'Peak charge extended to the branch',
            'µC/cm²',
            'Q_pico_ramo_extrapolado_se_uCcm2',
        ),
    ]:
        METRICS.append(
            Metric(
                f'PV_{name}_{suffix}',
                f'{word} ({label})',
                unit,
                'picos_pv',
                f'PV_{error}_{suffix}' if error else '',
            )
        )
    for name, word, unit in [
        ('Q_restante_ramo_uCcm2', 'Signed remaining charge', 'µC/cm²'),
        ('Q_restante_absoluta_ramo_uCcm2', 'Absolute remaining charge', 'µC/cm²'),
        (
            'J_restante_maxabs_uAcm2',
            'Maximum absolute remaining current density',
            'µA/cm²',
        ),
        ('W_restante_ramo_Jcm3', 'Signed work of the remainder', 'J/cm³'),
    ]:
        METRICS.append(Metric(f'PV_{name}_{suffix}', f'{word} ({label})', unit, 'residuo_pv'))
for key, label, unit, family in [
    (
        'PV_D_amplitude_uCcm2',
        'Amplitude of the peak-reconstructed loop',
        'µC/cm²',
        'picos_pv',
    ),
    ('PV_Q_desbalanco_ciclo_uCcm2', 'Net peak charge per cycle', 'µC/cm²', 'picos_pv'),
    (
        'PV_Q_restante_ciclo_uCcm2',
        'Net remaining charge per cycle',
        'µC/cm²',
        'residuo_pv',
    ),
    (
        'PV_Q_restante_absoluta_ciclo_uCcm2',
        'Absolute remaining charge per cycle',
        'µC/cm²',
        'residuo_pv',
    ),
    (
        'PV_W_restante_ciclo_Jcm3',
        'Signed work of the remainder per cycle',
        'J/cm³',
        'residuo_pv',
    ),
]:
    METRICS.append(Metric(key, label, unit, family))
for key, label, unit, error in [
    (
        'BG_sigma_E0_Sm',
        'Differential σ at E=0 — advanced background',
        'S/m',
        'BG_sigma_E0_se_Sm',
    ),
    ('BG_epsilon_r_E0', 'εᵣ at E=0 — advanced background', '', 'BG_epsilon_r_E0_se'),
    ('BG_C_E0_pF', 'C at E=0 — advanced background', 'pF', 'BG_C_E0_se_pF'),
    ('BG_J0_uAcm2', 'g(0) offset — advanced background', 'µA/cm²', 'BG_J0_se_uAcm2'),
    ('BG_Q_g_absoluta_uCcm2', 'Absolute charge of g(E) per cycle', 'µC/cm²', ''),
    ('BG_W_g_Jcm3', 'Signed work of g(E) per cycle', 'J/cm³', ''),
    (
        'BG_Q_residual_absoluta_uCcm2',
        'Absolute residual charge — advanced background',
        'µC/cm²',
        '',
    ),
    (
        'BG_Q_residual_ciclo_uCcm2',
        'Residual charge imbalance — advanced background',
        'µC/cm²',
        '',
    ),
]:
    METRICS.append(Metric(key, label, unit, 'fundo_avancado', error))
METRIC_BY_KEY = {m.key: m for m in METRICS}


def _quantity(text, kind):
    units = '(k|m)?hz' if kind == 'frequency' else '(m|k)?v'
    matches = list(
        re.finditer(
            '(?<![a-z0-9])([0-9]+(?:[.,][0-9]+)?)\\s*' + units + '(?![a-z])',
            str(text),
            re.I,
        )
    )
    if not matches:
        return None
    match = matches[-1]
    value = float(match[1].replace(',', '.'))
    if kind == 'voltage' and match[1] == '05':
        value = 0.5
    prefix = (match[2] or '').lower()
    factor = {'': 1.0, 'k': 1000.0, 'm': 1000000.0 if kind == 'frequency' else 0.001}[prefix]
    return value * factor


def voltage_series_label(sample, markers):
    """Label of a fixed-amplitude series: sample and its non-identifier markers."""
    from .markers import is_identifier

    from .markers import join_label

    shown = ', '.join(
        f'{k}={item["value"]:g} {item["unit"]}'.strip()
        for k, item in markers.items()
        if k not in ('frequency', 'cycle') and not is_identifier(k)
    )
    return join_label(sample, shown)


def _identifier_text(markers):
    from .markers import is_identifier

    return ', '.join(
        f'{k}={item["value"]:g} {item["unit"]}'.strip() for k, item in markers.items() if is_identifier(k)
    )


def nominal_frequency(f):
    """Measured frequency rounded to 3 significant figures, so 4.9996 and 5.0006 Hz form one series."""
    f = float(f)
    return float(f'{f:.3g}') if np.isfinite(f) and f > 0 else f


def nominal_groups(signal, measured_frequency=None):
    """Use explicit markers, falling back to folder identity and measured frequency."""
    from .markers import is_progress, source_folder

    source = signal.source
    folder = source_folder(source)
    markers = signal.metadata.get('markers', {})
    sample = signal.metadata['sample']
    f = signal.metadata.get('f_header_Hz') or nominal_frequency(measured_frequency or 1 / signal.period)
    voltage = markers.get('voltage', {})
    unit = voltage.get('unit', '')
    v = voltage.get('value', np.nan) * {
        '': 1.0,
        'V': 1.0,
        'mV': 0.001,
        'kV': 1000.0,
    }.get(unit, np.nan)

    def identity(*parts):
        return hashlib.sha256(repr(parts).encode()).hexdigest()[:12]

    fixed = {k: item for k, item in markers.items() if k not in ('frequency', 'cycle')}
    vid = identity(sample, folder, fixed)
    sequence = {k: item for k, item in fixed.items() if not is_progress(k)}
    fid = identity(
        sample,
        folder,
        float(f),
        {k: item for k, item in fixed.items() if k not in ('voltage', 'electric_field')},
    )
    values = dict(
        V_grupo_V=v,
        f_grupo_Hz=float(f),
        origem_V_grupo='voltage marker',
        origem_f_grupo='frequency marker or measured period',
        grupo_V_id=vid,
        grupo_f_id=fid,
        grupo_V_pasta=folder,
        grupo_f_pasta=folder,
        pasta_arquivo=folder,
        grupo_V_rotulo=voltage_series_label(sample, markers),
        grupo_f_rotulo=f'{sample} | {format_frequency(f)}',
        grupo_ciclagem_id=identity(sample, folder, markers.get('frequency'), sequence),
        grupo_ciclagem_rotulo=f'{sample} | cycling | {format_frequency(f)}',
    )
    for key, item in markers.items():
        values['marker:' + key + ':' + item['unit']] = item['value']
    return values


def _field_trajectory(curve, direction):
    """Trajectory ordered by E, including the vertices and a circular phase origin."""
    n = len(curve) - 1
    field = curve.E_kVcm.to_numpy()[:n]
    imax, imin = (int(np.argmax(field)), int(np.argmin(field)))
    start, end = (imin, imax) if direction == 1 else (imax, imin)
    idx = np.arange(start, end + 1) if end >= start else np.r_[np.arange(start, n), np.arange(end + 1)]
    e = field[idx]
    d = curve.D_uCcm2.to_numpy()[idx]
    return (e, d)


def _crossing(e, d, which='field'):
    z = e if which == 'field' else d
    indexes = np.flatnonzero((z[:-1] <= 0) & (z[1:] >= 0))
    if not len(indexes):
        return None
    i = int(indexes[-1])
    den = z[i + 1] - z[i]
    fraction = -z[i] / den if den else 0.0
    return (
        i,
        float(e[i] + fraction * (e[i + 1] - e[i])),
        float(d[i] + fraction * (d[i + 1] - d[i])),
    )


def energy_metrics(curve, summary):
    """Apparent integrals of one bipolar cycle; not equivalent to a discharge test.

    W_charging: from the last D=0 crossing on the charging trajectory to D(E_extreme).
    W_recoverable: from the E extreme to E=0 on the return trajectory, sign inverted.
    Nothing is extrapolated when a limit is not contained in the selected cycle.
    η = W_recoverable / W_charging (per branch, and from the mean energies).
    """
    values = {}
    status = []
    for sign, name in [(1, 'mais'), (-1, 'menos')]:
        ec, dc = _field_trajectory(curve, sign)
        ec, dc = (sign * ec, sign * dc)
        crossing = _crossing(ec, dc, 'D')
        stored = np.nan
        if crossing is not None:
            i, e0, d0 = crossing
            ee = np.r_[e0, ec[i + 1 :]]
            dd = np.r_[d0, dc[i + 1 :]]
            if e0 >= -1e-09 * max(np.max(np.abs(ec)), 1) and len(ee) > 1:
                stored = float(np.sum((ee[1:] + ee[:-1]) * 0.5 * np.diff(dd)) * 0.001)
        er, dr = _field_trajectory(curve, -sign)
        er, dr = ((sign * er)[::-1], (sign * dr)[::-1])
        crossing = _crossing(er, dr, 'field')
        recovered = np.nan
        if crossing is not None:
            i, e0, d0 = crossing
            ee = np.r_[e0, er[i + 1 :]]
            dd = np.r_[d0, dr[i + 1 :]]
            recovered = float(np.sum((ee[1:] + ee[:-1]) * 0.5 * np.diff(dd)) * 0.001)
        for key, value in [('armazenada', stored), ('recuperavel', recovered)]:
            if np.isfinite(value) and value < -1e-10:
                status.append(
                    f'Apparent { {"armazenada": "charging", "recuperavel": "recoverable"}[key] } energy on the { {"mais": "positive", "menos": "negative"}[name] } branch is negative; it is unavailable as an energy-storage metric.'
                )
                value = np.nan
            values[f'W_{key}_{name}_Jcm3'] = value
    for key in ['armazenada', 'recuperavel']:
        a, b = [values[f'W_{key}_{s}_Jcm3'] for s in ['mais', 'menos']]
        values[f'W_{key}_media_Jcm3'] = (a + b) / 2 if np.isfinite(a + b) else np.nan
    # Energy-storage efficiency η = W_recoverable / W_charging (apparent, from the same integrals).
    for suffix in ['mais', 'menos', 'media']:
        stored, recovered = (
            values[f'W_armazenada_{suffix}_Jcm3'],
            values[f'W_recuperavel_{suffix}_Jcm3'],
        )
        ok = np.isfinite(stored) and np.isfinite(recovered) and stored > 0
        values[f'eta_energia_{suffix}_pct'] = float(100.0 * recovered / stored) if ok else np.nan
    closed = summary.get('W_ciclo_fechado_assinado_Jcm3', np.nan)
    if summary.get('fechamento_D_rel', 1) > 0.03 or summary.get('fechamento_E_rel', 1) > 0.05:
        for key in list(values):
            values[key] = np.nan
        values['W_dissipada_aparente_Jcm3'] = np.nan
        status.append(
            'Insufficient loop closure: charging, recovery and loss estimates are unavailable. The signed path integral is retained.'
        )
    else:
        values['W_dissipada_aparente_Jcm3'] = float(closed) if closed >= -1e-10 else np.nan
    values['observacoes_energia'] = ' | '.join(status)
    return values


def physical_extensions(curve, summary, signal, baselines):
    values = nominal_groups(signal, summary.get('f_Hz'))
    values['V_amplitude_medida_V'] = float(np.ptp(curve.V_V) / 2)
    values['Vpp_medido_V'] = float(np.ptp(curve.V_V))
    for prefix, unit in [('Ec', 'kVcm'), ('Pr', 'uCcm2'), ('Psat', 'uCcm2')]:
        a = summary.get(f'{prefix}_mais_fit_se_{unit}', np.nan)
        b = summary.get(f'{prefix}_menos_fit_se_{unit}', np.nan)
        err = float(np.hypot(a, b))
        values[f'{prefix}_semiabertura_fit_{unit}_se'] = err / 2
        values[f'{prefix}_centro_fit_{unit}_se'] = err / 2
        values[f'Delta_abs_{prefix}_{unit}_se'] = err
    values['E_bias_convencao_kVcm_se'] = values['Ec_centro_fit_kVcm_se']
    if signal.area_mm2 and signal.thickness_nm:
        factor = EPS0 * signal.area_mm2 * 1e-06 / (signal.thickness_nm * 1e-09) * 1000000000000.0
        values['C_conjunto_pF'] = summary.get('epsilon_r_conjunto', np.nan) * factor
        values['C_conjunto_se_pF'] = summary.get('epsilon_r_conjunto_se', np.nan) * factor
    for row in baselines.to_dict('records'):
        suffix = 'mais' if row['ramo'] == 1 else 'menos'
        values[f'sigma_ramo_{suffix}_se_Sm'] = row.get('a_se', np.nan) * 1e-07
    values.update(energy_metrics(curve, summary))
    return values


def _identity_without_folder(result, vary, prefix):
    """Series key from sample, nominal values and markers only (the containing folder is ignored)."""
    from .markers import series_sample

    s = result.summary
    markers = result.signal.metadata.get('markers', {})
    fixed = {k: item for k, item in markers.items() if k not in ('frequency', 'cycle')}
    if vary == 'cycles':
        from .markers import is_progress

        sequence = {k: item for k, item in fixed.items() if not is_progress(k)}
        parts = ('cycles', series_sample(result), markers.get('frequency'), sequence)
    elif prefix == 'V':
        parts = ('V', series_sample(result), fixed)
    else:
        parts = (
            'f',
            series_sample(result),
            nominal_frequency(s['f_grupo_Hz']),
            {k: item for k, item in fixed.items() if k not in ('voltage', 'electric_field')},
        )
    return hashlib.sha256(repr(parts).encode()).hexdigest()[:12]


def series_groups(results, vary='frequency'):
    from .markers import group_across_folders, join_label, series_sample

    if vary.startswith('marker:'):
        from .markers import marker_groups

        _, key, unit = vary.split(':', 2)
        return marker_groups(results, key, unit)
    prefix = 'V' if vary == 'frequency' else 'f'
    groups = {}
    for result in results:
        s = result.summary
        if vary == 'cycles':
            if not np.isfinite(s.get('ciclo_acumulado', np.nan)):
                continue
            key = s.get('grupo_ciclagem_id', s['grupo_f_id'])
        else:
            key = s[f'grupo_{prefix}_id']
        if group_across_folders():
            key = _identity_without_folder(result, vary, prefix)
        if key not in groups:
            markers = result.signal.metadata.get('markers', {})
            sample = series_sample(result) if group_across_folders() else s['amostra']
            if vary == 'cycles':
                label = join_label(
                    sample, f'cycling | {format_frequency(nominal_frequency(s["f_grupo_Hz"]))}'
                )
            elif prefix == 'V':
                label = voltage_series_label(sample, markers)
            else:
                label = join_label(sample, format_frequency(nominal_frequency(s['f_grupo_Hz'])))
            groups[key] = {
                'label': label,
                'identifiers': _identifier_text(markers),
                'results': [],
                'folder': s[f'grupo_{prefix}_pasta'],
                'sample': s['amostra'],
                'nominal': s['V_grupo_V' if prefix == 'V' else 'f_grupo_Hz'],
            }
        groups[key]['results'].append(result)
    labels = [g['label'] for g in groups.values()]
    for g in groups.values():
        if labels.count(g['label']) > 1 and g['identifiers']:
            g['label'] += f' | {g["identifiers"]}'
    labels = [g['label'] for g in groups.values()]
    for key, g in groups.items():
        if labels.count(g['label']) > 1:
            g['label'] += f' | {g["folder"]}'
    return dict(
        sorted(
            groups.items(),
            key=lambda pair: (
                pair[1]['sample'],
                pair[1]['nominal'] if np.isfinite(pair[1]['nominal']) else np.inf,
                pair[1]['folder'],
            ),
        )
    )


def smooth_branches(values, curve, window=1):
    out = np.asarray(values, dtype=float).copy()
    if window <= 1:
        return out
    for sign in [-1, 1]:
        idx = np.flatnonzero((curve.ramo.to_numpy() == sign) & np.isfinite(out))
        if len(idx) > 1 and np.any(np.diff(idx) > 1):
            cut = np.argmax(np.diff(idx))
            idx = np.r_[idx[cut + 1 :], idx[: cut + 1]]
        if len(idx):
            out[idx] = uniform_filter1d(out[idx], size=min(int(window), len(idx)), mode='nearest')
    return out


def integrated_residual(result, method='branches', window=1):
    c = result.curve
    col = 'J_residual_ramos_uAcm2' if method == 'branches' else 'J_residual_conjunto_uAcm2'
    if col not in c:
        raise ValueError('The required background is unavailable for this file.')
    j = c[col].to_numpy().copy()
    valid = np.isfinite(j)
    if valid.sum() < 0.9 * len(j):
        raise ValueError('Incomplete residual: check both branch fits.')
    j = np.interp(c.t_s, c.t_s[valid], j[valid])
    j = smooth_branches(j, c, window)
    d = cumulative_trapezoid(j, c.t_s, initial=0)
    return d - (d.max() + d.min()) / 2


CURRENT_CURVES = ('JE', 'JRES', 'PVJ', 'PVREST', 'BGJ', 'BGCOND', 'TOTAL')


def center_visual(values):
    """Centering by the mid-range of the extremes, on a copy used for plotting only."""
    values = np.asarray(values, dtype=float).copy()
    valid = np.isfinite(values)
    if valid.any():
        values[valid] -= 0.5 * (values[valid].max() + values[valid].min())
    return values


def fitted_total(result):
    """Sum the terms actually fitted; a pending peak is not replaced by zero.

    If an auxiliary background was chosen for the residual, its line/constant is
    included in the extended total model, as in the exported PV models.
    """
    from .peakfit import configuration

    cfg = configuration(result.review)
    c = result.curve
    column = {
        'branches': 'J_fundo_ramos_uAcm2',
        'joint': 'J_fundo_conjunto_uAcm2',
        'background': 'J_bg_fundo_uAcm2',
    }[cfg['source']]
    if column not in c:
        raise ValueError('Fit the selected background before displaying the total model.')
    total = c[column].to_numpy(dtype=float).copy()
    peaks = result.peak_fits
    for sign in (1, -1):
        branch = cfg['branches'][str(sign)]
        mode = branch['mode']
        mask = c.ramo.to_numpy() == sign
        if mode == 'none':
            continue
        if mode != 'fit':
            raise ValueError(f'Total model: fit the peak in branch {sign:+} or select No visible peak.')
        rows = peaks[peaks.ramo == sign] if not peaks.empty else peaks
        if rows.empty or not bool(rows.iloc[0].get('resolvido', False)):
            raise ValueError(f'Total model: the peak in branch {sign:+} requires review.')
        if 'J_pv_pico_uAcm2' not in c or not np.isfinite(c.loc[mask, 'J_pv_pico_uAcm2']).all():
            raise ValueError(f'Total model: peak model unavailable in branch {sign:+}.')
        row = rows.iloc[0]
        total[mask] += c.loc[mask, 'J_pv_pico_uAcm2'].to_numpy()
        total[mask] += (
            float(row.get('fundo_local_intercepto_uAcm2', 0.0))
            + float(row.get('fundo_local_inclinacao', 0.0)) * c.loc[mask, 'E_kVcm'].to_numpy()
        )
    total[c.ramo.to_numpy() == 0] = np.nan
    return total


def current_scale(period, normalized=False):
    """Scale the display only: J/f = J*T, with f from the analyzed period."""
    if not normalized:
        return (1.0, 'J (µA/cm²)')
    period = float(period)
    if not np.isfinite(period) or period <= 0:
        raise ValueError('J/f requires a finite positive analyzed period.')
    return (period, 'J/f (µC/cm²)')


def curve_data(result, kind='PE', window=1, method='branches', axis='field'):
    normalized = kind.endswith('_F')
    if normalized:
        kind = kind[:-2]
        if kind not in CURRENT_CURVES:
            raise ValueError('J/f is available for current-density curves only.')
    c = result.curve
    x = c.E_kVcm.to_numpy() if axis == 'field' else c.V_V.to_numpy()
    if kind == 'PE':
        y = smooth_branches(c.D_uCcm2, c, window)
    elif kind == 'JE':
        y = smooth_branches(c.J_uAcm2, c, window)
    elif kind == 'TOTAL':
        y = smooth_branches(fitted_total(result), c, window)
    elif kind in ('DCOND', 'DDIEL'):
        advanced = result.review.background_fit.get('mode', 'off') != 'off'
        col = (
            ('D_bg_g_integrada_uCcm2' if kind == 'DCOND' else 'D_bg_diel_integrada_uCcm2')
            if advanced
            else 'D_cond_integrada_uCcm2'
            if kind == 'DCOND'
            else 'D_diel_integrada_uCcm2'
        )
        if col not in c:
            raise ValueError('The selected background does not separate this integrated contribution.')
        y = center_visual(smooth_branches(c[col], c, window))
    elif kind == 'JRES':
        col = 'J_residual_ramos_uAcm2' if method == 'branches' else 'J_residual_conjunto_uAcm2'
        if col not in c:
            raise ValueError('The residual is unavailable for the selected background.')
        y = smooth_branches(c[col], c, window)
    elif kind == 'RESINT':
        y = integrated_residual(result, method, window)
    elif kind in ('BGJ', 'BGINT', 'BGLEAK', 'BGCOND'):
        col = {
            'BGJ': 'J_bg_residual_uAcm2',
            'BGINT': 'J_bg_residual_uAcm2',
            'BGLEAK': 'D_bg_sem_g_centrada_uCcm2',
            'BGCOND': 'J_bg_g_uAcm2',
        }[kind]
        if col not in c:
            raise ValueError('Advanced background unavailable. A separate g(E) requires the shared model.')
        y = smooth_branches(c[col], c, window)
        if kind == 'BGINT':
            y = cumulative_trapezoid(y, c.t_s, initial=0.0)
            y -= (y.max() + y.min()) / 2.0
    elif kind in ('PVJ', 'PVREST', 'PVINT', 'PVRESTINT', 'PVDIEL'):
        reconstruction = kind in ('PVINT', 'PVDIEL', 'PVJ')
        flag = 'PV_reconstrucao_disponivel' if reconstruction else 'PV_restante_disponivel'
        if not result.summary.get(flag, False):
            raise ValueError(
                'Review both branches: fit a peak or select No visible peak. Reconstruction requires at least one resolved peak.'
            )
        col = {
            'PVJ': 'J_pv_pico_uAcm2',
            'PVREST': 'J_pv_resto_uAcm2',
            'PVINT': 'D_pv_picos_centrada_uCcm2',
            'PVRESTINT': 'D_pv_resto_centrada_uCcm2',
            'PVDIEL': 'D_pv_mais_diel_centrada_uCcm2',
        }[kind]
        if col not in c:
            raise ValueError('This contribution is unavailable for the current fit.')
        if kind == 'PVDIEL':
            y = smooth_branches(c[col], c, window)
        elif kind in ('PVJ', 'PVREST'):
            y = smooth_branches(c[col], c, window)
        else:
            jcol = 'J_pv_pico_uAcm2' if kind == 'PVINT' else 'J_pv_resto_uAcm2'
            y = cumulative_trapezoid(smooth_branches(c[jcol], c, window), c.t_s, initial=0.0)
            y -= (y.max() + y.min()) / 2.0
    elif kind == 'NO_COND':
        if 'J_cond_conjunto_uAcm2' not in c:
            raise ValueError('The joint separation could not be identified.')
        removed = cumulative_trapezoid(c.J_cond_conjunto_uAcm2 + c.J_offset_conjunto_uAcm2, c.t_s, initial=0)
        y = c.D_uCcm2.to_numpy() - removed
        y -= (y.max() + y.min()) / 2
        y = smooth_branches(y, c, window)
    else:
        raise ValueError('Unknown curve type.')
    scale, _ = current_scale(result.review.period, normalized)
    return (x, np.asarray(y) * scale)


def physical_table(results, families=None, x=None):
    """Only the selected X and physical values, each followed by its SE."""
    families = set(FAMILIES if families is None else families)
    metrics = [m for m in METRICS if m.family in families]
    columns = ([x] if x else []) + [c for m in metrics for c in (m.column, m.error_column)]
    rows = []
    for result in results:
        s = result.summary
        row = {x: s.get(x, np.nan)} if x else {}
        for m in metrics:
            row[m.column] = s.get(m.key, np.nan)
            row[m.error_column] = s.get(m.error, np.nan) if m.error else np.nan
        rows.append(row)
    frame = pd.DataFrame(rows, columns=columns)
    if x and not frame.empty:
        frame = frame.sort_values(x, kind='stable').reset_index(drop=True)
    return frame


DEPENDENCY_DIRECTORIES = {
    'V_grupo_V': 'Voltage_dependence',
    'Emax_kVcm': 'Field_dependence',
    'f_Hz': 'Frequency_dependence',
    'ciclo_acumulado': 'Cycle_dependence',
}


def _vary(axis):
    if axis.startswith('marker:'):
        return axis
    return {'ciclo_acumulado': 'cycles', 'f_Hz': 'frequency'}.get(axis, 'voltage')


def plan_dependency_exports(
    results,
    families=None,
    axes=('V_grupo_V', 'Emax_kVcm', 'f_Hz'),
    include_summary=False,
):
    """Tables that export_dependencies would write, as [(relative path, frame)], without writing."""
    from .workflow import safe_name

    families = list(dict.fromkeys(FAMILIES if families is None else families))
    axes = list(dict.fromkeys(axes))
    if not results:
        raise ValueError('Select files with a confirmed period and computed results.')
    if not families or any(family not in FAMILIES for family in families):
        raise ValueError('Choose at least one supported parameter family.')
    planned = []
    if include_summary:
        frame = physical_table(results, families)
        for axis in reversed(axes):
            frame.insert(0, axis, [r.summary.get(axis, np.nan) for r in results])
        planned.append((Path('physical_parameters_summary.txt'), frame))
    for axis in axes:
        groups = series_groups(results, _vary(axis))
        directory = Path(DEPENDENCY_DIRECTORIES.get(axis, 'Marker_' + safe_name(axis)))
        for key, group in groups.items():
            label = safe_name(group['label']) + '_' + key[:6]
            for family in families:
                frame = physical_table(group['results'], [family], axis)
                frame = frame[np.isfinite(pd.to_numeric(frame[axis], errors='coerce'))]
                if frame.empty:
                    continue
                planned.append((directory / f'{label}__{english_column(family)}.txt', frame))
    return planned


def available_axes(results, axes):
    """Dependency axes for which at least one of the results has a finite value."""
    out = []
    for axis in axes:
        try:
            if plan_dependency_exports(results, [next(iter(FAMILIES))], [axis]):
                out.append(axis)
        except ValueError:
            continue
    return out


def export_dependencies(
    results,
    folder,
    families=None,
    axes=('V_grupo_V', 'Emax_kVcm', 'f_Hz'),
    include_summary=False,
):
    from .workflow import write_txt

    folder = Path(folder)
    planned = plan_dependency_exports(results, families, axes, include_summary)
    folder.mkdir(parents=True, exist_ok=True)
    files = []
    for relative, frame in planned:
        path = folder / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        write_txt(frame, path)
        files.append(path)
    return files
