"""Explicit marker grouping. Different units always define different series.

Identifier markers (for example ``dataset_id``) still keep series apart, but they are not offered as
comparison axes and appear in series labels only when two series would otherwise share a label.
By default a marker named ``id`` or ending in ``_id`` is an identifier; a project can override this.
"""

import hashlib
import json
from pathlib import PurePosixPath

from .io import parse_markers

_explicit_identifiers = None
_across_folders = False


def set_group_across_folders(enabled):
    """Series of one sample may span folders (e.g. one folder per voltage); default: same folder only."""
    global _across_folders
    _across_folders = bool(enabled)


def group_across_folders():
    return _across_folders


def default_identifier(key):
    return key == 'id' or key.endswith('_id')


def set_identifier_markers(keys):
    """Explicit identifier set for the open project; None restores the default naming rule."""
    global _explicit_identifiers
    _explicit_identifiers = None if keys is None else {str(k).lower() for k in keys}


def identifier_markers():
    return None if _explicit_identifiers is None else set(_explicit_identifiers)


def is_identifier(key):
    return default_identifier(key) if _explicit_identifiers is None else key in _explicit_identifiers


PROGRESS_MARKERS = frozenset({'cycle', 'cycles', 'elapsed_time', 'elapsed', 'time_since_start', 'timestamp'})


def is_progress(key):
    """Markers that record when a file was taken in a sequence (cycle count, elapsed time).

    They advance together, so on a cycle or time axis none of them may split a series.
    """
    return key in PROGRESS_MARKERS


def series_sample(result):
    """Sample name that identifies a series.

    Without a name entered at import, the containing folder supplies the sample name. When series
    may span folders, such a folder-derived name is folder identity too and is ignored (None).
    """
    if _across_folders and result.signal.metadata.get('sample_from_folder'):
        return None
    return result.summary['amostra']


def join_label(sample, description):
    parts = [p for p in (sample, description) if p]
    return ' | '.join(parts) if parts else 'all files'


def source_folder(source):
    return str(PurePosixPath(source.origin.replace('\\', '/').replace('::', '/')).parent)


def marker_catalog(sources, include_identifiers=True):
    items = set()
    for source in sources:
        try:
            items.update(((k, v['unit']) for k, v in parse_markers(source.content).items()))
        except ValueError:
            continue
    if not include_identifiers:
        items = {(k, u) for k, u in items if not is_identifier(k)}
    return sorted(items)


def _describe(markers):
    return ', '.join((f'{k}={v["value"]:g} {v["unit"]}'.strip() for k, v in sorted(markers.items())))


def marker_groups(results, key, unit):
    groups = {}
    for r in results:
        markers = r.signal.metadata.get('markers', {})
        if key not in markers or markers[key]['unit'] != unit:
            continue
        fixed = {k: v for k, v in markers.items() if k != key and not (is_progress(key) and is_progress(k))}
        folder = source_folder(r.signal.source)
        identity = json.dumps([series_sample(r), None if _across_folders else folder, fixed], sort_keys=True)
        uid = hashlib.sha256(identity.encode()).hexdigest()[:16]
        if uid not in groups:
            shown = {k: v for k, v in fixed.items() if not is_identifier(k)}
            hidden = {k: v for k, v in fixed.items() if is_identifier(k)}
            description = _describe(shown)
            groups[uid] = dict(
                label=join_label(series_sample(r), description),
                identifiers=_describe(hidden),
                results=[],
                folder=folder,
                sample=r.summary['amostra'],
                nominal=0.0,
            )
        groups[uid]['results'].append(r)
    labels = [g['label'] for g in groups.values()]
    for g in groups.values():
        if labels.count(g['label']) > 1:
            g['label'] += ' | ' + (g['identifiers'] or g['folder'])
    labels = [g['label'] for g in groups.values()]
    for g in groups.values():
        if labels.count(g['label']) > 1:
            g['label'] += ' | ' + g['folder']
    return groups
