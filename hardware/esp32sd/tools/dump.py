import collections
import datetime
import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
HW = os.path.dirname(HERE)
PROJ = os.path.dirname(os.path.dirname(HW))
OUT = os.path.join(HW, 'analysis')

sys.path.insert(0, HERE)
import netcheck
import pcbcheck
import u1geom

SCH = os.path.join(HW, 'esp32sd.kicad_sch')
PCB = os.path.join(HW, 'esp32sd.kicad_pcb')
CFG_H = os.path.join(PROJ, 'include', 'config.h')
CFG_CPP = os.path.join(PROJ, 'src', 'config.cpp')


def digest(path):
    try:
        with open(path, 'rb') as f:
            return hashlib.sha256(f.read()).hexdigest()[:16]
    except OSError:
        return None


def r3(value):
    return round(float(value), 3)


def pin_sort(ref):
    device, _, pad = ref.partition('.')
    return (device, int(pad) if pad.isdigit() else 0)


def schematic_data():
    root, at_pos, pin_meta = netcheck.netlist(SCH)
    nc_positions = {}
    nc_keys = set()
    for node in netcheck.kids(root, 'no_connect'):
        at = netcheck.numbers(node, 'at')
        if len(at) < 2:
            continue
        k = netcheck.key_of(at[0], at[1])
        nc_keys.add(k)
        nc_positions[f"{at[0]},{at[1]}"] = sorted(i[1] for i in at_pos.get(k, []) if i[0] == 'pin')
    nets = collections.defaultdict(set)
    for k, items in at_pos.items():
        if k in nc_keys:
            continue
        labels = {i[1] for i in items if i[0] == '__label__'}
        pins = {i[1] for i in items if i[0] == 'pin'}
        for lbl in labels:
            nets[lbl].update(pins)
    nc_pins = {p for pins in nc_positions.values() for p in pins}
    wired = {p for pins in nets.values() for p in pins}
    symbols = []
    for inst in netcheck.kids(root, 'symbol'):
        ref = netcheck.prop(inst, 'Reference')
        lib = netcheck.arg(inst, 'lib_id', 0, '')
        if ref.startswith('#'):
            continue
        symbols.append({'ref': ref, 'lib_id': lib, 'value': netcheck.prop(inst, 'Value')})
    return {
        'file': os.path.relpath(SCH, PROJ),
        'sha256_16': digest(SCH),
        'counts': {kind: len(netcheck.kids(root, kind))
                   for kind in ('wire', 'bus', 'junction', 'no_connect', 'label', 'global_label', 'text')},
        'symbols': symbols,
        'pin_names': {p: {'name': pin_meta[p]['name'], 'etype': pin_meta[p]['etype']} for p in sorted(pin_meta, key=pin_sort)},
        'nets': {name: sorted(pins, key=pin_sort) for name, pins in sorted(nets.items())},
        'no_connect': {'count': len(nc_pins), 'pins': sorted(nc_pins, key=pin_sort), 'positions': nc_positions},
        'pins_without_net': sorted(nc_pins | (set(pin_meta) - wired - nc_pins), key=pin_sort),
        'floating_pins': sorted(set(pin_meta) - wired - nc_pins, key=pin_sort),
    }


def pcb_data():
    root, nets, footprints, pads, tracks, vias, zones = pcbcheck.read_pcb(PCB)
    uf = pcbcheck.connectivity(pads, tracks, vias, zones, nets)
    groups = collections.defaultdict(lambda: collections.defaultdict(list))
    for p in pads:
        groups[p['net'] or ''][uf.find(('pad', p['ref'], p['name']))].append(f"{p['ref']}.{p['name']}")
    connectivity = {}
    for net, islands in groups.items():
        connectivity[net or None] = {
            'island_count': len(islands),
            'islands': [sorted(members, key=pin_sort) for members in islands.values()],
        }
    shorts = []
    for s in pcbcheck.geometric_shorts(pads, tracks):
        if s['kind'] == 'track-over-pad':
            t, p = s['track'], s['pad']
            shorts.append({'kind': s['kind'], 'gap_mm': s['gap'], 'track_net': t['net'], 'track_layer': t['layer'],
                           'track': [[r3(t['start'][0]), r3(t['start'][1])], [r3(t['end'][0]), r3(t['end'][1])]],
                           'pad': f"{p['ref']}.{p['name']}", 'pad_net': p['net'],
                           'pad_xy': [r3(p['x']), r3(p['y'])]})
        else:
            a, b = s['a'], s['b']
            shorts.append({'kind': s['kind'], 'gap_mm': s['gap'],
                           'a': [a['net'], a['layer'], [r3(v) for v in a['start']], [r3(v) for v in a['end']]],
                           'b': [b['net'], b['layer'], [r3(v) for v in b['start']], [r3(v) for v in b['end']]]})
    dangling = [{'end': d['end'], 'xy': [r3(d['xy'][0]), r3(d['xy'][1])], 'net': d['track']['net'],
                 'layer': d['track']['layer'],
                 'track': [[r3(v) for v in d['track']['start']], [r3(v) for v in d['track']['end']]]}
                for d in pcbcheck.dangling_ends(pads, tracks, vias)]
    silk_items, silk_hits = pcbcheck.silk_over_pads(root, footprints, pads)
    return {
        'file': os.path.relpath(PCB, PROJ),
        'sha256_16': digest(PCB),
        'stats': {'footprints': len(footprints), 'pads': len(pads), 'tracks': len(tracks), 'vias': len(vias),
                  'zones': len(zones),
                  'net_names': sorted({p['net'] for p in pads if p['net'] and not p['net'].startswith('unconnected-')}),
                  'kicad_auto_nets': sorted({p['net'] for p in pads if p['net'] and p['net'].startswith('unconnected-')})},
        'components': [{'ref': f['ref'], 'value': f['value'], 'footprint': f['lib'],
                        'at': [r3(f['x']), r3(f['y'])], 'rotation': f['rot'], 'pads': len(f['pads'])}
                       for f in sorted(footprints, key=lambda f: f['ref'])],
        'pads': [{'ref': p['ref'], 'pad': p['name'], 'net': p['net'] or None, 'type': p['type'], 'shape': p['shape'],
                  'xy': [r3(p['x']), r3(p['y'])], 'size': [r3(p['sx']), r3(p['sy'])], 'drill': r3(p['drill']),
                  'copper': sorted(p['copper'])}
                 for p in sorted(pads, key=lambda p: (p['ref'], p['name']))],
        'tracks': [{'net': t['net'] or None, 'layer': t['layer'], 'width': r3(t['width']),
                    'start': [r3(t['start'][0]), r3(t['start'][1])], 'end': [r3(t['end'][0]), r3(t['end'][1])]}
                   for t in tracks],
        'vias': [{'xy': [r3(v['x']), r3(v['y'])], 'size': r3(v['size']), 'drill': r3(v['drill']),
                  'net': v['net'] or None} for v in vias],
        'zones': [{'index': i, 'net': z['net'] or None, 'layers': z['layers'],
                   'connect_pads': {'mode': z['mode'] or 'thermal', 'clearance_mm': z['clearance']},
                   'min_thickness_mm': z['min_thickness'], 'outline_points': len(z['poly']),
                   'filled_polygons': [{'layer': f['layer'], 'points': len(f['poly']), 'island_flag': f['island']}
                                       for f in z['fills']]}
                  for i, z in enumerate(zones)],
        'connectivity': connectivity,
        'clearance_risk': shorts,
        'dangling_track_ends': dangling,
        'silk_over_pads': {'items_checked': len(silk_items), 'overlaps': silk_hits},
    }


def firmware_data(sch):
    defines = {}
    if os.path.exists(CFG_H):
        text = open(CFG_H, encoding='utf-8').read()
        defines = {m.group(1): int(m.group(2)) for m in re.finditer(r'#define\s+(SPI_\w+)\s+(\d+)', text)}
    cards = []
    log_card = None
    if os.path.exists(CFG_CPP):
        text = open(CFG_CPP, encoding='utf-8').read()
        for m in re.finditer(r'\{\s*"([^"]+)"\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\}', text):
            cards.append({'name': m.group(1), 'cs_gpio': int(m.group(2)), 'sck_gpio': int(m.group(3)),
                          'miso_gpio': int(m.group(4)), 'mosi_gpio': int(m.group(5))})
        m = re.search(r'LOG_CARD_INDEX\s*=\s*(\d+)', text)
        if m:
            log_card = int(m.group(1))
    gpio_net = {}
    for pad, info in sch['pin_names'].items():
        if not info['name'].startswith('GPIO'):
            continue
        device = pad.split('.')[0]
        for net, pins in sch['nets'].items():
            if pad in pins:
                gpio_net[info['name']] = {'net': net, 'esp32_pad': pad,
                                          'other_pins': [p for p in pins if p != pad], 'device': device}
    sockets = collections.defaultdict(dict)
    for net, pins in sch['nets'].items():
        for p in pins:
            dev, _, pad = p.partition('.')
            if dev.startswith('J') and dev not in ('J3',):
                sockets[dev][pad] = net
    socket_check = {}
    for s in sorted(sockets):
        pins = sockets[s]
        if len(pins) < 6:
            continue
        socket_check[s] = {
            'pinout': pins,
            'ok': pins.get('1') == '3v3' and pins.get('3') == 'MOSI' and pins.get('4') == 'CLK'
                  and pins.get('5') == 'MISO' and pins.get('6') == 'GND' and pins.get('2', '').startswith('CS'),
        }
    resolved = []
    for card in cards:
        entry = dict(card)
        gpio = f"GPIO{card['cs_gpio']}"
        hit = gpio_net.get(gpio)
        entry['cs_net'] = hit['net'] if hit else None
        entry['cs_esp32_pad'] = hit['esp32_pad'] if hit else None
        entry['cs_socket_pins'] = [p for p in (hit['other_pins'] if hit else []) if p.startswith('J')]
        entry['socket'] = entry['cs_socket_pins'][0].split('.')[0] if entry['cs_socket_pins'] else None
        entry['socket_pinout_ok'] = socket_check.get(entry['socket'], {}).get('ok', False)
        entry['spi_nets_match'] = all(
            gpio_net.get(f"GPIO{card[key]}", {}).get('net') == expected
            for key, expected in (('sck_gpio', 'CLK'), ('miso_gpio', 'MISO'), ('mosi_gpio', 'MOSI')))
        entry['spi_gpios'] = {key: gpio_net.get(f"GPIO{card[key]}", {}).get('esp32_pad') for key in
                              ('sck_gpio', 'miso_gpio', 'mosi_gpio')}
        resolved.append(entry)
    return {
        'source': [os.path.relpath(CFG_H, PROJ), os.path.relpath(CFG_CPP, PROJ)],
        'sha256_16': {'config.h': digest(CFG_H), 'config.cpp': digest(CFG_CPP)},
        'spi_defines': defines,
        'log_card_index': log_card,
        'log_card_name': cards[log_card]['name'] if log_card is not None and log_card < len(cards) else None,
        'cards': resolved,
        'gpio_to_net': gpio_net,
        'socket_pinout': socket_check,
        'firmware_matches_board': all(c['cs_net'] and c['socket_pinout_ok'] and c['spi_nets_match'] for c in resolved),
    }


def cross_check(sch, pcb):
    pad_net = collections.defaultdict(set)
    auto = []
    for p in pcb['pads']:
        if not p['net']:
            continue
        if p['net'].startswith('unconnected-'):
            auto.append(f"{p['ref']}.{p['pad']}")
            continue
        pad_net[p['net']].add(f"{p['ref']}.{p['pad']}")
    result = {}
    for net in sorted(set(sch['nets']) | set(pad_net)):
        a = {p for p in sch['nets'].get(net, []) if not p.startswith('#')}
        b = set(pad_net.get(net, set()))
        result[net] = {'match': a == b,
                       'only_schematic': sorted(a - b, key=pin_sort),
                       'only_pcb': sorted(b - a, key=pin_sort)}
    return {'all_match': all(v['match'] for v in result.values()),
            'per_net': result,
            'kicad_auto_single_pad_nets': sorted(auto)}


def esp32_pinmap(sch, pcb, ref='U1'):
    out = {}
    for p in pcb['pads']:
        if p['ref'] != ref:
            continue
        pad = p['pad']
        name = sch['pin_names'].get(f"{ref}.{pad}", {}).get('name')
        sch_net = next((n for n, pins in sch['nets'].items() if f"{ref}.{pad}" in pins), None)
        expected = u1geom.DEVKIT_30PIN.get(int(pad)) if pad.isdigit() else None
        out[pad] = {
            'gpio': name,
            'expected_devkit_v1': expected,
            'symbol_matches_devkit': bool(expected) and (expected or '').lower() == (name or '').lower(),
            'sch_net': sch_net,
            'pcb_net': p['net'],
            'xy': p['xy'],
            'note': u1geom.STRAPPING.get(expected or '', ''),
        }
    return {k: out[k] for k in sorted(out, key=lambda s: int(s) if s.isdigit() else 0)}


def main():
    sch = schematic_data()
    pcb = pcb_data()
    fw = firmware_data(sch)
    check = cross_check(sch, pcb)
    stamp = {'generated_at': datetime.datetime.now().astimezone().isoformat(timespec='seconds'),
             'generator': 'hardware/esp32sd/tools/dump.py'}
    pcb_nets = collections.defaultdict(set)
    for p in pcb['pads']:
        if p['net']:
            pcb_nets[p['net']].add(f"{p['ref']}.{p['pad']}")
    os.makedirs(OUT, exist_ok=True)
    write(os.path.join(OUT, 'netlist.json'),
          {**stamp, 'schematic': sch,
           'pcb_nets': {net: sorted(pins, key=pin_sort) for net, pins in sorted(pcb_nets.items())},
           'esp32_pinmap': esp32_pinmap(sch, pcb),
           'cross_check': check})
    write(os.path.join(OUT, 'pcb.json'), {**stamp, 'pcb': pcb})
    write(os.path.join(OUT, 'firmware_map.json'), {**stamp, 'firmware': fw})
    print(f"nets: {len(sch['nets'])}  cross-check match: {check['all_match']}")
    print(f"components: {len(pcb['components'])}  tracks: {pcb['stats']['tracks']}  zones: {pcb['stats']['zones']}")
    print(f"clearance risk: {len(pcb['clearance_risk'])}  dangling ends: {len(pcb['dangling_track_ends'])}")
    for net, info in sorted(pcb['connectivity'].items(), key=lambda kv: str(kv[0])):
        if info['island_count'] > 1 and net:
            print(f"  split net {net}: {info['islands']}")
    print(f"written to {os.path.relpath(OUT, PROJ)}")
    print(f"firmware matches board: {fw['firmware_matches_board']}  cards: "
          + ', '.join(f"{c['name']}=CS{c['cs_gpio']}->{c['cs_net']}({c['socket']})" for c in fw['cards']))
    pins = esp32_pinmap(sch, pcb)
    bad = [k for k, v in pins.items() if not v['symbol_matches_devkit']]
    print(f"esp32 pinmap: {len(pins)} pads, symbol vs DevKit V1 mismatches: {bad if bad else 'none'}")


def write(path, data):
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(data, f, ensure_ascii=False, indent=2, sort_keys=False)
        f.write('\n')


main()
