#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""VoltReach V0.8：修改前后（基线 vs 改后）真实快照与电气结果对比（纯函数、离线、不写工程）。

用于 42 号开工单 §2：确认只改通过预检的图元 ID、其它图元/锁定区/板框不变、供电改善、
全部开启工况通过、未新增具体 DRC 违规项或飞线（逐项比较，不只比数量）。
"""
from __future__ import annotations

import json
import math

SCHEMA = "voltreach.v08.diff.v1"
TOL = 1e-9


def _canon(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _multiset(items):
    d = {}
    for it in items or []:
        k = _canon(it)
        d[k] = d.get(k, 0) + 1
    return d


def _ms_added_removed(before, after):
    b, a = _multiset(before), _multiset(after)
    added, removed = [], []
    for k, n in a.items():
        if n > b.get(k, 0):
            added.extend([json.loads(k)] * (n - b.get(k, 0)))
    for k, n in b.items():
        if n > a.get(k, 0):
            removed.extend([json.loads(k)] * (n - b.get(k, 0)))
    return added, removed


def _by_id(items):
    return {it.get("id"): it for it in items or []}


def compare(snap_before, snap_after, res_before, res_after, expected_edit_ids=None):
    if not all(isinstance(x, dict) for x in (snap_before, snap_after, res_before, res_after)):
        raise ValueError("compare 需要 snapshot/result 均为对象")
    lbs, las = _by_id(snap_before.get("lines")), _by_id(snap_after.get("lines"))
    changed, changed_ids = [], []
    added_lines = sorted(set(las) - set(lbs))
    removed_lines = sorted(set(lbs) - set(las))
    same_geom_except_width = True
    locks_same_all = True
    for lid in sorted(set(lbs) & set(las)):
        b, a = lbs[lid], las[lid]
        same_xy = all(abs(float(b.get(k, 0)) - float(a.get(k, 0))) <= TOL for k in ("x1", "y1", "x2", "y2"))
        same_meta = (b.get("net") == a.get("net") and b.get("layer") == a.get("layer"))
        if not (same_xy and same_meta):
            same_geom_except_width = False
        if bool(b.get("locked")) != bool(a.get("locked")):
            locks_same_all = False
        if abs(float(b.get("width", 0)) - float(a.get("width", 0))) > TOL:
            changed_ids.append(lid)
            changed.append({
                "id": lid, "net": b.get("net"), "layer": b.get("layer"),
                "was_mil": float(b.get("width")), "now_mil": float(a.get("width")),
                "delta_mil": float(a.get("width")) - float(b.get("width")),
                "endpoints_same": same_xy, "net_layer_same": same_meta,
                "locked_before": bool(b.get("locked")), "locked_after": bool(a.get("locked")),
            })

    def eq_key(key):
        b = sorted(snap_before.get(key) or [], key=_canon)
        a = sorted(snap_after.get(key) or [], key=_canon)
        return {"before_count": len(b), "after_count": len(a), "equal": _canon(b) == _canon(a)}

    pads = eq_key("pads")
    comps = eq_key("components")
    vias = eq_key("vias")
    polys = eq_key("polylines")
    outlines_b = sorted([p for p in (snap_before.get("polylines") or []) if p.get("layer") == 11], key=_canon)
    outlines_a = sorted([p for p in (snap_after.get("polylines") or []) if p.get("layer") == 11], key=_canon)
    board_equal = _canon(outlines_b) == _canon(outlines_a)

    locked_b = sorted(l["id"] for l in (snap_before.get("lines") or []) if l.get("locked") is True)
    locked_a = sorted(l["id"] for l in (snap_after.get("lines") or []) if l.get("locked") is True)
    # 其它铜对象不变：非板框 polyline 数量与内容、焊盘、器件、过孔、线端点/网络/层
    others_ok = bool(pads["equal"] and comps["equal"] and vias["equal"] and polys["equal"]
                     and same_geom_except_width and not added_lines and not removed_lines)

    # DRC：逐项比较具体违规
    db, da = snap_before.get("drc") or {}, snap_after.get("drc") or {}
    vb, va = db.get("violations") or [], da.get("violations") or []
    added_v, removed_v = _ms_added_removed(vb, va)
    drc_after_executed = bool(da.get("executed")) and da.get("state") is not None
    drc_ok = bool(drc_after_executed and not added_v and da.get("state") == "passed"
                  and da.get("totalCount") == 0 and da.get("failedItems") == 0) if not vb else bool(drc_after_executed and not added_v)

    # 飞线
    rb, ra = snap_before.get("ratlines") or [], snap_after.get("ratlines") or []
    add_r, rem_r = _ms_added_removed(rb, ra)
    ratlines = {"before": len(rb), "after": len(ra), "added": add_r, "removed": rem_r,
                "equal": _canon(sorted(rb, key=_canon)) == _canon(sorted(ra, key=_canon))}

    # 电气（V0.6 评估）
    ab, aa = res_before.get("voltage_assessment") or {}, res_after.get("voltage_assessment") or {}
    cases_out = []
    all_pass = True
    no_worse = True
    improved = False
    for cn in sorted(set((ab.get("cases") or {})) | set((aa.get("cases") or {}))):
        cb, ca = (ab.get("cases") or {}).get(cn) or {}, (aa.get("cases") or {}).get(cn) or {}
        loads_out = []
        for lid in sorted(set((cb.get("loads") or {})) | set((ca.get("loads") or {}))):
            lb, la = (cb.get("loads") or {}).get(lid) or {}, (ca.get("loads") or {}).get(lid) or {}
            if not la.get("enabled"):
                loads_out.append({"load": lid, "enabled": False, "before_status": lb.get("status"), "after_status": la.get("status")})
                continue
            bml, aml = lb.get("margin_low_mv"), la.get("margin_low_mv")
            bmh, amh = lb.get("margin_high_mv"), la.get("margin_high_mv")
            mdelta = None
            if all(isinstance(x, (int, float)) for x in (bml, bmh, aml, amh)):
                mdelta = min(aml, amh) - min(bml, bmh)
                if mdelta < -1e-6:
                    no_worse = False
                if mdelta > 1e-6:
                    improved = True
            loads_out.append({
                "load": lid, "enabled": True,
                "before_status": lb.get("status"), "after_status": la.get("status"),
                "before_terminal_v": lb.get("terminal_v_low"), "after_terminal_v": la.get("terminal_v_low"),
                "before_drop_mv": lb.get("drop_mv"), "after_drop_mv": la.get("drop_mv"),
                "before_margin_low_mv": bml, "after_margin_low_mv": aml,
                "before_margin_high_mv": bmh, "after_margin_high_mv": amh,
                "margin_change_mv": mdelta,
            })
        cv_ok = ca.get("case_verdict") == "PASS"
        if not cv_ok:
            all_pass = False
        cases_out.append({"case": cn, "before_case_verdict": cb.get("case_verdict"), "after_case_verdict": ca.get("case_verdict"),
                          "passed": cv_ok, "loads": loads_out})
    eng_b = ((res_before.get("verdict") or {}).get("engineering") if isinstance(res_before.get("verdict"), dict) else None)
    eng_a = ((aa.get("verdict") or {}).get("engineering"))
    eng_b = ((ab.get("verdict") or {}).get("engineering"))
    if eng_a != "PASS":
        all_pass = False

    # 树边变化（宽度/电阻）
    edge_changes = []
    for side in ("positive", "negative"):
        eb = {e.get("id"): e for e in ((res_before.get("trees") or {}).get(side) or {}).get("edges") or []}
        ea = {e.get("id"): e for e in ((res_after.get("trees") or {}).get(side) or {}).get("edges") or []}
        for eid in sorted(set(eb) & set(ea)):
            b, a = eb[eid], ea[eid]
            if abs(float(b.get("width_mil") or 0) - float(a.get("width_mil") or 0)) > TOL or \
               abs(float(b.get("resistance_mOhm") or 0) - float(a.get("resistance_mOhm") or 0)) > 1e-9:
                edge_changes.append({
                    "side": side, "edge_id": eid, "primitive_id": a.get("primitive_id"), "net": a.get("net"),
                    "layer": a.get("layer"), "before_width_mil": b.get("width_mil"), "after_width_mil": a.get("width_mil"),
                    "before_resistance_mOhm": b.get("resistance_mOhm"), "after_resistance_mOhm": a.get("resistance_mOhm"),
                    "length_mil": a.get("length_mil"),
                })
    ep_ok = _canon(res_before.get("endpoints")) == _canon(res_after.get("endpoints"))
    cfg_ok = _canon(res_before.get("config")) == _canon(res_after.get("config"))
    planned = sorted(expected_edit_ids) if expected_edit_ids is not None else None
    planned_ok = (sorted(changed_ids) == planned) if planned is not None else None

    checks = {
        "planned_lines_only_changed": planned_ok,
        "changed_line_ids": sorted(changed_ids),
        "lines_added": added_lines, "lines_removed": removed_lines,
        "line_endpoints_net_layer_unchanged": same_geom_except_width,
        "pads_equal": pads["equal"], "components_equal": comps["equal"], "vias_equal": vias["equal"],
        "polylines_equal": polys["equal"], "board_outline_unchanged": board_equal,
        "locked_ids_before": locked_b, "locked_ids_after": locked_a, "locked_unchanged": locked_b == locked_a,
        "no_new_drc_violations": drc_ok,
        "drc_after_executed": drc_after_executed,
        "ratlines_equal": ratlines["equal"], "no_new_ratlines": not add_r,
        "all_enabled_cases_pass": all_pass,
        "no_load_worsened": no_worse, "electrical_improved": improved,
        "engineering_before": eng_b, "engineering_after": eng_a,
        "endpoints_unchanged": ep_ok, "config_unchanged": cfg_ok,
    }
    overall = bool(
        (planned_ok is not False) and others_ok and board_equal and locked_b == locked_a and drc_ok
        and not add_r and all_pass and no_worse and improved and ep_ok and cfg_ok
    )
    return {
        "schema": SCHEMA, "ok": overall, "checks": checks,
        "geometry": {
            "lines": {"before_count": len(lbs), "after_count": len(las),
                      "changed": changed, "added_ids": added_lines, "removed_ids": removed_lines,
                      "other_fields_unchanged": same_geom_except_width},
            "pads": pads, "components": comps, "vias": vias, "polylines": polys, "board_outline_equal": board_equal,
            "locked": {"before": locked_b, "after": locked_a, "equal": locked_b == locked_a},
            "ratlines": ratlines,
        },
        "drc": {
            "before": {"executed": db.get("executed"), "state": db.get("state"), "totalCount": db.get("totalCount"),
                       "failedItems": db.get("failedItems"), "violations_count": len(vb),
                       "violations_truncated": db.get("violations_truncated")},
            "after": {"executed": da.get("executed"), "state": da.get("state"), "totalCount": da.get("totalCount"),
                      "failedItems": da.get("failedItems"), "violations_count": len(va),
                      "violations_truncated": da.get("violations_truncated")},
            "added_violations": added_v, "removed_violations": removed_v, "new_violation_count": len(added_v),
            "ok": drc_ok,
        },
        "electrical": {
            "engineering_before": eng_b, "engineering_after": eng_a,
            "case_verdicts_before": ab.get("verdict", {}).get("case_verdicts") if isinstance(ab.get("verdict"), dict) else None,
            "case_verdicts_after": aa.get("verdict", {}).get("case_verdicts"),
            "all_enabled_pass": all_pass, "no_load_worsened": no_worse, "improved": improved,
            "cases": cases_out, "edge_changes": edge_changes,
        },
    }
