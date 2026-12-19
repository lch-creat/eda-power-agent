#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""V0.6 白皮书 §5 五组解析工况 + 反求手算基准（合成网络，独立手算期望，不读真实板/不写工程）。

构造 5 个解析等效的双层合成快照（不是实测板、不是案例 B），送进与真实工程相同的
power_tree → radial_adapter → radial_dc → volt_assess(36A voltage.evaluate) 流程：

  网络参数（回路总阻，mΩ；按白皮书 §5：共享正线 30 + 回线 15；A 独立往返 30；B 独立往返 5）：
    * 合成几何采用方阻 0.5 mΩ/sq、线宽 1 mil → 长度 mil = 2 × 电阻 mΩ；共享正/回 60/30 mil，A 30/30 mil，B 5/5 mil。
    * 变体 rb2：B 支路总阻 2 mΩ（两侧各 1 mΩ → 2 mil）。
    * 变体 sh25：共享总阻 25 mΩ（正/回各 12.5 mΩ → 25/25 mil）。
  源端窗口 4.950 V；A、B 允许 4.850–5.150 V；反求目标 B。
  期望（白皮书 §5）：
    1) 仅A (IA=0.5, IB=0): A=4.9125 V PASS, B OFF
    2) 仅B (IA=0, IB=1.5): B=4.8750 V PASS, A OFF
    3) 双开 (0.5,1.5): A=4.8450 V FAIL(-5 mV), B=4.8525 V PASS(+2.5 mV); 反求 IB≤25/18=1.3888..(A 先触限)
    4) rb=2mΩ: A=4.8450 FAIL, B=4.8570 PASS(+7 mV) —— 仅改 B 支路仍不能解除 A 欠压
    5) sh=25mΩ: A=4.8850 PASS, B=4.8925 PASS
  反查手算 (IA=0.5, IB=1.5)：A 对 B 的限制 (0.100−0.5×0.075)/0.045 = 25/18 ≈ 1.388889 A；
  B 自身限制 (0.100−0.5×0.045)/0.050 = 1.55 A；A 先触限；当前 IB 至少减少 1.5−25/18 = 0.111111 A。

用法：python -B verify/v06_whitepaper.py [--out-dir DIR]  → exit 0 全部期望一致
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import power_tree_cli as cli  # noqa: E402
import volt_assess as va  # noqa: E402
import radial_adapter as ra  # noqa: E402

SHEET_MOHM_PER_SQ = 0.5
W_MIL = 1.0
PAD = 0.4


def _len_mil(r_mohm):
    return r_mohm / SHEET_MOHM_PER_SQ * W_MIL  # R = sheet * L / W


def make_snapshot(shared_pos=30.0, shared_neg=15.0, ra_pos=15.0, ra_neg=15.0, rb_pos=2.5, rb_neg=2.5):
    """按回路电阻（mΩ，逐侧）生成解析网络快照：P 顶层自 S 起经公共段后在 T 分 A/B；N 底层类似但分支向反侧。"""
    lp, ln = _len_mil(shared_pos), _len_mil(shared_neg)
    lap, lan = _len_mil(ra_pos), _len_mil(ra_neg)
    lbp, lbn = _len_mil(rb_pos), _len_mil(rb_neg)
    xp, xn = 100.0 + lp, 100.0 + ln
    board = {"uuid": "wp-synth-pcb", "parentProjectUuid": "wp"}
    snap = {"ok": True, "errors": [], "docReady": True, "state": "ready",
            "project": {"uuid": "wp-synth-project", "friendlyName": "白皮书§5 解析合成网络（非实测板）", "name": "/wp"},
            "pcb": board, "pcbs": [board], "layers": [{"id": 1, "type": "SIGNAL"}, {"id": 2, "type": "SIGNAL"}],
            "components": [], "pads": [], "lines": [], "vias": [], "polylines": []}
    for cid, des in (("c1", "J1"), ("c2", "J2"), ("c3", "J3")):
        snap["components"].append({"id": cid, "designator": des})
    pads = [
        ("c1", "1", "GND", 100.0, 100.0), ("c1", "2", "VIN", 100.0, 200.0),
        ("c2", "1", "GND", xn, 100.0 - lan), ("c2", "2", "VIN", xp, 200.0 + lap),
        ("c3", "1", "GND", xn, 100.0 + lbn), ("c3", "2", "VIN", xp, 200.0 - lbp),
    ]
    for cid, num, net, x, y in pads:
        snap["pads"].append({"id": cid + num, "padNumber": num, "net": net, "layer": 12, "x": x, "y": y,
                             "rotation": 0, "pad": ["RECT", PAD, PAD, 0], "hole": ["ROUND", 0.2], "metallization": True})
    for lid, net, layer, x1, y1, x2, y2 in (
            ("PS", "VIN", 1, 100.0, 200.0, xp, 200.0), ("PA", "VIN", 1, xp, 200.0, xp, 200.0 + lap),
            ("PB", "VIN", 1, xp, 200.0, xp, 200.0 - lbp),
            ("NS", "GND", 2, 100.0, 100.0, xn, 100.0), ("NA", "GND", 2, xn, 100.0, xn, 100.0 - lan),
            ("NB", "GND", 2, xn, 100.0, xn, 100.0 + lbn)):
        snap["lines"].append({"id": lid, "net": net, "layer": layer, "x1": x1, "y1": y1, "x2": x2, "y2": y2,
                              "width": W_MIL, "locked": False})
    return snap


def make_config(a=0.5, b=1.5, cond_name="双开"):
    return {
        "sources": [{"id": "SRC", "positive": "J1.2", "negative": "J1.1"}],
        "loads": [{"id": "A", "positive": "J2.2", "negative": "J2.1"},
                  {"id": "B", "positive": "J3.2", "negative": "J3.1"}],
        "feedback": {"method": "none", "note": "白皮书§5 解析样例：源端固定窗口独立于负载"},
        "conditions": [{"name": cond_name, "currents_A": {"A": a, "B": b}}],
        "parameters": {"source": "白皮书§5 解析合成样例（非实测）：方阻 0.5 mΩ/sq、线宽 1 mil、仅平面铜",
                       "temperature_C": 20, "copper_thickness_um": 35, "resistivity_ohm_m": 1.75e-8},
    }


def make_spec(vary="B"):
    return {
        "feedback": "none", "source_v": [4.95, 4.95],
        "limits_v": {"A": [4.85, 5.15], "B": [4.85, 5.15]}, "vary": vary,
        "provenance": {"source_v": {"kind": "whitepaper_section5", "detail": "白皮书 §5：源端下限 4.950 V 解析样例"},
                       "feedback_location": "none",
                       "conditions": "白皮书 §5 稳态解析模型；恒流负载；A/B 允许 4.850–5.150 V；关闭负载不判",
                       "temperature_C": 20, "resistance_scope": "解析电阻网络（共享 45/A 30/B 5 mΩ 等），非实测板"},
    }


def run_case(name, snap, cfg, spec, expect):
    """按 CLI 同路径跑合成快照；返回（结果列表，检查项）。"""
    with tempfile.TemporaryDirectory(prefix="v06wp_") as td:
        sp, cp, fp = os.path.join(td, "snap.json"), os.path.join(td, "cfg.json"), os.path.join(td, "spec.json")
        for p, o in ((sp, snap), (cp, cfg), (fp, spec)):
            with open(p, "w", encoding="utf-8") as f:
                json.dump(o, f, ensure_ascii=False)
        result, _ = cli.run_pipeline(sp, cp, load_spec_path=fp)
    a = result["voltage_assessment"]
    checks = []

    def chk(tag, ok, detail=""):
        checks.append({"name": tag, "ok": bool(ok), "detail": detail})

    chk("v05_status_ok", result["status"] == "ok", str(result["status"]))
    chk("v06_computed", a["status"] == "COMPUTED", "%s %s" % (a["status"], a.get("reasons") or a.get("errors")))
    if a["status"] != "COMPUTED":
        return a, checks, result
    c = a["cases"][cfg["conditions"][0]["name"]]
    for lid, exp in (expect.get("loads") or {}).items():
        ld = c["loads"][lid]
        if exp is None:
            chk("load_%s_off" % lid, ld["status"] == "OFF" and not ld["enabled"], ld["status"])
            continue
        got = ld["terminal_window_v"]
        v = got[0] if got and abs(got[1] - got[0]) < 1e-12 else None
        chk("load_%s_voltage" % lid, v is not None and abs(v - exp["v"]) <= 1e-9, "got=%r exp=%r" % (v, exp["v"]))
        chk("load_%s_status" % lid, ld["status"] == exp["status"], "%s/%s" % (ld["status"], exp["status"]))
        if "margin_low_mv" in exp:
            chk("load_%s_margin_low_mv" % lid, abs(ld["margin_low_mv"] - exp["margin_low_mv"]) <= 1e-6,
                "%.9f/%.9f" % (ld["margin_low_mv"], exp["margin_low_mv"]))
    if "case_verdict" in expect:
        chk("case_verdict", c["case_verdict"] == expect["case_verdict"], "%s/%s" % (c["case_verdict"], expect["case_verdict"]))
    inv = c["on_interval"]
    if "max_a" in expect:
        mx = inv["max_a"]
        chk("inv_max_a", mx is not None and abs(mx - expect["max_a"]) <= 1e-6, "%r/%r" % (mx, expect["max_a"]))
    if "binding" in expect:
        chk("inv_binding", inv["binding"] == expect["binding"], "%s/%s" % (inv["binding"], expect["binding"]))
    if "delta_to_max_a" in expect:
        d = inv["delta_to_max_a"]
        chk("inv_delta", d is not None and abs(d - expect["delta_to_max_a"]) <= 1e-6, "%r/%r" % (d, expect["delta_to_max_a"]))
    if "constraint_z" in expect:
        zs = {x["tag"]: x["value_a"] for x in inv["constraints"]}
        for tag, val in expect["constraint_z"].items():
            chk("constraint_%s" % tag, tag in zs and zs[tag] is not None and abs(zs[tag] - val) <= 1e-6,
                "%r/%r" % (zs.get(tag), val))
    if "min_a" in expect:
        mn = inv["min_a"]
        chk("inv_min_a", mn is not None and abs(mn - expect["min_a"]) <= 1e-6, "%r/%r" % (mn, expect["min_a"]))
    return a, checks, result


def whitepaper_cases():
    base = dict(shared_pos=30.0, shared_neg=15.0, ra_pos=15.0, ra_neg=15.0, rb_pos=2.5, rb_neg=2.5)
    rb2 = dict(shared_pos=30.0, shared_neg=15.0, ra_pos=15.0, ra_neg=15.0, rb_pos=1.0, rb_neg=1.0)
    sh25 = dict(shared_pos=12.5, shared_neg=12.5, ra_pos=15.0, ra_neg=15.0, rb_pos=2.5, rb_neg=2.5)
    return [
        ("1_仅A", base, (0.5, 0.0),
         {"loads": {"A": {"v": 4.9125, "status": "PASS", "margin_low_mv": 62.5}, "B": None}, "case_verdict": "PASS",
          "max_a": 25.0 / 18.0, "binding": ["A:min_v"], "constraint_z": {"A:min_v": 25.0 / 18.0, "B:min_v": 1.55}}),
        ("2_仅B", base, (0.0, 1.5),
         {"loads": {"A": None, "B": {"v": 4.875, "status": "PASS", "margin_low_mv": 25.0}}, "case_verdict": "PASS",
          "max_a": 2.0, "binding": ["B:min_v"], "delta_to_max_a": 0.5}),
        ("3_双开", base, (0.5, 1.5),
         {"loads": {"A": {"v": 4.845, "status": "FAIL", "margin_low_mv": -5.0},
                    "B": {"v": 4.8525, "status": "PASS", "margin_low_mv": 2.5}}, "case_verdict": "FAIL",
          "max_a": 25.0 / 18.0, "binding": ["A:min_v"], "delta_to_max_a": 25.0 / 18.0 - 1.5,
          "constraint_z": {"A:min_v": 25.0 / 18.0, "B:min_v": 1.55}}),
        ("4_仅B支路降至2mΩ", rb2, (0.5, 1.5),
         {"loads": {"A": {"v": 4.845, "status": "FAIL", "margin_low_mv": -5.0, },
                    "B": {"v": 4.857, "status": "PASS", "margin_low_mv": 7.0}}, "case_verdict": "FAIL",
          "max_a": 25.0 / 18.0, "binding": ["A:min_v"]}),
        ("5_共享总阻降至25mΩ", sh25, (0.5, 1.5),
         {"loads": {"A": {"v": 4.885, "status": "PASS", "margin_low_mv": 35.0},
                    "B": {"v": 4.8925, "status": "PASS", "margin_low_mv": 42.5}}, "case_verdict": "PASS",
          "max_a": 2.9, "binding": ["A:min_v"], "delta_to_max_a": 1.4}),
    ]


def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", default=None)
    args = ap.parse_args(argv)
    out, failures = [], []
    for name, net, (a_, b_), expect in whitepaper_cases():
        snap = make_snapshot(**net)
        cfg = make_config(a_, b_)
        res_a, checks, result = run_case(name, snap, cfg, make_spec("B"), expect)
        # 模型逐边电阻与解析网络核对（几何→radial_dc 算出的 R 应等于白皮书网络参数）
        rad = result.get("radial_dc") or {}
        rep = rad.get("report") or {}
        cn = cfg["conditions"][0]["name"]
        edges = ((rep.get("cases") or {}).get(cn) or {}).get("edges") or {}
        if edges:
            want = {"PE0001": net["shared_pos"], "PE0002": net["ra_pos"], "PE0003": net["rb_pos"],
                    "NE0001": net["shared_neg"], "NE0002": net["ra_neg"], "NE0003": net["rb_neg"]}
            ok_r = all(eid in edges and abs(edges[eid]["r_ohm"] * 1000.0 - rv) <= 1e-9 for eid, rv in want.items())
            checks.append({"name": "model_edge_R_mohm", "ok": ok_r,
                           "detail": {eid: (edges[eid]["r_ohm"] * 1000.0 if eid in edges else None) for eid in want}})
        else:
            checks.append({"name": "model_edge_R_mohm", "ok": False, "detail": "missing edges"})
        bad = [c for c in checks if not c["ok"]]
        if bad:
            failures.append((name, bad))
        out.append({"case": name, "network_mohm": net, "currents_A": {"A": a_, "B": b_},
                    "expected": expect, "assessment": res_a if isinstance(res_a, dict) else None,
                    "checks": checks, "pass": not bad})
        print("%-4s %-22s checks=%d %s" % ("OK" if not bad else "FAIL", name, len(checks),
                                           "" if not bad else str(bad)[:300]))
    rep = {"schema": "voltreach.v06.whitepaper_check.v1", "source": "白皮书 §5 五组解析工况（合成网络，独立手算期望）",
           "cases": out, "all_pass": not failures, "failures": [f[0] for f in failures]}
    if args.out_dir:
        os.makedirs(args.out_dir, exist_ok=True)
        with open(os.path.join(args.out_dir, "whitepaper_report.json"), "w", encoding="utf-8") as f:
            json.dump(rep, f, ensure_ascii=False, indent=2)
            f.write("\n")
    print("WHITEPAPER %d/%d PASS" % (len(out) - len(failures), len(out)))
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
