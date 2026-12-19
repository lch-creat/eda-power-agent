#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""VoltReach V0.5 适配层：真实 PCB 几何树 → 33A radial_dc 模型，并做两套实现独立交叉核对。

来源：技术负责人随 33 号开工单提供的《33A-电之所至计算模块》（radial_dc.py 等），
原包按原字节保存在 verify/vendor/radial_dc/，本文件只做转换、调用与核对，不改 radial_dc.py。

分工：
  * power_tree.py：读取真实回读快照 → 焊盘/走线/过孔/金属化通孔接触关系 → 切割成节点与边
    （焊盘/过孔金属化区按零阻节点合并，走线铜段为几何边，过孔孔壁为电阻未知边）；
  * radial_dc.py（33A）：按源为根汇总下游负载电流，计算每工况各边电流/压降/损耗与每负载环路压降；
  * 本层：把 power_tree 抽出的物理图原样转成 radial_dc 模型（节点 ID 正负图全局唯一，边 ID 唯一，
    仅传真实几何），调用 radial_dc.solve，并把结果与 power_tree 自身算术逐边/逐负载/逐工况比对。
    任何不一致都会写入 cross_check.mismatches，由 CLI 降级为 unknown（不静默通过）。
"""
from __future__ import annotations

import hashlib
import importlib.util
import os

HERE = os.path.dirname(os.path.abspath(__file__))
VENDOR_DIR = os.path.join(HERE, "vendor", "radial_dc")
VENDOR_FILE = os.path.join(VENDOR_DIR, "radial_dc.py")
MIL_TO_M = 25.4e-6
TOL_A = 1e-9
TOL_MV = 1e-9
TOL_MW = 1e-9
_CACHE = {}


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def load_radial_dc(path=None):
    """加载径向求解模块（默认 verify/vendor/radial_dc/radial_dc.py）。"""
    path = os.path.abspath(path or os.environ.get("VOLTREACH_RADIAL_DC") or VENDOR_FILE)
    if path in _CACHE:
        return _CACHE[path]
    if not os.path.isfile(path):
        raise FileNotFoundError("找不到 radial_dc.py：%s" % path)
    spec = importlib.util.spec_from_file_location("voltreach_vendor_radial_dc", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    _CACHE[path] = mod
    return mod


def _node_id(side, node):
    return ("P:" if side == "positive" else "N:") + str(node)


def build_model(result):
    """把 power_tree 分析结果里的两棵树转为 radial_dc.solve 的输入模型（只含真实几何）。"""
    trees = result.get("trees") or {}
    params = result.get("parameters") or {}
    t_um = params.get("copper_thickness_um")
    rho = params.get("resistivity_ohm_m")
    geometry_ok = isinstance(t_um, (int, float)) and not isinstance(t_um, bool) and t_um > 0 and \
        isinstance(rho, (int, float)) and not isinstance(rho, bool) and rho > 0

    model = {"complete": True, "source_count": 1, "source": {}, "loads": {}, "edges": {"pos": [], "neg": []}, "cases": {}}
    for side, key in (("positive", "pos"), ("negative", "neg")):
        tree = trees.get(side) or {}
        src = (tree.get("source") or {}).get("node")
        if src is None:
            # 兜底：源节点可由终端 pad 节点表示（build_side 总会写 source.node）
            raise ValueError("缺少 %s 侧源节点" % side)
        model["source"][key] = _node_id(side, src)
        for e in tree.get("edges") or []:
            rec = {"id": str(e["id"]), "u": _node_id(side, e["from"]["node"]), "v": _node_id(side, e["to"]["node"]),
                   "original_id": e.get("primitive_id")}
            kind = e.get("kind")
            if kind == "line":
                rec["kind"] = "trace"
                if e.get("resistance_mOhm") is None:
                    # 厚度/电阻率缺失：保留已知几何，未知项为 None（radial_dc 返回 None，不猜零）
                    rec["length_m"] = float(e["length_mil"]) * MIL_TO_M
                    rec["width_m"] = float(e["width_mil"]) * MIL_TO_M
                    rec["thickness_m"] = None
                    rec["rho_ohm_m"] = None
                elif e.get("resistance_basis") == "planar_copper" and geometry_ok:
                    # 几何计算路径：把真实长/宽/铜厚/电阻率交给 radial_dc 独立算 R（不与 r_ohm 混用）
                    rec["length_m"] = float(e["length_mil"]) * MIL_TO_M
                    rec["width_m"] = float(e["width_mil"]) * MIL_TO_M
                    rec["thickness_m"] = float(t_um) * 1e-6
                    rec["rho_ohm_m"] = float(rho)
                else:
                    # 仅当参数源是显式方阻（无厚度/电阻率）时，R 已由方阻公式确定，直接以 r_ohm 传入
                    rec["r_ohm"] = float(e["resistance_mOhm"]) / 1000.0
                    rec["resistance_basis"] = e.get("resistance_basis")
            elif kind == "via":
                # 过孔孔壁电阻未知：不能猜作零
                rec["kind"] = "via"
                rec["r_ohm"] = None
            else:
                # 其他物理边（如盘点零阻接触）：仅在模型内阻值已给出时传 r_ohm
                rec["r_ohm"] = e.get("resistance_mOhm")
            model["edges"][key].append(rec)
        for t in tree.get("terminals") or []:
            ld = t["load"]
            if ld not in model["loads"]:
                model["loads"][ld] = {}
            node = t.get("node")
            if node is None:
                node = str(("pad", t["ref"]))
            model["loads"][ld][key] = _node_id(side, node)
    for cd in (result.get("config") or {}).get("conditions") or []:
        model["cases"][str(cd["name"])] = {ld: float(v) for ld, v in (cd.get("currents_A") or {}).items()}
    return model


def model_summary(model):
    nodes = set()
    for key in ("pos", "neg"):
        for e in model["edges"][key]:
            nodes.add(e["u"]); nodes.add(e["v"])
        nodes.update(model["loads"][ld][key] for ld in model["loads"])
        nodes.add(model["source"][key])
    return {"source_count": model["source_count"], "complete": model["complete"],
            "nodes": len(nodes), "edges_pos": len(model["edges"]["pos"]), "edges_neg": len(model["edges"]["neg"]),
            "loads": sorted(model["loads"].keys()), "cases": list(model["cases"].keys()),
            "via_edges": [e["id"] for k in ("pos", "neg") for e in model["edges"][k] if e.get("kind") == "via"],
            "geometry_edges": sum(1 for k in ("pos", "neg") for e in model["edges"][k]
                                  if "length_m" in e and e.get("thickness_m") is not None),
            "r_given_edges": sum(1 for k in ("pos", "neg") for e in model["edges"][k] if "r_ohm" in e and e["r_ohm"] is not None),
            "r_unknown_edges": sum(1 for k in ("pos", "neg") for e in model["edges"][k]
                                   if ("r_ohm" in e and e["r_ohm"] is None) or
                                   ("length_m" in e and (e.get("thickness_m") is None or e.get("rho_ohm_m") is None)))}


def run(result, radial_path=None):
    """调用 radial_dc 并交叉核对；返回可并入 result["radial_dc"] 的字典（不改动 result）。"""
    out = {"solver": "33A radial_dc (vendored, unmodified)", "executed": False, "reason": None,
           "vendor_file": os.path.relpath(os.path.abspath(radial_path or VENDOR_FILE), HERE).replace("\\", "/"),
           "vendor_sha256": None, "status": None, "model": None, "model_summary": None, "report": None,
           "conditions": {}, "cross_check": {"ok": None, "mismatches": [], "max_abs_diff": {}}}
    try:
        path = os.path.abspath(radial_path or os.environ.get("VOLTREACH_RADIAL_DC") or VENDOR_FILE)
        out["vendor_sha256"] = _sha256_file(path)
        mod = load_radial_dc(path)
    except Exception as exc:  # 模块缺失不应静默
        out["reason"] = "radial_dc 模块不可用：%s" % exc
        out["cross_check"]["ok"] = False
        out["cross_check"]["mismatches"].append({"kind": "vendor_missing", "detail": str(exc)})
        return out
    st = result.get("status")
    trees = result.get("trees") or {}
    if st not in ("ok", "partial") or any((trees.get(s) or {}).get("status") != "ok" for s in ("positive", "negative")):
        out["reason"] = "分析器状态为 %s（拓扑/输入/边界问题），未交给径向求解器" % st
        return out
    try:
        model = build_model(result)
        out["model"] = model
        out["model_summary"] = model_summary(model)
        rep = mod.solve(model)
    except Exception as exc:
        out["reason"] = "构造模型或调用 radial_dc 异常：%s" % exc
        out["cross_check"]["ok"] = False
        out["cross_check"]["mismatches"].append({"kind": "exception", "detail": str(exc)})
        return out
    out["executed"] = True
    out["report"] = rep
    out["status"] = rep.get("status")
    mismatches = []
    max_diff = {"current_A": 0.0, "drop_mV": 0.0, "loss_mW": 0.0, "loop_drop_mV": 0.0, "known_loss_mW": 0.0}

    def cmp(case, item, metric, ours, theirs, tol):
        if ours is None or theirs is None:
            if (ours is None) != (theirs is None):
                mismatches.append({"case": case, "item": item, "metric": metric, "analyzer": ours, "radial_dc": theirs})
            return
        d = abs(float(ours) - float(theirs))
        max_diff[metric] = max(max_diff.get(metric, 0.0), d)
        if d > tol:
            mismatches.append({"case": case, "item": item, "metric": metric, "analyzer": ours, "radial_dc": theirs, "abs_diff": d})

    if rep.get("status") not in ("OK", "PARTIAL"):
        mismatches.append({"kind": "status", "analyzer": st, "radial_dc": rep.get("status"), "reason": rep.get("reason")})
    else:
        # 逐边
        all_edges = {}
        for side in ("positive", "negative"):
            for e in (trees[side].get("edges") or []):
                all_edges[e["id"]] = e
        for cname in model["cases"]:
            rc = (rep.get("cases") or {}).get(cname)
            if not rc:
                mismatches.append({"case": cname, "kind": "missing_case"})
                continue
            for eid, e in all_edges.items():
                rc_e = (rc.get("edges") or {}).get(eid)
                if rc_e is None:
                    mismatches.append({"case": cname, "item": eid, "kind": "missing_edge"})
                    continue
                pc = e["per_condition"][cname]
                cmp(cname, eid, "current_A", pc["current_A"], rc_e["current_a"], TOL_A)
                cmp(cname, eid, "drop_mV", pc["drop_mV"], None if rc_e["drop_v"] is None else rc_e["drop_v"] * 1000.0, TOL_MV)
                cmp(cname, eid, "loss_mW", pc["loss_mW"], None if rc_e["loss_w"] is None else rc_e["loss_w"] * 1000.0, TOL_MW)
            if set(rc.get("edges") or {}) != set(all_edges):
                mismatches.append({"case": cname, "kind": "edge_set", "radial_dc": sorted((rc.get("edges") or {}).keys()),
                                   "analyzer": sorted(all_edges.keys())})
            # 逐负载（环路压降）
            for ld, loop in (result["conditions"].get(cname, {}).get("loops") or {}).items():
                rc_l = (rc.get("loads") or {}).get(ld)
                if rc_l is None:
                    mismatches.append({"case": cname, "item": ld, "kind": "missing_load"})
                    continue
                if bool(rc_l.get("enabled")) != bool(loop.get("enabled")):
                    mismatches.append({"case": cname, "item": ld, "metric": "enabled", "analyzer": loop.get("enabled"),
                                       "radial_dc": rc_l.get("enabled")})
                if not loop.get("enabled"):
                    cmp(cname, ld, "loop_drop_mV", loop.get("loop_drop_mV"), rc_l.get("drop_v"), TOL_MV)
                    continue
                cmp(cname, ld, "loop_drop_mV", loop.get("loop_drop_mV"),
                    None if rc_l.get("drop_v") is None else rc_l["drop_v"] * 1000.0, TOL_MV)
                if loop.get("loop_drop_mV") is not None and (rc_l.get("unknown") or []):
                    mismatches.append({"case": cname, "item": ld, "kind": "unknown_edge_present", "radial_dc": rc_l["unknown"]})
                if loop.get("loop_drop_mV") is None and loop.get("reason") == "unresolved_resistance" and not (rc_l.get("unknown") or []):
                    mismatches.append({"case": cname, "item": ld, "kind": "unresolved_without_unknown_edge"})
            # 已知损耗合计
            our_known = sum((pc["loss_mW"] for e in all_edges.values()
                             for pc in [e["per_condition"][cname]] if pc["loss_mW"] is not None), 0.0)
            cmp(cname, "ALL_EDGES", "known_loss_mW", our_known,
                None if rc.get("known_loss_w") is None else rc["known_loss_w"] * 1000.0, TOL_MW)
            out["conditions"][cname] = {
                "known_loss_mW": None if rc.get("known_loss_w") is None else rc["known_loss_w"] * 1000.0,
                "loads": rc.get("loads"),
                # radial_dc 报告的全局未知电阻边（含不在任何负载路径上的零电流过孔支路）
                "unknown_edges": sorted(rep.get("unknown") or []),
                "unknown_edges_on_load_paths": sorted({eid for l in (rc.get("loads") or {}).values()
                                                       for eid in (l.get("unknown") or [])}),
                "edges": rc.get("edges"), "paths": rep.get("paths")}
        # 状态一致性：两套都应认为“有未知边”当且仅当径向求解为 PARTIAL
        our_unknown_edges = any(e["resistance_mOhm"] is None for e in all_edges.values())
        if (rep.get("status") == "PARTIAL") != our_unknown_edges:
            mismatches.append({"kind": "status_partial_mismatch", "radial_dc": rep.get("status"),
                               "analyzer_unknown_edges": our_unknown_edges})
    out["cross_check"] = {"ok": not mismatches, "mismatches": mismatches, "max_abs_diff": max_diff}
    return out
