"""Time-domain period detection shared by the publication workflow."""

import numpy as np
from scipy.signal import savgol_filter, find_peaks

EPS0 = 8.8541878128e-12


def odd(n, limit=None):
    value = max(5, int(n) // 2 * 2 + 1)
    return min(value, (int(limit) - 1) // 2 * 2 + 1) if limit else value


def segment_cycles(t, v, nominal_f, settings):
    dt = float(np.median(np.diff(t)))
    flags = []
    if np.ptp(v) < 1e-10:
        raise ValueError('The field is constant; no cycle can be identified.')
    if nominal_f is None or not np.isfinite(nominal_f) or nominal_f <= 0:
        spectrum = np.abs(np.fft.rfft(v - v.mean()))
        spectrum[0] = 0
        freq = np.fft.rfftfreq(len(v), dt)
        nominal_f = float(freq[np.argmax(spectrum)])
        flags.append('frequency_missing_initial_FFT_estimate')
    ns = 1 / (nominal_f * dt)
    vv = savgol_filter(v, odd(ns * 0.007, len(v) - 2), 2)
    peaks, _ = find_peaks(vv, prominence=0.3 * np.ptp(vv), distance=max(2, int(0.7 * ns)))
    if len(peaks) < 2:
        alternate, _ = find_peaks(vv, prominence=0.3 * np.ptp(vv), distance=max(3, int(len(v) / 30)))
        if len(alternate) >= 2:
            peaks = alternate
    if len(peaks) >= 2:
        periods = np.diff(t[peaks])
        T = float(np.median(periods))
        if np.std(periods) / T > 0.02:
            flags.append('period_variation_above_2pct')
    elif len(peaks) == 1 and nominal_f > 0:
        T = 1 / nominal_f
        flags.append('period_from_marker_without_temporal_redundancy')
    else:
        raise ValueError('Could not identify periodic field maxima.')
    fm = 1 / T
    idx = min(settings.discard_cycles, len(peaks) - 1)
    if settings.discard_cycles >= len(peaks):
        flags.append('fewer_cycles_than_requested_discard')

    def anchor(ip):
        mask = (t > t[ip] - 0.35 * T) & (t < t[ip] - 0.15 * T)
        if mask.sum() < 4:
            return float(t[ip] - 0.25 * T)
        iz = np.where(mask)[0][np.argmin(np.abs(vv[mask]))]
        local = np.abs(t - t[iz]) < 0.025 * T
        if local.sum() < 3:
            return float(t[ip] - 0.25 * T)
        b = np.polyfit(t[local] - t[iz], vv[local], 1)
        return float(t[iz] - b[1] / b[0]) if abs(b[0]) > 1e-12 else float(t[ip] - 0.25 * T)

    start = anchor(peaks[idx])
    while start < t[0] - dt * 0.1:
        start += T
    count = int(np.floor((t[-1] - start + dt * 0.02) / T))
    if count < 1:
        if idx > 0:
            start = anchor(peaks[0])
            count = int(np.floor((t[-1] - start + dt * 0.02) / T))
            flags.append('discard_not_applied_insufficient_complete_cycles')
        if count < 1:
            raise ValueError('No complete cycle is available after segmentation.')
    if settings.max_cycles:
        count = min(count, settings.max_cycles)
    if count == 1:
        flags.append('single_cycle_between_cycle_variation_unavailable')
    if T / dt < 80:
        flags.append('fewer_than_80_original_samples_per_period')
    return (T, fm, start, count, idx + 1, flags)
