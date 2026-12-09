"""Display of results only, separate from the fitting controls."""

from __future__ import annotations
import numpy as np
from PySide6.QtWidgets import QComboBox, QCheckBox, QLabel, QPushButton, QHBoxLayout
from .physical import curve_data, current_scale
from .workflow import extract_loop
from .peakfit import configuration as peak_configuration


class ContributionsMixin:
    def build_contributions_tab(self):
        self.contributions_tab, layout = self.new_tab('Contributions')
        row = QHBoxLayout()
        layout.addLayout(row)
        row.addWidget(QLabel('Show'))
        self.contrib_family = QComboBox()
        self.contrib_family.addItem('Polarization and reconstruction', 'D')
        self.contrib_family.addItem('Current density J', 'J')
        self.contrib_family.addItem('Frequency-normalized current J/f', 'JF')
        self.contrib_family.setToolTip(
            'J/f divides each current contribution by the analyzed frequency in Hz. Polarization and fitted parameters are unchanged.'
        )
        self.contrib_family.addItem('Background and permittivity', 'F')
        row.addWidget(self.contrib_family)
        self.contrib_mode = QComboBox()
        row.addWidget(self.contrib_mode, 1)
        export = QPushButton('Edit / export figure…')
        export.clicked.connect(lambda: self.export_plot('contributions'))
        row.addWidget(export)
        self.pv_compare = QCheckBox('Overlay measured curve for reference')
        self.pv_compare.setChecked(True)
        layout.addWidget(self.pv_compare)
        self.contrib_status = QLabel()
        self.contrib_status.setWordWrap(True)
        layout.addWidget(self.contrib_status)
        from .workflow_gui import Plot

        self.contrib_plot = Plot(square=True)
        layout.addWidget(self.contrib_plot, 1)
        self.contrib_family.currentIndexChanged.connect(self.contribution_choices)
        self.contrib_mode.currentIndexChanged.connect(self.render_contributions)
        self.pv_compare.toggled.connect(self.render_contributions)
        self.contribution_choices()

    def contribution_choices(self, *_):
        choices = (
            [
                ('Measured, centered loop', 'PE'),
                ('Reintegrated residual', 'RESINT'),
                ('Centered integrated conduction', 'DCOND'),
                ('Centered integrated dielectric contribution', 'DDIEL'),
                ('Conduction-corrected D', 'NO_COND'),
                ('Peak-based reconstructed hysteresis', 'PVINT'),
                ('Reintegrated post-peak remainder', 'PVRESTINT'),
                ('Peaks and dielectric contribution', 'PVDIEL'),
                ('Centered integral of each branch component', 'MPD'),
            ]
            if self.contrib_family.currentData() == 'D'
            else [
                ('g(E): model and paired-branch estimate', 'GPAIRS'),
                ('Differential permittivity εᵣ(E)', 'EPS'),
            ]
            if self.contrib_family.currentData() == 'F'
            else [
                ('Measured current', 'JE'),
                ('Total fitted model + experiment', 'TOTAL'),
                ('Fitted background', 'BACKGROUND'),
                ('Conduction, dielectric response and offset', 'SEPARATION'),
                ('Residual current used for fitting', 'JRES'),
                ('Fitted pseudo-Voigt peaks', 'PVJ'),
                ('Individual components and sum', 'MPJ'),
                ('Remaining current after peak subtraction', 'PVREST'),
            ]
        )
        self.fill_choices(self.contrib_mode, choices, default=choices[0][1])
        self.render_contributions()

    def _contribution_series(self, result, kind):
        c = result.curve
        advanced = result.review.background_fit.get('mode', 'off') != 'off'
        source = peak_configuration(result.review)['source']
        x = c.E_kVcm.to_numpy()
        if kind in ('GPAIRS', 'EPS'):
            if result.summary.get('BG_status') != 'ok' or result.summary.get('BG_modo') != 'paired':
                raise ValueError(
                    'This diagnostic requires a fitted shared advanced background. Independent mode does not separate g(E) and ε.'
                )
            column = 'J_bg_g_uAcm2' if kind == 'GPAIRS' else 'epsilon_r_bg'
            model = c[c.ramo == 1].sort_values('E_kVcm')
            series = [(model.E_kVcm.to_numpy(), model[column].to_numpy(), 'Shared model')]
            pairs = result.background_pairs
            if not pairs.empty:
                if 'comparacao_valida' in pairs:
                    pairs = pairs[pairs.comparacao_valida]
                col = 'g_estimado_uAcm2' if kind == 'GPAIRS' else 'epsilon_r_estimado'
                series.append(
                    (
                        pairs.E_kVcm.to_numpy(),
                        pairs[col].to_numpy(),
                        'Paired-branch estimate (interpolated)',
                    )
                )
            return series
        if kind in ('DCOND', 'DDIEL'):
            return [
                (
                    *curve_data(result, kind, 1),
                    'Centered integrated conduction'
                    if kind == 'DCOND'
                    else 'Centered integrated dielectric contribution',
                )
            ]
        if kind == 'TOTAL':
            return [
                (x, c.J_uAcm2.to_numpy(), 'Measured J (filtered)'),
                (*curve_data(result, 'TOTAL', 1), 'Total model: background and peaks'),
            ]
        if kind == 'BACKGROUND':
            col = (
                'J_bg_fundo_uAcm2'
                if advanced
                else 'J_fundo_conjunto_uAcm2'
                if source == 'joint'
                else 'J_fundo_ramos_uAcm2'
            )
            if col not in c:
                raise ValueError('The selected background is not yet available.')
            return [(x, c[col].to_numpy(), 'Fitted background')]
        if kind == 'SEPARATION':
            cols = (
                [
                    ('J_bg_g_uAcm2', 'g(E), including offset'),
                    ('J_bg_diel_uAcm2', 'Dielectric contribution'),
                ]
                if advanced
                else [
                    ('J_cond_conjunto_uAcm2', 'Joint-model conduction'),
                    ('J_diel_conjunto_uAcm2', 'Joint-model dielectric term'),
                    ('J_offset_conjunto_uAcm2', 'Joint-model offset'),
                ]
            )
            if not all((col in c for col, _ in cols)):
                raise ValueError(
                    'This background does not separate conduction and dielectric contributions. Independent mode identifies only the total background.'
                )
            return [(x, c[col].to_numpy(), label) for col, label in cols]
        if kind == 'JRES':
            col = {
                'branches': 'J_residual_ramos_uAcm2',
                'joint': 'J_residual_conjunto_uAcm2',
                'background': 'J_bg_residual_uAcm2',
            }[source]
            if col not in c:
                raise ValueError('The selected residual current is not yet available.')
            return [(x, c[col].to_numpy(), 'Residual used for fitting')]
        if kind in ('MPJ', 'MPD'):
            if result.peak_components.empty:
                raise ValueError('Enable and apply multi-peak decomposition in Peak fitting.')
            if kind == 'MPD':
                curves = result.peak_component_curves
                series = []
                for row in result.peak_components.to_dict('records'):
                    part = curves[(curves.ramo == row['ramo']) & (curves.pico_id == row['pico_id'])]
                    series.append(
                        (
                            part.E_kVcm.to_numpy(),
                            part.D_modelo_componente_centrada_uCcm2.to_numpy(),
                            f'{row["nome"]} ({row["ramo"]:+})'
                            + (' • uncertain' if not row['resolvido'] else ''),
                        )
                    )
                return series
            from .multipeak import evaluate_record

            series = []
            for sign in (1, -1):
                part = c[c.ramo == sign].sort_values('E_kVcm')
                field = part.E_kVcm.to_numpy()
                rows = result.peak_components[result.peak_components.ramo == sign]
                total = np.zeros(len(field))
                for row in rows.to_dict('records'):
                    values = evaluate_record(row, field)
                    total += values
                    series.append(
                        (
                            field,
                            values,
                            f'{row["nome"]} ({sign:+})' + (' • uncertain' if not row['resolvido'] else ''),
                        )
                    )
                if not rows.empty:
                    series.append((field, total, f'Component sum {sign:+}'))
            return series
        requested = kind
        if kind == 'RESINT':
            if source == 'background':
                kind = 'BGINT'
            else:
                return [
                    (
                        *curve_data(result, 'RESINT', 1, method=source),
                        'Reintegrated residual',
                    )
                ]
        elif kind == 'NO_COND' and advanced:
            kind = 'BGLEAK'
        labels = {
            'PE': 'Measured, centered D',
            'JE': 'Measured J',
            'RESINT': 'Reintegrated residual',
            'NO_COND': 'Conduction-corrected D',
            'PVINT': 'D reconstructed from peaks',
            'PVRESTINT': 'Reintegrated remainder',
            'PVDIEL': 'Peaks and dielectric contribution',
            'PVJ': 'Fitted peaks',
            'PVREST': 'Remaining current',
        }
        return [(*curve_data(result, kind, 1), labels[requested])]

    def render_contributions(self, *_):
        if self.loading or not hasattr(self, 'contrib_plot'):
            return
        ax = self.contrib_plot.axes()
        kind = self.contrib_mode.currentData()
        if not kind:
            return
        diagnostic = self.contrib_family.currentData() == 'F'
        current = self.contrib_family.currentData() in ('J', 'JF') or kind == 'GPAIRS'
        result = self.result()
        notice = ''
        try:
            if result is None:
                raise ValueError('Apply fits for the current record to update contributions.')
            series = self._contribution_series(result, kind)
        except ValueError as exc:
            notice = (
                str(exc) + ' The measured curve is a reference; edit fits in J–E background and Peak fitting.'
            )
            if diagnostic:
                self.contrib_family.setCurrentIndex(self.contrib_family.findData('J'))
                current = True
                diagnostic = False
            fallback = 'JE' if current else 'PE'
            blocked = self.contrib_mode.blockSignals(True)
            self.contrib_mode.setCurrentIndex(self.contrib_mode.findData(fallback))
            self.contrib_mode.blockSignals(blocked)
            kind = fallback
            if self.current_signal is None:
                self.contrib_status.setText('Select a file and confirm its period.')
                self.contrib_plot.draw()
                return
            try:
                c = (
                    result.curve
                    if result is not None
                    else extract_loop(self.current_signal, self.review())[0]
                )
                series = [
                    (
                        c.E_kVcm.to_numpy(),
                        c['J_uAcm2' if current else 'D_uCcm2'].to_numpy(),
                        'Measured J (reference)' if current else 'Measured, centered D (reference)',
                    )
                ]
            except ValueError as error:
                self.contrib_status.setText(str(error))
                self.contrib_plot.draw()
                return
        colors = ['#17658a', '#cc6e2e', '#668538', '#9b507e', '#4d78b7', '#b94d55']
        period = result.review.period if result is not None else self.review().period
        jscale, jlabel = current_scale(period, self.contrib_family.currentData() == 'JF')
        for index, (x, y, label) in enumerate(series):
            color = colors[index % len(colors)]
            if kind in ('MPJ', 'MPD') and result is not None:
                for component in result.peak_components.to_dict('records'):
                    if label.startswith(f'{component["nome"]} ({component["ramo"]:+})'):
                        color = component['cor']
                        break
            experimental = kind == 'TOTAL' and label.startswith('Measured J')
            (line,) = ax.plot(
                x,
                np.asarray(y) * jscale,
                '.' if experimental or 'interpolada' in label else '--' if 'incerto' in label else '-',
                label=label,
                color=color,
                lw=1.6,
                markersize=3,
                markevery=max(1, len(x) // 450) if experimental else None,
                alpha=0.65 if experimental else 1.0,
            )
            if kind in ('MPJ', 'MPD'):
                line.set_gid('component:' + label)
        if (
            self.pv_compare.isChecked()
            and kind not in ('PE', 'JE', 'TOTAL', 'DCOND', 'DDIEL')
            and (not diagnostic)
            and (result is not None)
        ):
            c = result.curve
            ax.plot(
                c.E_kVcm,
                (c.J_uAcm2 if current else c.D_uCcm2) * jscale,
                '--',
                color='.55',
                lw=0.9,
                label='Measurement as reference',
            )
        self.contrib_status.setText(
            notice
            or (
                'Partial reconstruction: a branch declared to have no peak is omitted. Closure is not forced.'
                if result and result.summary.get('PV_reconstrucao_parcial') and (kind in ('PVINT', 'PVDIEL'))
                else 'Contribution centered using its extrema. The original integral is preserved; closure is not forced.'
                if kind in ('DCOND', 'DDIEL')
                else 'Sum of the background, peaks and any extended auxiliary local background. Fit regions and settings are retained.'
                if kind == 'TOTAL'
                else 'Model integrals over measured branch times, centered for display. Opposite branches are not paired; closure is not forced.'
                if kind == 'MPD'
                else 'Display only. Choices in this tab do not modify regions, fits or approval.'
            )
        )
        ylabel = (
            'Effective differential εᵣ'
            if kind == 'EPS'
            else jlabel
            if current
            else 'Integrated ΔD (µC/cm²)'
            if kind in ('DCOND', 'DDIEL')
            else 'Centered D (µC/cm²)'
        )
        ax.set(xlabel='E (kV/cm)', ylabel=ylabel, title=self.contrib_mode.currentText())
        ax.axhline(0, color='.6', lw=0.6)
        ax.grid(alpha=0.2)
        if ax.get_legend_handles_labels()[0]:
            ax.legend(fontsize=8, loc='upper left', bbox_to_anchor=(1.02, 1), borderaxespad=0)
        self.contrib_plot.draw()
