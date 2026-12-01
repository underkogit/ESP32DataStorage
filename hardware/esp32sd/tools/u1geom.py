import sys
import os
import collections

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from kicad import load, kids, numbers
import netcheck
import pcbcheck

DEVKIT_30PIN = {
    1: 'VIN', 2: 'GND', 3: 'GPIO13', 4: 'GPIO12', 5: 'GPIO14', 6: 'GPIO27',
    7: 'GPIO26', 8: 'GPIO25', 9: 'GPIO33', 10: 'GPIO32', 11: 'GPIO35', 12: 'GPIO34',
    13: 'GPIO39', 14: 'GPIO36', 15: 'EN', 16: '3.3v', 17: 'GND', 18: 'GPIO15',
    19: 'GPIO2', 20: 'GPIO4', 21: 'GPIO16', 22: 'GPIO17', 23: 'GPIO5', 24: 'GPIO18',
    25: 'GPIO19', 26: 'GPIO21', 27: 'GPIO3', 28: 'GPIO1', 29: 'GPIO22', 30: 'GPIO23',
}

STRAPPING = {
    'GPIO0': 'strapping (boot mode)',
    'GPIO2': 'strapping (boot mode)',
    'GPIO5': 'strapping (SDIO timing - has internal pull-up, usable as CS)',
    'GPIO12': 'strapping (flash voltage)',
    'GPIO15': 'strapping (boot log - must be low at boot)',
}


def main():
    ref = sys.argv[1] if len(sys.argv) > 1 else 'U1'
    sch = sys.argv[2] if len(sys.argv) > 2 else 'esp32sd.kicad_sch'
    pcb = sys.argv[3] if len(sys.argv) > 3 else 'esp32sd.kicad_pcb'

    root, at_pos, pin_meta = netcheck.netlist(sch)
    libs = netcheck.library_pins(root)
    nets_sch = collections.defaultdict(set)
    for k, items in at_pos.items():
        labels = {i[1] for i in items if i[0] == '__label__'}
        for lbl in labels:
            nets_sch[lbl].update(i[1] for i in items if i[0] == 'pin')
    sch_net = {}
    for name, pins in nets_sch.items():
        for p in pins:
            if p.startswith(ref + '.'):
                sch_net[p.split('.')[1]] = name

    _, nets_pcb, footprints, pads, tracks, vias, zones = pcbcheck.read_pcb(pcb)
    fp = next((f for f in footprints if f['ref'] == ref), None)
    if fp is None:
        print(f"no footprint {ref}")
        return
    pcb_net = {}
    for p in fp['pads']:
        pcb_net[p['name']] = p['net'] or '-'
        pcb_net.setdefault('_xy', {})[p['name']] = (round(p['x'], 3), round(p['y'], 3))

    sym_pin_name = {}
    for i in kids(root, 'symbol'):
        if netcheck.prop(i, 'Reference') == ref:
            for pin in libs.get(netcheck.arg(i, 'lib_id', 0, ''), []):
                sym_pin_name[pin['number']] = pin['name']

    rows = collections.defaultdict(list)
    for name, xy in pcb_net.get('_xy', {}).items():
        rows[round(xy[1], 2)].append(name)
    order = sorted(rows)
    if not order:
        return
    columns = sorted({xy[0] for xy in pcb_net['_xy'].values()})
    print(f"{ref}: {fp['value']}  footprint={fp['lib']}")
    print(f"  grid: {len(order)} rows x {len(columns)} columns, y from {order[0]} to {order[-1]}, x = {columns}")
    print(f"  {'pad':>4} {'row':>4} {'col':>4} {'symbol pin':<22} {'expected (DevKit V1)':<22} "
          f"{'sch net':<8} {'pcb net':<8} {'x,y':<18} note")
    mismatches = 0
    for row_index, y in enumerate(order, 1):
        for name in sorted(rows[y], key=lambda n: pcb_net['_xy'][n][0]):
            pad = int(name) if name.isdigit() else -1
            exp = DEVKIT_30PIN.get(pad, '?')
            sym = sym_pin_name.get(name, '?')
            col = columns.index(pcb_net['_xy'][name][0]) + 1
            note = STRAPPING.get(exp, '')
            if exp != '?' and exp.lower() != sym.lower():
                note = 'symbol/expected differ; ' + note
                mismatches += 1
            pcb_display = pcb_net.get(name) or '-'
            if pcb_display.startswith('unconnected-'):
                pcb_display = '-'
            print(f"  {name:>4} {row_index:>4} {col:>4} {sym:<22} {exp:<22} {sch_net.get(name, '-'):<8} "
                  f"{pcb_display:<8} {str(pcb_net['_xy'][name]):<18} {note}")
    verdict = 'MATCH' if not mismatches else f'{mismatches} mismatches'
    print(f"  symbol pin names vs DevKit V1 table: {verdict}")
    extra = sorted(set(sym_pin_name) ^ set(pcb_net.get('_xy', {})))
    if extra:
        print(f"  pad numbers only on one side: {extra}")


if __name__ == '__main__':
    main()
