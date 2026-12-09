"""Auditable manual analysis of ONE period. Public units: s, kV/cm, µC/cm², µA/cm².

Fit regions use measured samples only; interpolated interval ends serve the
integration and do not artificially increase the number of fitted points.
"""

from __future__ import annotations
from dataclasses import dataclass, field, asdict
import copy, re, csv
from pathlib import Path
import numpy as np
import pandas as pd
from scipy.integrate import cumulative_trapezoid
from scipy.signal import savgol_filter, find_peaks, peak_widths
from scipy.ndimage import uniform_filter1d
from .models import Source, Settings
from .io import read_source, save_project, load_project, marker_geometry
from .analysis import segment_cycles, EPS0
from .physical import physical_extensions
from .peakfit import analyze_peaks
from .background import analyze_background
from .export_schema import export_frame
from .formatting import format_frequency

FIT_KEYS = ('Pr+', 'Pr-', 'Ec+', 'Ec-', 'Psat+', 'Psat-')
DEFAULT_BRANCH = {'Pr+': -1, 'Pr-': 1, 'Ec+': 1, 'Ec-': -1, 'Psat+': -1, 'Psat-': 1}


@dataclass
class Region:
    lo: float
    hi: float
    n: int = 30
    branch: int = 1


@dataclass
class Review:
    start: float
    period: float
    center: str = 'midrange'
    derivative_window: int = 9
    moving_window: int = 1
    rois: dict = field(default_factory=dict)
    baselines: dict = field(default_factory=dict)
    peak_rois: dict = field(default_factory=dict)
    peak_fit: dict = field(default_factory=dict)
    background_fit: dict = field(default_factory=dict)
    period_confirmed: bool = False
    fits_confirmed: bool = False
    baseline_confirmed: bool = False
    approved: bool = False
    notes: str = ''

    def invalidate(self, stage='period'):
        self.approved = False
        if stage == 'period':
            self.period_confirmed = self.fits_confirmed = self.baseline_confirmed = False
        elif stage == 'fits':
            self.fits_confirmed = False
        else:
            self.baseline_confirmed = False

    @classmethod
    def from_dict(cls, data):
        data = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**data)


@dataclass
class Signal:
    source: Source
    metadata: dict
    data: pd.DataFrame
    period: float
    start: float
    thickness_nm: float | None
    area_mm2: float | None
    warnings: list = field(default_factory=list)


@dataclass
class Result:
    signal: Signal
    review: Review
    curve: pd.DataFrame
    summary: dict
    fits: pd.DataFrame
    fit_points: pd.DataFrame
    baselines: pd.DataFrame
    baseline_points: pd.DataFrame
    peaks: pd.DataFrame
    warnings: list
    sensitivity: pd.DataFrame = field(default_factory=pd.DataFrame)
    peak_fits: pd.DataFrame = field(default_factory=pd.DataFrame)
    peak_fit_points: pd.DataFrame = field(default_factory=pd.DataFrame)
    peak_components: pd.DataFrame = field(default_factory=pd.DataFrame)
    peak_component_curves: pd.DataFrame = field(default_factory=pd.DataFrame)
    peak_covariance: pd.DataFrame = field(default_factory=pd.DataFrame)
    peak_comparison: pd.DataFrame = field(default_factory=pd.DataFrame)
    background_fits: pd.DataFrame = field(default_factory=pd.DataFrame)
    background_points: pd.DataFrame = field(default_factory=pd.DataFrame)
    background_pairs: pd.DataFrame = field(default_factory=pd.DataFrame)


def read_signal(source):
    cfg = source.config
    cfg.validate()
    m, raw = read_source(source)
    d, area = (cfg.thickness_nm, cfg.area_mm2)
    if cfg.geometry_from_markers:
        geometry = marker_geometry(m.get('markers', {}))
        d = geometry.get('thickness_nm', d)
        area = geometry.get('area_mm2', area)
        m['geometry_source'] = 'file markers' if geometry else 'import settings'
    if d is None or area is None:
        raise ValueError(
            'Enter the sample thickness and electrode area in Import settings. Geometry is never inferred from the file.'
        )
    cref = None
    t = raw.t.to_numpy() * cfg.time_gain
    e = raw.field.to_numpy() * cfg.voltage_gain / 100000.0
    p = raw.p.to_numpy() * cfg.charge_gain * 100.0
    if not np.isfinite(np.column_stack([t, e, p])).all():
        raise ValueError('Scale factors produced nonfinite data.')
    if not np.all(np.diff(t) > 0):
        raise ValueError('The time scale must preserve strictly increasing time.')
    v = e * d / 10000.0
    voltage_mode, polarization_source = ('coluna_E', 'coluna_P')
    m['origem_E'] = 'electric field column; input scale to SI applied'
    m['origem_D'] = 'polarization column; input scale to SI applied'
    warn = []
    try:
        st = Settings(discard_cycles=1)
        T, _, start, _, _, flags = segment_cycles(t, e, m.get('f_header_Hz'), st)
        warn.extend(flags)
    except ValueError:
        f = m.get('f_header_Hz')
        if not f or f <= 0:
            raise ValueError('Period not identified. Check time values and the frequency marker.')
        T = 1 / f
        start = float(t[0])
        warn.append('Period suggested by the frequency marker; check it visually.')
    if t[-1] - t[0] < 0.98 * T:
        raise ValueError('The record does not contain a complete period.')
    start = float(np.clip(start, t[0], max(t[0], t[-1] - T)))
    nominal_f = m.get('f_header_Hz')
    if nominal_f and abs(1 / T / nominal_f - 1) > 0.05:
        warn.append(
            f'The frequency marker ({format_frequency(nominal_f)}) differs from the measured periodicity ({format_frequency(1 / T)}). Check metadata and the time scale. The original file was retained.'
        )
    m['sample'] = cfg.sample or m.get('sample_header') or source.name
    m['sample_from_folder'] = not cfg.sample
    m['cref_aplicado_nF'] = cref
    m['modo_tensao_efetivo'] = voltage_mode
    m['fonte_polarizacao_efetiva'] = polarization_source
    return Signal(
        source,
        m,
        pd.DataFrame({'t_s': t, 'E_kVcm': e, 'D_original_uCcm2': p, 'V_V': v}),
        float(T),
        start,
        d,
        area,
        warn,
    )


def default_review(signal):
    r = Review(signal.start, signal.period)
    curve, _ = extract_loop(signal, r)
    suggest_regions(curve, r)
    return r


def _circular(a, b, n):
    return np.arange(a, b + 1) if b >= a else np.r_[np.arange(a, n), np.arange(0, b + 1)]


def extract_loop(signal, review):
    raw = signal.data
    t = raw.t_s.to_numpy()
    a = float(review.start)
    b = a + float(review.period)
    if not np.isfinite(a + b) or review.period <= 0:
        raise ValueError('Period and start must be finite; T must be positive.')
    tol = 1e-10 * max(review.period, 1e-06)
    if a < t[0] - tol or b > t[-1] + tol:
        raise ValueError('The selected period extends beyond the record.')
    if not 0.5 < review.period / signal.period < 1.5:
        raise ValueError('Select one period: T must be between 0.5 and 1.5 times the detected period.')
    inside = (t > a + tol) & (t < b - tol)
    ti = np.r_[a, t[inside], b]
    if len(ti) < 40:
        raise ValueError('Fewer than 40 samples in the period; insufficient resolution for fitting.')
    curve = pd.DataFrame({'t_s': ti, 'tempo_rel_s': ti - a, 'fase': (ti - a) / review.period})
    for key in ['E_kVcm', 'D_original_uCcm2', 'V_V']:
        curve[key] = np.interp(ti, t, raw[key])
    measured = np.ones(len(ti), dtype=bool)
    measured[0] = bool(np.any(np.abs(t - a) <= tol))
    measured[-1] = False
    curve['amostra_medida'] = measured
    p = curve.D_original_uCcm2.to_numpy()
    e = curve.E_kVcm.to_numpy()
    if review.center == 'midrange':
        offset = 0.5 * (p.max() + p.min())
    elif review.center == 'mean':
        offset = float(np.trapezoid(p, ti) / review.period)
    elif review.center == 'none':
        offset = 0.0
    else:
        raise ValueError('Unknown centering method.')
    curve['D_uCcm2'] = p - offset
    n = len(ti) - 1
    imax = int(np.argmax(e[:-1]))
    imin = int(np.argmin(e[:-1]))
    if imax == imin or np.ptp(e) < 1e-12:
        raise ValueError('The field is constant.')
    direction = np.full(len(ti), -1, dtype=int)
    direction[_circular(imin, imax, n)] = 1
    direction[imax] = direction[imin] = 0
    direction[-1] = direction[0]
    curve['ramo'] = direction
    tu = np.linspace(a, b, len(ti))
    pu = np.interp(tu, ti, p)
    eu = np.interp(tu, ti, e)
    dt = tu[1] - tu[0]
    w = int(review.derivative_window)
    if w < 1 or w % 2 == 0 or w >= len(ti) // 3:
        raise ValueError('Derivative window must be odd, at least one, and smaller than N/3.')
    jraw = np.gradient(p, ti, edge_order=2)
    ju = (
        savgol_filter(pu, w, min(3, w - 1), deriv=1, delta=dt, mode='interp')
        if w >= 3
        else np.gradient(pu, dt, edge_order=2)
    )
    # dE/dt uses the same Savitzky-Golay window as J: the raw gradient of a noisy
    # field column amplifies sample-to-sample noise in the dielectric background term.
    deu = (
        savgol_filter(eu, w, min(3, w - 1), deriv=1, delta=dt, mode='interp')
        if w >= 3
        else np.gradient(eu, dt, edge_order=2)
    )
    der = np.interp(ti, tu, deu)
    j = np.interp(ti, tu, ju)
    mw = int(review.moving_window)
    if mw < 1 or mw > len(ti) // 3:
        raise ValueError('Moving-average window must lie between one and N/3.')
    jf = j.copy()
    derf = der.copy()
    if mw > 1:
        for sign in [-1, 1]:
            idx = np.flatnonzero(direction == sign)
            if len(idx) > 1 and np.any(np.diff(idx) > 1):
                cut = np.argmax(np.diff(idx))
                idx = np.r_[idx[cut + 1 :], idx[: cut + 1]]
            if len(idx):
                jf[idx] = uniform_filter1d(j[idx], size=mw, mode='nearest')
                derf[idx] = uniform_filter1d(der[idx], size=mw, mode='nearest')
    curve['dE_dt_kVcm_s'] = derf
    curve['J_bruta_uAcm2'] = jraw
    curve['J_derivada_uAcm2'] = j
    curve['J_uAcm2'] = jf
    curve['dD_dE_uCcm2_por_kVcm'] = np.divide(
        jf,
        der,
        out=np.full(len(der), np.nan),
        where=np.abs(der) > 0.02 * np.max(np.abs(der)),
    )
    curve['epsilon_diferencial_aparente'] = curve.dD_dE_uCcm2_por_kVcm * 1e-07 / EPS0
    if signal.area_mm2 and signal.thickness_nm:
        curve['C_diferencial_aparente_pF'] = (
            curve.epsilon_diferencial_aparente
            * EPS0
            * signal.area_mm2
            * 1e-06
            / (signal.thickness_nm * 1e-09)
            * 1000000000000.0
        )
    return (curve, float(offset))


def suggest_regions(c, r):
    e = c.E_kVcm.to_numpy()
    p = c.D_uCcm2.to_numpy()
    amp = np.ptp(e) / 2
    if amp <= 0:
        return
    center = (e.max() + e.min()) / 2
    r.rois = {}
    for key in FIT_KEYS:
        branch = DEFAULT_BRANCH[key]
        if key.startswith('Pr'):
            lo, hi = (-0.08 * amp, 0.08 * amp)
        elif key.startswith('Ec'):
            mask = (c.ramo.to_numpy() == branch) & (np.abs(e - center) < 0.85 * amp)
            if mask.any():
                ec = float(e[np.flatnonzero(mask)[np.argmin(np.abs(p[mask]))]])
            else:
                ec = center
            lo, hi = (ec - 0.07 * amp, ec + 0.07 * amp)
        elif key.endswith('+'):
            lo, hi = (center + 0.72 * amp, center + 0.92 * amp)
        else:
            lo, hi = (center - 0.92 * amp, center - 0.72 * amp)
        r.rois[key] = asdict(Region(float(lo), float(hi), 30, branch))
    suggest_baselines(c, r)
    r.peak_rois = {
        '1': [float(center - 0.65 * amp), float(center + 0.65 * amp)],
        '-1': [float(center - 0.65 * amp), float(center + 0.65 * amp)],
    }


def suggest_baselines(c, r):
    """Suggest only the J–E background; keep the reviewed P–E regions and peaks."""
    e = c.E_kVcm.to_numpy()
    emin, emax = (float(e.min()), float(e.max()))
    span = emax - emin
    r.baselines = {}
    for sign in [-1, 1]:
        r.baselines[str(sign)] = [
            asdict(Region(emin + 0.01 * span, emin + 0.06 * span, 30, sign)),
            asdict(Region(emax - 0.06 * span, emax - 0.01 * span, 30, sign)),
        ]


def selected_points(curve, region):
    region = Region(**region) if isinstance(region, dict) else region
    if region.branch not in (-1, 1):
        raise ValueError('Choose increasing (+1) or decreasing (−1).')
    if region.n < 3:
        raise ValueError('Each region requires at least three samples.')
    if region.hi <= region.lo:
        raise ValueError('The upper bound must exceed the lower bound.')
    mask = (
        (curve.ramo == region.branch)
        & curve.amostra_medida
        & (curve.E_kVcm >= region.lo)
        & (curve.E_kVcm <= region.hi)
    )
    idx = np.flatnonzero(mask)
    if len(idx) < 3:
        raise ValueError(
            f'Region [{region.lo:g}, {region.hi:g}] contains fewer than three measured samples in the selected branch.'
        )
    take = idx[np.unique(np.rint(np.linspace(0, len(idx) - 1, min(region.n, len(idx)))).astype(int))]
    return (curve.iloc[take].copy(), len(idx))


def linear_fit(x, y):
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    if len(x) < 3 or np.ptp(x) < 1e-12:
        raise ValueError('Insufficient field variation for a linear fit.')
    xc = float(x.mean())
    xs = float(np.std(x))
    z = (x - xc) / xs
    X = np.column_stack([z, np.ones(len(x))])
    beta = np.linalg.lstsq(X, y, rcond=None)[0]
    pred = X @ beta
    res = y - pred
    sse = float(res @ res)
    dof = len(x) - 2
    cov = sse / dof * np.linalg.inv(X.T @ X)
    transform = np.array([[1 / xs, 0], [-xc / xs, 1]])
    cov = transform @ cov @ transform.T
    a = float(beta[0] / xs)
    b = float(beta[1] - a * xc)
    sst = float(np.sum((y - y.mean()) ** 2))
    return {
        'a': a,
        'b': b,
        'a_se': float(np.sqrt(max(0, cov[0, 0]))),
        'b_se': float(np.sqrt(max(0, cov[1, 1]))),
        'cov_ab': float(cov[0, 1]),
        'R2': 1 - sse / sst if sst > 1e-28 else np.nan,
        'RMSE': float(np.sqrt(sse / len(x))),
        'n_usado': len(x),
        'E_min_usado_kVcm': float(x.min()),
        'E_max_usado_kVcm': float(x.max()),
    }


def fit_polarization(curve, review):
    rows = []
    points = []
    warnings = []
    for key in FIT_KEYS:
        try:
            region = review.rois[key]
            df, available = selected_points(curve, region)
            fit = linear_fit(df.E_kVcm, df.D_uCcm2)
            x0 = -fit['b'] / fit['a'] if abs(fit['a']) > 1e-14 else np.nan
            if key.startswith('Ec'):
                value = x0
                if np.isfinite(x0):
                    g = np.array([fit['b'] / fit['a'] ** 2, -1 / fit['a']])
                    cov = np.array(
                        [
                            [fit['a_se'] ** 2, fit['cov_ab']],
                            [fit['cov_ab'], fit['b_se'] ** 2],
                        ]
                    )
                    se = float(np.sqrt(max(0, g @ cov @ g)))
                else:
                    se = np.nan
                interpolated = fit['E_min_usado_kVcm'] <= x0 <= fit['E_max_usado_kVcm']
                if not interpolated:
                    warnings.append(f'{key}: root is extrapolated or undefined. Review the crossing region.')
            else:
                value = fit['b']
                se = fit['b_se']
                interpolated = fit['E_min_usado_kVcm'] <= 0 <= fit['E_max_usado_kVcm']
                if key.startswith('Pr') and (not interpolated):
                    warnings.append(f'{key}: E=0 lies outside the fit region (extrapolation).')
            fit.update(
                parametro=key,
                valor=value,
                erro_padrao=se,
                unidade='kV/cm' if key.startswith('Ec') else 'uC/cm2',
                ramo=int(region['branch']),
                n_pedido=int(region['n']),
                n_disponivel=available,
                ROI_min=region['lo'],
                ROI_max=region['hi'],
                interpolacao=bool(interpolated),
                status='ok',
            )
            if len(df) < region['n']:
                warnings.append(
                    f'{key}: used {len(df)} de {region["n"]} requested samples; limited by region size.'
                )
            df['ajuste'] = key
            df['D_predito_uCcm2'] = fit['a'] * df.E_kVcm + fit['b']
            df['residuo_uCcm2'] = df.D_uCcm2 - df.D_predito_uCcm2
            points.append(df)
            if key.endswith('+') and value < 0 or (key.endswith('-') and value > 0):
                warnings.append(f'{key}: unexpected sign; check branch and centering.')
            if key.startswith('Psat') and fit['R2'] < 0.95:
                warnings.append(f'{key}: nonlinear tail; its intercept does not demonstrate saturation.')
            rows.append(fit)
        except (ValueError, KeyError) as exc:
            rows.append({'parametro': key, 'status': str(exc), 'valor': np.nan})
            warnings.append(f'{key}: {exc}')
    return (
        pd.DataFrame(rows),
        pd.concat(points, ignore_index=True) if points else pd.DataFrame(),
        warnings,
    )


def fit_baseline(curve, review):
    rows = []
    points = []
    warn = []
    c = curve.copy()
    valid = {}
    for sign in [1, -1]:
        try:
            blocks = []
            available = 0
            asked = 0
            for i, region in enumerate(review.baselines[str(sign)]):
                pts, nav = selected_points(c, region)
                pts['ROI'] = i + 1
                blocks.append(pts)
                available += nav
                asked += region['n']
            pts = pd.concat(blocks).drop_duplicates('t_s').sort_values('t_s')
            fit = linear_fit(pts.E_kVcm, pts.J_uAcm2)
            fit.update(
                ramo=sign,
                n_pedido=asked,
                n_disponivel=available,
                status='ok',
                sigma_aparente_Sm=fit['a'] * 1e-07,
            )
            if fit['R2'] < 0.8:
                warn.append(
                    f'J background, branch {sign:+}: low R²; slope may be unresolved or the region may be nonlinear.'
                )
            pts['J_predito_uAcm2'] = fit['a'] * pts.E_kVcm + fit['b']
            pts['residuo_uAcm2'] = pts.J_uAcm2 - pts.J_predito_uAcm2
            rows.append(fit)
            points.append(pts)
            valid[sign] = fit
            if fit['n_usado'] < asked:
                warn.append(f'J branch {sign:+}: {fit["n_usado"]}/{asked} available samples in the regions.')
            if not pts.E_kVcm.min() < 0 < pts.E_kVcm.max():
                warn.append(f'J branch {sign:+}: the regions do not cover both field polarities.')
        except (ValueError, KeyError) as exc:
            rows.append({'ramo': sign, 'status': str(exc)})
            warn.append(f'J background, branch {sign:+}: {exc}')
    for col in [
        'J_fundo_ramos_uAcm2',
        'J_cond_ramos_uAcm2',
        'J_intercepto_ramos_uAcm2',
    ]:
        c[col] = np.nan
    for sign, fit in valid.items():
        mask = c.ramo == sign
        c.loc[mask, 'J_fundo_ramos_uAcm2'] = fit['a'] * c.loc[mask, 'E_kVcm'] + fit['b']
        c.loc[mask, 'J_cond_ramos_uAcm2'] = fit['a'] * c.loc[mask, 'E_kVcm']
        c.loc[mask, 'J_intercepto_ramos_uAcm2'] = fit['b']
    c['J_residual_ramos_uAcm2'] = c.J_uAcm2 - c.J_fundo_ramos_uAcm2
    params = {}
    if len(valid) == 2:
        pts = pd.concat(points).drop_duplicates('t_s')
        E = pts.E_kVcm.to_numpy() * 100000.0
        rate = pts.dE_dt_kVcm_s.to_numpy() * 100000.0
        J = pts.J_uAcm2.to_numpy() * 0.01
        scales = np.array([np.max(np.abs(E)), np.max(np.abs(rate)), 1.0])
        X = np.column_stack([E, rate, np.ones(len(E))]) / scales
        if np.linalg.matrix_rank(X) < 3 or np.linalg.cond(X) > 100000.0:
            warn.append('The joint separation is unidentifiable in the selected regions.')
        else:
            b = np.linalg.lstsq(X, J, rcond=None)[0] / scales
            sigma, epsilon, J0 = b
            res = J - np.column_stack([E, rate, np.ones(len(E))]) @ b
            cov = np.linalg.inv(X.T @ X) * float(res @ res) / max(1, len(E) - 3)
            ses = np.sqrt(np.maximum(0, np.diag(cov))) / scales
            params = {
                'sigma_conjunto_Sm': float(sigma),
                'epsilon_r_conjunto': float(epsilon / EPS0),
                'J0_conjunto_uAcm2': float(J0 / 0.01),
                'sigma_conjunto_se_Sm': float(ses[0]),
                'epsilon_r_conjunto_se': float(ses[1] / EPS0),
                'J0_conjunto_se_uAcm2': float(ses[2] / 0.01),
                'RMSE_conjunto_uAcm2': float(np.sqrt(np.mean(res**2)) / 0.01),
                'condicao_matriz_conjunto': float(np.linalg.cond(X)),
            }
            c['J_cond_conjunto_uAcm2'] = sigma * c.E_kVcm * 100000.0 / 0.01
            c['J_diel_conjunto_uAcm2'] = epsilon * c.dE_dt_kVcm_s * 100000.0 / 0.01
            c['J_offset_conjunto_uAcm2'] = J0 / 0.01
            c['J_fundo_conjunto_uAcm2'] = (
                c.J_cond_conjunto_uAcm2 + c.J_diel_conjunto_uAcm2 + c.J_offset_conjunto_uAcm2
            )
            c['J_residual_conjunto_uAcm2'] = c.J_uAcm2 - c.J_fundo_conjunto_uAcm2
            for prefix in ['cond', 'diel', 'offset', 'residual']:
                col = f'J_{prefix}_conjunto_uAcm2'
                integ = cumulative_trapezoid(c[col], c.t_s, initial=0)
                c[f'D_{prefix}_integrada_uCcm2'] = integ
                params[f'Q_{prefix}_ciclo_uCcm2'] = float(integ[-1])
                params[f'Q_{prefix}_absoluta_ciclo_uCcm2'] = float(np.trapezoid(np.abs(c[col]), c.t_s))
            dc = c.D_residual_integrada_uCcm2.to_numpy()
            c['D_residual_centrada_uCcm2'] = dc - 0.5 * (dc.max() + dc.min())
            ks = [valid[s]['a'] for s in [1, -1]]
            asym = abs(ks[0] - ks[1]) / max(abs(ks[0]), abs(ks[1]), 1e-30)
            params['assimetria_inclinacao_J_rel'] = float(asym)
            if asym > 0.3:
                warn.append(
                    'Branch slopes differ by more than 30%; a common conductivity is a weak approximation.'
                )
            if sigma < 0 or epsilon < 0:
                warn.append('Negative σ or ε in the joint fit. Review regions, polarity, phase and model.')
    for sign in [1, -1]:
        rate = c.loc[c.ramo == sign, 'dE_dt_kVcm_s'].to_numpy()
        if len(rate):
            cv = float(np.std(rate) / max(abs(np.mean(rate)), 1e-30))
            params[f'CV_taxa_ramo_{sign:+}'] = cv
            if cv > 0.15:
                warn.append(
                    f'Variable dE/dt in branch {sign:+}; a constant intercept is not equivalent to a linear dielectric term. Use the joint model.'
                )
    return (
        c,
        pd.DataFrame(rows),
        pd.concat(points, ignore_index=True) if points else pd.DataFrame(),
        params,
        warn,
    )


def residual_peaks(c, review):
    rows = []
    col = 'J_residual_ramos_uAcm2'
    if col not in c:
        return pd.DataFrame()
    for sign in [1, -1]:
        bounds = review.peak_rois.get(str(sign), [-np.inf, np.inf])
        mask = (
            (c.ramo == sign)
            & (c.E_kVcm >= bounds[0])
            & (c.E_kVcm <= bounds[1])
            & (np.arange(len(c)) < len(c) - 1)
        )
        part = c[mask].copy()
        if len(part) < 7:
            continue
        indexes = part.index.to_numpy()
        if len(indexes) > 1 and np.any(np.diff(indexes) > 1):
            cut = np.argmax(np.diff(indexes))
            part = pd.concat([part.iloc[cut + 1 :], part.iloc[: cut + 1]])
        x = part.E_kVcm.to_numpy()
        y = sign * part[col].to_numpy()
        tt = part.t_s.to_numpy().copy()
        if not np.isfinite(y).all():
            continue
        tt = np.where(tt < tt[0], tt + review.period, tt)
        noise = 1.4826 * np.median(np.abs(np.diff(y) - np.median(np.diff(y)))) / np.sqrt(2)
        floor = max(1e-12, 0.0001 * float(np.nanpercentile(np.abs(c.J_uAcm2), 95)))
        prominence = max(5 * noise, 0.08 * np.ptp(y), floor)
        peaks, props = find_peaks(y, prominence=prominence)
        candidates = [(i, p) for i, p in enumerate(peaks) if y[p] > max(5 * noise, floor)]
        if not candidates:
            rows.append(
                {
                    'ramo': sign,
                    'status': 'no resolved internal peak within ROI',
                    'Q_residual_ROI_uCcm2': float(np.trapezoid(part[col], tt)),
                    'ROI_min_kVcm': bounds[0],
                    'ROI_max_kVcm': bounds[1],
                }
            )
            continue
        i, p = max(candidates, key=lambda z: props['prominences'][z[0]])
        widths, _, left, right = peak_widths(y, [p], rel_height=0.5)
        xl = float(np.interp(left[0], np.arange(len(x)), x))
        xr = float(np.interp(right[0], np.arange(len(x)), x))
        rows.append(
            {
                'ramo': sign,
                'status': 'residual peak; physical origin requires validation',
                'E_pico_kVcm': float(x[p]),
                'J_pico_uAcm2': float(part[col].iloc[p]),
                'proeminencia_uAcm2': float(props['prominences'][i]),
                'largura_meia_proeminencia_kVcm': abs(xr - xl),
                'E_esquerda_meia_proem_kVcm': xl,
                'E_direita_meia_proem_kVcm': xr,
                'Q_residual_ROI_uCcm2': float(np.trapezoid(part[col], tt)),
                'ROI_min_kVcm': bounds[0],
                'ROI_max_kVcm': bounds[1],
                'n_ROI': len(part),
                'ruido_estimado_uAcm2': float(noise),
            }
        )
    return pd.DataFrame(rows)


def analyze_review(signal, review):
    c, offset = extract_loop(signal, review)
    warnings = list(signal.warnings)
    fits, points, w = fit_polarization(c, review)
    warnings.extend(w)
    c, baselines, bpoints, params, w = fit_baseline(c, review)
    warnings.extend(w)
    c, bgfits, bgpoints, bgpairs, bgparams, w, prefitted = analyze_background(c, review, signal)
    warnings.extend(w)
    peaks = residual_peaks(c, review)
    peak_details = {}
    c, peak_fits, peak_fit_points, pvparams, w = analyze_peaks(c, review, prefitted, peak_details)
    warnings.extend(w)
    e = c.E_kVcm.to_numpy()
    p = c.D_uCcm2.to_numpy()
    t = c.t_s.to_numpy()
    closure = float(abs(p[-1] - p[0]) / max(np.ptp(p), 1e-30))
    eclose = float(abs(e[-1] - e[0]) / np.ptp(e))
    Tdiff = abs(review.period / signal.period - 1)
    work = float(np.sum((e[1:] + e[:-1]) * 0.5 * np.diff(p)) * 0.001)
    closed = work + float(0.5 * (e[0] + e[-1]) * (p[0] - p[-1]) * 0.001)
    workJ = float(np.trapezoid(c.J_bruta_uAcm2 * e, t) * 0.001)
    c.D_original_uCcm2.to_numpy()
    summary = {
        'id': signal.source.uid,
        'sha256': signal.source.sha256,
        'arquivo': signal.source.name,
        'origem': signal.source.origin,
        'amostra': signal.metadata['sample'],
        'f_Hz': 1 / review.period,
        'Emax_kVcm': float(np.ptp(e) / 2),
        'f_header_Hz': signal.metadata.get('f_header_Hz'),
        'E_positivo_max_kVcm': float(e.max()),
        'E_negativo_min_kVcm': float(e.min()),
        'E_centro_kVcm': float((e.max() + e.min()) / 2),
        't0_s': review.start,
        'T_s': review.period,
        'N_periodo': len(c),
        'N_medidos_ajustaveis': int(c.amostra_medida.sum()),
        'offset_D_uCcm2': offset,
        'centro': review.center,
        'Pmax_uCcm2': float(np.ptp(p) / 2),
        'P_em_Emax_mais_uCcm2': float(p[np.argmax(e)]),
        'P_em_Emax_menos_uCcm2': float(p[np.argmin(e)]),
        'fechamento_D_rel': closure,
        'fechamento_E_rel': eclose,
        'desvio_T_sugerido_rel': Tdiff,
        'W_caminho_assinado_Jcm3': work,
        'W_ciclo_fechado_assinado_Jcm3': closed,
        'W_ciclo_fechado_modulo_Jcm3': abs(closed),
        'W_Jbruta_integral_assinado_Jcm3': workJ,
        'N_media_movel': review.moving_window,
        'N_derivada': review.derivative_window,
        'espessura_nm': signal.thickness_nm,
        'area_mm2': signal.area_mm2,
        'cref_nF': signal.metadata.get('cref_aplicado_nF'),
        'modo_tensao': signal.source.config.voltage_mode,
        'fonte_polarizacao': signal.source.config.polarization_source,
        'ganho_tensao': signal.source.config.voltage_gain,
        'ganho_carga': signal.source.config.charge_gain,
        'ganho_tempo': signal.source.config.time_gain,
        'origem_D': signal.metadata['origem_D'],
        'origem_E': signal.metadata.get('origem_E', ''),
        'formato_origem': signal.metadata.get('source_format', ''),
        'ciclo_acumulado': signal.metadata.get('cycle_count')
        if signal.metadata.get('cycle_count') is not None
        else np.nan,
        'periodo_confirmado': review.period_confirmed,
        'ajustes_confirmados': review.fits_confirmed,
        'fundo_confirmado': review.baseline_confirmed,
        'aprovado': review.approved,
        'notas_usuario': review.notes,
    }
    for row in fits.to_dict('records'):
        key = row['parametro'].replace('+', '_mais').replace('-', '_menos')
        unit = 'kVcm' if key.startswith('Ec') else 'uCcm2'
        summary[f'{key}_fit_{unit}'] = row.get('valor', np.nan)
        summary[f'{key}_fit_se_{unit}'] = row.get('erro_padrao', np.nan)
    for prefix, unit in [('Ec', 'kVcm'), ('Pr', 'uCcm2'), ('Psat', 'uCcm2')]:
        a = summary.get(f'{prefix}_mais_fit_{unit}', np.nan)
        b = summary.get(f'{prefix}_menos_fit_{unit}', np.nan)
        summary[f'Delta_abs_{prefix}_{unit}'] = float(abs(a) - abs(b))
        summary[f'{prefix}_centro_fit_{unit}'] = float((a + b) / 2)
        summary[f'{prefix}_semiabertura_fit_{unit}'] = float(abs(a - b) / 2)
        if prefix == 'Pr':
            summary['Delta_abs_Pr_original_uCcm2'] = float(abs(a + offset) - abs(b + offset))
    summary['E_bias_convencao_kVcm'] = -summary.get('Ec_centro_fit_kVcm', np.nan)
    for row in baselines.to_dict('records'):
        sign = 'mais' if row['ramo'] == 1 else 'menos'
        for key in ['a', 'b', 'R2', 'RMSE', 'sigma_aparente_Sm']:
            summary[f'J_fundo_{key}_{sign}'] = row.get(key, np.nan)
    if closure > 0.03:
        warnings.append('D closure error exceeds 3%. Integrals can contain drift; closure was not forced.')
    if eclose > 0.05 or Tdiff > 0.05:
        warnings.append(
            'The selected period does not match field repetition well. Check t₀ and T before interpretation.'
        )
    if len(c) < 100:
        warnings.append('Fewer than 100 measured samples per period: peak resolution is limited.')
    if e.min() >= 0 or e.max() <= 0:
        warnings.append('Unipolar field: both coercive crossings and bipolar remanences may not exist.')
    if review.center != 'none':
        warnings.append(
            'Pr and vertical asymmetry depend on centering. Inspect the original values and offset as well.'
        )
    summary.update(params)
    summary.update(bgparams)
    summary.update(pvparams)
    for row in peaks.to_dict('records'):
        key = 'mais' if row['ramo'] == 1 else 'menos'
        for name in [
            'E_pico_kVcm',
            'J_pico_uAcm2',
            'Q_residual_ROI_uCcm2',
            'largura_meia_proeminencia_kVcm',
        ]:
            summary[f'{name}_{key}'] = row.get(name, np.nan)
    summary.update(physical_extensions(c, summary, signal, baselines))
    if summary.get('observacoes_energia'):
        warnings.append(summary['observacoes_energia'])
    summary['avisos'] = ' | '.join(dict.fromkeys(warnings))
    return Result(
        signal,
        copy.deepcopy(review),
        c,
        summary,
        fits,
        points,
        baselines,
        bpoints,
        peaks,
        list(dict.fromkeys(warnings)),
        peak_fits=peak_fits,
        peak_fit_points=peak_fit_points,
        peak_components=peak_details.get('components', pd.DataFrame()),
        peak_covariance=peak_details.get('covariance', pd.DataFrame()),
        peak_component_curves=peak_details.get('component_curves', pd.DataFrame()),
        peak_comparison=pd.DataFrame(review.peak_fit.get('comparison', [])),
        background_fits=bgfits,
        background_points=bgpoints,
        background_pairs=bgpairs,
    )


def roi_sensitivity(result):
    """Explicit width/N perturbations: a robustness diagnostic, not a confidence interval."""
    rows = []
    for key, region in result.review.rois.items():
        reference = result.fits[result.fits.parametro == key].iloc[0].get('valor', np.nan)
        for width, nfactor in [(0.8, 1.0), (1.2, 1.0), (1.0, 0.5), (1.0, 1.5)]:
            r = copy.deepcopy(result.review)
            mid = (region['lo'] + region['hi']) / 2
            half = (region['hi'] - region['lo']) / 2 * width
            r.rois = {
                key: {
                    **region,
                    'lo': mid - half,
                    'hi': mid + half,
                    'n': max(3, int(round(region['n'] * nfactor))),
                }
            }
            fits, _, _ = fit_polarization(result.curve, r)
            row = fits[fits.parametro == key].iloc[0]
            rows.append(
                {
                    'tipo': 'PE',
                    'parametro': key,
                    'fator_largura': width,
                    'fator_N': nfactor,
                    'valor_referencia': reference,
                    'valor': row.get('valor', np.nan),
                    'diferenca': row.get('valor', np.nan) - reference,
                    'status': row.status,
                    'n_usado': row.get('n_usado', 0),
                    'R2': row.get('R2', np.nan),
                }
            )
    for width in [0.8, 1.2]:
        r = copy.deepcopy(result.review)
        for regions in r.baselines.values():
            for region in regions:
                mid = (region['lo'] + region['hi']) / 2
                half = (region['hi'] - region['lo']) / 2 * width
                region.update(lo=mid - half, hi=mid + half)
        _, _, _, params, _ = fit_baseline(result.curve, r)
        for key in ['sigma_conjunto_Sm', 'epsilon_r_conjunto', 'J0_conjunto_uAcm2']:
            reference = result.summary.get(key, np.nan)
            value = params.get(key, np.nan)
            rows.append(
                {
                    'tipo': 'JE',
                    'parametro': key,
                    'fator_largura': width,
                    'fator_N': 1.0,
                    'valor_referencia': reference,
                    'valor': value,
                    'diferenca': value - reference,
                    'status': 'diagnostic',
                }
            )
    result.sensitivity = pd.DataFrame(rows)
    return result.sensitivity


def save_session(project, reviews, path, selected=None, view_state=None):
    save_project(
        project,
        path,
        {
            'workflow_version': 6,
            'reviews': {k: asdict(v) for k, v in reviews.items()},
            'selected': list(selected or []),
            'view_state': view_state or {},
        },
    )


def load_session(path):
    project, state = load_project(path)
    reviews = {k: Review.from_dict(v) for k, v in state.get('reviews', {}).items()}
    project.workflow_view_state = state.get('view_state', {})
    return (project, reviews, set(state.get('selected', state.get('selected_ids', []))))


def safe_name(value):
    value = re.sub('[^A-Za-z0-9._-]+', '_', str(value)).strip('._')
    return value[:100] or 'curva'


def write_txt(frame, path, description=''):
    path = Path(path)
    with path.open('w', encoding='utf-8', newline='') as f:
        if description:
            f.write('# ' + description.replace('\n', '\n# ') + '\n')
        export_frame(frame).to_csv(
            f,
            sep='\t',
            quoting=csv.QUOTE_NONNUMERIC,
            index=False,
            na_rep='NaN',
            float_format='%.12g',
            lineterminator='\n',
        )


def export_results(results, folder, categories, figures=True, trend=None, include_summary=True):
    """Each category becomes an independent TXT per file; PNG plots without a hidden aggregate CSV."""
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    if not results:
        raise ValueError('Select at least one analyzed curve to export.')
    kinds = ['PE', 'JE'] if figures is True else list(figures) if figures else []
    files = []

    def savefig(fig, path):
        FigureCanvasAgg(fig)
        fig.savefig(path, dpi=180, bbox_inches='tight')
        files.append(path)

    for result in results:
        stem = safe_name(Path(result.signal.source.name).stem) + '_' + result.signal.source.uid[:7]
        for key in categories:
            if key == 'raw':
                frame = result.signal.data
            elif key == 'parameters':
                frame = pd.DataFrame([result.summary])
            elif key == 'rois':
                frame = pd.DataFrame(
                    [dict(tipo='PE', nome=k, **v) for k, v in result.review.rois.items()]
                    + [
                        dict(tipo='JE', nome=f'{s}_ROI{i + 1}', **v)
                        for s, vs in result.review.baselines.items()
                        for i, v in enumerate(vs)
                    ]
                )
            else:
                frame = getattr(result, key, None)
            if frame is None:
                continue
            path = folder / f'{stem}__{key}.txt'
            write_txt(
                frame,
                path,
                'FEHysteresisLab 1.0 — tab-separated; decimal point; units in column names. '
                + result.summary['avisos'],
            )
            files.append(path)
        if kinds:
            for kind in kinds:
                fig = Figure(figsize=(8, 5))
                ax = fig.add_subplot(111)
                draw_result(ax, result, kind)
                savefig(fig, folder / f'{stem}__{kind}.png')
    if include_summary:
        path = folder / 'selected_summary.txt'
        write_txt(pd.DataFrame([r.summary for r in results]), path)
        files.append(path)
    if kinds:
        for kind in [k for k in ['PE', 'JE'] if k in kinds]:
            fig = Figure(figsize=(9, 6))
            ax = fig.add_subplot(111)
            for result in results:
                c = result.curve
                ax.plot(
                    c.E_kVcm,
                    c.D_uCcm2 if kind == 'PE' else c.J_uAcm2,
                    lw=1,
                    label=f'{result.signal.metadata["sample"]} | {format_frequency(result.summary["f_Hz"])} | {result.summary["Emax_kVcm"]:g} kV/cm',
                )
            ax.set(
                xlabel='E (kV/cm)',
                ylabel='D (µC/cm²)' if kind == 'PE' else 'J (µA/cm²)',
                title=f'{kind} — selected curves',
            )
            ax.grid(alpha=0.2)
            ax.legend(fontsize=6, loc='upper left', bbox_to_anchor=(1.02, 1), borderaxespad=0)
            savefig(fig, folder / f'Overlay_{kind}.png')
    if trend is not None and (not trend.empty):
        path = folder / 'trend_fit.txt'
        write_txt(trend, path)
        files.append(path)
    return files


def draw_result(ax, result, kind):
    c = result.curve
    if kind == 'PE':
        ax.plot(c.E_kVcm, c.D_uCcm2, color='#19466b', lw=1.5, label='Centered D')
        for _, fit in result.fits.iterrows():
            if fit.get('status') != 'ok':
                continue
            pts = result.fit_points[result.fit_points.ajuste == fit.parametro]
            (line,) = ax.plot(pts.E_kVcm, pts.D_predito_uCcm2, lw=2, label=fit.parametro)
            ax.scatter(pts.E_kVcm, pts.D_uCcm2, s=9, color=line.get_color(), alpha=0.65)
        ax.set(xlabel='E (kV/cm)', ylabel='D (µC/cm²)')
    elif kind == 'JE':
        ax.plot(c.E_kVcm, c.J_uAcm2, color='#19466b', lw=1, label='Filtered J')
        for col, label in [
            ('J_fundo_ramos_uAcm2', 'Branch backgrounds'),
            ('J_residual_ramos_uAcm2', 'Branch residuals'),
            ('J_cond_conjunto_uAcm2', 'Joint-model conduction'),
            ('J_diel_conjunto_uAcm2', 'Joint-model dielectric contribution'),
        ]:
            if col in c:
                ax.plot(c.E_kVcm, c[col], lw=1, label=label)
        ax.set(xlabel='E (kV/cm)', ylabel='J (µA/cm²)')
    else:
        raise ValueError('Only PE and JE figures are supported in this edition.')
    ax.set_title(
        f'{result.signal.metadata["sample"]} | {format_frequency(result.summary["f_Hz"])} | {result.summary["Emax_kVcm"]:g} kV/cm',
        fontsize=10,
    )
    ax.axhline(0, color='.6', lw=0.6)
    ax.axvline(0, color='.6', lw=0.6)
    ax.grid(alpha=0.2)
    ax.legend(fontsize=7, loc='upper left', bbox_to_anchor=(1.02, 1), borderaxespad=0)
