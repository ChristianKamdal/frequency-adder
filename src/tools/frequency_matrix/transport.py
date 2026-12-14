"""Transports: how SPI frames reach a chip.

Every transport offers the same calls, so the host tool works the same on the simulator and on hardware:

  xfer(mosi: bytes) -> bytes   one SPI transaction (CS_N low for the whole frame), returns MISO
  update()                     pulse the UPDATE pin (commit)
  sync()                       pulse the SYNC pin
  reset()                      pulse RST_N
  irq() -> bool                level of the IRQ pin
  wait_hint(cycles)            give the chip time (record transport writes a wait; others ignore it)

Simulator-only extras (SimClient / LocalTransport): stim(), outputs(), info(), run_passes(), set_import().

Targets on the command line:
  sim://HOST:PORT         a running `fmsim` process (default sim://127.0.0.1:5555)
  local                   an in-process simulator (no server; useful in scripts and tests)
  ftdi://...              FT2232H channel B of the Artix-7 test board, or any FTDI MPSSE adapter
                          (pyftdi URL, e.g. ftdi://ftdi:2232h/2 ; default ftdi://ftdi:2232h/2)
  record:FILE             write the frames to FILE for the GHDL replay testbench (reads return 0)
"""
import json
import socket
import time


class TransportError(RuntimeError):
    pass


class LocalTransport:
    """In-process simulator."""
    is_sim = True

    def __init__(self, model):
        self.model = model

    def xfer(self, mosi):
        return self.model.spi(mosi)

    def update(self):
        self.model.update_pin()

    def sync(self):
        self.model.sync_pin()

    def reset(self):
        self.model.reset()

    def irq(self):
        return self.model.irq

    def wait_hint(self, cycles):
        pass

    def stim(self, pin, hz=None, level=None):
        self.model.set_input(pin, hz, level)

    def set_import(self, slot, value):
        self.model.set_import(slot, value)

    def outputs(self):
        return self.model.outputs()

    def run_passes(self, n=1):
        for _ in range(n):
            self.model.run_pass()

    def info(self):
        m = self.model
        return {'profile': m.p.as_dict(), 'passes': m.passes, 'pass_clocks': m.pass_clocks,
                'measure': m.measure_mode, 'sync_count': m.sync_count}

    def close(self):
        pass


class SimClient:
    """TCP client for `fmsim` (JSON lines; see simserver.py)."""
    is_sim = True

    def __init__(self, host='127.0.0.1', port=5555, timeout=30.0):
        try:
            self.sock = socket.create_connection((host, port), timeout=timeout)
        except OSError as e:
            raise TransportError(f'cannot reach fmsim at {host}:{port}: {e}') from None
        self.f = self.sock.makefile('rwb')

    def _call(self, **req):
        self.f.write((json.dumps(req) + '\n').encode())
        self.f.flush()
        line = self.f.readline()
        if not line:
            raise TransportError('fmsim closed the connection')
        resp = json.loads(line)
        if 'error' in resp:
            raise TransportError(resp['error'])
        return resp

    def xfer(self, mosi):
        return bytes.fromhex(self._call(op='spi', mosi=bytes(mosi).hex())['miso'])

    def update(self):
        self._call(op='update')

    def sync(self):
        self._call(op='sync')

    def reset(self):
        self._call(op='reset')

    def irq(self):
        return self._call(op='irq')['irq']

    def wait_hint(self, cycles):
        pass

    def stim(self, pin, hz=None, level=None):
        self._call(op='stim', pin=pin, hz=hz, level=level)

    def set_import(self, slot, value):
        self._call(op='import', slot=slot, value=int(value))

    def outputs(self):
        return self._call(op='outputs')['outputs']

    def run_passes(self, n=1):
        self._call(op='pass', n=n)

    def info(self):
        return self._call(op='info')

    def close(self):
        try:
            self.f.close()
            self.sock.close()
        except OSError:
            pass


class FtdiTransport:
    """FT2232H channel B on the Artix-7 test board (BDBUS0 SCLK, 1 MOSI, 2 MISO, 3 CS_N,
    4 UPDATE, 5 SYNC, 6 IRQ in, 7 RST_N), or any FTDI MPSSE SPI adapter wired the same way.

    The RTL samples SPI in the core clock: keep SCLK <= f_core / 16 (1.25 MHz at the boards' 20 MHz core).
    """
    is_sim = False
    PIN_UPDATE, PIN_SYNC, PIN_IRQ, PIN_RST = 4, 5, 6, 7

    def __init__(self, url='ftdi://ftdi:2232h/2', freq=1.0e6):
        try:
            from pyftdi.spi import SpiController
        except ImportError:
            raise TransportError('the FTDI transport needs pyftdi: pip install pyftdi') from None
        self.ctrl = SpiController(cs_count=1)
        self.ctrl.configure(url)
        self.port = self.ctrl.get_port(cs=0, freq=freq, mode=0)
        self.gpio = self.ctrl.get_gpio()
        outs = (1 << self.PIN_UPDATE) | (1 << self.PIN_SYNC) | (1 << self.PIN_RST)
        self.gpio.set_direction(outs | (1 << self.PIN_IRQ), outs)
        self._gp = 1 << self.PIN_RST          # RST_N high, UPDATE and SYNC low
        self.gpio.write(self._gp)

    def xfer(self, mosi):
        return bytes(self.port.exchange(bytes(mosi), duplex=True))

    def _pulse(self, pin, active_high=True):
        on = self._gp | (1 << pin) if active_high else self._gp & ~(1 << pin)
        self.gpio.write(on)
        time.sleep(0.001)
        self.gpio.write(self._gp)
        time.sleep(0.001)

    def update(self):
        self._pulse(self.PIN_UPDATE)

    def sync(self):
        self._pulse(self.PIN_SYNC)

    def reset(self):
        self._pulse(self.PIN_RST, active_high=False)
        time.sleep(0.01)                      # value RAM clear after reset

    def irq(self):
        return bool(self.gpio.read() >> self.PIN_IRQ & 1)

    def wait_hint(self, cycles):
        pass

    def close(self):
        self.ctrl.terminate()


class RecordTransport:
    """Writes frames to a text file for the GHDL replay testbench (tb_fm_replay.vhd).

    File lines: S <hex mosi> | U | Y | R | W <clocks> | F <pin> <period clocks> | L <pin> <0|1> |
                C <output pin> <clocks>   (count rising edges on an output over a window)
    A shadow model gives the expected MISO of every frame, which rtlcheck.py compares with the RTL.
    """
    is_sim = True

    def __init__(self, path, model):
        self.f = open(path, 'w')
        self.model = model
        self.expected = []           # expected MISO hex per S line, and expected edge counts per C line

    def xfer(self, mosi):
        miso = self.model.spi(mosi)
        self.f.write(f'S {bytes(mosi).hex()}\n')
        self.expected.append(('S', miso.hex()))
        return miso

    def update(self):
        self.f.write('U\n')
        self.model.update_pin()

    def sync(self):
        self.f.write('Y\n')
        self.model.sync_pin()

    def reset(self):
        self.f.write('R\n')
        self.model.reset()

    def irq(self):
        return self.model.irq

    def wait_hint(self, cycles):
        self.f.write(f'W {int(cycles)}\n')

    def stim(self, pin, hz=None, level=None):
        p = self.model.p
        if hz is not None:
            period = p.f_core / hz if hz > 0 else 0
            if hz > 0 and abs(period - round(period)) > 1e-9:
                raise TransportError(f'record: {hz} Hz is not a whole number of core clocks')
            self.f.write(f'F {pin} {int(round(period))}\n')
        if level is not None:
            self.f.write(f'L {pin} {1 if level else 0}\n')
        self.model.set_input(pin, hz, level)

    def count_edges(self, out_pin, clocks):
        o = self.model.outputs()[out_pin]
        self.f.write(f'C {out_pin} {int(clocks)}\n')
        self.expected.append(('C', o, int(clocks)))

    def outputs(self):
        return self.model.outputs()

    def run_passes(self, n=1):
        raise TransportError('record: forced passes are not supported')

    def info(self):
        return {'profile': self.model.p.as_dict()}

    def close(self):
        self.f.close()


def open_target(target, profile='a7', measure='gate'):
    """Open a transport from a target string (see module doc)."""
    from .chipmodel import ChipModel
    if target in (None, '', 'local'):
        return LocalTransport(ChipModel(profile, measure))
    if target.startswith('sim://') or target == 'sim':
        hp = target[6:] if target.startswith('sim://') else ''
        host, _, port = hp.partition(':')
        return SimClient(host or '127.0.0.1', int(port or 5555))
    if target.startswith('ftdi://'):
        return FtdiTransport(target)
    if target == 'ftdi':
        return FtdiTransport()
    if target.startswith('record:'):
        return RecordTransport(target[7:], ChipModel(profile, measure))
    raise TransportError(f'unknown target {target!r} (sim://HOST:PORT, local, ftdi://..., record:FILE)')
