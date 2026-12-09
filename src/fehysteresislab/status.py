"""Review status of a file and of each workflow step, derived from its review and result.

Pure functions (no Qt), so the navigation bar, the file tree and the tests share one definition.
"""

from __future__ import annotations

DONE, ATTENTION, PENDING, OPTIONAL, UNAVAILABLE = (
    'done',
    'attention',
    'pending',
    'optional',
    'unavailable',
)
SYMBOLS = {DONE: '✓', ATTENTION: '⚠', PENDING: '○', OPTIONAL: '–', UNAVAILABLE: '✕'}
COLORS = {
    DONE: '#4ade80',
    ATTENTION: '#fbbf24',
    PENDING: '#cbd5e1',
    OPTIONAL: '#94a3b8',
    UNAVAILABLE: '#f87171',
}

# Notes that are always shown for transparency; they do not signal a problem with this file.
INFORMATIONAL_PREFIXES = ('Pr and vertical asymmetry depend on centering',)


def attention_warnings(result):
    """Warnings of a result that call for the user's attention (informational notes excluded)."""
    if result is None:
        return []
    energy_note = str(result.summary.get('observacoes_energia') or '')
    out = []
    for w in result.warnings:
        text = str(w)
        if text.startswith(INFORMATIONAL_PREFIXES) or (energy_note and text == energy_note):
            continue
        if text not in out:
            out.append(text)
    return out


def _fits_status(result):
    fits = result.fits
    if fits is None or fits.empty:
        return ATTENTION
    return DONE if len(fits) == 6 and fits.status.eq('ok').all() else ATTENTION


def _background_status(result, review):
    advanced = (getattr(review, 'background_fit', None) or {}).get('mode', 'off') not in ('off', None)
    if advanced:
        return DONE if result.summary.get('BG_status') == 'ok' else ATTENTION
    b = result.baselines
    return DONE if b is not None and len(b) == 2 and b.status.eq('ok').all() else ATTENTION


def _peak_status(result):
    p = result.peak_fits
    if p is None or p.empty or 'modo' not in p:
        return OPTIONAL
    active = p[p.modo.astype(str) != 'none']
    if active.empty:
        return OPTIONAL
    return DONE if active.status.astype(str).eq('ok').all() else ATTENTION


def step_status(review, result, invalid=False):
    """Status per step key: period, pe, je, peaks, contributions, diagnostics."""
    if invalid:
        return {k: UNAVAILABLE for k in ('period', 'pe', 'je', 'peaks', 'contributions', 'diagnostics')}
    period = DONE if review is not None and review.period_confirmed else PENDING
    if result is None or period != DONE:
        return dict(
            period=period,
            pe=PENDING,
            je=PENDING,
            peaks=OPTIONAL,
            contributions=PENDING,
            diagnostics=PENDING,
        )
    return dict(
        period=period,
        pe=_fits_status(result),
        je=_background_status(result, review),
        peaks=_peak_status(result),
        contributions=DONE,
        diagnostics=ATTENTION if attention_warnings(result) else DONE,
    )


NOTE_TIPS = {
    'changed': 'Settings changed: apply the fits or validate the file to recompute.',
    'choose columns': 'Choose the time, field and charge-density columns of this file.',
    'geometry changed': 'Import settings changed: open the file to recompute it.',
    'unavailable': 'The file could not be read with the current import settings.',
}
STAGE_TIPS = {
    'new': 'Not opened yet.',
    'pending': 'Open the file and confirm its period.',
    'ready': 'Fits computed without warnings: validate and approve.',
    'check fits': 'At least one fit or background needs attention.',
    'warnings': 'Fits are valid, but the diagnostics report warnings.',
    'approved': 'Validated and approved by the user. Remaining warnings, if any, are listed below.',
}


def file_stage(review, result, invalid=False, note=None):
    """(status, short text) shown in the Stage column of the file tree."""
    if invalid:
        return UNAVAILABLE, note or 'unavailable'
    if note:
        return ATTENTION, note
    if review is None:
        return PENDING, 'new'
    if review.approved:
        # A manual approval is the user's decision: green, even when warnings remain (see tooltip).
        return DONE, 'approved'
    if not review.period_confirmed:
        return PENDING, 'pending'
    steps = step_status(review, result)
    if ATTENTION in (steps['pe'], steps['je'], steps['peaks']):
        return ATTENTION, 'check fits'
    if result is not None and attention_warnings(result):
        return ATTENTION, 'warnings'
    return PENDING, 'ready' if result is not None else 'pending'


def stage_tooltip(review, result, invalid=False, note=None):
    _, text = file_stage(review, result, invalid, note)
    lines = [NOTE_TIPS.get(text) or STAGE_TIPS.get(text) or text]
    if result is not None:
        bad = result.fits[result.fits.status != 'ok'] if not result.fits.empty else result.fits
        for row in bad.itertuples():
            lines.append(f'{row.parametro}: {row.status}')
        lines.extend(attention_warnings(result))
    return '\n'.join(dict.fromkeys(lines))


LIGHT_COLORS = {
    DONE: '#15803d',
    ATTENTION: '#b45309',
    PENDING: '#475569',
    OPTIONAL: '#64748b',
    UNAVAILABLE: '#b91c1c',
}


def status_color(status):
    """Status color with enough contrast for the active theme."""
    from . import theme

    return (LIGHT_COLORS if theme.CURRENT_THEME == 'light' else COLORS)[status]
