"""fmtool: load netlists into a frequency matrix chip over SPI - the simulator or the real board.

    fmtool compile NETLIST                       show FA order, levels and the register writes (no chip)
    fmtool [-t TARGET] load NETLIST              write, read back, commit, copy to the shadow bank
    fmtool [-t TARGET] values NETLIST [NAME..]   live values of named sources (Hz and 48-bit steps)
    fmtool [-t TARGET] outputs [NETLIST]         simulator: what each output drives; board: values behind
                                                 the outputs of NETLIST
    fmtool [-t TARGET] stim PIN HZ [--level L]   simulator: put a square wave (or a level) on an input
    fmtool [-t TARGET] status | info | commit | copy | sync | clear | reset
    fmtool [-t TARGET] read ADDR [N]             raw register read (hex address)
    fmtool [-t TARGET] write ADDR WORD...        raw register write (shadow bank)

TARGET: sim://HOST:PORT (default sim://127.0.0.1:5555), ftdi://ftdi:2232h/2 (Artix-7 board), local.
The profile (--profile, default a7) must match the chip build: it fixes the source address map.
"""
import argparse
import sys
from .device import Device, DeviceError
from .netlist import Netlist, NetlistError
from .profile import PROFILES
from .transport import open_target, TransportError
from . import regmap as R


def _fmt_hz(hz):
    return f'{hz:,.6f} Hz'.replace(',', ' ')


def _open(a):
    t = open_target(a.target, a.profile, a.measure)
    if getattr(t, 'is_sim', False) and hasattr(t, 'info'):
        try:
            prof = t.info()['profile']['name']
        except (KeyError, TransportError):
            prof = a.profile
        if prof != a.profile:
            t.close()
            raise SystemExit(f'fmtool: the simulator runs profile {prof}, fmtool uses {a.profile} (use --profile {prof})')
    return t, Device(t, a.profile)


def _netlist(path, a):
    nl = Netlist.load(path)
    return nl.compile(a.profile)


def cmd_compile(a):
    c = _netlist(a.netlist, a)
    print(c.summary())
    for name, i in sorted(c.fa_id.items(), key=lambda kv: kv[1]):
        asrc, srcs = c.lists[i]
        print(f'  FA {i:5d} {name:16s} level {c.level[name]:3d}  addr {c.profile.fa_base + i:5d}  '
              f'{"SUB/ADD by " + str(asrc) if asrc not in (0,) else "ADD"}  inputs {srcs}')
    if a.writes:
        for addr, words in c.writes:
            print(f'  {addr:06x}: ' + ' '.join(f'{w:08x}' for w in words))
    print(f'  {sum(len(w) for _, w in c.writes)} words in {len(c.writes)} bursts')


def cmd_load(a):
    c = _netlist(a.netlist, a)
    t, d = _open(a)
    bad = d.load(c, verify=not a.no_verify, use_update_pin=a.update_pin)
    if bad:
        for addr, exp, got in bad[:20]:
            print(f'  readback {addr:06x}: wrote {exp:08x}, read {got:08x}')
        sys.exit(f'fmtool: {len(bad)} readback mismatches, not committed')
    st = d.status()
    print(f'loaded: {c.summary()}')
    print(f'  active bank {st["active_bank"]}, loop error {st["loop_error"]}')
    t.close()


def cmd_values(a):
    c = _netlist(a.netlist, a)
    t, d = _open(a)
    for n, (step, hz) in d.values(c, a.names or None).items():
        print(f'  {n:16s} {_fmt_hz(hz):>26s}   step {step}')
    t.close()


def cmd_outputs(a):
    t, d = _open(a)
    if a.netlist:
        c = _netlist(a.netlist, a)
        for pin, (step, hz) in d.output_values(c).items():
            print(f'  out {pin:2d}: {_fmt_hz(hz):>26s}   step {step}')
    elif hasattr(t, 'outputs'):
        for o in t.outputs():
            extra = f'input {o["input"]}' if o['mode'] == 'raw' else f'src {o["src"]}'
            en = 'on ' if o['enabled'] else 'off'
            print(f'  out {o["pin"]:2d} [{en}] {o["mode"]:7s} {_fmt_hz(o.get("hz", 0.0)):>26s}  {extra}')
    else:
        sys.exit('fmtool: on hardware give the netlist: fmtool outputs NETLIST')
    t.close()


def cmd_stim(a):
    t, d = _open(a)
    if not hasattr(t, 'stim'):
        sys.exit('fmtool: stim only works on the simulator (on the board, connect a signal generator)')
    t.stim(a.pin, a.hz, a.level)
    t.close()


def cmd_status(a):
    t, d = _open(a)
    print(f'  ID {d.chip_id():#010x}' + ('  (ok)' if d.chip_id() == R.CHIP_ID else '  (unexpected)'))
    for k, v in d.status().items():
        print(f'  {k:15s} {v}')
    print(f'  irq pin        {t.irq()}')
    t.close()


def cmd_info(a):
    t, d = _open(a)
    if hasattr(t, 'info'):
        for k, v in t.info().items():
            print(f'  {k}: {v}')
    p = d.p
    print(f'  fmtool profile {p.name}: {p.n_in} in, {p.n_out} out, {p.m} FAs, {p.b} engines, core {p.f_core / 1e6:g} MHz, '
          f'K = {p.k_hz:g} Hz, FA addresses {p.fa_base}..{p.n_src - 1}')
    t.close()


def cmd_simple(a):
    t, d = _open(a)
    {'commit': d.commit, 'copy': d.copy, 'sync': d.sync_now, 'clear': d.clear_status, 'reset': t.reset,
     'update': t.update}[a.cmd]()
    t.close()


def cmd_read(a):
    t, d = _open(a)
    addr = int(a.addr, 16)
    for i, w in enumerate(d.read(addr, a.n)):
        print(f'  {addr + i:06x}: {w:08x}')
    t.close()


def cmd_write(a):
    t, d = _open(a)
    d.write(int(a.addr, 16), [int(w, 16) for w in a.words])
    t.close()


def cmd_check_rtl(a):
    """Run the same SPI session against the Python model and the GHDL RTL and compare them."""
    from . import rtl
    from .netlist import compile_netlist
    jobs = []
    if a.netlist:
        nl = Netlist.load(a.netlist)
        stim = []
        for s in a.stim or []:
            pin, val = s.split('=')
            if val.upper() in ('L0', 'L1'):
                stim.append((int(pin), None, int(val[1])))
            else:
                stim.append((int(pin), float(val), None))
        jobs.append((nl, stim))
    for seed in range(1, (a.random or 0) + 1):
        jobs.append(rtl.random_netlist(a.profile, seed))
    if not jobs:
        raise ValueError('give a netlist or --random N')
    failed = 0
    for nl, stim in jobs:
        print(f'== {nl.name}')
        ok, report = rtl.check(compile_netlist(nl), stim)
        for line in report:
            print('  ' + line)
        failed += not ok
    print(f'{len(jobs) - failed}/{len(jobs)} netlists equal in model and RTL')
    if failed:
        sys.exit(1)


def main(argv=None):
    ap = argparse.ArgumentParser(prog='fmtool', description='Load netlists into a frequency matrix chip over SPI.')
    ap.add_argument('-t', '--target', default='sim://127.0.0.1:5555',
                    help='sim://HOST:PORT, ftdi://ftdi:2232h/2, ftdi, local (default sim://127.0.0.1:5555)')
    ap.add_argument('-p', '--profile', default='a7', choices=sorted(PROFILES), help='chip build (default a7)')
    ap.add_argument('--measure', default='gate', choices=['gate', 'ideal'], help='input model for target local')
    sub = ap.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('compile', help='show the compiled netlist, no chip needed')
    s.add_argument('netlist'); s.add_argument('--writes', action='store_true', help='also list every register write')
    s.set_defaults(fn=cmd_compile)
    s = sub.add_parser('load', help='load a netlist')
    s.add_argument('netlist'); s.add_argument('--no-verify', action='store_true')
    s.add_argument('--update-pin', action='store_true', help='commit with the UPDATE pin instead of the SPI command')
    s.set_defaults(fn=cmd_load)
    s = sub.add_parser('values', help='live values of named sources')
    s.add_argument('netlist'); s.add_argument('names', nargs='*'); s.set_defaults(fn=cmd_values)
    s = sub.add_parser('outputs', help='output pins'); s.add_argument('netlist', nargs='?')
    s.set_defaults(fn=cmd_outputs)
    s = sub.add_parser('stim', help='simulator: input stimulus')
    s.add_argument('pin', type=int); s.add_argument('hz', type=float, nargs='?')
    s.add_argument('--level', type=int, choices=[0, 1]); s.set_defaults(fn=cmd_stim)
    for name in ('status', 'info'):
        s = sub.add_parser(name); s.set_defaults(fn=cmd_status if name == 'status' else cmd_info)
    for name in ('commit', 'copy', 'sync', 'clear', 'reset', 'update'):
        s = sub.add_parser(name); s.set_defaults(fn=cmd_simple)
    s = sub.add_parser('read', help='raw register read'); s.add_argument('addr'); s.add_argument('n', type=int, nargs='?', default=1)
    s.set_defaults(fn=cmd_read)
    s = sub.add_parser('write', help='raw register write'); s.add_argument('addr'); s.add_argument('words', nargs='+')
    s.set_defaults(fn=cmd_write)
    s = sub.add_parser('check-rtl', help='compare the Python model with the GHDL RTL (needs ghdl, Linux/WSL)')
    s.add_argument('netlist', nargs='?')
    s.add_argument('--stim', nargs='*', metavar='PIN=HZ|L0|L1',
                   help='input stimulus; frequencies must be f_core / a whole number')
    s.add_argument('--random', type=int, metavar='N', help='also check N random netlists')
    s.set_defaults(fn=cmd_check_rtl)
    a = ap.parse_args(argv)
    try:
        a.fn(a)
    except (NetlistError, DeviceError, TransportError, OSError, ValueError) as e:
        sys.exit(f'fmtool: {e}')


if __name__ == '__main__':
    main()
