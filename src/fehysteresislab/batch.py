"""Copy complete review settings, then refit each signal independently."""

import copy
from .io import parse_markers
from .markers import source_folder


def batch_targets(sources, reference, marker=None, value=None, unit=None, folder=False, match='and'):
    selected = []
    for source in sources:
        if source.uid == reference.uid:
            continue
        checks = []
        if marker:
            try:
                item = parse_markers(source.content).get(marker)
            except ValueError:
                item = None
            checks.append(
                item is not None
                and (value is None or item['value'] == value)
                and (unit is None or item['unit'] == unit)
            )
        if folder:
            checks.append(source_folder(source) == source_folder(reference))
        if checks and (all(checks) if match == 'and' else any(checks)):
            selected.append(source)
    return selected


def copied_review(review, reference_signal, target_signal):
    out = copy.deepcopy(review)
    phase_start = (review.start - reference_signal.start) / reference_signal.period
    out.start = target_signal.start + phase_start * target_signal.period
    out.period = review.period / reference_signal.period * target_signal.period
    t = target_signal.data.t_s.to_numpy()
    if out.start < t[0] - 1e-10 or out.start + out.period > t[-1] + 1e-10:
        raise ValueError('The transferred period lies outside this record; select it manually.')
    out.approved = False
    out.period_confirmed = True
    out.fits_confirmed = out.baseline_confirmed = False
    out.notes = (out.notes + '\nBatch fit: copied settings; results require individual review.').strip()
    return out
