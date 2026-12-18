#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""VoltReach V0.4 PCB 回读校验：引脚-焊盘映射、布局、实际铜几何连通性、路径/分支提取、
DRC 完整性、预保存/重开后比较。只用标准库；不依赖 EDA 进程，不依赖图片识别。"""
from __future__ import annotations

import copy
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

SCHEMA_REPORT = "voltreach.pcb.report.v1"
SCHEMA_SYNC = "voltreach.pcb.sync.v1"
EPS = 1e-6


def _finite_number(v):
    """仅接受有限实数（排除 bool/str/None/NaN/Inf）；无效返回 None。"""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    f = float(v)
    return f if math.isfinite(f) else None


# ---------------------------------------------------------------------------
# 基础几何
# ---------------------------------------------------------------------------
def rot_norm(r):
    f = _finite_number(r if r is not None else 0)
    if f is None:
        return None
    return int(round(f)) % 360


def _int_or_none(v):
    f = _finite_number(v)
    return int(f) if f is not None and int(f) == f else None


def _pad_size(p):
    shape = p.get("pad") or p.get("shape") or ["RECT", 0, 0, 0]
    shp = shape[0] if isinstance(shape, (list, tuple)) else str(shape)
    if isinstance(shape, (list, tuple)) and len(shape) >= 3:
        w, h = float(shape[1]), float(shape[2])
    else:
        w = h = float(p.get("size", [0, 0])[0])
    if rot_norm(p.get("rotation", 0)) in (90, 270):
        w, h = h, w
    return shp, w, h


def _pt_seg_dist(px, py, x1, y1, x2, y2):
    vx, vy = x2 - x1, y2 - y1
    L2 = vx * vx + vy * vy
    if L2 <= 1e-12:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * vx + (py - y1) * vy) / L2))
    return math.hypot(px - (x1 + t * vx), py - (y1 + t * vy))


def _seg_hit(ax, ay, bx, by, cx, cy, dx, dy):
    def cross(px, py, qx, qy, rx, ry):
        return (qx - px) * (ry - py) - (qy - py) * (rx - px)
    def on(px, py, qx, qy, rx, ry):
        return min(px, qx) - EPS <= rx <= max(px, qx) + EPS and min(py, qy) - EPS <= ry <= max(py, qy) + EPS
    d1 = cross(cx, cy, dx, dy, ax, ay); d2 = cross(cx, cy, dx, dy, bx, by)
    d3 = cross(ax, ay, bx, by, cx, cy); d4 = cross(ax, ay, bx, by, dx, dy)
    if ((d1 > EPS and d2 < -EPS) or (d1 < -EPS and d2 > EPS)) and ((d3 > EPS and d4 < -EPS) or (d3 < -EPS and d4 > EPS)):
        return True
    if abs(d1) <= EPS and on(cx, cy, dx, dy, ax, ay): return True
    if abs(d2) <= EPS and on(cx, cy, dx, dy, bx, by): return True
    if abs(d3) <= EPS and on(ax, ay, bx, by, cx, cy): return True
    if abs(d4) <= EPS and on(ax, ay, bx, by, dx, dy): return True
    return False


def _seg_seg_dist(a, b):
    ax, ay, bx, by = a
    cx, cy, dx, dy = b
    if _seg_hit(ax, ay, bx, by, cx, cy, dx, dy):
        return 0.0
    return min(_pt_seg_dist(ax, ay, cx, cy, dx, dy), _pt_seg_dist(bx, by, cx, cy, dx, dy),
               _pt_seg_dist(cx, cy, ax, ay, bx, by), _pt_seg_dist(dx, dy, ax, ay, bx, by))


def _seg_rect_dist(x1, y1, x2, y2, xmin, ymin, xmax, ymax):
    if xmin <= x1 <= xmax and ymin <= y1 <= ymax:
        return 0.0
    if xmin <= x2 <= xmax and ymin <= y2 <= ymax:
        return 0.0
    edges = [(xmin, ymin, xmax, ymin), (xmax, ymin, xmax, ymax), (xmax, ymax, xmin, ymax), (xmin, ymax, xmin, ymin)]
    return min(_seg_seg_dist((x1, y1, x2, y2), e) for e in edges)


def _pad_rect(p):
    shp, w, h = _pad_size(p)
    x, y = float(p["x"]), float(p["y"])
    if shp == "ELLIPSE":
        # 椭圆/圆按外接正方形近似仅用于包含/接触判断；J TH 焊盘为圆角近似
        return x - w / 2.0, y - h / 2.0, x + w / 2.0, y + h / 2.0
    return x - w / 2.0, y - h / 2.0, x + w / 2.0, y + h / 2.0


def _pad_net(p):
    n = p.get("net")
    return n if n else None


def _line_len(l):
    return math.hypot(float(l["x2"]) - float(l["x1"]), float(l["y2"]) - float(l["y1"]))


def _line_dict(l):
    x1, y1, x2, y2, w = (_finite_number(l.get(k)) for k in ("x1", "y1", "x2", "y2", "width"))
    layer = _finite_number(l.get("layer"))
    d = {"id": l.get("id"), "net": l.get("net"),
         "layer": int(layer) if layer is not None else l.get("layer"),
         "width": w if w is not None else l.get("width"),
         "x1": x1 if x1 is not None else l.get("x1"), "y1": y1 if y1 is not None else l.get("y1"),
         "x2": x2 if x2 is not None else l.get("x2"), "y2": y2 if y2 is not None else l.get("y2")}
    d["length"] = round(math.hypot(x2 - x1, y2 - y1), 4) if None not in (x1, y1, x2, y2) else None
    return d


def validate_geometry(readback):
    """建图前几何合法性检查：非有限/非正/类型无效的线宽、坐标、孔径、外径等一律拦截。"""
    errors = []
    comps = readback.get("components") or []
    pads = readback.get("pads") or []
    lines = readback.get("lines") or []
    vias = readback.get("vias") or []
    for c in comps:
        if not isinstance(c, dict):
            errors.append("器件记录类型无效：%r" % (type(c).__name__,)); continue
        if _finite_number(c.get("x")) is None or _finite_number(c.get("y")) is None:
            errors.append("器件 %s 坐标无效：x=%r y=%r" % (c.get("designator"), c.get("x"), c.get("y")))
        if c.get("rotation") is not None and _finite_number(c.get("rotation")) is None:
            errors.append("器件 %s 旋转值无效：%r" % (c.get("designator"), c.get("rotation")))
    for p in pads:
        if not isinstance(p, dict):
            errors.append("焊盘记录类型无效：%r" % (type(p).__name__,)); continue
        if _finite_number(p.get("x")) is None or _finite_number(p.get("y")) is None:
            errors.append("焊盘 %s 坐标无效：x=%r y=%r" % (p.get("id"), p.get("x"), p.get("y")))
        shape = p.get("pad")
        if isinstance(shape, (list, tuple)) and len(shape) >= 3:
            sw, sh = _finite_number(shape[1]), _finite_number(shape[2])
            if sw is None or sh is None or sw <= 0 or sh <= 0:
                errors.append("焊盘 %s 尺寸无效：%r" % (p.get("id"), shape))
    for l in lines:
        if not isinstance(l, dict):
            errors.append("线段记录类型无效：%r" % (type(l).__name__,)); continue
        lid = l.get("id")
        for k in ("x1", "y1", "x2", "y2"):
            if _finite_number(l.get(k)) is None:
                errors.append("线段 %s 坐标 %s 无效：%r" % (lid, k, l.get(k)))
        wv = _finite_number(l.get("width"))
        if wv is None or wv <= 0:
            errors.append("线段 %s 宽度无效（须为有限正数）：%r" % (lid, l.get("width")))
        lv = _finite_number(l.get("layer"))
        if lv is None or int(lv) != lv:
            errors.append("线段 %s 层无效：%r" % (lid, l.get("layer")))
    for v in vias:
        if not isinstance(v, dict):
            errors.append("过孔记录类型无效：%r" % (type(v).__name__,)); continue
        vid = v.get("id")
        for k in ("x", "y"):
            if _finite_number(v.get(k)) is None:
                errors.append("过孔 %s 坐标 %s 无效：%r" % (vid, k, v.get(k)))
        hole = _finite_number(v.get("hole"))
        dia = _finite_number(v.get("diameter"))
        if hole is None or hole <= 0:
            errors.append("过孔 %s 孔径无效（须为有限正数）：%r" % (vid, v.get("hole")))
        if dia is None or dia <= 0:
            errors.append("过孔 %s 外径无效（须为有限正数）：%r" % (vid, v.get("diameter")))
        if hole is not None and dia is not None and hole > 0 and dia > 0 and hole >= dia:
            errors.append("过孔 %s 几何无效：孔径 %g >= 外径 %g" % (vid, hole, dia))
    return {"ok": not errors, "errors": errors,
            "checked": {"components": len(comps), "pads": len(pads), "lines": len(lines), "vias": len(vias)}}


def _poly_layer(pl):
    lv = _finite_number((pl or {}).get("layer"))
    return int(lv) if lv is not None and int(lv) == lv else None


def raw_polygon_points(poly):
    """按数字对提取多边形原始顶点序列（保留是否显式闭合，不去重）。"""
    if not poly:
        return []
    if isinstance(poly, dict):
        poly = poly.get("polygon") or poly.get("source") or []
    if not isinstance(poly, (list, tuple)):
        return []
    pts = []
    i = 0
    while i < len(poly):
        v = poly[i]
        if isinstance(v, str):
            i += 1
            continue
        a = _finite_number(v)
        b = _finite_number(poly[i + 1]) if i + 1 < len(poly) else None
        if a is not None and b is not None:
            pts.append((a, b)); i += 2
        else:
            i += 1
    return pts


def validate_outline(readback, board):
    """校验层 11 板框：唯一、显式闭合、四个角点与四条边均等于期望矩形、线宽有效。"""
    w, h = float(board["width"]), float(board["height"])
    errors = []
    outline = [pl for pl in (readback.get("polylines") or []) if _poly_layer(pl) == 11]
    info = {"ok": False, "count": len(outline), "bbox": None, "expected": [0.0, 0.0, w, h],
            "width_mil": outline[0].get("width") if outline and isinstance(outline[0], dict) else None,
            "closed": False, "corners": None, "corners_ok": False, "edges_ok": False, "width_ok": False,
            "errors": errors}
    if len(outline) != 1:
        errors.append("板框层(11)应恰有 1 个多边形，实际 %d 个" % len(outline))
        return info
    pl = outline[0]
    raw = raw_polygon_points(pl.get("polygon"))
    if raw:
        xs = [p[0] for p in raw]; ys = [p[1] for p in raw]
        info["bbox"] = [min(xs), min(ys), max(xs), max(ys)]
    if len(raw) < 4:
        errors.append("板框点数不足：%d" % len(raw))
        return info
    closed = abs(raw[0][0] - raw[-1][0]) < 0.01 and abs(raw[0][1] - raw[-1][1]) < 0.01
    info["closed"] = closed
    if not closed:
        errors.append("板框未闭合：缺少回到起点的闭合边（首点 %s 末点 %s）" % (raw[0], raw[-1]))
    seq = raw[:-1] if closed else raw
    pts = []
    for p in seq:
        if not pts or abs(pts[-1][0] - p[0]) > 0.01 or abs(pts[-1][1] - p[1]) > 0.01:
            pts.append(p)
    exp_corners = [(0.0, 0.0), (w, 0.0), (w, h), (0.0, h)]

    def corner_ok(p):
        return any(abs(p[0] - c[0]) < 0.01 and abs(p[1] - c[1]) < 0.01 for c in exp_corners)
    corners_ok = (len(pts) == 4 and all(corner_ok(p) for p in pts)
                  and len({(round(p[0], 2), round(p[1], 2)) for p in pts}) == 4)
    info["corners"] = pts
    info["corners_ok"] = corners_ok
    if len(pts) != 4:
        errors.append("板框应恰为 4 个角点，实际 %d 个：%s" % (len(pts), pts))
    elif not corners_ok:
        errors.append("板框角点与期望矩形 (0,0)-(%g,%g) 不符：%s" % (w, h, pts))
    exp_sides = [((0.0, 0.0), (w, 0.0)), ((w, 0.0), (w, h)), ((w, h), (0.0, h)), ((0.0, h), (0.0, 0.0))]

    def norm_edge(a, b):
        return tuple(sorted(((round(a[0], 2), round(a[1], 2)), (round(b[0], 2), round(b[1], 2)))))
    exp_edges = {norm_edge(a, b) for a, b in exp_sides}
    actual_edges = {norm_edge(pts[i], pts[(i + 1) % 4]) for i in range(4)} if len(pts) == 4 else set()
    edges_ok = len(pts) == 4 and actual_edges == exp_edges
    info["edges_ok"] = edges_ok
    if len(pts) == 4 and not edges_ok:
        errors.append("板框四边与期望矩形不符（缺边/错边/对角/重边）")
    wv = _finite_number(pl.get("width"))
    width_ok = wv is not None and wv > 0
    if board.get("outline_width") is not None:
        width_ok = width_ok and abs(wv - float(board["outline_width"])) < 0.01
    info["width_ok"] = width_ok
    if not width_ok:
        errors.append("板框线宽无效或与计划不符：%r vs %r" % (pl.get("width"), board.get("outline_width")))
    info["ok"] = not errors
    return info


def validate_empty_target(readback, plan, project_uuid=None, pcb_uuid=None):
    """同步前只读门禁：采集完整、目标唯一、工程/PCB 身份一致、PCB 全空（器件/焊盘/线/孔/板框均为 0）。"""
    errors = []
    if readback.get("ok") is not True:
        errors.append("同步前采集未成功（ok=%r，须为布尔 true）" % (readback.get("ok"),))
    if "errors" not in readback:
        errors.append("同步前采集缺少 errors 字段（须为已知空数组）")
    else:
        raw_errors = readback.get("errors")
        if not isinstance(raw_errors, list):
            errors.append("同步前采集 errors 字段类型无效（须为数组，实际 %s）" % type(raw_errors).__name__)
        elif len(raw_errors) > 0:
            errors.append("同步前采集报告错误：%s" % (raw_errors,))
    keys = ("components", "pads", "lines", "vias", "polylines")
    counts = {}
    for k in keys:
        if not isinstance(readback.get(k), list):
            errors.append("同步前采集缺少字段或类型无效：%s" % k)
            counts[k] = None
        else:
            counts[k] = len(readback[k])
    if readback.get("docReady") is not True:
        errors.append("PCB 文档未就绪或缺少 docReady=true（实际 %r，须为布尔 true）" % (readback.get("docReady"),))
    proj = readback.get("project") or {}
    pcb = readback.get("pcb") or {}
    if not proj.get("uuid"):
        errors.append("同步前快照缺少工程 UUID")
    elif project_uuid and proj.get("uuid") != project_uuid:
        errors.append("同步前快照工程 UUID 与会话工程不一致：%s vs %s" % (proj.get("uuid"), project_uuid))
    pcbs = readback.get("pcbs")
    pcb_count = None
    if not isinstance(pcbs, list):
        errors.append("同步前采集缺少工程 PCB 列表，无法确认目标唯一")
    else:
        pcb_count = len(pcbs)
        if pcb_count != 1:
            errors.append("工程内 PCB 数量不唯一（%d 块）：拒绝回退首板并停止写入" % pcb_count)
        else:
            if not pcb.get("uuid"):
                errors.append("当前 PCB 缺少 UUID")
            elif pcbs[0].get("uuid") != pcb.get("uuid"):
                errors.append("当前 PCB 与工程 PCB 列表不一致：%s vs %s" % (pcb.get("uuid"), pcbs[0].get("uuid")))
            parent = pcbs[0].get("parentProjectUuid")
            if parent and proj.get("uuid") and parent != proj.get("uuid"):
                errors.append("PCB 所属工程 UUID 与当前工程不一致：%s vs %s" % (parent, proj.get("uuid")))
    if pcb_uuid and pcb.get("uuid") != pcb_uuid:
        errors.append("PCB UUID 与指定目标不一致：%s vs %s" % (pcb.get("uuid"), pcb_uuid))
    if counts and all(v is not None for v in counts.values()) and any(v != 0 for v in counts.values()):
        errors.append("目标 PCB 非空（器件/焊盘/走线/过孔/板框=%s）：默认拒绝写入；--reset 已停用" % counts)
    empty = all(v == 0 for v in counts.values()) if counts and all(v is not None for v in counts.values()) else False
    return {"ok": not errors, "errors": errors, "project_uuid": proj.get("uuid"), "pcb_uuid": pcb.get("uuid"),
            "pcb_count": pcb_count, "counts": counts, "empty": empty}


# ---------------------------------------------------------------------------
# 焊盘归属与引脚映射
# ---------------------------------------------------------------------------
def pad_map(readback):
    comps = readback.get("components") or []
    pads = readback.get("pads") or []
    by_id = {c["id"]: c for c in comps}
    out = {}
    unmapped = []
    for p in pads:
        pid = str(p.get("id") or "")
        owner = None
        # 优先按 id 前缀=器件 primitiveId（实测回读如此）；否则按坐标落在焊盘集合归属
        for cid, c in by_id.items():
            if pid.startswith(cid):
                owner = c
                break
        if owner is None:
            unmapped.append(pid)
            continue
        key = "%s.%s" % (owner["designator"], p["padNumber"])
        out[key] = {
            "designator": owner["designator"], "pin": str(p["padNumber"]), "net": p.get("net") or None,
            "pad_id": pid, "layer": int(p.get("layer")), "x": float(p["x"]), "y": float(p["y"]),
            "rotation": rot_norm(p.get("rotation")), "shape": (p.get("pad") or [None])[0],
            "pad": p.get("pad"), "hole": p.get("hole"),
        }
    return out, unmapped


# ---------------------------------------------------------------------------
# 实际铜几何连通图
# ---------------------------------------------------------------------------
class UnionFind:
    def __init__(self):
        self.p = {}

    def add(self, x):
        self.p.setdefault(x, x)

    def find(self, x):
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[rb] = ra
        return ra != rb


def build_graph(readback):
    comps = readback.get("components") or []
    pads = readback.get("pads") or []
    lines = readback.get("lines") or []
    vias = readback.get("vias") or []
    pmap, unmapped = pad_map(readback)
    uf = UnionFind()
    edges = []

    def key_pad(k): return "PAD:" + k
    def key_line(l): return "LINE:" + str(l["id"])
    def key_via(v): return "VIA:" + str(v["id"])

    for k in pmap:
        uf.add(key_pad(k))
    for l in lines:
        uf.add(key_line(l))
    for v in vias:
        uf.add(key_via(v))

    edge_seen = set()

    def link(a, b, why):
        k = tuple(sorted((a, b)))
        if k not in edge_seen:
            edge_seen.add(k)
            edges.append({"a": a, "b": b, "why": why})
        uf.union(a, b)

    # 同网铜对象接触判定
    for i, l in enumerate(lines):
        ln = l.get("net") or None
        if not ln:
            continue
        la = (float(l["x1"]), float(l["y1"]), float(l["x2"]), float(l["y2"]))
        lw = float(l["width"])
        for k, p in pmap.items():
            if p["net"] != ln:
                continue
            if int(p["layer"]) == 12 or int(p["layer"]) == int(l["layer"]):
                xmin, ymin, xmax, ymax = _pad_rect(p)
                # 焊盘视为铜区：轨道中心线到焊盘矩形距离 <= 线宽/2 + 小容差
                d = _seg_rect_dist(la[0], la[1], la[2], la[3], xmin, ymin, xmax, ymax)
                if d <= lw / 2.0 + 0.05:
                    link(key_line(l), key_pad(k), "track-pad")
        for v in vias:
            if (v.get("net") or None) != ln:
                continue
            if _pt_seg_dist(float(v["x"]), float(v["y"]), *la) <= (float(v["diameter"]) + lw) / 2.0 + 0.05:
                link(key_line(l), key_via(v), "track-via")
        for l2 in lines[i + 1:]:
            if (l2.get("net") or None) != ln or int(l2["layer"]) != int(l["layer"]):
                continue
            d = _seg_seg_dist(la, (float(l2["x1"]), float(l2["y1"]), float(l2["x2"]), float(l2["y2"])))
            if d <= (lw + float(l2["width"])) / 2.0 + 0.05:
                link(key_line(l), key_line(l2), "track-track")
    # 焊盘-过孔 / 过孔-过孔
    for k, p in pmap.items():
        pn = p["net"]
        if not pn:
            continue
        xmin, ymin, xmax, ymax = _pad_rect(p)
        for v in vias:
            if (v.get("net") or None) != pn:
                continue
            vx, vy = float(v["x"]), float(v["y"])
            r = float(v["diameter"]) / 2.0
            if xmin - r <= vx <= xmax + r and ymin - r <= vy <= ymax + r:
                # 圆与矩形实际距离近似（矩形外接椭圆/圆焊盘保守）
                link(key_pad(k), key_via(v), "pad-via")
    for i, v in enumerate(vias):
        if not v.get("net"):
            continue
        for v2 in vias[i + 1:]:
            if v2.get("net") != v.get("net"):
                continue
            d = math.hypot(float(v["x"]) - float(v2["x"]), float(v["y"]) - float(v2["y"]))
            if d <= (float(v["diameter"]) + float(v2["diameter"])) / 2.0 + 0.05:
                link(key_via(v), key_via(v2), "via-via")
    return {"uf": uf, "edges": edges, "pad_map": pmap, "unmapped_pads": unmapped}


def net_connectivity(readback, graph, expected_nets):
    pads = graph["pad_map"]
    lines = readback.get("lines") or []
    vias = readback.get("vias") or []
    uf = graph["uf"]
    out = {}
    for net, pins in expected_nets.items():
        nodes = ["PAD:" + r for r in pins if r in pads]
        nodes += ["LINE:" + str(l["id"]) for l in lines if (l.get("net") or None) == net]
        nodes += ["VIA:" + str(v["id"]) for v in vias if (v.get("net") or None) == net]
        roots = {}
        for n in nodes:
            roots.setdefault(uf.find(n), []).append(n.split(":", 1)[1])
        pad_roots = {uf.find("PAD:" + r) for r in pins if r in pads}
        ok = len(pad_roots) == 1 and len(roots) == 1 and all(r in pads for r in pins)
        # 缺失焊盘网络（例如 U1.5 空）不在 expected 里
        actual_pins = sorted(k for k, p in pads.items() if p["net"] == net)
        out[net] = {
            "ok": bool(ok),
            "expected_pins": sorted(pins),
            "actual_pins": actual_pins,
            "pin_set_match": sorted(pins) == actual_pins,
            "connected_components": len(pad_roots),
            "components_with_copper": [[{"kind": ("pad" if x[0].isalpha() else "obj"), "ref": x} for x in sorted(v)] for v in roots.values()],
        }
        if not ok:
            out[net]["diagnostics"] = [
                "焊盘网络不符：期望 %s 实际 %s" % (sorted(pins), actual_pins) if sorted(pins) != actual_pins else "",
                "焊盘/铜段/过孔未连成一体：%d 个连通块（应为 1）" % len(roots),
            ]
            out[net]["diagnostics"] = [d for d in out[net]["diagnostics"] if d]
    # 不同网络铜对象交叉/重叠检查（独立于 EDA DRC 的短路排查）
    conflicts = []
    for i, a in enumerate(lines):
        an = a.get("net") or ""
        for b in lines[i + 1:]:
            bn = b.get("net") or ""
            if an == bn or int(a["layer"]) != int(b["layer"]):
                continue
            d = _seg_seg_dist((a["x1"], a["y1"], a["x2"], a["y2"]), (b["x1"], b["y1"], b["x2"], b["y2"]))
            if d < (float(a["width"]) + float(b["width"])) / 2.0 - 0.05:
                conflicts.append({"type": "track-track", "a": a["id"], "b": b["id"], "nets": [an, bn], "d": round(d, 3)})
        for k, p in pads.items():
            if an == (p["net"] or ""):
                continue
            if int(p["layer"]) != 12 and int(p["layer"]) != int(a["layer"]):
                continue
            xmin, ymin, xmax, ymax = _pad_rect(p)
            d = _seg_rect_dist(a["x1"], a["y1"], a["x2"], a["y2"], xmin, ymin, xmax, ymax)
            if d < float(a["width"]) / 2.0 - 0.05:
                conflicts.append({"type": "track-pad", "line": a["id"], "pad": k, "nets": [an, p["net"]], "d": round(d, 3)})
        for v in vias:
            if an == (v.get("net") or ""):
                continue
            d = _pt_seg_dist(float(v["x"]), float(v["y"]), a["x1"], a["y1"], a["x2"], a["y2"])
            if d < (float(a["width"]) + float(v["diameter"])) / 2.0 - 0.05:
                conflicts.append({"type": "track-via", "line": a["id"], "via": v["id"], "nets": [an, v["net"]], "d": round(d, 3)})
    return out, conflicts


# ---------------------------------------------------------------------------
# 路径/分支提取（基于实际回读铜几何图）
# ---------------------------------------------------------------------------
def _adjacency(readback, graph):
    adj = {}
    for e in graph["edges"]:
        adj.setdefault(e["a"], set()).add(e["b"])
        adj.setdefault(e["b"], set()).add(e["a"])
    return adj


def _obj_by_node(readback, graph):
    lines = {"LINE:" + str(l["id"]): l for l in (readback.get("lines") or [])}
    vias = {"VIA:" + str(v["id"]): v for v in (readback.get("vias") or [])}
    pads = {"PAD:" + k: p for k, p in graph["pad_map"].items()}
    return lines, vias, pads


def bfs_path(readback, graph, start_key, end_key):
    lines, vias, pads = _obj_by_node(readback, graph)
    s = "PAD:" + start_key
    t = "PAD:" + end_key
    if s not in pads or t not in pads:
        return {"ok": False, "error": "缺少端点焊盘 %s/%s" % (start_key, end_key)}
    adj = _adjacency(readback, graph)
    from collections import deque
    q = deque([s]); prev = {s: None}
    while q:
        u = q.popleft()
        if u == t:
            break
        for v in adj.get(u, ()):
            if v not in prev:
                prev[v] = u
                q.append(v)
    if t not in prev:
        return {"ok": False, "error": "实际铜几何未形成 %s -> %s 的连通路径" % (start_key, end_key),
                "start_cluster": sorted(adj.get(s, ())), "end_reachable": False}
    path = []
    cur = t
    while cur is not None:
        path.append(cur)
        cur = prev[cur]
    path.reverse()
    segs, vs, ps = [], [], []
    for n in path:
        if n.startswith("LINE:"):
            segs.append(_line_dict(lines[n]))
        elif n.startswith("VIA:"):
            v = vias[n]
            vs.append({"id": v["id"], "net": v.get("net"), "x": float(v["x"]), "y": float(v["y"]),
                       "hole": float(v["hole"]), "diameter": float(v["diameter"])})
        elif n.startswith("PAD:"):
            p = pads[n]
            ps.append({"ref": n[4:], "net": p.get("net"), "x": p["x"], "y": p["y"]})
    return {
        "ok": True, "from": start_key, "to": end_key,
        "length_mil": round(sum(s["length"] for s in segs), 3),
        "layers": sorted({s["layer"] for s in segs}),
        "segments": segs, "vias": vs, "pads_on_path": ps,
        "node_path": path,
    }


def _path_lines(p):
    return [s["id"] for s in (p.get("segments") or [])]


def analyze_paths(readback, graph):
    vout_j2 = bfs_path(readback, graph, "L1.2", "J2.1")
    vout_j3 = bfs_path(readback, graph, "L1.2", "J3.1")
    gnd_j2_c3 = bfs_path(readback, graph, "J2.2", "C3.2")
    gnd_j2_c4 = bfs_path(readback, graph, "J2.2", "C4.2")
    gnd_j3_c3 = bfs_path(readback, graph, "J3.2", "C3.2")
    gnd_j3_c4 = bfs_path(readback, graph, "J3.2", "C4.2")
    out = {
        "vout_branches": {"L1.2_to_J2.1": vout_j2, "L1.2_to_J3.1": vout_j3},
        "gnd_returns": {"J2.2_to_C3.2": gnd_j2_c3, "J2.2_to_C4.2": gnd_j2_c4,
                        "J3.2_to_C3.2": gnd_j3_c3, "J3.2_to_C4.2": gnd_j3_c4},
    }
    # VOUT 公共段/分支：两条 L1.2 出发路径的铜段集合交集/差集
    if vout_j2.get("ok") and vout_j3.get("ok"):
        s2, s3 = set(_path_lines(vout_j2)), set(_path_lines(vout_j3))
        common = s2 & s3
        branch_j2 = s2 - s3
        branch_j3 = s3 - s2
        def segsub(pl, ids):
            return [s for s in pl["segments"] if s["id"] in ids]
        out["vout_branch_structure"] = {
            "common_segment_ids": sorted(common), "common_segments": segsub(vout_j2, common),
            "branch_J2_segment_ids": sorted(branch_j2), "branch_J2_segments": segsub(vout_j2, branch_j2),
            "branch_J3_segment_ids": sorted(branch_j3), "branch_J3_segments": segsub(vout_j3, branch_j3),
            "common_length_mil": round(sum(s["length"] for s in segsub(vout_j2, common)), 3),
            "branch_J2_length_mil": round(sum(s["length"] for s in segsub(vout_j2, branch_j2)), 3),
            "branch_J3_length_mil": round(sum(s["length"] for s in segsub(vout_j3, branch_j3)), 3),
        }
    # GND 返回公共段/分支：J2.2 与 J3.2 两条返回输出电容负端(C3.2)路径
    if gnd_j2_c3.get("ok") and gnd_j3_c3.get("ok"):
        s2, s3 = set(_path_lines(gnd_j2_c3)), set(_path_lines(gnd_j3_c3))
        common = s2 & s3; bj2 = s2 - s3; bj3 = s3 - s2
        def segsub2(ids):
            allsegs = gnd_j2_c3["segments"] + gnd_j3_c3["segments"]
            m = {s["id"]: s for s in allsegs}
            return [m[i] for i in sorted(ids) if i in m]
        out["gnd_return_structure"] = {
            "reference_negative_terminal": "C3.2",
            "common_segment_ids": sorted(common), "common_segments": segsub2(common),
            "branch_J2_segment_ids": sorted(bj2), "branch_J2_segments": segsub2(bj2),
            "branch_J3_segment_ids": sorted(bj3), "branch_J3_segments": segsub2(bj3),
            "common_length_mil": round(sum(s["length"] for s in segsub2(common)), 3),
            "branch_J2_length_mil": round(sum(s["length"] for s in segsub2(bj2)), 3),
            "branch_J3_length_mil": round(sum(s["length"] for s in segsub2(bj3)), 3),
            "also_J2.2_to_C4.2": bool(gnd_j2_c4.get("ok")),
            "also_J3.2_to_C4.2": bool(gnd_j3_c4.get("ok")),
        }
    return out


# ---------------------------------------------------------------------------
# DRC 完整性判定
# ---------------------------------------------------------------------------
def drc_summary(readback):
    d = readback.get("drc") or {}
    executed_raw = d.get("executed")
    executed = executed_raw is True  # 只接受布尔真
    state = d.get("state")
    total = d.get("totalCount")
    failed = d.get("failedItems")
    skipped = d.get("skipped") is True
    c_errors = []
    if "executed" in d and not isinstance(executed_raw, bool):
        c_errors.append("executed 不是布尔值（实际 %r，类型 %s），只接受布尔 true" % (executed_raw, type(executed_raw).__name__))
    elif executed_raw is False:
        pass
    elif "executed" not in d:
        c_errors.append("缺少 executed 布尔字段")
    total_n = _finite_number(total)
    if total is not None and (total_n is None or total_n < 0 or int(total_n) != total_n):
        c_errors.append("totalCount 取值/类型无效：%r" % (total,))
        total_n = None
    failed_n = _finite_number(failed)
    if failed is not None and (failed_n is None or failed_n < 0 or int(failed_n) != failed_n):
        c_errors.append("failedItems 取值/类型无效：%r" % (failed,))
        failed_n = None
    groups = d.get("groups")
    group_counts = {}
    groups_list = groups if isinstance(groups, list) else None
    if groups is not None and groups_list is None:
        c_errors.append("groups 字段类型无效：%s" % type(groups).__name__)
    if groups_list is not None:
        for g in groups_list:
            if not isinstance(g, dict):
                c_errors.append("DRC 分组项类型无效：%r" % (g,)); continue
            c = _finite_number(g.get("count"))
            if c is None or c < 0 or int(c) != c:
                c_errors.append("DRC 分组 %r 计数无效：%r" % (g.get("name"), g.get("count"))); continue
            group_counts[str(g.get("name"))] = int(c)
        if groups_list:
            nonzero = {k: v for k, v in group_counts.items() if v > 0}
            if total is not None and total_n is not None and int(total_n) == 0 and nonzero:
                c_errors.append("totalCount=0 但分组计数非零 %s" % nonzero)
            if failed is not None and failed_n is not None and int(failed_n) == 0 and nonzero:
                c_errors.append("failedItems=0 但分组计数非零 %s" % nonzero)
            if total is not None and total_n is not None and int(total_n) > 0 and sum(group_counts.values()) == 0:
                c_errors.append("totalCount=%s 但所有分组计数为 0" % total)
    violations = d.get("violations")
    v_list = violations if isinstance(violations, list) else None
    if violations is not None and v_list is None:
        c_errors.append("violations 字段类型无效：%s" % type(violations).__name__)
    if v_list is not None and len(v_list) > 0:
        if total is not None and total_n is not None and int(total_n) == 0:
            c_errors.append("violations 明细 %d 条但 totalCount=0" % len(v_list))
    err_raw = d.get("error")
    execution_error = None
    if err_raw not in (None, ""):
        execution_error = str(err_raw)
        c_errors.append("DRC 采集/执行错误：%s" % execution_error)
    consistent = not c_errors
    clean = bool(executed and not skipped and state == "passed"
                 and failed is not None and failed_n == 0
                 and total is not None and total_n == 0
                 and execution_error is None and consistent)
    if skipped:
        verdict = "not_run_pre_save"
    elif not executed:
        verdict = "not_executed"
    elif execution_error is not None:
        verdict = "execution_error"
    elif not consistent:
        verdict = "inconsistent"
    elif state != "passed" or (failed_n or 0) > 0:
        verdict = "incomplete" if ((failed_n or 0) > 0 or state == "incomplete") else "failed"
    elif total is None:
        verdict = "unknown_count"
    elif total_n is None:
        verdict = "inconsistent"
    elif total_n > 0:
        verdict = "violations"
    else:
        verdict = "clean"
    return {
        "executed": executed, "skipped": skipped, "state": state,
        "totalCount": total, "failedItems": failed,
        "violations": violations if v_list is not None else [],
        "violations_truncated": bool(d.get("violations_truncated")),
        "violation_details_count": len(v_list) if v_list is not None else None,
        "groups": groups, "checkedAt": d.get("checkedAt"),
        "error": err_raw,
        "execution_error": execution_error,
        "groups_consistent": consistent,
        "consistency_errors": c_errors,
        "groups_total": (sum(group_counts.values()) if groups_list is not None else None),
        "clean_zero_violations": clean,
        "verdict": verdict,
        "note": ("只有 executed 为布尔 true、skipped 非真、state=passed、totalCount=0、failedItems=0、"
                 "无采集错误且 violations/分组计数一致才判定为零违规；未运行/失败/错误/矛盾/未知绝不写作零违规"),
    }


# ---------------------------------------------------------------------------
# 单次回读校验
# ---------------------------------------------------------------------------
def verify_snapshot(readback, plan, drc_required=True):
    readback = readback if isinstance(readback, dict) else {}
    errors, warnings = [], []
    report = {"schema": SCHEMA_REPORT, "errors": errors, "warnings": warnings, "drc_required": bool(drc_required)}
    proj = readback.get("project") or {}
    pcb = readback.get("pcb") or {}
    report["project"] = {"uuid": proj.get("uuid"), "friendlyName": proj.get("friendlyName"), "name": proj.get("name")}
    report["pcb"] = {"uuid": pcb.get("uuid"), "name": pcb.get("name")}
    report["units"] = "mil"
    report["stackup"] = readback.get("stackup")
    report["ruleName"] = readback.get("ruleName")
    report["net_names"] = readback.get("net_names")

    # 0) 采集完整性：ok=false/errors 非空/缺字段/身份缺失一律不得 PASS
    cap_errors = []
    if readback.get("ok") is not True:
        cap_errors.append("采集未成功（ok=%r，须为布尔 true）" % (readback.get("ok"),))
    if "errors" not in readback:
        cap_errors.append("采集缺少 errors 数组字段")
        raw_errors = None
    else:
        raw_errors = readback.get("errors")
        if not isinstance(raw_errors, list):
            cap_errors.append("采集 errors 字段类型无效（须为数组，实际 %s）" % type(raw_errors).__name__)
        elif raw_errors:
            cap_errors.append("采集报告错误：%s" % (raw_errors,))
    missing = [k for k in ("components", "pads", "lines", "vias", "polylines") if not isinstance(readback.get(k), list)]
    if missing:
        cap_errors.append("采集字段缺失或类型无效：%s" % missing)
    if not isinstance(readback.get("project"), dict) or not proj.get("uuid"):
        cap_errors.append("采集缺少工程 UUID")
    if not isinstance(readback.get("pcb"), dict) or not pcb.get("uuid"):
        cap_errors.append("采集缺少 PCB UUID")
    if readback.get("docReady") is not True:
        cap_errors.append("PCB 文档未就绪或缺少 docReady=true（实际 %r）" % (readback.get("docReady"),))
    pcbs = readback.get("pcbs")
    pcb_count = None
    if isinstance(pcbs, list):
        pcb_count = len(pcbs)
        if pcb_count != 1:
            cap_errors.append("工程内 PCB 数量不唯一：%d" % pcb_count)
        elif pcb and pcbs[0].get("uuid") != pcb.get("uuid"):
            cap_errors.append("当前 PCB 与工程 PCB 列表不一致")
        elif pcbs[0].get("parentProjectUuid") and proj.get("uuid") and pcbs[0].get("parentProjectUuid") != proj.get("uuid"):
            cap_errors.append("PCB 所属工程与当前工程 UUID 不一致")
    capture = {"ok": not cap_errors, "errors": cap_errors, "readback_ok": readback.get("ok"),
               "readback_errors": raw_errors, "missing_fields": missing, "pcb_count": pcb_count,
               "identity": {"project_uuid": proj.get("uuid"), "pcb_uuid": pcb.get("uuid")}}
    report["capture"] = capture
    if cap_errors:
        errors.extend("采集完整性：" + e for e in cap_errors)

    # 0b) 几何合法性（建图前拦截）
    geom = validate_geometry(readback)
    geom_ok = geom["ok"]
    report["geometry"] = geom
    if not geom_ok:
        errors.extend("几何无效：" + e for e in geom["errors"])

    # 1) 布局核对
    comps = readback.get("components") or []
    expect_place = plan["placement"]
    exp_fp = plan.get("expected_footprints") or {}
    layout = {"ok": True, "components": []}
    seen = {}
    for c in comps:
        if not isinstance(c, dict):
            layout["ok"] = False
            errors.append("器件记录类型无效：%r" % (c,))
            continue
        des = c.get("designator")
        seen[des] = seen.get(des, 0) + 1
        want = expect_place.get(des)
        try:
            cx, cy = float(c.get("x")), float(c.get("y"))
        except (TypeError, ValueError):
            cx = cy = float("nan")
        row = {"designator": des, "actual": {"x": c.get("x"), "y": c.get("y"), "rotation": rot_norm(c.get("rotation")),
                                              "layer": c.get("layer")},
               "expected": ({"x": want["x"], "y": want["y"], "rotation": rot_norm(want["rotation"]), "layer": 1} if want else None),
               "footprint": (c.get("footprint") or {}).get("name") if isinstance(c.get("footprint"), dict) else c.get("footprint"),
               "name": c.get("name")}
        ok = bool(want) and abs(cx - want["x"]) <= 0.05 and abs(cy - want["y"]) <= 0.05 \
            and rot_norm(c.get("rotation")) == rot_norm(want["rotation"]) and _int_or_none(c.get("layer")) == 1
        if want and exp_fp.get(des) and row["footprint"] != exp_fp[des]:
            ok = False
            row["footprint_error"] = "期望 %s" % exp_fp[des]
        row["ok"] = ok
        if not ok:
            layout["ok"] = False
            errors.append("器件 %s 布局/封装不符：%s" % (des, json.dumps(row, ensure_ascii=False)[:200]))
        layout["components"].append(row)
    for des in expect_place:
        if des not in seen:
            layout["ok"] = False
            errors.append("缺少器件 %s" % des)
    if len(comps) != 11 or any(v != 1 for v in seen.values()):
        layout["ok"] = False
        errors.append("器件数量/位号唯一性异常：%d" % len(comps))
    report["layout"] = layout

    # 2) 引脚-焊盘映射（按位号、引脚号、焊盘号）
    pads = readback.get("pads") or []
    try:
        pmap, unmapped = pad_map(readback)
    except Exception as e:  # 采集畸形时给出明确失败字段，不用崩溃代替判定
        pmap, unmapped = {}, ["<pad_map error: %s>" % e]
        errors.append("焊盘映射解析失败：%s" % e)
    if unmapped:
        errors.append("存在无法归属器件的焊盘：%s" % unmapped)
    mapping = {"ok": True, "pad_count": len(pmap), "unmapped": unmapped, "pins": []}
    expected_pads = plan.get("expected_pads") or []
    if len(pads) != 26 or len(pmap) != 26:
        mapping["ok"] = False
        errors.append("焊盘总数异常：readback=%d mapped=%d 期望26" % (len(pads), len(pmap)))
    exp_by_key = {"%s.%s" % (p["designator"], p["pin"]): p for p in expected_pads}
    for key, want in sorted(exp_by_key.items()):
        got = pmap.get(key)
        row = {"ref": key, "expected_net": want["net"], "expected_x": want["x"], "expected_y": want["y"]}
        if not got:
            row["ok"] = False
            mapping["ok"] = False
            errors.append("缺少引脚焊盘 %s" % key)
        else:
            dx, dy = got["x"] - want["x"], got["y"] - want["y"]
            row.update({"actual_net": got["net"], "actual_x": got["x"], "actual_y": got["y"],
                        "dx": round(dx, 4), "dy": round(dy, 4), "layer": got["layer"],
                        "shape": got["shape"], "pad": got["pad"], "hole": got["hole"], "pad_id": got["pad_id"]})
            ok = (got["net"] == want["net"]) and abs(dx) <= 0.05 and abs(dy) <= 0.05 and int(got["layer"]) == int(want["layer"])
            row["ok"] = ok
            if not ok:
                mapping["ok"] = False
                errors.append("焊盘映射不符 %s：%s" % (key, json.dumps(row, ensure_ascii=False)[:220]))
        mapping["pins"].append(row)
    extra = sorted(set(pmap) - set(exp_by_key))
    if extra:
        mapping["ok"] = False
        errors.append("出现期望之外的焊盘：%s" % extra)
    # 26 焊盘 -> 25 网络 + U1.5 空
    net_pad_counts = {}
    for k, p in pmap.items():
        net_pad_counts.setdefault(p["net"] or "", []).append(k)
    mapping["net_pad_counts"] = {k: len(v) for k, v in sorted(net_pad_counts.items())}
    if pmap.get("U1.5", {}).get("net") not in (None, ""):
        mapping["ok"] = False
        errors.append("U1.5 应有意未连接（空网络）")
    report["pin_pad_mapping"] = mapping

    # 3) 板框/叠层：必须显式闭合且四角四边等于期望矩形（只看包围盒会漏掉缺闭合边）
    board = plan["board"]
    outline_info = validate_outline(readback, board)
    outline_ok = outline_info["ok"]
    report["board_outline"] = {"ok": outline_ok, "count": outline_info["count"], "bbox": outline_info.get("bbox"),
                               "expected": outline_info["expected"], "width_mil": outline_info.get("width_mil"),
                               "closed": outline_info.get("closed"), "corners": outline_info.get("corners"),
                               "corners_ok": outline_info.get("corners_ok"), "edges_ok": outline_info.get("edges_ok"),
                               "width_ok": outline_info.get("width_ok"), "errors": outline_info["errors"]}
    if not outline_ok:
        errors.append("板框校验失败：%s" % "; ".join(outline_info["errors"]))

    # 4) 铜对象与独立连通性（几何无效时建图前拦截，不进行图计算）
    lines = readback.get("lines") or []
    vias = readback.get("vias") or []
    if geom_ok:
        graph = build_graph(readback)
        conn, conflicts = net_connectivity(readback, graph, plan["expected_pin_nets"])
        conn_ok = bool(conn) and all(v["ok"] for v in conn.values())
        if not conn_ok:
            for n, v in conn.items():
                if not v["ok"]:
                    errors.append("网络 %s 实际铜几何未连成一体/引脚不符：%s" % (n, v.get("diagnostics")))
        if conflicts:
            errors.append("发现不同网络铜对象交叉/重叠 %d 处" % len(conflicts))
        paths = analyze_paths(readback, graph)
    else:
        graph = None
        conn, conflicts, conn_ok = {}, [], False
        paths = {"vout_branches": {}, "gnd_returns": {}, "graph_skipped": True,
                 "graph_skip_reason": "几何无效，建图前拦截（未计算连通与路径）"}
    layer_counts = {}
    width_by_net = {}
    for l in lines:
        if not isinstance(l, dict):
            continue
        lv = _finite_number(l.get("layer"))
        if lv is not None:
            layer_counts[str(int(lv))] = layer_counts.get(str(int(lv)), 0) + 1
        wv = _finite_number(l.get("width"))
        if wv is not None:
            width_by_net.setdefault(l.get("net"), set()).add(wv)
    report["copper"] = {
        "ok": bool(geom_ok and conn_ok and not conflicts),
        "geometry_valid": geom_ok,
        "connectivity_checked": geom_ok,
        "line_count": len(lines), "via_count": len(vias),
        "lines_by_layer": layer_counts,
        "widths_by_net": {k: sorted(v) for k, v in width_by_net.items()},
        "connectivity": conn, "conflicts": conflicts,
        "vias": [{"id": v.get("id"), "net": v.get("net"), "x": v.get("x"), "y": v.get("y"), "hole": v.get("hole"),
                  "diameter": v.get("diameter"), "viaType": v.get("viaType")} if isinstance(v, dict) else v for v in vias],
        "lines": [_line_dict(l) if isinstance(l, dict) else l for l in lines],
    }

    # 5) 必做路径与公共/分支
    req = {}
    if geom_ok:
        for name, plist in (("VOUT_L1.2_J2.1", [paths["vout_branches"]["L1.2_to_J2.1"]]),
                            ("VOUT_L1.2_J3.1", [paths["vout_branches"]["L1.2_to_J3.1"]])):
            req[name] = bool(plist[0].get("ok"))
        for k, p in paths["gnd_returns"].items():
            req["GND_" + k] = bool(p.get("ok"))
        paths_ok = all(req.values())
        if not paths_ok:
            errors.append("必做路径未全部连通：%s" % [k for k, v in req.items() if not v])
    else:
        req = {"VOUT_L1.2_J2.1": False, "VOUT_L1.2_J3.1": False, "GND_J2.2_to_C3.2": False,
               "GND_J2.2_to_C4.2": False, "GND_J3.2_to_C3.2": False, "GND_J3.2_to_C4.2": False}
        paths_ok = False
    report["required_paths"] = {"ok": paths_ok, "checks": req}
    report["paths"] = paths

    # 6) 飞线、DRC：读取失败/证据矛盾不得宣称零飞线或零违规
    rats = readback.get("ratlines")
    rat_error = readback.get("ratlinesError")
    rat_read_ok = isinstance(rats, list) and not rat_error
    rat_ok = bool(rat_read_ok and len(rats) == 0)
    if rat_error:
        errors.append("飞线读取失败（ratlinesError=%s）：不得宣称零飞线" % (rat_error,))
    elif not isinstance(rats, list):
        errors.append("飞线字段缺失或类型无效：%r" % (type(rats).__name__,))
    elif len(rats) > 0:
        errors.append("存在 %d 条飞线（未完成连接）" % len(rats))
    report["ratlines"] = {"ok": rat_ok, "read_ok": rat_read_ok,
                          "count": len(rats) if isinstance(rats, list) else None,
                          "items": rats if isinstance(rats, list) else None, "error": rat_error}
    drc = drc_summary(readback)
    report["drc"] = drc
    if drc_required:
        if not drc["groups_consistent"]:
            errors.append("DRC 证据矛盾：%s" % "; ".join(drc["consistency_errors"]))
        if not drc["clean_zero_violations"]:
            errors.append("DRC 未达到明确零违规（verdict=%s, executed=%s, state=%s, totalCount=%s, failedItems=%s）" % (
                drc["verdict"], drc["executed"], drc["state"], drc["totalCount"], drc["failedItems"]))
    else:
        report["warnings"].append("本次未要求 DRC（预保存/调试快照）：不得表述为已检查或零违规")

    # 7) 网络名集合/多余网络
    expected_net_names = set(plan["expected_pin_nets"].keys())
    actual_nets = set(p["net"] for p in pmap.values() if p["net"])
    copper_nets = set((l.get("net") or "") for l in lines if isinstance(l, dict)) | set(
        (v.get("net") or "") for v in vias if isinstance(v, dict))
    copper_nets.discard("")
    report["net_checks"] = {
        "expected": sorted(expected_net_names), "pad_nets": sorted(actual_nets), "copper_nets": sorted(copper_nets),
        "pad_nets_ok": actual_nets == expected_net_names,
        "extraneous_copper_nets": sorted(copper_nets - expected_net_names),
        "missing_copper_nets": sorted(expected_net_names - copper_nets),
    }
    if actual_nets != expected_net_names:
        errors.append("焊盘网络集合不符：%s vs %s" % (sorted(actual_nets), sorted(expected_net_names)))
    if copper_nets - expected_net_names:
        errors.append("出现期望外铜网络：%s" % sorted(copper_nets - expected_net_names))

    # 8) 总判定
    checks = {
        "capture_ok": capture["ok"],
        "geometry_valid": geom_ok,
        "layout_ok": layout["ok"], "pin_pad_mapping_ok": mapping["ok"], "board_outline_ok": outline_ok,
        "physical_connectivity_ok": bool(geom_ok and conn_ok), "no_net_conflicts": bool(geom_ok and not conflicts),
        "required_paths_ok": paths_ok, "ratlines_zero": rat_ok,
        "drc_clean": bool(drc["clean_zero_violations"]) if drc_required else False,
        "drc_executed": bool(drc["executed"] and not drc["skipped"]) if drc_required else False,
        "pin_count_26": len(pmap) == 26, "components_11": len(comps) == 11,
    }
    gating = {k: v for k, v in checks.items() if not (not drc_required and k in ("drc_clean", "drc_executed"))}
    overall_ok = bool(all(gating.values()) and not errors)
    report["checks"] = checks
    report["overall"] = {"ok": overall_ok, "status": "PASS" if overall_ok else "FAIL",
                         "drc_required": bool(drc_required),
                         "drc_checked": bool(drc["executed"] and not drc["skipped"]),
                         "drc_claimed_clean": bool(drc_required and drc["clean_zero_violations"])}
    return report


def parse_polygon_points(poly):
    """解析 EDA polygon 源数组（数字与 'L' 等命令字混排）。"""
    if not poly:
        return []
    if isinstance(poly, dict):
        poly = poly.get("polygon") or poly.get("source") or []
    if not isinstance(poly, (list, tuple)):
        return []
    pts = []
    i = 0
    cmd = None
    while i < len(poly):
        v = poly[i]
        if isinstance(v, str):
            cmd = v
            i += 1
            continue
        if isinstance(v, (int, float)):
            if i + 1 < len(poly) and isinstance(poly[i + 1], (int, float)):
                pts.append([float(v), float(poly[i + 1])])
                i += 2
            else:
                i += 1
        else:
            i += 1
    # 去重相邻重复点与首尾闭合重复点
    out = []
    for p in pts:
        if not out or abs(out[-1][0] - p[0]) > 1e-6 or abs(out[-1][1] - p[1]) > 1e-6:
            out.append(p)
    if len(out) > 1 and abs(out[0][0] - out[-1][0]) < 1e-6 and abs(out[0][1] - out[-1][1]) < 1e-6:
        out = out[:-1]
    return out


# ---------------------------------------------------------------------------
# 预保存 / 重开后 比较
# ---------------------------------------------------------------------------
def canonical_copper(snap):
    """按网络/层/线宽把轴对齐直线并成区间并集；忽略线段 ID、拆分/合并。"""
    by = {}
    for l in snap.get("lines") or []:
        key = (l.get("net") or "", int(l.get("layer")), round(float(l.get("width")), 4))
        x1, y1, x2, y2 = float(l["x1"]), float(l["y1"]), float(l["x2"]), float(l["y2"])
        if abs(y1 - y2) < 1e-6:  # horizontal
            by.setdefault(key, {}).setdefault(("H", round(y1, 4)), []).append(tuple(sorted((x1, x2))))
        elif abs(x1 - x2) < 1e-6:  # vertical
            by.setdefault(key, {}).setdefault(("V", round(x1, 4)), []).append(tuple(sorted((y1, y2))))
        else:
            by.setdefault(key, {}).setdefault(("S", round(x1, 4), round(y1, 4), round(x2, 4), round(y2, 4)), []).append((0.0, 0.0))
    out = {}
    for key, groups in by.items():
        g2 = {}
        for axis, ints in groups.items():
            ints = sorted(ints)
            merged = []
            for a, b in ints:
                if merged and a <= merged[-1][1] + 0.11:
                    merged[-1] = (merged[-1][0], max(merged[-1][1], b))
                else:
                    merged.append((a, b))
            g2[str(axis)] = [list(map(lambda x: round(x, 3), m)) for m in merged]
        out["%s|L%d|w%s" % (key[0], key[1], key[2])] = g2
    return out


def _via_set(snap):
    return sorted((v.get("net") or "", round(float(v["x"]), 3), round(float(v["y"]), 3), round(float(v["hole"]), 3), round(float(v["diameter"]), 3))
                  for v in (snap.get("vias") or []))


def _placement_set(snap):
    return sorted((c["designator"], round(float(c["x"]), 3), round(float(c["y"]), 3), rot_norm(c.get("rotation")), int(c.get("layer") or 0))
                  for c in (snap.get("components") or []))


def _pad_net_set(snap):
    pm, _ = pad_map(snap)
    return sorted((k, v["net"] or "") for k, v in pm.items())


def _outline_set(snap):
    out = []
    for pl in snap.get("polylines") or []:
        if int(pl.get("layer") or 0) == 11:
            out.append(tuple(tuple(round(v, 3) for v in p) for p in parse_polygon_points(pl.get("polygon"))))
    return sorted(out)


def _capture_usable(snap):
    """比较用快照可用性：ok=true、errors 空、五类列表与工程/PCB 身份齐全。"""
    errs = []
    if not isinstance(snap, dict):
        return False, ["快照不是对象"]
    if snap.get("ok") is not True:
        errs.append("ok=%r" % (snap.get("ok"),))
    if "errors" not in snap:
        errs.append("缺少 errors 数组字段")
    elif not isinstance(snap.get("errors"), list):
        errs.append("errors 字段类型无效")
    elif snap.get("errors"):
        errs.append("errors=%s" % (snap.get("errors"),))
    if snap.get("docReady") is not True:
        errs.append("docReady 非 true：%r" % (snap.get("docReady"),))
    for k in ("components", "pads", "lines", "vias", "polylines"):
        if not isinstance(snap.get(k), list):
            errs.append("缺少列表字段 %s" % k)
    if not ((snap.get("project") or {}).get("uuid") if isinstance(snap.get("project"), dict) else None):
        errs.append("缺少工程 UUID")
    if not ((snap.get("pcb") or {}).get("uuid") if isinstance(snap.get("pcb"), dict) else None):
        errs.append("缺少 PCB UUID")
    return not errs, errs


def compare_snapshots(pre, post, plan):
    """比较保存前与重开后的结构与几何；先核对采集可用性、工程/PCB 身份与几何合法性。"""
    pre = pre if isinstance(pre, dict) else {}
    post = post if isinstance(post, dict) else {}
    errors = []
    res = {"schema": "voltreach.pcb.compare.v1", "ok": False, "errors": errors, "details": {}, "checks": {}}
    checks = {}
    pre_ok, pre_errs = _capture_usable(pre)
    post_ok, post_errs = _capture_usable(post)
    checks["pre_capture_ok"] = pre_ok
    checks["post_capture_ok"] = post_ok
    if not pre_ok:
        errors.append("保存前快照采集不完整：%s" % pre_errs)
    if not post_ok:
        errors.append("重开后快照采集不完整：%s" % post_errs)
    pre_proj, post_proj = pre.get("project") or {}, post.get("project") or {}
    pre_pcb, post_pcb = pre.get("pcb") or {}, post.get("pcb") or {}
    pre_project_uuid, post_project_uuid = pre_proj.get("uuid"), post_proj.get("uuid")
    pre_pcb_uuid, post_pcb_uuid = pre_pcb.get("uuid"), post_pcb.get("uuid")
    res["details"]["identity"] = {
        "pre_project_uuid": pre_project_uuid, "post_project_uuid": post_project_uuid,
        "pre_pcb_uuid": pre_pcb_uuid, "post_pcb_uuid": post_pcb_uuid,
    }
    project_same = bool(pre_project_uuid) and pre_project_uuid == post_project_uuid
    pcb_same = bool(pre_pcb_uuid) and pre_pcb_uuid == post_pcb_uuid
    checks["project_uuid_equal"] = project_same
    checks["pcb_uuid_equal"] = pcb_same
    if not project_same:
        errors.append("工程身份不一致：保存前 %r vs 重开后 %r" % (pre_project_uuid, post_project_uuid))
    if not pcb_same:
        errors.append("PCB 身份不一致（重开前后 PCB UUID 变化）：保存前 %r vs 重开后 %r" % (pre_pcb_uuid, post_pcb_uuid))
    g_pre = validate_geometry(pre)
    g_post = validate_geometry(post)
    geom_ok = bool(g_pre["ok"] and g_post["ok"])
    checks["geometry_valid"] = geom_ok
    if not geom_ok:
        errors.append("几何无效：保存前=%s 重开后=%s" % (g_pre["errors"], g_post["errors"]))
    res["details"]["geometry"] = {"pre": g_pre, "post": g_post}
    can_compare = bool(pre_ok and post_ok and geom_ok)

    if can_compare:
        checks["placement_equal"] = _placement_set(pre) == _placement_set(post)
        checks["pad_nets_equal"] = _pad_net_set(pre) == _pad_net_set(post)
        checks["vias_equal"] = _via_set(pre) == _via_set(post)
        pre_outline = validate_outline(pre, plan["board"])
        post_outline = validate_outline(post, plan["board"])
        checks["outline_valid"] = bool(pre_outline["ok"] and post_outline["ok"])
        res["details"]["outline"] = {"pre": pre_outline, "post": post_outline}
        if not checks["outline_valid"]:
            errors.append("板框无效：保存前=%s 重开后=%s" % (pre_outline["errors"], post_outline["errors"]))
        checks["outline_equal"] = _outline_set(pre) == _outline_set(post)
        cpre, cpost = canonical_copper(pre), canonical_copper(post)
        checks["copper_geometry_union_equal"] = cpre == cpost
        if cpre != cpost:
            diffs = []
            for k in sorted(set(cpre) | set(cpost)):
                if cpre.get(k) != cpost.get(k):
                    diffs.append({"key": k, "pre": cpre.get(k), "post": cpost.get(k)})
            res["geometry_diffs"] = diffs[:20]
        # 线段 ID / 拆分合并解释
        pre_lines = {str(l["id"]): l for l in (pre.get("lines") or [])}
        post_lines = {str(l["id"]): l for l in (post.get("lines") or [])}
        same_ids = set(pre_lines) & set(post_lines)
        changed_geom_same_id = [i for i in same_ids
                                if (round(pre_lines[i]["x1"], 3), round(pre_lines[i]["y1"], 3), round(pre_lines[i]["x2"], 3), round(pre_lines[i]["y2"], 3),
                                    pre_lines[i].get("layer"), round(float(pre_lines[i]["width"]), 3), pre_lines[i].get("net"))
                                != (round(post_lines[i]["x1"], 3), round(post_lines[i]["y1"], 3), round(post_lines[i]["x2"], 3), round(post_lines[i]["y2"], 3),
                                    post_lines[i].get("layer"), round(float(post_lines[i]["width"]), 3), post_lines[i].get("net"))]
        pre_multiset = sorted((l.get("net"), int(l["layer"]), round(float(l["width"]), 3),
                               tuple(sorted(((round(l["x1"], 3), round(l["y1"], 3)), (round(l["x2"], 3), round(l["y2"], 3))))))
                              for l in pre_lines.values())
        post_multiset = sorted((l.get("net"), int(l["layer"]), round(float(l["width"]), 3),
                                tuple(sorted(((round(l["x1"], 3), round(l["y1"], 3)), (round(l["x2"], 3), round(l["y2"], 3))))))
                               for l in post_lines.values())
        res["details"]["lines"] = {
            "pre_count": len(pre_lines), "post_count": len(post_lines),
            "pre_ids_absent_after_reopen": len(set(pre_lines) - set(post_lines)),
            "post_ids_new_after_reopen": len(set(post_lines) - set(pre_lines)),
            "same_ids": len(same_ids),
            "same_ids_but_geometry_changed": len(changed_geom_same_id),
            "pre_geometry_multiset_equal_post": pre_multiset == post_multiset,
            "explanation": (
                "保存前与重开后铜段数量/ID/几何一致（%d 段同 ID）；按网络/层/宽度的铜几何区间并集、连通性、焊盘映射、过孔集合与器件布局逐一比较" % len(pre_lines)
                if (pre_multiset == post_multiset and len(pre_lines) == len(post_lines) and len(set(pre_lines) - set(post_lines)) == 0)
                else ("重开后铜段 ID/数量或拆段发生变化（EDA 在交点/端点处拆分或合并同网线段）；按网络/层/宽度的铜几何区间并集、连通性、焊盘映射、过孔集合与器件布局逐一比较（不依赖 ID）")),
        }
    else:
        for k in ("placement_equal", "pad_nets_equal", "vias_equal", "outline_equal", "copper_geometry_union_equal"):
            checks[k] = False
        checks["outline_valid"] = bool(validate_outline(pre, plan["board"])["ok"] and validate_outline(post, plan["board"])["ok"])
        res["details"]["lines"] = {"pre_count": None, "post_count": None, "pre_ids_absent_after_reopen": None,
                                   "post_ids_new_after_reopen": None, "same_ids": None,
                                   "same_ids_but_geometry_changed": None, "pre_geometry_multiset_equal_post": None,
                                   "explanation": "采集不完整或几何无效：未进行线段/布局等值比较"}
    res["checks"] = checks
    res["ok"] = bool(all(checks.values()) and not errors)
    return res


# ---------------------------------------------------------------------------
# 原理图 -> PCB 同步核对
# ---------------------------------------------------------------------------
def verify_sync(before, after, plan, meta=None):
    """核对 PCB importChanges 同步前后：11 器件、26 焊盘、6 网、25 接入引脚 + U1.5 空。"""
    meta = meta or {}
    before = before if isinstance(before, dict) else {}
    after = after if isinstance(after, dict) else {}
    errors, warnings = [], []
    pb, pa = before.get("project") or {}, after.get("project") or {}
    pcb_b, pcb_a = before.get("pcb") or {}, after.get("pcb") or {}

    def cnt(s, key):
        v = s.get(key)
        return len(v) if isinstance(v, list) else None

    counts_b = {k: cnt(before, k) for k in ("components", "pads", "lines", "vias", "polylines")}
    counts_a = {k: cnt(after, k) for k in ("components", "pads", "lines", "vias", "polylines")}
    cap_b_ok, cap_b_errs = _capture_usable(before)
    cap_a_ok, cap_a_errs = _capture_usable(after)
    if not cap_b_ok:
        errors.append("同步前快照采集不完整：%s" % cap_b_errs)
    if not cap_a_ok:
        errors.append("同步后快照采集不完整：%s" % cap_a_errs)
    if not pb.get("uuid") or not pa.get("uuid"):
        errors.append("同步前后工程 UUID 缺失")
    elif pb.get("uuid") != pa.get("uuid"):
        errors.append("同步前后工程 UUID 不同")
    if not pcb_b.get("uuid") or not pcb_a.get("uuid"):
        errors.append("同步前后 PCB UUID 缺失")
    elif pcb_b.get("uuid") != pcb_a.get("uuid"):
        errors.append("同步前后 PCB UUID 不同")
    # 目标唯一性（若快照带 pcbs 列表）
    for label, snap in (("同步前", before), ("同步后", after)):
        pcbs = snap.get("pcbs")
        if isinstance(pcbs, list):
            if len(pcbs) != 1:
                errors.append("%s快照工程内 PCB 数量不唯一：%d" % (label, len(pcbs)))
            elif (snap.get("pcb") or {}).get("uuid") != pcbs[0].get("uuid"):
                errors.append("%s快照当前 PCB 与工程 PCB 列表不一致" % label)
    # 同步前必须全空（器件/焊盘/走线/过孔/板框）
    if counts_b and any(v is None for v in counts_b.values()):
        errors.append("同步前字段缺失：%s" % counts_b)
    elif counts_b and any(v != 0 for v in counts_b.values()):
        errors.append("同步前 PCB 非空（应全为 0）：%s" % counts_b)
    if counts_a and any(v is None for v in counts_a.values()):
        errors.append("同步后字段缺失：%s" % counts_a)
    else:
        if counts_a["components"] != 11:
            errors.append("同步后器件数 %s != 11" % counts_a["components"])
        if counts_a["pads"] != 26:
            errors.append("同步后焊盘数 %s != 26" % counts_a["pads"])
        if counts_a["lines"] or counts_a["vias"] or counts_a["polylines"]:
            errors.append("同步后出现走线/过孔/板框（不应由 importChanges 生成）：%s" % counts_a)
    # 位号 / 封装
    comps = sorted([c for c in (after.get("components") or []) if isinstance(c, dict)], key=lambda c: str(c.get("designator")))
    exp_fp = plan.get("expected_footprints") or {}
    comp_rows = []
    seen = set()
    for c in comps:
        des = c.get("designator")
        seen.add(des)
        fpname = (c.get("footprint") or {}).get("name") if isinstance(c.get("footprint"), dict) else c.get("footprint")
        ok = des in exp_fp and fpname == exp_fp.get(des)
        comp_rows.append({"designator": des, "name": c.get("name"), "footprint": fpname, "layer": c.get("layer"), "ok": ok})
        if not ok:
            errors.append("同步器件 %s 封装/位号异常：%s" % (des, fpname))
    for des in exp_fp:
        if des not in seen:
            errors.append("同步后缺器件 %s" % des)
    # 焊盘映射
    try:
        pmap, unmapped = pad_map(after)
    except Exception as e:
        pmap, unmapped = {}, ["<pad_map error: %s>" % e]
        errors.append("同步后焊盘映射解析失败：%s" % e)
    if unmapped:
        errors.append("同步后存在未归属焊盘：%s" % unmapped)
    exp_keys = {"%s.%s" % (p["designator"], p["pin"]): p for p in plan["expected_pads"]}
    net_errors = []
    multi = {}
    pad_rows = []
    for key, want in sorted(exp_keys.items()):
        got = pmap.get(key)
        if not got:
            net_errors.append("缺焊盘 %s" % key)
            pad_rows.append({"ref": key, "ok": False, "expected_net": want["net"]})
            continue
        ok = (got["net"] == want["net"]) and int(got["layer"]) == int(want["layer"])
        pad_rows.append({"ref": key, "net": got["net"], "expected_net": want["net"], "layer": got["layer"],
                         "shape": got["shape"], "hole": got["hole"], "pad_id": got["pad_id"], "x": got["x"], "y": got["y"], "ok": ok})
        if not ok:
            net_errors.append("%s 网络/层不符：实际 %s/%s 期望 %s/%s" % (key, got["net"], got["layer"], want["net"], want["layer"]))
    extra = sorted(set(pmap) - set(exp_keys))
    if extra:
        net_errors.append("出现期望之外焊盘：%s" % extra)
    if pmap.get("U1.5", {}).get("net") not in (None, ""):
        net_errors.append("U1.5 不是有意空网络：%s" % pmap.get("U1.5", {}).get("net"))
    # 多焊盘映射：每个 器件.引脚 是否对应多个焊盘
    key_counts = {}
    for k in pmap:
        key_counts[k] = key_counts.get(k, 0) + 1
    multi = {k: v for k, v in key_counts.items() if v > 1}
    if multi:
        warnings.append("存在同一引脚映射多焊盘的器件：%s" % multi)
    if net_errors:
        errors.extend(net_errors)
    # 每网络引脚集合 / 每器件焊盘数
    by_net = {}
    for k, p in pmap.items():
        by_net.setdefault(p["net"] or "", []).append(k)
    by_net = {k: sorted(v) for k, v in sorted(by_net.items())}
    exp_net_sorted = {n: sorted(v) for n, v in plan["expected_pin_nets"].items()}
    nets_match = all(by_net.get(n) == exp_net_sorted[n] for n in exp_net_sorted) and set(x for x in by_net if x) == set(exp_net_sorted)
    if not nets_match:
        errors.append("同步后 6 网络引脚集合与期望/21 号不一致")
    pads_per_comp = {}
    for des in exp_fp:
        pads_per_comp[des] = sum(1 for k, p in pmap.items() if p["designator"] == des)
    exp_pad_count_per = {}
    for p in plan["expected_pads"]:
        exp_pad_count_per[p["designator"]] = exp_pad_count_per.get(p["designator"], 0) + 1
    pads_per_comp_ok = pads_per_comp == exp_pad_count_per
    if not pads_per_comp_ok:
        errors.append("每器件焊盘数不符：%s vs %s" % (pads_per_comp, exp_pad_count_per))
    layers = after.get("layers") or []
    stack = after.get("stackup") or {}
    stack_copper_ids = {l.get("layerId") for l in (stack.get("layers") or []) if l.get("kind") == "copper"}
    copper_layers = [l for l in layers if l.get("type") in ("SIGNAL", "PLANE") and (not stack_copper_ids or l.get("id") in stack_copper_ids)]
    res = {
        "schema": SCHEMA_SYNC,
        "ok": not errors,
        "errors": errors, "warnings": warnings,
        "capture": {"before": {"ok": cap_b_ok, "errors": cap_b_errs}, "after": {"ok": cap_a_ok, "errors": cap_a_errs}},
        "project": {"before": pb, "after": pa},
        "pcb": {"before": pcb_b, "after": pcb_a},
        "editor": meta.get("editor"),
        "units": "mil",
        "layers": {"all": layers, "copper": copper_layers, "board_outline_layer_id": 11},
        "stackup": after.get("stackup"),
        "counts": {"before": counts_b, "after": counts_a},
        "differences": {
            "components_added": sorted(seen),
            "pads_added": len(pmap),
            "nets_bound": {n: len(v) for n, v in by_net.items() if n},
            "open_pads": by_net.get("", []),
            "tracks_added": counts_a["lines"], "vias_added": counts_a["vias"], "outline_added": counts_a["polylines"],
        },
        "components": comp_rows,
        "pads_per_component": pads_per_comp,
        "multi_pad_mapping": multi,
        "pin_pad_mapping": pad_rows,
        "net_groups": by_net,
        "expected_net_groups": exp_net_sorted,
        "nets_match_21": bool(nets_match),
        "net_names": after.get("net_names"),
        "board_link": {"boards": after.get("boards")},
    }
    return res
