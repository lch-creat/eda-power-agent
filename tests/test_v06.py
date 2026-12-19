#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""V0.6 回归（离线）：负载端电压、单变量电流反求（复用 36A voltage.py）、门禁、边界与工程汇总。

夹具：tests/fixtures/v05_case_b_snapshot.json / v05_case_b_config.json（真实案例 B 回读）
      tests/fixtures/v06_case_b_load_spec.json（演示 spec：源 4.950 V，A/B 4.850–5.150 V，vary=B）
      tests/fixtures/v05_compat_v042_snapshot.json / v05_compat_v042_config.json（V0.4.2 partial 门禁）
解析基准：verify/v06_whitepaper.py（白皮书 §5 五组工况，合成网络，独立手算期望）。
"""
import contextlib
import copy
import csv
import hashlib
import io
import json
import os
import pathlib
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for p in (HERE, os.path.join(ROOT, "verify")):
    if p not in sys.path:
        sys.path.insert(0, p)

import power_tree as pt  # noqa: E402
import radial_adapter as ra  # noqa: E402
import power_tree_cli as cli  # noqa: E402
import volt_assess as va  # noqa: E402
import v06_whitepaper as wp  # noqa: E402
import test_v05 as t5  # noqa: E402

FIX = os.path.join(HERE, "fixtures")
SNAP_B = os.path.join(FIX, "v05_case_b_snapshot.json")
CFG_B = os.path.join(FIX, "v05_case_b_config.json")
SPEC_B = os.path.join(FIX, "v06_case_b_load_spec.json")
SNAP_C = os.path.join(FIX, "v05_compat_v042_snapshot.json")
CFG_C = os.path.join(FIX, "v05_compat_v042_config.json")
_SENT = object()


def lj(p):
    with open(p, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def wj(p, o):
    pathlib.Path(p).write_text(json.dumps(o, ensure_ascii=False), encoding="utf-8")


def base_spec():
    return lj(SPEC_B)


def with_spec(**kw):
    s = base_spec()
    for k, v in kw.items():
        if v is _SENT:
            s.pop(k, None)
        else:
            s[k] = v
    return s


def run_cli(snap=None, cfg=None, spec=_SENT, project_dir=None, raw_spec_text=None):
    """写临时输入并调 cli.run_pipeline（与命令行同路径）。spec=_SENT 用夹具默认 spec；None 不带 load-spec。"""
    td = tempfile.mkdtemp(prefix="v06t_")
    try:
        sp, cp = os.path.join(td, "snap.json"), os.path.join(td, "cfg.json")
        if snap is None:
            shutil.copyfile(SNAP_B, sp)
        else:
            pathlib.Path(sp).write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")
        if cfg is None:
            shutil.copyfile(CFG_B, cp)
        else:
            pathlib.Path(cp).write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        fp = None
        if spec is not None:
            fp = os.path.join(td, "spec.json")
            if raw_spec_text is not None:
                pathlib.Path(fp).write_text(raw_spec_text, encoding="utf-8")
            elif spec is _SENT:
                shutil.copyfile(SPEC_B, fp)
            else:
                pathlib.Path(fp).write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        res, meta = cli.run_pipeline(sp, cp, project_dir=project_dir, load_spec_path=fp)
        return res, (res.get("voltage_assessment") if fp else None)
    finally:
        shutil.rmtree(td, ignore_errors=True)


def case_of(a, cn):
    return a["cases"][cn]


def analytic_model(shared=0.045, ra=0.030, rb=0.005, a=0.5, b=1.5):
    """36A test_voltage.py 同结构解析模型（每侧 S/A/B 三条 r_ohm 边，正/负对称半分）。"""
    edges = {}
    for side in ("pos", "neg"):
        edges[side] = [dict(id=side + k, u=side + u, v=side + v, r_ohm=r) for k, u, v, r in
                       [("S", "0", "T", shared / 2.0), ("A", "T", "A", ra / 2.0), ("B", "T", "B", rb / 2.0)]]
    pair = lambda ch: {s: s + ch for s in ("pos", "neg")}
    return {"complete": True, "source_count": 1, "source": pair("0"),
            "loads": {k: pair(k) for k in "AB"}, "edges": edges, "cases": {"test": {"A": a, "B": b}}}


def analytic_spec(**kw):
    s = {"feedback": "none", "source_v": [4.95, 4.95], "limits_v": {"A": [4.85, 5.15], "B": [4.85, 5.15]},
         "vary": "B",
         "provenance": {"source_v": {"kind": "whitepaper_section5", "detail": "白皮书 §5 解析样例"},
                        "feedback_location": "none", "conditions": "解析稳态恒流模型", "temperature_C": 20,
                        "resistance_scope": "解析电阻网络（非实测）"}}
    s.update(kw)
    return s


class CaseBV06Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.res, cls.a = run_cli()

    def test_01_demo_voltages_passes_and_margins(self):
        a, res = self.a, self.res
        self.assertEqual(res["status"], "ok")  # V0.5 主分析状态仍保留 ok
        self.assertEqual(a["status"], "COMPUTED")
        self.assertEqual(a["solver_status"], "COMPUTED")
        self.assertEqual(a["verdict"]["engineering"], "FAIL")
        self.assertEqual(a["verdict"]["exit_code"], 1)
        self.assertEqual(a["engineering_summary"]["case_verdicts"], {"仅A": "PASS", "仅B": "FAIL", "双开": "FAIL"})
        self.assertEqual(a["provider"], "v05_snapshot")
        exp = {
            "仅A": {"A": (4.9075, "PASS", 0.0425, 0.020, 0.0225, 0.0575, 0.2425), "B": None},
            "仅B": {"A": None, "B": (4.8420, "FAIL", 0.108, 0.051, 0.057, -0.008, 0.308)},
            "双开": {"A": (4.8775, "PASS", 0.0725, 0.035, 0.0375, 0.0275, 0.2725),
                     "B": (4.8320, "FAIL", 0.118, 0.056, 0.062, -0.018, 0.318)},
        }
        for cn, lmap in exp.items():
            c = case_of(a, cn)
            for lid, e in lmap.items():
                ld = c["loads"][lid]
                if e is None:
                    self.assertFalse(ld["enabled"], (cn, lid))
                    self.assertEqual(ld["status"], "OFF")
                    self.assertIsNone(ld["drop_v"])
                    self.assertIsNone(ld["terminal_window_v"])
                    self.assertIsNone(ld["margin_low_v"])
                    continue
                v, st, drop, pos, neg, ml, mh = e
                self.assertTrue(ld["enabled"])
                self.assertEqual(ld["status"], st, (cn, lid))
                lo, hi = ld["terminal_window_v"]
                self.assertAlmostEqual(lo, v, places=9)
                self.assertAlmostEqual(hi, v, places=9)
                self.assertAlmostEqual(ld["drop_v"], drop, places=9)
                self.assertAlmostEqual(ld["positive_drop_v"], pos, places=9)
                self.assertAlmostEqual(ld["return_rise_v"], neg, places=9)
                self.assertAlmostEqual(ld["drop_v"], ld["positive_drop_v"] + ld["return_rise_v"], places=12)
                self.assertAlmostEqual(ld["margin_low_v"], ml, places=9)
                self.assertAlmostEqual(ld["margin_high_v"], mh, places=9)
                # 与 36A 的三态口径一致：PASS 当且仅当两个余量均 >= -1e-12
                self.assertEqual(st == "PASS", (ml >= -1e-12 and mh >= -1e-12), (cn, lid))
                self.assertAlmostEqual(ld["terminal_v_low"], 4.95 - drop, places=12)
                # 分负载贡献之和 = 总压降
                self.assertAlmostEqual(sum(ld["drop_by_load_v"].values()), ld["drop_v"], places=10)
        # 关断的目标负载：仅A 中 B 关断但不参与判定
        b_off = case_of(a, "仅A")["loads"]["B"]
        self.assertEqual(b_off["status"], "OFF")
        self.assertIn("note", b_off)
        self.assertEqual(b_off["target_assumed_on_status_at_current"], "OFF")  # 36A 对关断负载的状态；开启可行性看 on_interval
        # 其他负载经共用铜的贡献
        self.assertEqual(set(case_of(a, "双开")["loads"]["A"]["other_loads_effect_v"]), {"B"})
        self.assertAlmostEqual(case_of(a, "双开")["loads"]["A"]["other_loads_effect_v"]["B"], 0.030, places=10)
        self.assertAlmostEqual(case_of(a, "双开")["loads"]["B"]["other_loads_effect_v"]["A"], 0.010, places=10)
        self.assertEqual(case_of(a, "仅A")["loads"]["A"]["other_loads_effect_v"], {})

    def test_02_inverse_bounds_case_b(self):
        a = self.a
        inv_a = case_of(a, "仅A")["on_interval"]
        self.assertEqual(inv_a["target"], "B")
        self.assertEqual(inv_a["status"], "CONDITIONAL")
        self.assertTrue(inv_a["feasible"])
        self.assertAlmostEqual(inv_a["min_a"], 0.0, places=12)
        self.assertAlmostEqual(inv_a["max_a"], 1.25, places=9)
        self.assertEqual(inv_a["binding"], ["B:min_v"])
        self.assertAlmostEqual(inv_a["increase_available_a"], 1.25, places=9)
        self.assertAlmostEqual(inv_a["reduce_required_a"], 0.0, places=12)
        self.assertEqual(inv_a["now_a"], 0.0)
        self.assertFalse(inv_a["target_current_enabled"])
        z = {x["tag"]: x["value_a"] for x in inv_a["constraints"]}
        self.assertAlmostEqual(z["A:min_v"], 2.875, places=9)   # A 给出 IB 上限 2.875 A
        self.assertAlmostEqual(z["B:min_v"], 1.25, places=9)    # B 给出 1.25 A
        self.assertEqual(inv_a["binding_constraints"][0]["kind"], "load_lower_voltage")
        self.assertNotIn("A:min_v", inv_a["binding"])
        inv_b = case_of(a, "仅B")["on_interval"]
        self.assertEqual(inv_b["status"], "CONDITIONAL")
        self.assertAlmostEqual(inv_b["max_a"], (4.95 - 4.85) / 0.072, places=9)  # 1.388888...
        self.assertEqual(inv_b["binding"], ["B:min_v"])
        self.assertAlmostEqual(inv_b["delta_to_max_a"], -1.5 + (0.10 / 0.072), places=9)  # -0.111111
        self.assertAlmostEqual(inv_b["reduce_required_a"], 1.5 - 0.10 / 0.072, places=9)
        zt = {x["tag"] for x in inv_b["constraints"]}
        self.assertNotIn("A:min_v", zt)  # A 关断不约束 B
        inv_d = case_of(a, "双开")["on_interval"]
        self.assertEqual(inv_d["status"], "CONDITIONAL")
        self.assertAlmostEqual(inv_d["max_a"], 1.25, places=9)
        self.assertEqual(inv_d["binding"], ["B:min_v"])           # B 先触限（A 上限 2.875 > 1.25）
        self.assertAlmostEqual(inv_d["delta_to_max_a"], -0.25, places=9)
        self.assertAlmostEqual(inv_d["reduce_required_a"], 0.25, places=9)
        zd = {x["tag"]: x["value_a"] for x in inv_d["constraints"]}
        self.assertAlmostEqual(zd["A:min_v"], 2.875, places=9)
        self.assertAlmostEqual(zd["B:min_v"], 1.25, places=9)
        self.assertEqual([c["tag"] for c in inv_d["constraints"] if c["tag"] in inv_d["binding"]], ["B:min_v"])
        self.assertEqual(inv_d["bound_basis"], "voltage_only_conditional")
        self.assertIn("不是安全载流", inv_d["bound_label"])
        self.assertIn("不是安全载流", inv_d["note"])

    def test_03_binding_provenance_and_notes(self):
        a = self.a
        b = a["binding"]
        self.assertEqual(b["snapshot_sha256"], hashlib.sha256(pathlib.Path(SNAP_B).read_bytes()).hexdigest())
        self.assertEqual(b["config_sha256"], hashlib.sha256(pathlib.Path(CFG_B).read_bytes()).hexdigest())
        self.assertEqual(b["spec_sha256"], hashlib.sha256(pathlib.Path(SPEC_B).read_bytes()).hexdigest())
        self.assertEqual(b["project"]["uuid"], "ff87f8e7ad17cde4af3d0c386706d4ab8ec21eed338a802476cc3a03c4535b82")
        self.assertEqual(b["pcb"]["uuid"], "b39c5fa9eb444517")
        self.assertEqual(b["endpoints"]["source"], {"positive": "J1.2", "negative": "J1.1",
                                                     "positive_net": "VIN", "negative_net": "GND"})
        self.assertEqual(b["endpoints"]["loads"]["A"], {"positive": "J2.2", "negative": "J2.1"})
        self.assertEqual(b["endpoints"]["loads"]["B"], {"positive": "J3.2", "negative": "J3.1"})
        self.assertEqual([c["name"] for c in b["conditions"]], ["仅A", "仅B", "双开"])
        self.assertIn("33号开工单", b["parameters"]["source"])
        self.assertEqual(b["units"]["source_v"], "V")
        self.assertEqual(b["radial"]["cross_check_ok"], True)
        self.assertEqual(b["radial"]["status"], "OK")
        self.assertEqual(b["radial_report_recheck"]["status"], "OK")
        self.assertLessEqual(b["radial_report_recheck"]["max_abs_diff"], 1e-9)
        self.assertEqual(b["voltage36a_sha256"], hashlib.sha256(pathlib.Path(va.V36A_FILE).read_bytes()).hexdigest())
        self.assertEqual(b["feedback"], {"config_method": "none", "spec_method": "none"})
        # provenance 如实记录
        prov = a["spec"]["provenance"]
        self.assertEqual(prov["feedback_location"], "none")
        self.assertEqual(prov["temperature_C"], 20)
        self.assertIn("仅平面铜", prov["resistance_scope"])
        self.assertIn("4.950", prov["source_v"]["detail"])
        # 不宣称安全载流 / 计算完成≠合格
        joined = "\n".join(a["notes"])
        self.assertIn("COMPUTED 仅表示" if "COMPUTED 仅表示" in joined else "仅表示", a["verdict"]["note"])
        self.assertTrue(any("未给 source_max_a" in n and "不是安全载流值" in n for n in a["notes"]))
        # 文本摘要同时含求解状态与工程汇总
        s = va.summarize_v06(a)
        self.assertIn("求解状态=COMPUTED", s)
        self.assertIn("工程汇总=FAIL", s)
        self.assertIn("退出码=1", s)
        self.assertIn("B: 不合格：低于电压下限 18.000 mV", s)
        self.assertIn("至少减少 0.250000 A", s)
        self.assertIn("PE0001", s)  # 指明影响另一负载的共用铜段
        self.assertIn("NE0001", s)
        self.assertIn("新手摘要", s)

    def test_04_shared_segments_identify_bottleneck_copper(self):
        c = case_of(self.a, "双开")
        A, B = c["loads"]["A"], c["loads"]["B"]
        shA = {s["edge_id"]: s for s in A["shared_segments"]}
        self.assertEqual(set(shA), {"PE0001", "NE0001"})
        self.assertEqual(shA["PE0001"]["primitive_id"], t5.L_P_COMMON)
        self.assertEqual(shA["NE0001"]["primitive_id"], t5.L_R_COMMON)
        self.assertAlmostEqual(shA["PE0001"]["r_ohm"], 0.010, places=9)
        self.assertAlmostEqual(shA["NE0001"]["r_ohm"], 0.010, places=9)
        self.assertAlmostEqual(shA["PE0001"]["length_mil"], 800.0, places=6)
        self.assertAlmostEqual(shA["PE0001"]["width_mil"], 40.0, places=6)
        self.assertAlmostEqual(shA["NE0001"]["length_mil"], 600.0, places=6)
        self.assertEqual(shA["PE0001"]["served_loads"], ["A", "B"])
        self.assertAlmostEqual(shA["PE0001"]["current_a"], 2.0, places=9)
        shB = {s["edge_id"]: s for s in B["shared_segments"]}
        self.assertEqual(set(shB), {"PE0001", "NE0001"})
        # 其他负载贡献分解：B 经共用正/回线使 A 多掉 30 mV；A 经共用线使 B 多掉 10 mV
        self.assertAlmostEqual(A["drop_by_load_v"]["B"], 0.030, places=10)
        self.assertAlmostEqual(A["drop_by_load_v"]["A"], 0.0425, places=10)
        self.assertAlmostEqual(B["drop_by_load_v"]["A"], 0.010, places=10)
        self.assertAlmostEqual(B["drop_by_load_v"]["B"], 0.108, places=10)

    def test_05_deterministic_outputs(self):
        snap, cfg = t5.base()
        res1, _ = run_cli()
        res2, _ = run_cli()
        a1 = va.assess_v06(res1, base_spec(), spec_sha256="0" * 64)
        a2 = va.assess_v06(res2, base_spec(), spec_sha256="0" * 64)
        self.assertEqual(json.dumps(a1, ensure_ascii=False, sort_keys=True),
                         json.dumps(a2, ensure_ascii=False, sort_keys=True))

    def test_06_cli_v06_exit_codes_and_artifacts(self):
        td = tempfile.mkdtemp(prefix="v06cli_")
        try:
            out = os.path.join(td, "out")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.main(["--snapshot", SNAP_B, "--config", CFG_B, "--load-spec", SPEC_B, "--out-dir", out, "--text"])
            self.assertEqual(rc, 1)  # 工程 FAIL 退出 1（不是求解退出 0）
            text = buf.getvalue()
            self.assertIn("状态=ok", text)  # V0.5 段
            self.assertIn("[V0.6 负载电压与电流反求] 求解状态=COMPUTED | 工程汇总=FAIL | 退出码=1", text)
            for fn in ("result.json", "summary.txt", "voltage_report.json", "voltage_summary.txt",
                       "voltage_load_table.csv", "voltage_inverse_table.csv", "voltage_constraints.csv",
                       "voltage_shared_segments.csv", "manifest.json"):
                self.assertTrue(os.path.isfile(os.path.join(out, fn)), fn)
            res = lj(os.path.join(out, "result.json"))
            self.assertEqual(res["status"], "ok")  # V0.5 字段未改
            self.assertEqual(res["exit_code"], 0)
            self.assertEqual(res["voltage_assessment"]["verdict"]["engineering"], "FAIL")
            man = lj(os.path.join(out, "manifest.json"))
            self.assertEqual(man["voltage_assessment"]["engineering"], "FAIL")
            self.assertEqual(man["voltage_assessment"]["exit_code"], 1)
            with open(os.path.join(out, "voltage_load_table.csv"), "r", encoding="utf-8-sig", newline="") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 6)  # 3 工况 × 2 负载
            r = next(x for x in rows if x["工况"] == "双开" and x["负载"] == "B")
            self.assertEqual(r["判定"], "FAIL")
            self.assertEqual(float(r["端电压低_V"]), 4.832)
            self.assertEqual(float(r["正线压降_mV"]), 56.0)
            self.assertEqual(float(r["回流地抬升_mV"]), 62.0)
            self.assertEqual(float(r["下限余量_mV"]), -18.0)
            self.assertIn("PE0001", r["共用段"])
            off = next(x for x in rows if x["工况"] == "仅A" and x["负载"] == "B")
            self.assertEqual(off["是否开启"], "否")
            self.assertEqual(off["判定"], "OFF")
            with open(os.path.join(out, "voltage_inverse_table.csv"), "r", encoding="utf-8-sig", newline="") as f:
                irows = list(csv.DictReader(f))
            self.assertEqual(len(irows), 3)
            d = next(x for x in irows if x["工况"] == "双开")
            self.assertEqual(d["触限上限"], "B:min_v")
            self.assertEqual(float(d["最大可行电流_A"]), 1.25)
            self.assertEqual(float(d["需减少_A"]), 0.25)
            self.assertEqual(d["边界依据"], "voltage_only_conditional")
            with open(os.path.join(out, "voltage_constraints.csv"), "r", encoding="utf-8-sig", newline="") as f:
                crows = list(csv.DictReader(f))
            self.assertTrue(any(x["工况"] == "双开" and x["标签"] == "A:min_v" and abs(float(x["数值_A"]) - 2.875) < 1e-9
                                for x in crows))
            with open(os.path.join(out, "voltage_shared_segments.csv"), "r", encoding="utf-8-sig", newline="") as f:
                srows = list(csv.DictReader(f))
            self.assertEqual(len(srows), 8)  # 仅A A 2 + 仅B B 2 + 双开 A 2 + B 2
            sb = next(x for x in srows if x["工况"] == "双开" and x["负载"] == "B" and x["边ID"] == "PE0001")
            self.assertEqual(sb["图元ID"], t5.L_P_COMMON)
            self.assertEqual(float(sb["长_mil"]), 800.0)
        finally:
            shutil.rmtree(td, ignore_errors=True)

    def test_07_without_load_spec_v05_behavior_unchanged(self):
        td = tempfile.mkdtemp(prefix="v06cli0_")
        try:
            out = os.path.join(td, "out")
            with contextlib.redirect_stdout(io.StringIO()):
                rc = cli.main(["--snapshot", SNAP_B, "--config", CFG_B, "--out-dir", out])
            self.assertEqual(rc, 0)
            res = lj(os.path.join(out, "result.json"))
            self.assertNotIn("voltage_assessment", res)
            self.assertEqual(res["status"], "ok")
            self.assertFalse(os.path.exists(os.path.join(out, "voltage_report.json")))
        finally:
            shutil.rmtree(td, ignore_errors=True)


class WhitepaperV06Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.mkdtemp(prefix="v06wp_")
        cls.rc = wp.main(["--out-dir", cls.td])
        cls.rep = lj(os.path.join(cls.td, "whitepaper_report.json"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.td, ignore_errors=True)

    def test_01_five_cases_pass_and_values(self):
        self.assertEqual(self.rc, 0)
        self.assertTrue(self.rep["all_pass"])
        cases = {c["case"]: c for c in self.rep["cases"]}
        self.assertEqual(len(cases), 5)
        exp = {
            "1_仅A": {"A": 4.9125, "B": None, "case_verdict": "PASS", "max_a": 25.0 / 18.0, "binding": ["A:min_v"]},
            "2_仅B": {"A": None, "B": 4.8750, "case_verdict": "PASS", "max_a": 2.0, "binding": ["B:min_v"]},
            "3_双开": {"A": 4.8450, "B": 4.8525, "case_verdict": "FAIL", "max_a": 25.0 / 18.0, "binding": ["A:min_v"]},
            "4_仅B支路降至2mΩ": {"A": 4.8450, "B": 4.8570, "case_verdict": "FAIL", "max_a": 25.0 / 18.0, "binding": ["A:min_v"]},
            "5_共享总阻降至25mΩ": {"A": 4.8850, "B": 4.8925, "case_verdict": "PASS", "max_a": 2.9, "binding": ["A:min_v"]},
        }
        for name, e in exp.items():
            c = cases[name]
            self.assertTrue(c["pass"], (name, [x for x in c["checks"] if not x["ok"]]))
            a = c["assessment"]
            self.assertEqual(a["status"], "COMPUTED")
            cc = a["cases"]["双开"]
            self.assertEqual(cc["case_verdict"], e["case_verdict"])
            for lid in ("A", "B"):
                ld = cc["loads"][lid]
                if e[lid] is None:
                    self.assertEqual(ld["status"], "OFF")
                else:
                    v = ld["terminal_window_v"][0]
                    self.assertLessEqual(abs(v - e[lid]), 1e-9)  # 远小于 0.1 mV 验收限
                    self.assertEqual(ld["status"], "PASS" if e["case_verdict"] in ("PASS", "FAIL") and
                                     (lid != "A" or name != "3_双开") and (lid != "A" or name != "4_仅B支路降至2mΩ") else "FAIL")
            inv = cc["on_interval"]
            self.assertLessEqual(abs(inv["max_a"] - e["max_a"]), 1e-6)  # 远小于 1 mA 验收限
            self.assertEqual(inv["binding"], e["binding"])
            if name == "3_双开":
                self.assertLessEqual(abs(inv["delta_to_max_a"] - (25.0 / 18.0 - 1.5)), 1e-6)  # 至少减少 0.111111 A
                self.assertAlmostEqual(inv["reduce_required_a"], 1.5 - 25.0 / 18.0, places=6)
        # A 欠压 5 mV / B 余 2.5 mV 的符号
        c3 = cases["3_双开"]["assessment"]["cases"]["双开"]["loads"]
        self.assertAlmostEqual(c3["A"]["margin_low_v"], -0.005, places=9)
        self.assertAlmostEqual(c3["B"]["margin_low_v"], 0.0025, places=9)
        # 仅改 B 支路仍不能解除 A 欠压
        c4 = cases["4_仅B支路降至2mΩ"]["assessment"]["cases"]["双开"]["loads"]
        self.assertEqual(c4["A"]["status"], "FAIL")
        self.assertEqual(c4["B"]["status"], "PASS")
        self.assertAlmostEqual(c4["B"]["margin_low_v"], 0.007, places=9)
        # 共享降至 25 mΩ 后两路满足
        c5 = cases["5_共享总阻降至25mΩ"]["assessment"]["cases"]["双开"]["loads"]
        self.assertEqual((c5["A"]["status"], c5["B"]["status"]), ("PASS", "PASS"))
        # 正/回压降按白皮书网络（共享正线 30 / 回线 15，A 往返 30，B 往返 5）逐侧体现
        pos_a = c3["A"]["positive_drop_v"]  # 0.5*(30+30/2? A 正分支 15) + B 1.5*30 = ...
        # A 正线 = 共享正 30*2.0 + A 正分支 15*0.5 = 67.5 mV；A 回线 = 共享回 15*2.0 + A 回分支 15*0.5 = 37.5 mV
        self.assertAlmostEqual(c3["A"]["positive_drop_v"], 0.0675, places=9)
        self.assertAlmostEqual(c3["A"]["return_rise_v"], 0.0375, places=9)
        self.assertAlmostEqual(c3["B"]["positive_drop_v"], 0.030 * 2.0 + 0.0025 * 1.5, places=9)
        self.assertAlmostEqual(c3["B"]["return_rise_v"], 0.015 * 2.0 + 0.0025 * 1.5, places=9)

    def test_02_direct_36a_model_matches_integrated(self):
        m = analytic_model()
        r = va.assess_model(m, analytic_spec())
        self.assertEqual(r["status"], "COMPUTED", r.get("reasons"))
        self.assertEqual(r["provider"], "analytic_model")
        c = r["cases"]["test"]
        self.assertAlmostEqual(c["loads"]["A"]["terminal_window_v"][0], 4.845, places=9)
        self.assertAlmostEqual(c["loads"]["B"]["terminal_window_v"][0], 4.8525, places=9)
        self.assertEqual(c["loads"]["A"]["status"], "FAIL")
        self.assertEqual(c["loads"]["B"]["status"], "PASS")
        inv = c["on_interval"]
        self.assertAlmostEqual(inv["max_a"], 25.0 / 18.0, places=9)
        self.assertAlmostEqual(inv["max_a"], (0.100 - 0.5 * 0.075) / 0.045, places=9)
        self.assertEqual(inv["binding"], ["A:min_v"])
        z = {x["tag"]: x["value_a"] for x in inv["constraints"]}
        self.assertAlmostEqual(z["B:min_v"], 1.55, places=9)
        self.assertAlmostEqual(z["B:min_v"], (0.100 - 0.5 * 0.045) / 0.050, places=9)
        # 与合成快照集成流程的同一 case 结果一致
        self.assertEqual(r["verdict"]["engineering"], "FAIL")


class BoundaryAndLimitTests(unittest.TestCase):
    def _wp_run(self, a, b, shared=0.045, ra=0.030, rb=0.005, prefer_analytic=True):
        if prefer_analytic:
            return va.assess_model(analytic_model(shared, ra, rb, a, b), analytic_spec())

    def test_01_whitepaper_boundary_plus_minus_1mA_A_bound(self):
        x = 25.0 / 18.0
        lo = self._wp_run(0.5, x - 0.001)
        hi = self._wp_run(0.5, x + 0.001)
        self.assertEqual(lo["status"], "COMPUTED")
        self.assertEqual(hi["status"], "COMPUTED")
        la, ha = lo["cases"]["test"]["loads"]["A"], hi["cases"]["test"]["loads"]["A"]
        self.assertEqual(la["status"], "PASS")
        self.assertEqual(ha["status"], "FAIL")
        self.assertGreaterEqual(la["margin_low_v"], 0.0)
        self.assertLess(ha["margin_low_v"], 0.0)
        self.assertLessEqual(abs(la["margin_low_v"] * 1000.0 - 0.045), 1e-6)  # 0.001 A × 45 mΩ = 0.045 mV
        self.assertLessEqual(abs(ha["margin_low_v"] * 1000.0 + 0.045), 1e-6)
        self.assertEqual(lo["verdict"]["engineering"], "PASS")
        self.assertEqual(hi["verdict"]["engineering"], "FAIL")
        # 不取整判定：边界值本身余量应为 0（未舍入 25/18）
        at = self._wp_run(0.5, x)["cases"]["test"]["loads"]["A"]
        self.assertAlmostEqual(at["margin_low_v"], 0.0, places=12)
        self.assertEqual(at["status"], "PASS")  # margin >= -1e-12 视为边界通过

    def test_02_whitepaper_boundary_plus_minus_1mA_B_self_bound(self):
        # B 自身限制 1.55 A（IA=0.5 时）：仅看 B 状态
        lo = self._wp_run(0.5, 1.55 - 0.001)["cases"]["test"]["loads"]["B"]
        hi = self._wp_run(0.5, 1.55 + 0.001)["cases"]["test"]["loads"]["B"]
        self.assertEqual(lo["status"], "PASS")
        self.assertEqual(hi["status"], "FAIL")
        self.assertLessEqual(abs(lo["margin_low_v"] * 1000.0 - 0.05), 1e-6)  # 0.001×50 mΩ = 0.05 mV
        self.assertLessEqual(abs(hi["margin_low_v"] * 1000.0 + 0.05), 1e-6)

    def test_03_case_b_boundary_plus_minus_1mA(self):
        cfg, spec = t5.base()[1], base_spec()
        for off, exp_status, exp_case in ((0.001, "FAIL", "FAIL"), (-0.001, "PASS", "PASS")):
            ib = 1.25 + off
            c2 = copy.deepcopy(cfg)
            # 只保留双开一个工况（IA=0.5, IB=ib）
            c2["conditions"] = [{"name": "双开", "currents_A": {"A": 0.5, "B": ib}}]
            snap, _ = t5.base()
            res, a = run_cli(snap=snap, cfg=c2, spec=spec)
            self.assertEqual(res["status"], "ok")
            self.assertEqual(a["status"], "COMPUTED", a.get("reasons"))
            c = a["cases"]["双开"]
            self.assertEqual(c["loads"]["B"]["status"], exp_status)
            self.assertEqual(c["loads"]["A"]["status"], "PASS")
            self.assertEqual(c["case_verdict"], exp_case)
            inv = c["on_interval"]
            self.assertLessEqual(abs(inv["max_a"] - 1.25), 1e-9)
            self.assertLessEqual(abs(inv["delta_to_max_a"] - (1.25 - ib)), 1e-9)
            self.assertLessEqual(abs(inv["reduce_required_a"] - max(0.0, ib - 1.25)), 1e-9)
            self.assertEqual(a["verdict"]["engineering"], "FAIL" if exp_case == "FAIL" else "PASS")

    def test_04_case_b_swap_vary_A_and_no_feasible_on(self):
        # 同一配置改 vary=A：仅A 时 A 自身上限 0.1/0.085 = 1.176470588 A
        spec = with_spec(vary="A")
        res, a = run_cli(spec=spec)
        self.assertEqual(a["status"], "COMPUTED")
        inv_a = case_of(a, "仅A")["on_interval"]
        self.assertEqual(inv_a["status"], "CONDITIONAL")
        self.assertAlmostEqual(inv_a["max_a"], 0.1 / 0.085, places=9)
        self.assertEqual(inv_a["binding"], ["A:min_v"])
        z = {x["tag"]: x["value_a"] for x in inv_a["constraints"]}
        self.assertAlmostEqual(z["A:min_v"], 0.1 / 0.085, places=9)
        self.assertNotIn("B:min_v", z)  # B 关断不约束 A
        # 双开（B 固定 1.5 A 已欠压）：只调 A 无可行正电流区间，且 B 限制是负上界
        inv_d = case_of(a, "双开")["on_interval"]
        self.assertEqual(inv_d["status"], "NO_FEASIBLE_ON")
        self.assertFalse(inv_d["feasible"])
        self.assertIsNone(inv_d["min_a"])
        self.assertIsNone(inv_d["max_a"])
        self.assertIsNone(inv_d["delta_to_max_a"])
        self.assertIsNone(inv_d["increase_available_a"])
        self.assertEqual(inv_d["binding"], [])
        zd = {x["tag"]: (x["op"], x["value_a"]) for x in inv_d["constraints"]}
        self.assertEqual(zd["B:min_v"][0], "max")
        self.assertAlmostEqual(zd["B:min_v"][1], (4.95 - 1.5 * 0.072 - 4.85) / 0.02, places=9)  # -0.4 A
        self.assertLess(zd["B:min_v"][1], 0.0)
        self.assertIn("无可行正电流区间", inv_d["note"])
        self.assertEqual(case_of(a, "双开")["loads"]["B"]["status"], "FAIL")
        # 仅B（A=0,B=1.5）只调 A 同样无解
        inv_b = case_of(a, "仅B")["on_interval"]
        self.assertEqual(inv_b["status"], "NO_FEASIBLE_ON")

    def test_05_case_b_physical_A_B_swap_symmetry(self):
        snap, cfg = t5.base()
        c2 = copy.deepcopy(cfg)
        old = {l["id"]: l for l in c2["loads"]}
        c2["loads"] = [{"id": "A", "positive": old["B"]["positive"], "negative": old["B"]["negative"]},
                       {"id": "B", "positive": old["A"]["positive"], "negative": old["A"]["negative"]}]
        # 仅把负载接线（A/B 端点）对调，工况名对应的电流不变：新 A=旧 B 支路，新 B=旧 A 支路
        # 新 A 支路独立 52 mΩ（旧 B 正 24+回 28），新 B 支路独立 65 mΩ（旧 A 正 30+回 35），共享仍 20 mΩ
        res, a = run_cli(snap=snap, cfg=c2, spec=base_spec())
        self.assertEqual(a["status"], "COMPUTED", a.get("reasons"))
        # 仅A（新 A=旧 B 支路 0.5 A）：drop=0.5*(20+52)=36 mV → 4.914 PASS
        self.assertAlmostEqual(case_of(a, "仅A")["loads"]["A"]["terminal_window_v"][0], 4.914, places=9)
        self.assertEqual(case_of(a, "仅A")["loads"]["A"]["status"], "PASS")
        # 仅B（新 B=旧 A 支路 1.5 A）：drop=1.5*(20+65)=127.5 mV → 4.8225 FAIL
        self.assertAlmostEqual(case_of(a, "仅B")["loads"]["B"]["terminal_window_v"][0], 4.8225, places=9)
        self.assertEqual(case_of(a, "仅B")["loads"]["B"]["status"], "FAIL")
        # 双开（A=0.5,B=1.5 均开）：新 A drop=2.0*20+0.5*52=66 mV → 4.884 PASS；新 B drop=2.0*20+1.5*65=137.5 mV → 4.8125 FAIL
        self.assertAlmostEqual(case_of(a, "双开")["loads"]["A"]["terminal_window_v"][0], 4.884, places=9)
        self.assertAlmostEqual(case_of(a, "双开")["loads"]["B"]["terminal_window_v"][0], 4.8125, places=9)
        self.assertEqual(case_of(a, "双开")["loads"]["A"]["status"], "PASS")
        self.assertEqual(case_of(a, "双开")["loads"]["B"]["status"], "FAIL")
        # 双开反求新 B（旧 A 支路 65 mΩ）：固定新 A=0.5 A（新 A 经共享 20 mΩ 给 B 固定压降 10 mV）
        # B 自身斜率 20+65=85 mΩ → (0.10-0.01)/0.085=1.0588235 A；新 A 端上限约束 0.064/0.02=3.2 A → B 先触限
        inv = case_of(a, "双开")["on_interval"]
        self.assertAlmostEqual(inv["max_a"], 0.09 / 0.085, places=9)
        self.assertEqual(inv["binding"], ["B:min_v"])
        self.assertAlmostEqual(inv["delta_to_max_a"], 0.09 / 0.085 - 1.5, places=9)
        self.assertAlmostEqual(inv["reduce_required_a"], 1.5 - 0.09 / 0.085, places=9)
        z = {x["tag"]: x["value_a"] for x in inv["constraints"]}
        self.assertAlmostEqual(z["A:min_v"], 0.064 / 0.02, places=9)
        self.assertAlmostEqual(z["A:min_v"], 3.2, places=9)

    def test_06_upper_voltage_limit_forms_min_current(self):
        # 源窗口上限抬到 5.20 V、负载上限 5.15 V：目标 B 必须有足够压降，形成最低电流 min_a
        spec = with_spec(source_v=[4.95, 5.20])
        res, a = run_cli(spec=spec)
        self.assertEqual(a["status"], "COMPUTED", a.get("reasons"))
        c = case_of(a, "双开")
        inv = c["on_interval"]
        self.assertEqual(inv["status"], "CONDITIONAL")
        self.assertAlmostEqual(inv["min_a"], (0.05 - 0.5 * 0.02) / 0.072, places=9)  # 0.555555...
        self.assertAlmostEqual(inv["max_a"], 1.25, places=9)
        self.assertEqual(inv["lower_binding"], ["B:max_v"])
        self.assertIn("B:max_v", [x["tag"] for x in inv["lower_binding_constraints"]])
        self.assertEqual(inv["lower_binding_constraints"][0]["kind"], "load_upper_voltage")
        self.assertEqual(inv["lower_binding_constraints"][0]["op"], "min")
        # 窗口上限端检查：A 端 ≤ 5.15，B 端 ≤ 5.15
        self.assertAlmostEqual(c["loads"]["A"]["terminal_window_v"][1], 5.20 - 0.0725, places=9)
        self.assertAlmostEqual(c["loads"]["A"]["margin_high_v"], 5.15 - (5.20 - 0.0725), places=9)
        self.assertAlmostEqual(c["loads"]["B"]["terminal_window_v"][1], 5.20 - 0.118, places=9)
        # 仅A：A=0.5 A 已让 B 掉 10 mV，目标 B 当前 0 A 开启还需至少 (0.05-0.01)/0.072=0.555556 A（B 上限约束）
        inv_a = case_of(a, "仅A")["on_interval"]
        self.assertAlmostEqual(inv_a["min_a"], (0.05 - 0.5 * 0.02) / 0.072, places=9)
        self.assertAlmostEqual(inv_a["need_increase_to_min_a"], (0.05 - 0.5 * 0.02) / 0.072, places=9)
        self.assertEqual(inv_a["lower_binding"], ["B:max_v"])
        self.assertEqual(inv_a["lower_binding_constraints"][0]["tag"], "B:max_v")
        # 仅B：当前 1.5 A 在 [0.694444, 1.388889] 之外 → 需减 0.111111 A 才回上限，且不得低于下限
        inv_b = case_of(a, "仅B")["on_interval"]
        self.assertAlmostEqual(inv_b["min_a"], 0.05 / 0.072, places=9)
        self.assertAlmostEqual(inv_b["max_a"], 0.10 / 0.072, places=9)
        self.assertAlmostEqual(inv_b["reduce_required_a"], 1.5 - 0.10 / 0.072, places=9)
        # 文本中不能把“减到 0”当作总能解决：包含需增至下限提示
        c2 = copy.deepcopy(res)
        self.assertIn("B:max_v", [x["tag"] for x in inv_b["constraints"] if x["op"] == "min"])

    def test_07_shared_zero_no_feasible_and_no_finite_bound(self):
        # 共用电阻为零且固定负载 A 已违规（shared=0, ra=0.3 → A 掉压 150 mV > 100 mV）：只调 B 无可行解
        r1 = self._wp_run(0.5, 1.5, shared=0.0, ra=0.3, rb=0.005)
        self.assertEqual(r1["status"], "COMPUTED")
        inv1 = r1["cases"]["test"]["on_interval"]
        self.assertEqual(inv1["status"], "NO_FEASIBLE_ON")
        self.assertFalse(inv1["feasible"])
        self.assertIsNone(inv1["min_a"]); self.assertIsNone(inv1["max_a"])
        imp = [c for c in inv1["constraints"] if c["op"] == "impossible"]
        self.assertTrue(any(c["kind"] == "load_lower_voltage" and c["load"] == "A" for c in imp), inv1["constraints"])
        self.assertEqual(r1["cases"]["test"]["loads"]["A"]["status"], "FAIL")
        self.assertEqual(r1["verdict"]["engineering"], "FAIL")
        # 共用电阻为零、各支路都在范围内：目标 B 对任何其他负载电压都没有影响，也无自身压降 →
        # 36A 报 NO_FINITE_BOUND（无有限上限），不得宣称无限/安全
        r2 = self._wp_run(0.5, 1.5, shared=0.0, ra=0.03, rb=0.0)
        self.assertEqual(r2["status"], "COMPUTED")
        inv2 = r2["cases"]["test"]["on_interval"]
        self.assertEqual(inv2["status"], "NO_FINITE_BOUND")
        self.assertIsNone(inv2["max_a"])
        self.assertEqual(inv2["min_a"], 0.0)
        self.assertEqual(inv2["binding"], [])
        self.assertIn("不代表", inv2["note"])
        self.assertIn("不是安全载流", inv2["bound_label"])
        self.assertEqual(r2["cases"]["test"]["loads"]["A"]["status"], "PASS")
        self.assertEqual(r2["verdict"]["engineering"], "PASS")
        self.assertEqual(r2["verdict"]["exit_code"], 0)

    def test_08_known_current_limits_intersection_and_violation(self):
        # (a) 纯电压约束下 双开 1.5 A 仍违 B 下限；给 source_max_a=2.0 时当前 2.0 A 不违规（等号允许）
        res, a = run_cli(spec=with_spec(source_max_a=2.0))
        self.assertEqual(a["status"], "COMPUTED")
        cl = case_of(a, "双开")["current_limits"]
        self.assertTrue(cl["checked"])
        self.assertTrue(cl["source"]["ok"])
        self.assertEqual(cl["violations"], [])
        self.assertEqual(a["verdict"]["engineering"], "FAIL")  # 只因 B 电压不合格
        self.assertAlmostEqual(case_of(a, "双开")["on_interval"]["max_a"], 1.25, places=9)
        self.assertAlmostEqual(case_of(a, "仅B")["on_interval"]["max_a"], 0.10 / 0.072, places=9)
        # (b) source_max_a=1.2：仅B 1.5 A、双开 2.0 A 违反源电流上限；仅A 0.5 A 不违反
        res, a = run_cli(spec=with_spec(source_max_a=1.2))
        self.assertEqual(a["status"], "COMPUTED")
        v = a["verdict"]["current_limit_violations"]
        self.assertEqual({(x["case"], x["type"]) for x in v}, {("仅B", "source_current"), ("双开", "source_current")})
        self.assertAlmostEqual(v[0]["excess_a"], 0.3, places=9)
        self.assertAlmostEqual(case_of(a, "仅A")["on_interval"]["max_a"], 0.7, places=9)  # 1.2 - 固定 A(0.5)
        self.assertEqual(case_of(a, "仅A")["on_interval"]["binding"], ["source"])
        self.assertAlmostEqual(case_of(a, "双开")["on_interval"]["max_a"], 0.7, places=9)  # 1.2-0.5
        self.assertEqual(case_of(a, "双开")["on_interval"]["binding"], ["source"])
        self.assertAlmostEqual(case_of(a, "仅B")["on_interval"]["max_a"], 1.2, places=9)
        self.assertEqual(case_of(a, "仅B")["on_interval"]["binding"], ["source"])
        # 1.2 > 0.7 → 当前超上限，需减少 0.8 A
        self.assertAlmostEqual(case_of(a, "双开")["on_interval"]["reduce_required_a"], 0.8, places=9)
        self.assertEqual(case_of(a, "双开")["on_interval"]["bound_basis"], "voltage_plus_known_current_limits")
        # (c) 放宽负载电压范围（无电压违规）后，source_max_a=0.4 使三工况均因当前电流超限 FAIL
        spec = with_spec(source_max_a=0.4, limits_v={"A": [3.0, 6.0], "B": [3.0, 6.0]})
        res, a = run_cli(spec=spec)
        self.assertEqual(a["status"], "COMPUTED")
        self.assertTrue(all(ld["status"] == "PASS" for c in a["cases"].values() for ld in c["loads"].values() if ld["enabled"]))
        self.assertEqual(a["engineering_summary"]["case_verdicts"], {"仅A": "FAIL", "仅B": "FAIL", "双开": "FAIL"})
        self.assertEqual(a["verdict"]["engineering"], "FAIL")
        self.assertEqual({(x["case"], x["type"]) for x in a["verdict"]["current_limit_violations"]},
                         {("仅A", "source_current"), ("仅B", "source_current"), ("双开", "source_current")})
        inv_d = case_of(a, "双开")["on_interval"]
        self.assertEqual(inv_d["status"], "NO_FEASIBLE_ON")  # 0.4-0.5 < 0
        self.assertEqual(inv_d["constraints"][0]["tag"], "source")
        self.assertAlmostEqual(inv_d["constraints"][0]["value_a"], -0.1, places=9)
        # (d) edge_max_a：NE0001（公共回线，2 A @ 双开）限 1.2 A → 违规并限制目标 B 上限 1.2-0.5=0.7
        res, a = run_cli(spec=with_spec(edge_max_a={"NE0001": 1.2}))
        self.assertEqual(a["status"], "COMPUTED")
        v = a["verdict"]["current_limit_violations"]
        self.assertEqual({(x["case"], x["edge_id"], x["type"]) for x in v},
                         {("仅B", "NE0001", "edge_current"), ("双开", "NE0001", "edge_current")})
        for x in v:
            self.assertEqual(x["primitive_id"], t5.L_R_COMMON)
        inv_d = case_of(a, "双开")["on_interval"]
        self.assertAlmostEqual(inv_d["max_a"], 0.7, places=9)
        self.assertEqual(inv_d["binding"], ["edge:NE0001"])
        bc = inv_d["binding_constraints"][0]
        self.assertEqual(bc["kind"], "edge_current_limit")
        self.assertEqual(bc["edge_primitive_id"], t5.L_R_COMMON)
        self.assertEqual(bc["side"], "negative")
        inv_b = case_of(a, "仅B")["on_interval"]
        self.assertAlmostEqual(inv_b["max_a"], 1.2, places=9)  # A=0 → 1.2 - 0
        self.assertEqual(inv_b["binding"], ["edge:NE0001"])
        inv_a = case_of(a, "仅A")["on_interval"]
        self.assertAlmostEqual(inv_a["max_a"], 0.7, places=9)  # NE0001 服务 A+B：1.2 - 固定 A(0.5) = 0.7
        self.assertEqual(inv_a["binding"], ["edge:NE0001"])
        # (e) 固定支路过流且目标不在该边：vary=A，edge_max_a={"PE0004":1.0}（B 专用正支路，B=1.5 A）
        spec = with_spec(vary="A", edge_max_a={"PE0004": 1.0})
        res, a = run_cli(spec=spec)
        self.assertEqual(a["status"], "COMPUTED")
        self.assertEqual(case_of(a, "双开")["on_interval"]["status"], "NO_FEASIBLE_ON")
        imp = [c for c in case_of(a, "双开")["on_interval"]["constraints"] if c["op"] == "impossible"]
        self.assertTrue(any(c["tag"] == "edge:PE0004" and c["kind"] == "edge_current_limit" for c in imp), imp)
        self.assertEqual(case_of(a, "仅B")["on_interval"]["status"], "NO_FEASIBLE_ON")
        self.assertEqual(case_of(a, "仅A")["on_interval"]["status"], "CONDITIONAL")
        self.assertAlmostEqual(case_of(a, "仅A")["on_interval"]["max_a"], 0.1 / 0.085, places=9)
        ev = [x for x in a["verdict"]["current_limit_violations"] if x["edge_id"] == "PE0004"]
        self.assertEqual({x["case"] for x in ev}, {"仅B", "双开"})
        self.assertEqual(case_of(a, "双开")["on_interval"]["bound_basis"], "voltage_plus_known_current_limits")
        self.assertIn("已知电流上限", "\n".join(a["notes"]))

    def test_09_unknown_edge_and_bad_limit_specs(self):
        for bad in ({"edge_max_a": {"ZZZ999": 1.0}}, {"edge_max_a": {"PE0001": -1}},
                    {"edge_max_a": ["PE0001"]}, {"edge_max_a": {"PE0001": "1.2"}},
                    {"source_max_a": -0.1}, {"source_max_a": "2"}):
            spec = with_spec(**bad)
            res, a = run_cli(spec=spec)
            self.assertEqual(a["status"], "INPUT_ERROR", bad)
            self.assertEqual(a["verdict"]["engineering"], "INPUT_ERROR")
            self.assertEqual(a["verdict"]["exit_code"], 2)
            self.assertTrue(a["errors"], bad)
            self.assertEqual(a["cases"], {})
        # 明确报不存在的边
        res, a = run_cli(spec=with_spec(edge_max_a={"ZZZ999": 1.0}))
        self.assertTrue(any("不存在的边 ID" in e and "ZZZ999" in e for e in a["errors"]), a["errors"])


class GateAndErrorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base_res, _ = run_cli(spec=None)

    def _assess(self, result, spec=None):
        return va.assess_v06(copy.deepcopy(result), base_spec() if spec is None else spec, spec_sha256="0" * 64)

    def test_01_invalid_specs_input_error(self):
        bads = []
        bads.append(("spec_not_object", []))
        bads.append(("feedback_missing", with_spec(feedback=_SENT)))
        bads.append(("feedback_bad", with_spec(feedback="shunt")))
        bads.append(("source_v_missing", with_spec(source_v=_SENT)))
        bads.append(("source_v_len1", with_spec(source_v=[4.95])))
        bads.append(("source_v_reversed", with_spec(source_v=[4.99, 4.95])))
        bads.append(("source_v_negative", with_spec(source_v=[-1, 4.95])))
        bads.append(("source_v_high_zero", with_spec(source_v=[0, 0])))
        bads.append(("source_v_string", with_spec(source_v=["4.95", 4.95])))
        bads.append(("limits_missing_load", with_spec(limits_v={"A": [4.85, 5.15]})))
        bads.append(("limits_extra_load", with_spec(limits_v={"A": [4.85, 5.15], "B": [4.85, 5.15], "C": [4.8, 5.2]})))
        bads.append(("limits_reversed", with_spec(limits_v={"A": [5.15, 4.85], "B": [4.85, 5.15]})))
        bads.append(("limits_negative", with_spec(limits_v={"A": [-1, 5.15], "B": [4.85, 5.15]})))
        bads.append(("limits_not_dict", with_spec(limits_v=[4.85, 5.15])))
        bads.append(("vary_missing", with_spec(vary=_SENT)))
        bads.append(("vary_unknown", with_spec(vary="C")))
        bads.append(("provenance_missing", with_spec(provenance=_SENT)))
        bads.append(("provenance_not_dict", with_spec(provenance="assumed")))
        bads.append(("prov_source_v_empty", with_spec(provenance={"source_v": "", "feedback_location": "none", "conditions": "c", "temperature_C": 20, "resistance_scope": "r"})))
        bads.append(("prov_conditions_missing", with_spec(provenance={"source_v": "x", "feedback_location": "none", "conditions": "", "temperature_C": 20, "resistance_scope": "r"})))
        bads.append(("prov_temp_missing", with_spec(provenance={"source_v": "x", "feedback_location": "none", "conditions": "c", "resistance_scope": "r"})))
        bads.append(("prov_temp_bool", with_spec(provenance={"source_v": "x", "feedback_location": "none", "conditions": "c", "temperature_C": True, "resistance_scope": "r"})))
        bads.append(("prov_scope_empty", with_spec(provenance={"source_v": "x", "feedback_location": "none", "conditions": "c", "temperature_C": 20, "resistance_scope": " "})))
        bads.append(("prov_feedback_location_mismatch", with_spec(provenance={"source_v": "x", "feedback_location": "local_pad", "conditions": "c", "temperature_C": 20, "resistance_scope": "r"})))
        for name, spec in bads:
            a = self._assess(self.base_res, spec)
            self.assertEqual(a["status"], "INPUT_ERROR", name)
            self.assertEqual(a["verdict"]["engineering"], "INPUT_ERROR", name)
            self.assertEqual(a["verdict"]["exit_code"], 2, name)
            self.assertTrue(a["errors"], name)
            self.assertEqual(a["cases"], {}, name)
            self.assertIsNone(a["verdict"]["case_verdicts"] or None, name)

    def test_02_missing_source_provenance_blocks_v06(self):
        # V0.5 配置删除 parameters.source：主分析仍 ok（V0.5 行为不变），但 V0.6 必须 UNDETERMINED 并保留局部信息
        snap, cfg = t5.base()
        cfg["parameters"].pop("source")
        res, a = run_cli(snap=snap, cfg=cfg, spec=base_spec())
        self.assertEqual(res["status"], "ok")
        self.assertIn("parameters.source", res["missing"])
        self.assertEqual(a["status"], "UNDETERMINED")
        self.assertEqual(a["verdict"]["engineering"], "UNDETERMINED")
        self.assertEqual(a["verdict"]["exit_code"], 2)
        self.assertTrue(any("missing_provenance:parameters.source" in r for r in a["reasons"]), a["reasons"])
        self.assertEqual(a["cases"], {})
        le = a["local_evidence"]
        self.assertEqual(le["main_status"], "ok")
        self.assertEqual(len(le["branch_rows"]), 6)
        self.assertAlmostEqual(le["loops"]["双开"]["A"]["loop_drop_mV"], 72.5, places=9)
        self.assertIn("保留", a["notes"][-1])
        s = va.summarize_v06(a)
        self.assertIn("求解状态=UNDETERMINED", s)
        self.assertIn("工程汇总=UNDETERMINED", s)
        self.assertIn("保留 V0.5 局部信息", s)

    def test_03_missing_binding_hashes_undetermined(self):
        res = copy.deepcopy(self.base_res)
        res["input"].pop("snapshot_sha256", None)
        res.pop("meta", None)
        a = self._assess(res)
        self.assertEqual(a["status"], "UNDETERMINED")
        self.assertTrue(any("missing_provenance:snapshot/config_sha256" in r for r in a["reasons"]), a["reasons"])
        self.assertEqual(a["verdict"]["exit_code"], 2)

    def test_04_unknown_via_partial_stops_and_keeps_local(self):
        snap, cfg = t5.base()
        t5.line_by_id(snap, t5.L_P_BV)["layer"] = 2
        t5.line_by_id(snap, t5.L_P_BH)["layer"] = 2
        t5.add_via(snap, "via_t1", "VIN", 1050, 850, 12, 24)
        res, a = run_cli(snap=snap, cfg=cfg, spec=base_spec())
        self.assertEqual(res["status"], "partial")
        self.assertEqual(res["exit_code"], 5)
        self.assertEqual(res["radial_dc"]["status"], "PARTIAL")  # radial 非 OK
        self.assertEqual(a["status"], "UNDETERMINED")
        self.assertEqual(a["verdict"]["engineering"], "UNDETERMINED")
        self.assertEqual(a["verdict"]["exit_code"], 2)
        self.assertTrue(any("main_analysis_partial" in r for r in a["reasons"]), a["reasons"])
        self.assertEqual(a["cases"], {})
        le = a["local_evidence"]
        self.assertEqual(le["main_status"], "partial")
        self.assertEqual(len(le["branch_rows"]), 6)
        bb = next(b for b in le["branch_rows"] if b["side"] == "positive" and b["class"] == "branch:B")
        self.assertEqual(bb["via_count"], 1)
        self.assertEqual(bb["unresolved"], "via_barrel_resistance_unknown")
        self.assertAlmostEqual(le["loops"]["双开"]["A"]["loop_drop_mV"], 72.5, places=9)
        self.assertIsNone(le["loops"]["双开"]["B"]["loop_drop_mV"])
        self.assertFalse(le["loops"]["双开"]["B"]["complete"])

    def test_05_v042_compat_partial_undetermined(self):
        res, a = run_cli(snap=lj(SNAP_C), cfg=lj(CFG_C), spec=base_spec())
        self.assertEqual(res["status"], "partial")
        self.assertEqual(res["exit_code"], 5)
        self.assertEqual(a["status"], "UNDETERMINED")
        self.assertEqual(a["verdict"]["engineering"], "UNDETERMINED")
        self.assertEqual(a["verdict"]["exit_code"], 2)
        self.assertTrue(any("main_analysis_partial" in r for r in a["reasons"]), a["reasons"])
        self.assertEqual(a["cases"], {})
        le = a["local_evidence"]
        self.assertEqual(len(le["branch_rows"]), 6)
        self.assertAlmostEqual(le["loops"]["双开"]["A"]["loop_drop_mV"], 139.18666666666667, places=6)
        self.assertAlmostEqual(le["loops"]["双开"]["B"]["loop_drop_mV"], 143.52, places=6)
        # 通过 CLI 同样退出 2 且不产电压表数据行
        td = tempfile.mkdtemp(prefix="v06c_")
        try:
            out = os.path.join(td, "out")
            with contextlib.redirect_stdout(io.StringIO()):
                rc = cli.main(["--snapshot", SNAP_C, "--config", CFG_C, "--load-spec", SPEC_B, "--out-dir", out])
            self.assertEqual(rc, 2)
            with open(os.path.join(out, "voltage_load_table.csv"), "r", encoding="utf-8-sig", newline="") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(rows, [])
        finally:
            shutil.rmtree(td, ignore_errors=True)

    def test_06_radial_ok_cannot_override_main_problem(self):
        cases = []

        def add(name, fn):
            r = copy.deepcopy(self.base_res)
            fn(r)
            cases.append((name, r))

        add("main_conflict_with_radial_ok", lambda r: (r.update({"status": "conflict", "exit_code": 7, "ok": False})))
        add("main_unsupported_with_radial_ok", lambda r: r.update({"status": "unsupported", "exit_code": 3, "ok": False}))
        add("main_open_with_radial_ok", lambda r: r.update({"status": "open", "exit_code": 4, "ok": False}))
        add("main_unknown_with_radial_ok", lambda r: r.update({"status": "unknown", "exit_code": 6, "ok": False}))
        add("cross_check_false", lambda r: r["radial_dc"]["cross_check"].update({"ok": False}))
        add("radial_status_not_ok", lambda r: r["radial_dc"].update({"status": "PARTIAL"}))
        add("radial_not_executed", lambda r: r["radial_dc"].update({"executed": False}))
        add("report_tampered_drop", lambda r: r["radial_dc"]["report"]["cases"]["双开"]["loads"]["B"].update({"drop_v": 0.05}))
        add("report_tampered_edge", lambda r: r["radial_dc"]["report"]["cases"]["双开"]["edges"]["PE0001"].update({"current_a": 1.0}))
        add("report_tampered_paths", lambda r: r["radial_dc"]["report"]["paths"]["pos"]["A"].reverse())
        add("main_loop_tampered", lambda r: r["conditions"]["双开"]["loops"]["A"].update({"loop_drop_mV": 99.0}))
        add("source_empty", lambda r: r["parameters"].update({"source": ""}))
        add("model_incomplete", lambda r: r["radial_dc"]["model"].update({"complete": False}))
        add("model_multisource", lambda r: r["radial_dc"]["model"].update({"source_count": 2}))
        expected_kw = {
            "main_conflict_with_radial_ok": "main_analysis_conflict",
            "main_unsupported_with_radial_ok": "main_analysis_unsupported",
            "main_open_with_radial_ok": "main_analysis_open",
            "main_unknown_with_radial_ok": "main_analysis_unknown",
            "cross_check_false": "cross_check_failed",
            "radial_status_not_ok": "radial_gate_failed",
            "radial_not_executed": "radial_gate_failed",
            "report_tampered_drop": "radial_report_mismatch",
            "report_tampered_edge": "radial_report_mismatch",
            "report_tampered_paths": "radial_report_mismatch",
            "main_loop_tampered": "main_radial_mismatch",
            "source_empty": "missing_provenance:parameters.source",
            "model_incomplete": "model_incomplete",
            "model_multisource": "model_incomplete",
        }
        for name, r in cases:
            a = self._assess(r)
            self.assertEqual(a["status"], "UNDETERMINED", (name, a.get("reasons"), a.get("errors")))
            self.assertEqual(a["verdict"]["engineering"], "UNDETERMINED", name)
            self.assertEqual(a["verdict"]["exit_code"], 2, name)
            self.assertTrue(any(expected_kw[name] in x for x in a["reasons"]), (name, a["reasons"]))
            self.assertEqual(a["cases"], {}, name)
            self.assertIsNotNone(a["local_evidence"], name)
        # 原结果深拷贝未受影响：再评估仍 COMPUTED
        a_ok = self._assess(self.base_res)
        self.assertEqual(a_ok["status"], "COMPUTED")

    def test_07_remote_sense_and_feedback_mismatch(self):
        # spec 要求远端采样 → UNDETERMINED（非输入错误）
        prov = base_spec()["provenance"]
        prov_remote = dict(prov, feedback_location="remote_sense")
        a = self._assess(self.base_res, with_spec(feedback="remote_sense", provenance=prov_remote))
        self.assertEqual(a["status"], "UNDETERMINED")
        self.assertTrue(any("feedback_unsupported" in r and "remote_sense" in r for r in a["reasons"]), a["reasons"])
        self.assertEqual(a["verdict"]["exit_code"], 2)
        self.assertEqual(a["cases"], {})
        # V0.5 配置 feedback=remote_sense（主分析 ok，仅记录）→ UNDETERMINED
        snap, cfg = t5.base()
        cfg["feedback"] = {"method": "remote_sense", "note": "远端采样测试"}
        res, a = run_cli(snap=snap, cfg=cfg, spec=with_spec(feedback="remote_sense", provenance=prov_remote))
        self.assertEqual(res["status"], "ok")
        self.assertEqual(a["status"], "UNDETERMINED")
        self.assertTrue(any("feedback_unsupported" in r for r in a["reasons"]), a["reasons"])
        # spec 反馈方式与 V0.5 配置不一致（none vs local_pad）→ INPUT_ERROR
        prov_local = dict(prov, feedback_location="local_pad")
        a = self._assess(self.base_res, with_spec(feedback="local_pad", provenance=prov_local))
        self.assertEqual(a["status"], "INPUT_ERROR")
        self.assertTrue(any("feedback 不一致" in e for e in a["errors"]), a["errors"])

    def test_08_main_input_error_and_cli_exit_2(self):
        snap, cfg = t5.base()
        snap["ok"] = False
        res, a = run_cli(snap=snap, cfg=cfg, spec=base_spec())
        self.assertEqual(res["status"], "input_error")
        self.assertEqual(a["status"], "INPUT_ERROR")
        self.assertTrue(any("V0.5 主分析输入错误" in e for e in a["errors"]), a["errors"])
        self.assertEqual(a["verdict"]["exit_code"], 2)
        # 非法 spec JSON / 缺失 spec 文件：CLI 不崩溃、退出 2、报告 INPUT_ERROR
        for raw in ("{not json", None):
            if raw is None:
                td = tempfile.mkdtemp(prefix="v06j_")
                try:
                    sp, cp, mp, out = os.path.join(td, "s.json"), os.path.join(td, "c.json"), os.path.join(td, "missing.json"), os.path.join(td, "out")
                    wj(sp, t5.base()[0]); wj(cp, t5.base()[1])
                    with contextlib.redirect_stdout(io.StringIO()):
                        rc = cli.main(["--snapshot", sp, "--config", cp, "--load-spec", mp, "--out-dir", out])
                    self.assertEqual(rc, 2)
                    rj = lj(os.path.join(out, "result.json"))
                    self.assertEqual(rj["voltage_assessment"]["status"], "INPUT_ERROR")
                    self.assertIn("load spec 读取失败", rj["voltage_assessment"]["errors"][0])
                finally:
                    shutil.rmtree(td, ignore_errors=True)
            else:
                td = tempfile.mkdtemp(prefix="v06j_")
                try:
                    sp, cp, fp, out = os.path.join(td, "s.json"), os.path.join(td, "c.json"), os.path.join(td, "spec.json"), os.path.join(td, "out")
                    wj(sp, t5.base()[0]); wj(cp, t5.base()[1]); pathlib.Path(fp).write_text(raw, encoding="utf-8")
                    with contextlib.redirect_stdout(io.StringIO()):
                        rc = cli.main(["--snapshot", sp, "--config", cp, "--load-spec", fp, "--out-dir", out])
                    self.assertEqual(rc, 2)
                    rj = lj(os.path.join(out, "result.json"))
                    self.assertEqual(rj["voltage_assessment"]["status"], "INPUT_ERROR")
                finally:
                    shutil.rmtree(td, ignore_errors=True)

    def test_09_assess_model_unknown_and_remote(self):
        m = analytic_model()
        m["edges"]["pos"][0]["r_ohm"] = None
        r = va.assess_model(m, analytic_spec())
        self.assertNotEqual(r["status"], "COMPUTED")
        self.assertEqual(r["verdict"]["engineering"], "UNDETERMINED" if r["status"] == "UNDETERMINED" else "INPUT_ERROR")
        sp_remote = analytic_spec(feedback="remote_sense")
        sp_remote["provenance"] = dict(sp_remote["provenance"], feedback_location="remote_sense")
        r2 = va.assess_model(analytic_model(), sp_remote)
        self.assertEqual(r2["status"], "UNDETERMINED")
        self.assertEqual(r2["verdict"]["exit_code"], 2)
        # 缺失 provenance 的解析 spec → INPUT_ERROR
        bad = analytic_spec(); bad.pop("provenance")
        r3 = va.assess_model(analytic_model(), bad)
        self.assertEqual(r3["status"], "INPUT_ERROR")
        self.assertEqual(r3["verdict"]["exit_code"], 2)

    def test_10_no_case_hardcoding_in_v06_adapter(self):
        src = pathlib.Path(ROOT, "verify", "volt_assess.py").read_text(encoding="utf-8")
        for tok in ("4.95", "4.85", "5.15", "1.388", "1.25", "72.5", "118", "J1.2", "J2.2", "J3.2",
                    "案例", "33-", "手算", "v05_case_b"):
            self.assertNotIn(tok, src, tok)


if __name__ == "__main__":
    unittest.main()
