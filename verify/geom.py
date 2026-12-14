#!/usr/bin/env python3
"""几何工具：焊盘包围盒、线段距离、板框包围盒。

被 ampacity.py / connectivity.py / bounds.py 共用。所有坐标单位为 mil。
"""
import json

TOL = 0.6


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def board_bbox(geo):
    """优先从板框折线取包围盒，取不到时退回 board 字段。"""
    for poly in geo.get("outline", []) or []:
        pts = (poly or {}).get("polygon")
        if not pts:
            continue
        xs, ys = [], []
        i = 0
        while i + 1 < len(pts):
            if isinstance(pts[i], (int, float)):
                xs.append(pts[i]); ys.append(pts[i + 1]); i += 2
            else:
                i += 1
        if xs:
            return {"x": min(xs), "y": min(ys), "w": max(xs) - min(xs), "h": max(ys) - min(ys)}
    b = geo.get("board", {})
    return {"x": 0.0, "y": 0.0, "w": b.get("w", 0.0), "h": b.get("h", 0.0)}


def pad_box(p):
    w, h = p["shape"][1], p["shape"][2]
    return p["x"] - w / 2, p["x"] + w / 2, p["y"] - h / 2, p["y"] + h / 2


def seg_pt_dist(x1, y1, x2, y2, px, py):
    dx, dy = x2 - x1, y2 - y1
    l2 = dx * dx + dy * dy
    if l2 == 0:
        return ((px - x1) ** 2 + (py - y1) ** 2) ** 0.5
    s = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / l2))
    return ((px - (x1 + s * dx)) ** 2 + (py - (y1 + s * dy)) ** 2) ** 0.5


def seg_hits_box(t, box):
    bx0, bx1, by0, by1 = box
    m = t["w"] / 2 + TOL
    for px, py in ((t["x1"], t["y1"]), (t["x2"], t["y2"])):
        if bx0 - m <= px <= bx1 + m and by0 - m <= py <= by1 + m:
            return True
    cx, cy = (bx0 + bx1) / 2, (by0 + by1) / 2
    return seg_pt_dist(t["x1"], t["y1"], t["x2"], t["y2"], cx, cy) <= max(bx1 - bx0, by1 - by0) / 2 + m


def _seg_seg_dist(a, b):
    """两条线段之间的最短距离。"""
    (x1, y1), (x2, y2) = a
    (x3, y3), (x4, y4) = b

    def cross(ox, oy, ax, ay, bx, by):
        return (ax - ox) * (by - oy) - (ay - oy) * (bx - ox)

    d1 = cross(x3, y3, x4, y4, x1, y1)
    d2 = cross(x3, y3, x4, y4, x2, y2)
    d3 = cross(x1, y1, x2, y2, x3, y3)
    d4 = cross(x1, y1, x2, y2, x4, y4)
    if ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)):
        return 0.0
    return min(
        seg_pt_dist(x1, y1, x2, y2, x3, y3), seg_pt_dist(x1, y1, x2, y2, x4, y4),
        seg_pt_dist(x3, y3, x4, y4, x1, y1), seg_pt_dist(x3, y3, x4, y4, x2, y2),
    )


def seg_rect_dist(t, box):
    """走线到矩形焊盘的真实最短距离。

    早期版本把焊盘当外接圆（半径取长边一半），对 47x24 这类
    长条焊盘会把 x 向的够不着算成够得着，误连相邻网络。
    这里改成矩形到线段的精确距离。
    """
    bx0, bx1, by0, by1 = box
    x1, y1, x2, y2 = t["x1"], t["y1"], t["x2"], t["y2"]
    if bx0 <= x1 <= bx1 and by0 <= y1 <= by1:
        return 0.0
    if bx0 <= x2 <= bx1 and by0 <= y2 <= by1:
        return 0.0
    edges = [((bx0, by0), (bx1, by0)), ((bx1, by0), (bx1, by1)),
             ((bx1, by1), (bx0, by1)), ((bx0, by1), (bx0, by0))]
    return min(_seg_seg_dist(((x1, y1), (x2, y2)), e) for e in edges)


def layers_of_pad(p):
    return {1, 2} if p["layer"] == 12 else {p["layer"]}


def hit_test(geo, x, y, skip_track=-1):
    """判断某点是否落在焊盘、过孔或其它走线上。返回命中类型或 None。"""
    for p in geo.get("pads", []):
        bx0, bx1, by0, by1 = pad_box(p)
        m = TOL
        if bx0 - m <= x <= bx1 + m and by0 - m <= y <= by1 + m:
            return "pad"
    for v in geo.get("vias", []):
        if ((x - v["x"]) ** 2 + (y - v["y"]) ** 2) ** 0.5 <= v["od"] / 2 + TOL:
            return "via"
    for i, t in enumerate(geo.get("tracks", [])):
        if i == skip_track:
            continue
        if seg_pt_dist(t["x1"], t["y1"], t["x2"], t["y2"], x, y) <= t["w"] / 2 + TOL:
            return "track"
    return None


class UF:
    def __init__(self):
        self.p = {}

    def add(self, x):
        self.p.setdefault(x, x)

    def find(self, x):
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[ra] = rb
