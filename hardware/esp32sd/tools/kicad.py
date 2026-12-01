import math
import re

TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|\(|\)|[^\s()"]+')


def parse(text):
    root = []
    stack = []
    cur = root
    for m in TOKEN.finditer(text):
        s = m.group(0)
        if s == '(':
            node = []
            cur.append(node)
            stack.append(cur)
            cur = node
        elif s == ')':
            if not stack:
                raise ValueError('unbalanced )')
            cur = stack.pop()
        else:
            if s.startswith('"'):
                s = s[1:-1].replace('\\"', '"').replace('\\\\', '\\')
            cur.append(s)
    if stack:
        raise ValueError('unbalanced (')
    return root


def load(path):
    with open(path, encoding='utf-8') as f:
        return parse(f.read())[0]


def tag(node):
    if node and isinstance(node[0], str):
        return node[0]
    return None


def kids(node, name):
    return [c for c in node if isinstance(c, list) and c and c[0] == name]


def kid(node, name):
    found = kids(node, name)
    return found[0] if found else None


def args(node, name):
    found = kid(node, name)
    return found[1:] if found else []


def arg(node, name, i=0, default=None):
    a = args(node, name)
    return a[i] if len(a) > i else default


def num(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def numbers(node, name):
    return [num(a) for a in args(node, name) if a is not None]


def points(node):
    pts = kid(node, 'pts')
    if not pts:
        return []
    return [(num(p[1]), num(p[2])) for p in kids(pts, 'xy') if len(p) >= 3]


def rotate(px, py, angle):
    if not angle:
        return px, py
    a = math.radians(angle)
    return px * math.cos(a) - py * math.sin(a), px * math.sin(a) + py * math.cos(a)


def inside_polygon(x, y, poly):
    hit = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            xin = (x2 - x1) * (y - y1) / (y2 - y1) + x1
            if x < xin:
                hit = not hit
    return hit


def on_segment(x, y, x1, y1, x2, y2, tol=0.05):
    dx, dy = x2 - x1, y2 - y1
    length = math.hypot(dx, dy)
    if length < 1e-9:
        return math.hypot(x - x1, y - y1) <= tol
    cross = abs((x - x1) * dy - (y - y1) * dx) / length
    hook = ((x - x1) * dx + (y - y1) * dy) / length
    return cross <= tol and -tol <= hook <= length + tol


def point_segment_distance(x, y, x1, y1, x2, y2):
    dx, dy = x2 - x1, y2 - y1
    length_sq = dx * dx + dy * dy
    if length_sq < 1e-12:
        return math.hypot(x - x1, y - y1)
    t = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / length_sq))
    return math.hypot(x - (x1 + t * dx), y - (y1 + t * dy))


def segments_intersect(a1, a2, b1, b2):
    def ccw(p, q, r):
        return (r[1] - p[1]) * (q[0] - p[0]) - (q[1] - p[1]) * (r[0] - p[0])
    d1, d2 = ccw(b1, b2, a1), ccw(b1, b2, a2)
    d3, d4 = ccw(a1, a2, b1), ccw(a1, a2, b2)
    return ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0))


def rect_intersect_segment(cx, cy, hw, hh, p1, p2):
    corners = [(cx - hw, cy - hh), (cx + hw, cy - hh), (cx + hw, cy + hh), (cx - hw, cy + hh)]
    if inside_polygon(p1[0], p1[1], corners) or inside_polygon(p2[0], p2[1], corners):
        return True
    for i in range(4):
        if segments_intersect(p1, p2, corners[i], corners[(i + 1) % 4]):
            return True
    return False


class Union:
    def __init__(self):
        self.parent = {}

    def find(self, key):
        self.parent.setdefault(key, key)
        while self.parent[key] != key:
            self.parent[key] = self.parent[self.parent[key]]
            key = self.parent[key]
        return key

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra

    def groups(self):
        out = {}
        for key in list(self.parent):
            out.setdefault(self.find(key), []).append(key)
        return out


def key_of(x, y):
    return (round(x, 3), round(y, 3))
