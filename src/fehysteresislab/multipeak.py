"""Simultaneous fit of J(E) components, with one auxiliary background per branch.

Amplitudes are signed heights. Charges use the measured time only.
Local errors are conditional; differentiation/filtering creates no new samples.
"""

from __future__ import annotations
import copy, threading
from contextlib import contextmanager
from types import SimpleNamespace
import numpy as np
import pandas as pd
from scipy.optimize import least_squares
from scipy.integrate import cumulative_trapezoid
from scipy.signal import find_peaks
from .peakfit import (
    pseudo_voigt,
    branch_order,
    smooth_residual,
    noise_mad,
    configuration,
    _integral_in_time,
    _center,
)

COLORS = ['#0072B2', '#D55E00', '#009E73', '#CC79A7', '#E69F00', '#56B4E9', '#333333']
_RUN = threading.local()


class FitCancelled(Exception):
    pass


@contextmanager
def computation_context(cancel=None, progress=None):
    old = (getattr(_RUN, 'cancel', None), getattr(_RUN, 'progress', None))
    _RUN.cancel = cancel
    _RUN.progress = progress
    try:
        yield
    finally:
        _RUN.cancel, _RUN.progress = old


def checkpoint(message=None):
    event = getattr(_RUN, 'cancel', None)
    if event is not None and event.is_set():
        raise FitCancelled('Fit cancelled.')
    callback = getattr(_RUN, 'progress', None)
    if message and callback:
        callback(message)


def enabled(review):
    return any(
        (
            bool(b.get('multi', False))
            for b in (getattr(review, 'peak_fit', {}) or {}).get('branches', {}).values()
        )
    )


def new_component(branch, sign, center=None, index=1):
    lo, hi = (float(branch['lo']), float(branch['hi']))
    span = hi - lo
    return dict(
        id=f'p{index}',
        name=f'Peak {index}',
        enabled=True,
        color=COLORS[(index - 1) % len(COLORS)],
        shape='pv',
        polarity=int(branch.get('polarity', sign)),
        center=float((lo + hi) / 2 if center is None else center),
        center_min=lo,
        center_max=hi,
        height=None,
        height_min=0.0,
        height_max=None,
        fwhm=max(span / 4, 1e-06),
        fwhm_min=0.0,
        fwhm_max=max(1.5 * span, 1e-05),
        eta=0.5,
        eta_min=0.0,
        eta_max=1.0,
        asym=1.0,
        asym_min=0.2,
        asym_max=5.0,
        fixed={},
    )


def profile(e, height, center, fwhm, eta, shape='pv', asym=1.0):
    e = np.asarray(e, dtype=float)
    if shape == 'split':
        left = 2 * fwhm / (1 + asym)
        right = 2 * fwhm * asym / (1 + asym)
        width = np.where(e < center, left, right)
    elif shape == 'pv':
        width = fwhm
    else:
        raise ValueError('Unknown peak profile.')
    return pseudo_voigt(e, height, center, width, eta)


def evaluate_record(row, e):
    return profile(
        e,
        float(row['altura_uAcm2']),
        float(row['E_centro_kVcm']),
        float(row['FWHM_kVcm']),
        float(row['eta_L']),
        row.get('forma', 'pv'),
        float(row.get('assimetria', 1.0)),
    )


def column_name(sign, cid):
    import re

    cid = re.sub('[^A-Za-z0-9_]', '_', str(cid))
    return f'J_pv_componente_{("mais" if sign == 1 else "menos")}_{cid}_uAcm2'


class Problem:
    def __init__(self, curve, raw, filtered, branch, sign, period, window=1, allowed=None):
        self.curve = curve
        self.branch = copy.deepcopy(branch)
        self.sign = sign
        self.period = period
        self.window = window
        self.lo, self.hi = (float(branch['lo']), float(branch['hi']))
        if not np.isfinite(self.lo + self.hi) or self.lo >= self.hi:
            raise ValueError('Select valid bounds for the common peak ROI.')
        self.idx, self.tt = branch_order(curve, sign, period)
        e = curve.E_kVcm.to_numpy()
        self.roi = self.idx[(e[self.idx] >= self.lo) & (e[self.idx] <= self.hi)]
        selected = self.roi[curve.amostra_medida.to_numpy()[self.roi]]
        if allowed is not None:
            selected = selected[np.asarray(allowed, bool)[selected]]
        n = int(branch.get('n', 400))
        if n < 0 or 0 < n < 16:
            raise ValueError('N must be zero (all samples) or at least 16 measured samples.')
        if n and len(selected) > n:
            selected = selected[np.unique(np.rint(np.linspace(0, len(selected) - 1, n)).astype(int))]
        self.take = selected
        if len(selected) < 16:
            raise ValueError('Fewer than 16 measured samples in this branch ROI.')
        if not np.isfinite(np.asarray(raw)[self.roi]).all():
            raise ValueError('The selected background is unavailable over the full common ROI.')
        self.e = e[selected]
        self.raw = np.asarray(raw, dtype=float)[selected]
        yy = np.asarray(filtered, dtype=float)[selected]
        self.xm = (self.lo + self.hi) / 2
        self.xs = (self.hi - self.lo) / 2
        self.ys = max(float(np.ptp(yy)), float(np.max(np.abs(yy))), 1e-10)
        self.y = yy / self.ys
        self.noise = max(noise_mad(np.asarray(raw)[self.roi]), self.ys * 1e-08)
        self.spacing = float(np.median(np.diff(np.unique(np.sort(e[self.roi])))))
        if not np.isfinite(self.spacing) or self.spacing <= 0:
            raise ValueError('Insufficient field resolution.')
        components = copy.deepcopy(branch.get('components', [])) if branch.get('multi') else []
        if not branch.get('multi'):
            seed = new_component(branch, sign)
            seed['center'] = float(self.e[np.argmax(seed['polarity'] * yy)])
            seed['fwhm'] = (self.hi - self.lo) / 4
            components = [seed]
        self.components = [s for s in components if s.get('enabled', True)]
        if not self.components:
            raise ValueError('Add at least one active component or select No visible peak.')
        ids = [str(s.get('id', '')) for s in self.components]
        if len(set(ids)) != len(ids):
            raise ValueError('Component identifiers must be unique within each branch.')
        self.p0 = []
        self.lower = []
        self.upper = []
        self.names = []
        self.refs = []
        shared = bool(branch.get('shared_eta', False))
        eta_ref = None
        if shared:
            fixed = [s for s in self.components if s.get('fixed', {}).get('eta')]
            if fixed and np.ptp([float(s.get('eta', 0.5)) for s in fixed]) > 1e-09:
                raise ValueError('Shared η: fixed values must agree.')
            low = max((float(s.get('eta_min', 0)) for s in self.components))
            high = min((float(s.get('eta_max', 1)) for s in self.components))
            value = (
                float(fixed[0]['eta'])
                if fixed
                else float(np.mean([s.get('eta', 0.5) for s in self.components]))
            )
            eta_ref = self.add('eta_comum', value, low, high, bool(fixed))
        for k, s in enumerate(self.components):
            polarity = int(s.get('polarity', sign))
            if polarity not in (-1, 1):
                raise ValueError('Each component polarity must be +1 or −1.')
            center = float(s.get('center', (self.lo + self.hi) / 2))
            h = s.get('height')
            h = (
                max(
                    float(np.interp(center, np.sort(self.e), (polarity * yy)[np.argsort(self.e)])),
                    self.ys * 0.05,
                )
                if h is None
                else abs(float(h))
            )
            fix = s.get('fixed', {})
            refs = {}
            cid = str(s.get('id', f'p{k + 1}'))
            if (
                float(s.get('height_min', 0)) < 0
                or not 0 <= float(s.get('eta_min', 0)) <= float(s.get('eta_max', 1)) <= 1
            ):
                raise ValueError('Height must be nonnegative and η must lie between zero and one.')
            if float(s.get('asym_min', 0.2)) <= 0:
                raise ValueError('The asymmetry ratio must be positive.')
            limits = {
                'height': (
                    h / self.ys,
                    float(s.get('height_min', 0)) / self.ys,
                    float(100 * self.ys if s.get('height_max') is None else s['height_max']) / self.ys,
                ),
                'center': (
                    (center - self.xm) / self.xs,
                    (max(self.lo, float(s.get('center_min', self.lo))) - self.xm) / self.xs,
                    (min(self.hi, float(s.get('center_max', self.hi))) - self.xm) / self.xs,
                ),
                'fwhm': (
                    float(s.get('fwhm', (self.hi - self.lo) / 4)) / self.xs,
                    max(2 * self.spacing, float(s.get('fwhm_min', 0))) / self.xs,
                    float(1.5 * (self.hi - self.lo) if s.get('fwhm_max') is None else s['fwhm_max'])
                    / self.xs,
                ),
                'eta': (
                    float(s.get('eta', 0.5)),
                    float(s.get('eta_min', 0)),
                    float(s.get('eta_max', 1)),
                ),
                'asym': (
                    float(s.get('asym', 1)),
                    float(s.get('asym_min', 0.2)),
                    float(s.get('asym_max', 5)),
                ),
            }
            for name, (value, low, high) in limits.items():
                if name == 'eta' and shared:
                    refs[name] = eta_ref
                elif name == 'asym' and s.get('shape', 'pv') != 'split':
                    refs[name] = (None, 1.0)
                else:
                    refs[name] = self.add(cid + ':' + name, value, low, high, bool(fix.get(name, False)))
            self.refs.append(refs)
        self.degree = {'zero': -1, 'constant': 0, 'linear': 1}.get(branch.get('baseline', 'zero'))
        if self.degree is None:
            raise ValueError('Unknown auxiliary background.')
        self.local = []
        if self.degree >= 0:
            order = np.argsort(self.e)
            edge = max(3, len(order) // 8)
            edges = np.r_[order[:edge], order[-edge:]]
            intercept = float(np.median(self.y[edges]))
            self.local.append(self.add('aux_constante', intercept, -100.0, 100.0, False))
        if self.degree == 1:
            self.local.append(self.add('aux_inclinacao', 0.0, -100.0, 100.0, False))
        self.p0 = np.asarray(self.p0, float)
        self.lower = np.asarray(self.lower, float)
        self.upper = np.asarray(self.upper, float)
        if len(self.take) <= len(self.p0) + 5:
            raise ValueError(
                'Too few measured samples for the number of free parameters. Expand the ROI or fix parameters.'
            )

    def add(self, name, value, low, high, fixed=False):
        if not np.isfinite([value, low, high]).all() or low > high:
            raise ValueError(f'Invalid bounds: {name}.')
        if fixed or low == high:
            if not low <= value <= high:
                raise ValueError(f'Fixed value lies outside its bounds: {name}.')
            return (None, float(value))
        index = len(self.p0)
        eps = 1e-09 * max(1.0, high - low)
        self.p0.append(float(np.clip(value, low + eps, high - eps)))
        self.lower.append(low)
        self.upper.append(high)
        self.names.append(name)
        return (index, None)

    @staticmethod
    def get(p, ref):
        return ref[1] if ref[0] is None else p[ref[0]]

    def records(self, p):
        records = []
        for s, refs in zip(self.components, self.refs):
            values = {key: self.get(p, ref) for key, ref in refs.items()}
            records.append(
                dict(
                    ramo=self.sign,
                    pico_id=str(s['id']),
                    nome=s.get('name', s['id']),
                    cor=s.get('color', COLORS[0]),
                    forma=s.get('shape', 'pv'),
                    altura_uAcm2=int(s.get('polarity', self.sign)) * self.ys * values['height'],
                    E_centro_kVcm=self.xm + self.xs * values['center'],
                    FWHM_kVcm=self.xs * values['fwhm'],
                    eta_L=values['eta'],
                    assimetria=values['asym'],
                )
            )
        return records

    def values(self, p, e=None):
        e = self.e if e is None else np.asarray(e)
        return np.array([evaluate_record(row, e) for row in self.records(p)])

    def auxiliary(self, p, e=None):
        e = self.e if e is None else np.asarray(e)
        out = np.zeros(len(e))
        if self.local:
            out += self.ys * self.get(p, self.local[0])
        if len(self.local) > 1:
            out += self.ys * self.get(p, self.local[1]) * (e - self.xm) / self.xs
        return out

    def model(self, p, e=None):
        return self.values(p, e).sum(axis=0) + self.auxiliary(p, e)

    def residual(self, p):
        checkpoint()
        return self.model(p) / self.ys - self.y


def solve(problem, starts=None):
    n = int(starts or problem.branch.get('starts', 6))
    n = max(1, min(n, 30))
    rng = np.random.default_rng(201126)
    fits = []
    if not len(problem.p0):
        rr = problem.residual(problem.p0)
        return (
            SimpleNamespace(
                x=problem.p0,
                success=True,
                jac=np.empty((len(rr), 0)),
                cost=float(rr @ rr) / 2,
                nfev=0,
            ),
            [],
        )
    for attempt in range(n):
        checkpoint(f'Branch {problem.sign:+}: start {attempt + 1}/{n}')
        p = problem.p0.copy()
        if attempt:
            for j, name in enumerate(problem.names):
                if name.endswith('height'):
                    p[j] *= rng.uniform(0.65, 1.35)
                elif name.endswith('fwhm'):
                    p[j] *= rng.uniform(0.6, 1.6)
                elif 'eta' in name:
                    p[j] = [0.05, 0.5, 0.95][attempt % 3]
                elif name.endswith('center'):
                    p[j] += rng.normal(0, 0.035)
                elif name.endswith('asym'):
                    p[j] *= rng.uniform(0.6, 1.5)
        eps = 1e-09 * np.maximum(1.0, problem.upper - problem.lower)
        p = np.clip(p, problem.lower + eps, problem.upper - eps)
        fit = least_squares(
            problem.residual,
            p,
            bounds=(problem.lower, problem.upper),
            max_nfev=1400,
            x_scale='jac',
            ftol=1e-10,
            xtol=1e-10,
            gtol=1e-10,
        )
        fits.append(fit)
    good = [f for f in fits if f.success]
    return (min(good or fits, key=lambda f: f.cost), fits)


def covariance(jac, residual):
    if not jac.shape[1]:
        return (np.empty((0, 0)), 1.0)
    condition = float(np.linalg.cond(jac))
    if np.linalg.matrix_rank(jac) < jac.shape[1] or condition > 100000000.0:
        return (None, condition)
    cov = np.linalg.inv(jac.T @ jac) * float(residual @ residual) / max(1, len(residual) - jac.shape[1])
    return (cov if np.isfinite(cov).all() else None, condition)


def gradient(function, p):
    grad = np.zeros(len(p))
    for j in range(len(p)):
        step = 1e-05 * max(abs(p[j]), 0.01)
        a = p.copy()
        b = p.copy()
        a[j] += step
        b[j] -= step
        grad[j] = (function(a) - function(b)) / (2 * step)
    return grad


def describe(problem, fit, alternatives=None, joint_cov=None, joint=False):
    p = fit.x
    rr = problem.residual(p)
    residual = rr * problem.ys
    rss = float(residual @ residual)
    n = len(rr)
    nv = len(p)
    cov, cond = covariance(fit.jac, rr)
    if joint:
        cov = joint_cov
    if problem.window > 1:
        cov = None
    se = np.sqrt(np.maximum(0, np.diag(cov))) if cov is not None else np.full(nv, np.nan)
    sd = np.sqrt(np.maximum(0, np.diag(cov))) if cov is not None else None
    corr = (
        np.divide(cov, np.outer(sd, sd), out=np.zeros_like(cov), where=np.outer(sd, sd) > 0)
        if cov is not None and nv
        else np.empty((0, 0))
    )
    full_idx, full_t = branch_order(problem.curve, problem.sign, problem.period, True)
    roi_idx = problem.roi
    alltimes = problem.curve.t_s.to_numpy()[roi_idx].copy()
    if len(alltimes):
        alltimes = np.where(alltimes < problem.tt[0], alltimes + problem.period, alltimes)
    e = problem.curve.E_kVcm.to_numpy()
    records = problem.records(p)
    components = []
    covrows = []
    acceptable = []
    sum_supported = True
    for trial in alternatives or []:
        if trial.success and trial.cost <= fit.cost * 1.01 + 0.5 * n * (problem.noise / problem.ys) ** 2:
            acceptable.append(trial)
    stable_sum = True
    for trial in acceptable:
        if np.sqrt(np.mean((problem.model(trial.x) - problem.model(p)) ** 2)) > max(
            3 * problem.noise, 0.03 * problem.ys
        ):
            stable_sum = False
    null = problem.raw
    if problem.degree >= 0:
        z = (problem.e - problem.xm) / problem.xs
        design = np.column_stack([np.ones(n), z]) if problem.degree == 1 else np.ones((n, 1))
        null = problem.raw - design @ np.linalg.lstsq(design, problem.raw, rcond=None)[0]
    improvement = 1 - rss / max(float(null @ null), 1e-30)
    sum_ok = bool(
        fit.success
        and improvement > 0.15
        and stable_sum
        and (np.max(np.abs(problem.values(p).sum(axis=0))) > 5 * problem.noise)
    )
    qgrads = []
    qvalues = []
    for k, (record, refs) in enumerate(zip(records, problem.refs)):
        row = dict(record)
        reasons = []
        warnings = []
        width = row['FWHM_kVcm']
        a = row['assimetria']
        wl = 2 * width / (1 + a)
        wr = 2 * width * a / (1 + a)
        if not sum_ok:
            reasons.append('insufficient improvement or unstable sum')
        if not fit.success:
            reasons.append('optimizer did not converge')
        if abs(row['altura_uAcm2']) < 5 * problem.noise:
            reasons.append('height below five times the estimated noise')
        if width < 3 * problem.spacing:
            reasons.append('width below the sampling resolution')
        if row['E_centro_kVcm'] - wl / 2 < problem.lo or row['E_centro_kVcm'] + wr / 2 > problem.hi:
            reasons.append('FWHM is not fully covered by the common ROI')
        if row['E_centro_kVcm'] - wl / 2 < problem.lo or row['E_centro_kVcm'] + wr / 2 > problem.hi:
            sum_supported = False
        own = {ref[0] for name, ref in refs.items() if ref[0] is not None and name != 'eta'}
        foreign = {
            ref[0] for j, r in enumerate(problem.refs) if j != k for ref in r.values() if ref[0] is not None
        } - own
        maxcorr = max([abs(corr[i, j]) for i in own for j in foreign] or [0.0]) if cov is not None else np.nan
        if len(records) > 1 and (cov is None or maxcorr > 0.985):
            reasons.append('strong component correlation or unidentifiable covariance')
        for trial in acceptable:
            other = problem.records(trial.x)[k]
            if abs(other['E_centro_kVcm'] - row['E_centro_kVcm']) > 0.3 * width or abs(
                other['altura_uAcm2'] - row['altura_uAcm2']
            ) > 0.35 * max(abs(row['altura_uAcm2']), problem.noise):
                reasons.append('component is unstable across starting conditions')
                break
        for name in ('height', 'center', 'fwhm', 'asym'):
            j = refs[name][0]
            if j is not None and min(p[j] - problem.lower[j], problem.upper[j] - p[j]) < 1e-05 * max(
                1.0, problem.upper[j] - problem.lower[j]
            ):
                reasons.append('parameter reached a bound: ' + name)
        qfun = lambda par: float(np.trapezoid(evaluate_record(problem.records(par)[k], e[full_idx]), full_t))
        q = qfun(p)
        qgrad = gradient(qfun, p)
        qgrads.append(qgrad)
        qvalues.append(q)
        qroi = float(np.trapezoid(evaluate_record(row, e[roi_idx]), alltimes))
        order = np.argsort(e[full_idx])
        half_times = np.interp(
            [row['E_centro_kVcm'] - wl / 2, row['E_centro_kVcm'] + wr / 2],
            e[full_idx][order],
            full_t[order],
        )
        duration = float(abs(np.diff(half_times)[0]))
        qse = float(np.sqrt(max(0, qgrad @ cov @ qgrad))) if cov is not None else np.nan
        if abs(q - qroi) > 0.05 * max(abs(q), 1e-30):
            warnings.append('Part of the charge is calculated outside the common ROI by model extrapolation.')
        if problem.window > 1:
            warnings.append(
                'Standard errors are unavailable with additional moving averaging because noise is correlated.'
            )
        row.update(
            resolvido=not reasons,
            status='ok' if not reasons else 'unresolved: ' + '; '.join(dict.fromkeys(reasons)),
            ajuste_conjunto=joint,
            ROI_min_kVcm=problem.lo,
            ROI_max_kVcm=problem.hi,
            N_usado=n,
            Q_modelo_ROI_uCcm2=qroi,
            Q_modelo_ramo_uCcm2=q,
            Q_pico_ROI_uCcm2=qroi if not reasons else np.nan,
            Q_pico_ramo_extrapolado_uCcm2=q if not reasons else np.nan,
            Q_pico_ramo_extrapolado_se_uCcm2=qse if not reasons else np.nan,
            duracao_modelo_FWHM_s=duration,
            duracao_FWHM_s=duration if not reasons else np.nan,
            fracao_carga_fora_ROI=abs(q - qroi) / max(abs(q), 1e-30),
            correlacao_max_entre_componentes=maxcorr,
            observacoes=' | '.join(warnings),
            coluna_J=column_name(problem.sign, row['pico_id']),
        )
        for key, param, factor in [
            ('altura', 'height', problem.ys),
            ('E_centro', 'center', problem.xs),
            ('FWHM', 'fwhm', problem.xs),
            ('eta_L', 'eta', 1.0),
            ('assimetria', 'asym', 1.0),
        ]:
            ref = refs[param]
            value = 0.0 if ref[0] is None else float(se[ref[0]]) * factor
            name = {
                'altura': 'altura_se_uAcm2',
                'E_centro': 'E_centro_se_kVcm',
                'FWHM': 'FWHM_se_kVcm',
                'eta_L': 'eta_L_se',
                'assimetria': 'assimetria_se',
            }[key]
            row[name] = value if not reasons else np.nan
        components.append(row)
    qtotal = sum(qvalues)
    g = np.sum(qgrads, axis=0)
    qse = float(np.sqrt(max(0, g @ cov @ g))) if cov is not None else np.nan
    if cov is not None:

        def physical_scale(name):
            if name.endswith((':height', 'aux_constante', 'aux_inclinacao')):
                return problem.ys
            if name.endswith((':center', ':fwhm')):
                return problem.xs
            return 1.0

        for i in range(nv):
            for j in range(i, nv):
                covrows.append(
                    dict(
                        ramo=problem.sign,
                        parametro_1=problem.names[i],
                        parametro_2=problem.names[j],
                        covariancia=float(cov[i, j])
                        * physical_scale(problem.names[i])
                        * physical_scale(problem.names[j]),
                        correlacao=float(corr[i, j]),
                        convencao='height in µA/cm²; center and FWHM in kV/cm; auxiliary slope uses (E−ROI center)/ROI half-width',
                    )
                )
    local0 = problem.auxiliary(p, np.array([0.0]))[0]
    localslope = problem.auxiliary(p, np.array([1.0]))[0] - local0
    np_ident = sum((bool(r['resolvido']) for r in components))
    sum_ok = bool(sum_ok and sum_supported)
    status = (
        'ok'
        if sum_ok and np_ident == len(components)
        else 'stable sum; individual components unresolved'
        if sum_ok
        else 'unresolved sum: review the ROI, background and components'
    )
    aggregate = dict(
        ramo=problem.sign,
        modo='fit',
        resolvido=sum_ok,
        status=status,
        multipicos=True,
        N_componentes=len(components),
        N_componentes_resolvidos=np_ident,
        otimizador_convergiu=bool(fit.success),
        ajuste_conjunto=joint,
        ROI_min_kVcm=problem.lo,
        ROI_max_kVcm=problem.hi,
        N_usado=n,
        N_parametros_livres=nv,
        fundo_local=problem.branch.get('baseline', 'zero'),
        fundo_local_intercepto_uAcm2=float(local0),
        fundo_local_inclinacao=float(localslope),
        RMSE_uAcm2=float(np.sqrt(rss / n)),
        R2=1 - rss / max(float(np.sum((problem.raw - problem.raw.mean()) ** 2)), 1e-30),
        Q_pico_ROI_uCcm2=sum((r['Q_modelo_ROI_uCcm2'] for r in components)),
        Q_pico_ramo_extrapolado_uCcm2=qtotal,
        Q_pico_ramo_extrapolado_se_uCcm2=qse,
        condicao_jacobiano=cond,
        ruido_estimado_uAcm2=problem.noise,
        N_media_movel=problem.window,
        observacoes='Standard errors are conditional on noise and background models. Differentiation can correlate samples.',
    )
    for name in (
        'altura_uAcm2',
        'altura_se_uAcm2',
        'E_centro_kVcm',
        'E_centro_se_kVcm',
        'FWHM_kVcm',
        'FWHM_se_kVcm',
        'eta_L',
        'eta_L_se',
        'duracao_FWHM_s',
        'Q_pico_ROI_se_uCcm2',
    ):
        aggregate[name] = np.nan
    if len(components) == 1 and components[0]['resolvido']:
        for key in (
            'altura_uAcm2',
            'altura_se_uAcm2',
            'E_centro_kVcm',
            'E_centro_se_kVcm',
            'FWHM_kVcm',
            'FWHM_se_kVcm',
            'eta_L',
            'eta_L_se',
        ):
            aggregate[key] = components[0][key]
    k = nv + 1
    safe = max(rss, n * 1e-24)
    aic = n * np.log(safe / n) + 2 * k
    aggregate.update(
        AIC=float(aic),
        BIC=float(n * np.log(safe / n) + k * np.log(n)),
        AICc=float(aic + 2 * k * (k + 1) / (n - k - 1)) if n > k + 1 else np.nan,
    )
    points = problem.curve.iloc[problem.take][['t_s', 'E_kVcm', 'ramo']].copy()
    points['J_residual_uAcm2'] = problem.raw
    points['J_ajuste_filtrada_uAcm2'] = problem.y * problem.ys
    points['J_modelo_local_uAcm2'] = problem.model(p)
    points['residuo_ajuste_uAcm2'] = problem.raw - problem.model(p)
    for row, values in zip(components, problem.values(p)):
        points[row['coluna_J']] = values
    return (aggregate, components, points, covrows)


def analyze(curve, review, prefitted=None, details=None):
    cfg = configuration(review)
    c = curve.copy()
    source = cfg['source']
    summary = {}
    warnings = []
    rows = []
    components = []
    points = []
    covrows = []
    col = {
        'branches': 'J_residual_ramos_uAcm2',
        'joint': 'J_residual_conjunto_uAcm2',
        'background': 'J_bg_residual_uAcm2',
    }.get(source)
    if col not in c:
        rows = [
            dict(
                ramo=s,
                modo=cfg['branches'][str(s)]['mode'],
                status='background unavailable',
                resolvido=False,
                multipicos=True,
            )
            for s in (1, -1)
        ]
        return (
            c,
            pd.DataFrame(rows),
            pd.DataFrame(),
            {},
            ['Multi-peak fit: selected background unavailable.'],
        )
    raw = c[col].to_numpy()
    window = int(cfg['window'])
    filtered = smooth_residual(c, raw, window, review.period)
    c['J_pv_entrada_uAcm2'] = raw
    c['J_pv_suave_uAcm2'] = filtered
    for key in ('J_pv_pico_uAcm2', 'J_pv_modelo_local_uAcm2', 'J_pv_fundo_local_uAcm2'):
        c[key] = np.nan
    valid = {}
    fitted_signs = []
    solutions = {}
    for sign in (1, -1):
        checkpoint()
        branch = cfg['branches'][str(sign)]
        mode = branch['mode']
        idx, tt = branch_order(c, sign, review.period)
        row = dict(
            ramo=sign,
            modo=mode,
            resolvido=False,
            status='not analyzed',
            multipicos=True,
            N_componentes=0,
            N_componentes_resolvidos=0,
        )
        if mode == 'none':
            row['status'] = 'no visible peak — user declaration'
            c.loc[idx, 'J_pv_pico_uAcm2'] = 0.0
            valid[sign] = True
        elif mode == 'fit':
            try:
                pre = (prefitted or {}).get(sign)
                if pre and 'problem' in pre:
                    problem = pre['problem']
                    problem.y = filtered[problem.take] / problem.ys
                    problem.raw = raw[problem.take]
                    fit = pre['fit']
                    alternatives = []
                    joint = True
                    cov = pre.get('covariance')
                else:
                    problem = Problem(c, raw, filtered, branch, sign, review.period, window)
                    fit, alternatives = solve(problem)
                    joint = False
                    cov = None
                row, comp, pts, cv = describe(problem, fit, alternatives, cov, joint)
                components.extend(comp)
                points.append(pts)
                covrows.extend(cv)
                solutions[sign] = (problem, fit.x)
                values = problem.values(fit.x, c.E_kVcm.to_numpy()[idx])
                for rec, y in zip(comp, values):
                    c[rec['coluna_J']] = np.nan
                    c.loc[idx, rec['coluna_J']] = y
                c.loc[problem.roi, 'J_pv_modelo_local_uAcm2'] = problem.model(
                    fit.x, c.E_kVcm.to_numpy()[problem.roi]
                )
                c.loc[problem.roi, 'J_pv_fundo_local_uAcm2'] = problem.auxiliary(
                    fit.x, c.E_kVcm.to_numpy()[problem.roi]
                )
                if row['resolvido']:
                    c.loc[idx, 'J_pv_pico_uAcm2'] = values.sum(axis=0)
                    valid[sign] = True
                    fitted_signs.append(sign)
                else:
                    valid[sign] = False
                if not all((r['resolvido'] for r in comp)):
                    warnings.append(
                        f'Multi-peak branch {sign:+}: individual separation is uncertain; review correlations and stability.'
                    )
            except (ValueError, RuntimeError, np.linalg.LinAlgError) as exc:
                row['status'] = 'unresolved: ' + str(exc)
                valid[sign] = False
                warnings.append(row['status'])
        else:
            valid[sign] = False
        row.update(fonte_residual=source, suporte_subtracao='branch')
        suffix = 'mais' if sign == 1 else 'menos'
        summary[f'PV_status_{suffix}'] = row['status']
        summary[f'PV_modo_{suffix}'] = mode
        summary[f'MP_N_componentes_{suffix}'] = row.get('N_componentes', 0)
        for key in (
            'altura_uAcm2',
            'altura_se_uAcm2',
            'E_centro_kVcm',
            'E_centro_se_kVcm',
            'FWHM_kVcm',
            'FWHM_se_kVcm',
            'eta_L',
            'eta_L_se',
            'Q_pico_ROI_uCcm2',
            'Q_pico_ROI_se_uCcm2',
            'Q_pico_ramo_extrapolado_uCcm2',
            'Q_pico_ramo_extrapolado_se_uCcm2',
            'duracao_FWHM_s',
        ):
            summary[f'PV_{key}_{suffix}'] = row.get(key, np.nan) if row.get('resolvido') else np.nan
        if valid.get(sign):
            rest = raw[idx] - c.loc[idx, 'J_pv_pico_uAcm2'].to_numpy()
            row.update(
                Q_restante_ramo_uCcm2=float(np.trapezoid(rest, tt)),
                Q_restante_absoluta_ramo_uCcm2=float(np.trapezoid(abs(rest), tt)),
                J_restante_maxabs_uAcm2=float(np.max(abs(rest))),
                W_restante_ramo_Jcm3=float(np.trapezoid(c.E_kVcm.to_numpy()[idx] * rest, tt) * 0.001),
            )
            for key in (
                'Q_restante_ramo_uCcm2',
                'Q_restante_absoluta_ramo_uCcm2',
                'J_restante_maxabs_uAcm2',
                'W_restante_ramo_Jcm3',
            ):
                summary[f'PV_{key}_{suffix}'] = row[key]
        rows.append(row)
    complete = all((valid.get(s, False) for s in (1, -1)))
    if complete:
        for vertex in np.flatnonzero(c.ramo.to_numpy() == 0):
            values = [
                float(solutions[s][0].values(solutions[s][1], np.array([c.E_kVcm.iloc[vertex]])).sum())
                if s in solutions
                else 0.0
                for s in (1, -1)
            ]
            c.loc[vertex, 'J_pv_pico_uAcm2'] = np.mean(values)
        sign = int(c.ramo.iloc[-1])
        if sign in solutions:
            c.loc[c.index[-1], 'J_pv_pico_uAcm2'] = float(
                solutions[sign][0].values(solutions[sign][1], np.array([c.E_kVcm.iloc[-1]])).sum()
            )
        elif sign in (-1, 1):
            c.loc[c.index[-1], 'J_pv_pico_uAcm2'] = 0.0
    c['J_pv_resto_uAcm2'] = raw - c.J_pv_pico_uAcm2
    summary.update(
        MP_ativo=True,
        PV_fonte_residual=source,
        PV_suporte='branch',
        PV_media_movel=window,
        PV_restante_disponivel=complete,
        PV_reconstrucao_disponivel=bool(complete and fitted_signs),
        PV_reconstrucao_parcial=bool(complete and len(fitted_signs) == 1),
    )
    if complete:
        dpeak, jpeak = _integral_in_time(c, c.J_pv_pico_uAcm2, review.period)
        dinput, jinput = _integral_in_time(c, raw, review.period)
        rest = jinput - jpeak
        drest = cumulative_trapezoid(rest, c.t_s, initial=0.0)
        c['J_pv_pico_uAcm2'] = jpeak
        c['J_pv_resto_uAcm2'] = rest
        for name, values in [('entrada', dinput), ('resto', drest)]:
            c[f'D_pv_{name}_integrada_uCcm2'] = values
        c['D_pv_resto_centrada_uCcm2'] = _center(drest)
        summary.update(
            PV_Q_restante_ciclo_uCcm2=float(drest[-1] - drest[0]),
            PV_Q_restante_absoluta_ciclo_uCcm2=float(np.trapezoid(abs(rest), c.t_s)),
            PV_W_restante_ciclo_Jcm3=float(np.trapezoid(c.E_kVcm * rest, c.t_s) * 0.001),
        )
        if fitted_signs:
            c['D_pv_picos_integrada_uCcm2'] = dpeak
            c['D_pv_picos_centrada_uCcm2'] = _center(dpeak)
            diel = 'D_bg_diel_integrada_uCcm2' if source == 'background' else 'D_diel_integrada_uCcm2'
            if diel in c:
                c['D_pv_mais_diel_centrada_uCcm2'] = _center(dpeak + c[diel].to_numpy())
            summary.update(
                PV_D_amplitude_uCcm2=float(np.ptp(dpeak) / 2),
                PV_Q_desbalanco_ciclo_uCcm2=float(dpeak[-1] - dpeak[0]),
                PV_desbalanco_rel=float(abs(dpeak[-1] - dpeak[0]) / max(np.ptp(dpeak), 1e-30)),
            )
    table = pd.DataFrame(rows)
    table.attrs['component_records'] = components
    if details is not None:
        integral_blocks = []
        for sign in (1, -1):
            idx, tt = branch_order(c, sign, review.period, True)
            field = c.E_kVcm.to_numpy()[idx]
            for row in (r for r in components if r['ramo'] == sign):
                values = evaluate_record(row, field)
                integrated = cumulative_trapezoid(values, tt, initial=0.0)
                integral_blocks.append(
                    pd.DataFrame(
                        dict(
                            ramo=sign,
                            pico_id=row['pico_id'],
                            nome=row['nome'],
                            resolvido=row['resolvido'],
                            t_s_circular=tt,
                            tempo_no_ramo_s=tt - tt[0],
                            E_kVcm=field,
                            J_modelo_componente_uAcm2=values,
                            D_modelo_componente_uCcm2=integrated,
                            D_modelo_componente_centrada_uCcm2=_center(integrated),
                        )
                    )
                )
        details.update(
            components=pd.DataFrame(components),
            covariance=pd.DataFrame(covrows),
            component_curves=pd.concat(integral_blocks, ignore_index=True)
            if integral_blocks
            else pd.DataFrame(),
        )
    return (
        c,
        table,
        pd.concat(points, ignore_index=True) if points else pd.DataFrame(),
        summary,
        warnings,
    )


def joint_background(c, review, cfg, x, initial, eligible, base_indexes, escale, rscale):
    pcfg = configuration(review)
    if pcfg['source'] != 'background' or pcfg['window'] != 1:
        raise ValueError(
            'Multi-peak refinement requires the advanced background and no additional moving averaging.'
        )
    if any((pcfg['branches'][str(s)]['mode'] == 'off' for s in (1, -1))):
        raise ValueError('Configure both branches before joint refinement.')
    raw = c.J_uAcm2.to_numpy()
    e = c.E_kVcm.to_numpy()
    residual = raw - x @ initial
    problems = []
    indexes = list(base_indexes)
    p0 = []
    lower = []
    upper = []
    offset = 0
    for sign in (1, -1):
        b = pcfg['branches'][str(sign)]
        if b['mode'] == 'none':
            continue
        problem = Problem(
            c,
            residual,
            residual,
            {**b, 'baseline': 'zero'},
            sign,
            review.period,
            1,
            eligible,
        )
        guess, _ = solve(problem, starts=min(3, int(b.get('starts', 6))))
        problems.append((problem, offset))
        offset += len(problem.p0)
        p0.extend(guess.x)
        lower.extend(problem.lower)
        upper.extend(problem.upper)
        indexes.extend(problem.take)
    if not problems:
        return (initial, {}, np.asarray(base_indexes), None, 0)
    take = np.unique(np.asarray(indexes, int))
    xx = x[take]
    yy = raw[take]
    ys = max(np.ptp(yy), 1e-10)

    def values(p, indices):
        out = np.zeros(len(indices))
        branches = c.ramo.to_numpy()[indices]
        for problem, start in problems:
            mask = branches == problem.sign
            out[mask] += problem.values(p[start : start + len(problem.p0)], e[indices][mask]).sum(axis=0)
        return out

    def objective(p):
        checkpoint()
        peak = values(p, take)
        beta = np.linalg.lstsq(xx, yy - peak, rcond=None)[0]
        return (xx @ beta + peak - yy) / ys

    if len(p0):
        fit = least_squares(
            objective,
            np.asarray(p0),
            bounds=(lower, upper),
            x_scale='jac',
            max_nfev=1400,
            ftol=1e-10,
            xtol=1e-10,
            gtol=1e-10,
        )
    else:
        fit = SimpleNamespace(x=np.array([]), success=True, nfev=0)
    if not fit.success:
        raise ValueError('Joint multi-peak refinement did not converge; the initial background was retained.')
    beta = np.linalg.lstsq(xx, yy - values(fit.x, take), rcond=None)[0]
    jp = np.empty((len(take), len(fit.x)))
    for j in range(len(fit.x)):
        step = 1e-05 * max(abs(fit.x[j]), 0.01)
        a = fit.x.copy()
        b = fit.x.copy()
        a[j] += step
        b[j] -= step
        jp[:, j] = (values(a, take) - values(b, take)) / (2 * step * ys)
    fulljac = np.column_stack([xx / ys, jp])
    cov, _ = covariance(fulljac, objective(fit.x))
    if review.moving_window > 1:
        cov = None
    prefit = {}
    for problem, start in problems:
        count = len(problem.p0)
        block = (
            None
            if cov is None
            else cov[
                xx.shape[1] + start : xx.shape[1] + start + count,
                xx.shape[1] + start : xx.shape[1] + start + count,
            ]
        )
        par = fit.x[start : start + count]
        jac = np.empty((len(problem.take), count))
        for j in range(count):
            step = 1e-05 * max(abs(par[j]), 0.01)
            a = par.copy()
            b = par.copy()
            a[j] += step
            b[j] -= step
            jac[:, j] = (problem.model(a) - problem.model(b)) / (2 * step * problem.ys)
        prefit[problem.sign] = dict(
            problem=problem,
            fit=SimpleNamespace(x=par, success=True, jac=jac, nfev=fit.nfev),
            covariance=block,
        )
    return (
        beta,
        prefit,
        take,
        None if cov is None else cov[: xx.shape[1], : xx.shape[1]],
        int(fit.nfev),
    )


def prefitted_values(prefit, e):
    if 'problem' in prefit:
        return prefit['problem'].values(prefit['fit'].x, e).sum(axis=0)
    return pseudo_voigt(e, prefit['height'], prefit['center'], prefit['fwhm'], prefit['eta'])


def extended(curve, table, period, n=800):
    records = table.attrs.get('component_records', [])
    blocks = []
    for sign in (1, -1):
        rows = [r for r in records if r['ramo'] == sign]
        if not rows:
            continue
        idx, tt = branch_order(curve, sign, period, True)
        field = curve.E_kVcm.to_numpy()[idx]
        order = np.argsort(field)
        grid = np.linspace(field.min(), field.max(), n)
        grid = grid if sign == 1 else grid[::-1]
        time = np.interp(grid, field[order], tt[order])
        branch = table[table.ramo == sign].iloc[0]
        lo, hi = (branch.ROI_min_kVcm, branch.ROI_max_kVcm)
        summed = np.zeros(n)
        for row in rows:
            peak = evaluate_record(row, grid)
            summed += peak
            blocks.append(
                pd.DataFrame(
                    dict(
                        ramo=sign,
                        pico_id=row['pico_id'],
                        nome=row['nome'],
                        tipo='componente',
                        resolvido=row['resolvido'],
                        E_kVcm=grid,
                        t_s_circular=time,
                        tempo_no_ramo_s=time - tt[0],
                        J_pico_pv_uAcm2=peak,
                        J_fundo_local_uAcm2=0.0,
                        J_modelo_local_uAcm2=peak,
                        dentro_ROI=(grid >= lo) & (grid <= hi),
                    )
                )
            )
        local = (
            branch.get('fundo_local_intercepto_uAcm2', 0.0) + branch.get('fundo_local_inclinacao', 0.0) * grid
        )
        blocks.append(
            pd.DataFrame(
                dict(
                    ramo=sign,
                    pico_id='soma',
                    nome='Sum',
                    tipo='soma',
                    resolvido=bool(branch.resolvido),
                    E_kVcm=grid,
                    t_s_circular=time,
                    tempo_no_ramo_s=time - tt[0],
                    J_pico_pv_uAcm2=summed,
                    J_fundo_local_uAcm2=local,
                    J_modelo_local_uAcm2=summed + local,
                    dentro_ROI=(grid >= lo) & (grid <= hi),
                )
            )
        )
    return pd.concat(blocks, ignore_index=True) if blocks else pd.DataFrame()


def compare_models(curve, review, sign, max_peaks=3):
    cfg = configuration(review)
    branch = cfg['branches'][str(sign)]
    source = cfg['source']
    col = {
        'branches': 'J_residual_ramos_uAcm2',
        'joint': 'J_residual_conjunto_uAcm2',
        'background': 'J_bg_residual_uAcm2',
    }[source]
    if col not in curve:
        raise ValueError('Fit a background before comparing models.')
    raw = curve[col].to_numpy()
    filtered = smooth_residual(curve, raw, cfg['window'], review.period)
    candidates = []
    results = []
    base = [s for s in branch.get('components', []) if s.get('enabled', True)]
    part = curve[
        (curve.ramo == sign) & (curve.E_kVcm >= branch['lo']) & (curve.E_kVcm <= branch['hi'])
    ].sort_values('E_kVcm')
    if len(part) < 16:
        raise ValueError('Fewer than 16 samples in the common ROI for model comparison.')
    e = part.E_kVcm.to_numpy()
    y = int(branch.get('polarity', sign)) * filtered[part.index.to_numpy()]
    found, _ = find_peaks(y, prominence=max(np.ptp(y) * 0.05, 1e-12), distance=max(1, len(y) // 12))
    centers = list(e[found[np.argsort(y[found])[::-1]]]) if len(found) else [float(e[np.argmax(y)])]
    for count, shape in [(1, 'pv'), (1, 'split')] + [(k, 'pv') for k in range(2, int(max_peaks) + 1)]:
        checkpoint(f'Comparando {count} peak(s) ' + ('asymmetric' if shape == 'split' else 'symmetric'))
        b = copy.deepcopy(branch)
        b.update(
            multi=True,
            components=[],
            shared_eta=count > 1 and branch.get('shared_eta', False),
            starts=min(6, int(branch.get('starts', 6))),
        )
        for k in range(count):
            if count == len(base) and shape == 'pv':
                s = copy.deepcopy(base[k])
            else:
                center = centers[k] if k < len(centers) else float(np.quantile(e, (k + 1) / (count + 1)))
                s = new_component(b, sign, center, k + 1)
                s['fwhm'] = (b['hi'] - b['lo']) / (count * 2.5)
            s['shape'] = shape
            b['components'].append(s)
        name = f'{count} PV ' + ('asymmetric' if shape == 'split' else 'symmetric component(s)')
        candidates.append(b)
        try:
            problem = Problem(curve, raw, filtered, b, sign, review.period, cfg['window'])
            fit, trials = solve(problem)
            row, comps, _, _ = describe(problem, fit, trials)
            results.append(
                dict(
                    modelo=name,
                    N_picos=count,
                    N_livres=len(fit.x),
                    N_usado=len(problem.take),
                    RMSE_uAcm2=row['RMSE_uAcm2'],
                    AIC=row['AIC'],
                    AICc=row['AICc'],
                    BIC=row['BIC'],
                    soma_resolvida=row['resolvido'],
                    componentes_resolvidos=row['N_componentes_resolvidos'],
                    status=row['status'],
                )
            )
            for s, r in zip(b['components'], problem.records(fit.x)):
                s.update(
                    center=r['E_centro_kVcm'],
                    height=abs(r['altura_uAcm2']),
                    fwhm=r['FWHM_kVcm'],
                    eta=r['eta_L'],
                    asym=r['assimetria'],
                )
        except (ValueError, RuntimeError, np.linalg.LinAlgError) as exc:
            results.append(
                dict(
                    modelo=name,
                    N_picos=count,
                    status=str(exc),
                    soma_resolvida=False,
                    BIC=np.nan,
                )
            )
    table = pd.DataFrame(results)
    table['Delta_BIC'] = table.BIC - table.BIC.min()
    table['ROI_min_kVcm'] = branch['lo']
    table['ROI_max_kVcm'] = branch['hi']
    table['fonte_residual'] = source
    table['N_media_movel'] = cfg['window']
    table['fundo_auxiliar_comum'] = branch.get('baseline', 'zero')
    table['criterio'] = 'nominal; differentiated or filtered noise may be correlated'
    return (table, candidates)
