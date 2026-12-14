"""High-level chip access over any transport: register reads and writes, load, verify, live values."""
import time
from . import regmap as R
from .profile import get_profile, LIST_LEN


class DeviceError(RuntimeError):
    pass


class Device:
    MAX_BURST = 256          # words per SPI frame

    def __init__(self, transport, profile='a7'):
        self.t = transport
        self.p = get_profile(profile)

    # ---------------- frames ----------------
    def write(self, addr, words):
        words = list(words)
        for i in range(0, len(words), self.MAX_BURST):
            chunk = words[i:i + self.MAX_BURST]
            frame = bytes([R.CMD_WRITE]) + (addr + i).to_bytes(3, 'big') + b''.join(
                (w & 0xFFFFFFFF).to_bytes(4, 'big') for w in chunk)
            self.t.xfer(frame)

    def read(self, addr, n=1):
        out = []
        for i in range(0, n, self.MAX_BURST):
            k = min(self.MAX_BURST, n - i)
            frame = bytes([R.CMD_READ]) + (addr + i).to_bytes(3, 'big') + b'\0' + b'\0' * (4 * k)
            miso = self.t.xfer(frame)
            out += [int.from_bytes(miso[5 + 4 * j:9 + 4 * j], 'big') for j in range(k)]
        return out

    def cmd(self, code):
        self.t.xfer(bytes([code]))

    # ---------------- registers ----------------
    def chip_id(self):
        return self.read(R.A_ID)[0]

    def status(self):
        s = self.read(R.A_STATUS)[0]
        return {'raw': s, 'active_bank': s & 1, 'loop_error': bool(s & R.ST_LOOP), 'pass_busy': bool(s & R.ST_PASS_BUSY),
                'copy_busy': bool(s & R.ST_COPY_BUSY), 'link_error': bool(s & R.ST_LINK_ERR),
                'commit_pending': bool(s & R.ST_COMMIT_PEND)}

    def _wait_status(self, mask, timeout=2.0):
        t0 = time.time()
        while self.read(R.A_STATUS)[0] & mask:
            if time.time() - t0 > timeout:
                raise DeviceError(f'chip busy (STATUS mask {mask:#x}) after {timeout} s')
            time.sleep(0.001)

    def commit(self):
        self.cmd(R.CMD_COMMIT)
        self.t.wait_hint(64)
        self._wait_status(R.ST_COMMIT_PEND)

    def copy(self):
        """Copy active -> shadow. Writes are ignored while the copy runs, so this waits for it."""
        self.cmd(R.CMD_COPY)
        p = self.p
        self.t.wait_hint(2 * max(p.m * LIST_LEN, p.n_route, p.n_lev) + 64)
        self._wait_status(R.ST_COPY_BUSY)

    def clear_status(self):
        self.cmd(R.CMD_CLEAR)

    def sync_now(self):
        self.cmd(R.CMD_SYNC)

    def value(self, src):
        lo = self.read(R.A_VLO + src)[0]
        hi = self.read(R.A_VHI + src)[0]
        return (hi & 0xFFFF) << 32 | lo

    # ---------------- configuration ----------------
    def load(self, compiled, verify=True, use_update_pin=False, keep_shadow=True):
        """Write a compiled netlist into the shadow bank, commit, and (by default) copy it back to the
        shadow bank so both banks hold it. Returns a list of readback mismatches (empty = all good)."""
        if compiled.profile.name != self.p.name and compiled.profile != self.p:
            raise DeviceError(f'netlist compiled for profile {compiled.profile.name}, device is {self.p.name}')
        if self.chip_id() != R.CHIP_ID:
            raise DeviceError(f'unexpected chip ID {self.chip_id():#010x} (expected {R.CHIP_ID:#010x})')
        for addr, words in compiled.writes:
            self.write(addr, words)
        mismatches = self.verify_shadow(compiled) if verify else []
        if mismatches:
            return mismatches
        if use_update_pin:
            self.t.update()
            self.t.wait_hint(64)
        else:
            self.commit()
        if keep_shadow:
            self.copy()
        self.clear_status()
        return []

    def verify_shadow(self, compiled):
        """Read back what the chip lets us read (outputs, lists, mode, gates) from the shadow bank."""
        bad = []
        readable = {R.A_CHIP, R.A_TIMEOUT, R.A_KSHIFT, R.A_MODE}
        for addr, words in compiled.writes:
            if addr in readable or addr == R.A_GATE or addr == R.A_OUTCFG or R.A_LIST <= addr < R.A_VLO:
                got = self.read(addr, len(words))
                for i, (w, g) in enumerate(zip(words, got)):
                    exp = w
                    if R.A_LIST <= addr < R.A_VLO:
                        exp = w & (0xFFFF003F if i == 0 else 0xFFFF)
                    if addr == R.A_CHIP:
                        exp = w & 0xFFFFFFFF
                    if g != exp:
                        bad.append((addr + i, exp, g))
        return bad

    def values(self, compiled, names=None):
        """Live values of named sources, as {name: (step, hz)}."""
        names = names or list(compiled.src_addr)
        res = {}
        for n in names:
            s = self.value(compiled.src_addr[n])
            res[n] = (s, self.p.step_to_hz(s))
        return res

    def output_values(self, compiled):
        """Value behind each configured output pin (for NCO outputs this is its frequency)."""
        res = {}
        for pin, w in enumerate(compiled.outcfg):
            if w & R.OUT_ENABLE:
                s = self.value(w & R.OUT_SRC_MASK)
                res[pin] = (s, self.p.step_to_hz(s))
        return res
