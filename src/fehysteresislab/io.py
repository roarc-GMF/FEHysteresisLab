"""Reading data without modifying the original file; portable projects are JSON + ZIP, never pickle."""

from __future__ import annotations
from dataclasses import asdict, dataclass
from pathlib import Path
import copy, csv, json, re, unicodedata, zipfile
import numpy as np
import pandas as pd
from .models import Source, ImportConfig, Project, Settings
from . import __version__

MAX_FILE = 32 * 1024 * 1024
MAX_PROJECT = 1024 * 1024 * 1024
EXTENSIONS = {'.dat', '.txt', '.csv', '.tsv'}


class NotHysteresis(ValueError):
    pass


def normal(s):
    return re.sub(
        '[^a-z0-9]',
        '',
        unicodedata.normalize('NFKD', str(s)).encode('ascii', 'ignore').decode().lower(),
    )


def decode(content):
    for enc in ('utf-8-sig', 'cp1252', 'latin-1'):
        try:
            return content.decode(enc)
        except UnicodeDecodeError:
            pass
    raise ValueError('Could not decode the file.')


def first_number(value):
    m = re.search('[-+]?(?:\\d+(?:[.,]\\d*)?|[.,]\\d+)(?:[eE][-+]?\\d+)?', value)
    return float(m[0].replace(',', '.')) if m else None


def parse_markers(content):
    """Read explicit numeric markers; optional units are retained verbatim."""
    markers = {}
    for line_number, line in enumerate(decode(content).splitlines(), 1):
        if not line.lstrip().startswith('#'):
            continue
        match = re.fullmatch(
            '\\s*#\\s*([A-Za-z][A-Za-z0-9_]*)\\s*[=:]\\s*([-+]?(?:\\d+(?:\\.\\d*)?|\\.\\d+)(?:[eE][-+]?\\d+)?)(?:\\s+(.+?))?\\s*',
            line,
        )
        if not match:
            if re.match('\\s*#\\s*[A-Za-z][A-Za-z0-9_]*\\s*[=:]', line):
                raise ValueError(
                    f'Line {line_number}: markers require a finite numeric value and an optional unit.'
                )
            continue
        key, value, unit = match.groups()
        key = key.lower()
        value = float(value)
        if not np.isfinite(value):
            raise ValueError(f'Line {line_number}: marker {key} is not finite.')
        if key in markers:
            raise ValueError(f'Line {line_number}: duplicate marker {key}.')
        markers[key] = {'value': value, 'unit': (unit or '').strip()}
    return markers


COLUMN_HEADER = ('time_s', 'electric_field_V_per_m', 'polarization_C_per_m2')

AREA_UNITS_MM2 = {'m2': 1e6, 'cm2': 100.0, 'mm2': 1.0, 'um2': 1e-6}
LENGTH_UNITS_NM = {'m': 1e9, 'mm': 1e6, 'um': 1e3, 'nm': 1.0}


def to_float(text, comma_decimal=False):
    """Parse one number; with a decimal comma, '1,5e-3' means 1.5e-3 (a point is then rejected)."""
    text = text.strip()
    if comma_decimal:
        if '.' in text:
            raise ValueError(text)
        text = text.replace(',', '.')
    return float(text)


def _unit_key(unit):
    return (
        unit.strip().replace('µ', 'u').replace('μ', 'u').replace('²', '2').replace('^', '').replace(' ', '')
    )


def marker_geometry(markers):
    """Area (mm²) and thickness (nm) from optional 'area' and 'thickness' markers, or None."""
    out = {}
    for key, units, name in (
        ('area', AREA_UNITS_MM2, 'area_mm2'),
        ('thickness', LENGTH_UNITS_NM, 'thickness_nm'),
    ):
        item = markers.get(key)
        if not item:
            continue
        unit = _unit_key(item['unit'])
        if unit not in units:
            raise ValueError(
                f'Marker {key}: unit "{item["unit"]}" is not supported; use one of {", ".join(units)}.'
            )
        value = item['value'] * units[unit]
        if not value > 0:
            raise ValueError(f'Marker {key} must be positive.')
        out[name] = value
    return out


def files_geometry(paths_or_sources):
    """Geometry markers of the files about to be imported: {origin: {'area_mm2':…, 'thickness_nm':…}}."""
    found = {}
    for source in paths_or_sources:
        try:
            geometry = marker_geometry(parse_markers(source.content))
        except ValueError:
            continue
        if geometry:
            found[source.origin] = geometry
    return found


@dataclass
class ColumnLayout:
    labels: tuple[str, ...]
    rows: list
    has_header: bool

    @property
    def count(self):
        return len(self.labels)

    @property
    def signature(self):
        return (self.has_header, self.labels)


class ColumnSelectionRequired(ValueError):
    def __init__(self, layout):
        self.layout = layout
        super().__init__(
            f'This file has {layout.count} columns. Choose the time, electric-field and polarization columns in the import dialog.'
        )


def inspect_columns(source: Source):
    """Describe a rectangular text table without guessing its physical columns."""
    if len(source.content) > MAX_FILE:
        raise ValueError('File exceeds the 32 MiB import limit.')
    lines = [
        (i, line.strip(' '))
        for i, line in enumerate(decode(source.content).splitlines(), 1)
        if line.strip() and (not line.lstrip().startswith('#'))
    ]
    if not lines:
        raise NotHysteresis('No data found. Expected time, electric field and polarization columns.')
    first = lines[0][1]
    comma_decimal = getattr(source.config, 'decimal', '.') == ','
    delimiters = ('\t', ';') if comma_decimal else ('\t', ';', ',')
    delimiter = next((d for d in delimiters if d in first), None)

    def split(line):
        return (
            [x.strip() for x in next(csv.reader([line], delimiter=delimiter))]
            if delimiter
            else re.split(r'\s+', line)
        )

    parsed = [(number, split(line)) for number, line in lines]
    count = len(parsed[0][1])
    if count < 3:
        raise ValueError(f'At least three columns are required; found {count}.')

    def numeric(value):
        try:
            to_float(value, comma_decimal)
            return True
        except ValueError:
            return False

    has_header = all(not numeric(value) for value in parsed[0][1])
    labels = tuple(parsed[0][1]) if has_header else tuple(f'Column {i + 1}' for i in range(count))
    if has_header:
        parsed = parsed[1:]
    for number, cells in parsed:
        if len(cells) != count:
            raise ValueError(f'Line {number}: expected {count} columns; found {len(cells)}.')
    return ColumnLayout(labels, parsed, has_header)


def read_source(source: Source):
    """Read canonical columns or an explicit, persisted user selection."""
    if len(source.content) > MAX_FILE:
        raise ValueError('File exceeds the 32 MiB import limit.')
    source.config.validate()
    markers = parse_markers(source.content)
    layout = inspect_columns(source)
    mapping = source.config.column_mapping
    if mapping is None:
        if layout.count > 3:
            raise ColumnSelectionRequired(layout)
        mapping = {'time': 0, 'field': 1, 'polarization': 2}
    if max(mapping.values()) >= layout.count:
        raise ValueError(
            f"The selected columns are outside this file's {layout.count} columns. Choose the columns again."
        )
    indices = [mapping[key] for key in ('time', 'field', 'polarization')]
    comma_decimal = source.config.decimal == ','
    rows = []
    for number, cells in layout.rows:
        try:
            row = [to_float(cells[index], comma_decimal) for index in indices]
        except ValueError:
            hint = (
                ' This file seems to use a decimal comma: choose "Decimal comma" in Import settings.'
                if not comma_decimal
                and any(re.fullmatch(r'[-+]?\d+,\d+(?:[eE][-+]?\d+)?', cells[i]) for i in indices)
                else ''
            )
            raise ValueError(
                f'Line {number}: the selected data columns must be numeric '
                f'(decimal {"comma" if comma_decimal else "point"}).{hint}'
            ) from None
        if not np.isfinite(row).all():
            raise ValueError(f'Line {number}: missing or nonfinite values are not allowed.')
        rows.append(row)
    out = pd.DataFrame(rows, columns=['t', 'field', 'p'])
    if len(out) < 80:
        raise ValueError('At least 80 finite data points are required.')
    if not np.all(np.diff(out.t) > 0):
        raise ValueError('Time must be strictly increasing; rows have not been reordered.')

    def quantity(key, factors=None):
        item = markers.get(key)
        if not item:
            return None
        if factors is None:
            return item['value']
        unit = item['unit'] or next(iter(factors))
        if unit not in factors:
            raise ValueError(f'Unsupported unit for {key}: {unit}.')
        return item['value'] * factors[unit]

    freq = quantity('frequency', {'Hz': 1.0, 'kHz': 1000.0, 'MHz': 1000000.0})
    if freq is not None and freq <= 0:
        raise ValueError('The frequency marker must be positive.')
    cycles = quantity('cycle')
    if cycles is not None and (
        cycles < 0 or cycles != int(cycles) or markers['cycle']['unit'] not in ('', 'cycle', 'cycles')
    ):
        raise ValueError('The cycle marker must be a nonnegative integer; use no unit or cycle/cycles.')
    metadata = dict(
        sample_header=Path(source.origin.replace('::', '/').replace(chr(92), '/')).parent.name or 'Sample',
        measure_type='periodic',
        nominal_V=quantity('voltage'),
        f_header_Hz=freq,
        d_header_nm=None,
        area_header_mm2=None,
        cref_header_nF=None,
        cycle_count=cycles,
        metadata_original=markers,
        markers=markers,
        source_format='mapped_columns_si'
        if layout.count > 3 or source.config.column_mapping
        else 'three_column_si',
        f_nome_Hz=None,
        V_nome=None,
        column_mapping={key: layout.labels[index] for key, index in zip(('t', 'field', 'p'), indices)},
        column_indices=dict(mapping),
    )
    return (metadata, out)


def input_modes(config, meta, raw):
    return ('coluna_E', 'coluna_P')


def source_cycle_count(source):
    item = parse_markers(source.content).get('cycle')
    return item['value'] if item else None


def discover(paths, config=None):
    sources, notes = ([], [])
    config = config or ImportConfig()
    for value in paths:
        p = Path(value)
        if p.is_dir():
            files = sorted((x for x in p.rglob('*') if x.is_file() and x.suffix.lower() in EXTENSIONS))
        elif p.suffix.lower() == '.zip':
            total = 0
            with zipfile.ZipFile(p) as z:
                for info in z.infolist():
                    if info.is_dir() or Path(info.filename).suffix.lower() not in EXTENSIONS:
                        continue
                    total += info.file_size
                    if info.file_size > MAX_FILE or total > MAX_PROJECT:
                        raise ValueError('ZIP exceeds the import size limits.')
                    sources.append(
                        Source(
                            Path(info.filename).name,
                            str(p.resolve()) + '::' + info.filename,
                            z.read(info),
                            copy.deepcopy(config),
                        )
                    )
            continue
        elif p.is_file() and p.suffix.lower() in EXTENSIONS:
            files = [p]
        else:
            notes.append(f'Ignored: {p.name}. Extract RAR files before importing the folder.')
            continue
        for f in files:
            if f.stat().st_size > MAX_FILE:
                notes.append(f'Skipped oversized file: {f}')
                continue
            sources.append(Source(f.name, str(f.resolve()), f.read_bytes(), copy.deepcopy(config)))
    unique = {}
    for source in sources:
        unique.setdefault(source.uid, source)
    return (list(unique.values()), notes)


def save_project(project, filename, ui_state=None):
    filename = Path(filename)
    manifest = {
        'format': 'HistereseLab',
        'format_version': 1,
        'software_version': __version__,
        'settings': asdict(project.settings),
        'sources': [],
        'ui_state': ui_state or {},
    }
    temp = filename.with_name(filename.name + '.tmp')
    try:
        with zipfile.ZipFile(temp, 'w', compression=zipfile.ZIP_DEFLATED) as z:
            for s in project.sources:
                member = f'raw/{s.uid}.dat'
                z.writestr(member, s.content)
                manifest['sources'].append(
                    {
                        'uid': s.uid,
                        'name': s.name,
                        'origin': s.origin,
                        'member': member,
                        'sha256': s.sha256,
                        'config': asdict(s.config),
                    }
                )
            z.writestr(
                'project.json',
                json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False),
            )
        temp.replace(filename)
    finally:
        if temp.exists():
            temp.unlink()


def load_project(filename):
    with zipfile.ZipFile(filename) as z:
        if sum((i.file_size for i in z.infolist())) > MAX_PROJECT:
            raise ValueError('Project exceeds 1 GiB uncompressed.')
        manifest = json.loads(z.read('project.json'))
        if manifest.get('format') != 'HistereseLab' or manifest.get('format_version') != 1:
            raise ValueError('Unsupported project format.')
        settings = Settings(
            **{k: v for k, v in manifest.get('settings', {}).items() if k in Settings.__dataclass_fields__}
        )
        settings.validate()
        project = Project(settings=settings)
        for m in manifest['sources']:
            info = z.getinfo(m['member'])
            if info.file_size > MAX_FILE:
                raise ValueError('Oversized project record.')
            config = ImportConfig(
                **{k: v for k, v in m.get('config', {}).items() if k in ImportConfig.__dataclass_fields__}
            )
            source = Source(m['name'], m['origin'], z.read(info), config, m['uid'])
            source.config.validate()
            if source.sha256 != m['sha256']:
                raise ValueError('SHA256 verification failed for ' + source.name)
            project.sources.append(source)
    if manifest.get('software_version') != __version__:
        project.import_notes.append('Project created with another version; signals will be reprocessed.')
    return (project, manifest.get('ui_state', {}))
