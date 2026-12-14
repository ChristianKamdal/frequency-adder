"""Frequency matrix test board: Artix-7 35T (FTG256).

One description of the whole circuit. gen_sch.py, gen_pcb.py, gen_bom.py and gen_xdc.py
all read it, so the schematic, the PCB, the BOM and the pin constraints cannot drift apart.

Coordinates are mm on a 140 x 120 mm board, origin top-left, y down.
"""
import math, re, kilib

BOARD_W, BOARD_H = 140.0, 128.0
FPGA_XY = (70.0, 56.0)

PARTS = []          # list of dicts
_refcount = {}


def ref(prefix):
    _refcount[prefix] = _refcount.get(prefix, 0) + 1
    return f"{prefix}{_refcount[prefix]}"


def part(prefix, lib, sym, value, fp, conns, mpn='', mfr='', desc='', price=None,
         pos=None, rot=0, side='F', dnp=False, group=''):
    """conns: dict pin_number -> net name (None/'' = unconnected)"""
    r = ref(prefix)
    PARTS.append(dict(ref=r, lib=lib, sym=sym, value=value, fp=fp, conns=dict(conns), mpn=mpn,
                      mfr=mfr, desc=desc, price=price, pos=pos, rot=rot, side=side, dnp=dnp,
                      group=group))
    return r


# ---- passive helpers -------------------------------------------------------------------
FP_R0402 = 'Resistor_SMD:R_0402_1005Metric'
FP_C0402 = 'Capacitor_SMD:C_0402_1005Metric'
FP_C0603 = 'Capacitor_SMD:C_0603_1608Metric'
FP_C0805 = 'Capacitor_SMD:C_0805_2012Metric'
FP_C1210 = 'Capacitor_SMD:C_1210_3225Metric'
FP_RN = 'Resistor_SMD:R_Array_Convex_4x0603'

CAP_MPN = {  # value -> (footprint, mpn, mfr, desc, est. price USD)
    '100n': (FP_C0402, 'GRM155R71C104KA88D', 'Murata', '100 nF 16 V X7R 0402', 0.01),
    '470n': (FP_C0402, 'GRM155R61A474KE15D', 'Murata', '470 nF 10 V X5R 0402', 0.02),
    '4.7u': (FP_C0603, 'GRM188R61A475KE15D', 'Murata', '4.7 uF 10 V X5R 0603', 0.03),
    '10u':  (FP_C0805, 'GRM21BR61C106KE15L', 'Murata', '10 uF 16 V X5R 0805', 0.05),
    '22u':  (FP_C0805, 'GRM21BR61A226ME44L', 'Murata', '22 uF 10 V X5R 0805', 0.08),
    '47u':  (FP_C1210, 'GRM32ER61A476KE20L', 'Murata', '47 uF 10 V X5R 1210', 0.25),
    '100u': (FP_C1210, 'GRM32ER60J107ME20L', 'Murata', '100 uF 6.3 V X5R 1210', 0.40),
    '27p':  (FP_C0402, 'GRM1555C1H270JA01D', 'Murata', '27 pF 50 V C0G 0402', 0.01),
    '3.3n': (FP_C0402, 'GRM155R71H332KA01D', 'Murata', '3.3 nF 50 V X7R 0402', 0.01),
}


def C(value, a, b='GND', pos=None, side='F', group=''):
    fp, mpn, mfr, desc, pr = CAP_MPN[value]
    return part('C', 'Device', 'C_Small', value, fp, {'1': a, '2': b}, mpn, mfr, desc, pr, pos,
                side=side, group=group)


def yageo_code(value):
    v = value.strip()
    if v[-1] in 'kK':
        n = v[:-1]
        return n.replace('.', 'K') if '.' in n else n + 'K'
    return v.replace('.', 'R') if '.' in v else v + 'R'


def R(value, a, b, pos=None, side='F', group='', tol='1%'):
    return part('R', 'Device', 'R_Small', value, FP_R0402, {'1': a, '2': b},
                f'RC0402FR-07{yageo_code(value)}L', 'Yageo', f'{value} {tol} 0402', 0.01, pos, side=side, group=group)


def RN(value, pairs, pos=None, rot=0, group=''):
    """4-resistor array. pairs: list of 4 (a, b); R_k between pin k and pin 9-k."""
    conns = {}
    for k, (a, b) in enumerate(pairs, start=1):
        conns[str(k)] = a
        conns[str(9 - k)] = b
    mpn = {'100': 'YC164-JR-07100RL', '100k': 'YC164-JR-07100KL', '33': 'YC164-JR-0733RL',
           '10k': 'YC164-JR-0710KL'}[value]
    return part('RN', 'Device', 'R_Pack04', value, FP_RN, conns, mpn, 'Yageo',
                f'4 x {value} array, convex 0603', 0.03, pos, rot, group=group)


def FB(a, b, pos=None, group=''):
    return part('FB', 'Device', 'FerriteBead_Small', '220R@100MHz', 'Inductor_SMD:L_0603_1608Metric',
                {'1': a, '2': b}, 'BLM18PG221SN1D', 'Murata', 'ferrite bead 220 R @ 100 MHz, 1.4 A, 0603',
                0.03, pos, group=group)


def LED(net_a, color, pos=None, group=''):
    """LED from net_a through 1k to GND."""
    k = f'LEDK_{_refcount.get("D", 0) + 1}'
    d = part('D', 'Device', 'LED_Small', color, 'LED_SMD:LED_0603_1608Metric', {'1': k, '2': net_a},
             {'green': '150060GS75000', 'red': '150060RS75000', 'yellow': '150060YS75000',
              'blue': '150060BS75000'}[color], 'Wurth', f'LED {color} 0603', 0.10, pos, group=group)
    R('1k', k, 'GND', pos=(pos[0], pos[1] + 1.6) if pos else None, group=group)
    return d


# ---- FPGA pins ------------------------------------------------------------------------
FPGA_PINS = {p['num']: p['name'] for p in kilib.pins('FPGA_Xilinx_Artix7', 'XC7A35T-FTG256')}
ROWS = 'ABCDEFGHJKLMNPRT'


def ball_xy(ball):
    m = re.match(r'([A-Z])(\d+)', ball)
    r, c = ROWS.index(m.group(1)), int(m.group(2)) - 1
    return FPGA_XY[0] + (c - 7.5) * 1.0, FPGA_XY[1] + (r - 7.5) * 1.0


def bank_ios(bank):
    return [b for b, n in FPGA_PINS.items() if n.startswith('IO_') and n.endswith(f'_{bank}')]


fpga = {}          # ball -> net
used = set()


def fix(ball, net):
    assert ball not in used, ball
    fpga[ball] = net
    used.add(ball)


def assign_near(nets_targets, bank_list):
    """Greedy: each (net, (x, y)) gets the free I/O ball of the given banks closest to its target."""
    free = [b for bank in bank_list for b in bank_ios(bank) if b not in used]
    for net, (tx, ty) in nets_targets:
        best = min(free, key=lambda b: (ball_xy(b)[0] - tx) ** 2 + (ball_xy(b)[1] - ty) ** 2)
        free.remove(best)
        fix(best, net)


# Configuration (bank 0 dedicated pins and bank 14 dual-purpose SPI pins)
for b, n in FPGA_PINS.items():
    if n.startswith('VCCINT') or n.startswith('VCCBRAM'):
        fpga[b] = '+1V0'
    elif n.startswith('VCCAUX'):
        fpga[b] = '+1V8'
    elif n.startswith('VCCADC'):
        fpga[b] = '+1V8_ADC'
    elif n.startswith('VCCO'):
        fpga[b] = '+3V3'
    elif n in ('GND', 'GNDADC_0', 'GNDADC') or n.startswith('GND'):
        fpga[b] = 'GND'
    elif n in ('VCCBATT_0', 'DXP_0', 'DXN_0', 'VP_0', 'VN_0', 'VREFP_0', 'VREFN_0'):
        fpga[b] = 'GND'      # unused: battery key, temperature diode, XADC (internal reference)
    elif n == 'CFGBVS_0':
        fpga[b] = '+3V3'     # bank 0 / 14 configuration at 3.3 V
named = {'CCLK_0': 'CFG_CCLK', 'DONE_0': 'CFG_DONE', 'INIT_B_0': 'CFG_INIT_B', 'PROGRAM_B_0': 'CFG_PROGRAM_B',
         'M0_0': 'CFG_M0', 'M1_0': 'CFG_M1', 'M2_0': 'CFG_M2', 'TCK_0': 'JTAG_TCK', 'TMS_0': 'JTAG_TMS',
         'TDI_0': 'JTAG_TDI', 'TDO_0': 'JTAG_TDO'}
for b, n in FPGA_PINS.items():
    if n in named:
        fpga[b] = named[n]
    for key, net in [('_D00_MOSI_14', 'CFG_D0'), ('_D01_DIN_14', 'CFG_D1'), ('_D02_14', 'CFG_D2'),
                     ('_D03_14', 'CFG_D3'), ('_FCS_B_14', 'CFG_FCS_B'), ('_PUDC_B_14', 'CFG_PUDC_B')]:
        if n.endswith(key):
            fix(b, net)
for b, n in FPGA_PINS.items():
    if b not in fpga and not n.startswith('IO_'):
        raise SystemExit(f'unassigned special pin {b} {n}')

# Clocks: both on MRCC pins of bank 35 so one MMCM takes them as CLKIN1 / CLKIN2
for b, n in FPGA_PINS.items():
    if n == 'IO_L12P_T1_MRCC_35':
        fix(b, 'CLK_TCXO')
    if n == 'IO_L13P_T2_MRCC_35':
        fix(b, 'CLK_EXT')

# ---- placement anchors (centres) ----------------------------------------------------------
# Input groups: connector, buffer row. 16 inputs each.
IN_GROUPS = [
    # name, fin range, connector centre, connector rot, buffer row origin, direction of row, banks
    ('J_IN0', range(0, 16), (101.0, 6.5), 90, (72.0, 17.0), 'x', [15]),
    ('J_IN1', range(16, 32), (133.5, 41.0), 0, (121.0, 18.0), 'y', [15]),
    ('J_IN2', range(32, 48), (133.5, 95.5), 0, (121.0, 66.0), 'y', [15]),
    ('J_IN3', range(48, 64), (37.0, 6.5), 90, (16.0, 17.0), 'x', [35]),
]

# ---- power input ---------------------------------------------------------------------------
G = 'power'
part('J', 'Connector', 'USB_C_Receptacle_USB2.0_16P', 'USB-C',
     'Connector_USB:USB_C_Receptacle_GCT_USB4105-xx-A_16P_TopMnt_Horizontal',
     {'A1': 'GND', 'A12': 'GND', 'B1': 'GND', 'B12': 'GND', 'A4': 'VBUS', 'A9': 'VBUS', 'B4': 'VBUS',
      'B9': 'VBUS', 'A5': 'USB_CC1', 'B5': 'USB_CC2', 'A6': 'USB_DP', 'B6': 'USB_DP', 'A7': 'USB_DN',
      'B7': 'USB_DN', 'A8': '', 'B8': '', 'S1': 'GND'},
     'USB4105-GF-A', 'GCT', 'USB-C receptacle, USB 2.0, 5 V power + JTAG/SPI data', 0.80,
     pos=(78.0, 124.5), rot=0, group='usb')
R('5.1k', 'USB_CC1', 'GND', pos=(72.0, 110.0), group='usb')
R('5.1k', 'USB_CC2', 'GND', pos=(84.0, 110.0), group='usb')
part('J', 'Connector', 'Screw_Terminal_01x02', '5 V in', 'TerminalBlock_Phoenix:TerminalBlock_Phoenix_MKDS-1,5-2-5.08_1x02_P5.08mm_Horizontal',
     {'1': 'VEXT', '2': 'GND'}, '1729128', 'Phoenix Contact', 'screw terminal 2-pole 5.08 mm, external 5 V in', 0.90,
     pos=(12.0, 114.0), rot=0, group=G)
part('D', 'Device', 'D_Schottky', 'SS34', 'Diode_SMD:D_SMA', {'1': '5V_OR', '2': 'VBUS'}, 'SS34', 'onsemi',
     'Schottky 40 V 3 A SMA, USB VBUS OR-ing', 0.10, pos=(30.0, 114.0), rot=0, group=G)
part('D', 'Device', 'D_Schottky', 'SS34', 'Diode_SMD:D_SMA', {'1': '5V_OR', '2': 'VEXT'}, 'SS34', 'onsemi',
     'Schottky 40 V 3 A SMA, external 5 V OR-ing + reverse protection', 0.10, pos=(22.0, 108.0), rot=0, group=G)
part('F', 'Device', 'Polyfuse', '2 A', 'Fuse:Fuse_1812_4532Metric', {'1': '5V_OR', '2': '+5V'}, 'MF-MSMF200-2',
     'Bourns', 'PTC resettable fuse 2 A hold, 1812', 0.30, pos=(30.0, 104.0), group=G)
part('D', 'Device', 'D_TVS', 'SMF5.0CA', 'Diode_SMD:D_SOD-123F', {'1': '+5V', '2': 'GND'}, 'SMF5.0CA', 'Littelfuse',
     'TVS 5 V bidirectional, SOD-123F', 0.15, pos=(36.0, 108.0), group=G)
C('100u', '+5V', pos=(40.0, 113.0), group=G)
C('10u', '+5V', pos=(40.0, 109.0), group=G)

# ---- regulators: 1V0 -> 1V8 -> 3V3, chained by power-good (Xilinx order VCCINT, VCCAUX, VCCO) ----
REG = [  # name, out net, R top, R bot, EN net, PG net, x
    ('1V0', '+1V0', '24.9k', '100k', 'EN_1V0', 'EN_1V8', 42.0),
    ('1V8', '+1V8', '150k', '120k', 'EN_1V8', 'EN_3V3', 56.0),
    ('3V3', '+3V3', '316k', '100k', 'EN_3V3', 'PG_3V3', 28.0),
]
for name, out, rt, rb, en, pg, x in REG:
    y = 92.0
    G = 'reg' + name
    sw, fb, ss = f'SW_{name}', f'FB_{name}', f'SS_{name}'
    part('U', 'Regulator_Switching', 'TPS62130', 'TPS62130RGTR',
         'Package_DFN_QFN:VQFN-16-1EP_3x3mm_P0.5mm_EP1.68x1.68mm_ThermalVias',
         {'1': sw, '2': sw, '3': sw, '10': '+5V', '11': '+5V', '12': '+5V', '13': en, '14': out,
          '15': 'GND', '16': 'GND', '17': 'GND', '6': 'GND', '4': pg, '5': fb, '7': 'GND', '8': 'GND', '9': ss},
         'TPS62130RGTR', 'Texas Instruments', f'3 A buck 3-17 V in, {out} rail', 1.34, pos=(x, y), group=G)
    part('L', 'Device', 'L_Small', '2.2u', 'Inductor_SMD:L_Coilcraft_XAL4020-XXX', {'1': sw, '2': out},
         'XAL4020-222MEC', 'Coilcraft', '2.2 uH 5.5 A shielded 4x4 mm', 1.20, pos=(x, y + 5.5), group=G)
    C('10u', '+5V', pos=(x - 3.5, y - 2.0), group=G)
    C('100n', '+5V', pos=(x - 3.5, y + 0.5), group=G)
    C('22u', out, pos=(x + 5.0, y + 4.5), group=G)
    C('22u', out, pos=(x + 5.0, y + 7.5), group=G)
    R(rt, out, fb, pos=(x + 4.5, y - 2.5), group=G)
    R(rb, fb, 'GND', pos=(x + 4.5, y - 1.0), group=G)
    C('3.3n', ss, pos=(x - 3.5, y + 2.5), group=G)
    if name == '1V0':
        R('100k', '+5V', en, pos=(x - 2.0, y - 4.5), group=G)
        C('100n', en, pos=(x - 0.5, y - 4.5), group=G)
    R('100k', '+5V' if pg != 'PG_3V3' else '+3V3', pg, pos=(x + 1.5, y - 4.5), group=G)
LED('+3V3', 'green', pos=(44.0, 108.0), group='power')                # power indicator

# ---- FPGA ---------------------------------------------------------------------------------
# input buffers / connectors (I/O nets assigned to balls further down)
for gname, rng, cpos, crot, borg, bdir, banks in IN_GROUPS:
    G = gname
    conn = {}
    for k in range(17):
        conn[str(2 * k + 2)] = 'GND'
    for k in range(17):
        conn[str(2 * k + 1)] = 'GND'
    for k, i in enumerate(rng):
        conn[str(2 * k + 1)] = f'FIN_C{i}'
    part('J', 'Connector_Generic', 'Conn_02x17_Odd_Even', f'fin {rng[0]}-{rng[-1]}',
         'Connector_IDC:IDC-Header_2x17_P2.54mm_Vertical', conn, '61203421621', 'Wurth',
         'IDC box header 2x17 2.54 mm: odd pins = inputs, even pins and 33/34 = GND', 0.90,
         pos=cpos, rot=crot, group=G)
    # 3 x 74LVC14 (18 Schmitt inverters, 16 used), 4 x 100R series arrays, 4 x 100k pull-down arrays
    def at(k, off):
        return (borg[0] + k * 9.0, borg[1] + off) if bdir == 'x' else (borg[0] + off, borg[1] + k * 9.0)
    for a in range(4):
        idx = list(rng)[4 * a:4 * a + 4]
        RN('100', [(f'FIN_C{i}', f'FIN_B{i}') for i in idx], pos=at(a * 1.0, 0.0) if False else
           ((borg[0] + a * 10.0, borg[1]) if bdir == 'x' else (borg[0], borg[1] + a * 10.0)),
           rot=90 if bdir == 'x' else 0, group=G)
        RN('100k', [(f'FIN_B{i}', 'GND') for i in idx],
           pos=((borg[0] + a * 10.0 + 4.0, borg[1]) if bdir == 'x' else (borg[0], borg[1] + a * 10.0 + 4.0)),
           rot=90 if bdir == 'x' else 0, group=G)
    ins = list(rng) + [None, None]
    for u in range(3):
        conns = {'14': '+3V3', '7': 'GND'}
        for g, (pa, py) in enumerate([('1', '2'), ('3', '4'), ('5', '6'), ('9', '8'), ('11', '10'), ('13', '12')]):
            i = ins[u * 6 + g]
            conns[pa] = f'FIN_B{i}' if i is not None else 'GND'
            conns[py] = f'FIN_N{i}' if i is not None else ''
        bpos = (borg[0] + u * 13.0 + 3.0, borg[1] + 8.0) if bdir == 'x' else (borg[0] - 8.0, borg[1] + u * 13.0 + 3.0)
        part('U', '74xx', '74HC14', 'SN74LVC14APWR', 'Package_SO:TSSOP-14_4.4x5mm_P0.65mm', conns,
             'SN74LVC14APWR', 'Texas Instruments', 'hex Schmitt inverter, 5 V tolerant inputs, input buffer',
             0.25, pos=bpos, rot=90 if bdir == 'x' else 0, group=G)
        C('100n', '+3V3', pos=(bpos[0] + 3.5, bpos[1]) if bdir == 'x' else (bpos[0], bpos[1] + 3.8), group=G)

# outputs: 2 x 74LVC245 + 33R arrays -> 2x17 header on the left edge
G = 'J_OUT'
conn = {str(k): 'GND' for k in range(1, 35)}
for k in range(16):
    conn[str(2 * k + 1)] = f'FOUT_C{k}'
part('J', 'Connector_Generic', 'Conn_02x17_Odd_Even', 'fout 0-15', 'Connector_IDC:IDC-Header_2x17_P2.54mm_Vertical',
     conn, '61203421621', 'Wurth', 'IDC box header 2x17 2.54 mm: odd pins = outputs, even pins = GND', 0.90,
     pos=(6.5, 70.0), rot=0, group=G)
for u in range(2):
    conns = {'1': '+3V3', '10': 'GND', '19': 'FOUT_OE_N', '20': '+3V3'}
    for k in range(8):
        conns[str(2 + k)] = f'FOUT{8 * u + k}'
        conns[str(18 - k)] = f'FOUT_B{8 * u + k}'
    part('U', '74xx', '74HC245', 'SN74LVC245APWR', 'Package_SO:TSSOP-20_4.4x6.5mm_P0.65mm', conns, 'SN74LVC245APWR',
         'Texas Instruments', 'octal buffer, output driver, high-Z until FPGA enables', 0.30,
         pos=(24.0, 58.0 + u * 22.0), rot=0, group=G)
    C('100n', '+3V3', pos=(28.0, 54.0 + u * 22.0), group=G)
for a in range(4):
    RN('33', [(f'FOUT_B{4 * a + j}', f'FOUT_C{4 * a + j}') for j in range(4)], pos=(16.0, 55.0 + a * 10.0), rot=0, group=G)
R('10k', '+3V3', 'FOUT_OE_N', pos=(28.0, 68.0), group=G)

# reference clock: TCXO + external reference (SMA) with Schmitt buffer
G = 'clock'
part('X', 'Oscillator', 'ASE-xxxMHz', '20 MHz TCXO', 'Oscillator:Oscillator_SMD_Abracon_ASE-4Pin_3.2x2.5mm',
     {'1': '+3V3_OSC', '2': 'GND', '3': 'TCXO_OUT', '4': '+3V3_OSC'}, 'ECS-TXO-3225MV-200-TR', 'ECS',
     '20 MHz TCXO, HCMOS, +-2.5 ppm, 3.2x2.5 mm (pin 1 = enable, tied high)', 2.45, pos=(52.0, 44.0), group=G)
FB('+3V3', '+3V3_OSC', pos=(52.0, 40.0), group=G)
C('100n', '+3V3_OSC', pos=(55.5, 42.0), group=G)
C('10u', '+3V3_OSC', pos=(55.5, 39.5), group=G)
R('22', 'TCXO_OUT', 'CLK_TCXO', pos=(55.5, 46.0), group=G)
part('J', 'Connector', 'Conn_Coaxial', 'REF IN', 'Connector_Coaxial:SMA_Amphenol_132289_EdgeMount',
     {'1': 'REF_SMA', '2': 'GND'}, '132289', 'Amphenol RF', 'SMA edge-mount jack: external 10-50 MHz reference in', 3.50,
     pos=(-1.5, 36.0), rot=180, group=G)
R('49.9', 'REF_SMA', 'GND', pos=(8.0, 33.0), group=G)
C('100n', 'REF_SMA', 'REF_AC', pos=(8.0, 36.0), group=G)
R('10k', '+3V3', 'REF_AC', pos=(11.0, 33.5), group=G)
R('10k', 'REF_AC', 'GND', pos=(11.0, 38.5), group=G)
part('U', '74xGxx', '74LVC1G17', 'SN74LVC1G17DBVR', 'Package_TO_SOT_SMD:SOT-23-5',
     {'1': '', '2': 'REF_AC', '3': 'GND', '4': 'REF_SQ', '5': '+3V3'}, 'SN74LVC1G17DBVR', 'Texas Instruments',
     'Schmitt buffer, squares the external reference', 0.15, pos=(15.0, 36.0), group=G)
C('100n', '+3V3', pos=(15.0, 32.5), group=G)
R('22', 'REF_SQ', 'CLK_EXT', pos=(19.0, 36.0), group=G)

# configuration flash (Master SPI x4), mode pins, PROGRAM/INIT/DONE
G = 'config'
part('U', 'Memory_Flash', 'W25Q128JVS', 'MT25QL128ABA1ESE-0SIT', 'Package_SO:SOIC-8_5.23x5.23mm_P1.27mm',
     {'1': 'CFG_FCS_B', '2': 'CFG_D1', '3': 'CFG_D2', '4': 'GND', '5': 'CFG_D0', '6': 'CFG_CCLK', '7': 'CFG_D3',
      '8': '+3V3'}, 'MT25QL128ABA1ESE-0SIT', 'Micron',
     '128 Mbit quad SPI NOR, configuration flash (Vivado-supported); W25Q128JVSIQ fits the same footprint',
     1.90, pos=(84.0, 74.0), rot=0, group=G)
C('100n', '+3V3', pos=(88.0, 71.0), group=G)
for net, p in [('CFG_FCS_B', (80.0, 70.0)), ('CFG_D2', (80.0, 72.0)), ('CFG_D3', (80.0, 78.0))]:
    R('10k', '+3V3', net, pos=p, group=G)
R('1k', '+3V3', 'CFG_M0', pos=(62.0, 72.0), group=G)
R('1k', 'CFG_M1', 'GND', pos=(62.0, 74.0), group=G)
R('1k', 'CFG_M2', 'GND', pos=(62.0, 76.0), group=G)
R('1k', '+3V3', 'CFG_PUDC_B', pos=(76.0, 72.0), group=G)
R('4.7k', '+3V3', 'CFG_PROGRAM_B', pos=(66.0, 72.0), group=G)
R('4.7k', '+3V3', 'CFG_INIT_B', pos=(66.0, 74.0), group=G)
R('330', '+3V3', 'CFG_DONE', pos=(66.0, 76.0), group=G)
LED('CFG_DONE', 'blue', pos=(108.0, 119.5), group='ui')
part('SW', 'Switch', 'SW_Push', 'PROG', 'Button_Switch_SMD:SW_SPST_TL3342', {'1': 'CFG_PROGRAM_B', '2': 'GND'},
     'TL3342F160QG', 'E-Switch', 'push button: PROGRAM_B (reload from flash)', 0.35, pos=(107.6, 124.0), group='ui')

# FPGA power: decoupling (bottom side around the BGA), XADC supply filter
G = 'decoupling'
FB('+1V8', '+1V8_ADC', pos=(60.0, 70.0), group=G)
C('100n', '+1V8_ADC', pos=(60.0, 67.5), group=G)
DEC = [('+1V0', '100u', 1), ('+1V0', '4.7u', 3), ('+1V0', '470n', 6),
       ('+1V8', '47u', 1), ('+1V8', '4.7u', 2), ('+1V8', '470n', 4),
       ('+3V3', '100u', 1), ('+3V3', '47u', 2), ('+3V3', '4.7u', 5), ('+3V3', '470n', 10)]
dec_list = [(net, v) for net, v, n in DEC for _ in range(n)]
# ring on the bottom side, 3 mm outside the ball field
small = [d for d in dec_list if d[1] in ('470n', '4.7u')]
big = [d for d in dec_list if d[1] not in ('470n', '4.7u')]
n = len(small)
for k, (net, v) in enumerate(small):
    side_k = k % 4
    t = (k // 4) / max(1, (n + 3) // 4 - 1)
    off = -7.0 + 14.0 * t
    cx, cy = FPGA_XY
    p = [(cx + off, cy - 10.2), (cx + 10.2, cy + off), (cx - off, cy + 10.2), (cx - 10.2, cy - off)][side_k]
    C(v, net, pos=p, side='B', group=G)
for k, (net, v) in enumerate(big):
    cx, cy = FPGA_XY
    p = [(cx - 14.0, cy - 6.0), (cx - 14.0, cy + 0.0), (cx - 14.0, cy + 6.0), (cx + 14.0, cy - 6.0),
         (cx + 14.0, cy + 6.0), (cx, cy + 14.5)][k]
    C(v, net, pos=p, side='B', group=G)

# ---- USB: FT2232H (channel A = JTAG for Vivado, channel B = SPI to the frequency matrix) ----
G = 'usb'
FTX, FTY = 78.0, 100.0
ft = {'1': 'GND', '5': 'GND', '11': 'GND', '15': 'GND', '25': 'GND', '35': 'GND', '47': 'GND', '51': 'GND', '10': 'GND',
      '20': '+3V3', '31': '+3V3', '42': '+3V3', '56': '+3V3', '50': '+3V3', '49': 'FT_1V8', '12': 'FT_1V8',
      '37': 'FT_1V8', '64': 'FT_1V8', '4': 'FT_3V3A', '9': 'FT_3V3A', '6': 'FT_REF', '13': 'GND', '14': 'FT_RESET_N',
      '2': 'FT_OSCI', '3': 'FT_OSCO', '7': 'USB_DN', '8': 'USB_DP', '61': 'FT_EEDATA', '62': 'FT_EECLK',
      '63': 'FT_EECS', '16': 'FT_TCK', '17': 'FT_TDI', '18': 'FT_TDO', '19': 'FT_TMS',
      '38': 'FT_SCLK', '39': 'FT_MOSI', '40': 'FT_MISO', '41': 'FT_CS_N', '43': 'FT_UPDATE', '44': 'FT_SYNC',
      '45': 'FT_IRQ', '46': 'FT_RST_N'}
for k in ['21', '22', '23', '24', '26', '27', '28', '29', '30', '32', '33', '34', '36', '48', '52', '53', '54', '55',
          '57', '58', '59', '60']:
    ft[k] = ''
part('U', 'Interface_USB', 'FT2232HL', 'FT2232HL-REEL', 'Package_QFP:LQFP-64_10x10mm_P0.5mm', ft, 'FT2232HL-REEL',
     'FTDI', 'USB 2.0 HS dual MPSSE: A = JTAG (Vivado program_ftdi), B = SPI host', 5.30, pos=(FTX, FTY), group=G)
part('Y', 'Device', 'Crystal_GND24', '12 MHz', 'Crystal:Crystal_SMD_3225-4Pin_3.2x2.5mm',
     {'1': 'FT_OSCI', '2': 'GND', '3': 'FT_OSCO', '4': 'GND'}, 'ABM8-12.000MHZ-B2-T', 'Abracon',
     '12 MHz crystal 18 pF, 3225', 0.40, pos=(FTX - 9.0, FTY + 6.0), group=G)
C('27p', 'FT_OSCI', pos=(FTX - 12.0, FTY + 4.5), group=G)
C('27p', 'FT_OSCO', pos=(FTX - 12.0, FTY + 7.5), group=G)
R('12k', 'FT_REF', 'GND', pos=(FTX - 8.0, FTY + 2.0), group=G)
R('10k', '+3V3', 'FT_RESET_N', pos=(FTX - 8.0, FTY - 2.0), group=G)
FB('+3V3', 'FT_3V3A', pos=(FTX - 10.0, FTY - 3.0), group=G)
C('4.7u', 'FT_3V3A', pos=(FTX - 13.0, FTY - 4.5), group=G)
C('100n', 'FT_3V3A', pos=(FTX - 13.0, FTY - 2.0), group=G)
C('100n', 'FT_3V3A', pos=(FTX - 13.0, FTY - 0.0), group=G)
C('4.7u', 'FT_1V8', pos=(FTX + 8.0, FTY + 6.5), group=G)
for k in range(3):
    C('100n', 'FT_1V8', pos=(FTX + 6.5 + 2.0 * k, FTY + 8.5), side='F', group=G)
C('4.7u', '+3V3', pos=(FTX + 8.0, FTY - 6.5), group=G)
for k in range(4):
    C('100n', '+3V3', pos=(FTX - 4.5 + 3.0 * k, FTY - 7.5), group=G)
part('U', 'Memory_EEPROM', '93AAxxB', '93LC56BT-I/OT', 'Package_TO_SOT_SMD:SOT-23-6',
     {'1': 'FT_EECS', '2': 'FT_EECLK', '3': 'FT_EEDATA', '4': 'FT_EEDO', '5': 'GND', '6': '', '7': '', '8': '+3V3'},
     '93LC56BT-I/SN', 'Microchip', '2 kbit Microwire EEPROM (FT2232H config, written by program_ftdi), SOIC-8',
     0.30, pos=(FTX + 12.5, FTY + 5.5), group=G)
PARTS[-1]['fp'] = 'Package_SO:SOIC-8_3.9x4.9mm_P1.27mm'
PARTS[-1]['value'] = '93LC56BT-I/SN'
C('100n', '+3V3', pos=(FTX + 12.5, FTY + 10.0), group=G)
R('2.2k', 'FT_EEDO', 'FT_EEDATA', pos=(FTX + 11.0, FTY - 1.0), group=G)
R('10k', '+3V3', 'FT_EECS', pos=(FTX + 11.0, FTY - 3.0), group=G)
R('10k', '+3V3', 'FT_EECLK', pos=(FTX + 11.0, FTY - 5.0), group=G)
R('10k', '+3V3', 'FT_EEDATA', pos=(FTX + 11.0, FTY + 1.0), group=G)
part('U', 'Power_Protection', 'USBLC6-2SC6', 'USBLC6-2SC6', 'Package_TO_SOT_SMD:SOT-23-6',
     {'1': 'USB_DP', '6': 'USB_DP', '3': 'USB_DN', '4': 'USB_DN', '2': 'GND', '5': 'VBUS'}, 'USBLC6-2SC6',
     'STMicroelectronics', 'USB ESD protection', 0.25, pos=(78.0, 109.5), group=G)
# series resistors FT2232H <-> FPGA / host signals
RN('33', [('FT_TCK', 'JTAG_TCK'), ('FT_TDI', 'JTAG_TDI'), ('JTAG_TDO', 'FT_TDO'), ('FT_TMS', 'JTAG_TMS')],
   pos=(FTX + 2.0, FTY - 11.5), rot=90, group=G)
RN('33', [('FT_SCLK', 'SPI_SCLK'), ('FT_MOSI', 'SPI_IO0'), ('SPI_IO1', 'FT_MISO'), ('FT_CS_N', 'SPI_CS_N')],
   pos=(FTX + 9.0, FTY - 11.5), rot=90, group=G)
RN('33', [('FT_UPDATE', 'FM_UPDATE'), ('FT_SYNC', 'FM_SYNC'), ('FM_IRQ', 'FT_IRQ'), ('FT_RST_N', 'FM_RST_N')],
   pos=(FTX + 16.0, FTY - 11.5), rot=90, group=G)

# JTAG header (Xilinx 2x7 2 mm) in parallel with channel A, for a Platform Cable
part('J', 'Connector_Generic', 'Conn_02x07_Odd_Even', 'JTAG', 'Connector_PinHeader_2.00mm:PinHeader_2x07_P2.00mm_Vertical',
     {'1': 'GND', '3': 'GND', '5': 'GND', '7': 'GND', '9': 'GND', '11': 'GND', '13': 'GND', '2': '+3V3',
      '4': 'JTAG_TMS', '6': 'JTAG_TCK', '8': 'JTAG_TDO', '10': 'JTAG_TDI', '12': '', '14': ''},
     '87831-1420', 'Molex', 'Xilinx 14-pin JTAG header 2 mm (optional; USB JTAG is on board)', 1.20,
     pos=(97.5, 104.0), rot=0, group='jtag')
# external SPI host header (when no USB host is used; do not drive both)
part('J', 'Connector_Generic', 'Conn_02x06_Odd_Even', 'SPI', 'Connector_PinHeader_2.54mm:PinHeader_2x06_P2.54mm_Vertical',
     {'1': 'SPI_SCLK', '2': 'GND', '3': 'SPI_CS_N', '4': 'GND', '5': 'SPI_IO0', '6': 'SPI_IO1', '7': 'SPI_IO2',
      '8': 'SPI_IO3', '9': 'FM_UPDATE', '10': 'FM_SYNC', '11': 'FM_IRQ', '12': 'GND'},
     '61301221121', 'Wurth', 'pin header 2x6: external SPI host (microcontroller) alternative to USB', 0.40,
     pos=(104.5, 104.0), rot=0, group='spi')
R('10k', '+3V3', 'SPI_IO2', pos=(98.0, 88.0), group='spi')
R('10k', '+3V3', 'SPI_IO3', pos=(98.0, 90.0), group='spi')
R('10k', '+3V3', 'SPI_CS_N', pos=(98.0, 92.0), group='spi')
R('10k', 'FM_UPDATE', 'GND', pos=(101.0, 88.0), group='spi')
R('10k', 'FM_SYNC', 'GND', pos=(101.0, 90.0), group='spi')
R('10k', '+3V3', 'FM_RST_N', pos=(101.0, 92.0), group='spi')

# user interface: reset button, DIP switch, LEDs
G = 'ui'
part('SW', 'Switch', 'SW_Push', 'RESET', 'Button_Switch_SMD:SW_SPST_TL3342', {'1': 'BTN_RST_N', '2': 'GND'},
     'TL3342F160QG', 'E-Switch', 'push button: frequency-matrix reset', 0.35, pos=(116.5, 124.0), group=G)
R('10k', '+3V3', 'BTN_RST_N', pos=(121.0, 118.0), group=G)
C('100n', 'BTN_RST_N', pos=(123.0, 118.0), group=G)
part('SW', 'Switch', 'SW_DIP_x04', 'DIP4', 'Button_Switch_SMD:SW_DIP_SPSTx04_Slide_6.7x11.72mm_W8.61mm_P2.54mm_LowProfile',
     {'1': 'DIP0', '2': 'DIP1', '3': 'DIP2', '4': 'DIP3', '5': 'GND', '6': 'GND', '7': 'GND', '8': 'GND'},
     'CVS-04TB', 'Nidec Copal', '4-way DIP switch: DIP0 = reference select (on = external), DIP1-3 user',
     0.90, pos=(116.0, 107.0), rot=90, group=G)
RN('10k', [('+3V3', 'DIP0'), ('+3V3', 'DIP1'), ('+3V3', 'DIP2'), ('+3V3', 'DIP3')], pos=(116.0, 101.0), rot=90, group=G)
LEDS = ['LED_LOCK', 'LED_IRQ', 'LED_U0', 'LED_U1', 'LED_U2', 'LED_U3']
for k, (net, col) in enumerate(zip(LEDS, ['green', 'red', 'yellow', 'yellow', 'yellow', 'yellow'])):
    LED(net, col, pos=(88.0 + 3.2 * k, 119.5), group=G)

# mounting holes
for x, y in [(3.5, 3.5), (136.5, 3.5), (3.5, 124.5), (124.5, 124.5)]:
    part('H', 'Mechanical', 'MountingHole_Pad', 'M3', 'MountingHole:MountingHole_3.2mm_M3_Pad_Via', {'1': 'GND'},
         '', '', 'M3 mounting hole, plated, GND', 0.0, pos=(x, y), group='mech')

# ---- I/O ball assignment (nearest free ball to each signal's buffer) ------------------------
def part_pos(r):
    return next(p['pos'] for p in PARTS if p['ref'] == r)


# inputs: target = the inverter that drives FIN_N<i>
for gname, rng, *_ , banks in IN_GROUPS:
    targets = []
    for i in rng:
        p = next(p for p in PARTS if f'FIN_N{i}' in p['conns'].values())
        targets.append((f'FIN_N{i}', p['pos']))
    assign_near(targets, banks)
assign_near([(f'FOUT{k}', part_pos(next(p['ref'] for p in PARTS if f'FOUT{k}' in p['conns'].values()
                                         and p['sym'] == '74HC245'))) for k in range(16)]
            + [('FOUT_OE_N', (24.0, 69.0))], [34])
assign_near([(n, (78.0, 88.0)) for n in ['SPI_SCLK', 'SPI_CS_N', 'SPI_IO0', 'SPI_IO1', 'SPI_IO2', 'SPI_IO3',
                                          'FM_UPDATE', 'FM_SYNC', 'FM_IRQ', 'FM_RST_N']]
            + [('BTN_RST_N', (121.0, 118.0))] + [(f'DIP{k}', (116.0, 101.0)) for k in range(4)]
            + [(n, (95.0, 110.0)) for n in LEDS], [14])

# remaining I/O balls: not connected
for b, n in FPGA_PINS.items():
    fpga.setdefault(b, '')
part('U', 'FPGA_Xilinx_Artix7', 'XC7A35T-FTG256', 'XC7A35T-1FTG256C', 'Package_BGA:Xilinx_FTG256', fpga,
     'XC7A35T-1FTG256C', 'AMD (Xilinx)',
     'Artix-7 35T FPGA, 256-ball 1.0 mm BGA (pin-compatible: 15T/50T/75T/100T)', 46.30, pos=FPGA_XY, group='fpga')

# ---- PCB-only items (not in the schematic or the BOM) -------------------------------------------
# Fiducials for machine assembly (2026-12-13): 3 global per side in an asymmetric L, plus 2 local
# ones on the diagonal of the BGA. Positions are free spots found by a search over the placed board.
FIDUCIAL_FP = 'Fiducial:Fiducial_1mm_Mask2mm'
FIDUCIALS = [('F', (6.0, 9.0)), ('F', (131.0, 6.0)), ('F', (9.0, 122.0)),
             ('F', (59.0, 44.0)), ('F', (82.0, 66.5)),
             ('B', (6.0, 9.0)), ('B', (131.0, 6.0)), ('B', (9.0, 122.0))]

# BGA fan-out (dog-bone): every ball with a net gets a short F.Cu stub to a via at the centre of the
# four surrounding balls, on the side away from the package centre. Locked, so the router keeps them.
FANOUT_VIA = (0.5, 0.25)           # pad, finished drill (mm): 0.125 mm annular ring
FANOUT_STUB = {'power': 0.25, 'signal': 0.1}   # stub width (mm)

# USB 2.0 high-speed pair: 90 ohm differential, edge-coupled microstrip on F.Cu over the In1 GND plane.
# Width / gap from impedance.py for the stackup in FAB_NOTES; the fab tunes them (impedance.py).
USB_PAIR = {'nets': ('USB_DP', 'USB_DN'), 'width': 0.17, 'gap': 0.15}

# Net classes (track width, clearance, via pad, via drill), mm. One table for gen_pcb, gen_pro and route.py.
# Wide is 0.5 mm (not 0.8) so that it can enter the 0.5 mm pitch pins of the TPS62130 and the USB-C VBUS pins;
# 0.5 mm of 35 um copper carries ~1.5 A at 10 K rise (estimate), more than the board draws from 5 V.
NET_CLASSES = {
    'Default': dict(track=0.1, clearance=0.1, via=FANOUT_VIA[0], drill=FANOUT_VIA[1], nets=[]),
    'Power': dict(track=0.3, clearance=0.12, via=0.6, drill=0.3,
                  nets=['+3V3', '+1V0', '+1V8', '+3V3_OSC', '+1V8_ADC', 'FT_1V8', 'FT_3V3A', 'GND']),
    'Wide': dict(track=0.5, clearance=0.12, via=0.6, drill=0.3,
                 nets=['+5V', 'VBUS', 'VEXT', '5V_OR', 'SW_1V0', 'SW_1V8', 'SW_3V3']),
    'USB': dict(track=USB_PAIR['width'], clearance=0.15, via=FANOUT_VIA[0], drill=FANOUT_VIA[1],
                nets=list(USB_PAIR['nets']), diff_gap=USB_PAIR['gap']),
}


def net_class(net):
    for name, c in NET_CLASSES.items():
        if net in c['nets']:
            return name
    return 'Default'


# ---- checks ----------------------------------------------------------------------------------
def nets():
    m = {}
    for p in PARTS:
        for pin, n in p['conns'].items():
            if n:
                m.setdefault(n, []).append((p['ref'], pin))
    return m


if __name__ == '__main__':
    m = nets()
    single = sorted(n for n, l in m.items() if len(l) == 1)
    print(len(PARTS), 'parts,', len(m), 'nets')
    print('single-pin nets:', single)
    from collections import Counter
    print(Counter(FPGA_PINS[b].rsplit('_', 1)[-1] for b, n in fpga.items() if n and FPGA_PINS[b].startswith('IO_')))
