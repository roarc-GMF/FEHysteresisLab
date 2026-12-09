"""Reproducible SYNTHETIC examples, generated in memory, without auxiliary files.

Control 1: 500 pF capacitor in parallel with a 1 µS conductance.
Control 2: same background plus a tanh polarization branch of amplitude 5 µC/cm².
These are not measurements of any sample nor experimental results.
"""

from io import StringIO
import numpy as np
from scipy.integrate import cumulative_trapezoid
from .models import Source, Project, ImportConfig


def demo_project():
    sources = []
    area = 4e-08
    thickness = 1e-07
    for switching in [False, True]:
        label = 'Synthetic_switching' if switching else 'Synthetic_RC_linear'
        for freq in [100.0, 1000.0, 5000.0]:
            for vp in [5.0, 7.0, 10.0, 15.0]:
                t = np.linspace(0, 3.2 / freq, 6401)
                v = vp * 2 / np.pi * np.arcsin(np.sin(2 * np.pi * freq * t))
                e = v / thickness / 100000.0
                q = 5e-10 * v + 1e-06 * cumulative_trapezoid(v, t, initial=0)
                if switching:
                    direction = np.sign(np.gradient(e, t))
                    polar = 5 * np.tanh((e - direction * 100) / 20)
                    q += polar * 0.01 * area
                q += 2 * 0.01 * area
                header = (
                    f'# frequency = {freq:g} Hz\n# voltage = {vp:g} V\n'
                    + 'time_s\telectric_field_V_per_m\tpolarization_C_per_m2\n'
                )
                buffer = StringIO()
                buffer.write(header)
                np.savetxt(
                    buffer,
                    np.column_stack([t, v / thickness, q / area]),
                    delimiter='\t',
                    fmt='%.12e',
                )
                name = f'{label}_{2 * vp:g}V_{freq:g}Hz.dat'
                sources.append(
                    Source(
                        name,
                        f'synthetic_demo/{label}/{name}',
                        buffer.getvalue().encode('utf-8'),
                        ImportConfig(thickness_nm=100.0, area_mm2=0.04),
                    )
                )
    return Project(
        sources=sources,
        import_notes=['SYNTHETIC demonstration. These are not experimental measurements.'],
    )


def peak_demo_project(background_model='sinh'):
    """Demonstration with PV peaks and non-ohmic current; not user data."""
    from .peakfit import pseudo_voigt

    sources = []
    area = 4e-08
    thickness = 1e-07
    for frequency in (500.0, 1000.0, 5000.0):
        t = np.linspace(0, 3.2 / frequency, 9601)
        v = 10.0 * 2 / np.pi * np.arcsin(np.sin(2 * np.pi * frequency * t))
        e = v / thickness / 100000.0
        direction = np.sign(np.gradient(e, t))
        height = 65000.0 * frequency / 1000.0
        peak = np.where(
            direction >= 0,
            pseudo_voigt(e, height, 350.0, 180.0, 0.3),
            pseudo_voigt(e, -height, -350.0, 180.0, 0.3),
        )
        extra = 15000.0 * (e / 1000.0) ** 3 if background_model == 'cubic' else 750.0 * np.sinh(e / 250.0)
        noise = np.random.default_rng(220).normal(0, abs(height) * 0.008, len(t))
        q = 5e-10 * v + 1e-06 * cumulative_trapezoid(v, t, initial=0.0)
        q += cumulative_trapezoid(peak + extra + noise, t, initial=0.0) * 0.01 * area
        header = (
            f'# frequency = {frequency:g} Hz\n# voltage = 10 V\n'
            + 'time_s\telectric_field_V_per_m\tpolarization_C_per_m2\n'
        )
        buffer = StringIO()
        buffer.write(header)
        np.savetxt(
            buffer,
            np.column_stack([t, v / thickness, q / area]),
            delimiter='\t',
            fmt='%.12e',
        )
        name = f'Synthetic_PV_20V_{frequency:g}Hz.dat'
        sources.append(
            Source(
                name,
                f'peak_demo/Synthetic_PV/20V/{name}',
                buffer.getvalue().encode('utf-8'),
                ImportConfig(thickness_nm=100.0, area_mm2=0.04),
            )
        )
    return Project(
        sources=sources,
        import_notes=['SYNTHETIC demonstration. These are not experimental measurements.'],
    )


def background_demo_project():
    """Known case: C=500 pF, G=1 µS, cubic conduction and PV peaks."""
    return peak_demo_project('cubic')


def multi_demo_project():
    """Three controls: separated peaks, a shoulder and a single asymmetric peak."""
    from .multipeak import profile

    sources = []
    frequency = 1000.0
    area = 4e-08
    thickness = 1e-07
    for case in ('separated', 'shoulder', 'asymmetric'):
        t = np.linspace(0, 3.2 / frequency, 9601)
        v = 10.0 * 2 / np.pi * np.arcsin(np.sin(2 * np.pi * frequency * t))
        e = v / thickness / 100000.0
        direction = np.sign(np.gradient(e, t))

        def peaks(sign):
            if case == 'separated':
                return profile(e, sign * 65000, sign * 180, 170, 0.3) + profile(
                    e, sign * 40000, sign * 550, 150, 0.3
                )
            if case == 'shoulder':
                return profile(e, sign * 65000, sign * 180, 350, 0.3) + profile(
                    e, sign * 26000, sign * 410, 170, 0.3
                )
            return profile(
                e,
                sign * 65000,
                sign * 300,
                300,
                0.3,
                'split',
                2.0 if sign == 1 else 0.5,
            )

        current = np.where(direction >= 0, peaks(1), peaks(-1))
        current += np.random.default_rng(443).normal(0, 220, len(t))
        q = (
            5e-10 * v
            + 1e-06 * cumulative_trapezoid(v, t, initial=0.0)
            + cumulative_trapezoid(current, t, initial=0.0) * 0.01 * area
        )
        header = (
            f'# frequency = {frequency:g} Hz\n# voltage = 10 V\n'
            + 'time_s\telectric_field_V_per_m\tpolarization_C_per_m2\n'
        )
        buffer = StringIO()
        buffer.write(header)
        np.savetxt(
            buffer,
            np.column_stack([t, v / thickness, q / area]),
            delimiter='\t',
            fmt='%.12e',
        )
        name = f'Synthetic_{case}_1kHz.dat'
        sources.append(
            Source(
                name,
                f'multipeak_demo/{case}/{name}',
                buffer.getvalue().encode('utf-8'),
                ImportConfig(thickness_nm=100.0, area_mm2=0.04),
            )
        )
    return Project(
        sources=sources,
        import_notes=['SYNTHETIC demonstration. These are not experimental measurements.'],
    )
