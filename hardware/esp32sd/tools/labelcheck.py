import sys
import os
import collections

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from kicad import load, kids, numbers, key_of
import netcheck
import pcbcheck


def sort_key(ref):
    r, _, p = ref.partition('.')
    return (r, int(p) if p.isdigit() else 0)


def norm(ref):
    r, _, p = ref.partition('.')
    return f"{r}.{int(p) if p.isdigit() else p}"


def schematic_nets(path):
    root, at_pos, pin_meta = netcheck.netlist(path)
    nets = collections.defaultdict(set)
    nc_keys = {key_of(*numbers(nc, 'at')[:2]) for nc in kids(root, 'no_connect') if len(numbers(nc, 'at')) >= 2}
    for k, items in at_pos.items():
        pins = [i[1] for i in items if i[0] == 'pin']
        labels = {i[1] for i in items if i[0] == '__label__'}
        if k in nc_keys or not labels:
            continue
        for lbl in labels:
            nets[lbl].update(pins)
    return nets, pin_meta, at_pos


def main():
    sch = sys.argv[1] if len(sys.argv) > 1 else 'esp32sd.kicad_sch'
    pcb = sys.argv[2] if len(sys.argv) > 2 else 'esp32sd.kicad_pcb'
    nets_sch, pin_meta, at_pos = schematic_nets(sch)
    _, nets_pcb, footprints, pads, tracks, vias, zones = pcbcheck.read_pcb(pcb)

    pcb_pins = collections.defaultdict(set)
    auto_nets = []
    for p in pads:
        if not p['net']:
            continue
        if p['net'].startswith('unconnected-'):
            auto_nets.append(norm(f"{p['ref']}.{p['name']}"))
            continue
        pcb_pins[p['net']].add(norm(f"{p['ref']}.{p['name']}"))

    print("=== schematic net -> pins vs PCB net -> pads")
    problems = 0
    for name in sorted(set(nets_sch) | set(pcb_pins)):
        a = {norm(p) for p in nets_sch.get(name, set())}
        b = set(pcb_pins.get(name, set()))
        if a == b:
            print(f"  OK   {name}: {', '.join(sorted(a, key=sort_key))}")
            continue
        problems += 1
        print(f"  DIFF {name}")
        if a - b:
            print(f"       only in schematic: {', '.join(sorted(a - b, key=sort_key))}")
        if b - a:
            print(f"       only in PCB:       {', '.join(sorted(b - a, key=sort_key))}")
    if not problems:
        print("  all nets match between schematic and PCB")
    if auto_nets:
        print(f"  ignored {len(auto_nets)} pads on KiCad auto nets (unconnected-*): {', '.join(sorted(auto_nets, key=sort_key))}")

    print("\n=== schematic pins whose name/gpio mapping")
    for ref in sorted(pin_meta, key=sort_key):
        info = pin_meta[ref]
        pcb_owner = next((p for p in pads if norm(f"{p['ref']}.{p['name']}") == norm(ref)), None)
        pcb_net = pcb_owner['net'] if pcb_owner and pcb_owner['net'] else '-'
        if pcb_net.startswith('unconnected-'):
            pcb_net = '-'
        sch_net = next((n for n, pins in nets_sch.items() if ref in pins), '-')
        mark = '' if sch_net == pcb_net else '   <-- MISMATCH'
        print(f"  {ref:>7} {info['name']:<22} sch={sch_net:<8} pcb={pcb_net:<8}{mark}")

    print("\n=== labels placed on nothing")
    for k, items in sorted(at_pos.items()):
        labels = [i[1] for i in items if i[0] == '__label__']
        pins = [i[1] for i in items if i[0] == 'pin']
        if labels and not pins:
            print(f"  ! {labels} at {k}")

    print("\n=== unlabeled schematic pins carrying copper in PCB")
    labeled = {norm(p) for pins in nets_sch.values() for p in pins}
    for p in pads:
        if p['net'] or p['type'] == 'np_thru_hole':
            continue
        if norm(f"{p['ref']}.{p['name']}") in labeled:
            continue
        print(f"  {p['ref']}.{p['name']} at ({p['x']}, {p['y']}) has no net in PCB")


main()
