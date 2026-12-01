import sys
import collections

sys.path.insert(0, __import__('os').path.dirname(__import__('os').path.abspath(__file__)))
from kicad import load, kids, kid, args, arg, numbers, num, key_of


def library_pins(root):
    libs = {}
    lib_symbols = kid(root, 'lib_symbols')
    if not lib_symbols:
        return libs
    for sym in kids(lib_symbols, 'symbol'):
        name = sym[1]
        pins = []
        for sub in kids(sym, 'symbol'):
            for pin in kids(sub, 'pin'):
                at = numbers(pin, 'at')
                pins.append({
                    'number': str(arg(pin, 'number', 0, '')),
                    'name': str(arg(pin, 'name', 0, '')),
                    'x': at[0] if at else 0.0,
                    'y': at[1] if len(at) > 1 else 0.0,
                    'etype': pin[1] if len(pin) > 1 else '',
                })
        libs[name] = pins
    return libs


def transform(px, py, angle, mirror):
    if mirror == 'x':
        py = -py
    elif mirror == 'y':
        px = -px
    a = angle % 360
    if a == 90:
        px, py = -py, px
    elif a == 180:
        px, py = -px, -py
    elif a == 270:
        px, py = py, -px
    return px, -py


def prop(node, name):
    for p in kids(node, 'property'):
        if p[1] == name:
            return p[2] if len(p) > 2 else ''
    return ''


def netlist(path):
    root = load(path)
    libs = library_pins(root)
    at_pos = collections.defaultdict(list)
    pin_meta = {}
    for inst in kids(root, 'symbol'):
        lib_id = arg(inst, 'lib_id', 0, '')
        at = numbers(inst, 'at')
        if len(at) < 2:
            continue
        x0, y0 = at[0], at[1]
        angle = at[2] if len(at) > 2 else 0.0
        mirror = arg(inst, 'mirror', 0, None)
        ref = prop(inst, 'Reference')
        value = prop(inst, 'Value')
        pins = libs.get(lib_id, [])
        hidden_power = lib_id.startswith('power:')
        label = value if hidden_power else None
        for pin in pins:
            px, py = transform(pin['x'], pin['y'], angle, mirror)
            k = key_of(x0 + px, y0 + py)
            if label:
                at_pos[k].append(('__label__', label))
            else:
                at_pos[k].append(('pin', f"{ref}.{pin['number']}"))
                pin_meta[f"{ref}.{pin['number']}"] = {'name': pin['name'], 'etype': pin['etype'], 'value': value}
    for kind in ('label', 'global_label', 'hierarchical_label', 'netclass_flag'):
        for lbl in kids(root, kind):
            at = numbers(lbl, 'at')
            if len(at) < 2:
                continue
            at_pos[key_of(at[0], at[1])].append(('__label__', str(lbl[1])))
    return root, at_pos, pin_meta


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else 'esp32sd.kicad_sch'
    root, at_pos, pin_meta = netlist(path)
    print(f"schematic: {path}")
    for kind in ('wire', 'bus', 'junction', 'no_connect', 'label', 'global_label', 'text', 'image'):
        print(f"  {kind}: {len(kids(root, kind))}")
    print(f"  symbols: {len(kids(root, 'symbol'))}")

    print("\n=== no_connect pins")
    for nc in kids(root, 'no_connect'):
        at = numbers(nc, 'at')
        if len(at) >= 2:
            hits = at_pos.get(key_of(at[0], at[1]), [])
            refs = [h[1] for h in hits if h[0] == 'pin']
            print(f"  ({at[0]}, {at[1]}) -> {', '.join(refs) if refs else 'unbound'}")

    nc_keys = set()
    for nc in kids(root, 'no_connect'):
        at = numbers(nc, 'at')
        if len(at) >= 2:
            nc_keys.add(key_of(at[0], at[1]))

    print("\n=== nets")
    merged = collections.defaultdict(set)
    aliases = collections.defaultdict(set)
    orphan = []
    seen_pins = set()
    nc_pins = set()
    free_pins = set()
    for k, items in sorted(at_pos.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        pins = sorted(i[1] for i in items if i[0] == 'pin')
        labels = sorted({i[1] for i in items if i[0] == '__label__'})
        if not pins:
            for lbl in labels:
                orphan.append((lbl, k))
            continue
        seen_pins.update(pins)
        if k in nc_keys:
            for p in pins:
                nc_pins.add(p)
            continue
        if not labels:
            for p in pins:
                free_pins.add(p)
            continue
        for lbl in labels:
            merged[lbl].update(pins)
            if len(labels) > 1:
                aliases[lbl].update(set(labels) - {lbl})
    for name in sorted(merged):
        pins = sorted(merged[name], key=lambda s: (s.split('.')[0], int(s.split('.')[1]) if s.split('.')[1].isdigit() else 0))
        note = f"  [aliases: {', '.join(sorted(aliases[name]))}]" if aliases.get(name) else ""
        print(f"  {name}: {', '.join(pins)}{note}")
    if orphan:
        print("\n=== labels touching no pin")
        for lbl, k in orphan:
            print(f"  ! '{lbl}' at {k}")

    print("\n=== pins with no net")
    def sort_key(s):
        r, _, p = s.partition('.')
        return (r, int(p) if p.isdigit() else 0)
    for ref in sorted(pin_meta, key=sort_key):
        if ref in nc_pins:
            state = 'no_connect (intentional)'
        elif ref in free_pins:
            state = 'FLOATING (no label, not marked no_connect)'
        elif ref in seen_pins:
            continue
        else:
            state = 'NOT PLACED in schematic'
        print(f"  {ref} ({pin_meta[ref]['name']}, {pin_meta[ref]['etype']}): {state}")


if __name__ == '__main__':
    main()
