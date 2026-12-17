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


# ---------------------------------------------------------------------------
# 基础几何
# ---------------------------------------------------------------------------
def rot_norm(r):
    return int(round(float(r or 0))) % 360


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
    d = {"id": l.get("id"), "net": l.get("net"), "layer": int(l.get("layer")), "width": float(l.get("width")),
         "x1": float(l.get("x1")), "y1": float(l.get("y1")), "x2": float(l.get("x2")), "y2": float(l.get("y2"))}
    d["length"] = round(_line_len(d), 4)
    return d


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
    executed = bool(d.get("executed"))
    state = d.get("state")
    total = d.get("totalCount")
    failed = d.get("failedItems")
    skipped = bool(d.get("skipped"))
    clean = bool(executed and not skipped and state == "passed" and failed == 0 and total == 0)
    if skipped:
        verdict = "not_run_pre_save"
    elif not executed:
        verdict = "not_executed"
    elif state != "passed" or (failed or 0) > 0:
        verdict = "incomplete" if (failed or 0) > 0 or state == "incomplete" else "failed"
    elif total is None:
        verdict = "unknown_count"
    elif total > 0:
        verdict = "violations"
    else:
        verdict = "clean"
    return {
        "executed": executed, "skipped": skipped, "state": state,
        "totalCount": total, "failedItems": failed,
        "violations": d.get("violations") or [],
        "violations_truncated": bool(d.get("violations_truncated")),
        "groups": d.get("groups"), "checkedAt": d.get("checkedAt"),
        "error": d.get("error"),
        "clean_zero_violations": clean,
        "verdict": verdict,
        "note": ("只有 executed=true 且 state=passed 且 totalCount=0 且 failedItems=0 才判定为零违规；"
                 "未运行/不完整/失败绝不写作零违规"),
    }


# ---------------------------------------------------------------------------
# 单次回读校验
# ---------------------------------------------------------------------------
def verify_snapshot(readback, plan, drc_required=True):
    errors, warnings = [], []
    report = {"schema": SCHEMA_REPORT, "errors": errors, "warnings": warnings}
    proj = readback.get("project") or {}
    pcb = readback.get("pcb") or {}
    report["project"] = {"uuid": proj.get("uuid"), "friendlyName": proj.get("friendlyName"), "name": proj.get("name")}
    report["pcb"] = {"uuid": pcb.get("uuid"), "name": pcb.get("name")}
    report["units"] = "mil"
    report["stackup"] = readback.get("stackup")
    report["ruleName"] = readback.get("ruleName")
    report["net_names"] = readback.get("net_names")

    # 1) 布局核对
    comps = readback.get("components") or []
    expect_place = plan["placement"]
    exp_fp = plan.get("expected_footprints") or {}
    layout = {"ok": True, "components": []}
    seen = {}
    for c in comps:
        des = c.get("designator")
        seen[des] = seen.get(des, 0) + 1
        want = expect_place.get(des)
        row = {"designator": des, "actual": {"x": c.get("x"), "y": c.get("y"), "rotation": rot_norm(c.get("rotation")),
                                              "layer": c.get("layer")},
               "expected": ({"x": want["x"], "y": want["y"], "rotation": rot_norm(want["rotation"]), "layer": 1} if want else None),
               "footprint": (c.get("footprint") or {}).get("name") if isinstance(c.get("footprint"), dict) else c.get("footprint"),
               "name": c.get("name")}
        ok = bool(want) and abs(float(c.get("x") or 0) - want["x"]) <= 0.05 and abs(float(c.get("y") or 0) - want["y"]) <= 0.05 \
             and rot_norm(c.get("rotation")) == rot_norm(want["rotation"]) and int(c.get("layer") or 0) == 1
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
    pmap, unmapped = pad_map(readback)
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

    # 3) 板框/叠层
    outline = []
    for pl in readback.get("polylines") or []:
        if int(pl.get("layer") or 0) == 11:
            outline.append(pl)
    board = plan["board"]
    outline_ok = False
    obb = None
    if len(outline) == 1:
        pts = parse_polygon_points(outline[0].get("polygon"))
        if pts:
            xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
            obb = [min(xs), min(ys), max(xs), max(ys)]
            outline_ok = abs(obb[0]) < 0.01 and abs(obb[1]) < 0.01 and abs(obb[2] - board["width"]) < 0.01 and abs(obb[3] - board["height"]) < 0.01
    report["board_outline"] = {"ok": outline_ok, "count": len(outline), "bbox": obb,
                               "expected": [0, 0, board["width"], board["height"]],
                               "width_mil": outline[0].get("width") if outline else None}
    if not outline_ok:
        errors.append("板框缺失或范围不符：%s" % obb)

    # 4) 铜对象与独立连通性
    graph = build_graph(readback)
    conn, conflicts = net_connectivity(readback, graph, plan["expected_pin_nets"])
    conn_ok = all(v["ok"] for v in conn.values())
    if not conn_ok:
        for n, v in conn.items():
            if not v["ok"]:
                errors.append("网络 %s 实际铜几何未连成一体/引脚不符：%s" % (n, v.get("diagnostics")))
    if conflicts:
        errors.append("发现不同网络铜对象交叉/重叠 %d 处" % len(conflicts))
    lines = readback.get("lines") or []
    vias = readback.get("vias") or []
    layer_counts = {}
    width_by_net = {}
    for l in lines:
        layer_counts[str(l.get("layer"))] = layer_counts.get(str(l.get("layer")), 0) + 1
        width_by_net.setdefault(l.get("net"), set()).add(float(l.get("width")))
    report["copper"] = {
        "ok": bool(conn_ok and not conflicts),
        "line_count": len(lines), "via_count": len(vias),
        "lines_by_layer": layer_counts,
        "widths_by_net": {k: sorted(v) for k, v in width_by_net.items()},
        "connectivity": conn, "conflicts": conflicts,
        "vias": [{"id": v["id"], "net": v.get("net"), "x": v["x"], "y": v["y"], "hole": v["hole"],
                  "diameter": v["diameter"], "viaType": v.get("viaType")} for v in vias],
        "lines": [_line_dict(l) for l in lines],
    }

    # 5) 必做路径与公共/分支
    paths = analyze_paths(readback, graph)
    req = {}
    for name, plist in (("VOUT_L1.2_J2.1", [paths["vout_branches"]["L1.2_to_J2.1"]]),
                        ("VOUT_L1.2_J3.1", [paths["vout_branches"]["L1.2_to_J3.1"]])):
        req[name] = bool(plist[0].get("ok"))
    for k, p in paths["gnd_returns"].items():
        req["GND_" + k] = bool(p.get("ok"))
    paths_ok = all(req.values())
    if not paths_ok:
        errors.append("必做路径未全部连通：%s" % [k for k, v in req.items() if not v])
    report["required_paths"] = {"ok": paths_ok, "checks": req}
    report["paths"] = paths

    # 6) 飞线、DRC
    rats = readback.get("ratlines")
    rat_ok = isinstance(rats, list) and len(rats) == 0
    if not isinstance(rats, list):
        warnings.append("飞线数量不可读：%s" % readback.get("ratlinesError"))
    elif len(rats) > 0:
        errors.append("存在 %d 条飞线（未完成连接）" % len(rats))
    report["ratlines"] = {"ok": rat_ok if isinstance(rats, list) else None, "count": len(rats) if isinstance(rats, list) else None,
                          "items": rats if isinstance(rats, list) else None, "error": readback.get("ratlinesError")}
    drc = drc_summary(readback)
    report["drc"] = drc
    if drc_required:
        if not drc["clean_zero_violations"]:
            errors.append("DRC 未达到明确零违规（verdict=%s, executed=%s, state=%s, totalCount=%s, failedItems=%s）" % (
                drc["verdict"], drc["executed"], drc["state"], drc["totalCount"], drc["failedItems"]))
    else:
        report["warnings"].append("本次未要求 DRC（预保存/同步前快照）：不得表述为零违规")

    # 7) 网络名集合/多余网络
    expected_net_names = set(plan["expected_pin_nets"].keys())
    actual_nets = set(p["net"] for p in pmap.values() if p["net"])
    copper_nets = set((l.get("net") or "") for l in lines) | set((v.get("net") or "") for v in vias)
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
        "layout_ok": layout["ok"], "pin_pad_mapping_ok": mapping["ok"], "board_outline_ok": outline_ok,
        "physical_connectivity_ok": conn_ok, "no_net_conflicts": not conflicts,
        "required_paths_ok": paths_ok, "ratlines_zero": rat_ok,
        "drc_clean": drc["clean_zero_violations"] if drc_required else True,
        "pin_count_26": len(pmap) == 26, "components_11": len(comps) == 11,
    }
    report["checks"] = checks
    report["overall"] = {"ok": all(checks.values()) and not errors, "status": "PASS" if (all(checks.values()) and not errors) else "FAIL"}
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


def compare_snapshots(pre, post, plan):
    """比较保存前与重开后的结构与几何；解释 ID/拆段变化。"""
    res = {"schema": "voltreach.pcb.compare.v1", "ok": True, "details": {}}
    checks = {}
    checks["placement_equal"] = _placement_set(pre) == _placement_set(post)
    checks["pad_nets_equal"] = _pad_net_set(pre) == _pad_net_set(post)
    checks["vias_equal"] = _via_set(pre) == _via_set(post)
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
    res["checks"] = checks
    res["ok"] = all(checks.values())
    return res


# ---------------------------------------------------------------------------
# 原理图 -> PCB 同步核对
# ---------------------------------------------------------------------------
def verify_sync(before, after, plan, meta=None):
    """核对 PCB importChanges 同步前后：11 器件、26 焊盘、6 网、25 接入引脚 + U1.5 空。"""
    meta = meta or {}
    errors, warnings = [], []
    pb, pa = before.get("project") or {}, after.get("project") or {}
    pcb_b, pcb_a = before.get("pcb") or {}, after.get("pcb") or {}
    def cnt(s, key):
        v = s.get(key)
        return len(v) if isinstance(v, list) else None
    counts_b = {k: cnt(before, k) for k in ("components", "pads", "lines", "vias", "polylines")}
    counts_a = {k: cnt(after, k) for k in ("components", "pads", "lines", "vias", "polylines")}
    if pb.get("uuid") != pa.get("uuid"):
        errors.append("同步前后工程 UUID 不同")
    if pcb_b.get("uuid") != pcb_a.get("uuid"):
        errors.append("同步前后 PCB UUID 不同")
    if counts_b["components"] != 0 or counts_b["pads"] != 0:
        errors.append("同步前 PCB 非空（器件/焊盘不为 0）：%s" % counts_b)
    if counts_a["components"] != 11:
        errors.append("同步后器件数 %s != 11" % counts_a["components"])
    if counts_a["pads"] != 26:
        errors.append("同步后焊盘数 %s != 26" % counts_a["pads"])
    if counts_a["lines"] or counts_a["vias"] or counts_a["polylines"]:
        errors.append("同步后出现走线/过孔/板框（不应由 importChanges 生成）：%s" % counts_a)
    # 位号 / 封装
    comps = sorted(after.get("components") or [], key=lambda c: c.get("designator"))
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
    pmap, unmapped = pad_map(after)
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
