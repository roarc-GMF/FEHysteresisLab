"""Period tab: choose and confirm one measured period."""

from __future__ import annotations
import copy
import numpy as np
from .workflow import (
    extract_loop,
    suggest_regions,
)
from .formatting import format_frequency


class PeriodMixin:
    def period_edited(self, *_):
        if self.loading or not self.current_signal:
            return
        self.invalidate('period')
        self.timer.start(120)

    def shift_period(self, sign):
        if self.current_signal:
            value = self.start.value() + sign * self.period.value()
            last = self.current_signal.data.t_s.iloc[-1] - self.period.value()
            self.start.setValue(float(np.clip(value, self.start.minimum(), max(self.start.minimum(), last))))

    def reset_period(self):
        if self.current_signal:
            self.start.setValue(self.current_signal.start)
            self.period.setValue(self.current_signal.period)

    def time_click(self, event):
        if (
            not self.current_signal
            or not self.click_start.isChecked()
            or event.button != 1
            or (event.inaxes is not getattr(self, 'time_ax', None))
        ):
            return
        if self.period_plot.toolbar.mode:
            return
        last = self.current_signal.data.t_s.iloc[-1] - self.period.value()
        self.start.setValue(
            float(np.clip(event.xdata, self.start.minimum(), max(self.start.minimum(), last)))
        )

    def preview_period(self):
        signal = self.current_signal
        if not signal:
            return
        ax, preview = self.period_plot.axes(2)
        self.time_ax = ax
        raw = signal.data
        step = max(1, len(raw) // 16000)
        ax.plot(
            raw.t_s.iloc[::step],
            raw.E_kVcm.iloc[::step],
            lw=0.75,
            color='#24688a',
            label='E(t)',
        )
        ax.axvspan(
            self.start.value(),
            self.start.value() + self.period.value(),
            color='#dc9c45',
            alpha=0.25,
        )
        ax.set(xlabel='Time (s)', ylabel='E (kV/cm)', title='Full record')
        try:
            r = copy.deepcopy(self.review())
            r.start = self.start.value()
            r.period = self.period.value()
            r.center = self.center.currentData()
            c, offset = extract_loop(signal, r)
            preview.plot(c.E_kVcm, c.D_uCcm2, lw=1.3, color='#24688a', label='Centered')
            preview.scatter(
                c.E_kVcm.iloc[0],
                c.D_uCcm2.iloc[0],
                s=45,
                color='#cd742c',
                zorder=5,
                label='Start',
            )
            preview.set(
                xlabel='E (kV/cm)',
                ylabel='D (µC/cm²)',
                title='Selected period, centered',
            )
            preview.legend(fontsize=7, loc='upper left', bbox_to_anchor=(1.02, 1), borderaxespad=0)
            self.period_label.setText(
                f'T = {r.period:.8g} s • f = {format_frequency(1 / r.period)} • {len(c)} samples • vertical offset = {offset:.6g} µC/cm². Confirm to define the fits for this period.'
            )
        except Exception as exc:
            preview.text(0.5, 0.5, str(exc), transform=preview.transAxes, ha='center', wrap=True)
            self.period_label.setText(str(exc))
        for a in [ax, preview]:
            a.grid(alpha=0.2)
        self.period_plot.draw()

    def commit_period(self):
        if not self.current_signal:
            return
        self.push_undo(coalesce=False)
        try:
            r = self.review()
            r.start = self.start.value()
            r.period = self.period.value()
            r.center = self.center.currentData()
            c, _ = extract_loop(self.current_signal, r)
            suggest_regions(c, r)
            r.period_confirmed = True
            r.fits_confirmed = False
            r.baseline_confirmed = False
            r.approved = False
            self.build_regions()
            self.compute()
            self.dirty = True
            self.tabs.setCurrentWidget(self.pe_tab)
            self.render_pe()
        except Exception as exc:
            self.message(str(exc), True)
