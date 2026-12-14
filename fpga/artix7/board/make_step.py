"""Export fm_a7_board.step (board + component bodies) for mechanical work.

The KiCad 7 3D library has no model for a few footprints used here. For those, a model with the same
body size is used instead (listed in SUBST), only in a temporary copy of the board: the board file is
not changed. Footprints with no model at all are left out and listed.

Usage: /usr/bin/python3 make_step.py [3d-model-dir]
   (default: $KICAD7_3DMODEL_DIR, else /usr/share/kicad/3dmodels)
"""
import os, re, subprocess, sys

MODELS = (sys.argv[1] if len(sys.argv) > 1 else
          os.environ.get('KICAD7_3DMODEL_DIR', '/usr/share/kicad/3dmodels')).rstrip('/')
SUBST = {  # missing model -> same-size stand-in
    'Package_BGA.3dshapes/Xilinx_FTG256':
        'Package_BGA.3dshapes/BGA-256_17.0x17.0mm_Layout16x16_P1.0mm_Ball0.5mm_Pad0.4mm_NSMD',
    'Package_DFN_QFN.3dshapes/VQFN-16-1EP_3x3mm_P0.5mm_EP1.68x1.68mm':
        'Package_DFN_QFN.3dshapes/QFN-16-1EP_3x3mm_P0.5mm_EP1.7x1.7mm',
    'Package_SO.3dshapes/SOIC-8_5.23x5.23mm_P1.27mm': 'Package_SO.3dshapes/SOIC-8_5.275x5.275mm_P1.27mm',
    'Oscillator.3dshapes/Oscillator_SMD_Abracon_ASE-4Pin_3.2x2.5mm':
        'Crystal.3dshapes/Crystal_SMD_Abracon_ABM8G-4Pin_3.2x2.5mm',
    'Fuse.3dshapes/Fuse_1812_4532Metric': 'Resistor_SMD.3dshapes/R_1812_4532Metric',
}

pcb = open('fm_a7_board.kicad_pcb').read()
missing, substituted = set(), set()


def fix(m):
    rel = re.sub(r'^\$\{KICAD\d_3DMODEL_DIR\}/', '', m.group(1))
    rel = re.sub(r'\.(wrl|step|stp)$', '', rel)
    if os.path.exists(f'{MODELS}/{rel}.step'):
        return f'(model "{MODELS}/{rel}.step"'
    if rel in SUBST and os.path.exists(f'{MODELS}/{SUBST[rel]}.step'):
        substituted.add((rel.split('/')[-1], SUBST[rel].split('/')[-1]))
        return f'(model "{MODELS}/{SUBST[rel]}.step"'
    missing.add(rel.split('/')[-1])
    return m.group(0)


pcb = re.sub(r'\(model "([^"]+)"', fix, pcb)
tmp = '_step_tmp.kicad_pcb'
open(tmp, 'w').write(pcb)
r = subprocess.run(['kicad-cli', 'pcb', 'export', 'step', '--force', '-o', 'fm_a7_board.step', tmp],
                   capture_output=True, text=True)
os.remove(tmp)
open('step_export.log', 'w').write(r.stdout + r.stderr)
print('\n'.join(l for l in (r.stdout + r.stderr).splitlines() if 'Could not' in l or 'created' in l))
print('stand-in models:', sorted(substituted))
print('no model (left out):', sorted(missing))
