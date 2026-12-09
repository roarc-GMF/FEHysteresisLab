"""Frequency notation for display only; data stay in Hz."""

import math, re
from matplotlib.ticker import FuncFormatter, LogFormatterSciNotation


def format_frequency(value, precision=4):
    value = float(value)
    if not math.isfinite(value):
        return '—'
    rounded = abs(float(f'{value:.{precision}g}'))
    scale, unit = next(
        (
            (scale, unit)
            for scale, unit in (
                (1000000000.0, 'GHz'),
                (1000000.0, 'MHz'),
                (1000.0, 'kHz'),
            )
            if rounded >= scale
        ),
        (1.0, 'Hz'),
    )
    return f'{value / scale:.{precision}g} {unit}'


_FREQUENCY = re.compile(
    '(?<![\\w.])([-+]?(?:\\d+(?:\\.\\d*)?|\\.\\d+)(?:[eE][-+]?\\d+)?)\\s*(GHz|MHz|kHz|Hz)\\b'
)


def compact_frequency_text(text):
    return _FREQUENCY.sub(
        lambda m: format_frequency(
            float(m[1]) * {'Hz': 1, 'kHz': 1000.0, 'MHz': 1000000.0, 'GHz': 1000000000.0}[m[2]]
        ),
        str(text),
    )


def frequency_tick(value, position=None):
    return format_frequency(value, 3)


class FrequencyLogFormatter(LogFormatterSciNotation):
    """Matplotlib's choice of which log ticks to label, written as 5 Hz, 20 Hz, 1 kHz."""

    def __call__(self, x, pos=None):
        return frequency_tick(x) if super().__call__(x, pos) else ''


def frequency_axis(ax, axis='x'):
    target = ax.xaxis if axis == 'x' else ax.yaxis
    if target.get_scale() == 'log':
        target.set_major_formatter(FrequencyLogFormatter(base=10))
        target.set_minor_formatter(FrequencyLogFormatter(base=10, labelOnlyBase=False))
    else:
        target.set_major_formatter(FuncFormatter(frequency_tick))
