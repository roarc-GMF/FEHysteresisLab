"""Optional J(E) background: effective separation per branch and variable projection.

The shared mode assumes a memoryless g(E) and epsilon_d(E). The independent mode
estimates only the total background and does not invent a conduction/capacitance split.
Interpolated points serve diagnostics only; only measured samples enter the fit.
"""

from __future__ import annotations
from .export_schema import english_column
import copy
from pathlib import Path
import numpy as np
import pandas as pd
from scipy.optimize import least_squares
from scipy.integrate import cumulative_trapezoid
from .peakfit import (
    configuration as peak_configuration,
    pseudo_voigt,
    _fit_one,
    branch_order,
)

EPS0 = 8.8541878128e-12


def configuration(review):
    saved = getattr(review, 'background_fit', {}) or {}
    out = dict(
        mode='off',
        degree=3,
        epsilon_degree=0,
        n=600,
        margin=0.02,
        manual_regions=False,
        refine=False,
        exclusions={},
    )
    out.update(copy.deepcopy(saved))
    peak = peak_configuration(review)
    for sign in (1, -1):
        branch = peak['branches'][str(sign)]
        bounds = (
            [branch['lo'], branch['hi']]
            if branch['mode'] == 'fit'
            else review.peak_rois.get(str(sign), [-300.0, 300.0])
        )
        default = dict(enabled=True, lo=float(bounds[0]), hi=float(bounds[1]))
        default.update(out['exclusions'].get(str(sign), {}))
        out['exclusions'][str(sign)] = default
    return out


def _take(indexes, n):
    indexes = np.asarray(indexes, dtype=int)
    return (
        indexes
        if n == 0 or len(indexes) <= n
        else indexes[np.unique(np.rint(np.linspace(0, len(indexes) - 1, n)).astype(int))]
    )


def _mask_peak(e, cfg, signs):
    mask = np.zeros(len(e), dtype=bool)
    for sign in signs:
        ex = cfg['exclusions'][str(sign)]
        if ex['enabled']:
            if not np.isfinite(ex['lo'] + ex['hi']) or ex['lo'] >= ex['hi']:
                raise ValueError('Peak exclusion: minimum field must be smaller than maximum field.')
            mask |= (e >= ex['lo']) & (e <= ex['hi'])
    return mask


def _design(e, rate, branch, cfg, escale, rscale):
    z = np.asarray(e) / escale
    poly = np.polynomial.polynomial.polyvander(z, int(cfg['degree']))
    if cfg['mode'] == 'independent':
        return np.column_stack([poly * (np.asarray(branch) == sign)[:, None] for sign in (1, -1)])
    diel = (
        np.polynomial.polynomial.polyvander(z, int(cfg['epsilon_degree']))
        * np.asarray(rate)[:, None]
        / rscale
    )
    return np.column_stack([poly, diel])


def _solve(x, y):
    if len(y) <= x.shape[1] + 4 or np.linalg.matrix_rank(x) < x.shape[1] or np.linalg.cond(x) > 10000000.0:
        raise ValueError('Background is unidentifiable. Expand its regions or reduce the polynomial degree.')
    return np.linalg.lstsq(x, y, rcond=None)[0]


def paired_diagnostic(c, review, cfg):
    arrays = []
    for sign in (1, -1):
        part = (
            c[(c.ramo == sign) & c.amostra_medida]
            .sort_values('E_kVcm')
            .groupby('E_kVcm', as_index=False)
            .mean(numeric_only=True)
        )
        if len(part) < 8:
            return pd.DataFrame()
        arrays.append(part)
    lo = max((p.E_kVcm.min() for p in arrays))
    hi = min((p.E_kVcm.max() for p in arrays))
    if hi <= lo:
        return pd.DataFrame()
    grid = np.linspace(lo, hi, min(500, min((len(p) for p in arrays))))
    j1, j2 = [np.interp(grid, p.E_kVcm, p.J_uAcm2) for p in arrays]
    s1, s2 = [np.interp(grid, p.E_kVcm, p.dE_dt_kVcm_s) for p in arrays]
    excluded = _mask_peak(grid, cfg, (1, -1))
    den = s1 - s2
    valid = ~excluded & (s1 > 0) & (s2 < 0) & (np.abs(den) > 0.2 * np.median(np.abs(den)))
    span = float(c.E_kVcm.max() - c.E_kVcm.min())
    valid &= (grid > c.E_kVcm.min() + cfg['margin'] * span) & (grid < c.E_kVcm.max() - cfg['margin'] * span)
    g = np.divide(s1 * j2 - s2 * j1, den, out=np.full(len(grid), np.nan), where=valid)
    eps = np.divide(j1 - j2, den, out=np.full(len(grid), np.nan), where=valid) * 1e-07 / EPS0
    return pd.DataFrame(
        dict(
            E_kVcm=grid,
            J_crescente_uAcm2=j1,
            J_decrescente_uAcm2=j2,
            taxa_crescente_kVcm_s=s1,
            taxa_decrescente_kVcm_s=s2,
            excluido_pico=excluded,
            comparacao_valida=valid,
            g_estimado_uAcm2=g,
            epsilon_r_estimado=eps,
        )
    )


def _joint(c, review, cfg, x, initial, eligible, base_indexes, escale, rscale):
    """Eliminate the linear coefficients by least squares at every peak-fit step."""
    from .multipeak import enabled, joint_background

    if enabled(review):
        return joint_background(c, review, cfg, x, initial, eligible, base_indexes, escale, rscale)
    pcfg = peak_configuration(review)
    if pcfg['source'] != 'background':
        raise ValueError('Select Advanced background as the peak source before joint refinement.')
    if any((pcfg['branches'][str(s)]['mode'] == 'off' for s in (1, -1))):
        raise ValueError(
            'Review both peak branches before joint refinement: fit a peak or select No visible peak.'
        )
    if pcfg['window'] != 1:
        raise ValueError(
            'Joint refinement requires a peak moving-average window of one; J–E filtering is already shared.'
        )
    e = c.E_kVcm.to_numpy()
    raw = c.J_uAcm2.to_numpy()
    branches = c.ramo.to_numpy()
    residual = raw - x @ initial
    specs = []
    indexes = list(base_indexes) if cfg['manual_regions'] else []
    p0 = []
    lower = []
    upper = []
    if not cfg['manual_regions']:
        for sign in (1, -1):
            bc = pcfg['branches'][str(sign)]
            mask = eligible & (branches == sign)
            if bc['mode'] == 'fit':
                mask &= ~((e >= bc['lo']) & (e <= bc['hi']))
            idx, _ = branch_order(c, sign, review.period)
            indexes.extend(_take(idx[mask[idx]], int(cfg['n'])))
    yscale = max(np.ptp(raw[eligible]), 1e-10)
    for sign in (1, -1):
        bc = pcfg['branches'][str(sign)]
        if bc['mode'] == 'none':
            continue
        if bc['mode'] != 'fit':
            raise ValueError('Unrecognized peak status.')
        if not cfg['exclusions'][str(sign)]['enabled']:
            raise ValueError('Enable a background exclusion for each branch containing a peak to fit.')
        lo, hi = (float(bc['lo']), float(bc['hi']))
        roi = eligible & (branches == sign) & (e >= lo) & (e <= hi)
        ii = _take(np.flatnonzero(roi), int(bc['n']))
        if len(ii) < 16:
            raise ValueError('Refinement: fewer than 16 measured peak samples away from turning points.')
        indexes.extend(ii)
        row, *_ = _fit_one(
            c,
            residual,
            residual,
            {**bc, 'baseline': 'zero'},
            sign,
            review.period,
            1,
            'branch',
        )
        polarity = int(bc.get('polarity', sign))
        width = max(row['FWHM_kVcm'], (hi - lo) / 30.0)
        spacing = np.median(np.diff(np.unique(np.sort(e[ii]))))
        wmin = max(2 * spacing / escale, 1e-05)
        specs.append((sign, polarity, lo, hi))
        p0.extend(
            [
                abs(row['altura_uAcm2']) / yscale,
                row['E_centro_kVcm'] / escale,
                width / escale,
                row['eta_L'],
            ]
        )
        lower.extend([0.0, lo / escale, wmin, 0.0])
        upper.extend([100.0, hi / escale, 1.5 * (hi - lo) / escale, 1.0])
    if not specs:
        return (initial, {}, np.asarray(base_indexes, dtype=int), None, 0)
    take = np.unique(indexes)
    xx = x[take]
    yy = raw[take]

    def peak_values(params, idx):
        values = np.zeros(len(idx))
        bb = branches[idx]
        for k, (sign, polarity, lo, hi) in enumerate(specs):
            a, mu, w, eta = params[4 * k : 4 * k + 4]
            mask = bb == sign
            values[mask] = pseudo_voigt(e[idx][mask], polarity * yscale * a, escale * mu, escale * w, eta)
        return values

    def residual_function(params):
        peak = peak_values(params, take)
        beta = np.linalg.lstsq(xx, yy - peak, rcond=None)[0]
        return (xx @ beta + peak - yy) / yscale

    p0 = np.clip(p0, np.array(lower) + 1e-09, np.array(upper) - 1e-09)
    fit = least_squares(
        residual_function,
        p0,
        bounds=(lower, upper),
        max_nfev=700,
        ftol=1e-09,
        xtol=1e-09,
        gtol=1e-09,
    )
    if not fit.success:
        raise ValueError('Joint refinement did not converge; the initial background was retained.')
    beta = np.linalg.lstsq(xx, yy - peak_values(fit.x, take), rcond=None)[0]
    pj = np.empty((len(take), len(fit.x)))
    for k in range(len(fit.x)):
        delta = 1e-05 * max(abs(fit.x[k]), 0.01)
        pa = fit.x.copy()
        pb = fit.x.copy()
        pa[k] += delta
        pb[k] -= delta
        pj[:, k] = (peak_values(pa, take) - peak_values(pb, take)) / (2 * delta * yscale)
    jac = np.column_stack([xx, pj])
    cov = None
    interior = np.all(fit.x - np.array(lower) > 1e-06) & np.all(np.array(upper) - fit.x > 1e-06)
    if (
        review.moving_window == 1
        and interior
        and (np.linalg.matrix_rank(jac) == jac.shape[1])
        and (np.linalg.cond(jac) < 10000000.0)
    ):
        rr = residual_function(fit.x)
        cov = np.linalg.inv(jac.T @ jac) * float(rr @ rr) / max(1, len(take) - jac.shape[1])
    prefit = {}
    for k, (sign, polarity, lo, hi) in enumerate(specs):
        a, mu, w, eta = fit.x[4 * k : 4 * k + 4]
        transform = np.diag([polarity * yscale, escale, escale, 1.0])
        block = (
            None
            if cov is None
            else transform
            @ cov[
                xx.shape[1] + 4 * k : xx.shape[1] + 4 * k + 4,
                xx.shape[1] + 4 * k : xx.shape[1] + 4 * k + 4,
            ]
            @ transform
        )
        prefit[sign] = dict(
            height=polarity * yscale * a,
            center=escale * mu,
            fwhm=escale * w,
            eta=eta,
            covariance=block,
            indexes=take[(branches[take] == sign) & (e[take] >= lo) & (e[take] <= hi)],
        )
    bgcov = None if cov is None else cov[: xx.shape[1], : xx.shape[1]] * yscale**2
    return (beta, prefit, take, bgcov, int(fit.nfev))


def analyze_background(curve, review, signal=None):
    cfg = configuration(review)
    c = curve.copy()
    params = {}
    warnings = []
    empty = (c, pd.DataFrame(), pd.DataFrame(), pd.DataFrame(), params, warnings, {})
    if cfg['mode'] == 'off':
        return empty
    try:
        if cfg['mode'] not in ('paired', 'independent'):
            raise ValueError('Unknown background mode.')
        if int(cfg['degree']) not in range(1, 6) or int(cfg['epsilon_degree']) not in range(3):
            raise ValueError('Allowed polynomial degrees: 1–5 for g(E); 0–2 for permittivity.')
        n = int(cfg['n'])
        if n != 0 and n < 16:
            raise ValueError('Background N must be zero (all samples) or at least 16.')
        if not 0 <= float(cfg['margin']) < 0.2:
            raise ValueError('Turning-point margin must be between zero and 20%.')
        e = c.E_kVcm.to_numpy()
        rate = c.dE_dt_kVcm_s.to_numpy()
        j = c.J_uAcm2.to_numpy()
        branch = c.ramo.to_numpy()
        escale = max(np.max(np.abs(e)), 1e-12)
        rscale = max(np.median(np.abs(rate[branch != 0])), 1e-12)
        span = np.ptp(e)
        eligible = c.amostra_medida.to_numpy().copy() & (branch != 0) & np.isfinite(j + e + rate)
        eligible &= (
            (e > e.min() + cfg['margin'] * span)
            & (e < e.max() - cfg['margin'] * span)
            & (np.abs(rate) > 0.15 * rscale)
        )
        x = _design(e, rate, branch, cfg, escale, rscale)
        indexes = []
        candidate_masks = {}
        for sign in (1, -1):
            mask = (
                eligible
                & (branch == sign)
                & ~_mask_peak(e, cfg, (1, -1) if cfg['mode'] == 'paired' else (sign,))
            )
            if cfg['manual_regions']:
                region_mask = np.zeros(len(c), bool)
                ordered, _ = branch_order(c, sign, review.period)
                for region in review.baselines.get(str(sign), []):
                    available = mask & (e >= region['lo']) & (e <= region['hi'])
                    chosen = _take(ordered[available[ordered]], int(region['n']))
                    region_mask[chosen] = True
                mask &= region_mask
            candidate_masks[sign] = mask
            idx, _ = branch_order(c, sign, review.period)
            selected = _take(idx[mask[idx]], n)
            if len(selected) < max(12, int(cfg['degree']) + 4):
                raise ValueError(
                    f'Too few background samples in branch {sign:+}; reduce exclusions or expand the regions.'
                )
            indexes.extend(selected)
        take = np.asarray(indexes, int)
        beta = _solve(x[take], j[take])
        beta.copy()
        prefit = {}
        cov = None
        nfev = 0
        refined = False
        if cfg['refine']:
            try:
                beta, prefit, take, cov, nfev = _joint(
                    c, review, cfg, x, beta, eligible, take, escale, rscale
                )
                refined = bool(prefit)
            except (ValueError, RuntimeError, np.linalg.LinAlgError) as exc:
                warnings.append(str(exc))
        model = x @ beta
        vertices = branch == 0
        if cfg['mode'] == 'independent' and vertices.any():
            model[vertices] = 0.5 * sum(
                (
                    _design(
                        e[vertices],
                        rate[vertices],
                        np.full(vertices.sum(), sign),
                        cfg,
                        escale,
                        rscale,
                    )
                    @ beta
                    for sign in (1, -1)
                )
            )
        full_model = model.copy()
        from .multipeak import prefitted_values

        for sign, p in prefit.items():
            mask = branch == sign
            full_model[mask] += prefitted_values(p, e[mask])
        if vertices.any() and prefit:
            full_model[vertices] += 0.5 * sum((prefitted_values(p, e[vertices]) for p in prefit.values()))
        residual = j - full_model
        if not refined and review.moving_window == 1:
            xx = x[take]
            rr = residual[take]
            cov = np.linalg.inv(xx.T @ xx) * float(rr @ rr) / max(1, len(take) - len(beta))
        se = np.sqrt(np.maximum(0, np.diag(cov))) if cov is not None else np.full(len(beta), np.nan)
        c['J_bg_fundo_uAcm2'] = model
        c['J_bg_residual_uAcm2'] = j - model
        c['J_bg_modelo_total_uAcm2'] = full_model
        c['J_bg_erro_modelo_uAcm2'] = residual
        c['BG_usado_ajuste'] = False
        c.loc[take, 'BG_usado_ajuste'] = True
        c['BG_regiao_fundo'] = np.logical_or.reduce(list(candidate_masks.values()))
        m = int(cfg['degree']) + 1
        rows = []
        names = (
            [f'g_{k}' for k in range(m)] + [f'epsilon_{k}' for k in range(int(cfg['epsilon_degree']) + 1)]
            if cfg['mode'] == 'paired'
            else [f'fundo_{sign}_{k}' for sign in (1, -1) for k in range(m)]
        )
        for k, name in enumerate(names):
            rows.append(
                dict(
                    parametro=name,
                    coeficiente=beta[k],
                    erro_padrao_condicional=se[k],
                    escala_E_kVcm=escale,
                    escala_taxa_kVcm_s=rscale,
                    modo=cfg['mode'],
                    refinado=refined,
                    unidade_base='microampere/cm2',
                    status='ok',
                )
            )
        params.update(
            BG_modo=cfg['mode'],
            BG_status='ok',
            BG_refinado=refined,
            BG_grau_g=cfg['degree'],
            BG_grau_epsilon=cfg['epsilon_degree'],
            BG_N_usado=len(take),
            BG_iteracoes_nonlineares=nfev,
            BG_RMSE_uAcm2=float(np.sqrt(np.mean(residual[take] ** 2))),
            BG_hipotese='shared memoryless g(E) and permittivity'
            if cfg['mode'] == 'paired'
            else 'independent backgrounds; no physical separation',
        )
        if cfg['mode'] == 'paired':
            vg = np.polynomial.polynomial.polyvander(e / escale, int(cfg['degree']))
            ve = np.polynomial.polynomial.polyvander(e / escale, int(cfg['epsilon_degree']))
            g = vg @ beta[:m]
            eps = ve @ beta[m:] / rscale
            c['J_bg_g_uAcm2'] = g
            c['J_bg_diel_uAcm2'] = eps * rate
            c['epsilon_r_bg'] = eps * 1e-07 / EPS0
            params.update(
                BG_sigma_E0_Sm=float(beta[1] / escale * 1e-07),
                BG_sigma_E0_se_Sm=float(se[1] / escale * 1e-07),
                BG_epsilon_r_E0=float(beta[m] / rscale * 1e-07 / EPS0),
                BG_epsilon_r_E0_se=float(se[m] / rscale * 1e-07 / EPS0),
                BG_J0_uAcm2=float(beta[0]),
                BG_J0_se_uAcm2=float(se[0]),
            )
            if signal is not None and signal.area_mm2 and signal.thickness_nm:
                factor = EPS0 * signal.area_mm2 * 1e-06 / (signal.thickness_nm * 1e-09) * 1000000000000.0
                params['BG_C_E0_pF'] = params['BG_epsilon_r_E0'] * factor
                params['BG_C_E0_se_pF'] = params['BG_epsilon_r_E0_se'] * factor
            if np.any(c.epsilon_r_bg < 0):
                warnings.append(
                    'Effective permittivity is negative over part of the field range. Check polarity, phase, memory effects and ROIs. Positivity was not imposed.'
                )
            warnings.append(
                'Shared background: g(E), ε(E) and their separation are effective and conditional on a memoryless response between branches. g(E) includes J₀.'
            )
        else:
            warnings.append(
                'Independent backgrounds cannot separate conduction and dielectric response. Conductivity, permittivity and leakage-only correction are unavailable.'
            )
        t = c.t_s.to_numpy()
        for name, col in [
            ('fundo', 'J_bg_fundo_uAcm2'),
            ('residual', 'J_bg_residual_uAcm2'),
            ('g', 'J_bg_g_uAcm2'),
            ('diel', 'J_bg_diel_uAcm2'),
        ]:
            if col not in c:
                continue
            d = cumulative_trapezoid(c[col], t, initial=0.0)
            c[f'D_bg_{name}_integrada_uCcm2'] = d
            c[f'D_bg_{name}_centrada_uCcm2'] = d - 0.5 * (d.max() + d.min())
            params[f'BG_Q_{name}_ciclo_uCcm2'] = float(d[-1])
            params[f'BG_Q_{name}_absoluta_uCcm2'] = float(np.trapezoid(np.abs(c[col]), t))
            params[f'BG_W_{name}_Jcm3'] = float(np.trapezoid(e * c[col], t) * 0.001)
        if 'D_bg_g_integrada_uCcm2' in c:
            d = c.D_uCcm2.to_numpy() - c.D_bg_g_integrada_uCcm2.to_numpy()
            c['D_bg_sem_g_centrada_uCcm2'] = d - 0.5 * (d.max() + d.min())
        pts = c.iloc[take][
            [
                't_s',
                'E_kVcm',
                'ramo',
                'amostra_medida',
                'dE_dt_kVcm_s',
                'J_uAcm2',
                'BG_regiao_fundo',
                'J_bg_fundo_uAcm2',
                'J_bg_modelo_total_uAcm2',
                'J_bg_erro_modelo_uAcm2',
            ]
        ].copy()
        pts['fase_ajuste'] = 'conjunto' if refined else 'background outside peak regions'
        pairs = paired_diagnostic(c, review, cfg)
        return (c, pd.DataFrame(rows), pts, pairs, params, warnings, prefit)
    except (ValueError, RuntimeError, np.linalg.LinAlgError) as exc:
        params.update(BG_modo=cfg['mode'], BG_status=str(exc), BG_refinado=False)
        warnings.append('Advanced background unavailable: ' + str(exc))
        return (
            c,
            pd.DataFrame([dict(status=str(exc), modo=cfg['mode'])]),
            pd.DataFrame(),
            pd.DataFrame(),
            params,
            warnings,
            {},
        )


def export_background_details(results, folder):
    from .workflow import write_txt, safe_name

    files = []
    directory = Path(folder) / 'JE_background'
    for result in results:
        if not result.summary.get('BG_modo'):
            continue
        directory.mkdir(parents=True, exist_ok=True)
        stem = safe_name(result.signal.source.name) + '_' + result.signal.source.uid[:8]
        blocks = [
            ('parametros', result.background_fits),
            ('pontos', result.background_points),
            ('comparacao_ramos', result.background_pairs),
        ]
        columns = [
            't_s',
            'tempo_rel_s',
            'E_kVcm',
            'V_V',
            'ramo',
            'D_uCcm2',
            'J_uAcm2',
        ] + [k for k in result.curve if k.startswith(('J_bg_', 'D_bg_', 'BG_', 'epsilon_r_bg'))]
        blocks.append(('curvas', result.curve[columns]))
        blocks.append(
            (
                'configuracao',
                pd.DataFrame([dict(nome=k, valor=str(v)) for k, v in configuration(result.review).items()]),
            )
        )
        for name, frame in blocks:
            if frame.empty:
                continue
            path = directory / (stem + '__background_' + english_column(name) + '.txt')
            write_txt(
                frame,
                path,
                'Effective model; does not identify Schottky, Poole–Frenkel or SCLC mechanisms. Interpolation is used for diagnostics only. Time integration; closure not forced. Conditional SE excludes background choice and derivative correlation.',
            )
            files.append(path)
    return files
