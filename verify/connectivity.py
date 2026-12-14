#!/usr/bin/env python3
"""A4-a 网络连通性体检 —— 按真实几何建图，用并查集判定每个网络的焊盘是否全部连通。

用法:
    python verify/connectivity.py geo.json [-v]

    -v  打印每个分裂网络里每一组包含哪些焊盘（位号.脚号 + 坐标），
        用来判断断的是不是「本来就没画完」的那几个脚。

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


N_LAYERS = 2          # 由 geo 的 nLayers 字段给出；缺省按 2 层板
VIA_LAYERS = {1, 2}


def layers_of_pad(p):
    """通孔焊盘（layer=12）贯穿所有铜层。四层板上要连到内层，不能写死 {1,2}。"""
    return set(VIA_LAYERS) if p["layer"] == 12 else {p["layer"]}


def _seg_seg_dist(a, b):
    """两条线段之间的最短距离（含跨立判定）。"""
    (x1, y1, x2, y2), (x3, y3, x4, y4) = a, b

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


def copper_elems(geo, net):
    """把一个网络的实体铜拆成可算距离的元素：焊盘/过孔当点加半径，走线当线段加半宽。

    只收「画出来的铜」，不含铺铜 —— 铺铜是区域，单独按孤岛报。
    key 与并查集节点同名，方便回查它属于哪一组。
    """
    out = []
    for i, p in enumerate(geo.get("pads") or []):
        if p.get("net") != net:
            continue
        sh = p.get("shape") or ["RECT", 0, 0, 0]
        r = min(sh[1], sh[2]) / 2 if len(sh) > 2 else 0.0
        out.append({"key": ("P", i), "tag": f"{p.get('d') or '?'}.{p['n']}",
                    "pt": (p["x"], p["y"]), "seg": None, "r": r,
                    "layers": layers_of_pad(p)})
    for i, t in enumerate(geo.get("tracks") or []):
        if t.get("net") != net:
            continue
        out.append({"key": ("T", i), "tag": f"track#{i}",
                    "pt": None, "seg": (t["x1"], t["y1"], t["x2"], t["y2"]),
                    "r": t["w"] / 2, "layers": {t["layer"]}})
    for i, v in enumerate(geo.get("vias") or []):
        if v.get("net") != net:
            continue
        out.append({"key": ("V", i), "tag": f"via#{i}", "pt": (v["x"], v["y"]), "seg": None,
                    "r": v.get("od", 0) / 2, "layers": set(VIA_LAYERS)})
    return out


def elem_gap(a, b):
    """两个铜元素之间的间隙（已扣掉各自半宽）。同层才算能短接，这里不看层，
    只回答「还差多少距离才碰上」。"""
    if a["seg"] and b["seg"]:
        d = _seg_seg_dist(a["seg"], b["seg"])
    elif a["seg"]:
        d = seg_pt_dist(a["seg"][0], a["seg"][1], a["seg"][2], a["seg"][3], *b["pt"])
    elif b["seg"]:
        d = seg_pt_dist(b["seg"][0], b["seg"][1], b["seg"][2], b["seg"][3], *a["pt"])
    else:
        d = ((a["pt"][0] - b["pt"][0]) ** 2 + (a["pt"][1] - b["pt"][1]) ** 2) ** 0.5
    return max(0.0, d - a["r"] - b["r"])



def seg_intersect(a, b):
    """两线段是否真正交叉（端点相接不算，交给点在多边形内判）。"""
    (x1, y1), (x2, y2) = a
    (x3, y3), (x4, y4) = b

    def cross(ox, oy, ax, ay, bx, by):
        return (ax - ox) * (by - oy) - (ay - oy) * (bx - ox)

    d1 = cross(x3, y3, x4, y4, x1, y1)
    d2 = cross(x3, y3, x4, y4, x2, y2)
    d3 = cross(x1, y1, x2, y2, x3, y3)
    d4 = cross(x1, y1, x2, y2, x4, y4)
    return ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0))


def polys_touch(a, b):
    """两块铺铜是否连成一片：顶点互含，或边相交。

    EasyEDA 里一块大铜皮常被切成好几块 POUR 记录（避让走线后必然断开），
    它们彼此共边，物理上就是同一块铜 —— 不判这一步会把整板网络全报成断。
    """
    if not a or not b:
        return False
    for x, y in a:
        if pt_in_poly(x, y, b):
            return True
    for x, y in b:
        if pt_in_poly(x, y, a):
            return True
    ea = [(a[i], a[(i + 1) % len(a)]) for i in range(len(a))]
    eb = [(b[i], b[(i + 1) % len(b)]) for i in range(len(b))]
    return any(seg_intersect(p, q) for p in ea for q in eb)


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
    args = [a for a in argv[1:] if not a.startswith("-")]
    verbose = any(a in ("-v", "--detail", "--verbose") for a in argv[1:])
    if not args:
        print(__doc__)
        return 2
    with open(args[0], encoding="utf-8") as f:
        geo = json.load(f)
    global N_LAYERS, VIA_LAYERS
    N_LAYERS = int(geo.get("nLayers") or 2)
    VIA_LAYERS = set(range(1, N_LAYERS + 1))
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
        for k, q in enumerate(pours):
            net, layer, pts = q.get("net"), q.get("layer"), q.get("pts") or []
            if not net or not pts:
                continue
            for k2 in range(k + 1, len(pours)):
                q2 = pours[k2]
                if q2.get("net") != net or q2.get("layer") != layer:
                    continue
                if polys_touch(pts, q2.get("pts") or []):
                    uf.union(("U", k), ("U", k2))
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
            groups[uf.find(("P", i))].append(i)
        if len(groups) > 1:
            parts = sorted(groups.values(), key=len, reverse=True)
            split.append((net, idxs, parts))

    total_pads = sum(len(v) for v in by_net.values())
    print(f"nets={len(by_net)}  pads={total_pads}")
    if split:
        print(f"FAIL: {len(split)} net(s) split")
        for net, idxs, parts in split:
            print(f"  {net}: {len(idxs)} pads -> groups {[len(g) for g in parts]}; "
                  f"main group {[pads[i]['n'] for i in parts[0]]}")
            if not verbose:
                continue
            elems = copper_elems(geo, net)
            for k, grp in enumerate(parts):
                tag = "main" if k == 0 else "isolated"
                desc = ", ".join(
                    f"{pads[i].get('d') or '?'}.{pads[i]['n']}"
                    f"@({pads[i]['x']:.1f},{pads[i]['y']:.1f})L{pads[i]['layer']}"
                    for i in grp)
                line = f"      [{tag}] {desc}"
                if k == 0:
                    print(line)
                    continue
                # 这一组离主组最近的那块铜，隔多远
                mine = uf.find(("P", grp[0]))
                own, other = [], []
                for e in elems:
                    (own if uf.find(e["key"]) == mine else other).append(e)
                best = None
                for a in own:
                    for b in other:
                        g = elem_gap(a, b)
                        if best is None or g < best[0]:
                            best = (g, a["tag"], b["tag"])
                if best:
                    line += f"  最近断开处: 距主组 {best[0]:.1f} mil ({best[1]} ↔ {best[2]})"
                isl = [k2 for k2, q in enumerate(pours)
                       if q.get("net") == net and pt_in_poly(pads[grp[0]]["x"], pads[grp[0]]["y"], q.get("pts") or [])]
                if isl:
                    line += f"  所在同网铺铜: {', '.join('#%d' % k2 for k2 in isl)}"
                print(line)
        return 1
    print(f"PASS: all {len(by_net)} nets fully connected")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
