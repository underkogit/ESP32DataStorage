import sys
import os
import math
import collections

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from kicad import (load, kids, kid, args, arg, numbers, num, key_of, rotate, points,
                   inside_polygon, on_segment, point_segment_distance, rect_intersect_segment, Union)

SILK = ('F.SilkS', 'B.SilkS', 'F.Silkscreen', 'B.Silkscreen')


def prop(node, name):
    for p in kids(node, 'property'):
        if p[1] == name:
            return p[2] if len(p) > 2 else ''
    for t in kids(node, 'fp_text'):
        if len(t) > 1 and t[1] == name:
            return t[2] if len(t) > 2 else ''
    return ''


def side(layer):
    return 'B' if str(layer).startswith('B.') else 'F'


def net_ref(node):
    a = args(node, 'net')
    if not a:
        return -1, ''
    value = a[0]
    if value.lstrip('-').isdigit():
        return int(value), (a[1] if len(a) > 1 else '')
    return -1, value


def read_pcb(path):
    root = load(path)
    nets = {}
    for n in kids(root, 'net'):
        if len(n) >= 3:
            nets[int(num(n[1]))] = n[2]
        elif len(n) >= 2:
            nets[len(nets) + 1] = n[1]
    pads = []
    footprints = []
    for fp in kids(root, 'footprint'):
        ref = prop(fp, 'Reference')
        value = prop(fp, 'Value')
        lib = fp[1] if len(fp) > 1 else ''
        at = numbers(fp, 'at')
        fx, fy = (at + [0, 0])[:2]
        frot = at[2] if len(at) > 2 else 0.0
        plist = []
        for p in kids(fp, 'pad'):
            pat = numbers(p, 'at')
            px, py = (pat + [0, 0])[:2]
            dx, dy = rotate(px, py, frot)
            size = numbers(p, 'size') or [0, 0]
            drill = numbers(p, 'drill') or []
            net_id, net_name = net_ref(p)
            pad = {
                'ref': ref, 'value': value, 'name': str(p[1]),
                'x': fx + dx, 'y': fy + dy, 'angle': (pat[2] if len(pat) > 2 else 0.0) + frot,
                'sx': size[0], 'sy': size[1] if len(size) > 1 else size[0],
                'drill': drill[0] if drill else 0.0,
                'type': p[2] if len(p) > 2 else '', 'shape': p[3] if len(p) > 3 else '',
                'net_id': net_id,
                'net': net_name,
                'layers': args(p, 'layers'),
            }
            pad['side'] = 'TH' if pad['drill'] else (side(pad['layers'][0]) if pad['layers'] else 'F')
            copper = ({'F.Cu', 'B.Cu'} if '*.Cu' in pad['layers']
                      else {str(l) for l in pad['layers'] if str(l).endswith('.Cu')})
            if not copper:
                copper = {'F.Cu', 'B.Cu'} if pad['drill'] else {'F.Cu'}
            pad['copper'] = copper
            pads.append(pad)
            plist.append(pad)
        footprints.append({'ref': ref, 'value': value, 'lib': lib, 'x': fx, 'y': fy,
                           'rot': frot, 'pads': plist, 'node': fp})
    tracks = []
    for kind in ('segment', 'arc'):
        for t in kids(root, kind):
            s = numbers(t, 'start')
            e = numbers(t, 'end')
            if len(s) < 2 or len(e) < 2:
                continue
            net_id, net_name = net_ref(t)
            tracks.append({'kind': kind, 'start': (s[0], s[1]), 'end': (e[0], e[1]),
                           'width': num(arg(t, 'width', 0, 0)), 'layer': arg(t, 'layer', 0, ''),
                           'net_id': net_id, 'net': net_name})
    vias = []
    for v in kids(root, 'via'):
        at = numbers(v, 'at')
        net_id, net_name = net_ref(v)
        vias.append({'x': at[0] if at else 0, 'y': at[1] if len(at) > 1 else 0,
                     'size': num(arg(v, 'size', 0, 0)), 'drill': num(arg(v, 'drill', 0, 0)),
                     'net_id': net_id, 'net': net_name,
                     'layers': args(v, 'layers')})
    zones = []
    for z in kids(root, 'zone'):
        net_id, net_name = net_ref(z)
        cp = kid(z, 'connect_pads')
        mode = next((a for a in (cp[1:] if cp else []) if isinstance(a, str)), '')
        fills = []
        for f in kids(z, 'filled_polygon'):
            layer = arg(f, 'layer', 0, '')
            pts_node = kid(f, 'pts')
            poly = [(num(p[1]), num(p[2])) for p in kids(pts_node, 'xy')] if pts_node else []
            fills.append({'layer': layer, 'poly': poly, 'island': kid(f, 'island') is not None})
        zones.append({'net_id': net_id,
                      'net': net_name or arg(z, 'net_name', 0, ''),
                      'layers': args(z, 'layers'),
                      'clearance': num(arg(cp, 'clearance', 0, 0)) if cp else None,
                      'mode': mode,
                      'islands_allowed': bool([k for k in kids(z, 'island_removal_mode')]) or
                                         (kid(z, 'fill') is not None and 'island' in str(kid(z, 'fill'))),
                      'min_thickness': num(arg(z, 'min_thickness', 0, 0)),
                      'fills': fills,
                      'poly': points(kid(z, 'polygon') or [])})
    return root, nets, footprints, pads, tracks, vias, zones


def pad_hits_track(pad, track):
    half_track = track['width'] / 2
    if pad['shape'] == 'circle':
        return on_segment(pad['x'], pad['y'], track['start'][0], track['start'][1], track['end'][0], track['end'][1],
                          max(pad['sx'], pad['sy']) / 2 + half_track)
    hw, hh = pad['sx'] / 2, pad['sy'] / 2
    if 45 < pad['angle'] % 180 < 135:
        hw, hh = hh, hw
    return rect_intersect_segment(pad['x'], pad['y'], hw + half_track, hh + half_track, track['start'], track['end'])


def connectivity(pads, tracks, vias, zones, nets):
    uf = Union()
    for v in vias:
        uf.union(('xy', key_of(v['x'], v['y'])), ('xy', key_of(v['x'], v['y'])))
    for t in tracks:
        uf.union(('xy', key_of(*t['start'])), ('xy', key_of(*t['end'])))
    for i, a in enumerate(tracks):
        if not a['net']:
            continue
        for b in tracks[i + 1:]:
            if a['net'] != b['net']:
                continue
            tol = (a['width'] + b['width']) / 2
            for end in (b['start'], b['end']):
                if on_segment(end[0], end[1], a['start'][0], a['start'][1], a['end'][0], a['end'][1], tol):
                    uf.union(('xy', key_of(*end)), ('xy', key_of(*a['start'])))
            for end in (a['start'], a['end']):
                if on_segment(end[0], end[1], b['start'][0], b['start'][1], b['end'][0], b['end'][1], tol):
                    uf.union(('xy', key_of(*end)), ('xy', key_of(*b['start'])))
    for p in pads:
        uf.union(('pad', p['ref'], p['name']), ('xy', key_of(p['x'], p['y'])))
    for t in tracks:
        if not t['net']:
            continue
        for p in pads:
            if p['net'] != t['net']:
                continue
            if pad_hits_track(p, t):
                uf.union(('pad', p['ref'], p['name']), ('xy', key_of(*t['start'])))
    for zi, z in enumerate(zones):
        if not z['net'] or not z['fills']:
            continue
        node = ('zone', zi)
        for fi, f in enumerate(z['fills']):
            for p in pads:
                if p['net'] != z['net']:
                    continue
                if inside_polygon(p['x'], p['y'], f['poly']):
                    uf.union(node, ('pad', p['ref'], p['name']))
    return uf


def dangling_ends(pads, tracks, vias):
    out = []
    for t in tracks:
        for tag in ('start', 'end'):
            end = t[tag]
            if any(p['net'] == t['net'] and t['layer'] in p['copper'] and
                   on_segment(end[0], end[1], p['x'], p['y'], p['x'], p['y'],
                              min(p['sx'], p['sy']) / 2 + t['width'] / 2) for p in pads):
                continue
            if any(t['layer'] in v['layers'] and math.hypot(end[0] - v['x'], end[1] - v['y']) <= v['size'] / 2
                   for v in vias):
                continue
            if any(o is not t and o['net'] == t['net'] and o['layer'] == t['layer'] and
                   on_segment(end[0], end[1], o['start'][0], o['start'][1], o['end'][0], o['end'][1],
                              (o['width'] + t['width']) / 2) for o in tracks):
                continue
            out.append({'track': t, 'end': tag, 'xy': end})
    return out


def geometric_shorts(pads, tracks, min_gap=0.1):
    out = []
    for t in tracks:
        for p in pads:
            if not p['net'] or p['net'] == t['net'] or t['layer'] not in p['copper']:
                continue
            gap = (point_segment_distance(p['x'], p['y'], *t['start'], *t['end'])
                   - min(p['sx'], p['sy']) / 2 - t['width'] / 2)
            if gap < min_gap:
                out.append({'kind': 'track-over-pad', 'gap': round(gap, 3), 'track': t, 'pad': p})
    for i, a in enumerate(tracks):
        if not a['net']:
            continue
        for b in tracks[i + 1:]:
            if not b['net'] or b['net'] == a['net'] or b['layer'] != a['layer']:
                continue
            gap = min(point_segment_distance(*b['start'], *a['start'], *a['end']),
                      point_segment_distance(*b['end'], *a['start'], *a['end']),
                      point_segment_distance(*a['start'], *b['start'], *b['end']),
                      point_segment_distance(*a['end'], *b['start'], *b['end'])) - (a['width'] + b['width']) / 2
            if gap < min_gap:
                out.append({'kind': 'track-over-track', 'gap': round(gap, 3), 'a': a, 'b': b})
    return out


def silk_over_pads(root, footprints, pads):
    items = []
    for fp in footprints:
        for node in fp['node']:
            if not isinstance(node, list):
                continue
            if node[0] in ('fp_line', 'fp_rect', 'fp_circle', 'fp_arc'):
                layer = arg(node, 'layer', 0, '')
                if layer not in SILK:
                    continue
                s = numbers(node, 'start')
                e = numbers(node, 'end')
                if len(s) >= 2 and len(e) >= 2:
                    items.append((fp['ref'], node[0], (s[0] + fp['x'], s[1] + fp['y']),
                                  (e[0] + fp['x'], e[1] + fp['y']), side(layer)))
            if node[0] in ('fp_text', 'property'):
                layer = arg(node, 'layer', 0, '')
                if layer not in SILK:
                    continue
                if node[0] == 'property' and kid(node, 'hide'):
                    continue
                text = node[2] if len(node) > 2 else ''
                at = numbers(node, 'at')
                if len(at) < 2:
                    continue
                size = numbers(kid(kid(node, 'effects') or [], 'font') or [], 'size') or [1, 1]
                hw = max(len(str(text)) * size[0] * 0.55, size[0]) / 2
                hh = size[1] / 2
                items.append((fp['ref'], f"text '{text}'", (fp['x'] + at[0] - hw, fp['y'] + at[1] - hh),
                              (fp['x'] + at[0] + hw, fp['y'] + at[1] + hh), side(layer)))
    for node in kids(root, 'gr_line') + kids(root, 'gr_rect') + kids(root, 'gr_text'):
        layer = arg(node, 'layer', 0, '')
        if layer not in SILK:
            continue
        s = numbers(node, 'start')
        e = numbers(node, 'end')
        if len(s) >= 2 and len(e) >= 2:
            items.append(('board', node[0], (s[0], s[1]), (e[0], e[1]), side(layer)))
    hits = []
    for owner, kind, p1, p2, sd in items:
        for p in pads:
            if p['side'] not in ('TH', sd):
                continue
            if rect_intersect_segment(p['x'], p['y'], p['sx'] / 2, p['sy'] / 2, p1, p2):
                hits.append({'owner': owner, 'kind': kind, 'line': [[round(p1[0], 3), round(p1[1], 3)],
                                                                    [round(p2[0], 3), round(p2[1], 3)]],
                             'pad': f"{p['ref']}.{p['name']}", 'pad_xy': [round(p['x'], 3), round(p['y'], 3)]})
                break
    return items, hits


def report(path, show_silk=True):
    root, nets, footprints, pads, tracks, vias, zones = read_pcb(path)
    print(f"pcb: {path}")
    print(f"  footprints: {len(footprints)}  pads: {len(pads)}  tracks: {len(tracks)}  vias: {len(vias)}  zones: {len(zones)}")
    print(f"  nets on pads: {len({p['net'] for p in pads if p['net']})}")

    print("\n=== components")
    for fp in sorted(footprints, key=lambda f: f['ref']):
        print(f"  {fp['ref']:>4} {fp['value']:<28} {fp['lib']:<44} at ({fp['x']}, {fp['y']}) rot {fp['rot']} pads {len(fp['pads'])}")

    print("\n=== tracks")
    if not tracks:
        print("  none")
    for t in tracks:
        print(f"  {t['kind']} {t['layer']} w={t['width']} net={t['net'] or '<none>'} {t['start']} -> {t['end']}")
    if vias:
        print("  vias:")
        for v in vias:
            print(f"    ({v['x']}, {v['y']}) d={v['size']}/{v['drill']} net={v['net'] or '<none>'}")

    print("\n=== zones")
    for i, z in enumerate(zones):
        print(f"  zone {i}: layers={z['layers']} net='{z['net']}' "
              f"connect_pads=({z['mode'] or 'thermal'}, clearance={z['clearance']}) "
              f"min_thickness={z['min_thickness']} fills={len(z['fills'])} outline_pts={len(z['poly'])}")
        if not z['net'] and z['fills']:
            print("    !! zone has NO net assigned - its copper belongs to no net")
        for f in z['fills']:
            print(f"    filled_polygon layer={f['layer']} pts={len(f['poly'])} island_flag={f['island']}")

    print("\n=== pad -> net (from PCB)")
    by_net = collections.defaultdict(list)
    for p in pads:
        by_net[p['net'] or '<no net>'].append(p)
    for name in sorted(by_net):
        items = sorted(by_net[name], key=lambda p: (p['ref'], p['name']))
        print(f"  {name}: " + ', '.join(f"{p['ref']}.{p['name']}" for p in items))

    print("\n=== connectivity (tracks + zone copper)")
    uf = connectivity(pads, tracks, vias, zones, nets)
    grouped = collections.defaultdict(lambda: collections.defaultdict(list))
    for p in pads:
        root_key = uf.find(('pad', p['ref'], p['name']))
        grouped[p['net'] or '<no net>'][root_key].append(f"{p['ref']}.{p['name']}")
    for name in sorted(grouped):
        groups = grouped[name]
        if len(groups) <= 1:
            joined = ', '.join(sum(groups.values(), []))
            print(f"  {name}: 1 group [{joined}]")
            continue
        print(f"  {name}: !! {len(groups)} SEPARATED ISLANDS")
        for key, members in groups.items():
            print(f"    island {key[1:] if isinstance(key, tuple) else key}: {', '.join(sorted(members))}")

    print("\n=== clearance risk (pad radius inscribed, gap < 0.1 mm, negative = copper overlap)")
    found = geometric_shorts(pads, tracks)
    if not found:
        print("  none")
    for s in found:
        if s['kind'] == 'track-over-pad':
            t, p = s['track'], s['pad']
            print(f"  gap={s['gap']:+.3f} track {t['net']} {t['layer']} {t['start']}->{t['end']} "
                  f"vs pad {p['ref']}.{p['name']} net={p['net']} at ({p['x']}, {p['y']})")
        else:
            a, b = s['a'], s['b']
            print(f"  gap={s['gap']:+.3f} track {a['net']} {a['layer']} {a['start']}->{a['end']} "
                  f"vs track {b['net']} {b['layer']} {b['start']}->{b['end']}")

    print("\n=== dangling track ends (no pad, no via, no continuation)")
    ends = dangling_ends(pads, tracks, vias)
    if not ends:
        print("  none")
    for d in ends:
        t = d['track']
        print(f"  {d['end']} of {t['net'] or '<none>'} {t['layer']} {t['start']}->{t['end']} "
              f"ends at {d['xy']} with nothing attached")

    if show_silk:
        print("\n=== silkscreen over copper (approximate)")
        items, hits = silk_over_pads(root, footprints, pads)
        for h in hits:
            print(f"  {h['owner']}: {h['kind']} {h['line'][0]}->{h['line'][1]} overlaps {h['pad']} at {h['pad_xy']}")
        print(f"  total silk items checked: {len(items)}, overlapping pads: {len(hits)}")


if __name__ == '__main__':
    target = sys.argv[1] if len(sys.argv) > 1 else 'esp32sd.kicad_pcb'
    report(target)
