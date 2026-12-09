"""Optional, phenomenological separation of residual J(E) peaks.

Pseudo-Voigt normalized by HEIGHT; eta = Lorentzian height fraction.
Charge integrals use the measured time, never the unconverted J–E area.
The local background only assists the fit and is NOT subtracted with the peak.
"""

from __future__ import annotations
import numpy as np
import pandas as pd
from types import SimpleNamespace
from scipy.optimize import least_squares
from scipy.integrate import cumulative_trapezoid
from scipy.ndimage import uniform_filter1d


def configuration(review):
    saved = getattr(review, 'peak_fit', {}) or {}
    out = dict(
        source=saved.get('source', 'branches'),
        window=saved.get('window', 1),
        support='branch',
        branches={},
    )
    for sign in (1, -1):
        limits = review.peak_rois.get(str(sign), [-300.0, 300.0])
        branch = dict(
            mode='off',
            lo=float(limits[0]),
            hi=float(limits[1]),
            n=400,
            baseline='zero',
            polarity=sign,
        )
        branch.update(saved.get('branches', {}).get(str(sign), {}))
        out['branches'][str(sign)] = branch
    return out


def pseudo_voigt(field, height, center, fwhm, eta):
    """Pico de altura assinada; eta_L=0 Gauss, eta_L=1 Lorentz."""
    z = (np.asarray(field, dtype=float) - center) / fwhm
    return height * ((1.0 - eta) * np.exp(-4.0 * np.log(2.0) * z * z) + eta / (1.0 + 4.0 * z * z))


def branch_order(curve, sign, period, include_vertices=False):
    idx = np.flatnonzero((curve.ramo.to_numpy() == sign) & (np.arange(len(curve)) < len(curve) - 1))
    if include_vertices:
        e = curve.E_kVcm.to_numpy()[:-1]
        n = len(e)
        first, last = (
            (int(np.argmin(e)), int(np.argmax(e))) if sign == 1 else (int(np.argmax(e)), int(np.argmin(e)))
        )
        idx = np.arange(first, last + 1) if last >= first else np.r_[np.arange(first, n), np.arange(last + 1)]
    elif len(idx) > 1 and np.any(np.diff(idx) > 1):
        cut = np.argmax(np.diff(idx))
        idx = np.r_[idx[cut + 1 :], idx[: cut + 1]]
    tt = curve.t_s.to_numpy()[idx].copy()
    if len(tt):
        tt = np.where(tt < tt[0], tt + period, tt)
    return (idx, tt)


def smooth_residual(curve, values, window, period):
    out = np.asarray(values, dtype=float).copy()
    if int(window) < 1:
        raise ValueError('The moving-average window must contain at least one point.')
    for sign in (1, -1):
        idx, _ = branch_order(curve, sign, period)
        if len(idx) and int(window) > max(1, len(idx) // 3):
            raise ValueError(
                'The peak moving-average window must be smaller than one third of the branch sample count.'
            )
        if len(idx) and int(window) > 1:
            if not np.isfinite(out[idx]).all():
                continue
            out[idx] = uniform_filter1d(out[idx], size=int(window), mode='nearest')
    if len(out) > 1:
        out[-1] = out[0]
    return out


def noise_mad(values):
    diff = np.diff(np.asarray(values, dtype=float))
    return float(1.4826 * np.median(np.abs(diff - np.median(diff))) / np.sqrt(2.0)) if len(diff) else np.nan


def _integral_in_time(curve, values, period):
    """Fill only vertices without a branch; neither closes the loop nor removes D drift."""
    y = np.asarray(values, dtype=float).copy()
    missing = ~np.isfinite(y)
    if np.any(missing & (curve.ramo.to_numpy() != 0)):
        return (np.full(len(curve), np.nan), y)
    good = ~missing
    if good.sum() < 3:
        return (np.full(len(curve), np.nan), y)
    t = curve.t_s.to_numpy()
    y[missing] = np.interp(t[missing], t[good], y[good])
    return (cumulative_trapezoid(y, t, initial=0.0), y)


def _center(values):
    y = np.asarray(values, dtype=float)
    return y - (np.max(y) + np.min(y)) / 2.0 if np.isfinite(y).all() else np.full(len(y), np.nan)


def _fit_one(curve, raw, filtered, cfg, sign, period, window, support, solution=None):
    if solution is not None:
        cfg = {**cfg, 'baseline': 'zero'}
    lo, hi = (float(cfg['lo']), float(cfg['hi']))
    if not np.isfinite(lo + hi) or hi <= lo:
        raise ValueError('Select a minimum field smaller than the maximum field.')
    idx, tt = branch_order(curve, sign, period)
    e = curve.E_kVcm.to_numpy()
    use = (e[idx] >= lo) & (e[idx] <= hi)
    roi_idx = idx[use]
    roi_t = tt[use]
    if len(roi_idx) < 16:
        raise ValueError('The region must contain at least 16 measured samples in the branch.')
    measured = curve.amostra_medida.to_numpy()[roi_idx]
    available = roi_idx[measured]
    requested = int(cfg.get('n', 400))
    if requested < 0 or (requested > 0 and requested < 16):
        raise ValueError('N must be zero (all samples) or at least 16.')
    take = (
        available
        if requested == 0
        else available[
            np.unique(np.rint(np.linspace(0, len(available) - 1, min(requested, len(available)))).astype(int))
        ]
    )
    if solution is not None:
        take = np.intersect1d(available, solution['indexes'])
    if len(take) < 16:
        raise ValueError('Fewer than 16 measured samples in the region.')
    if not np.isfinite(raw[roi_idx]).all():
        raise ValueError('The J–E background is undefined in this region.')
    xx = e[take]
    yy = filtered[take]
    yyraw = raw[take]
    xm = (lo + hi) / 2.0
    xs = (hi - lo) / 2.0
    z = (xx - xm) / xs
    ys = max(np.ptp(yy), float(np.max(np.abs(yy))) * 1e-06, 1e-12)
    polarity = int(cfg.get('polarity', sign))
    if polarity not in (-1, 1):
        raise ValueError('Polarity must be +1 or −1.')
    target = polarity * yy / ys
    degree = {'zero': -1, 'constant': 0, 'linear': 1}.get(cfg.get('baseline', 'zero'))
    if degree is None:
        raise ValueError('Unknown auxiliary background type.')
    order = np.argsort(z)
    edge = max(3, len(z) // 6)
    edge_idx = np.r_[order[:edge], order[-edge:]]
    if degree == 1:
        b1, b0 = np.polyfit(z[edge_idx], target[edge_idx], 1)
    elif degree == 0:
        b0 = float(np.median(target[edge_idx]))
        b1 = 0.0
    else:
        b0 = b1 = 0.0
    background = b0 + b1 * z
    yp = target - background
    center = float(z[np.argmax(yp)])
    spacing = float(np.median(np.diff(np.unique(np.sort(e[available])))))
    wmin = max(2.0 * spacing / xs, 0.002)
    if not np.isfinite(wmin) or wmin >= 1.0:
        raise ValueError('Field resolution is insufficient for the peak width.')

    def model(p, zz):
        peak = pseudo_voigt(zz, p[0], p[1], p[2], p[3])
        return peak + (p[4] if degree >= 0 else 0.0) + (p[5] * zz if degree == 1 else 0.0)

    lower = [0.0, -1.0, wmin, 0.0]
    upper = [100.0, 1.0, 3.0, 1.0]
    if degree >= 0:
        lower.append(-100.0)
        upper.append(100.0)
    if degree == 1:
        lower.append(-100.0)
        upper.append(100.0)
    best = None
    if solution is not None:
        p = np.array(
            [
                polarity * solution['height'] / ys,
                (solution['center'] - xm) / xs,
                solution['fwhm'] / xs,
                solution['eta'],
            ]
        )
        best = SimpleNamespace(x=p, success=True, jac=np.empty((len(z), 4)))
    else:
        for eta in (0.0, 0.5, 1.0):
            p0 = [
                max(float(np.max(yp)), 0.05),
                np.clip(center, -0.95, 0.95),
                max(wmin * 1.1, 0.35),
                eta,
            ]
            if degree >= 0:
                p0.append(b0)
            if degree == 1:
                p0.append(b1)
            p0 = np.clip(p0, np.array(lower) + 1e-10, np.array(upper) - 1e-10)
            fit = least_squares(
                lambda p: model(p, z) - target,
                p0,
                bounds=(lower, upper),
                max_nfev=2000,
                ftol=1e-10,
                xtol=1e-10,
                gtol=1e-10,
            )
            if best is None or fit.cost < best.cost:
                best = fit
    p = best.x
    height = polarity * ys * p[0]
    mu = xm + xs * p[1]
    width = xs * p[2]
    eta = float(p[3])
    baseline = lambda field: (
        polarity
        * ys
        * ((p[4] if degree >= 0 else 0.0) + (p[5] * (np.asarray(field) - xm) / xs if degree == 1 else 0.0))
    )
    predicted = polarity * ys * model(p, z)
    errors = yyraw - predicted
    noise = max(noise_mad(raw[roi_idx]), ys * 1e-08, 1e-12)
    snr = abs(height) / noise
    reasons = []
    warn = []
    if not best.success:
        reasons.append('optimizer did not converge')
    if snr < 5.0:
        reasons.append('peak height is below five times the estimated noise')
    if mu - width / 2.0 < lo or mu + width / 2.0 > hi:
        reasons.append('the ROI does not cover both sides of the FWHM')
    if width < 3.0 * spacing:
        reasons.append('width is below three measured field intervals')
    if width > hi - lo:
        reasons.append('peak is too broad for the selected ROI')
    if degree >= 0:
        null = np.column_stack([np.ones(len(z)), z]) if degree == 1 else np.ones((len(z), 1))
        nullres = yyraw - null @ np.linalg.lstsq(null, yyraw, rcond=None)[0]
    else:
        nullres = yyraw
    improvement = 1.0 - float(errors @ errors) / max(float(nullres @ nullres), 1e-30)
    if improvement < 0.15:
        reasons.append('insufficient improvement over the local background')
    if abs(pseudo_voigt(np.array([lo, hi]), height, mu, width, eta)).max() > 0.05 * abs(height):
        warn.append(
            'Peak tails exceed 5% of the height at the ROI boundary. Expand the region or check sensitivity.'
        )
    if support == 'branch':
        warn.append('The peak is extrapolated outside the ROI; branch charge depends on this extrapolation.')
    if window > 1:
        warn.append(
            'Additional moving averaging was used; standard errors are unavailable because samples are correlated.'
        )
    cov = None
    se = np.full(len(p), np.nan)
    jac = best.jac
    interior = np.all(p - np.array(lower) > 1e-06) & np.all(np.array(upper) - p > 1e-06)
    if solution is not None:
        physical_cov = solution.get('covariance')
        if physical_cov is not None:
            transform = np.diag([polarity / ys, 1.0 / xs, 1.0 / xs, 1.0])
            cov = transform @ physical_cov @ transform
            se = np.sqrt(np.maximum(0, np.diag(cov)))
        warn.append(
            'Joint refinement: background and peak were fitted simultaneously; auxiliary local background disabled.'
        )
    elif window == 1:
        # Parameters pinned at a bound (typically eta = 0 or 1) are treated as fixed:
        # the covariance is computed for the free parameters only, so one parameter at a
        # bound no longer turns every standard error into NaN.
        lo_arr, hi_arr = np.array(lower), np.array(upper)
        free = (p - lo_arr > 1e-06) & (hi_arr - p > 1e-06)
        jf = jac[:, free] if jac.size else jac
        ok = bool(free.any()) and np.linalg.matrix_rank(jf) == int(free.sum()) and np.linalg.cond(jf) < 1e8
        if ok:
            dof = max(1, len(z) - int(free.sum()))
            sub = np.linalg.inv(jf.T @ jf) * float(errors @ errors) / (ys * ys * dof)
            if np.isfinite(sub).all():
                cov = np.zeros((len(p), len(p)))
                cov[np.ix_(free, free)] = sub
                se = np.where(free, np.sqrt(np.maximum(0, np.diag(cov))), np.nan)
                if not interior:
                    names = ['height', 'center', 'FWHM', 'eta', 'background offset', 'background slope']
                    pinned = ', '.join(names[i] for i in np.flatnonzero(~free))
                    warn.append(
                        f'{pinned} reached a bound and was held fixed; the other standard errors are '
                        'conditional on that value.'
                    )
        if cov is None:
            warn.append('Covariance is unavailable (ill-conditioned fit); SE = NaN.')
    peak_roi = pseudo_voigt(e[roi_idx], height, mu, width, eta)
    peak_branch = pseudo_voigt(e[idx], height, mu, width, eta)
    full_idx, full_t = branch_order(curve, sign, period, True)
    q_roi = float(np.trapezoid(peak_roi, roi_t))
    q_branch = float(np.trapezoid(pseudo_voigt(e[full_idx], height, mu, width, eta), full_t))

    def q_from_parameters(params, branch=False):
        hh = polarity * ys * params[0]
        mm = xm + xs * params[1]
        ww = xs * params[2]
        ii, tq = (full_idx, full_t) if branch else (roi_idx, roi_t)
        return float(np.trapezoid(pseudo_voigt(e[ii], hh, mm, ww, params[3]), tq))

    qse = qbranchse = np.nan
    if cov is not None:
        propagated = []
        for whole in (False, True):
            grad = np.zeros(len(p))
            for j in range(4):
                step = 1e-05 * max(abs(p[j]), 0.01)
                pa = p.copy()
                pb = p.copy()
                pa[j] += step
                pb[j] -= step
                grad[j] = (q_from_parameters(pa, whole) - q_from_parameters(pb, whole)) / (2 * step)
            propagated.append(float(np.sqrt(max(0.0, grad @ cov @ grad))))
        qse, qbranchse = propagated
    eo = np.argsort(e[idx])
    etime = np.interp([mu - width / 2.0, mu + width / 2.0], e[idx][eo], tt[eo])
    row = dict(
        ramo=sign,
        modo='fit',
        status='ok' if not reasons else 'unresolved: ' + '; '.join(reasons),
        ajuste_conjunto=solution is not None,
        resolvido=not bool(reasons),
        ROI_min_kVcm=lo,
        ROI_max_kVcm=hi,
        N_disponivel=len(available),
        N_usado=len(take),
        N_media_movel=window,
        fundo_local=cfg.get('baseline', 'zero'),
        fonte_residual='ramos' if cfg.get('source') == 'branches' else cfg.get('source', ''),
        altura_uAcm2=height,
        altura_se_uAcm2=ys * se[0],
        E_centro_kVcm=mu,
        E_centro_se_kVcm=xs * se[1],
        FWHM_kVcm=width,
        FWHM_se_kVcm=xs * se[2],
        eta_L=eta,
        eta_L_se=se[3],
        duracao_FWHM_s=float(abs(np.diff(etime)[0])),
        Q_pico_ROI_uCcm2=q_roi,
        Q_pico_ROI_se_uCcm2=qse,
        Q_pico_ramo_extrapolado_uCcm2=q_branch,
        Q_pico_ramo_extrapolado_se_uCcm2=qbranchse,
        fundo_local_intercepto_uAcm2=float(
            polarity * ys * ((p[4] if degree >= 0 else 0.0) - (p[5] * xm / xs if degree == 1 else 0.0))
        ),
        fundo_local_inclinacao=float(polarity * ys * p[5] / xs if degree == 1 else 0.0),
        ruido_estimado_uAcm2=noise,
        SNR_estimado=snr,
        RMSE_uAcm2=float(np.sqrt(np.mean(errors**2))),
        R2=1.0 - float(errors @ errors) / max(float(np.sum((yyraw - yyraw.mean()) ** 2)), 1e-30),
        ganho_sobre_fundo=improvement,
        observacoes=' | '.join(warn),
    )
    points = curve.iloc[take][['t_s', 'E_kVcm', 'ramo']].copy()
    points['J_residual_uAcm2'] = yyraw
    points['J_ajuste_filtrada_uAcm2'] = yy
    points['J_modelo_local_uAcm2'] = predicted
    points['residuo_ajuste_uAcm2'] = errors
    return (
        row,
        points,
        idx,
        roi_idx,
        peak_branch,
        peak_roi,
        baseline(e[roi_idx]) + peak_roi,
        baseline(e[roi_idx]),
    )


def analyze_peaks(curve, review, prefitted=None, details=None):
    """Return curve, fit table, points, parameters and warnings. "Off" leaves the standard workflow unchanged."""
    from .multipeak import enabled, analyze

    if enabled(review):
        return analyze(curve, review, prefitted, details)
    cfg = configuration(review)
    c = curve.copy()
    rows = []
    points = []
    summary = {}
    warnings = []
    if all((v['mode'] == 'off' for v in cfg['branches'].values())):
        return (c, pd.DataFrame(), pd.DataFrame(), summary, warnings)
    source = cfg['source']
    column = {
        'branches': 'J_residual_ramos_uAcm2',
        'joint': 'J_residual_conjunto_uAcm2',
        'background': 'J_bg_residual_uAcm2',
    }.get(source)
    if column is None or column not in c:
        warnings.append('The selected background is unavailable. Check the J–E fits.')
        return (
            c,
            pd.DataFrame(
                [
                    dict(
                        ramo=s,
                        modo=cfg['branches'][str(s)]['mode'],
                        status='background unavailable',
                        resolvido=False,
                    )
                    for s in (1, -1)
                ]
            ),
            pd.DataFrame(),
            summary,
            warnings,
        )
    if cfg['support'] not in ('roi', 'branch'):
        raise ValueError('Unknown peak subtraction support.')
    raw = c[column].to_numpy().copy()
    window = int(cfg['window'])
    try:
        filtered = smooth_residual(c, raw, window, review.period)
    except ValueError as exc:
        return (
            c,
            pd.DataFrame(
                [
                    dict(
                        ramo=s,
                        modo=cfg['branches'][str(s)]['mode'],
                        status=str(exc),
                        resolvido=False,
                    )
                    for s in (1, -1)
                ]
            ),
            pd.DataFrame(),
            summary,
            [str(exc)],
        )
    c['J_pv_entrada_uAcm2'] = raw
    c['J_pv_suave_uAcm2'] = filtered
    for col in ['J_pv_pico_uAcm2', 'J_pv_modelo_local_uAcm2', 'J_pv_fundo_local_uAcm2']:
        c[col] = np.nan
    reviewed = []
    resolved = []
    for sign in (1, -1):
        branch = cfg['branches'][str(sign)]
        mode = branch['mode']
        idx, tt = branch_order(c, sign, review.period)
        row = dict(
            ramo=sign,
            modo=mode,
            resolvido=False,
            ROI_min_kVcm=branch['lo'],
            ROI_max_kVcm=branch['hi'],
        )
        if mode == 'off':
            row['status'] = 'not analyzed'
            reviewed.append(False)
        elif mode == 'none':
            row['status'] = 'no visible peak — user declaration'
            c.loc[idx, 'J_pv_pico_uAcm2'] = 0.0
            reviewed.append(True)
            warnings.append(
                f'Branch {sign:+}: no visible peak; omitting this branch is an assumption, not evidence of zero polarization.'
            )
        elif mode == 'fit':
            try:
                row, pts, idx, roi, peak, peak_roi, model, local = _fit_one(
                    c,
                    raw,
                    filtered,
                    {**branch, 'source': source},
                    sign,
                    review.period,
                    window,
                    cfg['support'],
                    (prefitted or {}).get(sign) if source == 'background' else None,
                )
                points.append(pts)
                c.loc[roi, 'J_pv_modelo_local_uAcm2'] = model
                c.loc[roi, 'J_pv_fundo_local_uAcm2'] = local
                if row['resolvido']:
                    c.loc[idx, 'J_pv_pico_uAcm2'] = peak if cfg['support'] == 'branch' else 0.0
                    if cfg['support'] == 'roi':
                        c.loc[roi, 'J_pv_pico_uAcm2'] = peak_roi
                    resolved.append(sign)
                else:
                    for name in [
                        'altura_uAcm2',
                        'altura_se_uAcm2',
                        'E_centro_kVcm',
                        'E_centro_se_kVcm',
                        'FWHM_kVcm',
                        'FWHM_se_kVcm',
                        'eta_L',
                        'eta_L_se',
                        'duracao_FWHM_s',
                        'Q_pico_ROI_uCcm2',
                        'Q_pico_ROI_se_uCcm2',
                        'Q_pico_ramo_extrapolado_uCcm2',
                        'Q_pico_ramo_extrapolado_se_uCcm2',
                    ]:
                        row[name] = np.nan
                reviewed.append(bool(row['resolvido']))
                if row.get('observacoes'):
                    warnings.append(f'Pseudo-Voigt branch {sign:+}: ' + row['observacoes'])
                if not row['resolvido']:
                    warnings.append(f'Pseudo-Voigt branch {sign:+}: ' + row['status'])
            except (ValueError, RuntimeError, np.linalg.LinAlgError) as exc:
                row['status'] = 'unresolved: ' + str(exc)
                reviewed.append(False)
                warnings.append(f'Pseudo-Voigt branch {sign:+}: {exc}')
        else:
            row['status'] = 'unknown mode'
            reviewed.append(False)
        row['fonte_residual'] = source
        row['suporte_subtracao'] = cfg['support']
        for name in [
            'altura_uAcm2',
            'altura_se_uAcm2',
            'E_centro_kVcm',
            'E_centro_se_kVcm',
            'FWHM_kVcm',
            'FWHM_se_kVcm',
            'eta_L',
            'eta_L_se',
            'duracao_FWHM_s',
            'Q_pico_ROI_uCcm2',
            'Q_pico_ROI_se_uCcm2',
            'Q_pico_ramo_extrapolado_uCcm2',
            'Q_pico_ramo_extrapolado_se_uCcm2',
        ]:
            row.setdefault(name, np.nan)
        suffix = 'mais' if sign == 1 else 'menos'
        summary[f'PV_status_{suffix}'] = row['status']
        summary[f'PV_modo_{suffix}'] = mode
        for name in [
            'altura_uAcm2',
            'altura_se_uAcm2',
            'E_centro_kVcm',
            'E_centro_se_kVcm',
            'FWHM_kVcm',
            'FWHM_se_kVcm',
            'eta_L',
            'eta_L_se',
            'duracao_FWHM_s',
            'Q_pico_ROI_uCcm2',
            'Q_pico_ROI_se_uCcm2',
            'Q_pico_ramo_extrapolado_uCcm2',
            'Q_pico_ramo_extrapolado_se_uCcm2',
        ]:
            summary[f'PV_{name}_{suffix}'] = row.get(name, np.nan) if row['resolvido'] else np.nan
        if mode == 'none' or row['resolvido']:
            subtraction = c.J_pv_pico_uAcm2.to_numpy()[idx]
            rest = raw[idx] - subtraction
            if np.isfinite(rest).all():
                row['Q_restante_ramo_uCcm2'] = float(np.trapezoid(rest, tt))
                row['Q_restante_absoluta_ramo_uCcm2'] = float(np.trapezoid(np.abs(rest), tt))
                row['J_restante_maxabs_uAcm2'] = float(np.max(np.abs(rest)))
                row['W_restante_ramo_Jcm3'] = float(np.trapezoid(c.E_kVcm.to_numpy()[idx] * rest, tt) * 0.001)
                for name in [
                    'Q_restante_ramo_uCcm2',
                    'Q_restante_absoluta_ramo_uCcm2',
                    'J_restante_maxabs_uAcm2',
                    'W_restante_ramo_Jcm3',
                ]:
                    summary[f'PV_{name}_{suffix}'] = row[name]
        rows.append(row)
    if all(reviewed):
        for vertex in np.flatnonzero(c.ramo.to_numpy() == 0):
            values = []
            for row in rows:
                if row.get('resolvido'):
                    values.append(
                        float(
                            pseudo_voigt(
                                c.E_kVcm.iloc[vertex],
                                row['altura_uAcm2'],
                                row['E_centro_kVcm'],
                                row['FWHM_kVcm'],
                                row['eta_L'],
                            )
                        )
                    )
                elif row['modo'] == 'none':
                    values.append(0.0)
            if values:
                c.loc[vertex, 'J_pv_pico_uAcm2'] = np.mean(values)
    last_sign = int(c.ramo.iloc[-1])
    for row in rows:
        if row['ramo'] != last_sign:
            continue
        if row.get('resolvido'):
            c.loc[c.index[-1], 'J_pv_pico_uAcm2'] = float(
                pseudo_voigt(
                    c.E_kVcm.iloc[-1],
                    row['altura_uAcm2'],
                    row['E_centro_kVcm'],
                    row['FWHM_kVcm'],
                    row['eta_L'],
                )
            )
        elif row['modo'] == 'none':
            c.loc[c.index[-1], 'J_pv_pico_uAcm2'] = 0.0
    c['J_pv_resto_uAcm2'] = raw - c.J_pv_pico_uAcm2
    summary.update(
        PV_fonte_residual=source,
        PV_suporte=cfg['support'],
        PV_media_movel=window,
        PV_restante_disponivel=bool(all(reviewed)),
        PV_reconstrucao_disponivel=bool(all(reviewed) and resolved),
        PV_reconstrucao_parcial=bool(all(reviewed) and len(resolved) == 1),
    )
    if all(reviewed):
        dpeak, jpeak = _integral_in_time(c, c.J_pv_pico_uAcm2, review.period)
        dinput, jinput = _integral_in_time(c, raw, review.period)
        jrest = jinput - jpeak
        drest = cumulative_trapezoid(jrest, c.t_s, initial=0.0)
        c['J_pv_pico_uAcm2'] = jpeak
        c['J_pv_resto_uAcm2'] = jrest
        c['D_pv_entrada_integrada_uCcm2'] = dinput
        c['D_pv_resto_integrada_uCcm2'] = drest
        c['D_pv_resto_centrada_uCcm2'] = _center(drest)
        summary['PV_Q_restante_ciclo_uCcm2'] = float(drest[-1] - drest[0])
        summary['PV_Q_restante_absoluta_ciclo_uCcm2'] = float(np.trapezoid(np.abs(jrest), c.t_s))
        summary['PV_W_restante_ciclo_Jcm3'] = float(np.trapezoid(c.E_kVcm * jrest, c.t_s) * 0.001)
        if resolved:
            c['D_pv_picos_integrada_uCcm2'] = dpeak
            c['D_pv_picos_centrada_uCcm2'] = _center(dpeak)
            if source == 'background' and 'D_bg_diel_integrada_uCcm2' in c:
                c['D_pv_mais_diel_centrada_uCcm2'] = _center(dpeak + c.D_bg_diel_integrada_uCcm2.to_numpy())
            elif source != 'background' and 'D_diel_integrada_uCcm2' in c:
                c['D_pv_mais_diel_centrada_uCcm2'] = _center(dpeak + c.D_diel_integrada_uCcm2.to_numpy())
            summary['PV_D_amplitude_uCcm2'] = float(np.ptp(dpeak) / 2.0)
            summary['PV_Q_desbalanco_ciclo_uCcm2'] = float(dpeak[-1] - dpeak[0])
            summary['PV_desbalanco_rel'] = float(abs(dpeak[-1] - dpeak[0]) / max(np.ptp(dpeak), 1e-30))
            if summary['PV_desbalanco_rel'] > 0.03:
                warnings.append(
                    'Peak reconstruction does not close within 3%. Charge imbalance is retained; review the regions and model.'
                )
    return (
        c,
        pd.DataFrame(rows),
        pd.concat(points, ignore_index=True) if points else pd.DataFrame(),
        summary,
        warnings,
    )


def extended_models(curve, table, period, n=800):
    """Model of each branch up to its measured extremes, vertices included."""
    if table.attrs.get('component_records'):
        from .multipeak import extended

        return extended(curve, table, period, n)
    blocks = []
    for row in table.to_dict('records'):
        if not row.get('resolvido', False):
            continue
        sign = int(row['ramo'])
        idx, tt = branch_order(curve, sign, period, True)
        field = curve.E_kVcm.to_numpy()[idx]
        order = np.argsort(field)
        grid = np.linspace(float(field.min()), float(field.max()), n)
        if sign < 0:
            grid = grid[::-1]
        time = np.interp(grid, field[order], tt[order])
        peak = pseudo_voigt(
            grid,
            row['altura_uAcm2'],
            row['E_centro_kVcm'],
            row['FWHM_kVcm'],
            row['eta_L'],
        )
        local = row['fundo_local_intercepto_uAcm2'] + row['fundo_local_inclinacao'] * grid
        blocks.append(
            pd.DataFrame(
                dict(
                    ramo=sign,
                    E_kVcm=grid,
                    t_s_circular=time,
                    tempo_no_ramo_s=time - tt[0],
                    J_pico_pv_uAcm2=peak,
                    J_fundo_local_uAcm2=local,
                    J_modelo_local_uAcm2=peak + local,
                    dentro_ROI=(grid >= row['ROI_min_kVcm']) & (grid <= row['ROI_max_kVcm']),
                )
            )
        )
    return pd.concat(blocks, ignore_index=True) if blocks else pd.DataFrame()


def export_peak_details(results, folder):
    """Individual TXT files with status, fit points and reconstruction, for Origin."""
    from pathlib import Path
    from .workflow import write_txt, safe_name

    files = []
    directory = Path(folder) / 'PseudoVoigt'
    for result in results:
        table = getattr(result, 'peak_fits', pd.DataFrame())
        if table.empty:
            continue
        directory.mkdir(parents=True, exist_ok=True)
        stem = safe_name(result.signal.source.name) + '_' + result.signal.source.uid[:8]
        path = directory / (stem + '__pv_parameters.txt')
        write_txt(
            table,
            path,
            'Phenomenological fit. η is a Lorentzian HEIGHT fraction. No visible peak does not imply zero charge.',
        )
        files.append(path)
        cols = ['t_s', 'tempo_rel_s', 'E_kVcm', 'V_V', 'ramo', 'D_uCcm2'] + [
            col for col in result.curve if col.startswith(('J_pv_', 'D_pv_'))
        ]
        path = directory / (stem + '__pv_curves.txt')
        write_txt(
            result.curve[cols],
            path,
            'Charge per area in µC/cm² is the time integral of J in µA/cm². Uncentered D starts at zero; closure is not forced. The local background is not subtracted with the peak.',
        )
        files.append(path)
        pts = getattr(result, 'peak_fit_points', pd.DataFrame())
        if not pts.empty:
            path = directory / (stem + '__pv_points_fit.txt')
            write_txt(
                pts,
                path,
                'Measured samples used for fitting; interpolation does not increase N.',
            )
            files.append(path)
        for name, attribute in [
            ('componentes', 'peak_components'),
            ('integrais_medidas', 'peak_component_curves'),
            ('covariancia', 'peak_covariance'),
            ('comparacao_modelos', 'peak_comparison'),
        ]:
            frame = getattr(result, attribute, pd.DataFrame())
            if not frame.empty:
                path = directory / (
                    stem
                    + '__multipeak_'
                    + {
                        'componentes': 'components',
                        'integrais_medidas': 'measured_integrals',
                        'covariancia': 'covariance',
                        'comparacao_modelos': 'model_comparison',
                    }[name]
                    + '.txt'
                )
                write_txt(
                    frame,
                    path,
                    'Phenomenological components. Unresolved individual charges are NaN; model charge is an estimate only. AIC/BIC are nominal criteria for differentiated or filtered noise.',
                )
                files.append(path)
        ext = extended_models(result.curve, table, result.review.period)
        if not ext.empty:
            path = directory / (stem + '__pv_extended_models.txt')
            write_txt(
                ext,
                path,
                'Each branch model extends to its measured field extrema. Values outside the ROI are extrapolated. The auxiliary background is retained when the peak is subtracted.',
            )
            files.append(path)
    return files
