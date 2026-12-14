"""Netlist files and the compiler that turns a netlist into chip register writes.

A netlist is JSON:

{
  "name": "sum and inverse",
  "profile": "a7",                         # optional; --profile on the command line wins
  "inputs":  {"a": 0, "b": 1, "sel": 2},   # name -> input pin (0-based); or {"pin": 0, "gate": 1}
  "constants": {"C1": 1000.0},             # Hz; or {"step": 123456} for an exact 48-bit step
  "fas": [
    {"name": "s",   "in": ["a", "b"]},             # ADD (default)
    {"name": "inv", "in": ["s"], "sub": "hi"},     # SUB: max(0, K - sum)
    {"name": "x",   "in": ["a", "a", "a"], "sub": "sel"}   # ADD/SUB steered by the level of input sel
  ],
  "outputs": {"0": "inv", "1": "a", "2": {"src": "x", "sync": true}},   # output pin (0-based) -> source
  "gates_s": [0.0005, 0.00005, 0.000005, 0.005],  # gate classes 0-3, seconds (default shown)
  "timeout_s": 2.0, "k": 4,                # global timeout (0 = off) and adaptive timeout factor 2/4/8
  "free_running": false, "allow_loops": false, "chip_number": 0
}

Source names: input names, FA names, "lo" / "hi" (constant low / high), "C1".."C8", "in<N>" (input pin N
without a name). An FA has at most 63 inputs; repeating a name multiplies (3 x a). "sub" names the ADD/SUB
source: its level selects SUB (level high) or ADD; "add" and "sub" are shorthands for "lo" and "hi".

The compiler orders the FAs by dependency level (the chip's loop check requires that an FA only reads
lower ids), builds the schedule and level ends, and returns the register writes in the order the chip
needs them.
"""
import json
from dataclasses import dataclass, field
from . import regmap as R
from .profile import (get_profile, IN_BASE, C_BASE, N_CONST_F, SRC_CONST_LO, SRC_CONST_HI, LIST_LEN)

DEFAULT_GATES_S = [0.0005, 0.00005, 0.000005, 0.005]


class NetlistError(ValueError):
    pass


@dataclass
class FA:
    name: str
    ins: list
    sub: str = 'lo'


@dataclass
class Netlist:
    name: str = 'netlist'
    profile: str = None
    inputs: dict = field(default_factory=dict)        # name -> pin
    input_gate: dict = field(default_factory=dict)    # name -> gate class
    constants: dict = field(default_factory=dict)     # 'C1' -> ('hz', value) or ('step', value)
    fas: list = field(default_factory=list)
    outputs: dict = field(default_factory=dict)       # pin -> (src, sync, enable)
    gates_s: list = field(default_factory=lambda: list(DEFAULT_GATES_S))
    timeout_s: float = 2.0
    k: int = 4
    free_running: bool = False
    allow_loops: bool = False
    chip_number: int = 0

    # ---------- JSON ----------
    @classmethod
    def from_dict(cls, d):
        n = cls(name=d.get('name', 'netlist'), profile=d.get('profile'))
        for name, v in d.get('inputs', {}).items():
            if isinstance(v, dict):
                n.inputs[name] = int(v['pin'])
                if 'gate' in v:
                    n.input_gate[name] = int(v['gate'])
            else:
                n.inputs[name] = int(v)
        for cname, v in d.get('constants', {}).items():
            cname = cname.upper()
            if isinstance(v, dict) and 'step' in v:
                n.constants[cname] = ('step', int(v['step']))
            elif isinstance(v, dict):
                n.constants[cname] = ('hz', v['hz'])
            else:
                n.constants[cname] = ('hz', v)
        for f in d.get('fas', []):
            n.fas.append(FA(f['name'], list(f.get('in', [])), f.get('sub', 'lo')))
        for pin, v in d.get('outputs', {}).items():
            if isinstance(v, dict):
                n.outputs[int(pin)] = (v['src'], bool(v.get('sync', False)), bool(v.get('enable', True)))
            else:
                n.outputs[int(pin)] = (v, False, True)
        n.gates_s = list(d.get('gates_s', DEFAULT_GATES_S))
        n.timeout_s = float(d.get('timeout_s', 2.0))
        n.k = int(d.get('k', 4))
        n.free_running = bool(d.get('free_running', False))
        n.allow_loops = bool(d.get('allow_loops', False))
        n.chip_number = int(d.get('chip_number', 0))
        return n

    @classmethod
    def load(cls, path):
        with open(path) as f:
            return cls.from_dict(json.load(f))

    def to_dict(self):
        d = {'name': self.name}
        if self.profile:
            d['profile'] = self.profile
        d['inputs'] = {k: ({'pin': v, 'gate': self.input_gate[k]} if k in self.input_gate else v)
                       for k, v in self.inputs.items()}
        if self.constants:
            d['constants'] = {k: (v[1] if v[0] == 'hz' else {'step': v[1]}) for k, v in self.constants.items()}
        d['fas'] = []
        for f in self.fas:
            e = {'name': f.name, 'in': list(f.ins)}
            if f.sub not in ('lo', 'add'):
                e['sub'] = f.sub
            d['fas'].append(e)
        d['outputs'] = {}
        for pin, (src, sync, en) in sorted(self.outputs.items()):
            d['outputs'][str(pin)] = src if (not sync and en) else {'src': src, 'sync': sync, 'enable': en}
        if self.gates_s != DEFAULT_GATES_S:
            d['gates_s'] = self.gates_s
        d['timeout_s'] = self.timeout_s
        d['k'] = self.k
        if self.free_running:
            d['free_running'] = True
        if self.allow_loops:
            d['allow_loops'] = True
        if self.chip_number:
            d['chip_number'] = self.chip_number
        return d

    def save(self, path):
        with open(path, 'w') as f:
            json.dump(self.to_dict(), f, indent=1)
            f.write('\n')

    def compile(self, profile=None):
        return compile_netlist(self, profile)


@dataclass
class Compiled:
    netlist: Netlist
    profile: object
    fa_id: dict             # FA name -> id (calculation order)
    level: dict             # FA name -> level
    nlev: int
    src_addr: dict          # every name -> source address
    writes: list            # [(word address, [words])]
    lists: dict             # FA id -> (addsub address, [source addresses])
    outcfg: list            # per output pin
    incfg: list             # per input pin

    def addr(self, name):
        return self.src_addr[name]

    def summary(self):
        p = self.profile
        n_entries = sum(len(v[1]) for v in self.lists.values())
        return (f"{self.netlist.name}: {len(self.fa_id)} FAs in {self.nlev} levels, {n_entries} list entries, "
                f"{sum(1 for w in self.outcfg if w)} outputs; profile {p.name} "
                f"({p.n_in} in / {p.n_out} out / {p.m} FAs, core {p.f_core / 1e6:g} MHz)")


def _resolve(name, nl, p, fa_names):
    """Source name -> ('addr', address) or ('fa', name)."""
    if name in fa_names:
        return ('fa', name)
    if name in nl.inputs:
        pin = nl.inputs[name]
        if not 0 <= pin < p.n_in:
            raise NetlistError(f"input {name!r}: pin {pin} outside 0..{p.n_in - 1} for profile {p.name}")
        return ('addr', IN_BASE + pin)
    low = name.lower()
    if low in ('lo', 'add', 'low', '0'):
        return ('addr', SRC_CONST_LO)
    if low in ('hi', 'sub', 'high', '1'):
        return ('addr', SRC_CONST_HI)
    if low.startswith('c') and low[1:].isdigit() and 1 <= int(low[1:]) <= N_CONST_F:
        return ('addr', C_BASE + int(low[1:]) - 1)
    if low.startswith('in') and low[2:].isdigit():
        pin = int(low[2:])
        if not 0 <= pin < p.n_in:
            raise NetlistError(f"{name}: pin outside 0..{p.n_in - 1}")
        return ('addr', IN_BASE + pin)
    raise NetlistError(f"unknown source {name!r}")


def compile_netlist(nl, profile=None):
    p = get_profile(profile or nl.profile or 'a7')
    names = [f.name for f in nl.fas]
    if len(set(names)) != len(names):
        raise NetlistError('FA names must be unique')
    clash = set(names) & set(nl.inputs)
    if clash:
        raise NetlistError(f"names used for both an input and an FA: {sorted(clash)}")
    if len(nl.fas) > p.m:
        raise NetlistError(f"{len(nl.fas)} FAs, profile {p.name} has {p.m}")
    fa_names = set(names)
    decl = {f.name: i for i, f in enumerate(nl.fas)}
    deps = {}
    for f in nl.fas:
        if len(f.ins) > LIST_LEN - 1:
            raise NetlistError(f"FA {f.name}: {len(f.ins)} inputs, at most {LIST_LEN - 1}")
        d = set()
        for s in list(f.ins) + [f.sub]:
            kind, v = _resolve(s, nl, p, fa_names)
            if kind == 'fa':
                d.add(v)
        deps[f.name] = d

    # dependency levels (longest path); loops are an error unless allowed
    level, state = {}, {}

    def visit(n, stack):
        if n in level:
            return level[n]
        if state.get(n) == 1:
            if not nl.allow_loops:
                raise NetlistError('loop in the netlist: ' + ' -> '.join(stack + [n]) +
                                   ' (set "allow_loops": true for intentional feedback)')
            return None
        state[n] = 1
        lv = 0
        for d in deps[n]:
            if nl.allow_loops and decl[d] >= decl[n]:
                continue                       # back edge: reads the previous pass's value
            l2 = visit(d, stack + [n])
            if l2 is not None:
                lv = max(lv, l2 + 1)
        state[n] = 2
        level[n] = lv
        return lv

    for f in nl.fas:
        visit(f.name, [])
    nlev = (max(level.values()) + 1) if level else 0
    if nlev > p.n_lev:
        raise NetlistError(f"{nlev} levels, profile {p.name} has {p.n_lev}")
    order = sorted(names, key=lambda n: (level[n], decl[n]))
    fa_id = {n: i for i, n in enumerate(order)}

    src_addr = {}

    def addr_of(s):
        kind, v = _resolve(s, nl, p, fa_names)
        return p.fa_base + fa_id[v] if kind == 'fa' else v

    for n in order:
        src_addr[n] = p.fa_base + fa_id[n]
    for n, pin in nl.inputs.items():
        src_addr[n] = IN_BASE + pin

    lists = {}
    level_used = set()
    for n in order:
        f = nl.fas[decl[n]]
        asrc = addr_of(f.sub)
        if IN_BASE <= asrc < p.imp_base:
            level_used.add(asrc - IN_BASE)
        lists[fa_id[n]] = (asrc, [addr_of(s) for s in f.ins])

    outcfg = [0] * p.n_out
    for pin, (src, sync, en) in nl.outputs.items():
        if not 0 <= pin < p.n_out:
            raise NetlistError(f"output pin {pin} outside 0..{p.n_out - 1} for profile {p.name}")
        outcfg[pin] = (addr_of(src) & R.OUT_SRC_MASK) | (R.OUT_ENABLE if en else 0) | (R.OUT_FOLLOW_SYNC if sync else 0)
        src_addr.setdefault(src, addr_of(src))

    incfg = [0] * p.n_in
    for name, pin in nl.inputs.items():
        g = nl.input_gate.get(name, 0)
        if not 0 <= g <= 3:
            raise NetlistError(f"input {name}: gate class {g} outside 0..3")
        incfg[pin] = g
    for pin in level_used:
        incfg[pin] |= R.IN_LEVEL_USED

    if nl.k not in (2, 4, 8):
        raise NetlistError('k must be 2, 4 or 8')
    cvals = [0] * N_CONST_F
    for cname, (kind, v) in nl.constants.items():
        if not (cname.startswith('C') and cname[1:].isdigit() and 1 <= int(cname[1:]) <= N_CONST_F):
            raise NetlistError(f"unknown constant {cname}")
        cvals[int(cname[1:]) - 1] = int(v) if kind == 'step' else p.hz_to_step(v)
        if not 0 <= cvals[int(cname[1:]) - 1] < (1 << 48):
            raise NetlistError(f"{cname} out of 48-bit range")

    mode = (R.MODE_FREE_RUN if nl.free_running else 0) | (R.MODE_ALLOW_LOOPS if nl.allow_loops else 0)
    gates = [int(round(s * p.f_core)) for s in (list(nl.gates_s) + DEFAULT_GATES_S)[:4]]
    tmo = int(round(nl.timeout_s * p.f_core))
    if tmo >= 1 << 32:
        raise NetlistError('timeout too long for the 32-bit register')

    writes = [
        (R.A_CHIP, [nl.chip_number & 0x3FF]),
        (R.A_TIMEOUT, [tmo]),
        (R.A_KSHIFT, [{2: 1, 4: 2, 8: 3}[nl.k]]),
        (R.A_MODE, [mode]),
        (R.A_GATE, gates),
        (R.A_C, [w for c in cvals for w in (c & 0xFFFFFFFF, c >> 32)]),
        (R.A_INCFG, incfg),
        (R.A_OUTCFG, outcfg),
    ]
    if nlev:
        levend = [sum(1 for n in order if level[n] <= L) for L in range(nlev)]
        writes.append((R.A_LEVEND, levend))
        writes.append((R.A_SCHED, list(range(len(order)))))
        for i in range(len(order)):
            asrc, srcs = lists[i]
            writes.append((R.A_LIST + i * LIST_LEN, [R.list_header(len(srcs), asrc)] + srcs))
    writes.append((R.A_NLEV, [nlev]))
    return Compiled(nl, p, fa_id, level, nlev, src_addr, writes, lists, outcfg, incfg)
