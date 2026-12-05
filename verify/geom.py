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
