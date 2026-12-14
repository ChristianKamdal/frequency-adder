"""Chip build profiles: the generics of fm_chip and the core clock.

The source address map depends on N_IN and N_IMP, so the host tool, the simulator and the
hardware must use the same profile. The chip has no register that reports its sizes yet, so the
profile is chosen on the command line (--profile).
"""
from dataclasses import dataclass, asdict

IN_BASE = 16          # first external input
C_BASE = 2            # C1..C8 at 2..9
N_CONST_F = 8
SRC_CONST_LO = 0
SRC_CONST_HI = 1
LIST_LEN = 64         # header + 63 entries
VAL_W = 48
MASK48 = (1 << 48) - 1


@dataclass(frozen=True)
class Profile:
    name: str
    n_in: int
    n_out: int
    m: int            # FAs
    b: int            # engines (no effect on results, only on speed)
    n_imp: int
    n_exp: int
    n_route: int
    n_lev: int
    full_scale_div: int
    f_core: float     # Hz
    n_tx: int = 5
    n_rx: int = 8

    # ---- address map ----
    @property
    def imp_base(self):
        return IN_BASE + self.n_in

    @property
    def fa_base(self):
        return self.imp_base + self.n_imp

    @property
    def n_src(self):
        return self.fa_base + self.m

    @property
    def k(self):
        """Full scale K as a 48-bit step: floor(2^48 / FULL_SCALE_DIV)."""
        return (1 << 48) // self.full_scale_div

    @property
    def k_hz(self):
        return self.f_core / self.full_scale_div

    def hz_to_step(self, hz):
        """Exact step of a frequency (floor), as the chip's NCOs and C1-C8 use it."""
        from fractions import Fraction
        return int(Fraction(str(hz)) * (1 << 48) / Fraction(str(self.f_core)))

    def step_to_hz(self, step):
        return step * self.f_core / (1 << 48)

    def as_dict(self):
        d = asdict(self)
        d.update(imp_base=self.imp_base, fa_base=self.fa_base, n_src=self.n_src, k=self.k)
        return d


PROFILES = {
    # the full chip (fm_chip defaults)
    'chip': Profile('chip', 64, 16, 20000, 13, 1024, 256, 16384, 1024, 100, 200e6),
    # FPGA prototypes: fm_top_a7 / fm_top_ecp5 defaults (8 in, 4 out, 32 FAs, 20 MHz core, K = 2 MHz)
    'a7': Profile('a7', 8, 4, 32, 2, 4, 4, 16, 16, 10, 20e6, n_tx=1, n_rx=1),
    'ecp5': Profile('ecp5', 8, 4, 32, 2, 4, 4, 16, 16, 10, 20e6, n_tx=1, n_rx=1),
    # a 100T in the same board footprint: room for more (adjust to the build you make)
    'a7-100t': Profile('a7-100t', 64, 16, 1024, 4, 16, 16, 64, 64, 10, 20e6),
    # RTL testbench sizes (tb_fm_examples / tb_fm_random)
    'tb': Profile('tb', 64, 16, 64, 2, 16, 8, 64, 16, 100, 200e6),
}


def get_profile(name_or_profile):
    if isinstance(name_or_profile, Profile):
        return name_or_profile
    try:
        return PROFILES[name_or_profile]
    except KeyError:
        raise ValueError(f"unknown profile {name_or_profile!r}; choose one of {', '.join(PROFILES)}")
