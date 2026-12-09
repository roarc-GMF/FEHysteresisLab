from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any
import hashlib
import numpy as np
import pandas as pd


@dataclass
class ImportConfig:
    sample: str = ''
    thickness_nm: float | None = None
    area_mm2: float | None = None
    cref_nF: float | None = None
    voltage_mode: str = 'auto'
    polarization_source: str = 'auto'
    voltage_gain: float = 1.0
    charge_gain: float = 1.0
    time_gain: float = 1.0
    column_mapping: dict[str, int] | None = None
    decimal: str = '.'
    geometry_from_markers: bool = False

    def validate(self):
        if self.decimal not in ('.', ','):
            raise ValueError('The decimal separator must be a point or a comma.')
        if self.column_mapping is not None:
            mapping = self.column_mapping
            if not isinstance(mapping, dict) or set(mapping) != {
                'time',
                'field',
                'polarization',
            }:
                raise ValueError('Choose a column for time, electric field and polarization.')
            if any(type(v) is not int or v < 0 for v in mapping.values()):
                raise ValueError('Column indices must be nonnegative integers.')
            if len(set(mapping.values())) != 3:
                raise ValueError('Time, electric field and polarization must use three distinct columns.')
        for key in ('thickness_nm', 'area_mm2', 'cref_nF'):
            v = getattr(self, key)
            if v is not None and (not np.isfinite(v) or v <= 0):
                raise ValueError(f'{key}: enter a positive value.')
        for key in ('voltage_gain', 'charge_gain', 'time_gain'):
            if not np.isfinite(getattr(self, key)) or getattr(self, key) == 0:
                raise ValueError(f'{key}: scale factor must be finite and nonzero.')
        if self.time_gain <= 0:
            raise ValueError('The time scale factor must be positive.')
        if self.voltage_mode not in ('auto', 'CH1', 'CH1-CH2', 'coluna_E'):
            raise ValueError('Unknown voltage mode.')
        if self.polarization_source not in ('auto', 'CH2', 'coluna_P'):
            raise ValueError('Unknown polarization source.')


@dataclass
class Settings:
    phase_points: int = 1601
    discard_cycles: int = 1
    max_cycles: int = 0
    curve_window: int = 9
    derivative_window: int = 33
    sensitivity: bool = True
    centering: str = 'midrange'
    closure_limit: float = 0.03
    pr_variation_limit: float = 0.1
    pr_sensitivity_limit: float = 0.1
    phase_correction_deg: float = 0.0
    peak_noise: float = 7.0
    peak_prominence: float = 0.08

    def validate(self):
        if not 201 <= self.phase_points <= 20001 or self.phase_points % 2 != 1:
            raise ValueError('Resampling requires an odd number of points between 201 and 20001.')
        for k in ('curve_window', 'derivative_window'):
            n = getattr(self, k)
            if n < 5 or n % 2 == 0 or n >= self.phase_points // 4:
                raise ValueError(
                    f'{k}: use an odd window of at least 5 samples and less than one quarter of the cycle.'
                )
        if self.discard_cycles < 0 or self.max_cycles < 0:
            raise ValueError('Invalid cycle count.')
        if self.centering not in ('midrange', 'mean', 'none'):
            raise ValueError('Unknown centering method.')
        if not (
            0 <= self.closure_limit <= 1
            and 0 <= self.pr_variation_limit <= 10
            and (0 <= self.pr_sensitivity_limit <= 10)
        ):
            raise ValueError('Invalid screening limits.')
        if not 0 <= self.peak_prominence < 1 or self.peak_noise <= 0:
            raise ValueError('Invalid peak criteria.')


@dataclass
class Source:
    name: str
    origin: str
    content: bytes
    config: ImportConfig = field(default_factory=ImportConfig)
    uid: str = ''

    def __post_init__(self):
        if not self.uid:
            self.uid = hashlib.sha256(self.origin.encode('utf-8') + b'\x00' + self.content).hexdigest()[:20]

    @property
    def sha256(self):
        return hashlib.sha256(self.content).hexdigest()


@dataclass
class Record:
    source: Source
    metadata: dict[str, Any]
    raw: pd.DataFrame
    summary: dict[str, Any]
    cycles: pd.DataFrame
    curve: pd.DataFrame
    peaks: pd.DataFrame
    peak_trials: pd.DataFrame

    def mean_curve(self) -> pd.DataFrame:
        return self.curve.groupby('fase', as_index=False, sort=True).mean(numeric_only=True)


@dataclass
class Project:
    sources: list[Source] = field(default_factory=list)
    records: list[Record] = field(default_factory=list)
    errors: list[dict] = field(default_factory=list)
    settings: Settings = field(default_factory=Settings)
    fits: list[dict] = field(default_factory=list)
    fit_predictions: list[dict] = field(default_factory=list)
    comparisons: pd.DataFrame = field(default_factory=pd.DataFrame)
    rate_fits: pd.DataFrame = field(default_factory=pd.DataFrame)
    import_notes: list[str] = field(default_factory=list)

    def frame(self) -> pd.DataFrame:
        return pd.DataFrame([r.summary for r in self.records])

    def table(self, attr: str, ids: set[str] | None = None) -> pd.DataFrame:
        frames = [getattr(r, attr) for r in self.records if ids is None or r.source.uid in ids]
        return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()

    def by_id(self, uid):
        return next((r for r in self.records if r.source.uid == uid), None)

    def clear_derived(self):
        self.records.clear()
        self.errors.clear()
        self.fits.clear()
        self.fit_predictions.clear()
        self.comparisons = pd.DataFrame()
        self.rate_fits = pd.DataFrame()
