#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""VoltReach V0.8：局部加宽的安全预检（纯离线、只读快照与规则，不接触 EDA、不写任何文件）。

42A 的 rank_width.py 只做电气候选排序，没有空间/锁定/禁改区判断；本模块在其输出进入
EDA 之前，用真实回读快照（`readback_pcb.js` 输出）与快照内自带的 `ruleConfig` 间距矩阵，
逐项核对候选修改是否有可用的物理空间：

  * 图元 ID 唯一、net/layer/原宽与快照一致；目标宽 > 原宽（绝不缩窄）、在上限与候选宽度表内；
  * 锁定图元、外部禁改 ID、禁改区（keepout）一律拒绝；
  * 加宽后的铜（以原中心线、目标半宽表示）不得与异网同层走线/焊盘/过孔/孔洞/板框间距不足，
    也不得越出板框；
  * 规则表不可解析、对象类型不受支持、快照缺字段 -> 按“未知即拒绝”，绝不当作安全。

所有判定只依据输入数据；本模块不授权写入（write_authorized 恒为 False），
是否写入由调用方在隔离副本上单独确认。
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys

SCHEMA = "voltreach.v08.precheck.v1"
MIL_PER_MM = 1000.0 / 25.4
EPS = 1e-9
UNIT = "mil"


class PrecheckError(ValueError):
    pass


# ---------------------------------------------------------------------------
# 基础几何（单位 mil；点/线段/多边形）
# ---------------------------------------------------------------------------
def _finite(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def dist_point_seg(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    if L2 <= EPS:
        return math.hypot(px - ax, py - ay)
    t = ((px - ax) * dx + (py - ay) * dy) / L2
    t = max(0.0, min(1.0, t))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _orient(ax, ay, bx, by, cx, cy):
    return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)


def segs_intersect(a, b, c, d):
    o1 = _orient(a[0], a[1], b[0], b[1], c[0], c[1])
    o2 = _orient(a[0], a[1], b[0], b[1], d[0], d[1])
    o3 = _orient(c[0], c[1], d[0], d[1], a[0], a[1])
    o4 = _orient(c[0], c[1], d[0], d[1], b[0], b[1])
    if ((o1 > EPS and o2 < -EPS) or (o1 < -EPS and o2 > EPS)) and \
       ((o3 > EPS and o4 < -EPS) or (o3 < -EPS and o4 > EPS)):
        return True

    def on(p, q, r):
        return min(p[0], q[0]) - EPS <= r[0] <= max(p[0], q[0]) + EPS and \
               min(p[1], q[1]) - EPS <= r[1] <= max(p[1], q[1]) + EPS
    if abs(o1) <= EPS and on(a, b, c):
        return True
    if abs(o2) <= EPS and on(a, b, d):
        return True
    if abs(o3) <= EPS and on(c, d, a):
        return True
    if abs(o4) <= EPS and on(c, d, b):
        return True
    return False


def dist_seg_seg(a, b, c, d):
    if segs_intersect(a, b, c, d):
        return 0.0
    return min(dist_point_seg(a[0], a[1], c[0], c[1], d[0], d[1]),
               dist_point_seg(b[0], b[1], c[0], c[1], d[0], d[1]),
               dist_point_seg(c[0], c[1], a[0], a[1], b[0], b[1]),
               dist_point_seg(d[0], d[1], a[0], a[1], b[0], b[1]))


def point_in_poly(x, y, poly):
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            xi = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if xi > x:
                inside = not inside
    return inside


def _rotate(dx, dy, deg):
    r = math.radians(deg or 0.0)
    c, s = math.cos(r), math.sin(r)
    return dx * c - dy * s, dx * s + dy * c


def pad_polygon(pad):
    """把快照中的焊盘（矩形，带旋转）转成多边形；圆/椭圆返回 None（按外接圆处理）。"""
    shape = pad.get("pad")
    if isinstance(shape, list) and len(shape) >= 3 and str(shape[0]).upper() in ("RECT", "RECTANGLE"):
        w, h = float(shape[1]), float(shape[2])
        cx, cy = float(pad["x"]), float(pad["y"])
        rot = float(pad.get("rotation") or 0.0)
        pts = []
        for sx, sy in ((-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)):
            dx, dy = _rotate(sx, sy, rot)
            pts.append((cx + dx, cy + dy))
        return pts
    return None


def pad_circle(pad):
    shape = pad.get("pad")
    cx, cy = float(pad["x"]), float(pad["y"])
    if isinstance(shape, list) and len(shape) >= 3:
        if str(shape[0]).upper() in ("ELLIPSE", "OVAL", "CIRCLE"):
            return cx, cy, max(float(shape[1]), float(shape[2])) / 2.0
        return cx, cy, math.hypot(float(shape[1]), float(shape[2])) / 2.0
    return cx, cy, 0.0


def seg_to_polygon_dist(a, b, poly):
    if point_in_poly(a[0], a[1], poly) or point_in_poly(b[0], b[1], poly):
        return 0.0
    n = len(poly)
    best = float("inf")
    for i in range(n):
        c, d = poly[i], poly[(i + 1) % n]
        best = min(best, dist_seg_seg(a, b, c, d))
    return best


def seg_to_rect_dist(a, b, rect):
    x1, y1, x2, y2 = rect
    poly = [(min(x1, x2), min(y1, y2)), (max(x1, x2), min(y1, y2)),
            (max(x1, x2), max(y1, y2)), (min(x1, x2), max(y1, y2))]
    return seg_to_polygon_dist(a, b, poly)


def parse_outline(polygon):
    """解析快照板框 polygon 源（[x0,y0,'L', x1,y1, ...]）为顶点列表；不支持的命令抛错。"""
    if not isinstance(polygon, list) or len(polygon) < 9 or not (_finite(polygon[0]) and _finite(polygon[1])):
        raise PrecheckError("板框 polygon 结构不受支持")
    x0, y0 = float(polygon[0]), float(polygon[1])
    pts = [(x0, y0)]
    i = 2
    cur = (x0, y0)
    while i < len(polygon):
        cmd = polygon[i]
        if cmd == "L":
            i += 1
            while i + 1 < len(polygon) and _finite(polygon[i]) and _finite(polygon[i + 1]):
                cur = (float(polygon[i]), float(polygon[i + 1]))
                pts.append(cur)
                i += 2
        elif cmd in ("A", "ARC"):
            raise PrecheckError("板框包含圆弧命令，当前预检不支持")
        elif isinstance(cmd, str):
            raise PrecheckError("板框包含未知命令：%r" % (cmd,))
        else:
            raise PrecheckError("板框 polygon 数值序列异常")
    # 去掉闭合重复点
    if len(pts) > 1 and abs(pts[0][0] - pts[-1][0]) <= EPS and abs(pts[0][1] - pts[-1][1]) <= EPS:
        pts = pts[:-1]
    if len(pts) < 3:
        raise PrecheckError("板框顶点不足 3 个")
    return pts


# ---------------------------------------------------------------------------
# 规则表与约束抽取
# ---------------------------------------------------------------------------
def _rule_table(rule_config, copper_thickness_um):
    """取 Safe Spacing 间距矩阵；仅接受 35µm→1oz、70µm→2oz。返回 (lookup_mm, meta)。"""
    if not isinstance(rule_config, dict):
        raise PrecheckError("快照缺少 ruleConfig")
    safe = ((rule_config.get("Spacing") or {}).get("Safe Spacing"))
    if not isinstance(safe, dict):
        raise PrecheckError("ruleConfig 缺少 Spacing/Safe Spacing")
    if copper_thickness_um is None:
        raise PrecheckError("未提供铜厚，无法选择 1oz/2oz 间距表")
    if abs(copper_thickness_um - 35.0) <= 1.5:
        key = "copperThickness1oz"
    elif abs(copper_thickness_um - 70.0) <= 3.0:
        key = "copperThickness2oz"
    else:
        raise PrecheckError("铜厚 %.2f µm 无对应间距表（仅支持 35/70 µm）" % copper_thickness_um)
    t = safe.get(key)
    if not isinstance(t, dict):
        raise PrecheckError("间距表缺少 %s" % key)
    if t.get("unit") != "mm":
        raise PrecheckError("间距表单位不是 mm：%r" % (t.get("unit"),))
    cols, rows = t.get("column"), t.get("row")
    table = ((t.get("tables") or {}).get("1") or {}).get("content")
    if not (isinstance(cols, list) and isinstance(rows, list) and isinstance(table, list)):
        raise PrecheckError("间距表结构不完整")

    def lookup(rname, cname):
        if rname in cols and cname in cols:
            ri, ci = rows.index(rname), cols.index(cname)
        elif cname in rows and rname in cols:  # 行多出 Hole（无对应列）
            ri, ci = rows.index(cname), cols.index(rname)
        else:
            raise PrecheckError("间距表缺少 %s/%s" % (rname, cname))
        v = table[ri][ci] if ri >= ci else table[ci][ri]
        if not _finite(v) or v < 0:
            raise PrecheckError("间距表值非法 %s/%s" % (rname, cname))
        return float(v)

    try:
        mm = {
            "track_track": lookup("Track", "Track"),
            "track_pad": max(lookup("Track", "SMD Pad"), lookup("Track", "TH Pad")),
            "track_via": lookup("Track", "Via"),
            "track_outline": lookup("Track", "Board Outline"),
            "track_hole": lookup("Track", "Hole"),
            "track_pour": lookup("Track", "Copper/Plane Zone"),
        }
    except (IndexError, TypeError) as exc:
        raise PrecheckError("间距矩阵读取异常：%s" % exc)
    mil = {k: v * MIL_PER_MM for k, v in mm.items()}
    meta = {"table": key, "unit_source": "mm", "mil_per_mm": MIL_PER_MM,
            "clearance_mil": {k: round(v, 6) for k, v in mil.items()},
            "clearance_mm": {k: v for k, v in mm.items()},
            "rule": "快照 ruleConfig.Spacing.Safe Spacing %s.tables['1']（演示板规则，非板厂通用标准）" % key}
    return mil, meta


def _line_rect_intersects(l, rect):
    x1, y1, x2, y2 = rect
    a, b = (float(l["x1"]), float(l["y1"])), (float(l["x2"]), float(l["y2"]))
    # 线段与矩形相交/落入矩形
    if point_in_poly(a[0], a[1], [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]) or \
       point_in_poly(b[0], b[1], [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]):
        return True
    return seg_to_rect_dist(a, b, rect) <= EPS


def extract_constraints(snapshot, extra=None):
    """从快照 + 外部约束文件抽取真实约束（锁定、禁改区、板框、孔/铺铜、规则）。"""
    extra = extra or {}
    if not isinstance(snapshot, dict):
        raise PrecheckError("快照不是对象")
    for k in ("lines", "pads", "vias", "polylines"):
        if not isinstance(snapshot.get(k), list):
            raise PrecheckError("快照缺少列表字段 %s" % k)
    locked = sorted(l["id"] for l in snapshot["lines"] if l.get("locked") is True)
    outlines = []
    unknown_outline = []
    for p in snapshot["polylines"]:
        if p.get("layer") == 11:
            try:
                outlines.append({"id": p.get("id"), "vertices": parse_outline(p.get("polygon")), "net": p.get("net")})
            except PrecheckError as exc:
                unknown_outline.append({"id": p.get("id"), "error": str(exc)})
    if not outlines:
        raise PrecheckError("快照没有可解析的板框（层 11 polyline）")
    if unknown_outline:
        raise PrecheckError("存在无法解析的板框对象：%s" % unknown_outline)
    keepouts = []
    for i, r in enumerate(extra.get("keepout_regions") or []):
        if not isinstance(r, dict) or not all(_finite(r.get(k)) for k in ("x1", "y1", "x2", "y2")):
            raise PrecheckError("keepout_regions[%d] 非法" % i)
        keepouts.append({"name": r.get("name") or ("keepout_%d" % (i + 1)),
                         "rect": (min(r["x1"], r["x2"]), min(r["y1"], r["y2"]), max(r["x1"], r["x2"]), max(r["y1"], r["y2"])),
                         "layer": r.get("layer")})
    protected_extra = list(extra.get("protected_ids") or [])
    known = {l["id"] for l in snapshot["lines"]}
    unknown_protected = [x for x in protected_extra if x not in known]
    if unknown_protected:
        raise PrecheckError("protected_ids 含未知图元：%s" % unknown_protected)
    keepout_hit = []
    for l in snapshot["lines"]:
        for k in keepouts:
            if k["layer"] in (None, l.get("layer")) and _line_rect_intersects(l, k["rect"]):
                keepout_hit.append(l["id"])
    protected_ids = sorted(set(protected_extra) | set(locked) | set(keepout_hit))
    copper_polylines = [p.get("id") for p in snapshot["polylines"] if p.get("layer") != 11]
    holes = []
    for p in snapshot["pads"]:
        h = p.get("hole")
        if isinstance(h, list) and len(h) >= 2 and _finite(h[1]) and h[1] > 0:
            holes.append({"id": p.get("id"), "net": p.get("net"), "x": float(p["x"]), "y": float(p["y"]),
                          "diameter": float(h[1])})
    return {
        "locked_ids": locked, "keepout_regions": [{"name": k["name"], "rect": list(k["rect"]), "layer": k["layer"]} for k in keepouts],
        "keepout_intersecting_ids": sorted(set(keepout_hit)), "protected_input_ids": sorted(protected_extra),
        "protected_ids": protected_ids, "board_outlines": [{"id": o["id"], "vertices": [list(v) for v in o["vertices"]]} for o in outlines],
        "copper_polylines": copper_polylines,
        "holes": holes,
        "counts": {"lines": len(snapshot["lines"]), "pads": len(snapshot["pads"]), "vias": len(snapshot["vias"]),
                   "polylines": len(snapshot["polylines"]), "outlines": len(outlines), "holes": len(holes),
                   "copper_polylines": len(copper_polylines),
                   "copper_pours": 0},
        "copper_pour_note": "快照接口未提供铺铜/填充区对象；本板 polylines 仅含板框，无铺铜填充对象（不能声称已核对铺铜）",
    }


def derive_policy(snapshot, base_policy, extra=None):
    """由真实约束导出接入 42A 的 policy：演示参数沿用 base_policy，protected_ids 由快照+禁改区真实提取。"""
    cons = extract_constraints(snapshot, extra)
    pol = {
        "reserve_mv": base_policy["reserve_mv"],
        "widths_mil": list(base_policy["widths_mil"]),
        "max_width_mil": base_policy["max_width_mil"],
        "max_edits": base_policy["max_edits"],
        "protected_ids": list(cons["protected_ids"]),
        "derivation": {
            "rules": "protected_ids = 快照锁定图元 ∪ 与禁改区相交的图元 ∪ 外部显式 protected_ids",
            "locked_ids": cons["locked_ids"], "keepout_intersecting_ids": cons["keepout_intersecting_ids"],
            "protected_input_ids": cons["protected_input_ids"], "keepout_regions": cons["keepout_regions"],
            "demo_params_from": "42A policy.json（演示参数，非板厂标准）",
        },
    }
    return pol, cons


# ---------------------------------------------------------------------------
# 预检
# ---------------------------------------------------------------------------
def _norm_edit(e, i):
    if not isinstance(e, dict):
        raise PrecheckError("edits[%d] 不是对象" % i)
    pid = e.get("id") or e.get("primitive_id")
    if not isinstance(pid, str) or not pid:
        raise PrecheckError("edits[%d] 缺少图元 ID" % i)
    src = e.get("from", e.get("was_mil", e.get("from_mil")))
    dst = e.get("target", e.get("target_mil", e.get("to_mil")))
    if not (_finite(src) and _finite(dst)):
        raise PrecheckError("edits[%d] (%s) 原宽/目标宽缺失或非数值" % (i, pid))
    return {"id": pid, "net": e.get("net"), "layer": e.get("layer"), "from_mil": float(src), "target_mil": float(dst),
            "edge_ids": list(e.get("edge_ids") or [])}


def precheck(snapshot, edits, options=None):
    """对给定 edits 做离线安全预检；返回结构化报告（不写文件、不接触 EDA）。"""
    options = options or {}
    edits_in = list(edits or [])
    pol = options.get("policy") or {}
    max_width = options.get("max_width_mil", pol.get("max_width_mil"))
    widths_allowed = options.get("widths_mil", pol.get("widths_mil"))
    copper_um = options.get("copper_thickness_um")
    reasons_global = []
    try:
        cons = extract_constraints(snapshot, options)
    except PrecheckError as exc:
        return {"schema": SCHEMA, "status": "BLOCKED", "all_accepted": False, "refused_count": len(edits_in),
                "accepted_count": 0, "edits": [], "constraints": None,
                "global_reasons": [{"code": "CONSTRAINTS_UNKNOWN", "detail": str(exc)}],
                "write_authorized": False, "note": "约束或快照不完整，按未知即拒绝；零写入"}
    try:
        clearance, rule_meta = _rule_table(snapshot.get("ruleConfig"), copper_um)
    except PrecheckError as exc:
        reasons_global.append({"code": "UNKNOWN_RULE", "detail": str(exc)})
        clearance, rule_meta = None, {"error": str(exc)}
    lines_by_id = {}
    duplicate_ids = set()
    for l in snapshot["lines"]:
        if l["id"] in lines_by_id:
            duplicate_ids.add(l["id"])
        lines_by_id[l["id"]] = l
    outlines = cons["board_outlines"]

    norm_edits = []
    for i, e in enumerate(edits_in):
        try:
            norm_edits.append(_norm_edit(e, i))
        except PrecheckError as exc:
            return {"schema": SCHEMA, "status": "BLOCKED", "all_accepted": False, "refused_count": len(edits_in),
                    "accepted_count": 0, "edits": [], "constraints": cons, "global_reasons": [{"code": "BAD_EDIT", "detail": str(exc)}],
                    "write_authorized": False, "note": "输入 edits 非结构化合法，拒绝；零写入"}

    # Check the final simultaneous widths. Never mutate the readback or
    # shrink an obstacle because another requested edit was invalid.
    widths = {item["id"]: item["target_mil"] for item in norm_edits}
    future = dict(snapshot, lines=[
        dict(t, width=max(float(t["width"]), widths[t["id"]]))
        if t["id"] in widths else t for t in snapshot["lines"]
    ])
    unsupported = [k for k in ("pours","poured","pourFills","fills","copper_pours","planes")
                   if snapshot.get(k)]
    if "pourData" in snapshot:
        pd = snapshot["pourData"]
        if not isinstance(pd, dict) or pd.get("complete") is not True or any(
                v for k,v in pd.items() if k != "complete"):
            unsupported.append("pourData")
    results = []
    seen = set()
    for e in norm_edits:
        pid = e["id"]
        rs = []
        detail = {"id": pid, "net": e["net"], "layer": e["layer"], "from_mil": e["from_mil"], "target_mil": e["target_mil"],
                  "edge_ids": list(e.get("edge_ids") or [])}
        l = lines_by_id.get(pid)
        if pid in duplicate_ids:
            rs.append({"code": "DUPLICATE_CANVAS_ID", "detail": "快照中图元 ID 不唯一：%s" % pid})
        if pid in seen:
            rs.append({"code": "DUPLICATE_EDIT", "detail": "同一图元在 edits 中重复出现：%s" % pid})
        seen.add(pid)
        if l is None:
            rs.append({"code": "NOT_FOUND", "detail": "快照中找不到图元 ID：%s" % pid})
            results.append({"edit": detail, "decision": "REJECT", "reasons": rs, "geometry": None})
            continue
        if l.get("locked") is True:
            rs.append({"code": "LOCKED", "detail": "图元 %s 处于锁定状态（locked=true），禁止改写" % pid})
        if pid in cons["protected_ids"]:
            rs.append({"code": "PROTECTED", "detail": "图元 %s 属于保护范围（锁定/禁改区/外部 protected_ids）" % pid})
        if e["net"] != l.get("net"):
            rs.append({"code": "NET_MISMATCH", "detail": "计划 net=%r 与快照 net=%r 不符" % (e["net"], l.get("net"))})
        if e["layer"] != l.get("layer"):
            rs.append({"code": "LAYER_MISMATCH", "detail": "计划 layer=%r 与快照 layer=%r 不符" % (e["layer"], l.get("layer"))})
        if not math.isclose(e["from_mil"], float(l.get("width")), abs_tol=1e-6):
            rs.append({"code": "WIDTH_MISMATCH", "detail": "计划原宽 %s 与快照当前宽 %s 不符" % (e["from_mil"], l.get("width"))})
        if e["target_mil"] <= float(l.get("width")) + 1e-9:
            rs.append({"code": "NOT_WIDENING", "detail": "目标宽 %s 不大于当前宽 %s（禁止缩窄/原地不动）" % (e["target_mil"], l.get("width"))})
        if _finite(max_width) and e["target_mil"] > float(max_width) + 1e-9:
            rs.append({"code": "OVER_MAX_WIDTH", "detail": "目标宽 %s 超过上限 %s" % (e["target_mil"], max_width)})
        if isinstance(widths_allowed, list) and widths_allowed and not any(abs(e["target_mil"] - float(w)) <= 1e-9 for w in widths_allowed):
            rs.append({"code": "WIDTH_NOT_ALLOWED", "detail": "目标宽 %s 不在候选宽度表 %s 内" % (e["target_mil"], widths_allowed)})
        for k in cons["keepout_regions"]:
            if k["layer"] in (None, l.get("layer")) and (
                    _line_rect_intersects(l, k["rect"]) or
                    seg_to_rect_dist((l["x1"], l["y1"]), (l["x2"], l["y2"]), k["rect"])
                    <= e["target_mil"] / 2.0 + EPS):
                rs.append({"code": "KEEPOUT", "detail": "图元 %s 与禁改区 %s（%s）相交" % (pid, k["name"], k["rect"])})
        if unsupported:
            rs.append({"code": "UNVERIFIED_POUR", "detail": "Unverified copper: " + ", ".join(unsupported)})
        if cons["copper_polylines"]:
            rs.append({"code": "UNSUPPORTED_COPPER_POLYLINE", "detail": "存在非板框铜多段线 %s，当前预检不判断间距" % cons["copper_polylines"]})
        geometry = None
        if clearance is None:
            rs.append({"code": "UNKNOWN_RULE", "detail": "间距规则不可用，无法核实可用空间"})
        elif l.get("layer") not in (1, 2):
            rs.append({"code": "UNSUPPORTED_LAYER", "detail": "目标图元层 %r 不是可核对的铜层 1/2" % l.get("layer")})
        else:
            geometry = _check_geometry(l, e, future, cons, outlines, clearance, rs)
        results.append({"edit": detail, "decision": "REJECT" if rs else "ACCEPT", "reasons": rs, "geometry": geometry})

    accepted = [r for r in results if r["decision"] == "ACCEPT"]
    refused = [r for r in results if r["decision"] == "REJECT"]
    all_ok = bool(results) and not refused and not reasons_global
    return {
        "schema": SCHEMA, "status": "PRECHECK_PASS" if all_ok else "PRECHECK_REJECT",
        "all_accepted": all_ok, "accepted_count": len(accepted), "refused_count": len(refused),
        "edits": results, "global_reasons": reasons_global,
        "constraints": cons,
        "rules": rule_meta,
        "rules_basis": {"copper_thickness_um": copper_um, "widths_mil": widths_allowed, "max_width_mil": max_width},
        "write_authorized": False,
        "note": "离线安全预检：只核对给定快照下的锁定/禁改区/板框/间距；通过不等于授权写入，实际写入仅由隔离副本上的显式 apply 执行。",
    }


def _check_geometry(l, e, snapshot, cons, outlines, clearance, rs):
    """核对目标线加宽后的铜（中心线 + 目标半宽）空间；返回几何摘要。"""
    a = (float(l["x1"]), float(l["y1"]))
    b = (float(l["x2"]), float(l["y2"]))
    r_new = e["target_mil"] / 2.0
    layer = l["layer"]
    net = l.get("net")
    geo = {"target_half_mil": r_new, "clearance_req_mil": dict(clearance), "checks": []}

    def check_item(kind, other_id, other_net, other_layer, need_mil, gap_mil, desc):
        ok = gap_mil >= need_mil - 1e-6
        rec = {"kind": kind, "other_id": other_id, "other_net": other_net, "other_layer": other_layer,
               "gap_mil": round(gap_mil, 4), "required_mil": round(need_mil, 6), "ok": ok, "note": desc}
        geo["checks"].append(rec)
        if not ok:
            rs.append({"code": "CLEARANCE_" + kind.upper(), "detail": "%s 间距 %s mil < 要求 %s mil" % (desc, rec["gap_mil"], rec["required_mil"])})

    # 板框：加宽后铜不得越界，且与板框间距 >= track_outline
    inside_all = False
    worst_outline = float("inf")
    nearest_outline = None
    for pl in outlines:
        poly = [tuple(v) for v in pl["vertices"]]
        # 铜胶囊整体在内：两端点在内 + 到每条边距离 >= r_new
        dmin = min(dist_seg_seg(a, b, poly[i], poly[(i + 1) % len(poly)]) for i in range(len(poly)))
        if point_in_poly(a[0], a[1], poly) and point_in_poly(b[0], b[1], poly) and dmin >= r_new - 1e-9:
            if dmin < worst_outline:
                worst_outline, nearest_outline = dmin, pl["id"]
            inside_all = True
        else:
            # 记录最接近(最大)的边距，供诊断
            if dmin > worst_outline or nearest_outline is None:
                pass
    if not inside_all:
        rs.append({"code": "BOARD_OUTSIDE", "detail": "加宽后铜（半宽 %s mil）越出板框或无法确认位于板框内" % r_new})
        geo["board"] = {"inside": False}
    else:
        gap = worst_outline - r_new
        need = clearance["track_outline"]
        rec = {"outline_id": nearest_outline, "edge_gap_mil": round(gap, 4), "required_mil": round(need, 6), "ok": gap >= need - 1e-6}
        geo["board"] = rec
        if not rec["ok"]:
            rs.append({"code": "CLEARANCE_BOARD_OUTLINE",
                       "detail": "加宽后铜到板框 %s 边间距 %s mil < 要求 %s mil" % (nearest_outline, round(gap, 4), round(need, 6))})

    # 异网同层走线（排除自身）
    for o in snapshot["lines"]:
        if o["id"] == e["id"] or o.get("layer") != layer:
            continue
        if (o.get("net") or "") == (net or ""):
            continue
        oa, ob = (float(o["x1"]), float(o["y1"])), (float(o["x2"]), float(o["y2"]))
        gap = dist_seg_seg(a, b, oa, ob) - r_new - float(o["width"]) / 2.0
        check_item("track", o["id"], o.get("net"), layer, clearance["track_track"], gap,
                   "与异网走线 %s(%s) 同层间距" % (o["id"], o.get("net")))

    # 焊盘（通孔焊盘层 12 对所有铜层生效；SMD 仅同层）与孔
    for p in snapshot["pads"]:
        player = p.get("layer")
        applies = player == 12 or player == layer
        if not applies:
            continue
        pnet = p.get("net") or ""
        if pnet == (net or "") and pnet != "":
            # 同网焊盘无需间距；仍核对连通焊盘不跨越异网孔(不可能同网)，跳过
            continue
        poly = pad_polygon(p)
        if poly is not None:
            gap = seg_to_polygon_dist(a, b, poly) - r_new
        else:
            cx, cy, rad = pad_circle(p)
            gap = dist_point_seg(cx, cy, a[0], a[1], b[0], b[1]) - rad - r_new
        check_item("pad", p.get("id"), p.get("net"), player, clearance["track_pad"], gap,
                   "与异网焊盘 %s(%s) 间距" % (p.get("id"), p.get("net")))
        h = p.get("hole")
        if isinstance(h, list) and len(h) >= 2 and _finite(h[1]) and h[1] > 0:
            hgap = dist_point_seg(float(p["x"]), float(p["y"]), a[0], a[1], b[0], b[1]) - float(h[1]) / 2.0 - r_new
            check_item("hole", p.get("id") + ":hole", p.get("net"), player, clearance["track_hole"], hgap,
                       "与孔 %s 间距" % p.get("id"))

    # 过孔（对所有铜层生效）
    for v in snapshot["vias"]:
        if (v.get("net") or "") == (net or "") and (v.get("net") or "") != "":
            continue
        dia = float(v.get("diameter") or 0.0)
        gap = dist_point_seg(float(v["x"]), float(v["y"]), a[0], a[1], b[0], b[1]) - dia / 2.0 - r_new
        check_item("via", v.get("id"), v.get("net"), v.get("layer", 12), clearance["track_via"], gap,
                   "与过孔 %s(%s) 间距" % (v.get("id"), v.get("net")))

    # 铜皮/填充：快照接口未提供；若有非板框多段线已在上游拒绝
    geo["copper_pours_checked"] = False
    geo["min_gap_mil"] = min((c["gap_mil"] for c in geo["checks"]), default=None)
    geo["nearest"] = sorted(geo["checks"], key=lambda c: c["gap_mil"])[:3] if geo["checks"] else []
    return geo


# ---------------------------------------------------------------------------
# CLI：离线预检 + policy 解析
# ---------------------------------------------------------------------------
def _load_json(p):
    with open(p, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def main(argv=None):
    ap = argparse.ArgumentParser(description="V0.8 局部加宽安全预检（离线只读）")
    ap.add_argument("--snapshot", required=True)
    ap.add_argument("--edits", default=None, help="edits JSON 文件（数组或 {edits:[...]}）")
    ap.add_argument("--from-rank", default=None, help="42A rank_width.py 输出 JSON：取 options[0].edits")
    ap.add_argument("--policy", default=None, help="42A policy.json（演示参数）")
    ap.add_argument("--constraints", default=None, help="外部约束 JSON：{protected_ids, keepout_regions}")
    ap.add_argument("--copper-um", type=float, default=35.0)
    ap.add_argument("--out", default=None, help="写出预检报告 JSON（默认仅 stdout）")
    args = ap.parse_args(argv)
    snap = _load_json(args.snapshot)
    policy = _load_json(args.policy) if args.policy else {}
    extra = _load_json(args.constraints) if args.constraints else {}
    if args.edits and args.from_rank:
        ap.error("--edits 与 --from-rank 只能二选一")
    if args.edits:
        raw = _load_json(args.edits)
        edits = raw["edits"] if isinstance(raw, dict) else raw
        out = None
    elif args.from_rank:
        rk = _load_json(args.from_rank)
        edits = None
        out = None
        if rk.get("status") != "PREVIEW_ONLY" or not rk.get("options"):
            out = {"schema": SCHEMA, "status": "BLOCKED", "all_accepted": False, "refused_count": 0, "accepted_count": 0,
                   "edits": [], "global_reasons": [{"code": "NO_RANK_CANDIDATE",
                                                    "detail": "42A 未给出可预检候选（status=%s）" % rk.get("status")}],
                   "write_authorized": False, "note": "无候选可预检；零写入"}
        else:
            edits = rk["options"][0]["edits"]
    else:
        ap.error("需要 --edits 或 --from-rank")
    if out is None:
        pol, _cons = derive_policy(snap, policy, extra)
        out = precheck(snap, edits, {"policy": pol, "copper_thickness_um": args.copper_um,
                                     "widths_mil": policy.get("widths_mil"), "max_width_mil": policy.get("max_width_mil"),
                                     "protected_ids": extra.get("protected_ids"), "keepout_regions": extra.get("keepout_regions")})
    text = json.dumps(out, ensure_ascii=False, indent=2, allow_nan=False)
    if args.out:
        parent = os.path.dirname(os.path.abspath(args.out))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(args.out, "w", encoding="utf-8", newline="\n") as f:
            f.write(text + "\n")
    sys.stdout.write(text + "\n")
    return 0 if out.get("all_accepted") else 3


if __name__ == "__main__":
    sys.exit(main())
