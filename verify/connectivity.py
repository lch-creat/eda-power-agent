#!/usr/bin/env python3
"""A4-a 网络连通性体检 —— 按真实几何建图，用并查集判定每个网络的焊盘是否全部连通。

用法:
    python verify/connectivity.py geo.json

把走线、焊盘、过孔当作图的节点，按下列规则连边：
    - 同层走线相交（含线宽容差）
    - 走线端点落在焊盘包围盒内
    - 走线经过过孔
    - 焊盘与过孔重叠
    - 通孔焊盘同时属于顶层与底层
    - 同网络的铺铜：落在铺铜多边形内的焊盘/走线/过孔与之相连（需 geo 带 pours 字段）
    - 无铺铜数据时退回旧假设：底层 GND 铜视为同一节点（仅 GND，且不掩盖顶层断点）

退出码: 0 全部连通, 1 存在分裂, 2 输入错误
"""
import json
import sys
from collections import defaultdict

TOL = 0.6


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


def seg_pt_dist(x1, y1, x2, y2, px, py):
    dx, dy = x2 - x1, y2 - y1
    l2 = dx * dx + dy * dy
    if l2 == 0:
        return ((px - x1) ** 2 + (py - y1) ** 2) ** 0.5
    s = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / l2))
    return ((px - (x1 + s * dx)) ** 2 + (py - (y1 + s * dy)) ** 2) ** 0.5


def pad_box(p):
    w, h = p["shape"][1], p["shape"][2]
    return p["x"] - w / 2, p["x"] + w / 2, p["y"] - h / 2, p["y"] + h / 2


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


def pt_in_poly(x, y, pts):
    """射线法判点在多边形内。铺铜按实体铜处理，边界算内。"""
    inside = False
    n = len(pts)
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        if min(x1, x2) - TOL <= x <= max(x1, x2) + TOL and min(y1, y2) - TOL <= y <= max(y1, y2) + TOL:
            if abs((x2 - x1) * (y - y1) - (y2 - y1) * (x - x1)) < 1e-6:
                return True
        if (y1 > y) != (y2 > y):
            xc = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if x < xc:
                inside = not inside
    return inside


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    with open(argv[1], encoding="utf-8") as f:
        geo = json.load(f)
    pads = geo.get("pads", [])
    tracks = geo.get("tracks", [])
    vias = geo.get("vias", [])
    if not pads:
        print("no pads in geo file", file=sys.stderr)
        return 2

    uf = UF()
    for i in range(len(pads)):
        uf.add(("P", i))
    for i in range(len(tracks)):
        uf.add(("T", i))
    for i in range(len(vias)):
        uf.add(("V", i))

    for i, a in enumerate(tracks):
        for j in range(i + 1, len(tracks)):
            b = tracks[j]
            if a["layer"] != b["layer"]:
                continue
            lim = a["w"] / 2 + b["w"] / 2 + TOL
            hit = any(
                seg_pt_dist(a["x1"], a["y1"], a["x2"], a["y2"], x, y) <= lim
                for x, y in ((b["x1"], b["y1"]), (b["x2"], b["y2"]))
            ) or any(
                seg_pt_dist(b["x1"], b["y1"], b["x2"], b["y2"], x, y) <= lim
                for x, y in ((a["x1"], a["y1"]), (a["x2"], a["y2"]))
            )
            if hit:
                uf.union(("T", i), ("T", j))

    for i, t in enumerate(tracks):
        for j, p in enumerate(pads):
            if t["layer"] in layers_of_pad(p) and seg_hits_box(t, pad_box(p)):
                uf.union(("T", i), ("P", j))
        for j, v in enumerate(vias):
            if seg_pt_dist(t["x1"], t["y1"], t["x2"], t["y2"], v["x"], v["y"]) <= t["w"] / 2 + v["od"] / 2 + TOL:
                uf.union(("T", i), ("V", j))

    for i, p in enumerate(pads):
        bx0, bx1, by0, by1 = pad_box(p)
        for j, v in enumerate(vias):
            if bx0 - TOL <= v["x"] <= bx1 + TOL and by0 - TOL <= v["y"] <= by1 + TOL:
                uf.union(("P", i), ("V", j))

    pours = geo.get("pours") or []
    if pours:
        # 有铺铜数据就按数据判：铺铜是实体铜，落在它里面的同层同网络铜都算连上
        for k, q in enumerate(pours):
            uf.add(("U", k))
            net, layer, pts = q.get("net"), q.get("layer"), q.get("pts") or []
            if not net or not pts:
                continue
            for i, t in enumerate(tracks):
                if t.get("net") != net or t["layer"] != layer:
                    continue
                if any(pt_in_poly(x, y, pts) for x, y in
                       ((t["x1"], t["y1"]), (t["x2"], t["y2"]),
                        ((t["x1"] + t["x2"]) / 2, (t["y1"] + t["y2"]) / 2))):
                    uf.union(("U", k), ("T", i))
            for i, p in enumerate(pads):
                if p.get("net") != net or layer not in layers_of_pad(p):
                    continue
                if pt_in_poly(p["x"], p["y"], pts):
                    uf.union(("U", k), ("P", i))
            for i, v in enumerate(vias):
                if v.get("net") != net:
                    continue
                if pt_in_poly(v["x"], v["y"], pts):
                    uf.union(("U", k), ("V", i))
    else:
        # 旧案例的 geo.json 没有铺铜字段，退回原先的 GND 全域假设
        gnd_root = None
        for i, t in enumerate(tracks):
            if t.get("net") == "GND" and t["layer"] == 2:
                gnd_root = gnd_root or ("T", i)
                uf.union(gnd_root, ("T", i))
        for i, v in enumerate(vias):
            if v.get("net") == "GND":
                gnd_root = gnd_root or ("V", i)
                uf.union(gnd_root, ("V", i))
        for i, p in enumerate(pads):
            if p.get("net") == "GND" and p["layer"] == 12:
                gnd_root = gnd_root or ("P", i)
                uf.union(gnd_root, ("P", i))

    by_net = defaultdict(list)
    for i, p in enumerate(pads):
        if p.get("net"):
            by_net[p["net"]].append(i)

    split = []
    for net, idxs in sorted(by_net.items()):
        groups = defaultdict(list)
        for i in idxs:
            groups[uf.find(("P", i))].append(pads[i]["n"])
        if len(groups) > 1:
            parts = sorted(groups.values(), key=len, reverse=True)
            split.append((net, len(idxs), [len(g) for g in parts], parts[0]))

    total_pads = sum(len(v) for v in by_net.values())
    print(f"nets={len(by_net)}  pads={total_pads}")
    if split:
        print(f"FAIL: {len(split)} net(s) split")
        for net, n, sizes, main in split:
            print(f"  {net}: {n} pads -> groups {sizes}; main group {main}")
        return 1
    print(f"PASS: all {len(by_net)} nets fully connected")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
