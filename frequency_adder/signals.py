"""Digital signals and square-wave sources.

Signals are represented by their edges rather than by samples. That keeps the
simulation exact (edges are real-valued times in seconds) and fast, because the
chip only ever reacts to edges.
"""

from __future__ import annotations

import bisect
import math
import random
from typing import Callable, Iterable, Iterator, Protocol, Sequence, Union


class Source(Protocol):
    """Anything that can be connected to a chip input."""

    def render(self, t_end: float) -> "EdgeSignal":
        """Return the signal from t = 0 up to t_end."""
        ...


class EdgeSignal:
    """A 1-bit signal stored as an initial level plus sorted toggle times.

    Every time in ``times`` toggles the level. This is the common currency of
    the package: square-wave sources render to it, chip inputs accept it and the
    chip output ``sq_out`` is one, so a chip output can drive another chip.
    """

    def __init__(self, times: Iterable[float] = (), initial: int = 0,
                 t_end: float | None = None, name: str = "") -> None:
        self.times: list[float] = sorted(times)
        self.initial = 1 if initial else 0
        self.t_end = t_end
        self.name = name

    # -- construction -----------------------------------------------------
    @classmethod
    def constant(cls, level: int, name: str = "") -> "EdgeSignal":
        """A signal that never changes."""
        return cls((), level, None, name)

    @classmethod
    def from_transitions(cls, transitions: Iterable[tuple[float, int]],
                         initial: int = 0, name: str = "") -> "EdgeSignal":
        """Build from (time, new_level) pairs; repeated levels are ignored."""
        level = 1 if initial else 0
        times = []
        for t, new in sorted(transitions):
            new = 1 if new else 0
            if new != level:
                times.append(t)
                level = new
        return cls(times, initial, None, name)

    def render(self, t_end: float) -> "EdgeSignal":
        """Sources and signals share one interface; a signal renders to itself."""
        k = bisect.bisect_left(self.times, t_end)
        return EdgeSignal(self.times[:k], self.initial, t_end, self.name)

    # -- queries ----------------------------------------------------------
    def level(self, t: float) -> int:
        """Level at time t (a toggle at exactly t has already happened)."""
        return self.initial ^ (bisect.bisect_right(self.times, t) & 1)

    def transitions(self) -> Iterator[tuple[float, int]]:
        """Yield (time, level after the edge)."""
        level = self.initial
        for t in self.times:
            level ^= 1
            yield t, level

    def rising_edges(self) -> list[float]:
        return [t for t, lv in self.transitions() if lv == 1]

    def falling_edges(self) -> list[float]:
        return [t for t, lv in self.transitions() if lv == 0]

    def frequency(self, t0: float = 0.0, t1: float | None = None) -> float:
        """Average frequency from rising edges inside [t0, t1].

        Measured between the first and the last rising edge in the window, so
        it does not depend on where the window happens to cut a period.
        Returns 0.0 if there are fewer than two rising edges.
        """
        r = [t for t in self.rising_edges() if t >= t0 and (t1 is None or t <= t1)]
        if len(r) < 2:
            return 0.0
        return (len(r) - 1) / (r[-1] - r[0])

    def period_frequencies(self) -> list[tuple[float, float]]:
        """(time of period end, 1/period) for every full period."""
        r = self.rising_edges()
        return [(b, 1.0 / (b - a)) for a, b in zip(r, r[1:]) if b > a]

    def duty_cycles(self) -> list[tuple[float, float]]:
        """(time of period end, high time / period) for every full period."""
        out = []
        r = self.rising_edges()
        f = self.falling_edges()
        j = 0
        for a, b in zip(r, r[1:]):
            while j < len(f) and f[j] <= a:
                j += 1
            if j < len(f) and f[j] < b:
                out.append((b, (f[j] - a) / (b - a)))
        return out

    def __len__(self) -> int:
        return len(self.times)

    def __repr__(self) -> str:
        return (f"EdgeSignal(name={self.name!r}, edges={len(self.times)}, "
                f"initial={self.initial})")


FrequencySpec = Union[float, int, Sequence[tuple[float, float]], Callable[[float], float]]


class SquareWave:
    """Square-wave source, the reusable stimulus for chip inputs.

    Parameters
    ----------
    frequency:
        * a number in Hz for a constant frequency,
        * a list of (time, Hz) points for a piecewise-linear profile, held at
          the last value afterwards. ``[(0, 1e6), (1e-3, 2e6)]`` is a linear
          sweep; repeating a time, ``[(0, 1e6), (1e-3, 1e6), (1e-3, 2e6)]``,
          gives a step,
        * or any function ``f(t) -> Hz`` (integrated numerically).
    duty:
        Fraction of each period that is high, 0 < duty < 1.
    phase:
        Phase at t = 0 in cycles, [0, 1). The level is high while the
        fractional phase is below ``duty``.
    jitter_rms:
        Gaussian jitter in seconds added independently to every edge.
    seed:
        Seed for the jitter generator, for reproducible runs.
    max_step:
        Largest integration step for a callable frequency, in seconds.
    """

    def __init__(self, frequency: FrequencySpec, duty: float = 0.5, phase: float = 0.0,
                 jitter_rms: float = 0.0, seed: int | None = None,
                 max_step: float = 1e-6, name: str = "") -> None:
        if not 0.0 < duty < 1.0:
            raise ValueError("duty must be between 0 and 1")
        self.frequency = frequency
        self.duty = duty
        self.phase = phase % 1.0
        self.jitter_rms = jitter_rms
        self.seed = seed
        self.max_step = max_step
        self.name = name
        if callable(frequency):
            self._points = None
        elif isinstance(frequency, (int, float)):
            self._points = [(0.0, float(frequency))]
        else:
            self._points = [(float(t), float(f)) for t, f in frequency]
            if not self._points:
                raise ValueError("frequency profile is empty")
            if any(b[0] < a[0] for a, b in zip(self._points, self._points[1:])):
                raise ValueError("frequency profile times must not decrease")
        if self._points is not None and any(f < 0 for _, f in self._points):
            raise ValueError("frequencies must be >= 0")

    # -- public -----------------------------------------------------------
    def frequency_at(self, t: float) -> float:
        """Instantaneous frequency in Hz."""
        if self._points is None:
            return max(0.0, float(self.frequency(t)))  # type: ignore[operator]
        pts = self._points
        if t <= pts[0][0]:
            return pts[0][1]
        for (t0, f0), (t1, f1) in zip(pts, pts[1:]):
            if t0 <= t < t1:
                return f0 + (f1 - f0) * (t - t0) / (t1 - t0)
        return pts[-1][1]

    def render(self, t_end: float) -> EdgeSignal:
        """Generate all edges from t = 0 to t_end."""
        if self._points is None:
            crossings = self._numeric_crossings(t_end)
        else:
            crossings = self._analytic_crossings(t_end)
        initial = 1 if self.phase < self.duty else 0
        if self.jitter_rms > 0:
            rng = random.Random(self.seed)
            crossings = [t + rng.gauss(0.0, self.jitter_rms) for t in crossings]
            crossings = sorted(t for t in crossings if 0.0 < t < t_end)
        return EdgeSignal(crossings, initial, t_end, self.name)

    # -- edge generation --------------------------------------------------
    def _targets(self, phi_lo: float, phi_hi: float) -> Iterator[float]:
        """Phase values where an edge occurs, lo < value <= hi, in order."""
        m = math.floor(phi_lo) - 1
        while True:
            for v in (m, m + self.duty):
                if v > phi_hi:
                    return
                if v > phi_lo:
                    yield v
            m += 1

    def _analytic_crossings(self, t_end: float) -> list[float]:
        pts = list(self._points)  # type: ignore[arg-type]
        if pts[0][0] > 0.0:
            pts.insert(0, (0.0, pts[0][1]))
        # Segments: (t_start, t_stop, f_start, slope); the last one is open.
        segs = []
        for (t0, f0), (t1, f1) in zip(pts, pts[1:]):
            if t1 > t0 and t1 > 0.0:
                a = (f1 - f0) / (t1 - t0)
                if t0 < 0.0:
                    f0 += a * (0.0 - t0)
                    t0 = 0.0
                segs.append((t0, t1, f0, a))
        last_t = max(pts[-1][0], 0.0)
        segs.append((last_t, math.inf, pts[-1][1], 0.0))

        out: list[float] = []
        phi = self.phase
        for t0, t1, f0, a in segs:
            if t0 >= t_end:
                break
            stop = min(t1, t_end)
            dur = stop - t0
            phi_end = phi + f0 * dur + 0.5 * a * dur * dur
            for v in self._targets(phi, phi_end):
                d = v - phi
                disc = f0 * f0 + 2.0 * a * d
                denom = f0 + math.sqrt(max(disc, 0.0))
                if denom <= 0.0:
                    continue
                t = t0 + 2.0 * d / denom
                if t0 < t < t_end:
                    out.append(t)
            phi = phi_end
        return out

    def _numeric_crossings(self, t_end: float) -> list[float]:
        out: list[float] = []
        t, phi = 0.0, self.phase
        f = self.frequency_at(0.0)
        while t < t_end:
            dt = min(self.max_step, t_end - t)
            if f > 0:
                dt = min(dt, 0.05 / f)
            t2 = t + dt
            f2 = self.frequency_at(t2)
            phi2 = phi + 0.5 * (f + f2) * dt
            for v in self._targets(phi, phi2):
                out.append(t + dt * (v - phi) / (phi2 - phi))
            t, phi, f = t2, phi2, f2
        return out

    def __repr__(self) -> str:
        return (f"SquareWave(frequency={self.frequency!r}, duty={self.duty}, "
                f"phase={self.phase})")
