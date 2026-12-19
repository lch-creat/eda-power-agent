#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""VoltReach V0.5 双负载供电与回流树形网络分析器（纯离线、标准库）。

输入（只能来自指定工程快照 + 端点/工况配置，不读取任何布局计划、预先算好的对照表或固定坐标）：
  * snapshot : 嘉立创 EDA PCB 实际回读快照（结构同 V0.4 readback_pcb.js 输出）
  * config   : 源正负、负载 A/B 正负（位号.焊盘号）、反馈方式、工况电流、铜参数来源

模型边界：
  * 对源正→负载正、负载负→源负分别按网络建几何图（按同层实际铜接触、过孔与金属化通孔）；
  * 仅单源、恒流、导体图无环（树）且所有端子连通时定量；
  * 平面铜电阻 R = rho * L / (W * t)（内部 SI，输出 mΩ/mV/mW）；焊盘铜内扩散、过孔孔壁、
    连接器接触与导线电阻不算；过孔电阻未知会显式标为未核算；
  * 铺铜/多边形铜不建模（发现铜层折线即拒绝定量）；
  * 不按最短路、平均分流或理想地给出分流结果。
"""
from __future__ import annotations

import datetime
import hashlib
import json
import math

SCHEMA = "voltreach.v05.power_tree.v1"
MIL_TO_M = 25.4e-6
TOUCH = 0.05
EPS = 1e-6
COPPER_DEFAULT = {1, 2}
ALLOWED_FEEDBACK = ("none", "local_pad", "remote_sense")
STATUS_EXIT = {"ok": 0, "input_error": 2, "unsupported": 3, "open": 4, "partial": 5, "unknown": 6, "conflict": 7}
STATUS_RANK = {"ok": 0, "partial": 1, "unknown": 2, "unsupported": 3, "open": 4, "conflict": 5, "input_error": 6}


def _now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _finite(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    f = float(v)
    return f if math.isfinite(f) else None


def _r6(v):
    return round(float(v), 6)


def _pad_size(p):
    shape = p.get("pad") or ["RECT", 0, 0, 0]
    if isinstance(shape, (list, tuple)) and len(shape) >= 3:
        w, h = _finite(shape[1]), _finite(shape[2])
        if w is None or h is None:
            return None, None, None
        shp = str(shape[0])
    else:
        return None, None, None
    rot = _finite(p.get("rotation"))
    if rot is not None and int(round(rot)) % 180 == 90:
        w, h = h, w
    return shp, abs(w), abs(h)


def _pad_bbox(p):
    shp, w, h = _pad_size(p)
    if shp is None:
        return None
    x, y = _finite(p.get("x")), _finite(p.get("y"))
    if x is None or y is None:
        return None
    return x - w / 2.0, y - h / 2.0, x + w / 2.0, y + h / 2.0


def _pt_seg_dist(px, py, x1, y1, x2, y2):
    vx, vy = x2 - x1, y2 - y1
    l2 = vx * vx + vy * vy
    if l2 <= 1e-18:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * vx + (py - y1) * vy) / l2))
    return math.hypot(px - (x1 + t * vx), py - (y1 + t * vy))


def _closest_on_seg(px, py, x1, y1, x2, y2):
    vx, vy = x2 - x1, y2 - y1
    l2 = vx * vx + vy * vy
    if l2 <= 1e-18:
        return x1, y1
    t = max(0.0, min(1.0, ((px - x1) * vx + (py - y1) * vy) / l2))
    return x1 + t * vx, y1 + t * vy


def _seg_rect_dist(x1, y1, x2, y2, xmin, ymin, xmax, ymax):
    if xmin - EPS <= x1 <= xmax + EPS and ymin - EPS <= y1 <= ymax + EPS:
        return 0.0
    if xmin - EPS <= x2 <= xmax + EPS and ymin - EPS <= y2 <= ymax + EPS:
        return 0.0
    # 线段与矩形边相交
    edges = [((xmin, ymin), (xmax, ymin)), ((xmax, ymin), (xmax, ymax)),
             ((xmax, ymax), (xmin, ymax)), ((xmin, ymax), (xmin, ymin))]
    for (ax, ay), (bx, by) in edges:
        if _seg_seg_touch(x1, y1, x2, y2, ax, ay, bx, by):
            return 0.0
    return min(_pt_seg_dist(ax, ay, x1, y1, x2, y2) for (ax, ay) in
               [(xmin, ymin), (xmax, ymin), (xmax, ymax), (xmin, ymax)] +
               [((xmin + xmax) / 2, ymin), ((xmin + xmax) / 2, ymax), (xmin, (ymin + ymax) / 2), (xmax, (ymin + ymax) / 2)])


def _seg_seg_touch(ax, ay, bx, by, cx, cy, dx, dy):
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


def _seg_seg_dist(ax, ay, bx, by, cx, cy, dx, dy):
    if _seg_seg_touch(ax, ay, bx, by, cx, cy, dx, dy):
        return 0.0
    return min(_pt_seg_dist(ax, ay, cx, cy, dx, dy), _pt_seg_dist(bx, by, cx, cy, dx, dy),
               _pt_seg_dist(cx, cy, ax, ay, bx, by), _pt_seg_dist(dx, dy, ax, ay, bx, by))


def _point_on_seg(px, py, x1, y1, x2, y2, tol=0.01):
    return _pt_seg_dist(px, py, x1, y1, x2, y2) <= tol and \
        min(x1, x2) - tol <= px <= max(x1, x2) + tol and min(y1, y2) - tol <= py <= max(y1, y2) + tol


def _proper_intersection(a, b):
    """仅返回非平行线段的交点（含端点）；端点/共线由调用方的 on-seg 检查处理。"""
    x1, y1, x2, y2 = a
    x3, y3, x4, y4 = b
    den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(den) < 1e-12:
        return None
    t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / den
    u = ((x1 - x3) * (y1 - y2) - (y1 - y3) * (x1 - x2)) / den
    if -1e-9 <= t <= 1 + 1e-9 and -1e-9 <= u <= 1 + 1e-9:
        return (x1 + t * (x2 - x1), y1 + t * (y2 - y1))
    return None


def validate_snapshot(snap):
    errs = []
    if not isinstance(snap, dict):
        return ["快照不是 JSON 对象"], {}
    if snap.get("ok") is not True:
        errs.append("快照 ok 非布尔 true：%r" % (snap.get("ok"),))
    if "errors" not in snap or not isinstance(snap.get("errors"), list):
        errs.append("快照缺少 errors 数组字段")
    elif snap.get("errors"):
        errs.append("快照采集含错误：%s" % snap.get("errors"))
    if snap.get("docReady") is not True:
        errs.append("快照 docReady 非布尔 true：%r" % (snap.get("docReady"),))
    for k in ("components", "pads", "lines", "vias", "polylines"):
        if not isinstance(snap.get(k), list):
            errs.append("快照缺少列表字段：%s" % k)
    proj, pcb = snap.get("project") or {}, snap.get("pcb") or {}
    if not isinstance(proj, dict) or not proj.get("uuid"):
        errs.append("快照缺少工程 UUID")
    if not isinstance(pcb, dict) or not pcb.get("uuid"):
        errs.append("快照缺少 PCB UUID")
    pcbs = snap.get("pcbs")
    if isinstance(pcbs, list) and len(pcbs) == 1:
        if isinstance(pcb, dict) and pcbs[0].get("uuid") != pcb.get("uuid"):
            errs.append("当前 PCB 与工程 PCB 列表不一致")
    else:
        errs.append("快照缺少唯一的工程 PCB 列表")
    return errs, {"project": {"uuid": proj.get("uuid"), "friendlyName": proj.get("friendlyName"), "name": proj.get("name")},
                  "pcb": {"uuid": pcb.get("uuid"), "name": pcb.get("name")}}


def copper_layers(snap):
    stack = snap.get("stackup") or {}
    ids = set()
    for l in (stack.get("layers") or []):
        if isinstance(l, dict) and l.get("kind") == "copper":
            lid = _finite(l.get("layerId"))
            if lid is not None:
                ids.add(int(lid))
    return ids or set(COPPER_DEFAULT)


def build_pad_map(snap):
    comps = [c for c in (snap.get("components") or []) if isinstance(c, dict)]
    pads = [p for p in (snap.get("pads") or []) if isinstance(p, dict)]
    id_to_des = {}
    for c in comps:
        cid, des = c.get("id"), c.get("designator")
        if cid and des:
            id_to_des[str(cid)] = str(des)
    out, dup, unmapped, invalid = {}, [], [], []
    for p in pads:
        pid = str(p.get("id") or "")
        owner_id = None
        for cid in id_to_des:
            if pid.startswith(cid) and (owner_id is None or len(cid) > len(owner_id)):
                owner_id = cid
        if owner_id is None:
            unmapped.append(pid)
            continue
        key = "%s.%s" % (id_to_des[owner_id], p.get("padNumber"))
        x, y = _finite(p.get("x")), _finite(p.get("y"))
        if x is None or y is None:
            invalid.append(key)
            continue
        rec = {"ref": key, "designator": id_to_des[owner_id], "pin": str(p.get("padNumber")),
               "net": p.get("net") or "", "pad_id": pid, "layer": p.get("layer"),
               "x": x, "y": y, "rotation": p.get("rotation"), "pad": p.get("pad"), "hole": p.get("hole"),
               "metallization": p.get("metallization")}
        if key in out:
            dup.append(key)
        out[key] = rec
    return out, {"duplicates": dup, "unmapped_pads": unmapped, "invalid_coords": invalid}


def _is_th_pad(p):
    layer = p.get("layer")
    return layer not in (1, 2) and layer is not None or bool(p.get("hole")) and layer == 12


def _pad_supports_layer(p, layer):
    if _is_th_pad(p):
        return True
    return p.get("layer") == layer


def _resolve_endpoint(ref, pad_map, label, errors):
    if not isinstance(ref, str) or "." not in ref:
        errors.append("%s 端点格式无效（需要 位号.焊盘号）：%r" % (label, ref))
        return None
    if ref not in pad_map:
        errors.append("%s 端点 %s 在工程中不存在或位号/焊盘号有歧义，需人工确认" % (label, ref))
        return None
    p = pad_map[ref]
    if not p.get("net"):
        errors.append("%s 端点 %s 所在焊盘没有网络，无法判定归属，需人工确认" % (label, ref))
        return None
    return dict(p)


def normalize_config(cfg, pad_map):
    errors, unsupported = [], []
    out = {"feedback": None, "source": None, "loads": [], "conditions": [], "parameters": {}}
    if not isinstance(cfg, dict):
        return out, ["配置必须是 JSON 对象"], []
    # feedback
    fb = cfg.get("feedback")
    if not isinstance(fb, dict) or not fb.get("method"):
        errors.append("缺少反馈方式 feedback.method，需人工确认")
    elif str(fb.get("method")) not in ALLOWED_FEEDBACK:
        errors.append("未知反馈方式 feedback.method=%r（允许：%s）" % (fb.get("method"), list(ALLOWED_FEEDBACK)))
    else:
        out["feedback"] = {"method": str(fb.get("method")), "note": fb.get("note", "")}
    # sources
    raw_src = cfg.get("sources")
    if raw_src is None and isinstance(cfg.get("source"), dict):
        raw_src = [cfg.get("source")]
    if not isinstance(raw_src, list) or not raw_src:
        errors.append("缺少源配置 sources（单源，含 positive/negative 焊盘）")
        sources = []
    else:
        sources = raw_src
    if len(sources) > 1:
        unsupported.append({"code": "multi_source_unsupported",
                            "message": "配置了 %d 个源；本工具仅支持单源树形网络，拒绝按多源/并联分流计算" % len(sources)})
    elif len(sources) == 1:
        s = sources[0] if isinstance(sources[0], dict) else {}
        pos = _resolve_endpoint(s.get("positive"), pad_map, "源正极", errors)
        neg = _resolve_endpoint(s.get("negative"), pad_map, "源负极", errors)
        if pos and neg:
            out["source"] = {"positive": pos, "negative": neg}
    # loads
    raw_loads = cfg.get("loads")
    if not isinstance(raw_loads, list) or not raw_loads:
        errors.append("缺少负载配置 loads")
        raw_loads = []
    seen_ids = set()
    for ld in raw_loads:
        if not isinstance(ld, dict) or not ld.get("id"):
            errors.append("负载配置项缺少 id：%r" % (ld,))
            continue
        lid = str(ld.get("id"))
        if lid in seen_ids:
            errors.append("负载 id 重复：%s" % lid)
            continue
        seen_ids.add(lid)
        pos = _resolve_endpoint(ld.get("positive"), pad_map, "负载 %s 正端" % lid, errors)
        neg = _resolve_endpoint(ld.get("negative"), pad_map, "负载 %s 负端" % lid, errors)
        if pos and neg:
            out["loads"].append({"id": lid, "positive": pos, "negative": neg})
    # endpoint nets
    pos_refs = ([out["source"]["positive"]] if out.get("source") else []) + [l["positive"] for l in out["loads"]]
    neg_refs = ([out["source"]["negative"]] if out.get("source") else []) + [l["negative"] for l in out["loads"]]
    if pos_refs:
        pnets = {r["net"] for r in pos_refs}
        if len(pnets) != 1:
            errors.append("正端端点不在同一网络（疑似端点误配）：%s" % {r["ref"]: r["net"] for r in pos_refs})
        out["positive_net"] = next(iter(pnets)) if len(pnets) == 1 else None
    if neg_refs:
        nnets = {r["net"] for r in neg_refs}
        if len(nnets) != 1:
            errors.append("负端端点不在同一网络（疑似端点误配）：%s" % {r["ref"]: r["net"] for r in neg_refs})
        out["negative_net"] = next(iter(nnets)) if len(nnets) == 1 else None
    if out.get("positive_net") and out.get("negative_net") and out["positive_net"] == out["negative_net"]:
        errors.append("源正负/负载正负端点落在同一网络 %s（端点误配或短路）" % out["positive_net"])
    # conditions
    raw_conds = cfg.get("conditions")
    if not isinstance(raw_conds, list) or not raw_conds:
        errors.append("缺少工况配置 conditions")
        raw_conds = []
    cnames = set()
    for cd in raw_conds:
        if not isinstance(cd, dict) or not cd.get("name"):
            errors.append("工况配置项缺少 name：%r" % (cd,))
            continue
        nm = str(cd.get("name"))
        if nm in cnames:
            errors.append("工况名重复：%s" % nm)
            continue
        cnames.add(nm)
        cur = cd.get("currents_A")
        if not isinstance(cur, dict):
            errors.append("工况 %s 缺少 currents_A（负载 id → 电流 A）" % nm)
            continue
        vals, ok = {}, True
        for lid in [l["id"] for l in out["loads"]]:
            if lid not in cur:
                errors.append("工况 %s 未给出负载 %s 的电流" % (nm, lid)); ok = False; continue
            v = _finite(cur.get(lid))
            if v is None or v < 0:
                errors.append("工况 %s 负载 %s 电流无效（需有限非负数）：%r" % (nm, lid, cur.get(lid))); ok = False; continue
            vals[lid] = v
        extra = sorted(set(cur) - {l["id"] for l in out["loads"]})
        if extra:
            errors.append("工况 %s 含未知负载 id：%s" % (nm, extra)); ok = False
        if ok:
            out["conditions"].append({"name": nm, "currents_A": vals})
    # parameters
    prm = cfg.get("parameters")
    if prm is not None and not isinstance(prm, dict):
        errors.append("parameters 必须是对象")
        prm = {}
    prm = prm or {}
    norm_prm = {"source": prm.get("source", ""), "temperature_C": prm.get("temperature_C"),
                "copper_thickness_um": prm.get("copper_thickness_um"),
                "resistivity_ohm_m": prm.get("resistivity_ohm_m"),
                "sheet_resistance_mOhm_per_sq": prm.get("sheet_resistance_mOhm_per_sq")}
    out["parameters"] = norm_prm
    return out, errors, unsupported


def resolve_parameters(prm):
    issues, missing = [], []
    t_um = _finite(prm.get("copper_thickness_um"))
    rho = _finite(prm.get("resistivity_ohm_m"))
    sheet_given = _finite(prm.get("sheet_resistance_mOhm_per_sq"))
    temp = _finite(prm.get("temperature_C"))
    if not prm.get("source"):
        issues.append("缺少参数来源说明 parameters.source")
    if prm.get("copper_thickness_um") is None:
        missing.append("copper_thickness_um")
        issues.append("缺少铜厚 copper_thickness_um，无法计算平面铜电阻")
    elif t_um is None or t_um <= 0:
        missing.append("copper_thickness_um")
        issues.append("铜厚 copper_thickness_um 无效（需有限正数）：%r" % (prm.get("copper_thickness_um"),))
    if prm.get("resistivity_ohm_m") is None:
        missing.append("resistivity_ohm_m")
        issues.append("缺少电阻率 resistivity_ohm_m，无法计算平面铜电阻")
    elif rho is None or rho <= 0:
        missing.append("resistivity_ohm_m")
        issues.append("电阻率 resistivity_ohm_m 无效（需有限正数）：%r" % (prm.get("resistivity_ohm_m"),))
    sheet = None
    if t_um is not None and t_um > 0 and rho is not None and rho > 0:
        sheet = rho / (t_um * 1e-6) * 1000.0  # Ω/sq -> mΩ/sq
        if sheet_given is not None and sheet_given > 0 and abs(sheet - sheet_given) > max(1e-9, 1e-3 * max(sheet, sheet_given)):
            issues.append("sheet_resistance_mOhm_per_sq=%.6g 与 rho/t 计算值 %.6g 不一致，以 rho/t 为准" % (sheet_given, sheet))
    elif sheet_given is not None and sheet_given > 0:
        sheet = sheet_given
        issues.append("由显式 sheet_resistance_mOhm_per_sq 计算（未同时给出有效厚度/电阻率）")
    return {"temperature_C": temp, "copper_thickness_um": t_um, "resistivity_ohm_m": rho,
            "sheet_resistance_mOhm_per_sq": sheet, "source": prm.get("source", ""),
            "formula": "R = rho * L / (W * t) = sheet_mOhm_per_sq * (length_mil / width_mil)",
            "missing": missing, "issues": issues,
            "scope": "planar_copper_only: 排除焊盘内扩散/过孔孔壁/连接器接触/导线"}


# ---------------------------------------------------------------------------
# 单侧树形铜图
# ---------------------------------------------------------------------------
def _line_records(snap, net, cl, issues):
    out, invalid = [], []
    for l in (snap.get("lines") or []):
        if not isinstance(l, dict):
            invalid.append({"id": None, "why": "记录非对象"}); continue
        if (l.get("net") or "") != net:
            continue
        lid = l.get("id")
        vals = {k: _finite(l.get(k)) for k in ("x1", "y1", "x2", "y2", "width", "layer")}
        if any(v is None for v in vals.values()):
            invalid.append({"id": lid, "why": "坐标/线宽/层含非有限值"}); continue
        if vals["width"] <= 0:
            invalid.append({"id": lid, "why": "线宽非正"}); continue
        layer = int(vals["layer"])
        if vals["layer"] != layer or layer not in cl:
            invalid.append({"id": lid, "why": "层 %r 不是铜层" % l.get("layer")}); continue
        length = math.hypot(vals["x2"] - vals["x1"], vals["y2"] - vals["y1"])
        if length <= 0:
            invalid.append({"id": lid, "why": "零长度线段"}); continue
        out.append({"idx": len(out), "id": str(lid), "net": net, "layer": layer, "width": vals["width"],
                    "x1": vals["x1"], "y1": vals["y1"], "x2": vals["x2"], "y2": vals["y2"],
                    "length": length})
    for it in invalid:
        issues.append({"code": "invalid_line", "detail": it, "message": "铜线段几何无效，未参与建图"})
    return out, invalid


def _via_records(snap, net, issues):
    out = []
    for v in (snap.get("vias") or []):
        if not isinstance(v, dict):
            continue
        if (v.get("net") or "") != net:
            continue
        vid = str(v.get("id"))
        x, y = _finite(v.get("x")), _finite(v.get("y"))
        hole, dia = _finite(v.get("hole")), _finite(v.get("diameter"))
        rec = {"id": vid, "net": net, "x": x, "y": y, "hole": hole, "diameter": dia, "viaType": v.get("viaType")}
        if v.get("viaType") not in (0, None):
            issues.append({"code": "non_through_via_unsupported", "id": vid,
                           "message": "过孔 viaType=%r 非通孔，未建模" % (v.get("viaType"),)})
            rec["unsupported"] = True
        if x is None or y is None:
            issues.append({"code": "via_center_missing", "id": vid, "message": "过孔缺少中心坐标，无法连接层"})
            continue
        if hole is None or dia is None or hole <= 0 or dia <= 0 or hole >= dia:
            issues.append({"code": "via_hole_diameter_missing_or_invalid", "id": vid,
                           "message": "过孔孔壁/外径数据缺失或无效（hole=%r diameter=%r），无法核对孔壁与环宽" % (v.get("hole"), v.get("diameter"))})
            rec["geometry_incomplete"] = True
        out.append(rec)
    return out


def _detect_conflicts(snap, pad_map, lines_all, vias_all, cl):
    """异网铜接触/短路检查（线-线、线-焊盘、线-过孔、过孔-焊盘、过孔-过孔、焊盘-焊盘）。"""
    conflicts = []
    # index by layer; line object has layer
    pads = [p for p in pad_map.values() if p.get("net")]
    vias = [v for v in vias_all if isinstance(v, dict) and v.get("net") and _finite(v.get("x")) is not None and _finite(v.get("y")) is not None
            and _finite(v.get("diameter")) is not None and _finite(v.get("diameter")) > 0]
    valid_lines = []
    for l in lines_all:
        if not isinstance(l, dict) or not l.get("net"):
            continue
        vals = {k: _finite(l.get(k)) for k in ("x1", "y1", "x2", "y2", "width", "layer")}
        if any(v is None for v in vals.values()) or vals["width"] <= 0:
            continue
        valid_lines.append((str(l.get("id")), l.get("net"), int(vals["layer"]), vals["x1"], vals["y1"], vals["x2"], vals["y2"], vals["width"]))
    for i, a in enumerate(valid_lines):
        aid, an, al, ax1, ay1, ax2, ay2, aw = a
        for b in valid_lines[i + 1:]:
            bid, bn, bl, bx1, by1, bx2, by2, bw = b
            if an == bn or al != bl:
                continue
            d = _seg_seg_dist(ax1, ay1, ax2, ay2, bx1, by1, bx2, by2)
            if d <= (aw + bw) / 2.0 - TOUCH:
                conflicts.append({"type": "track-track", "a": aid, "b": bid, "nets": [an, bn], "layer": al, "distance_mil": round(d, 4)})
        for p in pads:
            if p["net"] == an:
                continue
            if not _pad_supports_layer(p, al):
                continue
            bb = _pad_bbox(p)
            if not bb:
                continue
            d = _seg_rect_dist(ax1, ay1, ax2, ay2, *bb)
            if d <= aw / 2.0 - TOUCH:
                conflicts.append({"type": "track-pad", "line": aid, "pad": p["ref"], "nets": [an, p["net"]], "layer": al, "distance_mil": round(d, 4)})
        for v in vias:
            if v.get("net") == an:
                continue
            d = _pt_seg_dist(v["x"], v["y"], ax1, ay1, ax2, ay2)
            if d <= (aw + v["diameter"]) / 2.0 - TOUCH:
                conflicts.append({"type": "track-via", "line": aid, "via": str(v.get("id")), "nets": [an, v.get("net")], "layer": al, "distance_mil": round(d, 4)})
    for i, v in enumerate(vias):
        vx, vy, vd, vn = v["x"], v["y"], v["diameter"], v.get("net")
        for p in pads:
            if p["net"] == vn:
                continue
            if not _pad_supports_layer(p, 1) and not _pad_supports_layer(p, 2):
                continue
            bb = _pad_bbox(p)
            if not bb:
                continue
            dx = max(bb[0] - vx, 0.0, vx - bb[2]); dy = max(bb[1] - vy, 0.0, vy - bb[3])
            if math.hypot(dx, dy) <= vd / 2.0 - TOUCH:
                conflicts.append({"type": "via-pad", "via": str(v.get("id")), "pad": p["ref"], "nets": [vn, p["net"]], "distance_mil": round(math.hypot(dx, dy), 4)})
        for w in vias[i + 1:]:
            if w.get("net") == vn:
                continue
            d = math.hypot(vx - w["x"], vy - w["y"])
            if d <= (vd + w["diameter"]) / 2.0 - TOUCH:
                conflicts.append({"type": "via-via", "a": str(v.get("id")), "b": str(w.get("id")), "nets": [vn, w.get("net")], "distance_mil": round(d, 4)})
    # pad-pad 异网铜重叠（椭圆/矩形都按外接矩形近似）
    for i, p in enumerate(pads):
        bb = _pad_bbox(p)
        if not bb:
            continue
        for q in pads[i + 1:]:
            if q["net"] == p["net"]:
                continue
            if not ((_pad_supports_layer(p, 1) or _pad_supports_layer(p, 2)) and (_pad_supports_layer(q, 1) or _pad_supports_layer(q, 2))):
                continue
            qb = _pad_bbox(q)
            if not qb:
                continue
            ox = min(bb[2], qb[2]) - max(bb[0], qb[0]); oy = min(bb[3], qb[3]) - max(bb[1], qb[1])
            if ox > TOUCH and oy > TOUCH:
                conflicts.append({"type": "pad-pad", "a": p["ref"], "b": q["ref"], "nets": [p["net"], q["net"]],
                                  "overlap_mil": [round(ox, 4), round(oy, 4)]})
    return conflicts


def build_side(snap, side, net, pad_map, cfg, params, sheet):
    """构建一侧铜图（树）。焊盘/过孔金属化区按零阻节点合并接触点，仅走线铜与过孔孔壁留作边。

    返回 tree dict（含 edges/branches/branch_rows/conditions）。
    """
    prefix = "P" if side == "positive" else "N"
    issues, warnings = [], []
    cl = copper_layers(snap)
    lines, _invalid_lines = _line_records(snap, net, cl, issues)
    vias = _via_records(snap, net, issues)
    pads_net = [p for p in pad_map.values() if p.get("net") == net]

    # ---- 切分点 + 零阻节点并查集（焊盘、过孔金属化区） ----
    splits = [[0.0, 1.0] for _ in lines]
    parent = {}

    def find(x):
        parent.setdefault(x, x)
        root = x
        while parent[root] != root:
            root = parent[root]
        while parent[x] != root:
            parent[x], x = root, parent[x]
        return root

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra == rb:
            return ra
        # 稳定且可读：字典序较小者作根（("pad", ref) 恒排在 ("pt", ...) 之前）
        if rb < ra:
            ra, rb = rb, ra
        parent[rb] = ra
        return ra

    def seg_t(li, x, y):
        l = lines[li]
        vx, vy = l["x2"] - l["x1"], l["y2"] - l["y1"]
        l2 = vx * vx + vy * vy
        if l2 <= 1e-18:
            return 0.0
        return max(0.0, min(1.0, ((x - l["x1"]) * vx + (y - l["y1"]) * vy) / l2))

    def add_split(li, x, y):
        t = round(seg_t(li, x, y), 9)
        splits[li].append(t)
        return t

    def pt_key(layer, li, t):
        l = lines[li]
        return ("pt", int(layer), _r6(l["x1"] + t * (l["x2"] - l["x1"])), _r6(l["y1"] + t * (l["y2"] - l["y1"])))

    # 1) 同网同层线段端点落在对方上 / 正规相交 → 切分
    for i in range(len(lines)):
        a = lines[i]
        for j in range(i + 1, len(lines)):
            b = lines[j]
            if a["layer"] != b["layer"]:
                continue
            a_seg = (a["x1"], a["y1"], a["x2"], a["y2"])
            b_seg = (b["x1"], b["y1"], b["x2"], b["y2"])
            for (px, py) in ((a["x1"], a["y1"]), (a["x2"], a["y2"])):
                if _point_on_seg(px, py, *b_seg, tol=0.01):
                    add_split(i, px, py); add_split(j, px, py)
            for (px, py) in ((b["x1"], b["y1"]), (b["x2"], b["y2"])):
                if _point_on_seg(px, py, *a_seg, tol=0.01):
                    add_split(i, px, py); add_split(j, px, py)
            ip = _proper_intersection(a_seg, b_seg)
            if ip is not None:
                add_split(i, ip[0], ip[1]); add_split(j, ip[0], ip[1])

    # 2) 焊盘：同网焊盘（支持该层的焊盘；金属化通孔支持任一层）与走线铜接触 →
    #    切分走线，并把接触点并入焊盘节点（焊盘铜区为零阻节点，不另造零长接触边）
    for p in pads_net:
        pad_node = ("pad", p["ref"])
        bb = _pad_bbox(p)
        if not bb:
            issues.append({"code": "invalid_pad_geometry", "ref": p["ref"], "message": "焊盘几何无效，未参与建图"})
            continue
        find(pad_node)
        for li, l in enumerate(lines):
            if not _pad_supports_layer(p, l["layer"]):
                continue
            # 焊盘铜区接触（合并 33B 补丁）：不得用容差把物理间隙当成铜。
            # 圆焊盘（ELLIPSE/OVAL/ROUND 且 w==h）按真实半径；轴向 RECT 用精确外接矩形；
            # 其余形状/非 90° 倍旋转未精确建模，退化为外接矩形近似并记未定（partial）。
            shape, pw, ph = _pad_size(p)
            rot = _finite(p.get("rotation")) or 0.0
            rot_exact = abs(rot - 90.0 * round(rot / 90.0)) <= 1e-6
            if shape in ("ELLIPSE", "OVAL", "ROUND") and pw is not None and abs(pw - ph) <= EPS:
                d = max(0.0, _pt_seg_dist(p["x"], p["y"], l["x1"], l["y1"], l["x2"], l["y2"]) - pw / 2.0)
            elif shape == "RECT" and rot_exact:
                d = _seg_rect_dist(l["x1"], l["y1"], l["x2"], l["y2"], *bb)
            else:
                d = _seg_rect_dist(l["x1"], l["y1"], l["x2"], l["y2"], *bb)
                if not any(i.get("code") == "pad_shape_contact_unverified" and i.get("ref") == p["ref"] for i in issues):
                    issues.append({"code": "pad_shape_contact_unverified", "ref": p["ref"],
                                   "message": "焊盘 %s 形状=%s 旋转=%r° 未精确建模接触距离，按外接矩形近似，接触结论未定" % (
                                       p["ref"], shape, rot)})
            if d <= l["width"] / 2.0:
                px, py = _closest_on_seg(p["x"], p["y"], l["x1"], l["y1"], l["x2"], l["y2"])
                t = add_split(li, px, py)
                union(pad_node, pt_key(l["layer"], li, t))

    # 3) 过孔：同网通孔，金属化孔盘（按 diameter 半径；几何不完整时仅认中心点）与同层走线接触 →
    #    切分走线并并入该层过孔中心节点；孔壁（层 1↔2）作为独立未知电阻边保留
    for v in vias:
        if v.get("unsupported"):
            continue
        r = (v.get("diameter") or 0) / 2.0
        if v.get("geometry_incomplete") or r <= 0:
            r = 0.0  # 几何不完整时不做铜盘半径扩展，仅允许走线经过过孔中心
        vx, vy = _r6(v["x"]), _r6(v["y"])
        find(("pt", 1, vx, vy)); find(("pt", 2, vx, vy))
        for li, l in enumerate(lines):
            layer = int(l["layer"])
            if layer not in (1, 2):
                continue  # 仅对两层铜模型的过孔跨层建模
            d = _pt_seg_dist(v["x"], v["y"], l["x1"], l["y1"], l["x2"], l["y2"])
            # 合并 33B 补丁：过孔金属化盘按真实半径接触，不用容差扩展；几何缺失(r=0)只认中心点
            reach = (r + l["width"] / 2.0) if r > 0 else 0.0
            if d <= reach:
                px, py = _closest_on_seg(v["x"], v["y"], l["x1"], l["y1"], l["x2"], l["y2"])
                t = add_split(li, px, py)
                union(("pt", layer, vx, vy), pt_key(layer, li, t))

    # 4) 生成走线子边（同一节点内部的自环子段不计支路）
    edges = []

    def add_edge(kind, na, nb, **kw):
        eid = "%sE%04d" % (prefix, len(edges) + 1)
        rec = {"id": eid, "side": side, "net": net, "kind": kind, "node_a": na, "node_b": nb}
        rec.update(kw)
        edges.append(rec)
        return rec

    for li, l in enumerate(lines):
        layer = int(l["layer"])
        ts = sorted(set(round(t, 9) for t in splits[li]))
        pts = []
        for t in ts:
            x = _r6(l["x1"] + t * (l["x2"] - l["x1"]))
            y = _r6(l["y1"] + t * (l["y2"] - l["y1"]))
            if not pts or abs(pts[-1][0] - x) > 1e-9 or abs(pts[-1][1] - y) > 1e-9:
                pts.append((x, y))
        for k in range(len(pts) - 1):
            (x1, y1), (x2, y2) = pts[k], pts[k + 1]
            if abs(x1 - x2) < 1e-9 and abs(y1 - y2) < 1e-9:
                continue
            na = find(("pt", layer, x1, y1))
            nb = find(("pt", layer, x2, y2))
            if na == nb:
                continue  # 两端同属同一零阻节点（如走线段完全落在焊盘铜区内）
            length = math.hypot(x2 - x1, y2 - y1)
            r_val = (sheet * length / l["width"]) if sheet is not None else None
            add_edge("line", na, nb, primitive_id=l["id"], layer=layer, layers=[layer],
                     width_mil=l["width"], length_mil=length, x1=x1, y1=y1, x2=x2, y2=y2,
                     na_xy=(x1, y1, layer), nb_xy=(x2, y2, layer),
                     resistance_mOhm=r_val,
                     resistance_basis=("planar_copper" if r_val is not None else "missing_parameters"),
                     physical_segment=True, line_index=li)

    # 5) 过孔孔壁跨层边（电阻未知，不猜作零）
    via_edges = []
    for v in vias:
        if v.get("unsupported"):
            continue
        vx, vy = _r6(v["x"]), _r6(v["y"])
        n1 = find(("pt", 1, vx, vy)); n2 = find(("pt", 2, vx, vy))
        if n1 == n2:
            continue  # 过孔与金属化通孔/已合并零阻节点同位，不产生独立孔壁支路
        via_edges.append(add_edge("via", n1, n2, primitive_id=v["id"], layer=1, layers=[1, 2],
                                  width_mil=None, length_mil=0.0, x1=v["x"], y1=v["y"], x2=v["x"], y2=v["y"],
                                  na_xy=(v["x"], v["y"], 1), nb_xy=(v["x"], v["y"], 2),
                                  resistance_mOhm=None,
                                  resistance_basis=("via_geometry_incomplete" if v.get("geometry_incomplete")
                                                    else "via_barrel_resistance_unknown"),
                                  physical_segment=True, via_hole_mil=v.get("hole"),
                                  via_diameter_mil=v.get("diameter")))

    # 6) 源/负载终端节点（焊盘零阻节点为根）
    def terminal_node(p):
        return find(("pad", p["ref"]))

    src_pad = cfg["source"]["positive" if side == "positive" else "negative"]
    root = terminal_node(src_pad)
    terminals = []
    for ld in cfg["loads"]:
        p = ld["positive" if side == "positive" else "negative"]
        terminals.append({"load": ld["id"], "ref": p["ref"], "node": terminal_node(p), "net": p["net"],
                          "pad_id": p["pad_id"], "layer": p["layer"], "x": p["x"], "y": p["y"]})
    vertices = {root} | {t["node"] for t in terminals}
    for e in edges:
        vertices.add(e["node_a"]); vertices.add(e["node_b"])
    tree = {"side": side, "net": net, "source": {"ref": src_pad["ref"], "node": str(root), "pad_id": src_pad["pad_id"],
                                                 "layer": src_pad["layer"], "x": src_pad["x"], "y": src_pad["y"],
                                                 "net": src_pad["net"]},
            "terminals": [{**{k: t[k] for k in ("load", "ref", "net", "pad_id", "layer", "x", "y")},
                           "node": str(t["node"])} for t in terminals],
            "copper_layers": sorted(cl), "source_ref": src_pad["ref"], "load_refs": {t["load"]: t["ref"] for t in terminals},
            "objects": {"lines": [l["id"] for l in lines], "vias": [v["id"] for v in vias],
                        "pads_on_net": sorted(p["ref"] for p in pads_net)},
            "issues": issues, "warnings": warnings}

    # ---- 从源 BFS ----
    adj = {}
    for e in edges:
        adj.setdefault(e["node_a"], []).append((e["node_b"], e["id"]))
        adj.setdefault(e["node_b"], []).append((e["node_a"], e["id"]))
    from collections import deque
    parent_bfs = {root: (None, None)}
    q = deque([root]); reachable = {root}; order = [root]
    while q:
        u = q.popleft()
        for v, eid in adj.get(u, []):
            if v not in parent_bfs:
                parent_bfs[v] = (u, eid); reachable.add(v); order.append(v); q.append(v)
    unreachable = [t for t in terminals if t["node"] not in reachable]
    tree["graph"] = {"vertices_total": len(vertices), "edges_total": len(edges), "vertices_reachable": len(reachable),
                     "edges_reachable": 0, "tree": False, "cycle_edges": []}
    if unreachable:
        tree["graph"]["edges_reachable"] = sum(1 for e in edges if e["node_a"] in reachable and e["node_b"] in reachable)
        tree["status"] = "open"
        tree["unreachable"] = [{"load": t["load"], "ref": t["ref"], "net": t["net"], "x": t["x"], "y": t["y"]} for t in unreachable]
        tree["issues"] = issues + [{"code": "open_circuit", "message": "端子 %s 与源 %s 未通过同层铜/过孔/金属化通孔连通（断路）" % (
            [u["ref"] for u in unreachable], src_pad["ref"])}]
        tree["edges"] = []
        tree["branches"] = []
        tree["branch_rows"] = []
        return tree

    # 连通分量内边 + DSU 检测环/并联
    reach_edges = [e for e in edges if e["node_a"] in reachable and e["node_b"] in reachable]
    tree["graph"]["edges_reachable"] = len(reach_edges)
    par = {v: v for v in reachable}

    def dfind(x):
        while par[x] != x:
            par[x] = par[par[x]]; x = par[x]
        return x

    cycle_edges = []
    for e in reach_edges:
        a, b = dfind(e["node_a"]), dfind(e["node_b"])
        if a == b:
            cycle_edges.append(e["id"])
        else:
            par[a] = b
    tree["graph"]["cycle_edges"] = cycle_edges
    tree["graph"]["tree"] = (len(cycle_edges) == 0 and len(reach_edges) == len(reachable) - 1)
    if not tree["graph"]["tree"]:
        tree["status"] = "unsupported"
        tree["issues"] = issues + [{"code": "loop_or_parallel", "message": "网络存在环路/并联路径（%d 条非树边：%s）；不按最短路或平均分流计算" % (
            len(cycle_edges), cycle_edges[:10])}]
        tree["edges"] = []
        tree["branches"] = []
        tree["branch_rows"] = []
        return tree

    # 孤立铜告警（非源连通分量上的边/焊盘）
    reach_ids = {x["id"] for x in reach_edges}
    iso_edges = [e["id"] for e in edges if e["id"] not in reach_ids]
    iso_pads = sorted(p["ref"] for p in pads_net if terminal_node(p) not in reachable and p["ref"] != src_pad["ref"])
    if iso_edges or iso_pads:
        tree["warnings"].append("存在未连接到源/负载主树的孤立铜对象/焊盘：edges=%d pads=%s" % (len(iso_edges), iso_pads[:10]))
        tree["graph"]["isolated_edges"] = iso_edges
        tree["graph"]["isolated_pads"] = iso_pads

    # 树父子关系
    node_parent_edge = {}
    for v in order:
        if v == root:
            continue
        p, eid = parent_bfs[v]
        node_parent_edge[v] = (p, eid)
    edge_by_id = {e["id"]: e for e in edges}
    edge_child = {eid: v for v, (p, eid) in node_parent_edge.items()}
    load_ids = [t["load"] for t in terminals]
    path_edges = {}
    for t in terminals:
        cur = t["node"]; pe = []
        while cur != root:
            p, eid = node_parent_edge[cur]
            pe.append(eid); cur = p
        path_edges[t["load"]] = pe
    served = {e["id"]: set() for e in reach_edges}
    for ld, pe in path_edges.items():
        for eid in pe:
            served[eid].add(ld)
    # 每条边报告
    edge_reports = []
    for e in reach_edges:
        child = edge_child.get(e["id"])
        par_node = e["node_b"] if child == e["node_a"] else e["node_a"]
        if side == "positive":
            from_node, to_node = par_node, child
        else:
            from_node, to_node = child, par_node
        if from_node == e["node_a"]:
            fx, fy, fl = e["na_xy"]; tx, ty, tl = e["nb_xy"]
        else:
            fx, fy, fl = e["nb_xy"]; tx, ty, tl = e["na_xy"]
        sset = sorted(served[e["id"]], key=lambda x: load_ids.index(x))
        if len(sset) == 0:
            cls = "stub"
        elif len(sset) == len(load_ids):
            cls = "common"
        elif len(sset) == 1:
            cls = "branch:" + sset[0]
        else:
            cls = "shared:" + "+".join(sset)
        per_cond = {}
        for cd in cfg["conditions"]:
            i = sum(cd["currents_A"][ld] for ld in sset)
            r = e.get("resistance_mOhm")
            per_cond[cd["name"]] = {
                "current_A": i,
                "drop_mV": (i * r) if (r is not None and sset) else (0.0 if r is not None else None),
                "loss_mW": (i * i * r) if (r is not None) else None,
                "not_computed_reason": None if r is not None else e.get("resistance_basis"),
            }
        # 无下游负载的孤立支路（stub）电流为 0
        if not sset:
            for cd in cfg["conditions"]:
                pc = per_cond[cd["name"]]
                if e.get("resistance_mOhm") is not None:
                    pc["drop_mV"] = 0.0; pc["loss_mW"] = 0.0
        rep = {"id": e["id"], "side": side, "kind": e["kind"], "net": net, "layer": e.get("layer"),
               "layers": e.get("layers"), "primitive_id": e.get("primitive_id"),
               "width_mil": e.get("width_mil"), "length_mil": e.get("length_mil"),
               "x1": fx, "y1": fy, "x2": tx, "y2": ty,
               "from": {"x": fx, "y": fy, "layer": fl, "node": str(from_node)},
               "to": {"x": tx, "y": ty, "layer": tl, "node": str(to_node)},
               "physical_segment": bool(e.get("physical_segment")),
               "resistance_mOhm": e.get("resistance_mOhm"), "resistance_basis": e.get("resistance_basis"),
               "resistance_complete": e.get("resistance_mOhm") is not None,
               "served_loads": sset, "shared": len(sset) > 1, "class": cls,
               "current_direction": "source_to_load" if side == "positive" else "load_to_source",
               "per_condition": per_cond}
        if e["kind"] == "via":
            rep["via"] = {"id": e.get("primitive_id"), "hole_mil": e.get("via_hole_mil"),
                          "diameter_mil": e.get("via_diameter_mil")}
        edge_reports.append(rep)

    # 分支聚合（同一 class 的连续物理段合计；stub 不列入 branch_rows）
    groups = {}

    def add_group(cls, rep):
        g = groups.setdefault(cls, {"class": cls, "served_loads": [], "edge_ids": [], "line_edge_ids": [], "via_edge_ids": [],
                                    "length_mil": 0.0, "widths_mil": set(), "copper_resistance_mOhm": 0.0,
                                    "copper_r_complete": True, "via_count": 0, "other_unknown": 0})
        g["edge_ids"].append(rep["id"])
        for ld in rep["served_loads"]:
            if ld not in g["served_loads"]:
                g["served_loads"].append(ld)
        if rep["kind"] == "line":
            g["line_edge_ids"].append(rep["id"]); g["length_mil"] += rep["length_mil"] or 0.0
            g["widths_mil"].add(rep["width_mil"])
            if rep["resistance_mOhm"] is None:
                g["copper_r_complete"] = False
            else:
                g["copper_resistance_mOhm"] += rep["resistance_mOhm"]
        elif rep["kind"] == "via":
            g["via_count"] += 1; g["via_edge_ids"].append(rep["id"])
        elif rep["physical_segment"]:
            if rep["resistance_mOhm"] is None:
                g["other_unknown"] += 1
        return g

    for rep in edge_reports:
        add_group(rep["class"], rep)
    branches, branch_rows = [], []
    order_cls = sorted(groups.keys(), key=lambda c: (0 if c == "common" else (1 if c.startswith("branch:") else (2 if c.startswith("shared:") else 3)), c))
    for cls in order_cls:
        g = groups[cls]
        widths = sorted(g["widths_mil"])
        copper_complete = g["copper_r_complete"] and bool(g["line_edge_ids"])
        complete = copper_complete and g["via_count"] == 0 and g["other_unknown"] == 0
        copper_r = g["copper_resistance_mOhm"] if g["copper_r_complete"] else None
        total_r = copper_r if complete else None
        per_cond = {}
        for cd in cfg["conditions"]:
            i = sum(cd["currents_A"][ld] for ld in g["served_loads"])
            per_cond[cd["name"]] = {
                "current_A": i,
                "copper_drop_mV": (i * copper_r) if copper_r is not None else None,
                "copper_loss_mW": (i * i * copper_r) if copper_r is not None else None,
                "drop_mV": (i * total_r) if total_r is not None else None,
                "loss_mW": (i * i * total_r) if total_r is not None else None,
                "resistance_complete": complete,
            }
        b = {"class": cls, "served_loads": sorted(g["served_loads"], key=lambda x: load_ids.index(x)),
             "edge_ids": g["edge_ids"], "line_edge_ids": g["line_edge_ids"], "via_edge_ids": g["via_edge_ids"],
             "length_mil": g["length_mil"], "width_mil": (widths[0] if len(widths) == 1 else None), "widths_mil": widths,
             "copper_resistance_mOhm": copper_r, "resistance_mOhm": total_r, "resistance_complete": complete,
             "via_count": g["via_count"], "via_resistance_unknown": g["via_count"] > 0,
             "other_unknown_count": g["other_unknown"], "per_condition": per_cond}
        if g["via_count"] > 0:
            b["unresolved"] = "via_barrel_resistance_unknown"
        elif not copper_complete:
            b["unresolved"] = "copper_resistance_parameters_missing"
        elif g["other_unknown"]:
            b["unresolved"] = "other_unknown_resistance"
        branches.append(b)
        if cls != "stub":
            branch_rows.append({"side": side, "class": cls, "served_loads": b["served_loads"],
                                "length_mil": g["length_mil"], "width_mil": b["width_mil"], "widths_mil": b["widths_mil"],
                                "resistance_mOhm": total_r, "copper_resistance_mOhm": copper_r,
                                "resistance_complete": complete, "via_count": g["via_count"],
                                "edge_ids": b["edge_ids"], "line_edge_ids": b["line_edge_ids"], "via_edge_ids": b["via_edge_ids"],
                                "unresolved": b.get("unresolved"),
                                "per_condition": per_cond})

    # 条件汇总：根相邻边电流守恒 + 每负载本侧压降
    conditions = {}
    rep_by_id = {e["id"]: e for e in edge_reports}
    root_edge_ids = [eid for (v, (p, eid)) in node_parent_edge.items() if p == root]
    for cd in cfg["conditions"]:
        cn = cd["name"]
        total = sum(cd["currents_A"].values())
        root_sum = sum(rep_by_id[eid]["per_condition"][cn]["current_A"] for eid in root_edge_ids)
        load_info = {}
        for t in terminals:
            pe = path_edges[t["load"]]
            enabled = cd["currents_A"][t["load"]] > 0
            d_sum = 0.0; complete = True; unresolved = []
            for eid in pe:
                rep = rep_by_id[eid]
                if rep["resistance_mOhm"] is None:
                    complete = False
                    if rep["resistance_basis"] not in unresolved:
                        unresolved.append(rep["resistance_basis"])
                else:
                    d_sum += rep["per_condition"][cn]["drop_mV"]
            load_info[t["load"]] = {
                "enabled": enabled,
                "positive_side_drop_mV": (d_sum if (side == "positive" and complete and enabled) else None),
                "negative_side_drop_mV": (d_sum if (side == "negative" and complete and enabled) else None),
                "complete": complete, "unresolved": unresolved}
        conditions[cn] = {"loads_A": cd["currents_A"], "total_source_current_A": total,
                          "root_adjacent_current_sum_A": root_sum,
                          "conservation_ok": abs(root_sum - total) <= 1e-9 * max(1.0, total),
                          "loads": load_info}
    tree["edges"] = edge_reports
    tree["branches"] = branches
    tree["branch_rows"] = branch_rows
    tree["status"] = "ok"
    tree["conditions"] = conditions
    tree["paths"] = {ld: sorted(pe) for ld, pe in path_edges.items()}
    return tree


def analyze_snapshot(snap, cfg, meta=None):
    """主入口：快照 + 配置 → V0.5 结果。不访问文件系统/网络/EDA。"""
    meta = meta or {}
    result = {"schema": SCHEMA, "generated_at": _now(), "tool": "VoltReach V0.5 power_tree analyzer",
              "status": "input_error", "ok": False, "exit_code": 2, "errors": [], "warnings": [], "limitations": [
                  "只对单源、恒流、无环（树）且端子连通的铜网络定量；不按最短路、平均分流或理想地求解。",
                  "电阻模型仅平面铜：R = rho*L/(W*t)；焊盘内铜扩散、过孔孔壁、连接器接触与导线电阻不计入。",
                  "过孔孔壁电阻未知：拓扑与电流可算，但含过孔的路径电阻/压降/损耗标为不完整，不能当作完整核算。",
                  "铺铜/多边形铜区域未建模；发现铜层折线即拒绝定量。",
                  "本工具只计算分段压降与损耗；完整负载端电压判定/反求留给 V0.6。",
              ], "missing": [], "input": {}, "config": {}, "parameters": {}, "endpoints": {}, "trees": {}, "branch_rows": []}
    snap_errors, ids = validate_snapshot(snap)
    if not snap_errors:
        # 合并 33B 补丁：走线/过孔图元 ID 必须是非空且唯一的字符串，否则影响图元追溯
        primitive_ids = set()
        for group in ("lines", "vias"):
            for item in snap[group]:
                pid = item.get("id") if isinstance(item, dict) else None
                if not isinstance(pid, str) or not pid.strip() or pid in primitive_ids:
                    snap_errors.append("%s: 图元 ID 缺失、非字符串或重复：%r" % (group, pid))
                else:
                    primitive_ids.add(pid)
    result["input"] = {"snapshot_sha256": meta.get("snapshot_sha256"), "snapshot_path": meta.get("snapshot_path"),
                       "project": ids.get("project"), "pcb": ids.get("pcb"),
                       "capturedAt": snap.get("capturedAt") if isinstance(snap, dict) else None,
                       "source": meta.get("source", "snapshot")}
    # 证据上下文（仅记录，不作为求解依据）
    if isinstance(snap, dict):
        d = snap.get("drc") or {}
        result["input"]["snapshot_drc"] = {k: d.get(k) for k in ("executed", "state", "totalCount", "failedItems")}
        result["input"]["snapshot_ratlines_count"] = len(snap.get("ratlines") or []) if isinstance(snap.get("ratlines"), list) else None
    if snap_errors:
        result["errors"] = list(snap_errors)
        result["status"] = "input_error"; result["exit_code"] = 2
        return result
    pad_map, pad_meta = build_pad_map(snap)
    norm, cfg_errors, cfg_unsupported = normalize_config(cfg, pad_map)
    result["config"] = {"feedback": norm.get("feedback"), "positive_net": norm.get("positive_net"),
                        "negative_net": norm.get("negative_net"), "loads_config": cfg.get("loads") if isinstance(cfg, dict) else None,
                        "conditions": norm.get("conditions")}
    result["warnings"].extend(["焊盘归属异常：%s" % pad_meta] if any(pad_meta.values()) else [])
    # 端点表（供报告）
    if norm.get("source"):
        result["endpoints"] = {"source_positive": {k: norm["source"]["positive"][k] for k in ("ref", "net", "pad_id", "layer", "x", "y")},
                               "source_negative": {k: norm["source"]["negative"][k] for k in ("ref", "net", "pad_id", "layer", "x", "y")},
                               "loads": {l["id"]: {"positive": {k: l["positive"][k] for k in ("ref", "net", "pad_id", "layer", "x", "y")},
                                                   "negative": {k: l["negative"][k] for k in ("ref", "net", "pad_id", "layer", "x", "y")}}
                                         for l in norm.get("loads", [])}}
    params = resolve_parameters(norm.get("parameters") or {})
    result["parameters"] = params
    result["missing"].extend(params["missing"])
    result["warnings"].extend(params["issues"])
    if cfg_errors:
        result["errors"].extend(cfg_errors)
        result["status"] = "input_error"; result["exit_code"] = 2
        return result
    if cfg_unsupported:
        result["errors"].extend(x["message"] for x in cfg_unsupported)
        result["unsupported"] = cfg_unsupported
        result["status"] = "unsupported"; result["exit_code"] = 3
        return result
    if not params["source"]:
        result["missing"].append("parameters.source")
    # 铜层多边形（铺铜）→ 不支持
    cl = copper_layers(snap)
    copper_polys = [p.get("id") for p in (snap.get("polylines") or []) if isinstance(p, dict) and _finite(p.get("layer")) in cl]
    if copper_polys:
        msg = "快照含铜层（%s）多边形/铺铜折线 %s：铺铜未建模，拒绝定量（仅铺铜边框也不能当作可核算铜）" % (sorted(cl), copper_polys[:10])
        result["errors"].append(msg)
        result["status"] = "unsupported"; result["exit_code"] = 3
        result["unsupported"] = [{"code": "pour_or_polygon_unsupported", "polylines": copper_polys}]
        return result
    # 异网接触检查（独立于网络求解）
    conflicts = _detect_conflicts(snap, pad_map, snap.get("lines") or [], snap.get("vias") or [], cl)
    result["validation"] = {"net_conflicts": conflicts, "copper_polygons": copper_polys}
    # 分别建图
    trees = {}
    side_status = {}
    for side, net_key in (("positive", "positive_net"), ("negative", "negative_net")):
        net = norm[net_key]
        tree = build_side(snap, side, net, pad_map, norm, params, params.get("sheet_resistance_mOhm_per_sq"))
        # 若该侧有 via 边且 params 有 sheet，则因 via R 未知整体 partial
        trees[side] = tree
        side_status[side] = tree["status"]
    # 合并条件（两侧路径环路压降）
    cond_out = {}
    for cd in norm["conditions"]:
        cn = cd["name"]
        total = sum(cd["currents_A"].values())
        info = {"loads_A": cd["currents_A"], "total_source_current_A": total,
                "positive": trees["positive"].get("conditions", {}).get(cn),
                "negative": trees["negative"].get("conditions", {}).get(cn),
                "loops": {}, "conservation_ok": None}
        for ld in [x["id"] for x in norm["loads"]]:
            enabled = cd["currents_A"][ld] > 0
            pt = (trees["positive"].get("conditions", {}).get(cn) or {}).get("loads", {}).get(ld)
            nt = (trees["negative"].get("conditions", {}).get(cn) or {}).get("loads", {}).get(ld)
            if pt is None or nt is None:
                info["loops"][ld] = {"enabled": enabled, "loop_drop_mV": None, "positive_side_drop_mV": None,
                                     "negative_side_drop_mV": None, "complete": False, "unresolved": [],
                                     "reason": "tree_not_solved"}
                continue
            complete = bool(pt.get("complete") and nt.get("complete"))
            unresolved = sorted(set((pt.get("unresolved") or []) + (nt.get("unresolved") or [])))
            pos_d = pt.get("positive_side_drop_mV")
            neg_d = nt.get("negative_side_drop_mV")
            loop, reason = None, None
            if not enabled:
                # 关闭的负载不判电压（对齐 33A：drop_v 为 null），正负侧压降也不报
                reason = "disabled_load_not_judged"
                pos_d = neg_d = None
            elif not complete or pos_d is None or neg_d is None:
                reason = "unresolved_resistance"
                pos_d = neg_d = None
            else:
                loop = pos_d + neg_d
            info["loops"][ld] = {"enabled": enabled, "positive_side_drop_mV": pos_d, "negative_side_drop_mV": neg_d,
                                 "loop_drop_mV": loop, "complete": bool(complete and enabled),
                                 "unresolved": unresolved, "reason": reason}
        p_ok = (trees["positive"].get("conditions", {}).get(cn) or {}).get("conservation_ok")
        n_ok = (trees["negative"].get("conditions", {}).get(cn) or {}).get("conservation_ok")
        info["conservation_ok"] = bool(p_ok and n_ok)
        cond_out[cn] = info
    result["trees"] = trees
    result["conditions"] = cond_out
    result["branch_rows"] = ([r for r in trees["positive"].get("branch_rows", [])] +
                             [r for r in trees["negative"].get("branch_rows", [])])
    # 状态聚合
    all_status = set(side_status.values())
    if conflicts:
        status = "conflict"
        result["errors"].append("发现不同网络铜对象接触/重叠 %d 处（报告冲突，不据此求解完整通过）" % len(conflicts))
    elif "open" in all_status:
        status = "open"
        result["errors"].extend([t["issues"][-1]["message"] for t in trees.values() if t["status"] == "open" and t["issues"]])
    elif "unsupported" in all_status:
        status = "unsupported"
        result["errors"].extend([t["issues"][-1]["message"] for t in trees.values() if t["status"] == "unsupported" and t["issues"]])
    else:
        partial_reasons = []
        if params.get("sheet_resistance_mOhm_per_sq") is None:
            partial_reasons.append("平面铜电阻参数缺失（%s），拓扑与电流已算，R/压降/损耗未核算" % ",".join(params.get("missing") or []))
        elif params.get("missing"):
            partial_reasons.append("平面铜电阻参数不完整（%s）；R 按显式方阻 %.6g mΩ/sq 计算，但厚度/电阻率缺失按不完整报告" % (
                ",".join(params.get("missing") or []), params.get("sheet_resistance_mOhm_per_sq")))
        via_unknown = any(e["kind"] == "via" for t in trees.values() for e in t.get("edges", []))
        if via_unknown:
            partial_reasons.append("含过孔：孔壁电阻未知（未核算），已知平面铜电阻另列 copper_resistance_mOhm")
        geom_issues = [i for t in trees.values() for i in t.get("issues", []) if i["code"] in ("via_hole_diameter_missing_or_invalid", "invalid_line", "invalid_pad_geometry", "via_center_missing", "non_through_via_unsupported", "pad_shape_contact_unverified")]
        if geom_issues:
            partial_reasons.append("几何/过孔数据不完整：%s" % sorted({i["code"] for i in geom_issues}))
        if partial_reasons:
            status = "partial"
            result["limitations"].extend(partial_reasons)
            result["errors"].extend(partial_reasons)
        else:
            status = "ok"
    # 若一个 side 是 open，另一个也标注；树结果保留
    result["status"] = status
    result["ok"] = status == "ok"
    result["exit_code"] = STATUS_EXIT[status]
    if conflicts:
        result["conflicts"] = conflicts
    return result


def summarize_text(res):
    """自然语言摘要（中文），供 CLI 与演示使用。"""
    lines = []
    p = res.get("input", {}).get("project") or {}
    lines.append("工程 %s（%s） PCB %s | 状态=%s" % (p.get("friendlyName"), p.get("uuid"), (res.get("input", {}).get("pcb") or {}).get("uuid"), res["status"]))
    if res.get("errors"):
        for e in res["errors"][:8]:
            lines.append("  问题: " + str(e))
    if res["status"] in ("ok", "partial"):
        for sd in ("positive", "negative"):
            t = res.get("trees", {}).get(sd) or {}
            lines.append("[%s] net=%s 源=%s 负载=%s 树=%s 边=%d" % (
                sd, t.get("net"), (t.get("source") or {}).get("ref"),
                t.get("load_refs"), t.get("graph", {}).get("tree"), len(t.get("edges") or [])))
        for cn, ci in (res.get("conditions") or {}).items():
            parts = []
            for ld, li in (ci.get("loops") or {}).items():
                if li.get("reason") == "disabled_load_not_judged":
                    parts.append("%s 未开启(不判电压)" % ld)
                elif li.get("complete") and li.get("loop_drop_mV") is not None:
                    parts.append("%s 环路压降 %.4f mV" % (ld, li["loop_drop_mV"]))
                else:
                    parts.append("%s 环路压降 未完整核算(%s)" % (ld, li.get("unresolved")))
            lines.append("工况 %s（总电流 %g A）：%s" % (cn, ci.get("total_source_current_A"), "；".join(parts)))
        rd = res.get("radial_dc")
        if isinstance(rd, dict) and rd.get("executed"):
            cc = rd.get("cross_check") or {}
            lines.append("径向求解器 radial_dc: %s；交叉核对=%s（不一致 %d 项）；各工况已知损耗合计=%s" % (
                (rd.get("report") or {}).get("status"), "通过" if cc.get("ok") else "未通过",
                len(cc.get("mismatches") or []),
                ", ".join("%s %s mW" % (k, _fmt((v or {}).get("known_loss_mW"), "")) for k, v in (rd.get("conditions") or {}).items())))
    for base in res.get("branch_rows") or []:
        ps = []
        for cn, pc in (base.get("per_condition") or {}).items():
            ps.append("%s: I=%g A, R=%s, ΔV=%s, P=%s" % (
                cn, pc["current_A"], _fmt(base.get("resistance_mOhm"), "mΩ"), _fmt(pc.get("drop_mV"), "mV"), _fmt(pc.get("loss_mW"), "mW")))
        lines.append("  %s %s: L=%s mil W=%s mil %s" % (base["side"], base["class"], round(base["length_mil"], 3),
                                                        base.get("width_mil"), " | ".join(ps)))
    return "\n".join(lines)


def _fmt(v, unit):
    return ("%.3f %s" % (v, unit)) if isinstance(v, (int, float)) and math.isfinite(v) else "None"
