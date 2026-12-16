#!/usr/bin/env python3
"""A4-a 网络连通性体检 —— 按真实几何建图，用并查集判定每个网络的焊盘是否全部连通。

用法:
    python verify/connectivity.py geo.json [-v]

    -v  打印每个未完整连通网络里每一组包含哪些焊盘（位号.脚号 + 坐标）。

把走线、焊盘、过孔当作图的节点，按下列规则连边：
    - 同层、**同网络**走线相交（含线宽容差）
    - 走线端点落在同网络焊盘包围盒内
    - 走线经过同网络过孔
    - 同网络焊盘与过孔重叠
    - 通孔焊盘同时属于顶层与底层
    - 同网络、同层、标记为可用填充（kind=fill）的铺铜：落在填充多边形内的同网铜与之相连

数据可信度与判定（不再有 GND 全域假设）
--------------------------------------
* 「未采集铺铜」与「采集完整且确无铺铜」是两件事。只有 `pourData.complete` 为 true
  才表示采集器确认铺铜数据完整；缺失该字段按「未知」处理。
* 只有铺铜边框（kind 缺省或 `border`）不能证明铜面连通 —— 边框只是边界，内部可能被避让挖空。
* `kind=fill` 但 `geometry=abnormal`（或顶点不足、越出板框）的填充记录不采用。
* 因此：网络内各焊盘已由明确同网铜连通 → CONNECTED；
  未连通但铺铜数据未知/不可用 → UNDETERMINED（不是 PASS，也不是断言断开）；
  数据完整且无可用铺铜、仍未连通 → DISCONNECTED。
* 异网铜的物理接触（同层重叠/相交）单列为 SUSPECT_SHORT（疑似短路），
  **不能**借异网铜证明同网连通。

退出码: 0 全部同网连通且无疑似短路；1 存在确认断开或疑似短路（数据已完整判定）；
        2 输入错误、或存在未能判定项（UNDETERMINED）；证据不足时不虚报 PASS。
"""
import math
import sys
from collections import defaultdict

from verr import InputError, print_input_errors, load_json_file, E_FILE, E_ARG_VALUE

TOL = 0.6
EPS = 1e-6
# 候选搜索可以带容差，但「实际导通证据」必须按几何间隙判定：
# gap <= EPS 才算接触；EPS < gap <= PRECISION 属于数值精度边界，只能判未定。
PRECISION = 1e-3
SUPPORTED_SHAPES = ("RECT", "OVAL", "ELLIPSE")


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
    """焊盘外接框 (x0, y0, x1, y1)，仅作候选初筛；不作为接触/导通证据。"""
    w, h = p["shape"][1], p["shape"][2]
    return p["x"] - w / 2, p["y"] - h / 2, p["x"] + w / 2, p["y"] + h / 2


def pad_shape_ok(p):
    """焊盘形状/旋转能否被本程序精确处理。返回 (bool, 原因)。"""
    sh = p.get("shape")
    if not isinstance(sh, (list, tuple)) or len(sh) < 3:
        return False, "shape 缺失或字段不足"
    kind = str(sh[0]).upper()
    if kind not in SUPPORTED_SHAPES:
        return False, f"不支持的形状 {sh[0]!r}"
    if len(sh) > 3 and isinstance(sh[3], (int, float)) and abs(sh[3]) > 1e-9:
        return False, f"带旋转角 {sh[3]}"
    try:
        w, h = float(sh[1]), float(sh[2])
    except (TypeError, ValueError):
        return False, "尺寸非数值"
    if not (math.isfinite(w) and math.isfinite(h)) or w <= 0 or h <= 0:
        return False, "尺寸非正或非有限"
    try:
        if not (math.isfinite(float(p["x"])) and math.isfinite(float(p["y"]))):
            return False, "坐标非有限"
    except (KeyError, TypeError, ValueError):
        return False, "坐标缺失或非数值"
    return True, ""


def _boxes_near(b1, b2, margin=0.0):
    """两个 bbox 的距离是否不超过 margin（只作初筛，不作为导通证据）。"""
    return not (b1[2] + margin < b2[0] or b2[2] + margin < b1[0]
                or b1[3] + margin < b2[1] or b2[3] + margin < b1[1])


def track_bbox(t):
    return (min(t["x1"], t["x2"]), min(t["y1"], t["y2"]),
            max(t["x1"], t["x2"]), max(t["y1"], t["y2"]))


def _track_bbox_w(t, extra=0.0):
    """走线（含半宽）的外接框，仅用于候选初筛。"""
    r = t["w"] / 2 + extra
    return (min(t["x1"], t["x2"]) - r, min(t["y1"], t["y2"]) - r,
            max(t["x1"], t["x2"]) + r, max(t["y1"], t["y2"]) + r)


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
    """通孔焊盘（layer=12）贯穿所有铜层。"""
    return set(VIA_LAYERS) if p.get("layer") == 12 else {p.get("layer")}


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
    """把一个网络的实体铜拆成可算距离的元素：焊盘/过孔当点加半径，走线当线段加半宽。"""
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
        out.append({"key": ("V", i), "tag": f"via#{i}", "pt": (v["x"], v["y"]),
                    "seg": None, "r": v.get("od", 0) / 2, "layers": set(VIA_LAYERS)})
    return out


def elem_gap(a, b):
    """两个铜元素之间的间隙（已扣掉各自半宽）。"""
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
    """两块铺铜是否连成一片：顶点互含，或边相交。"""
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


def board_bounds(geo):
    b = geo.get("board") or {}
    w, h = b.get("w"), b.get("h")
    if isinstance(w, (int, float)) and isinstance(h, (int, float)) and w > 0 and h > 0:
        return 0.0, 0.0, float(w), float(h)
    xs, ys = [], []
    for poly in geo.get("outline") or []:
        pts = (poly or {}).get("polygon") if isinstance(poly, dict) else None
        if not pts:
            continue
        i = 0
        while i + 1 < len(pts):
            if isinstance(pts[i], (int, float)) and isinstance(pts[i + 1], (int, float)):
                xs.append(pts[i]); ys.append(pts[i + 1]); i += 2
            else:
                i += 1
    if xs:
        return min(xs), min(ys), max(xs), max(ys)
    return None


def pour_usable(geo, q, bounds):
    """返回 (是否可作为导通证据, 原因)。边框不是铜面，不能证明连通。"""
    kind = q.get("kind") or "border"
    if kind != "fill":
        return False, "仅有铺铜边框（不能证明铜面连续）"
    if str(q.get("geometry", "")).lower() in ("abnormal", "bad", "invalid"):
        return False, "填充记录几何异常，不采用"
    pts = q.get("pts") or []
    if len(pts) < 3:
        return False, "填充多边形顶点不足，几何异常"
    if bounds:
        x0, y0, x1, y1 = bounds
        m = 0.01
        for px, py in pts:
            if not isinstance(px, (int, float)) or not isinstance(py, (int, float)):
                return False, "填充坐标非数值，几何异常"
            if px < x0 - m or px > x1 + m or py < y0 - m or py > y1 + m:
                return False, "填充几何越出板框，异常"
    return True, ""


def _pad_parts(p):
    """返回 (形状, 中心 x, y, 半宽, 半高)。形状统一大写。"""
    sh = p.get("shape") or ["RECT", 0, 0]
    kind = str(sh[0]).upper()
    w = float(sh[1]) if len(sh) > 1 else 0.0
    h = float(sh[2]) if len(sh) > 2 else 0.0
    return kind, float(p["x"]), float(p["y"]), w / 2, h / 2


def pad_point_gap(p, x, y):
    """点到焊盘实体的最短距离；点在焊盘内返回 0。支持 RECT / OVAL / ELLIPSE。"""
    kind, cx, cy, a, b = _pad_parts(p)
    dx, dy = x - cx, y - cy
    if kind == "ELLIPSE":
        if a <= 0 or b <= 0:
            return 0.0
        if (dx / a) ** 2 + (dy / b) ** 2 <= 1.0:
            return 0.0
        if abs(a - b) <= 1e-9:  # 圆：精确解
            return max(0.0, (dx * dx + dy * dy) ** 0.5 - a)
        # 一般椭圆：粗扫 + 黄金分割细化参数角，精度约 1e-4 mil
        best_t, best_d = 0.0, None
        n = 64
        for k in range(n):
            t = 2 * 3.141592653589793 * k / n
            ex, ey = cx + a * math.cos(t), cy + b * math.sin(t)
            d = (x - ex) ** 2 + (y - ey) ** 2
            if best_d is None or d < best_d:
                best_t, best_d = t, d
        lo, hi = best_t - 2 * 3.141592653589793 / n, best_t + 2 * 3.141592653589793 / n
        gr = (5 ** 0.5 - 1) / 2

        def d2(t):
            ex, ey = cx + a * math.cos(t), cy + b * math.sin(t)
            return (x - ex) ** 2 + (y - ey) ** 2

        c = hi - gr * (hi - lo)
        d = lo + gr * (hi - lo)
        fc, fd = d2(c), d2(d)
        for _ in range(60):
            if fc < fd:
                hi, d, fd = d, c, fc
                c = hi - gr * (hi - lo)
                fc = d2(c)
            else:
                lo, c, fc = c, d, fd
                d = lo + gr * (hi - lo)
                fd = d2(d)
        return max(0.0, d2((lo + hi) / 2) ** 0.5)
    if kind == "OVAL":
        if a <= 0 or b <= 0:
            return 0.0
        r = min(a, b)
        if a >= b:
            half = a - r
            d = seg_pt_dist(cx - half, cy, cx + half, cy, x, y)
        else:
            half = b - r
            d = seg_pt_dist(cx, cy - half, cx, cy + half, x, y)
        return max(0.0, d - r)
    # RECT（含未知/缺省形状，按矩形处理）
    bx0, bx1, by0, by1 = cx - a, cx + a, cy - b, cy + b
    ddx = max(bx0 - x, 0.0, x - bx1)
    ddy = max(by0 - y, 0.0, y - by1)
    return (ddx * ddx + ddy * ddy) ** 0.5


def track_pad_gap(t, p):
    """走线中心线到焊盘实体的最短距离（未扣走线半宽）。"""
    x1, y1, x2, y2 = t["x1"], t["y1"], t["x2"], t["y2"]

    def gap(u):
        return pad_point_gap(p, x1 + u * (x2 - x1), y1 + u * (y2 - y1))

    if gap(0.0) == 0.0 or gap(1.0) == 0.0:
        return 0.0
    # 点到凸集距离沿线段是凸函数，三分法足够
    lo, hi = 0.0, 1.0
    for _ in range(60):
        m1 = lo + (hi - lo) / 3
        m2 = hi - (hi - lo) / 3
        if gap(m1) < gap(m2):
            hi = m2
        else:
            lo = m1
    return gap((lo + hi) / 2)


def _gap_state(g):
    """把间隙转成接触状态：contact / near（精度边界）/ open / unknown。"""
    if g is None:
        return "unknown"
    if g <= EPS:
        return "contact"
    if g <= PRECISION:
        return "near"
    return "open"


def _pad_boundary(p, n=240):
    """焊盘边界采样点（RECT 取四角，OVAL/ELLIPSE 取闭合轮廓采样）。"""
    kind, cx, cy, a, b = _pad_parts(p)
    if kind == "ELLIPSE":
        return [(cx + a * math.cos(2 * math.pi * k / n), cy + b * math.sin(2 * math.pi * k / n))
                for k in range(n)]
    if kind == "OVAL":
        r = min(a, b)
        pts = []
        if a >= b:
            half = a - r
            for k in range(n // 2 + 1):
                t = -math.pi / 2 + math.pi * k / (n // 2)
                pts.append((cx + half + r * math.cos(t), cy + r * math.sin(t)))
            for k in range(n // 2 + 1):
                t = math.pi / 2 + math.pi * k / (n // 2)
                pts.append((cx - half + r * math.cos(t), cy + r * math.sin(t)))
        else:
            half = b - r
            for k in range(n // 2 + 1):
                t = math.pi * k / (n // 2)
                pts.append((cx + r * math.cos(t), cy + half + r * math.sin(t)))
            for k in range(n // 2 + 1):
                t = math.pi + math.pi * k / (n // 2)
                pts.append((cx + r * math.cos(t), cy - half + r * math.sin(t)))
        return pts
    return [(cx - a, cy - b), (cx + a, cy - b), (cx + a, cy + b), (cx - a, cy + b)]


def pads_touch(p1, p2):
    """两个焊盘是否物理接触：严格按形状（矩形/椭圆/胶囊）计算，不用外接矩形。"""
    k1, _, _, a1, b1 = _pad_parts(p1)
    k2, _, _, a2, b2 = _pad_parts(p2)
    if k1 == "RECT" and k2 == "RECT":
        x1, y1, w1, h1 = _pad_parts(p1)[1:]
        x2, y2, w2, h2 = _pad_parts(p2)[1:]
        dx = max((x1 - w1) - (x2 + w2), (x2 - w2) - (x1 + w1), 0.0)
        dy = max((y1 - h1) - (y2 + h2), (y2 - h2) - (y1 + h1), 0.0)
        return (dx * dx + dy * dy) ** 0.5 <= EPS
    if pad_point_gap(p2, p1["x"], p1["y"]) <= EPS or pad_point_gap(p1, p2["x"], p2["y"]) <= EPS:
        return True
    for x, y in _pad_boundary(p1):
        if pad_point_gap(p2, x, y) <= EPS:
            return True
    for x, y in _pad_boundary(p2):
        if pad_point_gap(p1, x, y) <= EPS:
            return True
    return False


def _elem_bbox(e):
    if e["kind"] == "track":
        t = e["ref"]; r = t["w"] / 2
        return (min(t["x1"], t["x2"]) - r, min(t["y1"], t["y2"]) - r,
                max(t["x1"], t["x2"]) + r, max(t["y1"], t["y2"]) + r)
    if e["kind"] == "pad":
        return pad_box(e["ref"])
    v = e["ref"]; r = v.get("od", 0) / 2
    return (v["x"] - r, v["y"] - r, v["x"] + r, v["y"] + r)


def _touch(a, b):
    """两种铜元素是否物理接触（同层已在外部判断）。"""
    for e in (a, b):
        if e["kind"] == "pad" and not pad_shape_ok(e["ref"])[0]:
            return False
    if a["kind"] == "track" and b["kind"] == "track":
        t1, t2 = a["ref"], b["ref"]
        d = _seg_seg_dist((t1["x1"], t1["y1"], t1["x2"], t1["y2"]),
                          (t2["x1"], t2["y1"], t2["x2"], t2["y2"]))
        return d <= t1["w"] / 2 + t2["w"] / 2 + EPS
    if a["kind"] == "track" and b["kind"] == "pad":
        t, p = a["ref"], b["ref"]
        return track_pad_gap(t, p) <= t["w"] / 2 + EPS
    if a["kind"] == "pad" and b["kind"] == "track":
        return _touch(b, a)
    if a["kind"] == "track" and b["kind"] == "via":
        t, v = a["ref"], b["ref"]
        return seg_pt_dist(t["x1"], t["y1"], t["x2"], t["y2"], v["x"], v["y"]) <= t["w"] / 2 + v.get("od", 0) / 2 + EPS
    if a["kind"] == "via" and b["kind"] == "track":
        return _touch(b, a)
    if a["kind"] == "pad" and b["kind"] == "pad":
        return pads_touch(a["ref"], b["ref"])
    if a["kind"] == "pad" and b["kind"] == "via":
        p, v = a["ref"], b["ref"]
        return pad_point_gap(p, v["x"], v["y"]) <= v.get("od", 0) / 2 + EPS
    if a["kind"] == "via" and b["kind"] == "pad":
        return _touch(b, a)
    if a["kind"] == "via" and b["kind"] == "via":
        v1, v2 = a["ref"], b["ref"]
        d = ((v1["x"] - v2["x"]) ** 2 + (v1["y"] - v2["y"]) ** 2) ** 0.5
        return d <= v1.get("od", 0) / 2 + v2.get("od", 0) / 2 + EPS
    return False


def _contact_where(a, b):
    def mid(e):
        if e["kind"] == "track":
            t = e["ref"]
            return ((t["x1"] + t["x2"]) / 2, (t["y1"] + t["y2"]) / 2)
        return (e["ref"]["x"], e["ref"]["y"])
    l = sorted((a["layers"] & b["layers"]))[0]
    x, y = mid(a)
    return f"layer={l} 约({x:.0f},{y:.0f})"


def find_short_contacts(geo):
    """不同网络铜元素之间的物理接触（同层）。返回 [{nets, count, where}]。

    只检查走线 / 焊盘 / 过孔；铺铜填充未纳入（当前数据不可信，见 08 号报告）。
    """
    elems = []
    for t in geo.get("tracks") or []:
        if t.get("net"):
            elems.append({"kind": "track", "ref": t, "net": t["net"], "layers": {t["layer"]}})
    for p in geo.get("pads") or []:
        if p.get("net") and pad_shape_ok(p)[0]:
            elems.append({"kind": "pad", "ref": p, "net": p["net"], "layers": layers_of_pad(p)})
    for v in geo.get("vias") or []:
        if v.get("net"):
            elems.append({"kind": "via", "ref": v, "net": v["net"], "layers": set(VIA_LAYERS)})

    packed = []
    for e in elems:
        bb = _elem_bbox(e)
        e["bb"] = bb
        packed.append((bb[0], bb[2], e))
    packed.sort(key=lambda x: x[0])

    found = {}
    for i in range(len(packed)):
        minx_i, maxx_i, a = packed[i]
        for j in range(i + 1, len(packed)):
            minx_j, maxx_j, b = packed[j]
            if minx_j > maxx_i + EPS:
                break
            if a["net"] == b["net"] or not (a["layers"] & b["layers"]):
                continue
            ab, bb = a["bb"], b["bb"]
            if not (ab[0] <= bb[2] + EPS and bb[0] <= ab[2] + EPS
                    and ab[1] <= bb[3] + EPS and bb[1] <= ab[3] + EPS):
                continue
            if _touch(a, b):
                key = tuple(sorted((a["net"], b["net"])))
                if key not in found:
                    found[key] = {"nets": key, "count": 0, "where": _contact_where(a, b)}
                found[key]["count"] += 1
    return [found[k] for k in sorted(found)]


def main(argv):
    args = [a for a in argv[1:] if not a.startswith("-")]
    verbose = any(a in ("-v", "--detail", "--verbose") for a in argv[1:])
    try:
        unknown_flags = [a for a in argv[1:] if a.startswith("-") and a not in ("-v", "--detail", "--verbose")]
        if unknown_flags:
            raise InputError(E_ARG_VALUE, "argv", f"未知参数：{unknown_flags[0]}", "可用参数：-v")
        if not args:
            print(__doc__)
            return 2
        geo = load_json_file(args[0], "geo")
    except InputError as e:
        print_input_errors(e)
        return 2

    global N_LAYERS, VIA_LAYERS
    try:
        N_LAYERS = int(geo.get("nLayers") or 2)
    except (TypeError, ValueError):
        N_LAYERS = 2
    VIA_LAYERS = set(range(1, N_LAYERS + 1))
    pads = geo.get("pads", [])
    tracks = geo.get("tracks", [])
    vias = geo.get("vias", [])
    pours = geo.get("pours") or []
    if not pads:
        print_input_errors(InputError(E_FILE, "pads", "geo 里没有焊盘（pads 为空），无法判定连通性",
                                       "确认 geo 文件完整。"))
        return 2

    uf = UF()
    for i in range(len(pads)):
        uf.add(("P", i))
    for i in range(len(tracks)):
        uf.add(("T", i))
    for i in range(len(vias)):
        uf.add(("V", i))

    # 0) 焊盘几何可判定性：不支持的形状/旋转不参与并组，其网络必须判未定而非 PASS
    pad_bad = {}
    for j, p in enumerate(pads):
        ok, why = pad_shape_ok(p)
        if not ok:
            pad_bad[j] = why
    unverifiable = defaultdict(set)
    for j, why in pad_bad.items():
        net = pads[j].get("net")
        if net:
            unverifiable[net].add(f"焊盘 {pads[j].get('d') or '?'}.{pads[j].get('n')} {why}")

    near = defaultdict(set)

    def note_near(net, what):
        if net:
            near[net].add(what)

    # 1) 同网络、同层走线-走线：bbox+TOL 只作候选初筛，是否导通按真实间隙判定
    for i, a in enumerate(tracks):
        for j in range(i + 1, len(tracks)):
            b = tracks[j]
            if a["layer"] != b["layer"] or a.get("net") != b.get("net"):
                continue
            if not _boxes_near(_track_bbox_w(a), _track_bbox_w(b), TOL):
                continue
            d = _seg_seg_dist((a["x1"], a["y1"], a["x2"], a["y2"]),
                              (b["x1"], b["y1"], b["x2"], b["y2"]))
            g = d - a["w"] / 2 - b["w"] / 2
            st = _gap_state(g)
            if st == "contact":
                uf.union(("T", i), ("T", j))
            elif st == "near":
                note_near(a.get("net"), f"同层走线间隙 {g:.4g} mil 处于数值精度边界")

    # 2) 走线-焊盘 / 走线-过孔 / 焊盘-过孔（同网络）：先初筛，再按真实形状/间隙判定
    for i, t in enumerate(tracks):
        tbb = _track_bbox_w(t)
        for j, p in enumerate(pads):
            if t.get("net") != p.get("net"):
                continue
            if t["layer"] not in layers_of_pad(p):
                continue
            if j in pad_bad or not _boxes_near(tbb, pad_box(p), TOL):
                continue
            g = track_pad_gap(t, p) - t["w"] / 2
            st = _gap_state(g)
            if st == "contact":
                uf.union(("T", i), ("P", j))
            elif st == "near":
                note_near(t.get("net"), f"走线与焊盘 {p.get('d') or '?'}.{p.get('n')} 间隙 {g:.4g} mil 处于数值精度边界")
        for j, v in enumerate(vias):
            if t.get("net") != v.get("net"):
                continue
            if not _boxes_near(tbb, (v["x"], v["y"], v["x"], v["y"]), TOL):
                continue
            d = seg_pt_dist(t["x1"], t["y1"], t["x2"], t["y2"], v["x"], v["y"])
            g = d - t["w"] / 2 - v.get("od", 0) / 2
            st = _gap_state(g)
            if st == "contact":
                uf.union(("T", i), ("V", j))
            elif st == "near":
                note_near(t.get("net"), f"走线与过孔间隙 {g:.4g} mil 处于数值精度边界")

    for i, p in enumerate(pads):
        if i in pad_bad:
            continue
        for j, v in enumerate(vias):
            if p.get("net") != v.get("net"):
                continue
            if not _boxes_near(pad_box(p), (v["x"], v["y"], v["x"], v["y"]), TOL):
                continue
            g = pad_point_gap(p, v["x"], v["y"]) - v.get("od", 0) / 2
            st = _gap_state(g)
            if st == "contact":
                uf.union(("P", i), ("V", j))
            elif st == "near":
                note_near(p.get("net"), f"焊盘 {p.get('d') or '?'}.{p.get('n')} 与过孔间隙 {g:.4g} mil 处于数值精度边界")

    # 3) 铺铜：先检查采集完整性，再只对「完整且几何可用」的 kind=fill 并组；
    #    边框 / 异常 / 完整性未知的铺铜一律不作为导通证据
    pd = geo.get("pourData")
    complete = isinstance(pd, dict) and pd.get("complete") is True
    bounds = board_bounds(geo)
    pour_states = []
    for k, q in enumerate(pours):
        usable, why = pour_usable(geo, q, bounds)
        pour_states.append((k, q, usable, why))

    active_pours = [(k, q) for k, q, usable, _ in pour_states if usable and complete]
    for k, q in active_pours:
        uf.add(("U", k))

    for idx, (k, q) in enumerate(active_pours):
        net, layer, pts = q.get("net"), q.get("layer"), q.get("pts") or []
        if not net or not pts:
            continue
        for k2, q2 in active_pours[idx + 1:]:
            if q2.get("net") == net and q2.get("layer") == layer and polys_touch(pts, q2.get("pts") or []):
                uf.union(("U", k), ("U", k2))
        for i, t in enumerate(tracks):
            if t.get("net") != net or t["layer"] != layer:
                continue
            if any(pt_in_poly(x, y, pts) for x, y in
                   ((t["x1"], t["y1"]), (t["x2"], t["y2"]),
                    ((t["x1"] + t["x2"]) / 2, (t["y1"] + t["y2"]) / 2))):
                uf.union(("U", k), ("T", i))
        for i, p in enumerate(pads):
            if i in pad_bad or p.get("net") != net or layer not in layers_of_pad(p):
                continue
            if pt_in_poly(p["x"], p["y"], pts):
                uf.union(("U", k), ("P", i))
        for i, v in enumerate(vias):
            if v.get("net") != net:
                continue
            if pt_in_poly(v["x"], v["y"], pts):
                uf.union(("U", k), ("V", i))

    # 4) 逐网络判定：显式同网铜已证明连通即 CONNECTED（不受无关铺铜缺失影响）
    by_net = defaultdict(list)
    for i, p in enumerate(pads):
        if p.get("net"):
            by_net[p["net"]].append(i)

    total_pads = sum(len(v) for v in by_net.values())
    print(f"nets={len(by_net)}  pads={total_pads}  pours={len(pours)}  pourData.complete={complete}")

    statuses = []
    for net, idxs in sorted(by_net.items()):
        groups = defaultdict(list)
        for i in idxs:
            groups[uf.find(("P", i))].append(i)
        if unverifiable.get(net):
            reasons = ["存在无法精确判定的焊盘几何：" + "；".join(sorted(unverifiable[net]))]
            if len(groups) > 1 and not complete:
                reasons.append("铺铜数据未采集或完整性未知（pourData.complete 不为 true）")
            statuses.append((net, "UNDETERMINED", list(groups.values()), reasons))
            continue
        if len(groups) == 1:
            statuses.append((net, "CONNECTED", list(groups.values()), []))
            continue
        reasons = []
        if not complete:
            reasons.append("铺铜数据未采集或完整性未知（pourData.complete 不为 true）")
        unusable = [st for st in pour_states if st[1].get("net") == net and not st[2]]
        if unusable:
            whys = sorted({st[3] for st in unusable})
            reasons.append("不可用铺铜记录：" + "；".join(whys))
        if near.get(net):
            reasons.append("间距处于数值精度边界，无法确认是否接触：" + "；".join(sorted(near[net])))
        status = "UNDETERMINED" if reasons else "DISCONNECTED"
        statuses.append((net, status, list(groups.values()), reasons))

    shorts = find_short_contacts(geo)

    und = [s for s in statuses if s[1] == "UNDETERMINED"]
    dis = [s for s in statuses if s[1] == "DISCONNECTED"]
    con = [s for s in statuses if s[1] == "CONNECTED"]

    if shorts:
        for sh in shorts:
            print(f"SUSPECT_SHORT: {sh['nets'][0]} <-> {sh['nets'][1]}  物理接触 {sh['count']} 处（{sh['where']}）"
                  f" —— 异网铜不能作为同网连通证据")
    if con:
        print(f"CONNECTED: {len(con)} 个网络由同网铜连通")
    if und:
        print(f"UNDETERMINED: {len(und)} 个网络无法确认是否连通（不判 PASS）：")
        for net, _, groups, reasons in und:
            print(f"  {net}: 焊盘分成 {len(groups)} 组 {sorted((len(g) for g in groups), reverse=True)}；原因："
                  + "；".join(reasons))
            if verbose:
                for k, grp in enumerate(groups):
                    desc = ", ".join(
                        f"{pads[i].get('d') or '?'}.{pads[i]['n']}"
                        f"@({pads[i]['x']:.1f},{pads[i]['y']:.1f})L{pads[i]['layer']}"
                        for i in grp)
                    print(f"      [group {k}] {desc}")
    if dis:
        print(f"FAIL: {len(dis)} 个网络存在未连通的焊盘组（数据完整且无可用铺铜）：")
        for net, _, groups, _ in dis:
            parts = sorted((list(g) for g in groups), key=len, reverse=True)
            print(f"  {net}: {len(by_net[net])} pads -> groups {[len(g) for g in parts]}；"
                  f"主组 {[pads[i]['n'] for i in parts[0]]}")
            if verbose:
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
                    print(line)

    if und:
        return 2
    if dis or shorts:
        return 1
    print(f"PASS: all {len(by_net)} nets connected by same-net copper")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
