"""Command-line and desktop entry point (`fehysteresislab` after `pip install .`, or `python run.py`)."""

import argparse
import os
import sys
from pathlib import Path


def prepare_qt():
    """Select PySide6 for Matplotlib and, on Windows, make the PySide6 DLLs findable."""
    from .qt_setup import prepare_qt as prepare

    prepare()


def build_parser():
    from . import APP_NAME, __version__

    parser = argparse.ArgumentParser(prog='fehysteresislab', description=f'{APP_NAME} — P–E and J–E analysis')
    parser.add_argument('--project', type=Path, help='open a portable .hlab project')
    parser.add_argument('--demo', action='store_true', help='open packaged synthetic examples')
    parser.add_argument(
        '--check',
        action='store_true',
        help='check dependencies, the RC reference and the example interface',
    )
    parser.add_argument('--smoke-test', action='store_true', help='render the interface and exit')
    parser.add_argument('--version', action='version', version=f'{APP_NAME} {__version__}')
    parser.add_argument('--batch', nargs='+', type=Path, help='analyze files, folders or ZIP archives')
    parser.add_argument('--output', type=Path, help='export time-domain TXT/PNG results')
    parser.add_argument('--no-png', action='store_true')
    parser.add_argument('--thickness', type=float, help='thickness override in nm')
    parser.add_argument('--area', type=float, help='area override in mm²')
    parser.add_argument('--time-scale', type=float, default=1.0, help='input time multiplier to seconds')
    parser.add_argument('--field-scale', type=float, default=1.0, help='input field multiplier to V/m')
    parser.add_argument(
        '--polarization-scale',
        type=float,
        default=1.0,
        help='input charge-density multiplier to C/m²',
    )
    parser.add_argument(
        '--columns',
        nargs=3,
        type=int,
        metavar=('TIME', 'FIELD', 'POLARIZATION'),
        help='1-based column numbers, e.g. --columns 1 4 5',
    )
    parser.add_argument(
        '--decimal-comma',
        action='store_true',
        help='numbers use a decimal comma (1,25)',
    )
    parser.add_argument(
        '--geometry-from-markers',
        action='store_true',
        help="use each file's 'area' and 'thickness' markers when present",
    )
    return parser


def run_batch(args, parser):
    from .io import discover
    from .models import ImportConfig, Project
    from .workflow import (
        analyze_review,
        default_review,
        export_results,
        load_session,
        read_signal,
    )

    if not args.output:
        parser.error('--batch requires --output')
    if args.project:
        project, reviews, selected = load_session(args.project)
    elif args.batch:
        if args.area is None or args.thickness is None:
            parser.error('--batch requires manual --area (mm²) and --thickness (nm)')
        mapping = (
            dict(zip(('time', 'field', 'polarization'), (v - 1 for v in args.columns)))
            if args.columns
            else None
        )
        config = ImportConfig(
            thickness_nm=args.thickness,
            area_mm2=args.area,
            time_gain=args.time_scale,
            voltage_gain=args.field_scale,
            charge_gain=args.polarization_scale,
            column_mapping=mapping,
            decimal=',' if args.decimal_comma else '.',
            geometry_from_markers=args.geometry_from_markers,
        )
        config.validate()
        sources, _ = discover(args.batch, config)
        project = Project(sources=sources)
        reviews = {}
        selected = set()
    else:
        parser.error('--output requires --project or --batch')
    results = []
    for s in project.sources:
        if selected and s.uid not in selected:
            continue
        signal = read_signal(s)
        review = reviews.get(s.uid) or default_review(signal)
        results.append(analyze_review(signal, review))
    export_results(
        results,
        args.output,
        [
            'raw',
            'curve',
            'parameters',
            'fits',
            'fit_points',
            'baselines',
            'baseline_points',
            'peaks',
            'rois',
        ],
        not args.no_png,
    )
    print(f'Exported {len(results)} records to {args.output}')
    return 0


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.check:
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from importlib.metadata import version

        for package in (
            'numpy',
            'pandas',
            'scipy',
            'matplotlib',
            'PySide6-Essentials',
            'shiboken6',
        ):
            print(f'{package}: {version(package)}', flush=True)
        if version('PySide6-Essentials') != version('shiboken6'):
            parser.exit(1, 'Qt and shiboken versions must match.\n')
    try:
        prepare_qt()
        if args.smoke_test or args.check:
            from PySide6.QtCore import QLocale
            from PySide6.QtWidgets import QApplication

            from .workflow_gui import WorkflowWindow

            QLocale.setDefault(QLocale('en_US'))
            app = QApplication.instance() or QApplication([])
            w = WorkflowWindow()
            w.open_shipped_examples('reference_cases')
            if not w.project.sources:
                parser.exit(1, 'Could not load the reference cases.\n')
            if args.check:
                from math import isclose

                from .workflow import analyze_review, read_signal

                rc = next(s for s in w.project.sources if s.name == 'RC_parallel_1Mohm_22pF_7kHz.dat')
                fit = analyze_review(read_signal(rc), w.reviews[rc.uid]).summary
                area, thickness = (
                    rc.config.area_mm2 * 1e-6,
                    rc.config.thickness_nm * 1e-9,
                )
                conductance = fit['sigma_conjunto_Sm'] * area / thickness
                if not (
                    isclose(conductance, 1e-6, rel_tol=0.001)
                    and isclose(fit['C_conjunto_pF'], 22, rel_tol=0.001)
                ):
                    parser.exit(1, 'RC reference check failed.\n')
                print('PASS: RC reference recovered 1 Mohm and 22 pF.')
            w.show()
            app.processEvents()
            w.pv_plot.canvas.draw()
            w.dirty = False
            w.close()
            print('PASS: English P–E/J–E interface rendered.')
            return 0
        if args.batch or args.output:
            return run_batch(args, parser)
        from PySide6.QtCore import QLocale

        QLocale.setDefault(QLocale('en_US'))
        from .workflow_gui import launch

        return launch(demo=args.demo, project_path=args.project)
    except ImportError as exc:
        from .qt_setup import dependency_error

        print(dependency_error(exc), file=sys.stderr)
        return 1


if __name__ == '__main__':
    os.environ.setdefault('QT_API', 'pyside6')
    raise SystemExit(main())
