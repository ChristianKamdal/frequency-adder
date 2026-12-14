"""Write fm_a7_board_bom.csv from design.py (one line per distinct part, references grouped)."""
import csv, re, design as D

def natural(r):
    m = re.match(r'([A-Z]+)(\d+)', r)
    return (m.group(1), int(m.group(2)))

# prices: single-unit, USD, December 2026. "searched" = looked up at a distributor this session;
# the rest are typical catalogue prices for the part class (estimates).
SEARCHED = {'XC7A35T-1FTG256C': 'Newark USD 46.30 (1 pc); DigiKey EUR 41.95; LCSC from USD 29.98',
            'TPS62130RGTR': 'LCSC USD 1.33 (1 pc)',
            'FT2232HL-REEL': 'DigiKey USD 5.30 (1 pc)',
            'ECS-TXO-3225MV-200-TR': 'DigiKey USD 2.45 (1 pc)',
            'MT25QL128ABA1ESE-0SIT': 'LCSC USD 1.90 (1 pc)'}

groups = {}
for p in D.PARTS:
    if p['ref'].startswith('H'):
        continue      # mounting holes are part of the PCB
    k = (p['mpn'], p['fp']) if p['mpn'] else (p['ref'],)
    groups.setdefault(k, []).append(p)

rows = []
total = 0.0
for k, ps in groups.items():
    p0 = ps[0]
    mpn, fp = p0['mpn'], p0['fp']
    val = ' / '.join(dict.fromkeys(p['value'] for p in ps))
    refs = sorted((p['ref'] for p in ps), key=natural)
    qty = len(ps)
    price = p0['price'] or 0.0
    total += qty * price
    rows.append({'References': ' '.join(refs), 'Qty': qty, 'Value': val, 'Description': p0['desc'],
                 'Manufacturer': p0['mfr'], 'MPN': mpn, 'Footprint': fp.split(':')[1],
                 'Unit price USD': f'{price:.2f}', 'Ext. price USD': f'{qty * price:.2f}',
                 'Price source': SEARCHED.get(mpn, 'estimate'), 'Group': p0['group']})
order = ['fpga', 'config', 'clock', 'power', 'reg1V0', 'reg1V8', 'reg3V3', 'decoupling', 'usb', 'jtag', 'spi', 'ui',
         'J_IN0', 'J_IN1', 'J_IN2', 'J_IN3', 'J_OUT']
rows.sort(key=lambda r: (order.index(r['Group']) if r['Group'] in order else 99, natural(r['References'].split()[0])))
with open('fm_a7_board_bom.csv', 'w', newline='') as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
    w.writeheader()
    w.writerows(rows)
    w.writerow({'References': 'TOTAL (components, 1 board)', 'Qty': sum(r['Qty'] for r in rows),
                'Ext. price USD': f'{total:.2f}'})
print(len(rows), 'lines,', sum(r['Qty'] for r in rows), 'parts, components total USD %.2f' % total)
