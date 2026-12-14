"""Proposed 6-layer stackup for fm_a7_board and the USB pair width/gap for 90 ohm.

The stackup is a proposal for the fab (NCAB or another): standard FR-4, 1.6 mm. The fab replaces it with
its own build and adjusts the USB pair width so that the finished pair is 90 ohm +-10 %.
The impedance numbers are estimates from the IPC-2141 microstrip formulas (no field solver).

Usage: python3 stackup.py      (prints the table and the suggested width for the gap in design.py)
"""
import math

# name, kind, thickness mm, note
STACKUP = [
    ('Top solder mask', 'mask', 0.02, 'green LPI, er ~3.5'),
    ('L1  F.Cu',        'copper', 0.035, 'signal + parts; 18 um foil + plating'),
    ('Prepreg',         'dielectric', 0.12, 'e.g. 1 x 2116, er ~4.2 (sets USB impedance)'),
    ('L2  In1.GND',     'copper', 0.035, 'solid GND plane'),
    ('Core',            'dielectric', 0.36, 'FR-4'),
    ('L3  In2.Sig',     'copper', 0.035, 'signal'),
    ('Prepreg',         'dielectric', 0.40, 'FR-4'),
    ('L4  In3.PwrCore', 'copper', 0.035, '1V0 / 1V8 split plane'),
    ('Core',            'dielectric', 0.36, 'FR-4'),
    ('L5  In4.Pwr3V3',  'copper', 0.035, '3V3 plane'),
    ('Prepreg',         'dielectric', 0.12, 'e.g. 1 x 2116'),
    ('L6  B.Cu',        'copper', 0.035, 'signal + decoupling'),
    ('Bottom solder mask', 'mask', 0.02, ''),
]
ER = 4.2          # FR-4 at ~1 GHz (estimate)
H_USB = 0.12      # L1 to L2 dielectric
T_CU = 0.035


def z_microstrip(w, h=H_USB, t=T_CU, er=ER):
    """IPC-2141 surface microstrip, single-ended (ohm)."""
    return 87.0 / math.sqrt(er + 1.41) * math.log(5.98 * h / (0.8 * w + t))


def z_diff(w, s, h=H_USB, t=T_CU, er=ER):
    """IPC-2141 edge-coupled microstrip, differential (ohm)."""
    return 2.0 * z_microstrip(w, h, t, er) * (1.0 - 0.48 * math.exp(-0.96 * s / h))


def width_for(zd, s, h=H_USB):
    lo, hi = 0.05, 0.5
    for _ in range(60):
        mid = (lo + hi) / 2
        if z_diff(mid, s, h) > zd:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def total_thickness():
    return sum(t for _, _, t, _ in STACKUP)


if __name__ == '__main__':
    import design as D
    for n, k, t, note in STACKUP:
        print(f'{n:20s} {k:10s} {t:6.3f} mm  {note}')
    print(f'total {total_thickness():.3f} mm (nominal 1.6 mm)')
    s = D.USB_PAIR['gap']
    print(f'USB pair gap {s} mm: width for 90 ohm = {width_for(90.0, s):.3f} mm (estimate, no solder mask)')
    w = D.USB_PAIR['width']
    print(f'design.py width {w} mm, gap {s} mm -> Zdiff ~{z_diff(w, s):.1f} ohm, Z0 ~{z_microstrip(w):.1f} ohm (estimate)')
