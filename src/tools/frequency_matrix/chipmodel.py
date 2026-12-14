"""Register-level model of the frequency matrix chip, bit-exact with src/matrix/rtl.

What is modelled exactly (same rules as fm_core.vhd):
  * SPI frames: WRITE / READ bursts, commands (commit, copy, sync, clear, quad on/off)
  * two register banks (writes and readback use the shadow bank), commit, copy active -> shadow
  * readable registers (ID, STATUS, CHIP, TIMEOUT, KSHIFT, MODE, GATE, OUTCFG, lists, live values);
    the other registers read 0, as in the RTL
  * passes: schedule by level, list length, loop check, ADD/SUB level, 48-bit sums, clamp at K
  * passes run when an input value or a used input level changes, on commit and on imports
  * output selection: NCO frequency, raw pass-through, constants, enable, follow-SYNC

What is idealised:
  * input measurement: a steady square wave of f Hz is measured as the RTL would after one gate:
    n = ceil(gate / period) periods over c = round(n * period) clock cycles, value floor(n * 2^48 / c).
    (The RTL sees the same value once the input has run for one gate; jitter between gates is not modelled.)
  * time: everything happens at once; a pass is computed completely when it is triggered.
    `pass_clocks` estimates how long the RTL would take.
  * the value link: tables are stored and read back, but no packets are sent; imports can be written
    directly (set_import) to test configurations that use them.
  * an input that carries a frequency AND steers an ADD/SUB keeps its stimulus level here; on the chip its
    level flips at the input's rate, so such an FA alternates between ADD and SUB. `warnings()` lists them.
"""
import math
from fractions import Fraction
from . import regmap as R
from .profile import get_profile, IN_BASE, C_BASE, N_CONST_F, SRC_CONST_LO, SRC_CONST_HI, LIST_LEN, MASK48


def measure_step(hz, gate_cycles, f_core, timeout_cycles=0):
    """48-bit value the chip's front end reports for a steady square wave of hz."""
    if hz is None or hz <= 0:
        return 0
    period = Fraction(str(f_core)) / Fraction(str(hz))      # clock cycles per period
    if period < 2:
        return 0                                             # above f_core / 2: not measurable
    if timeout_cycles and period > timeout_cycles:
        return 0
    n = max(1, math.ceil(Fraction(gate_cycles) / period))
    c = round(n * period)
    return (n << 48) // c


class _Bank:
    def __init__(self, p):
        self.chip = 0
        self.tmo = 0
        self.ksh = 2
        self.mode = 0
        self.gate = [0] * 4
        self.c = [0] * N_CONST_F
        self.incfg = [0] * p.n_in
        self.outcfg = [0] * p.n_out
        self.nlev = 0
        self.levend = [0] * p.n_lev
        self.sched = [0] * p.m
        self.exp = [0] * p.n_exp
        self.expm = [0] * p.n_exp
        self.route = [0] * p.n_route
        self.hdr = [0] * p.m                  # (addsub source << 6) | length, 22 bits as in the RTL
        self.ent = [0] * (p.m * LIST_LEN)

    def reset_small(self):
        self.chip = self.tmo = self.mode = self.nlev = 0
        self.ksh = 2
        self.gate = [0] * 4
        self.c = [0] * N_CONST_F
        self.incfg = [0] * len(self.incfg)
        self.outcfg = [0] * len(self.outcfg)

    def copy_from(self, o):
        for k, v in vars(o).items():
            setattr(self, k, list(v) if isinstance(v, list) else v)


class ChipModel:
    def __init__(self, profile='a7', measure='gate'):
        self.p = get_profile(profile)
        self.measure_mode = measure
        p = self.p
        self.banks = [_Bank(p), _Bank(p)]
        self.ab = 0
        self.irq_mask = 0
        self.st_loop = False
        self.st_link = False
        self.quad = False
        self.in_hz = [0.0] * p.n_in
        self.in_lvl = [0] * p.n_in
        self.in_val = [0] * p.n_in
        self.vram = [0] * (p.n_imp + p.m)
        self.passes = 0
        self.pass_clocks = 0
        self.sync_count = 0
        self.dirty = False
        self.log = None                # optional callable(str)

    # ------------------------------------------------------------------ helpers
    @property
    def act(self):
        return self.banks[self.ab]

    @property
    def sh(self):
        return self.banks[1 - self.ab]

    def _is_dyn(self, a):
        return self.p.imp_base <= a < self.p.n_src

    def _rx_masked(self, pin):
        p = self.p
        rx_en = (self.act.mode >> 16) & 0xFF
        for r in range(p.n_rx):
            if rx_en >> r & 1 and p.n_in - 3 - 3 * r <= pin <= p.n_in - 1 - 3 * r:
                return True
        return False

    def reg_val(self, a):
        if C_BASE <= a < C_BASE + N_CONST_F:
            return self.act.c[a - C_BASE]
        if IN_BASE <= a < self.p.imp_base:
            return self.in_val[a - IN_BASE]
        return 0

    def reg_lvl(self, a):
        if a == SRC_CONST_LO:
            return 0
        if a == SRC_CONST_HI:
            return 1
        if IN_BASE <= a < self.p.imp_base:
            pin = a - IN_BASE
            return 0 if self._rx_masked(pin) else self.in_lvl[pin]
        return 1 if self.reg_val(a) else 0

    def value(self, a):
        """Live value of any source address (what READ 0x800000 / 0x900000 returns)."""
        if self._is_dyn(a):
            return self.vram[a - self.p.imp_base]
        return self.reg_val(a)

    # ------------------------------------------------------------------ pins / stimulus
    def reset(self):
        """RST_N: small configuration of both banks cleared, value RAM cleared; lists and tables stay."""
        for b in self.banks:
            b.reset_small()
        self.ab = 0
        self.irq_mask = 0
        self.st_loop = self.st_link = False
        self.quad = False
        self.vram = [0] * (self.p.n_imp + self.p.m)
        self._remeasure()
        self.dirty = False

    def _measure(self, pin):
        if self._rx_masked(pin):
            return 0
        b = self.act
        cls = b.incfg[pin] & R.IN_GATE_MASK
        if self.measure_mode == 'ideal':
            return self.p.hz_to_step(self.in_hz[pin]) if self.in_hz[pin] > 0 else 0
        return measure_step(self.in_hz[pin], b.gate[cls], self.p.f_core, b.tmo)

    def _remeasure(self):
        changed = False
        for i in range(self.p.n_in):
            v = self._measure(i)
            if v != self.in_val[i]:
                self.in_val[i] = v
                changed = True
        return changed

    def set_input(self, pin, hz=None, level=None):
        """Stimulus: a steady square wave of hz on an input pin (0 = stopped), and/or its level."""
        if not 0 <= pin < self.p.n_in:
            raise ValueError(f'input pin {pin} outside 0..{self.p.n_in - 1}')
        if hz is not None:
            self.in_hz[pin] = float(hz)
            v = self._measure(pin)
            if v != self.in_val[pin]:
                self.in_val[pin] = v
                self.dirty = True
        if level is not None:
            level = 1 if level else 0
            if level != self.in_lvl[pin]:
                self.in_lvl[pin] = level
                if self.act.incfg[pin] & R.IN_LEVEL_USED:
                    self.dirty = True
        self.settle()

    def set_import(self, slot, value):
        if not 0 <= slot < self.p.n_imp:
            raise ValueError('import slot out of range')
        self.vram[slot] = int(value) & MASK48
        self.dirty = True
        self.settle()

    def update_pin(self):
        self._commit()
        self.settle()

    def sync_pin(self):
        self.sync_count += 1

    def warnings(self):
        b, w = self.act, []
        for i in range(self.p.n_in):
            if b.incfg[i] & R.IN_LEVEL_USED and self.in_hz[i] > 0:
                w.append(f'input {i} steers an ADD/SUB but carries {self.in_hz[i]:g} Hz: on the chip the mode '
                         f'toggles at that rate; the model uses its stimulus level {self.in_lvl[i]}')
        return w

    @property
    def irq(self):
        return bool((self.st_loop and self.irq_mask >> 1 & 1) or (self.st_link and self.irq_mask >> 4 & 1))

    # ------------------------------------------------------------------ passes
    def settle(self):
        if self.dirty:
            self.dirty = False
            self.run_pass()

    def run_pass(self):
        p, b = self.p, self.act
        nlev = min(b.nlev, p.n_lev)
        pos, clocks = 0, 0
        for L in range(nlev):
            end = min(b.levend[L], p.m)
            entries, longest = 0, 0
            while pos < end:
                fa = b.sched[pos]
                pos += 1
                if fa >= p.m:
                    continue
                n = self._eval_fa(fa)
                entries += n + 1
                longest = max(longest, n + 4)
            clocks += max(-(-entries // p.b), longest) + 5
        self.passes += 1
        self.pass_clocks = clocks

    def _eval_fa(self, fa):
        p, b = self.p, self.act
        hdr = b.hdr[fa]
        length = hdr & 0x3F
        asrc = (hdr >> 6) & 0xFFFF
        lvl = (1 if self.vram[asrc - p.imp_base] else 0) if self._is_dyn(asrc) else self.reg_lvl(asrc)
        loops_ok = b.mode & R.MODE_ALLOW_LOOPS
        acc = 0
        base = fa * LIST_LEN
        n = min(length, LIST_LEN - 1)
        for k in range(1, n + 1):
            s = b.ent[base + k]
            if p.fa_base <= s < p.n_src and (s - p.fa_base) >= fa and not loops_ok:
                self.st_loop = True                       # loop: entry reads as 0
            elif self._is_dyn(s):
                acc += self.vram[s - p.imp_base]
            else:
                acc += self.reg_val(s)
        K = p.k
        if lvl:
            r = 0 if acc >= K else K - acc
        else:
            r = K if acc >= K else acc
        self.vram[p.n_imp + fa] = r
        return n

    # ------------------------------------------------------------------ register file
    def _commit(self):
        self.ab = 1 - self.ab
        self._remeasure()       # gate classes / timeout of the new bank
        self.dirty = True

    def command(self, code):
        if code == R.CMD_COMMIT:
            self._commit()
        elif code == R.CMD_COPY:
            self.sh.copy_from(self.act)
        elif code == R.CMD_SYNC:
            self.sync_count += 1
        elif code == R.CMD_CLEAR:
            self.st_loop = self.st_link = False
        elif code == R.CMD_QUAD_ON:
            self.quad = True
        elif code == R.CMD_QUAD_OFF:
            self.quad = False
        self.settle()

    def write_word(self, a, d):
        p, s = self.p, self.sh
        d &= 0xFFFFFFFF
        if a == R.A_STATUS:
            if d & R.ST_LOOP:
                self.st_loop = False
            if d & R.ST_LINK_ERR:
                self.st_link = False
        elif a == R.A_CHIP:
            s.chip = d
        elif a == R.A_TIMEOUT:
            s.tmo = d
        elif a == R.A_KSHIFT:
            s.ksh = d
        elif a == R.A_MODE:
            s.mode = d
        elif a == R.A_IRQMASK:
            self.irq_mask = d & 0xFF
        elif R.A_GATE <= a < R.A_GATE + 4:
            s.gate[a - R.A_GATE] = d
        elif R.A_C <= a < R.A_C + 2 * N_CONST_F:
            i, hi = divmod(a - R.A_C, 2)
            if hi:
                s.c[i] = (s.c[i] & 0xFFFFFFFF) | ((d & 0xFFFF) << 32)
            else:
                s.c[i] = (s.c[i] & ~0xFFFFFFFF & MASK48) | d
        elif R.A_INCFG <= a < R.A_INCFG + p.n_in:
            s.incfg[a - R.A_INCFG] = d & 0xFF
        elif R.A_OUTCFG <= a < R.A_OUTCFG + p.n_out:
            s.outcfg[a - R.A_OUTCFG] = d
        elif a == R.A_NLEV:
            s.nlev = d & 0xFFFF
        elif R.A_LEVEND <= a < R.A_LEVEND + p.n_lev:
            s.levend[a - R.A_LEVEND] = d & 0xFFFF
        elif R.A_SCHED <= a < R.A_SCHED + p.m:
            s.sched[a - R.A_SCHED] = d & 0xFFFF
        elif R.A_EXP <= a < R.A_EXP + p.n_exp:
            s.exp[a - R.A_EXP] = d
        elif R.A_EXPM <= a < R.A_EXPM + p.n_exp:
            s.expm[a - R.A_EXPM] = d
        elif R.A_ROUTE <= a < R.A_ROUTE + p.n_route:
            s.route[a - R.A_ROUTE] = d
        elif R.A_LIST <= a < R.A_LIST + p.m * LIST_LEN:
            off = a - R.A_LIST
            fa, k = divmod(off, LIST_LEN)
            if k == 0:
                s.hdr[fa] = (((d >> 16) & 0xFFFF) << 6) | (d & 0x3F)
            else:
                s.ent[off] = d & 0xFFFF

    def read_word(self, a):
        p, s = self.p, self.sh
        if a == R.A_ID:
            return R.CHIP_ID
        if a == R.A_STATUS:
            return (self.ab & 1) | (R.ST_LOOP if self.st_loop else 0) | (R.ST_LINK_ERR if self.st_link else 0)
        if a == R.A_CHIP:
            return s.chip
        if a == R.A_TIMEOUT:
            return s.tmo
        if a == R.A_KSHIFT:
            return s.ksh
        if a == R.A_MODE:
            return s.mode
        if R.A_GATE <= a < R.A_GATE + 4:
            return s.gate[a - R.A_GATE]
        if R.A_OUTCFG <= a < R.A_OUTCFG + p.n_out:
            return s.outcfg[a - R.A_OUTCFG]
        if R.A_LIST <= a < R.A_LIST + p.m * LIST_LEN:
            off = a - R.A_LIST
            fa, k = divmod(off, LIST_LEN)
            if k == 0:
                h = s.hdr[fa]
                return (((h >> 6) & 0xFFFF) << 16) | (h & 0x3F)
            return s.ent[off]
        if R.A_VLO <= a < R.A_VLO + p.n_src:
            return self.value(a - R.A_VLO) & 0xFFFFFFFF
        if R.A_VHI <= a < R.A_VHI + p.n_src:
            return (self.value(a - R.A_VHI) >> 32) & 0xFFFF
        return 0

    # ------------------------------------------------------------------ SPI
    def spi(self, mosi):
        """One SPI transaction (CS_N low for the whole frame). Returns the MISO bytes."""
        mosi = bytes(mosi)
        miso = bytearray(len(mosi))
        if not mosi:
            return bytes(miso)
        cmd = mosi[0]
        if cmd in (R.CMD_WRITE, R.CMD_READ):
            if len(mosi) < 4:
                return bytes(miso)
            addr = int.from_bytes(mosi[1:4], 'big')
            if cmd == R.CMD_WRITE:
                for i in range(4, len(mosi) - 3, 4):
                    self.write_word(addr, int.from_bytes(mosi[i:i + 4], 'big'))
                    addr = (addr + 1) & 0xFFFFFF
            else:
                for i in range(5, len(mosi), 4):
                    w = self.read_word(addr).to_bytes(4, 'big')
                    chunk = w[:len(mosi) - i]
                    miso[i:i + len(chunk)] = chunk
                    addr = (addr + 1) & 0xFFFFFF
        else:
            self.command(cmd)
        return bytes(miso)

    # ------------------------------------------------------------------ outputs
    def outputs(self):
        """State of every output pin: what it drives and at which frequency."""
        p, b = self.p, self.act
        tx_en = (b.mode >> 8) & 0x1F
        res = []
        for o in range(p.n_out):
            w = b.outcfg[o]
            s = w & R.OUT_SRC_MASK
            d = {'pin': o, 'src': s, 'enabled': bool(w & R.OUT_ENABLE), 'follow_sync': bool(w & R.OUT_FOLLOW_SYNC)}
            if s == SRC_CONST_LO:
                d.update(mode='const', level=0, hz=0.0, step=0)
            elif s == SRC_CONST_HI:
                d.update(mode='const', level=1, hz=0.0, step=0)
            elif IN_BASE <= s < p.imp_base:
                pin = s - IN_BASE
                d.update(mode='raw', input=pin, hz=self.in_hz[pin], level=self.in_lvl[pin], step=self.in_val[pin])
            else:
                step = self.value(s) if (self._is_dyn(s) or C_BASE <= s < C_BASE + N_CONST_F) else 0
                d.update(mode='nco', step=step, hz=p.step_to_hz(step))
            for t in range(p.n_tx):
                if tx_en >> t & 1 and p.n_out - 3 - 3 * t <= o <= p.n_out - 1 - 3 * t:
                    d.update(mode='link_tx', enabled=True)
            res.append(d)
        return res
