#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""V0.6 离线自检矩阵：白皮书解析边界 / 案例 B 真实快照边界与反例 / 门禁 / 已知电流上限。

不启动 EDA；真实案例 B 只读 tests/fixtures/v05_case_b_*；白皮书/解析样例使用合成网络。
每个案例记录 输入、期望、实际（状态/工程汇总/退出码/关键数值/约束/违规/原因）与自检项，
写入 case_matrix.json / case_matrix.md；全部通过退出 0，否则 1。

用法：python -B verify/v06_case_matrix.py --out-dir DIR
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import pathlib
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import power_tree_cli as cli  # noqa: E402
import volt_assess as va  # noqa: E402
import v06_whitepaper as wp  # noqa: E402

FIX = os.path.join(ROOT, "tests", "fixtures")
SNAP_B = os.path.join(FIX, "v05_case_b_snapshot.json")
CFG_B = os.path.join(FIX, "v05_case_b_config.json")
SPEC_B = os.path.join(FIX, "v06_case_b_load_spec.json")
SNAP_C = os.path.join(FIX, "v05_compat_v042_snapshot.json")
CFG_C = os.path.join(FIX, "v05_compat_v042_config.json")


def lj(p):
    with open(p, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def analytic_model(shared=0.045, ra=0.030, rb=0.005, a=0.5, b=1.5):
    edges = {}
    for side in ("pos", "neg"):
        edges[side] = [dict(id=side + k, u=side + u, v=side + v, r_ohm=r) for k, u, v, r in
                       [("S", "0", "T", shared / 2.0), ("A", "T", "A", ra / 2.0), ("B", "T", "B", rb / 2.0)]]
    pair = lambda ch: {s: s + ch for s in ("pos", "neg")}
    return {"complete": True, "source_count": 1, "source": pair("0"), "loads": {k: pair(k) for k in "AB"},
            "edges": edges, "cases": {"test": {"A": a, "B": b}}}


def analytic_spec(**kw):
    s = {"feedback": "none", "source_v": [4.95, 4.95], "limits_v": {"A": [4.85, 5.15], "B": [4.85, 5.15]},
         "vary": "B",
         "provenance": {"source_v": {"kind": "whitepaper_section5", "detail": "白皮书 §5 解析样例"},
                        "feedback_location": "none", "conditions": "解析稳态恒流模型", "temperature_C": 20,
                        "resistance_scope": "解析电阻网络（非实测）"}}
    s.update(kw)
    return s


def _base_spec():
    return lj(SPEC_B)


def with_spec(**kw):
    s = _base_spec()
    for k, v in kw.items():
        if v is None and k in s:
            s.pop(k)
        else:
            s[k] = v
    return s


def _write_run(snap, cfg, spec, base_res=None):
    """优先真文件 CLI 路径；返回 assessment。"""
    td = tempfile.mkdtemp(prefix="v06m_")
    try:
        sp, cp, fp = os.path.join(td, "s.json"), os.path.join(td, "c.json"), os.path.join(td, "p.json")
        for p, o in ((sp, snap), (cp, cfg), (fp, spec)):
            pathlib.Path(p).write_text(json.dumps(o, ensure_ascii=False), encoding="utf-8")
        res, _ = cli.run_pipeline(sp, cp, load_spec_path=fp)
        return res["voltage_assessment"]
    finally:
        shutil.rmtree(td, ignore_errors=True)


def _base_res():
    res, _ = cli.run_pipeline(SNAP_B, CFG_B)
    return res


def cases():
    snap_b, cfg_b = lj(SNAP_B), lj(CFG_B)
    spec_b = _base_spec()
    out = []

    def add(name, group, note, expect, run, detail, checks):
        out.append({"name": name, "group": group, "note": note, "expect": expect, "run": run, "detail": detail,
                    "checks": checks})
        return out[-1]

    # ---- 白皮书解析边界（assess_model）----
    x = 25.0 / 18.0
    add("wp_boundary_A_minus_1mA", "解析边界", "双开 IA=0.5，IB=25/18−0.001=1.3878889 A（比 A 触限值低 1 mA）",
        {"status": "COMPUTED", "engineering": "PASS", "exit": 0},
        lambda: va.assess_model(analytic_model(a=0.5, b=x - 0.001), analytic_spec()),
        lambda a: {"A_margin_mV": a["cases"]["test"]["loads"]["A"]["margin_low_v"] * 1000.0, "A": a["cases"]["test"]["loads"]["A"]["status"]},
        [lambda a: a["cases"]["test"]["loads"]["A"]["status"] == "PASS",
         lambda a: abs(a["cases"]["test"]["loads"]["A"]["margin_low_v"] * 1000.0 - 0.045) <= 1e-6,
         lambda a: a["verdict"]["engineering"] == "PASS"])
    add("wp_boundary_A_plus_1mA", "解析边界", "双开 IA=0.5，IB=25/18+0.001=1.3898889 A（高 1 mA）",
        {"status": "COMPUTED", "engineering": "FAIL", "exit": 1},
        lambda: va.assess_model(analytic_model(a=0.5, b=x + 0.001), analytic_spec()),
        lambda a: {"A_margin_mV": a["cases"]["test"]["loads"]["A"]["margin_low_v"] * 1000.0, "A": a["cases"]["test"]["loads"]["A"]["status"]},
        [lambda a: a["cases"]["test"]["loads"]["A"]["status"] == "FAIL",
         lambda a: abs(a["cases"]["test"]["loads"]["A"]["margin_low_v"] * 1000.0 + 0.045) <= 1e-6,
         lambda a: a["verdict"]["engineering"] == "FAIL"])
    add("wp_boundary_Bself_minus_1mA", "解析边界", "IA=0.5，IB=1.55−0.001=1.549 A：B 自身下限约束前 1 mA，B 仍合格",
        {"status": "COMPUTED", "engineering": "FAIL", "exit": 1},
        lambda: va.assess_model(analytic_model(a=0.5, b=1.549), analytic_spec()),
        lambda a: {"B_margin_mV": a["cases"]["test"]["loads"]["B"]["margin_low_v"] * 1000.0, "B": a["cases"]["test"]["loads"]["B"]["status"],
                   "A": a["cases"]["test"]["loads"]["A"]["status"]},
        [lambda a: a["cases"]["test"]["loads"]["B"]["status"] == "PASS",
         lambda a: abs(a["cases"]["test"]["loads"]["B"]["margin_low_v"] * 1000.0 - 0.05) <= 1e-6,
         lambda a: a["cases"]["test"]["loads"]["A"]["status"] == "FAIL"])
    add("wp_boundary_Bself_plus_1mA", "解析边界", "IA=0.5，IB=1.55+0.001=1.551 A：B 自身下限超限",
        {"status": "COMPUTED", "engineering": "FAIL", "exit": 1},
        lambda: va.assess_model(analytic_model(a=0.5, b=1.551), analytic_spec()),
        lambda a: {"B_margin_mV": a["cases"]["test"]["loads"]["B"]["margin_low_v"] * 1000.0, "B": a["cases"]["test"]["loads"]["B"]["status"]},
        [lambda a: a["cases"]["test"]["loads"]["B"]["status"] == "FAIL",
         lambda a: abs(a["cases"]["test"]["loads"]["B"]["margin_low_v"] * 1000.0 + 0.05) <= 1e-6])
    add("shared_zero_fixed_load_violates", "解析边界", "共用电阻=0、A 独立 300 mΩ（0.5 A 已掉 150 mV）→ 仅调 B 无可行解（impossible A:min_v）",
        {"status": "COMPUTED", "engineering": "FAIL", "exit": 1},
        lambda: va.assess_model(analytic_model(shared=0.0, ra=0.3, rb=0.005, a=0.5, b=1.5), analytic_spec()),
        lambda a: {"on_status": a["cases"]["test"]["on_interval"]["status"],
                   "impossible": [c["tag"] for c in a["cases"]["test"]["on_interval"]["constraints"] if c["op"] == "impossible"],
                   "A": a["cases"]["test"]["loads"]["A"]["status"]},
        [lambda a: a["cases"]["test"]["on_interval"]["status"] == "NO_FEASIBLE_ON",
         lambda a: any(c["op"] == "impossible" and c["tag"] == "A:min_v" for c in a["cases"]["test"]["on_interval"]["constraints"]),
         lambda a: a["verdict"]["engineering"] == "FAIL"])
    add("shared_zero_no_finite_bound", "解析边界", "共用电阻=0、各支路合格且 B 支路电阻=0 → NO_FINITE_BOUND（不宣称无限/安全）",
        {"status": "COMPUTED", "engineering": "PASS", "exit": 0},
        lambda: va.assess_model(analytic_model(shared=0.0, ra=0.03, rb=0.0, a=0.5, b=1.5), analytic_spec()),
        lambda a: {"on_status": a["cases"]["test"]["on_interval"]["status"], "max_a": a["cases"]["test"]["on_interval"]["max_a"],
                   "min_a": a["cases"]["test"]["on_interval"]["min_a"], "bound_label": a["cases"]["test"]["on_interval"]["bound_label"]},
        [lambda a: a["cases"]["test"]["on_interval"]["status"] == "NO_FINITE_BOUND",
         lambda a: a["cases"]["test"]["on_interval"]["max_a"] is None,
         lambda a: "不是安全载流" in a["cases"]["test"]["on_interval"]["bound_label"]])
    add("upper_voltage_forms_min_a", "上限约束", "源窗口上限 5.20 V（负载上限 5.15）→ 双开目标 B 最低可行 0.55 A；下限触限 B:max_v",
        {"status": "COMPUTED", "engineering": "FAIL", "exit": 1},
        lambda: va.assess_model(analytic_model(), analytic_spec(source_v=[4.95, 5.20])),
        lambda a: {"min_a": a["cases"]["test"]["on_interval"]["min_a"], "max_a": a["cases"]["test"]["on_interval"]["max_a"],
                   "lower_binding": a["cases"]["test"]["on_interval"]["lower_binding"]},
        [lambda a: abs(a["cases"]["test"]["on_interval"]["min_a"] - 0.55) <= 1e-6,
         lambda a: a["cases"]["test"]["on_interval"]["lower_binding"] == ["B:max_v"],
         lambda a: a["cases"]["test"]["on_interval"]["status"] == "CONDITIONAL"])
    add("analytic_source_current_cap", "已知电流上限", "source_max_a=1.2 A：当前 2.0 A 违规；目标 B 上限=1.2−0.5=0.7 A（触限 source）",
        {"status": "COMPUTED", "engineering": "FAIL", "exit": 1},
        lambda: va.assess_model(analytic_model(), analytic_spec(source_max_a=1.2)),
        lambda a: {"max_a": a["cases"]["test"]["on_interval"]["max_a"], "binding": a["cases"]["test"]["on_interval"]["binding"],
                   "violations": [(v["type"], v["excess_a"]) for v in a["verdict"]["current_limit_violations"]]},
        [lambda a: abs(a["cases"]["test"]["on_interval"]["max_a"] - 0.7) <= 1e-9,
         lambda a: a["cases"]["test"]["on_interval"]["binding"] == ["source"],
         lambda a: any(v["type"] == "source_current" and abs(v["excess_a"] - 0.8) <= 1e-9 for v in a["verdict"]["current_limit_violations"])])
    add("analytic_edge_current_cap", "已知电流上限", "edge_max_a={posS:1.8 A}：公共正边当前 2.0 A 违规；目标 B 上限=1.8−0.5=1.3 A（触限 edge:posS）",
        {"status": "COMPUTED", "engineering": "FAIL", "exit": 1},
        lambda: va.assess_model(analytic_model(), analytic_spec(edge_max_a={"posS": 1.8})),
        lambda a: {"max_a": a["cases"]["test"]["on_interval"]["max_a"], "binding": a["cases"]["test"]["on_interval"]["binding"],
                   "violations": [(v.get("edge_id"), v["type"]) for v in a["verdict"]["current_limit_violations"]]},
        [lambda a: abs(a["cases"]["test"]["on_interval"]["max_a"] - 1.3) <= 1e-9,
         lambda a: a["cases"]["test"]["on_interval"]["binding"] == ["edge:posS"],
         lambda a: any(v.get("edge_id") == "posS" for v in a["verdict"]["current_limit_violations"])])

    # ---- 真实案例 B ----
    add("case_b_base_demo", "案例B", "真实快照 + 演示 spec：COMPUTED 但工程 FAIL；B 欠 18 mV；双开 B 上限 1.25 A，需减 0.25 A",
        {"status": "COMPUTED", "engineering": "FAIL", "exit": 1},
        lambda: _write_run(snap_b, cfg_b, spec_b),
        lambda a: {"A_both_v": a["cases"]["双开"]["loads"]["A"]["terminal_window_v"][0],
                   "B_both_v": a["cases"]["双开"]["loads"]["B"]["terminal_window_v"][0],
                   "B_only_v": a["cases"]["仅B"]["loads"]["B"]["terminal_window_v"][0],
                   "inv_both_max": a["cases"]["双开"]["on_interval"]["max_a"],
                   "inv_both_reduce": a["cases"]["双开"]["on_interval"]["reduce_required_a"],
                   "binding": a["cases"]["双开"]["on_interval"]["binding"]},
        [lambda a: abs(a["cases"]["双开"]["loads"]["A"]["terminal_window_v"][0] - 4.8775) <= 1e-9,
         lambda a: abs(a["cases"]["双开"]["loads"]["B"]["terminal_window_v"][0] - 4.832) <= 1e-9,
         lambda a: abs(a["cases"]["仅A"]["loads"]["A"]["terminal_window_v"][0] - 4.9075) <= 1e-9,
         lambda a: abs(a["cases"]["仅B"]["loads"]["B"]["terminal_window_v"][0] - 4.842) <= 1e-9,
         lambda a: abs(a["cases"]["双开"]["on_interval"]["max_a"] - 1.25) <= 1e-9,
         lambda a: abs(a["cases"]["双开"]["on_interval"]["reduce_required_a"] - 0.25) <= 1e-9,
         lambda a: a["cases"]["双开"]["on_interval"]["binding"] == ["B:min_v"],
         lambda a: a["cases"]["仅A"]["loads"]["B"]["status"] == "OFF"])
    for off, st, eng, ex in ((-0.001, "PASS", "PASS", 0), (0.001, "FAIL", "FAIL", 1)):
        def run_off(off=off):
            c2 = copy.deepcopy(cfg_b)
            c2["conditions"] = [{"name": "双开", "currents_A": {"A": 0.5, "B": 1.25 + off}}]
            return _write_run(snap_b, c2, spec_b)
        add("case_b_boundary_%s_1mA" % ("minus" if off < 0 else "plus"), "案例B边界",
            "双开 IA=0.5，IB=1.25%+g mA：B 余量 %+.3f mV，工程 %s" % (off * 1000.0, off * 0.072, eng),
            {"status": "COMPUTED", "engineering": eng, "exit": ex}, run_off,
            lambda a: {"B_margin_mV": a["cases"]["双开"]["loads"]["B"]["margin_low_v"] * 1000.0,
                       "B": a["cases"]["双开"]["loads"]["B"]["status"],
                       "delta": a["cases"]["双开"]["on_interval"]["delta_to_max_a"]},
            [(lambda a, st=st: a["cases"]["双开"]["loads"]["B"]["status"] == st),
             (lambda a, s=off: abs(a["cases"]["双开"]["loads"]["B"]["margin_low_v"] * 1000.0 + s * 72.0) <= 1e-6),
             (lambda a, off=off: abs(a["cases"]["双开"]["on_interval"]["max_a"] - 1.25) <= 1e-9),
             (lambda a, off=off: abs(a["cases"]["双开"]["on_interval"]["delta_to_max_a"] + off) <= 1e-9)])
    add("case_b_vary_A", "A_B对调", "改 vary=A：仅A 自身上限 0.1/0.085=1.176471 A；双开因 B 固定 1.5 A 已欠压 → NO_FEASIBLE_ON",
        {"status": "COMPUTED", "engineering": "FAIL", "exit": 1},
        lambda: _write_run(snap_b, cfg_b, with_spec(vary="A")),
        lambda a: {"onlyA_max": a["cases"]["仅A"]["on_interval"]["max_a"], "onlyA_binding": a["cases"]["仅A"]["on_interval"]["binding"],
                   "both_status": a["cases"]["双开"]["on_interval"]["status"],
                   "onlyB_status": a["cases"]["仅B"]["on_interval"]["status"]},
        [lambda a: abs(a["cases"]["仅A"]["on_interval"]["max_a"] - 0.1 / 0.085) <= 1e-9,
         lambda a: a["cases"]["仅A"]["on_interval"]["binding"] == ["A:min_v"],
         lambda a: a["cases"]["双开"]["on_interval"]["status"] == "NO_FEASIBLE_ON",
         lambda a: a["cases"]["仅B"]["on_interval"]["status"] == "NO_FEASIBLE_ON"])
    def run_swapped():
        c2 = copy.deepcopy(cfg_b)
        old = {l["id"]: l for l in c2["loads"]}
        c2["loads"] = [{"id": "A", "positive": old["B"]["positive"], "negative": old["B"]["negative"]},
                       {"id": "B", "positive": old["A"]["positive"], "negative": old["A"]["negative"]}]
        return _write_run(snap_b, c2, spec_b)
    add("case_b_swap_load_endpoints", "A_B对调", "仅把 A/B 接线端点对调（新 A=旧 B 支路 52 mΩ，新 B=旧 A 支路 65 mΩ）",
        {"status": "COMPUTED", "engineering": "FAIL", "exit": 1}, run_swapped,
        lambda a: {"onlyA_A_v": a["cases"]["仅A"]["loads"]["A"]["terminal_window_v"][0],
                   "onlyB_B_v": a["cases"]["仅B"]["loads"]["B"]["terminal_window_v"][0],
                   "both_A_v": a["cases"]["双开"]["loads"]["A"]["terminal_window_v"][0],
                   "both_B_v": a["cases"]["双开"]["loads"]["B"]["terminal_window_v"][0],
                   "inv_max": a["cases"]["双开"]["on_interval"]["max_a"]},
        [lambda a: abs(a["cases"]["仅A"]["loads"]["A"]["terminal_window_v"][0] - 4.914) <= 1e-9,
         lambda a: abs(a["cases"]["仅B"]["loads"]["B"]["terminal_window_v"][0] - 4.8225) <= 1e-9,
         lambda a: abs(a["cases"]["双开"]["loads"]["A"]["terminal_window_v"][0] - 4.884) <= 1e-9,
         lambda a: abs(a["cases"]["双开"]["loads"]["B"]["terminal_window_v"][0] - 4.8125) <= 1e-9,
         lambda a: abs(a["cases"]["双开"]["on_interval"]["max_a"] - 0.09 / 0.085) <= 1e-9])
    add("case_b_upper_limit", "上限约束", "源窗口上限 5.20 V：双开目标 B 最低 0.555556 A（下限触限 B:max_v），上限仍 1.25 A",
        {"status": "COMPUTED", "engineering": "FAIL", "exit": 1},
        lambda: _write_run(snap_b, cfg_b, with_spec(source_v=[4.95, 5.20])),
        lambda a: {"min_both": a["cases"]["双开"]["on_interval"]["min_a"], "max_both": a["cases"]["双开"]["on_interval"]["max_a"],
                   "lower_binding": a["cases"]["双开"]["on_interval"]["lower_binding"],
                   "onlyA_need_inc": a["cases"]["仅A"]["on_interval"]["need_increase_to_min_a"]},
        [lambda a: abs(a["cases"]["双开"]["on_interval"]["min_a"] - (0.05 - 0.5 * 0.02) / 0.072) <= 1e-9,
         lambda a: a["cases"]["双开"]["on_interval"]["lower_binding"] == ["B:max_v"],
         lambda a: abs(a["cases"]["仅A"]["on_interval"]["need_increase_to_min_a"] - (0.05 - 0.5 * 0.02) / 0.072) <= 1e-9])
    add("case_b_current_cap_flips_verdict", "已知电流上限", "放宽负载电压到 3–6 V（电压均 PASS）+ source_max_a=0.4 A：三工况当前电流均超限 → 工程 FAIL；双开 NO_FEASIBLE_ON",
        {"status": "COMPUTED", "engineering": "FAIL", "exit": 1},
        lambda: _write_run(snap_b, cfg_b, with_spec(source_max_a=0.4, limits_v={"A": [3.0, 6.0], "B": [3.0, 6.0]})),
        lambda a: {"case_verdicts": a["engineering_summary"]["case_verdicts"],
                   "violations": [(v["case"], v["type"], v["excess_a"]) for v in a["verdict"]["current_limit_violations"]],
                   "both_on": a["cases"]["双开"]["on_interval"]["status"]},
        [lambda a: all(ld["status"] == "PASS" for c in a["cases"].values() for ld in c["loads"].values() if ld["enabled"]),
         lambda a: a["engineering_summary"]["case_verdicts"] == {"仅A": "FAIL", "仅B": "FAIL", "双开": "FAIL"},
         lambda a: len(a["verdict"]["current_limit_violations"]) == 3,
         lambda a: a["cases"]["双开"]["on_interval"]["status"] == "NO_FEASIBLE_ON"])
    add("case_b_edge_cap_NE0001", "已知电流上限", "edge_max_a={NE0001:1.2 A}：仅B/双开超限；目标 B 双开上限 0.7 A（触限 edge:NE0001，图元 653a…）",
        {"status": "COMPUTED", "engineering": "FAIL", "exit": 1},
        lambda: _write_run(snap_b, cfg_b, with_spec(edge_max_a={"NE0001": 1.2})),
        lambda a: {"max_both": a["cases"]["双开"]["on_interval"]["max_a"], "binding": a["cases"]["双开"]["on_interval"]["binding"],
                   "prim": a["cases"]["双开"]["on_interval"]["binding_constraints"][0]["edge_primitive_id"],
                   "violations": [(v["case"], v["edge_id"]) for v in a["verdict"]["current_limit_violations"]]},
        [lambda a: abs(a["cases"]["双开"]["on_interval"]["max_a"] - 0.7) <= 1e-9,
         lambda a: a["cases"]["双开"]["on_interval"]["binding"] == ["edge:NE0001"],
         lambda a: a["cases"]["双开"]["on_interval"]["binding_constraints"][0]["edge_primitive_id"] == "653ac4c0904ed1ae",
         lambda a: {(v["case"], v["edge_id"]) for v in a["verdict"]["current_limit_violations"]} == {("仅B", "NE0001"), ("双开", "NE0001")}])
    add("case_b_unknown_via_partial", "门禁", "B 支路改层 2 + 1 个未知孔壁过孔：V0.5 partial → V0.6 UNDETERMINED，保留 A 环路 72.5 mV 等局部信息",
        {"status": "UNDETERMINED", "engineering": "UNDETERMINED", "exit": 2},
        lambda: (lambda s: _write_run(s, cfg_b, spec_b))(_via_snap()),
        lambda a: {"reasons": (a.get("reasons") or [])[:1], "local_required": list((a.get("local_evidence") or {}).keys())[:2]},
        [lambda a: any("main_analysis_partial" in r for r in a["reasons"]),
         lambda a: a["cases"] == {}])
    add("case_b_missing_parameters_source", "门禁", "V0.5 配置缺 parameters.source：主分析仍 ok，但 V0.6 UNDETERMINED（禁止缺失来源出数）",
        {"status": "UNDETERMINED", "engineering": "UNDETERMINED", "exit": 2},
        lambda: (lambda c2: _write_run(snap_b, c2, spec_b))(dict(cfg_b, parameters={k: v for k, v in cfg_b["parameters"].items() if k != "source"})),
        lambda a: {"reasons": (a.get("reasons") or [])[:1], "local_rows": len((a.get("local_evidence") or {}).get("branch_rows") or [])},
        [lambda a: any("missing_provenance:parameters.source" in r for r in a["reasons"]),
         lambda a: len(a["local_evidence"]["branch_rows"]) == 6])
    add("case_b_remote_sense_spec", "门禁", "spec feedback=remote_sense（provenance 一致）：远端采样未建模 → UNDETERMINED",
        {"status": "UNDETERMINED", "engineering": "UNDETERMINED", "exit": 2},
        lambda: _write_run(snap_b, cfg_b, with_spec(feedback="remote_sense", provenance=dict(spec_b["provenance"], feedback_location="remote_sense"))),
        lambda a: {"reasons": (a.get("reasons") or [])[:1]},
        [lambda a: any("feedback_unsupported" in r for r in a["reasons"]), lambda a: a["cases"] == {}])
    add("case_b_invalid_edge_id", "输入错误", "edge_max_a 含不存在的边 ZZZ999 → INPUT_ERROR（非 UNDETERMINED/COMPUTED）",
        {"status": "INPUT_ERROR", "engineering": "INPUT_ERROR", "exit": 2},
        lambda: _write_run(snap_b, cfg_b, with_spec(edge_max_a={"ZZZ999": 1.0})),
        lambda a: {"errors": (a.get("errors") or [])[:1]},
        [lambda a: any("不存在的边 ID" in e and "ZZZ999" in e for e in a["errors"]), lambda a: a["cases"] == {}])
    add("v042_compat_partial", "门禁", "V0.4.2 归档快照（partial，GND 树含 5 条零电流过孔支路）→ V0.6 UNDETERMINED，保留 V0.5 环路 139.1867/143.52 mV",
        {"status": "UNDETERMINED", "engineering": "UNDETERMINED", "exit": 2},
        lambda: _write_run(lj(SNAP_C), lj(CFG_C), spec_b),
        lambda a: {"reasons": (a.get("reasons") or [])[:1]},
        [lambda a: any("main_analysis_partial" in r for r in a["reasons"]), lambda a: a["cases"] == {}])

    # ---- 篡改 / radial 不得覆盖主分析 ----
    base = _base_res()

    def tamper_conflict(a):
        r = copy.deepcopy(base)
        r.update({"status": "conflict", "exit_code": 7, "ok": False})
        return va.assess_v06(r, spec_b, spec_sha256="0" * 64)

    def tamper_report(a):
        r = copy.deepcopy(base)
        r["radial_dc"]["report"]["cases"]["双开"]["loads"]["B"]["drop_v"] = 0.05
        return va.assess_v06(r, spec_b, spec_sha256="0" * 64)

    def tamper_loop(a):
        r = copy.deepcopy(base)
        r["conditions"]["双开"]["loops"]["A"]["loop_drop_mV"] = 99.0
        return va.assess_v06(r, spec_b, spec_sha256="0" * 64)

    add("tamper_main_conflict_with_radial_ok", "门禁", "把主分析改为 conflict 而 radial_dc 仍 OK：必须 UNDETERMINED，不得凭 radial OK 给数",
        {"status": "UNDETERMINED", "engineering": "UNDETERMINED", "exit": 2},
        lambda: tamper_conflict(None),
        lambda a: {"reasons": (a.get("reasons") or [])[:1]},
        [lambda a: any("main_analysis_conflict" in r for r in a["reasons"]), lambda a: a["cases"] == {}])
    add("tamper_radial_report_drop", "门禁", "篡改存档 radial 报告某负载 drop_v：按同模型重算比对 → UNDETERMINED",
        {"status": "UNDETERMINED", "engineering": "UNDETERMINED", "exit": 2},
        lambda: tamper_report(None),
        lambda a: {"reasons": (a.get("reasons") or [])[:1]},
        [lambda a: any("radial_report_mismatch" in r for r in a["reasons"]), lambda a: a["cases"] == {}])
    add("tamper_main_loop_drop", "门禁", "篡改 V0.5 主分析某环路压降：radial 模型/报告一致但与主分析不符 → UNDETERMINED",
        {"status": "UNDETERMINED", "engineering": "UNDETERMINED", "exit": 2},
        lambda: tamper_loop(None),
        lambda a: {"reasons": (a.get("reasons") or [])[:1]},
        [lambda a: any("main_radial_mismatch" in r for r in a["reasons"]), lambda a: a["cases"] == {}])
    return out


def _via_snap():
    snap = lj(SNAP_B)
    for l in snap["lines"]:
        if l["id"] in ("75f292a4abf7a7c1", "e4c7fd2d298189f4"):
            l["layer"] = 2
    snap["vias"].append({"id": "via_t1", "net": "VIN", "x": 1050, "y": 850, "hole": 12, "diameter": 24, "viaType": 0, "locked": False})
    return snap


def _summary(a):
    if a.get("status") == "COMPUTED":
        out = {}
        for cn, c in a["cases"].items():
            out[cn] = {"case_verdict": c["case_verdict"],
                       "loads": {l: {"status": d.get("status"), "terminal_window_v": d.get("terminal_window_v"),
                                     "positive_drop_v": d.get("positive_drop_v"), "return_rise_v": d.get("return_rise_v"),
                                     "margin_low_v": d.get("margin_low_v"), "margin_high_v": d.get("margin_high_v")}
                                 for l, d in c["loads"].items()},
                       "on_interval": {k: c["on_interval"].get(k) for k in
                                       ("status", "min_a", "max_a", "binding", "lower_binding", "delta_to_max_a",
                                        "reduce_required_a", "need_increase_to_min_a", "bound_basis")},
                       "current_limits": c["current_limits"]}
        return {"cases": out}
    return {"reasons": a.get("reasons") or [], "errors": a.get("errors") or [],
            "local_evidence": {"main_status": (a.get("local_evidence") or {}).get("main_status"),
                               "branch_rows": len((a.get("local_evidence") or {}).get("branch_rows") or []),
                               "loops": (a.get("local_evidence") or {}).get("loops")}}


def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", required=True)
    args = ap.parse_args(argv)
    os.makedirs(args.out_dir, exist_ok=True)
    results, failures = [], []
    for c in cases():
        try:
            a = c["run"]()
        except Exception as exc:  # 评估异常也记录
            a = {"status": "EXCEPTION", "reasons": ["%s: %s" % (type(exc).__name__, exc)]}
        checks = []
        exp = c["expect"]
        checks.append(("status", a.get("status") == exp["status"], "%r/%r" % (a.get("status"), exp["status"])))
        checks.append(("engineering", (a.get("verdict") or {}).get("engineering") == exp["engineering"],
                       "%r/%r" % ((a.get("verdict") or {}).get("engineering"), exp["engineering"])))
        checks.append(("exit_code", (a.get("verdict") or {}).get("exit_code") == exp["exit"], "%r/%r" % (
            (a.get("verdict") or {}).get("exit_code"), exp["exit"])))
        for i, fn in enumerate(c["checks"]):
            if a.get("status") != "COMPUTED" and "COMPUTED" == exp["status"]:
                checks.append(("check_%d" % i, False, "assessment not COMPUTED"))
                continue
            try:
                checks.append(("check_%d" % i, bool(fn(a)), ""))
            except Exception as exc:
                checks.append(("check_%d" % i, False, "%s: %s" % (type(exc).__name__, exc)))
        detail = {}
        try:
            detail = c["detail"](a)
        except Exception as exc:
            detail = {"detail_error": "%s: %s" % (type(exc).__name__, exc)}
        bad = [x for x in checks if not x[1]]
        if bad:
            failures.append((c["name"], bad))
        results.append({"name": c["name"], "group": c["group"], "note": c["note"], "expect": exp,
                        "observed": {"status": a.get("status"), "engineering": (a.get("verdict") or {}).get("engineering"),
                                     "exit_code": (a.get("verdict") or {}).get("exit_code")},
                        "detail": detail, "summary": _summary(a),
                        "checks": [{"name": n, "ok": ok, "detail": d} for n, ok, d in checks], "pass": not bad})
        print("%-4s %-38s status=%-12s eng=%-12s exit=%d checks=%d %s" % (
            "OK" if not bad else "FAIL", c["name"], a.get("status"), (a.get("verdict") or {}).get("engineering"),
            (a.get("verdict") or {}).get("exit_code", -1), len(checks), "" if not bad else str(bad)[:200]))
    rep = {"schema": "voltreach.v06.case_matrix.v1", "cases": results, "all_pass": not failures,
           "failures": [f[0] for f in failures], "total": len(results), "passed": len(results) - len(failures)}
    with open(os.path.join(args.out_dir, "case_matrix.json"), "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=2)
        f.write("\n")
    lines = ["# V0.6 自检矩阵（解析边界 / 案例 B / 上限约束 / 已知电流上限 / 门禁）", "",
             "| # | 分类 | 案例 | 说明 | 求解状态 | 工程汇总 | 退出码 | 检查 |", "|---|---|---|---|---|---|---|---|"]
    for i, r in enumerate(results, 1):
        lines.append("| %d | %s | %s | %s | %s | %s | %s | %s |" % (
            i, r["group"], r["name"], r["note"], r["observed"]["status"], r["observed"]["engineering"],
            r["observed"]["exit_code"], "%d/%d" % (sum(1 for x in r["checks"] if x["ok"]), len(r["checks"])) if r["pass"] else "**FAIL**"))
    lines += ["", "合计 %d 个案例；通过 %d 个；失败 %d 个。" % (rep["total"], rep["passed"], len(failures)), ""]
    with open(os.path.join(args.out_dir, "case_matrix.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print("ALL %d CASES PASS" % len(results) if not failures else "FAILURES: %s" % failures)
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
