"""Publication figures: an isolated copy of the artists, physical units and styles.

Never recomputes an analysis nor modifies the artists of the fitting window.
PNG/TIFF honor the pixel count; PDF/SVG keep physical dimensions.
"""

from __future__ import annotations
import copy, io, math, warnings
from pathlib import Path
import numpy as np
from matplotlib import rc_context, colormaps
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.colors import to_hex, is_color_like
from matplotlib.collections import PathCollection, QuadMesh
from matplotlib.container import ErrorbarContainer, BarContainer
from matplotlib.markers import MarkerStyle
from matplotlib.ticker import AutoMinorLocator, NullLocator
from .formatting import compact_frequency_text

FONT_LABELS = {
    'title': 'Panel title',
    'xlabel': 'X-axis label',
    'ylabel': 'Y-axis label',
    'xticks': 'X tick labels',
    'yticks': 'Y tick labels',
    'legend': 'Legend',
    'legend_title': 'Legend title',
    'annotation': 'Annotations',
    'panel': 'Panel label',
    'suptitle': 'Figure title',
}
PALETTES = {
    'Okabe–Ito': [
        '#0072B2',
        '#D55E00',
        '#009E73',
        '#CC79A7',
        '#E69F00',
        '#56B4E9',
        '#000000',
        '#F0E442',
    ],
    'High contrast': ['#17658A', '#CC6E2E', '#668538', '#9B507E', '#4D78B7', '#B94D55'],
    'Black and gray': ['#111111', '#555555', '#888888', '#BBBBBB'],
}
FORMATS = {'PNG': '.png', 'TIFF': '.tiff', 'PDF': '.pdf', 'SVG': '.svg'}


def default_settings():
    return dict(
        width_cm=8.6,
        height_cm=8.6,
        dpi=600,
        format='PNG',
        font_family='DejaVu Sans',
        fonts=dict(
            title=11.0,
            xlabel=10.0,
            ylabel=10.0,
            xticks=9.0,
            yticks=9.0,
            legend=8.0,
            legend_title=8.0,
            annotation=8.0,
            panel=10.0,
            suptitle=12.0,
        ),
        line_width=1.2,
        marker_size=4.0,
        marker_edge_width=0.7,
        error_width=0.8,
        spine_width=0.8,
        tick_width=0.8,
        tick_length=3.5,
        text_color='#111111',
        background='#FFFFFF',
        grid=False,
        minor_ticks=True,
        ticks_inside=True,
        top_right_ticks=True,
        transparent=False,
        show_titles=False,
        show_regions=False,
        show_guides=False,
        show_annotations=True,
        legend=True,
        legend_frame=False,
        legend_columns=1,
        legend_location='outside right',
        square_axes=False,
        auto_margins=True,
        left_mm=12.0,
        right_mm=3.0,
        bottom_mm=10.0,
        top_mm=4.0,
        file_stem='',
        axes={},
        series={},
        annotations={},
        suptitle='',
    )


def merged_settings(saved=None):
    cfg = default_settings()
    for key, value in (saved or {}).items():
        if key not in cfg:
            continue
        if isinstance(cfg[key], dict):
            cfg[key].update(copy.deepcopy(value or {}))
        else:
            cfg[key] = copy.deepcopy(value)
    return cfg


def _color(value, fallback='#111111'):
    try:
        a = np.asarray(value)
        if a.ndim > 1:
            value = a[0]
        return to_hex(value, keep_alpha=False)
    except (ValueError, TypeError, IndexError):
        return fallback


def _marker(path):
    for name in ('o', 's', '^', 'v', 'D', '+', 'x', '*', '.', 'd', '>', '<'):
        marker = MarkerStyle(name)
        p = marker.get_path().transformed(marker.get_transform())
        if p.vertices.shape == path.vertices.shape and np.allclose(p.vertices, path.vertices):
            return name
    return 'o'


def series_artists(figure):
    """Agrupa barras de erro e barras verticais, evitando editar filhos duas vezes."""
    result = []
    counts = {}
    for ai, ax in enumerate(figure.axes):
        owned = set()
        entries = []
        for container in ax.containers:
            if isinstance(container, ErrorbarContainer):
                kind = 'error'
            elif isinstance(container, BarContainer):
                kind = 'bar'
            else:
                continue
            owned.update((id(a) for a in container.get_children()))
            entries.append((kind, container))
        entries += [
            ('line' if a.get_transform() == ax.transData else 'guide', a)
            for a in ax.lines
            if id(a) not in owned
        ]
        entries += [
            (
                'scatter'
                if isinstance(a, PathCollection)
                else 'map'
                if isinstance(a, QuadMesh)
                else 'segments',
                a,
            )
            for a in ax.collections
            if id(a) not in owned
        ]
        entries += [('map', a) for a in ax.images]
        entries += [('region', a) for a in ax.patches if id(a) not in owned]
        for kind, artist in entries:
            label = artist.get_label() or ''
            identity = getattr(artist, 'get_gid', lambda: None)() or label
            base = f'{ai}:{kind}:{identity}'
            number = counts.get(base, 0)
            counts[base] = number + 1
            key = f'{base}:{number}'
            children = artist.get_children() if kind in ('error', 'bar') else [artist]
            sample = children[0] if children else artist
            if kind == 'error':
                sample = artist.lines[0] or (artist.lines[2][0] if artist.lines[2] else artist)
            color = _color(
                getattr(
                    sample,
                    'get_color',
                    getattr(sample, 'get_facecolor', lambda: '#17658A'),
                )()
            )
            marker = getattr(sample, 'get_marker', lambda: 'None')()
            if kind == 'scatter' and artist.get_paths():
                marker = _marker(artist.get_paths()[0])
            name = (
                compact_frequency_text(label)
                if label and (not label.startswith('_'))
                else {
                    'error': 'Error bars',
                    'bar': 'Barras',
                    'scatter': 'Samples',
                    'guide': 'Reference line',
                    'region': 'Highlighted region',
                    'map': 'Colormap',
                }.get(kind, 'Curve')
                + f' {len(result) + 1}'
            )
            alpha = getattr(sample, 'get_alpha', lambda: None)()
            cfg = dict(
                name=name,
                visible=any((getattr(a, 'get_visible', lambda: True)() for a in children)),
                legend=bool(label and (not label.startswith('_'))),
                color=color,
                linestyle=getattr(sample, 'get_linestyle', lambda: '-')()
                if kind in ('line', 'guide')
                else '-',
                marker=str(marker),
                facecolor=_color(getattr(sample, 'get_markerfacecolor', lambda: color)(), color),
                edgecolor=_color(getattr(sample, 'get_markeredgecolor', lambda: color)(), color),
                linewidth=1.2,
                markersize=4.0,
                edgewidth=0.7,
                errorwidth=0.8,
                alpha=1.0 if alpha is None else float(alpha),
                every=int(artist.get_markevery())
                if kind in ('line', 'guide') and isinstance(artist.get_markevery(), (int, np.integer))
                else 1,
                custom_style=False,
                cmap=getattr(getattr(artist, 'cmap', None), 'name', 'viridis'),
                preserve_colors=kind == 'scatter'
                and (len(artist.get_facecolors()) > 1 or artist.get_array() is not None),
            )
            if kind == 'scatter':
                cfg['facecolor'] = _color(artist.get_facecolors(), color)
                cfg['edgecolor'] = _color(artist.get_edgecolors(), color)
            result.append(dict(key=key, axis=ai, kind=kind, artist=artist, defaults=cfg))
    return result


def annotation_artists(figure):
    return [
        (f'{i}:{j}:{text.get_text()}', i, text)
        for i, ax in enumerate(figure.axes)
        for j, text in enumerate(ax.texts)
    ]


def populate_settings(figure, saved=None):
    cfg = merged_settings(saved)
    for i, ax in enumerate(figure.axes):
        key = str(i)
        previous = cfg['axes'].get(key, {})
        defaults = dict(
            title=compact_frequency_text(
                ax.get_title() or ax.get_title(loc='left') or ax.get_title(loc='right')
            ),
            xlabel=compact_frequency_text(ax.get_xlabel()),
            ylabel=compact_frequency_text(ax.get_ylabel()),
            xlim=list(map(float, ax.get_xlim())),
            ylim=list(map(float, ax.get_ylim())),
            xscale=ax.get_xscale(),
            yscale=ax.get_yscale(),
            auto_x=False,
            auto_y=False,
            xcolor='#111111',
            ycolor='#111111',
            title_color='#111111',
            custom_fonts=False,
            fonts=copy.deepcopy(cfg['fonts']),
            panel='',
            panel_x=0.03,
            panel_y=0.96,
            legend_title=ax.get_legend().get_title().get_text() if ax.get_legend() is not None else '',
            legend_visible=True,
            custom_legend=False,
            legend_location=cfg['legend_location'],
            legend_columns=cfg['legend_columns'],
        )
        keep_limits = previous.get('manual_limits', False)
        defaults.update(copy.deepcopy(previous))
        if not keep_limits:
            defaults.update(
                xlim=list(map(float, ax.get_xlim())),
                ylim=list(map(float, ax.get_ylim())),
            )
        defaults['fonts'] = {**cfg['fonts'], **defaults['fonts']}
        cfg['axes'][key] = defaults
    if 'suptitle' not in (saved or {}) and figure._suptitle is not None:
        cfg['suptitle'] = figure._suptitle.get_text()
    for entry in series_artists(figure):
        cfg['series'][entry['key']] = {
            **entry['defaults'],
            **cfg['series'].get(entry['key'], {}),
        }
    for key, ai, text in annotation_artists(figure):
        cfg['annotations'][key] = {
            **dict(
                text=compact_frequency_text(text.get_text()),
                visible=text.get_visible(),
                custom_font=False,
                size=cfg['fonts']['annotation'],
                color=cfg['text_color'],
            ),
            **cfg['annotations'].get(key, {}),
        }
    return cfg


def validate_settings(cfg, format=None):
    for key in ('width_cm', 'height_cm'):
        if not math.isfinite(float(cfg[key])) or not 0.5 <= float(cfg[key]) <= 60:
            raise ValueError('Width and height must be between 0.5 and 60 cm.')
    if not 72 <= int(cfg['dpi']) <= 2400:
        raise ValueError('Resolution must be between 72 and 2400 DPI.')
    pixels = tuple((round(float(cfg[k]) / 2.54 * int(cfg['dpi'])) for k in ('width_cm', 'height_cm')))
    if (format or cfg['format']) in ('PNG', 'TIFF') and pixels[0] * pixels[1] > 80000000:
        raise ValueError('Image exceeds 80 million pixels. Reduce its dimensions or DPI.')
    for size in cfg['fonts'].values():
        if not math.isfinite(float(size)) or not 1 <= float(size) <= 100:
            raise ValueError('Font sizes must be between 1 and 100 pt.')
    for key in (
        'line_width',
        'marker_size',
        'marker_edge_width',
        'error_width',
        'spine_width',
        'tick_width',
        'tick_length',
    ):
        if not math.isfinite(float(cfg[key])) or not 0 <= float(cfg[key]) <= 100:
            raise ValueError('Line widths and marker sizes must be between zero and 100 pt.')
    for key in ('text_color', 'background'):
        if not is_color_like(cfg[key]):
            raise ValueError(f'Invalid color: {cfg[key]}')
    if cfg['format'] not in FORMATS:
        raise ValueError('Choose PNG, TIFF, PDF or SVG.')
    if not cfg['auto_margins']:
        if (
            cfg['left_mm'] + cfg['right_mm'] >= cfg['width_cm'] * 10
            or cfg['bottom_mm'] + cfg['top_mm'] >= cfg['height_cm'] * 10
        ):
            raise ValueError('Margins must leave a positive plotting area.')
    for axis in cfg['axes'].values():
        for letter in ('x', 'y'):
            limits = np.asarray(axis[letter + 'lim'], dtype=float)
            if len(limits) != 2 or not np.isfinite(limits).all() or limits[0] == limits[1]:
                raise ValueError('Axis limits must be finite and distinct.')
            if axis[letter + 'scale'] == 'log' and np.any(limits <= 0):
                raise ValueError('Logarithmic axes require positive limits.')
    return pixels


def _style_series(entry, style, cfg):
    a = entry['artist']
    kind = entry['kind']
    visible = style['visible']
    if kind == 'guide' and (not style.get('override_visibility')):
        visible &= cfg['show_guides']
    if kind == 'region' and (not style.get('override_visibility')):
        visible &= cfg['show_regions']
    label = style['name'] if style['legend'] and visible else '_nolegend_'
    a.set_label(label)
    width = style['linewidth'] if style['custom_style'] else cfg['line_width']
    size = style['markersize'] if style['custom_style'] else cfg['marker_size']
    edge = style['edgewidth'] if style['custom_style'] else cfg['marker_edge_width']
    error = style['errorwidth'] if style['custom_style'] else cfg['error_width']
    children = a.get_children() if kind in ('error', 'bar') else [a]
    for child in children:
        child.set_visible(visible)
        child.set_alpha(style['alpha'])
    if kind in ('line', 'guide'):
        a.set_color(style['color'])
        a.set_linewidth(width)
        a.set_linestyle(style['linestyle'])
        a.set_marker(style['marker'])
        a.set_markersize(size)
        a.set_markeredgewidth(edge)
        a.set_markerfacecolor(style['facecolor'])
        a.set_markeredgecolor(style['edgecolor'])
        a.set_markevery(max(1, int(style['every'])))
    elif kind == 'scatter':
        marker = MarkerStyle(style['marker'] if style['marker'] not in ('None', 'none', '') else 'o')
        a.set_paths([marker.get_path().transformed(marker.get_transform())])
        a.set_sizes([size**2])
        a.set_linewidths([edge])
        step = max(1, int(style['every']))
        if step > 1:
            a.set_offsets(a.get_offsets()[::step])
            if a.get_array() is not None:
                a.set_array(a.get_array()[::step])
            for getter, setter in (
                (a.get_facecolors, a.set_facecolors),
                (a.get_edgecolors, a.set_edgecolors),
            ):
                colors = getter()
                if len(colors) > 1:
                    setter(colors[::step])
        if style.get('preserve_colors') and (not style.get('override_colors')):
            a.set_cmap(style['cmap'])
        else:
            a.set_array(None)
            a.set_facecolors(style['facecolor'])
            a.set_edgecolors(style['edgecolor'])
    elif kind in ('bar', 'region'):
        for child in children:
            child.set_facecolor(style['color'])
            child.set_edgecolor(style['edgecolor'])
            child.set_linewidth(edge)
    elif kind == 'error':
        data, caps, collections = a.lines
        if data is not None:
            data.set_color(style['color'])
            data.set_linewidth(width)
            data.set_markersize(size)
        for cap in caps:
            cap.set_color(style['color'])
            cap.set_markeredgewidth(error)
            cap.set_markersize(size * 1.5)
        for collection in collections:
            collection.set_color(style['color'])
            collection.set_linewidth(error)
    elif kind == 'segments':
        a.set_color(style['color'])
        a.set_linewidth(error)
    elif kind == 'map':
        if style['cmap'] not in colormaps:
            raise ValueError('Unknown colormap.')
        a.set_cmap(style['cmap'])


def build_figure(source, saved=None, dpi=None, raster=False):
    cfg = populate_settings(source, saved)
    pixels = validate_settings(cfg)
    fig = copy.deepcopy(source)
    FigureCanvasAgg(fig)
    resolution = int(dpi or cfg['dpi'])
    inches = np.array([cfg['width_cm'], cfg['height_cm']], float) / 2.54
    if raster and dpi is None:
        inches = np.nextafter(np.array(pixels, float) / resolution, np.inf)
    fig.set_dpi(resolution)
    fig.set_size_inches(*inches, forward=False)
    fig.set_facecolor(cfg['background'])
    if cfg['auto_margins']:
        fig.set_layout_engine('constrained', w_pad=0.045, h_pad=0.045, wspace=0.04, hspace=0.04)
    else:
        fig.set_layout_engine(None)
        w, h = (cfg['width_cm'] * 10, cfg['height_cm'] * 10)
        fig.subplots_adjust(
            left=cfg['left_mm'] / w,
            right=1 - cfg['right_mm'] / w,
            bottom=cfg['bottom_mm'] / h,
            top=1 - cfg['top_mm'] / h,
        )
    for legend in list(fig.legends):
        legend.remove()
    for entry in series_artists(fig):
        _style_series(entry, cfg['series'][entry['key']], cfg)
    for key, ai, text in annotation_artists(fig):
        s = cfg['annotations'][key]
        text.set_text(s['text'])
        text.set_visible(s['visible'] and cfg['show_annotations'])
        text.set_fontfamily(cfg['font_family'])
        text.set_fontsize(s['size'] if s['custom_font'] else cfg['fonts']['annotation'])
        text.set_color(s['color'])
    for ai, ax in enumerate(fig.axes):
        a = cfg['axes'][str(ai)]
        fonts = a['fonts'] if a['custom_fonts'] else cfg['fonts']
        ax.set_facecolor(cfg['background'])
        ax.set_box_aspect(1 if cfg['square_axes'] else None)
        ax.set_xlabel(
            a['xlabel'],
            fontsize=fonts['xlabel'],
            fontfamily=cfg['font_family'],
            color=a['xcolor'],
            fontweight='normal',
        )
        ax.set_ylabel(
            a['ylabel'],
            fontsize=fonts['ylabel'],
            fontfamily=cfg['font_family'],
            color=a['ycolor'],
            fontweight='normal',
        )
        for location in ('left', 'right', 'center'):
            ax.set_title('', loc=location)
        ax.set_title(
            a['title'] if cfg['show_titles'] else '',
            fontsize=fonts['title'],
            fontfamily=cfg['font_family'],
            color=a['title_color'],
            fontweight='normal',
        )
        for letter in ('x', 'y'):
            target = getattr(ax, letter + 'axis')
            if getattr(ax, 'get_' + letter + 'scale')() != a[letter + 'scale']:
                getattr(ax, 'set_' + letter + 'scale')(a[letter + 'scale'])
            if a['auto_' + letter]:
                ax.autoscale(enable=True, axis=letter)
            else:
                getattr(ax, 'set_' + letter + 'lim')(a[letter + 'lim'])
            ax.tick_params(
                axis=letter,
                which='both',
                labelsize=fonts[letter + 'ticks'],
                colors=a[letter + 'color'],
                direction='in' if cfg['ticks_inside'] else 'out',
                width=cfg['tick_width'],
                length=cfg['tick_length'],
            )
            if cfg['minor_ticks'] and a[letter + 'scale'] == 'linear':
                target.set_minor_locator(AutoMinorLocator())
            elif not cfg['minor_ticks']:
                target.set_minor_locator(NullLocator())
            ax.tick_params(axis=letter, which='minor', length=cfg['tick_length'] * 0.6)
            target.get_offset_text().set_fontsize(fonts[letter + 'ticks'])
            target.get_offset_text().set_fontfamily(cfg['font_family'])
            for label in target.get_ticklabels(which='both'):
                label.set_fontfamily(cfg['font_family'])
        ax.tick_params(top=cfg['top_right_ticks'], right=cfg['top_right_ticks'])
        for side, spine in ax.spines.items():
            spine.set_visible(True)
            spine.set_linewidth(cfg['spine_width'])
            spine.set_color(a['xcolor'] if side in ('top', 'bottom') else a['ycolor'])
        if not ax.xaxis.get_visible():
            for side in ('top', 'bottom'):
                ax.spines[side].set_visible(False)
        if ax.yaxis.get_label_position() == 'right' and 'left' in ax.spines:
            ax.spines['left'].set_visible(False)
        ax.grid(False, which='both')
        if cfg['grid']:
            ax.grid(True, which='major', linewidth=0.4, alpha=0.25, color=cfg['text_color'])
        legend = ax.get_legend()
        if legend is not None:
            legend.remove()
        handles, labels = ax.get_legend_handles_labels()
        if cfg['legend'] and a['legend_visible'] and handles:
            args = dict(
                loc=a['legend_location'] if a['custom_legend'] else cfg['legend_location'],
                fontsize=fonts['legend'],
                frameon=cfg['legend_frame'],
                ncols=int(a['legend_columns'] if a['custom_legend'] else cfg['legend_columns']),
                title=a['legend_title'],
                prop={'family': cfg['font_family'], 'size': fonts['legend']},
                title_fontproperties={
                    'family': cfg['font_family'],
                    'size': fonts['legend_title'],
                },
            )
            if args['loc'] == 'outside right':
                args.update(loc='center left', bbox_to_anchor=(1.02, 0.5))
            legend = ax.legend(handles, labels, **args)
            for text in legend.get_texts():
                text.set_color(cfg['text_color'])
            legend.get_title().set_color(cfg['text_color'])
        if a['panel']:
            ax.text(
                a['panel_x'],
                a['panel_y'],
                a['panel'],
                transform=ax.transAxes,
                va='top',
                fontfamily=cfg['font_family'],
                fontsize=fonts['panel'],
                fontweight='bold',
                color=cfg['text_color'],
            )
    for ai, ax in enumerate(fig.axes):
        a = cfg['axes'][str(ai)]
        if a.get('manual_limits'):
            for letter in ('x', 'y'):
                if a['auto_' + letter]:
                    ax.autoscale(enable=True, axis=letter)
                else:
                    getattr(ax, 'set_' + letter + 'lim')(a[letter + 'lim'])
    if fig._suptitle is not None:
        fig._suptitle.set_text(cfg['suptitle'] if cfg['show_titles'] else '')
        fig._suptitle.set_fontsize(cfg['fonts']['suptitle'])
        fig._suptitle.set_fontfamily(cfg['font_family'])
    elif cfg['show_titles'] and cfg['suptitle']:
        fig.suptitle(
            cfg['suptitle'],
            fontsize=cfg['fonts']['suptitle'],
            fontfamily=cfg['font_family'],
        )
    return (fig, cfg)


def check_layout(figure):
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter('always', UserWarning)
        figure.canvas.draw()
    if any(('constrained_layout not applied' in str(w.message) for w in caught)):
        raise ValueError(
            'Fonts or legend do not fit. Enlarge the figure, reduce font sizes or adjust margins.'
        )
    renderer = figure.canvas.get_renderer()
    bounds = figure.bbox
    for ax in figure.axes:
        box = ax.get_tightbbox(renderer)
        if box is not None and (
            box.x0 < bounds.x0 - 2
            or box.y0 < bounds.y0 - 2
            or box.x1 > bounds.x1 + 2
            or (box.y1 > bounds.y1 + 2)
        ):
            raise ValueError(
                'Some text falls outside the figure. Adjust dimensions, fonts, legend or margins before exporting.'
            )


def preview_png(source, cfg, max_width=950, max_height=800):
    resolution = min(
        130.0,
        max_width / (cfg['width_cm'] / 2.54),
        max_height / (cfg['height_cm'] / 2.54),
    )
    figure, _ = build_figure(source, cfg, dpi=max(20, int(resolution)))
    check_layout(figure)
    buffer = io.BytesIO()
    figure.canvas.print_png(buffer)
    return buffer.getvalue()


def save_figure(source, path, cfg=None):
    path = Path(path)
    extension = path.suffix.lower()
    formats = {
        '.png': 'PNG',
        '.tif': 'TIFF',
        '.tiff': 'TIFF',
        '.pdf': 'PDF',
        '.svg': 'SVG',
    }
    if extension not in formats:
        raise ValueError('Choose PNG, TIFF, PDF or SVG.')
    settings = merged_settings(cfg)
    settings['format'] = formats[extension]
    raster = extension in ('.png', '.tif', '.tiff')
    figure, settings = build_figure(
        source,
        settings,
        dpi=None if raster else min(120, settings['dpi']),
        raster=raster,
    )
    check_layout(figure)
    extra = {'pil_kwargs': {'compression': 'tiff_lzw'}} if formats[extension] == 'TIFF' else {}
    with rc_context(
        {
            'savefig.bbox': None,
            'pdf.fonttype': 42,
            'ps.fonttype': 42,
            'svg.fonttype': 'none',
        }
    ):
        figure.savefig(
            path,
            dpi=settings['dpi'],
            bbox_inches=None,
            facecolor=settings['background'],
            transparent=settings['transparent'],
            **extra,
        )
    return path
