#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""V0.2 仓库内部回归测试（只用标准库 unittest）。

运行（在仓库根目录）：
    python -m unittest discover -s tests -v
或：
    python tests/test_v02.py

覆盖：
    A 纯函数：反馈分压基准/误差反例、电压预算与走线压降不重复扣、CCM 单点、电感包络角点与
      “不用最大纹波推最高谷值”
    B 设计流程：工况电流汇总（含自动组合与峰值另列）、反馈 12 V 条件点与 9–16 V 不外推保证、
      走线预算、独立电阻比与电流组合（Fraction 独立算期望）、电感限值/缺失/零负载/脉冲跳跃、
      电容核对（耐压、有效容量、缺曲线未定、Table 7-2 未列输出）、超出芯片工作条件
    C 状态组合：PASS / FAIL / UNDETERMINED / NOT_APPLICABLE / 混合(FAIL+未定) / ERROR
    D 输入校验：负值、零电感、布尔冒充数值、NaN、颠倒区间、不合理公差、未知检查项、
      芯片库型号不一致、工况约束越界
    E CLI：摘要文本、--json 机器输出（未舍入）、--point 单点模式、错误退出码与错误 JSON
    F 约束守卫：计算代码内不含验收答案/芯片型号硬编码；芯片库与计算分离且来源字段齐全
"""
import copy
import json
import math
import os
import subprocess
import sys
import tempfile
import unittest
from fractions import Fraction

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VERIFY = os.path.join(ROOT, "verify")
PY = sys.executable
ENV = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
sys.path.insert(0, VERIFY)

import buck  # noqa: E402

EXAMPLES = os.path.join(ROOT, "design", "examples")
REF = os.path.join(EXAMPLES, "tps54302_5v_reference.json")
FB12 = os.path.join(EXAMPLES, "tps54302_5v_feedback_12v.json")
FB1PCT = os.path.join(EXAMPLES, "tps54302_5v_feedback_tol1pct.json")
CCMPT = os.path.join(EXAMPLES, "tps54302_5v_ccm_point.json")


def run_cli(args, cwd=ROOT):
    return subprocess.run([PY, os.path.join("verify", "buck.py")] + list(args),
                          cwd=cwd, env=ENV, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=60)


def load_example(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def read_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def base_design():
    """基准设计：VIN 12–12 V、两路负载、±0.1% 分压、只请求 feedback。"""
    return {
        "schema": "voltreach.buck.design.v1",
        "meta": {"name": "unit-test design"},
        "spec": {
            "input": {"v_min": 12.0, "v_max": 12.0},
            "output": {"v_nominal": 5.0},
            "loads": [
                {"id": "A", "current_a": 0.5, "v_min": 4.85, "v_max": 5.15},
                {"id": "B", "current_a": 1.5, "v_min": 4.85, "v_max": 5.15},
            ],
            "checks": ["feedback"],
        },
        "chip": {"library": "design/chips/tps54302.json", "model": "TPS54302"},
        "passives": {
            "resistors": {
                "r_top": {"value_ohm": 73900.0, "tolerance": 0.001},
                "r_bottom": {"value_ohm": 10000.0, "tolerance": 0.001},
            }
        },
        "cases": [
            {"id": "A_only", "loads": ["A"]},
            {"id": "B_only", "loads": ["B"]},
            {"id": "both", "loads": ["A", "B"]},
        ],
        "sources": [{"item": "unit test", "note": "数学测试输入，不表示推荐备料"}],
    }


def analyze(design):
    return buck.analyze(design, base_dir=ROOT)


def find_item(items, item_id):
    for it in items:
        if it.get("id") == item_id:
            return it
    raise AssertionError(f"item not found: {item_id}")


class TmpDir:
    def __enter__(self):
        self._td = tempfile.TemporaryDirectory(prefix="volt_v02_")
        return self

    def __exit__(self, *exc):
        self._td.cleanup()

    @property
    def path(self):
        return self._td.name

    def write_json(self, name, obj):
        p = os.path.join(self.path, name)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=2)
        return p


# ---------------------------------------------------------------------------
# A 纯函数
# ---------------------------------------------------------------------------
class TestPureFeedback(unittest.TestCase):
    def test_acceptance_0p1pct(self):
        fv = buck.feedback_voltage(0.581, 0.596, 0.611, 73900.0, 10000.0, 0.001, 0.001)
        self.assertAlmostEqual(fv["nominal_v"], 5.000440, delta=1e-9)
        self.assertAlmostEqual(fv["min_v"], 4.866011398601399, delta=1e-9)
        self.assertAlmostEqual(fv["max_v"], 5.135329619619619, delta=1e-9)
        b = buck.voltage_budget(fv["min_v"], fv["max_v"], 4.85, 5.15)
        # 下限余量 = 源端最低 − 要求下限；上限余量 = 允许最高 − 源端最高
        self.assertAlmostEqual(b["lower_margin_v"] * 1000.0, 16.011398601399, delta=1e-6)
        self.assertAlmostEqual(b["upper_margin_v"] * 1000.0, 14.670380380381, delta=1e-6)
        self.assertTrue(b["lower_ok"] and b["upper_ok"])
        self.assertFalse(b["source_range_negative_margin"])
        self.assertIsNone(b["remaining_after_trace_v"])

    def test_counterexample_1pct_both_sides(self):
        fv = buck.feedback_voltage(0.581, 0.596, 0.611, 73900.0, 10000.0, 0.01, 0.01)
        self.assertAlmostEqual(fv["min_v"], 4.789568415841583, delta=1e-9)
        self.assertAlmostEqual(fv["max_v"], 5.21750797979798, delta=1e-9)
        b = buck.voltage_budget(fv["min_v"], fv["max_v"], 4.85, 5.15)
        self.assertLess(b["lower_margin_v"], 0.0)
        self.assertLess(b["upper_margin_v"], 0.0)
        self.assertAlmostEqual(b["lower_margin_v"] * 1000.0, -60.431584158416, delta=1e-6)
        self.assertAlmostEqual(b["upper_margin_v"] * 1000.0, -67.507979797980, delta=1e-6)
        self.assertTrue(b["source_range_negative_margin"])
        self.assertFalse(b["lower_ok"] or b["upper_ok"])

    def test_budget_trace_drop_subtracted_once(self):
        fv = buck.feedback_voltage(0.581, 0.596, 0.611, 73900.0, 10000.0, 0.001, 0.001)
        base = buck.voltage_budget(fv["min_v"], fv["max_v"], 4.85, 5.15)
        with_drop = buck.voltage_budget(fv["min_v"], fv["max_v"], 4.85, 5.15, 0.01)
        # 走线压降只从下限预算里扣一次，不再叠加任何容差项
        self.assertAlmostEqual(with_drop["remaining_after_trace_v"],
                               base["lower_margin_v"] - 0.01, delta=1e-15)
        self.assertAlmostEqual(with_drop["upper_margin_v"], base["upper_margin_v"], delta=0.0)
        self.assertTrue(with_drop["trace_ok"])
        too_big = buck.voltage_budget(fv["min_v"], fv["max_v"], 4.85, 5.15, 0.02)
        self.assertFalse(too_big["trace_ok"])
        self.assertLess(too_big["remaining_after_trace_v"], 0.0)

    def test_bad_arguments_rejected(self):
        with self.assertRaises(buck.BuckInputError) as cm:
            buck.feedback_voltage(0.581, 0.596, 0.611, 73900.0, 10000.0, 0.6, 0.001)
        self.assertEqual(cm.exception.errors[0]["code"], buck.E_TOLERANCE)
        with self.assertRaises(buck.BuckInputError) as cm:
            buck.feedback_voltage(0.581, 0.596, 0.611, 0.0, 10000.0, 0.001, 0.001)
        self.assertEqual(cm.exception.errors[0]["code"], buck.E_NONPOSITIVE)
        with self.assertRaises(buck.BuckInputError) as cm:
            buck.feedback_voltage(True, 0.596, 0.611, 73900.0, 10000.0, 0.001, 0.001)
        self.assertEqual(cm.exception.errors[0]["code"], buck.E_SHAPE)
        with self.assertRaises(buck.BuckInputError) as cm:
            buck.feedback_voltage(0.62, 0.596, 0.611, 73900.0, 10000.0, 0.001, 0.001)
        self.assertEqual(cm.exception.errors[0]["code"], buck.E_RANGE)
        with self.assertRaises(buck.BuckInputError):
            buck.voltage_budget(4.8, 5.2, 5.3, 5.1)  # 要求下限 > 允许最高


class TestPureCcm(unittest.TestCase):
    def test_acceptance_point(self):
        p = buck.ccm_point(16.0, 5.0, 8.0e-6, 290.0e3, 2.0)
        self.assertTrue(p["applicable"])
        self.assertAlmostEqual(p["duty"], 0.3125, delta=1e-12)
        self.assertAlmostEqual(p["delta_il_a"], 1.4816810344827587, delta=1e-9)
        self.assertAlmostEqual(p["il_peak_a"], 2.7408405172413794, delta=1e-9)
        self.assertAlmostEqual(p["il_valley_a"], 1.2591594827586206, delta=1e-9)
        self.assertAlmostEqual(p["il_rms_a"], 2.045225714681754, delta=1e-9)

    def test_zero_load_not_ccm(self):
        p = buck.ccm_point(16.0, 5.0, 8.0e-6, 290.0e3, 0.0)
        self.assertFalse(p["applicable"])
        self.assertEqual(p["applicable_reason"], "zero_load")
        for k in ("duty", "delta_il_a", "il_peak_a", "il_valley_a", "il_rms_a"):
            self.assertIsNone(p[k])

    def test_dcm_boundary_flagged(self):
        p = buck.ccm_point(16.0, 5.0, 8.0e-6, 290.0e3, 0.4)
        self.assertFalse(p["applicable"])
        self.assertEqual(p["applicable_reason"], "dcm_or_boundary")
        self.assertLess(p["il_valley_a"], 0.0)
        # 数值仍给出，用于说明边界
        self.assertAlmostEqual(p["delta_il_a"], 1.4816810344827587, delta=1e-9)

    def test_vin_not_above_vout(self):
        p = buck.ccm_point(5.0, 5.0, 8.0e-6, 290.0e3, 2.0)
        self.assertFalse(p["applicable"])
        self.assertEqual(p["applicable_reason"], "vin_not_above_vout")
        self.assertIsNone(p["delta_il_a"])
        with self.assertRaises(buck.BuckInputError):
            buck.ccm_point(16.0, 5.0, 0.0, 290.0e3, 2.0)  # L = 0 输入错误
        with self.assertRaises(buck.BuckInputError):
            buck.ccm_point(16.0, 5.0, 8.0e-6, 290.0e3, -1.0)


class TestInductorEnvelope(unittest.TestCase):
    def test_corners_and_valley_rule(self):
        env = buck.inductor_envelope(9.0, 16.0, 5.0, 10.0e-6, 0.2, 290.0e3, 510.0e3, 2.0)
        # 最大纹波角：VIN 上限、fSW 下限、L 下限
        cmax = env["corners"]["max_ripple"]
        self.assertEqual((cmax["vin_v"], cmax["fsw_hz"]), (16.0, 290.0e3))
        self.assertAlmostEqual(cmax["inductance_h"], 8.0e-6, delta=1e-15)
        # 最小纹波角：VIN 下限、fSW 上限、L 上限
        cmin = env["corners"]["min_ripple"]
        self.assertEqual((cmin["vin_v"], cmin["fsw_hz"]), (9.0, 510.0e3))
        self.assertAlmostEqual(cmin["inductance_h"], 12.0e-6, delta=1e-15)

        dmax = 5.0 * (16.0 - 5.0) / (16.0 * 8.0e-6 * 290.0e3)
        dmin = 5.0 * (9.0 - 5.0) / (9.0 * 12.0e-6 * 510.0e3)
        self.assertAlmostEqual(env["delta_il_max_a"], dmax, delta=1e-12)
        self.assertAlmostEqual(env["delta_il_min_a"], dmin, delta=1e-12)
        self.assertAlmostEqual(env["il_peak_max_a"], 2.0 + dmax / 2.0, delta=1e-12)
        self.assertAlmostEqual(env["il_valley_min_a"], 2.0 - dmax / 2.0, delta=1e-12)
        # 最高谷值取最小纹波角，不能用最大纹波推：
        self.assertAlmostEqual(env["il_valley_max_a"], 2.0 - dmin / 2.0, delta=1e-12)
        self.assertNotAlmostEqual(env["il_valley_max_a"], 2.0 - dmax / 2.0, delta=1e-3)
        self.assertGreater(env["il_valley_max_a"], env["il_valley_min_a"])
        self.assertAlmostEqual(env["il_rms_max_a"], math.sqrt(4.0 + dmax * dmax / 12.0), delta=1e-12)
        self.assertTrue(env["ccm_all_corners"])

    def test_single_corner_matches_acceptance_point(self):
        env = buck.inductor_envelope(16.0, 16.0, 5.0, 8.0e-6, 0.0, 290.0e3, 290.0e3, 2.0)
        self.assertAlmostEqual(env["delta_il_max_a"], 1.4816810344827587, delta=1e-9)
        self.assertAlmostEqual(env["delta_il_min_a"], 1.4816810344827587, delta=1e-9)
        self.assertAlmostEqual(env["il_peak_max_a"], 2.7408405172413794, delta=1e-9)
        self.assertAlmostEqual(env["il_valley_min_a"], 1.2591594827586206, delta=1e-9)
        self.assertAlmostEqual(env["il_valley_max_a"], 1.2591594827586206, delta=1e-9)

    def test_light_load_not_ccm(self):
        env = buck.inductor_envelope(9.0, 16.0, 5.0, 10.0e-6, 0.2, 290.0e3, 510.0e3, 0.5)
        self.assertFalse(env["ccm_all_corners"])
        self.assertLess(env["il_valley_min_a"], 0.0)


# ---------------------------------------------------------------------------
# B 设计流程
# ---------------------------------------------------------------------------
class TestDesignFlow(unittest.TestCase):
    def test_case_currents_explicit_and_auto(self):
        r = analyze(base_design())
        self.assertEqual([c["sustained_current_a"] for c in r["cases"]], [0.5, 1.5, 2.0])
        self.assertEqual([c["id"] for c in r["cases"]], ["A_only", "B_only", "both"])
        for c in r["cases"]:
            self.assertIsNone(c["peak_current_a"])
        # 省略 cases：自动生成全部非空组合；峰值另列
        d = base_design()
        del d["cases"]
        d["spec"]["loads"][0]["peak_current_a"] = 0.7
        d["spec"]["loads"][1]["peak_current_a"] = 2.2
        r2 = analyze(d)
        self.assertEqual([c["id"] for c in r2["cases"]], ["A", "B", "A+B"])
        self.assertEqual([c["sustained_current_a"] for c in r2["cases"]], [0.5, 1.5, 2.0])
        for got, want in zip([c["peak_current_a"] for c in r2["cases"]], [0.7, 2.2, 2.9]):
            self.assertAlmostEqual(got, want, delta=1e-12)
        # 只有一部分负载给了峰值 → 只看该工况内负载：A 仍可汇总 0.7，含 B 的工况不汇总（不编造）
        d["spec"]["loads"][1].pop("peak_current_a")
        r3 = analyze(d)
        self.assertAlmostEqual(r3["cases"][0]["peak_current_a"], 0.7, delta=1e-12)
        self.assertIsNone(r3["cases"][1]["peak_current_a"])
        self.assertIsNone(r3["cases"][2]["peak_current_a"])

    def test_feedback_12v_acceptance(self):
        r = analyze(base_design())
        self.assertEqual(r["status"], "PASS")
        self.assertEqual(r["exit_code"], 0)
        fb = r["checks"]["feedback"]
        self.assertEqual(fb["status"], "PASS")
        self.assertAlmostEqual(fb["nominal_v"], 5.000440, delta=1e-9)
        self.assertAlmostEqual(fb["min_v"], 4.866011398601399, delta=1e-9)
        self.assertAlmostEqual(fb["max_v"], 5.135329619619619, delta=1e-9)
        self.assertAlmostEqual(fb["lower_margin_mv"], 16.0113986, delta=1e-6)
        self.assertAlmostEqual(fb["upper_margin_mv"], 14.6703804, delta=1e-6)
        self.assertTrue(fb["vfb_condition_covered"])
        tb = fb["trace_budget"]
        self.assertIsNone(tb["actual_trace_drop_v"])
        self.assertIsNone(tb["remaining_after_trace_v"])
        self.assertFalse(tb["participates_in_verdict"])
        self.assertEqual(find_item(fb["items"], "vfb_condition_coverage")["status"], "PASS")
        self.assertEqual(find_item(fb["items"], "lower_margin")["status"], "PASS")
        self.assertEqual(find_item(fb["items"], "upper_margin")["status"], "PASS")

    def test_feedback_numbers_same_but_9_to_16_not_guaranteed(self):
        d = base_design()
        d["spec"]["input"] = {"v_min": 9.0, "v_max": 16.0}
        r = analyze(d)
        fb = r["checks"]["feedback"]
        # 数值仍是 12 V 条件点的数
        self.assertAlmostEqual(fb["min_v"], 4.866011398601399, delta=1e-9)
        self.assertAlmostEqual(fb["max_v"], 5.135329619619619, delta=1e-9)
        self.assertAlmostEqual(fb["lower_margin_mv"], 16.0113986, delta=1e-6)
        # 但 12 V 条件限值不得当作 9–16 V 全范围保证
        self.assertFalse(fb["vfb_condition_covered"])
        self.assertEqual(fb["status"], "UNDETERMINED")
        self.assertEqual(find_item(fb["items"], "vfb_condition_coverage")["status"], "UNDETERMINED")
        self.assertEqual(r["status"], "UNDETERMINED")
        self.assertEqual(r["exit_code"], 2)
        txt = buck.format_summary(r)
        self.assertIn("VIN = 12V", txt)
        self.assertIn("参考外推", txt)
        self.assertIn("不作全范围保证", txt)

    def test_feedback_1pct_fails_both_sides(self):
        d = base_design()
        d["passives"]["resistors"]["r_top"]["tolerance"] = 0.01
        d["passives"]["resistors"]["r_bottom"]["tolerance"] = 0.01
        r = analyze(d)
        fb = r["checks"]["feedback"]
        self.assertAlmostEqual(fb["min_v"], 4.789568415841583, delta=1e-9)
        self.assertAlmostEqual(fb["max_v"], 5.21750797979798, delta=1e-9)
        self.assertLess(fb["lower_margin_v"], 0.0)
        self.assertLess(fb["upper_margin_v"], 0.0)
        self.assertTrue(fb["risk"]["source_lower_risk"])
        self.assertTrue(fb["risk"]["source_upper_risk"])
        self.assertTrue(fb["risk"]["both_sides"])
        self.assertEqual(fb["status"], "FAIL")
        self.assertEqual(r["status"], "FAIL")
        self.assertEqual(r["exit_code"], 1)
        self.assertFalse(r["mixed"])
        self.assertIn("两侧均超出", fb["risk_note"])
        self.assertIn("不能靠加宽", fb["risk_note"])
        txt = buck.format_summary(r)
        self.assertIn("4.789568 ~ 5.217508", txt)
        self.assertIn("-60.432 mV", txt)
        self.assertIn("-67.508 mV", txt)
        self.assertIn("不能靠加宽 PCB 走线解决", txt)

    def test_trace_budget_uses_margin_minus_drop(self):
        d = base_design()
        d["spec"]["trace"] = {"drop_v": 0.005}
        r = analyze(d)
        fb = r["checks"]["feedback"]
        expected = fb["lower_margin_v"] - 0.005
        self.assertAlmostEqual(fb["trace_budget"]["remaining_after_trace_v"], expected, delta=1e-15)
        self.assertAlmostEqual(fb["trace_budget"]["remaining_after_trace_mv"], 11.011398601399, delta=1e-6)
        self.assertEqual(fb["trace_budget"]["status"], "PASS")
        self.assertEqual(fb["status"], "PASS")
        # 压降吃掉全部预算 → 走线项 FAIL，反馈检查 FAIL
        d["spec"]["trace"]["drop_v"] = 0.02
        r2 = analyze(d)
        fb2 = r2["checks"]["feedback"]
        self.assertAlmostEqual(fb2["trace_budget"]["remaining_after_trace_v"],
                               fb2["lower_margin_v"] - 0.02, delta=1e-15)
        self.assertLess(fb2["trace_budget"]["remaining_after_trace_v"], 0.0)
        self.assertEqual(fb2["trace_budget"]["status"], "FAIL")
        self.assertEqual(fb2["status"], "FAIL")
        self.assertIn("走线", fb2["risk_note"])
        self.assertEqual(r2["status"], "FAIL")
        self.assertEqual(r2["exit_code"], 1)
        # 源端误差超标时，加大走线压降不能改变源端两侧的负余量（不重复扣、不混淆）
        d2 = base_design()
        d2["passives"]["resistors"]["r_top"]["tolerance"] = 0.01
        d2["passives"]["resistors"]["r_bottom"]["tolerance"] = 0.01
        d2["spec"]["trace"] = {"drop_v": 0.0}
        fb3 = analyze(d2)["checks"]["feedback"]
        self.assertAlmostEqual(fb3["lower_margin_v"], -0.060431584158416 + 0.0, delta=1e-6)
        self.assertTrue(fb3["risk"]["both_sides"])

    def test_partial_scope_vs_full_scope(self):
        # 只请求 feedback，其它无源器件缺失不影响按请求范围判定
        r = analyze(base_design())
        self.assertEqual(r["status"], "PASS")
        self.assertEqual(r["exit_code"], 0)
        d = base_design()
        del d["spec"]["checks"]          # 默认全部三项
        r2 = analyze(d)
        self.assertEqual(r2["scope"]["requested_checks"], ["feedback", "inductor", "capacitors"])
        self.assertTrue(r2["scope"]["checks_defaulted"])
        self.assertEqual(r2["checks"]["inductor"]["status"], "UNDETERMINED")
        self.assertEqual(r2["checks"]["capacitors"]["status"], "UNDETERMINED")
        # 整机缺资料不作达标结论
        self.assertEqual(r2["status"], "UNDETERMINED")
        self.assertEqual(r2["exit_code"], 2)
        fields = [m["field"] for m in r2["missing_data"]]
        self.assertIn("passives.inductor", fields)
        self.assertIn("passives.input_capacitors", fields)

    def test_independent_resistor_ratio_and_currents(self):
        # 独立组合：R_top 48.7 kΩ / R_bottom 10 kΩ，各 ±0.5%；Vout 3.5 V 窗口 3.3–3.7 V；负载 0.8 A + 1.2 A
        d = base_design()
        d["spec"]["output"]["v_nominal"] = 3.5
        d["spec"]["loads"] = [
            {"id": "C", "current_a": 0.8, "v_min": 3.3, "v_max": 3.7},
            {"id": "D", "current_a": 1.2, "v_min": 3.3, "v_max": 3.7},
        ]
        d["passives"]["resistors"] = {
            "r_top": {"value_ohm": 48700.0, "tolerance": 0.005},
            "r_bottom": {"value_ohm": 10000.0, "tolerance": 0.005},
        }
        d["cases"] = [
            {"id": "C_only", "loads": ["C"]},
            {"id": "D_only", "loads": ["D"]},
            {"id": "both", "loads": ["C", "D"]},
        ]
        # 用 Fraction 独立算期望值（不走引擎的浮点运算）
        tol = Fraction(1, 200)
        rtop = Fraction(48700)
        rbot = Fraction(10000)
        vfb_min, vfb_typ, vfb_max = Fraction("0.581"), Fraction("0.596"), Fraction("0.611")
        ratio_typ = rtop / rbot
        ratio_min = (rtop * (1 - tol)) / (rbot * (1 + tol))
        ratio_max = (rtop * (1 + tol)) / (rbot * (1 - tol))
        nominal = float(vfb_typ * (1 + ratio_typ))
        vmin = float(vfb_min * (1 + ratio_min))
        vmax = float(vfb_max * (1 + ratio_max))
        self.assertAlmostEqual(nominal, 3.49852, delta=1e-12)
        r = analyze(d)
        self.assertEqual([c["sustained_current_a"] for c in r["cases"]], [0.8, 1.2, 2.0])
        fb = r["checks"]["feedback"]
        self.assertAlmostEqual(fb["nominal_v"], nominal, delta=1e-9)
        self.assertAlmostEqual(fb["min_v"], vmin, delta=1e-9)
        self.assertAlmostEqual(fb["max_v"], vmax, delta=1e-9)
        self.assertAlmostEqual(fb["lower_margin_v"], vmin - 3.3, delta=1e-9)
        self.assertAlmostEqual(fb["upper_margin_v"], 3.7 - vmax, delta=1e-9)
        self.assertGreater(fb["lower_margin_v"], 0.0)
        self.assertGreater(fb["upper_margin_v"], 0.0)
        self.assertEqual(fb["status"], "PASS")
        self.assertEqual(r["status"], "PASS")

    def test_reference_example_statuses(self):
        r = buck.analyze_file(REF)
        self.assertEqual(r["status"], "UNDETERMINED")
        self.assertEqual(r["exit_code"], 2)
        # V0.2.1：输入 10 µF 标称不满足严格大于 10 µF 的陶瓷去耦建议（FAIL），
        # 与其它未定项并存 → 混合（UNDETERMINED、退出 2、mixed=True、已知 FAIL 保留）
        self.assertTrue(r["mixed"])
        self.assertTrue(r["known_fail"])
        # 反馈：数值在窗口内（12 V 条件点数值），但 9–16 V 未覆盖 → 未定
        fb = r["checks"]["feedback"]
        self.assertEqual(fb["status"], "UNDETERMINED")
        self.assertAlmostEqual(fb["nominal_v"], 5.000440, delta=1e-9)
        self.assertAlmostEqual(fb["min_v"], 4.866011398601399, delta=1e-9)
        self.assertAlmostEqual(fb["max_v"], 5.135329619619619, delta=1e-9)
        self.assertFalse(fb["vfb_condition_covered"])
        tb = fb["trace_budget"]
        self.assertAlmostEqual(tb["remaining_after_trace_mv"], 6.011398601399, delta=1e-6)
        self.assertEqual(tb["status"], "PASS")
        # 电感：A_only 不满足 CCM → NOT_APPLICABLE；B_only 与 both 通过
        ind = r["checks"]["inductor"]
        st = {c["case_id"]: c["status"] for c in ind["cases"]}
        self.assertEqual(st, {"A_only": "NOT_APPLICABLE", "B_only": "PASS", "both": "PASS"})
        self.assertEqual(ind["status"], "UNDETERMINED")
        a = [c for c in ind["cases"] if c["case_id"] == "A_only"][0]
        self.assertAlmostEqual(a["il_valley_min_a"], 0.5 - 1.4816810344827587 / 2.0, delta=1e-9)
        self.assertLess(a["il_valley_min_a"], 0.0)
        both = [c for c in ind["cases"] if c["case_id"] == "both"][0]
        self.assertAlmostEqual(both["delta_il_max_a"], 1.4816810344827587, delta=1e-9)
        self.assertAlmostEqual(both["il_peak_max_a"], 2.7408405172413794, delta=1e-9)
        self.assertAlmostEqual(both["il_valley_min_a"], 1.2591594827586206, delta=1e-9)
        self.assertAlmostEqual(both["il_valley_max_a"], 2.0 - 0.36310820624546114 / 2.0, delta=1e-9)
        # 电容：输入耐压（ΔVIN=0.4 Vpp → 16.2 V 上界）通过；输入 10 µF 不满足陶瓷去耦 >10 µF；
        # 输出耐压因 9–16 V 未覆盖 VFB=12 V 条件只做标称初筛 → 未定；输出有效容量缺数据 → 未定
        cap = r["checks"]["capacitors"]
        self.assertEqual(cap["status"], "UNDETERMINED")
        cacheck = {it["id"]: it["status"] for it in cap["items"]}
        self.assertEqual(cacheck, {
            "input_voltage_rating": "PASS",
            "input_effective_capacitance": "FAIL",
            "output_voltage_rating": "UNDETERMINED",
            "output_recommended_capacitance": "UNDETERMINED",
        })
        self.assertTrue(cap["mixed"])
        self.assertIn("recommendation_failures", r)
        self.assertTrue(any("input_effective_capacitance" in x for x in r["recommendation_failures"]))
        fields = [m["field"] for m in r["missing_data"]]
        self.assertIn("passives.input_capacitors[0].effective_capacitance_f", fields)
        self.assertIn("passives.output_capacitors[0].effective_capacitance_f", fields)

    def test_ccm_point_example_and_point_mode(self):
        r = buck.analyze_file(CCMPT)
        self.assertEqual(r["status"], "PASS")
        self.assertEqual(r["exit_code"], 0)
        c = r["checks"]["inductor"]["cases"][0]
        self.assertEqual(c["status"], "PASS")
        self.assertAlmostEqual(c["delta_il_max_a"], 1.4816810344827587, delta=1e-9)
        self.assertAlmostEqual(c["il_peak_max_a"], 2.7408405172413794, delta=1e-9)
        self.assertAlmostEqual(c["il_valley_min_a"], 1.2591594827586206, delta=1e-9)
        self.assertAlmostEqual(c["il_valley_max_a"], 1.2591594827586206, delta=1e-9)
        self.assertAlmostEqual(c["il_rms_max_a"], 2.045225714681754, delta=1e-9)
        self.assertAlmostEqual(c["duty"]["min"], 0.3125, delta=1e-12)
        # --point 单点模式给出同一组数
        with TmpDir() as td:
            out = os.path.join(td.path, "pt.json")
            p = run_cli(["--point", "--vin", "16", "--vout", "5", "--l", "8e-6",
                         "--fs", "290e3", "--iout", "2", "--json", out, "--quiet"])
            self.assertEqual(p.returncode, 0, p.stderr)
            j = read_json(out)
            self.assertTrue(j["applicable"])
            res = j["result"]
            self.assertAlmostEqual(res["delta_il_a"], 1.4816810344827587, delta=1e-9)
            self.assertAlmostEqual(res["il_peak_a"], 2.7408405172413794, delta=1e-9)
            self.assertAlmostEqual(res["il_valley_a"], 1.2591594827586206, delta=1e-9)
            # 零负载：不套用 CCM，退出 2
            p0 = run_cli(["--point", "--vin", "16", "--vout", "5", "--l", "8e-6",
                          "--fs", "290e3", "--iout", "0"])
            self.assertEqual(p0.returncode, 2)
            self.assertIn("不适用", p0.stdout)
            self.assertIn("零负载", p0.stdout)
            # 非数值参数
            pbad = run_cli(["--point", "--vin", "abc", "--vout", "5", "--l", "8e-6",
                            "--fs", "290e3", "--iout", "2"])
            self.assertEqual(pbad.returncode, 2)
            self.assertIn("ERROR [B11]", pbad.stderr)


class TestInductorChecks(unittest.TestCase):
    def _ind_design(self, loads, cases, ind, input_v=(9.0, 16.0)):
        d = base_design()
        d["spec"]["input"] = {"v_min": input_v[0], "v_max": input_v[1]}
        d["spec"]["loads"] = loads
        d["spec"]["checks"] = ["inductor"]
        d["passives"] = {"inductor": ind}
        d["cases"] = cases
        return d

    def test_zero_load_not_applicable(self):
        loads = [
            {"id": "Z", "current_a": 0.0, "v_min": 4.85, "v_max": 5.15},
            {"id": "B", "current_a": 1.5, "v_min": 4.85, "v_max": 5.15},
        ]
        ind = {"value_h": 8.0e-6, "tolerance": 0.0, "saturation_current_a": 4.0, "temp_rise_current_a": 3.0}
        d = self._ind_design(loads, [{"id": "Z_only", "loads": ["Z"]}], ind)
        r = analyze(d)
        c = r["checks"]["inductor"]["cases"][0]
        self.assertEqual(c["status"], "NOT_APPLICABLE")
        self.assertIn("零负载", c["note"])
        self.assertNotIn("corners", c)
        self.assertEqual(r["checks"]["inductor"]["status"], "NOT_APPLICABLE")
        self.assertEqual(r["status"], "UNDETERMINED")
        self.assertEqual(r["exit_code"], 2)
        self.assertIn("零负载", buck.format_summary(r))
        # 零负载 + 满载混合：满载 PASS、零负载 NOT_APPLICABLE → 检查项 UNDETERMINED
        d2 = self._ind_design(loads, [{"id": "Z_only", "loads": ["Z"]}, {"id": "B_only", "loads": ["B"]}], ind)
        r2 = analyze(d2)
        st = {c["case_id"]: c["status"] for c in r2["checks"]["inductor"]["cases"]}
        self.assertEqual(st, {"Z_only": "NOT_APPLICABLE", "B_only": "PASS"})
        self.assertEqual(r2["checks"]["inductor"]["status"], "UNDETERMINED")
        self.assertEqual(r2["status"], "UNDETERMINED")
        self.assertEqual(r2["exit_code"], 2)

    def test_saturation_fail(self):
        loads = [{"id": "B", "current_a": 2.0, "v_min": 4.85, "v_max": 5.15}]
        ind = {"value_h": 10.0e-6, "tolerance": 0.2, "saturation_current_a": 2.0, "temp_rise_current_a": 4.2}
        d = self._ind_design(loads, [{"id": "B_only", "loads": ["B"]}], ind)
        r = analyze(d)
        c = r["checks"]["inductor"]["cases"][0]
        self.assertEqual(c["status"], "FAIL")
        it = find_item(c["items"], "inductor_saturation")
        self.assertEqual(it["status"], "FAIL")
        self.assertLess(it["margin_a"], 0.0)
        self.assertEqual(find_item(c["items"], "inductor_temp_rise")["status"], "PASS")
        self.assertEqual(find_item(c["items"], "chip_high_side_peak_limit")["status"], "PASS")
        self.assertEqual(find_item(c["items"], "chip_low_side_valley_limit")["status"], "PASS")
        self.assertEqual(r["status"], "FAIL")
        self.assertEqual(r["exit_code"], 1)
        self.assertTrue(any("inductor_saturation" in f for f in r["known_failures"]))

    def test_temp_rise_fail(self):
        loads = [{"id": "B", "current_a": 2.0, "v_min": 4.85, "v_max": 5.15}]
        ind = {"value_h": 10.0e-6, "tolerance": 0.2, "saturation_current_a": 4.5, "temp_rise_current_a": 1.5}
        d = self._ind_design(loads, [{"id": "B_only", "loads": ["B"]}], ind)
        c = analyze(d)["checks"]["inductor"]["cases"][0]
        self.assertEqual(c["status"], "FAIL")
        self.assertEqual(find_item(c["items"], "inductor_temp_rise")["status"], "FAIL")
        self.assertEqual(find_item(c["items"], "inductor_saturation")["status"], "PASS")

    def test_missing_sat_and_temp_ratings_undetermined(self):
        loads = [{"id": "B", "current_a": 2.0, "v_min": 4.85, "v_max": 5.15}]
        ind = {"value_h": 10.0e-6, "tolerance": 0.2}
        d = self._ind_design(loads, [{"id": "B_only", "loads": ["B"]}], ind)
        r = analyze(d)
        c = r["checks"]["inductor"]["cases"][0]
        self.assertEqual(c["status"], "UNDETERMINED")
        self.assertEqual(find_item(c["items"], "inductor_saturation")["status"], "UNDETERMINED")
        self.assertEqual(find_item(c["items"], "inductor_temp_rise")["status"], "UNDETERMINED")
        self.assertEqual(find_item(c["items"], "chip_high_side_peak_limit")["status"], "PASS")
        fields = [m["field"] for m in r["missing_data"]]
        self.assertIn("passives.inductor.saturation_current_a", fields)
        self.assertIn("passives.inductor.temp_rise_current_a", fields)
        self.assertEqual(r["status"], "UNDETERMINED")

    def test_high_side_limit_fail_isolated(self):
        # Iout 3.5 A、L 2 µH：峰值 6.46 A > 4.0 A（高侧最小保证限值），但最高谷值 2.59 A < 3.1 A
        loads = [{"id": "C", "current_a": 3.5, "v_min": 4.85, "v_max": 5.15}]
        ind = {"value_h": 2.5e-6, "tolerance": 0.0, "saturation_current_a": 10.0, "temp_rise_current_a": 10.0}
        d = self._ind_design(loads, [{"id": "C_only", "loads": ["C"]}], ind)
        c = analyze(d)["checks"]["inductor"]["cases"][0]
        items = {it["id"]: it["status"] for it in c["items"]}
        self.assertTrue(c.get("ccm_all_corners"))
        self.assertLess(c["il_valley_min_a"], c["il_valley_max_a"])
        self.assertTrue(c["il_peak_max_a"] > 4.0 > c["il_valley_max_a"])
        self.assertEqual(items["chip_high_side_peak_limit"], "FAIL")
        self.assertEqual(items["chip_low_side_valley_limit"], "PASS")
        self.assertEqual(c["status"], "FAIL")

    def test_low_side_valley_limit_fail(self):
        # Iout 3.5 A（两路合计），谷值最高 = 3.5 − ΔIL_min/2 > 3.1 A → 低侧限流条件不满足
        loads = [
            {"id": "A", "current_a": 1.0, "v_min": 4.85, "v_max": 5.15},
            {"id": "B", "current_a": 2.5, "v_min": 4.85, "v_max": 5.15},
        ]
        ind = {"value_h": 10.0e-6, "tolerance": 0.2, "saturation_current_a": 10.0, "temp_rise_current_a": 10.0}
        d = self._ind_design(loads, [{"id": "both", "loads": ["A", "B"]}], ind)
        c = analyze(d)["checks"]["inductor"]["cases"][0]
        it = find_item(c["items"], "chip_low_side_valley_limit")
        self.assertEqual(it["status"], "FAIL")
        self.assertAlmostEqual(it["value_a"], 3.5 - 0.36310820624546114 / 2.0, delta=1e-9)
        self.assertIn("最小纹波角", it["note"])
        self.assertEqual(c["status"], "FAIL")

    def test_pulse_skip_advisory_undetermined(self):
        # 0.4 A、L 30 µH：谷值 > 0（CCM），但峰值最小 < I(SKIP) 典型 0.5 A → 提示未定
        loads = [{"id": "L", "current_a": 0.4, "v_min": 4.85, "v_max": 5.15}]
        ind = {"value_h": 30.0e-6, "tolerance": 0.0, "saturation_current_a": 5.0, "temp_rise_current_a": 5.0}
        d = self._ind_design(loads, [{"id": "L_only", "loads": ["L"]}], ind)
        c = analyze(d)["checks"]["inductor"]["cases"][0]
        self.assertTrue(c["ccm_all_corners"])
        ps = find_item(c["items"], "pulse_skip_advisory")
        self.assertEqual(ps["status"], "UNDETERMINED")
        self.assertLess(ps["value_a"], 0.5)
        self.assertEqual(c["status"], "UNDETERMINED")

    def test_case_pin_vin_and_fsw(self):
        loads = [{"id": "B", "current_a": 2.0, "v_min": 4.85, "v_max": 5.15}]
        ind = {"value_h": 8.0e-6, "tolerance": 0.0, "saturation_current_a": 4.0, "temp_rise_current_a": 3.0}
        d = self._ind_design(loads, [{"id": "pt", "loads": ["B"], "vin_v": 16.0, "fsw_hz": 290000.0}], ind)
        r = analyze(d)
        c = r["checks"]["inductor"]["cases"][0]
        self.assertEqual(c["vin_range_v"], [16.0, 16.0])
        self.assertEqual(c["fsw_range_hz"], [290000.0, 290000.0])
        self.assertAlmostEqual(c["delta_il_max_a"], 1.4816810344827587, delta=1e-9)
        self.assertEqual(r["status"], "PASS")


class TestCapacitors(unittest.TestCase):
    def _std_res(self):
        return {"r_top": {"value_ohm": 73900.0, "tolerance": 0.001},
                "r_bottom": {"value_ohm": 10000.0, "tolerance": 0.001}}

    def _cap_design(self, in_caps, out_caps, vout=5.0, input_v=(9.0, 16.0),
                    resistors=None, delta_vin_pp_v=None):
        d = base_design()
        inp = {"v_min": input_v[0], "v_max": input_v[1]}
        if delta_vin_pp_v is not None:
            inp["delta_vin_pp_v"] = delta_vin_pp_v
        d["spec"]["input"] = inp
        d["spec"]["output"]["v_nominal"] = vout
        d["spec"]["checks"] = ["capacitors"]
        d["passives"] = {"input_capacitors": in_caps, "output_capacitors": out_caps}
        if resistors is not None:
            d["passives"]["resistors"] = resistors
        return d

    def test_missing_caps_undetermined(self):
        d = self._cap_design([], [])
        r = analyze(d)
        self.assertEqual(r["checks"]["capacitors"]["status"], "UNDETERMINED")
        self.assertEqual(r["status"], "UNDETERMINED")
        self.assertEqual(r["exit_code"], 2)

    def test_rating_equal_or_lower_fails(self):
        # 耐压必须“大于”最大输入电压 / 输出电压：等于也 FAIL
        # V0.2.1：输入去耦建议要求确认陶瓷介质，故显式声明 dielectric=ceramic
        in_caps = [{"capacitance_f": 2.2e-5, "voltage_rating_v": 16.0, "effective_capacitance_f": 1.5e-5,
                    "dielectric": "ceramic"}]
        out_caps = [{"capacitance_f": 2.2e-5, "voltage_rating_v": 5.0, "count": 2,
                     "effective_capacitance_f": 2.2e-5, "dielectric": "ceramic"}]
        r = analyze(self._cap_design(in_caps, out_caps))
        cap = r["checks"]["capacitors"]
        self.assertEqual(find_item(cap["items"], "input_voltage_rating")["status"], "FAIL")
        self.assertEqual(find_item(cap["items"], "output_voltage_rating")["status"], "FAIL")
        self.assertEqual(cap["status"], "FAIL")
        self.assertEqual(r["status"], "FAIL")
        self.assertEqual(r["exit_code"], 1)

    def test_effective_capacitance_insufficient_fails(self):
        # 标称够但有效容量不足：输入 6 µF < 10 µF；输出 2×15 µF = 30 µF < 44 µF
        # V0.2.1：给定 12 V 覆盖 VFB 条件并提供分压电阻与 ΔVIN=0.4 Vpp，使耐压项均可确定
        in_caps = [{"capacitance_f": 1.0e-5, "voltage_rating_v": 35.0, "effective_capacitance_f": 6.0e-6,
                    "dielectric": "ceramic"}]
        out_caps = [{"capacitance_f": 2.2e-5, "voltage_rating_v": 25.0, "count": 2,
                     "effective_capacitance_f": 1.5e-5, "dielectric": "ceramic"}]
        r = analyze(self._cap_design(in_caps, out_caps, input_v=(12.0, 12.0),
                                     resistors=self._std_res(), delta_vin_pp_v=0.4))
        cap = r["checks"]["capacitors"]
        it_in = find_item(cap["items"], "input_effective_capacitance")
        it_out = find_item(cap["items"], "output_recommended_capacitance")
        self.assertEqual(it_in["status"], "FAIL")
        self.assertEqual(it_out["status"], "FAIL")
        self.assertAlmostEqual(it_in["value_f"], 6.0e-6, delta=1e-15)
        self.assertAlmostEqual(it_out["value_f"], 3.0e-5, delta=1e-15)
        self.assertAlmostEqual(it_out["limit_f"], 4.4e-5, delta=1e-15)
        self.assertIn("µF", it_in["note"])
        self.assertEqual(cap["status"], "FAIL")
        self.assertEqual(it_in["limit_kind"], "reference_recommendation")
        self.assertEqual(it_out["limit_kind"], "reference_recommendation")

    def test_effective_capacitance_sufficient_passes(self):
        # V0.2.1：陶瓷介质需显式确认；12 V 覆盖 VFB 条件 + 分压电阻 + ΔVIN=0.4 Vpp
        in_caps = [{"capacitance_f": 1.0e-5, "voltage_rating_v": 35.0, "count": 2,
                    "effective_capacitance_f": 6.0e-6, "dielectric": "ceramic"}]  # 有效合计 12 µF > 10 µF
        out_caps = [{"capacitance_f": 2.2e-5, "voltage_rating_v": 25.0, "count": 2,
                     "effective_capacitance_f": 2.2e-5, "dielectric": "ceramic"}]  # 有效合计 44 µF ≥ 44 µF
        r = analyze(self._cap_design(in_caps, out_caps, input_v=(12.0, 12.0),
                                     resistors=self._std_res(), delta_vin_pp_v=0.4))
        cap = r["checks"]["capacitors"]
        self.assertEqual(cap["status"], "PASS")
        self.assertEqual(find_item(cap["items"], "input_effective_capacitance")["status"], "PASS")
        self.assertEqual(find_item(cap["items"], "output_recommended_capacitance")["status"], "PASS")
        self.assertEqual(r["status"], "PASS")
        self.assertEqual(r["exit_code"], 0)

    def test_nominal_below_recommendation_fails_even_without_curve(self):
        # 标称已低于推荐值：即使没有有效容量曲线也能确定为 FAIL（不需要虚构降额）
        in_caps = [{"capacitance_f": 4.7e-6, "voltage_rating_v": 35.0}]
        out_caps = [{"capacitance_f": 1.0e-5, "voltage_rating_v": 25.0, "count": 2}]
        r = analyze(self._cap_design(in_caps, out_caps))
        cap = r["checks"]["capacitors"]
        it_in = find_item(cap["items"], "input_effective_capacitance")
        it_out = find_item(cap["items"], "output_recommended_capacitance")
        self.assertEqual(it_in["status"], "FAIL")
        self.assertEqual(it_out["status"], "FAIL")
        self.assertIn("有效容量", it_in["note"])
        self.assertIn("有效容量", it_out["note"])
        # 没有曲线也不虚构降额比例：未给出任何具体百分比降额
        self.assertNotIn("%", it_in["note"] + it_out["note"])

    def test_output_value_not_in_table_undetermined(self):
        # 4.2 V 输出不在手册 Table 7-2（1.8/2.5/3.3/5/12 V）→ 推荐 COUT 未定，不推定
        # V0.2.1：输入改 22 µF/15 µF 陶瓷（> 10 µF），并给 12 V 覆盖、分压电阻与 ΔVIN 使其余项可确定
        in_caps = [{"capacitance_f": 2.2e-5, "voltage_rating_v": 35.0, "effective_capacitance_f": 1.5e-5,
                    "dielectric": "ceramic"}]
        out_caps = [{"capacitance_f": 4.7e-5, "voltage_rating_v": 25.0, "effective_capacitance_f": 4.7e-5,
                     "dielectric": "ceramic"}]
        r = analyze(self._cap_design(in_caps, out_caps, vout=4.2, input_v=(12.0, 12.0),
                                     resistors=self._std_res(), delta_vin_pp_v=0.4))
        cap = r["checks"]["capacitors"]
        self.assertEqual(find_item(cap["items"], "input_effective_capacitance")["status"], "PASS")
        self.assertEqual(find_item(cap["items"], "output_voltage_rating")["status"], "PASS")
        it = find_item(cap["items"], "output_recommended_capacitance")
        self.assertEqual(it["status"], "UNDETERMINED")
        self.assertIn("Table 7-2", it["note"])
        self.assertEqual(cap["status"], "UNDETERMINED")
        self.assertEqual(r["status"], "UNDETERMINED")


class TestOperatingConditions(unittest.TestCase):
    def test_input_beyond_recommended_range_fails(self):
        # 29 V：超过推荐上限 28 V（未超过绝对最大 30 V）
        # V0.2.1：输出电容耐压需 VFB 条件覆盖才能确定，29 V 输入下电容项只能未定；
        # 为单验“源端工况 FAIL 且纯 FAIL 退出 1”，改用可确定的 inductor 检查项
        d = base_design()
        d["spec"]["input"] = {"v_min": 29.0, "v_max": 29.0}
        d["spec"]["checks"] = ["inductor"]
        d["passives"] = {"inductor": {"value_h": 1.0e-5, "tolerance": 0.2,
                                      "saturation_current_a": 4.5, "temp_rise_current_a": 4.2}}
        d["cases"] = [{"id": "both", "loads": ["A", "B"]}]
        r = analyze(d)
        op = r["checks"]["operating_conditions"]
        self.assertEqual(op["status"], "FAIL")
        self.assertEqual(find_item(op["items"], "input_voltage_range")["status"], "FAIL")
        self.assertIn("推荐工作条件", find_item(op["items"], "input_voltage_range")["note"])
        self.assertNotIn("绝对最大", find_item(op["items"], "input_voltage_range")["note"])
        self.assertEqual(r["checks"]["inductor"]["status"], "PASS")
        self.assertEqual(r["status"], "FAIL")
        self.assertEqual(r["exit_code"], 1)

    def test_input_beyond_absolute_max_fails(self):
        d = base_design()
        d["spec"]["input"] = {"v_min": 30.0, "v_max": 31.0}
        d["spec"]["checks"] = ["capacitors"]
        d["passives"] = {}
        r = analyze(d)
        it = find_item(r["checks"]["operating_conditions"]["items"], "input_voltage_range")
        self.assertEqual(it["status"], "FAIL")
        self.assertIn("绝对最大", it["note"])
        # 同时拓扑余量也存在（31 V > 5 V → PASS）；电容缺资料 → 混合
        self.assertTrue(r["mixed"])
        self.assertEqual(r["status"], "UNDETERMINED")
        self.assertEqual(r["exit_code"], 2)
        self.assertIn("checks.operating_conditions.items", " ".join(r["known_failures"]))

    def test_input_below_recommended_min_fails(self):
        d = base_design()
        d["spec"]["input"] = {"v_min": 4.0, "v_max": 4.2}
        r = analyze(d)
        op = r["checks"]["operating_conditions"]
        self.assertEqual(find_item(op["items"], "input_voltage_range")["status"], "FAIL")
        # 输入下限 4.0 V 不高于输出 5.0 V：拓扑余量也 FAIL
        self.assertEqual(find_item(op["items"], "topology_headroom")["status"], "FAIL")
        self.assertIn("Buck", find_item(op["items"], "topology_headroom")["note"])
        # 工况 4.0–4.2 V 不覆盖 VFB 的 12 V 条件 → feedback 未定，与已 FAIL 的源端工况混合
        self.assertEqual(r["status"], "UNDETERMINED")
        self.assertTrue(r["mixed"])
        self.assertEqual(r["exit_code"], 2)
        self.assertTrue(r["known_fail"])
        self.assertEqual(r["checks"]["feedback"]["status"], "UNDETERMINED")

    def test_vin_not_above_vout_makes_inductor_not_applicable(self):
        d = base_design()
        d["spec"]["input"] = {"v_min": 4.8, "v_max": 16.0}
        d["spec"]["checks"] = ["inductor"]
        d["passives"] = {"inductor": {"value_h": 10.0e-6, "tolerance": 0.2,
                                      "saturation_current_a": 4.5, "temp_rise_current_a": 4.2}}
        d["cases"] = [{"id": "A_only", "loads": ["A"]}]
        r = analyze(d)
        self.assertEqual(r["checks"]["operating_conditions"]["status"], "FAIL")
        self.assertEqual(r["checks"]["inductor"]["cases"][0]["status"], "NOT_APPLICABLE")
        # 工况仅覆盖 A（0.5 A，谷值 < 0 → NOT_APPLICABLE）→ 混合（FAIL 保留）
        self.assertEqual(r["status"], "UNDETERMINED")
        self.assertTrue(r["mixed"])
        self.assertEqual(r["exit_code"], 2)


# ---------------------------------------------------------------------------
# C 状态组合 + D 输入校验
# ---------------------------------------------------------------------------
class TestStatesAndValidation(unittest.TestCase):
    def test_mixed_fail_plus_undetermined_keeps_known_fail(self):
        d = base_design()
        d["passives"]["resistors"]["r_top"]["tolerance"] = 0.01
        d["passives"]["resistors"]["r_bottom"]["tolerance"] = 0.01
        del d["spec"]["checks"]           # 默认三项：feedback FAIL，inductor / capacitors 缺资料 UNDETERMINED
        r = analyze(d)
        self.assertEqual(r["checks"]["feedback"]["status"], "FAIL")
        self.assertEqual(r["checks"]["inductor"]["status"], "UNDETERMINED")
        self.assertEqual(r["checks"]["capacitors"]["status"], "UNDETERMINED")
        self.assertEqual(r["status"], "UNDETERMINED")
        self.assertEqual(r["exit_code"], 2)
        self.assertTrue(r["mixed"])
        self.assertTrue(r["known_fail"])
        self.assertTrue(any(f.startswith("checks.feedback") for f in r["known_failures"]))
        txt = buck.format_summary(r)
        self.assertIn("混合结果", txt)
        self.assertIn("已知 FAIL", txt)
        self.assertIn("checks.feedback", txt)

    def test_pure_fail_only_exit_1(self):
        d = base_design()
        d["passives"]["resistors"]["r_top"]["tolerance"] = 0.01
        d["passives"]["resistors"]["r_bottom"]["tolerance"] = 0.01
        r = analyze(d)
        self.assertEqual(r["status"], "FAIL")
        self.assertEqual(r["exit_code"], 1)
        self.assertFalse(r["mixed"])
        self.assertTrue(r["known_fail"])

    def test_input_errors_codes(self):
        def first_error(mutator):
            d = base_design()
            mutator(d)
            with self.assertRaises(buck.BuckInputError) as cm:
                analyze(d)
            return cm.exception.errors[0]

        # L = 0 → B06 输入错误
        def m_l0(d):
            d["spec"]["checks"] = ["inductor"]
            d["passives"]["inductor"] = {"value_h": 0.0, "tolerance": 0.2}
        e = first_error(m_l0)
        self.assertEqual((e["code"], e["field"]), ("B06", "passives.inductor.value_h"))

        # 负电流 → B05
        e = first_error(lambda d: d["spec"]["loads"][0].__setitem__("current_a", -0.1))
        self.assertEqual(e["code"], "B05")
        self.assertIn("spec.loads[0].current_a", e["field"])

        # 布尔冒充数值 → B03
        e = first_error(lambda d: d["spec"]["loads"][0].__setitem__("current_a", True))
        self.assertEqual(e["code"], "B03")

        # 非有限数 NaN → B04
        e = first_error(lambda d: d["spec"]["loads"][0].__setitem__("v_min", float("nan")))
        self.assertEqual(e["code"], "B04")

        # 区间颠倒 → B07
        e = first_error(lambda d: d["spec"].__setitem__("input", {"v_min": 16.0, "v_max": 9.0}))
        self.assertEqual(e["code"], "B07")
        e = first_error(lambda d: d["spec"]["loads"][0].__setitem__("v_min", 5.2))
        self.assertEqual(e["code"], "B07")
        e = first_error(lambda d: d["passives"]["resistors"]["r_top"].__setitem__("value_ohm", -1.0))
        self.assertEqual(e["code"], "B05")

        # 不合理公差 → B08
        e = first_error(lambda d: d["passives"]["resistors"]["r_top"].__setitem__("tolerance", 0.9))
        self.assertEqual(e["code"], "B08")
        e = first_error(lambda d: d["passives"]["resistors"]["r_top"].__setitem__("tolerance", -0.01))
        self.assertEqual(e["code"], "B08")
        e = first_error(lambda d: d["passives"]["resistors"]["r_top"].__setitem__("tolerance", 0.6))
        self.assertEqual(e["code"], "B08")

        # 未知检查项 → B02
        e = first_error(lambda d: d["spec"].__setitem__("checks", ["feedback", "thermal"]))
        self.assertEqual(e["code"], "B02")

        # 芯片库型号不一致 → B09
        e = first_error(lambda d: d["chip"].__setitem__("model", "TPS54302X"))
        self.assertEqual(e["code"], "B09")

        # 工况固定 vin 超出规格范围 → B10
        e = first_error(lambda d: d["cases"][0].__setitem__("vin_v", 20.0))
        self.assertEqual(e["code"], "B10")

        # 工况固定 fsw 超出芯片手册范围 → B10
        e = first_error(lambda d: d["cases"][0].__setitem__("fsw_hz", 600000.0))
        self.assertEqual(e["code"], "B10")

        # 峰值 < 持续电流 → B07
        e = first_error(lambda d: d["spec"]["loads"][0].__setitem__("peak_current_a", 0.2))
        self.assertEqual(e["code"], "B07")

        # 电容有效容量 > 标称上限 → B02 数据矛盾
        def m_cap(d):
            d["spec"]["checks"] = ["capacitors"]
            d["passives"] = {"input_capacitors": [{"capacitance_f": 1.0e-5, "voltage_rating_v": 35.0,
                                                    "effective_capacitance_f": 1.1e-5}]}
        e = first_error(m_cap)
        self.assertEqual(e["code"], "B02")

        # 未知负载引用 → B02
        e = first_error(lambda d: d["cases"][0].__setitem__("loads", ["Q"]))
        self.assertEqual(e["code"], "B02")

        # 非 JSON 对象 / schema 错误
        with self.assertRaises(buck.BuckInputError) as cm:
            analyze([])
        self.assertEqual(cm.exception.errors[0]["code"], "B02")
        d = base_design()
        d["schema"] = "something-else"
        with self.assertRaises(buck.BuckInputError) as cm:
            analyze(d)
        self.assertEqual(cm.exception.errors[0]["code"], "B02")

    def test_multi_errors_collected(self):
        d = base_design()
        d["spec"]["loads"][0]["current_a"] = -1.0
        d["spec"]["loads"][1]["v_min"] = float("inf")
        with self.assertRaises(buck.BuckInputError) as cm:
            analyze(d)
        codes = {e["code"] for e in cm.exception.errors}
        self.assertIn("B05", codes)
        self.assertIn("B04", codes)


# ---------------------------------------------------------------------------
# E CLI 与文件级校验
# ---------------------------------------------------------------------------
class TestCli(unittest.TestCase):
    def test_feedback_example_cli_and_summary(self):
        with TmpDir() as td:
            out = os.path.join(td.path, "res.json")
            p = run_cli(["design/examples/tps54302_5v_feedback_12v.json", "--json", out])
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn("标称 5.000440 V", p.stdout)
            self.assertIn("4.866011 ~ 5.135330 V", p.stdout)
            self.assertIn("下限余量 +16.011 mV", p.stdout)
            self.assertIn("上限余量 +14.670 mV", p.stdout)
            self.assertIn("PASS（退出码 0）", p.stdout)
            j = read_json(out)
            self.assertEqual(j["schema"], "voltreach.buck.result.v1")
            self.assertEqual(j["status"], "PASS")
            self.assertEqual(j["exit_code"], 0)
            fb = j["checks"]["feedback"]
            # 机器 JSON 保留未舍入值
            self.assertAlmostEqual(fb["min_v"], 4.866011398601399, delta=1e-12)
            self.assertAlmostEqual(fb["max_v"], 5.135329619619619, delta=1e-12)
            self.assertAlmostEqual(fb["nominal_v"], 5.000440, delta=1e-12)
            self.assertEqual(j["chip"]["document"]["doc_number"], "SLVSDG6C")

    def test_tol1pct_example_cli(self):
        p = run_cli(["design/examples/tps54302_5v_feedback_tol1pct.json"])
        self.assertEqual(p.returncode, 1)
        self.assertIn("FAIL（退出码 1）", p.stdout)
        self.assertIn("两侧均超出", p.stdout)
        self.assertIn("-60.432 mV", p.stdout)
        self.assertIn("-67.508 mV", p.stdout)

    def test_reference_example_cli_json(self):
        with TmpDir() as td:
            out = os.path.join(td.path, "ref.json")
            p = run_cli(["design/examples/tps54302_5v_reference.json", "--json", out, "--quiet"])
            self.assertEqual(p.returncode, 2)
            self.assertEqual(p.stdout.strip(), "")
            j = read_json(out)
            self.assertEqual(j["status"], "UNDETERMINED")
            self.assertTrue(j["mixed"])
            self.assertEqual([c["sustained_current_a"] for c in j["cases"]], [0.5, 1.5, 2.0])
            self.assertEqual(j["checks"]["inductor"]["cases"][0]["status"], "NOT_APPLICABLE")

    def test_error_exit_codes_and_error_json(self):
        with TmpDir() as td:
            # L = 0 的输入错误
            d = base_design()
            d["spec"]["checks"] = ["inductor"]
            d["passives"]["inductor"] = {"value_h": 0.0, "tolerance": 0.2}
            path = td.write_json("l0.json", d)
            out = os.path.join(td.path, "err.json")
            p = run_cli([path, "--json", out])
            self.assertEqual(p.returncode, 2)
            self.assertEqual(p.stdout.strip(), "")
            self.assertIn("ERROR [B06]", p.stderr)
            self.assertIn("passives.inductor.value_h", p.stderr)
            self.assertIn("建议：", p.stderr)
            j = read_json(out)
            self.assertEqual(j["status"], "ERROR")
            self.assertEqual(j["exit_code"], 2)
            self.assertEqual(j["errors"][0]["code"], "B06")

            # JSON 文件中写 NaN 字面量 → B04
            raw = os.path.join(td.path, "nan.json")
            with open(raw, "w", encoding="utf-8") as f:
                f.write(json.dumps(base_design()).replace('"current_a": 0.5', '"current_a": NaN', 1))
            p2 = run_cli([raw])
            self.assertEqual(p2.returncode, 2)
            self.assertIn("ERROR [B04]", p2.stderr)

            # 文件不存在 → B01
            p3 = run_cli([os.path.join(td.path, "nope.json")])
            self.assertEqual(p3.returncode, 2)
            self.assertIn("ERROR [B01]", p3.stderr)

            # 损坏 JSON → B01
            bad = os.path.join(td.path, "bad.json")
            with open(bad, "w", encoding="utf-8") as f:
                f.write("{not json")
            p4 = run_cli([bad])
            self.assertEqual(p4.returncode, 2)
            self.assertIn("ERROR [B01]", p4.stderr)

    def test_help_and_usage_errors(self):
        p = run_cli(["--help"])
        self.assertEqual(p.returncode, 0)
        self.assertIn("用法", p.stdout)
        p2 = run_cli([])
        self.assertEqual(p2.returncode, 2)
        p3 = run_cli(["a.json", "--unknown"])
        self.assertEqual(p3.returncode, 2)
        self.assertIn("ERROR [B11]", p3.stderr)
        p4 = run_cli(["--point", "--vin", "16"])
        self.assertEqual(p4.returncode, 2)
        self.assertIn("ERROR [B11]", p4.stderr)

    def test_chip_library_independent_from_examples_dir(self):
        # 设计文件放在临时目录、chip.library 用仓库相对路径时也能解析（按仓库根回退）
        with TmpDir() as td:
            d = base_design()
            path = td.write_json("d.json", d)
            p = run_cli([path, "--quiet"])
            self.assertEqual(p.returncode, 0, p.stderr)


class TestChipLibraryAndGuards(unittest.TestCase):
    def test_chip_library_source_metadata(self):
        lib = buck.load_chip_library(os.path.join(ROOT, "design", "chips", "tps54302.json"),
                                     model="TPS54302")
        doc = lib["document"]
        self.assertEqual(doc["doc_number"], "SLVSDG6C")
        self.assertIn("2026", doc["revision"])
        self.assertEqual(doc["url"], "https://www.ti.com/lit/ds/symlink/tps54302.pdf")
        p = lib["parameters"]
        self.assertEqual((p["vfb"]["min"], p["vfb"]["typ"], p["vfb"]["max"]), (0.581, 0.596, 0.611))
        self.assertEqual(p["vfb"]["page"], 5)
        self.assertEqual(p["vfb"]["test_conditions"]["vin_v"], 12.0)
        self.assertEqual(p["vfb"]["test_conditions"]["applies_over_vin_range_v"], [12.0, 12.0])
        self.assertEqual((p["vin_recommended"]["min"], p["vin_recommended"]["max"]), (4.5, 28.0))
        self.assertEqual((p["fsw_hz"]["min"], p["fsw_hz"]["typ"], p["fsw_hz"]["max"]),
                         (290000.0, 400000.0, 510000.0))
        self.assertEqual((p["ilimit_high_peak_a"]["min"], p["ilimit_high_peak_a"]["typ"],
                          p["ilimit_high_peak_a"]["max"]), (4.0, 5.0, 6.0))
        self.assertEqual((p["ilimit_low_valley_a"]["min"], p["ilimit_low_valley_a"]["typ"],
                          p["ilimit_low_valley_a"]["max"]), (3.1, 4.0, 5.5))
        self.assertEqual(p["pulse_skip_peak_threshold_a"]["typ"], 0.5)
        self.assertIsNone(p["pulse_skip_peak_threshold_a"]["min"])
        self.assertIsNone(p["pulse_skip_peak_threshold_a"]["max"])
        rec = lib["application_recommendations"]
        self.assertEqual(rec["input_decoupling"]["ceramic_min_farad"], 1.0e-5)
        self.assertEqual(rec["input_decoupling"]["page"], 15)
        rows = {r["vout_v"]: r for r in rec["output_table"]["rows"]}
        self.assertEqual(rows[5.0]["cout_f"], 44.0e-6)
        self.assertEqual(rows[5.0]["inductance_h"], 10.0e-6)
        self.assertEqual(rows[5.0]["r_top_ohm"], 100000.0)
        self.assertEqual(rows[5.0]["r_bottom_ohm"], 13300.0)
        self.assertEqual(len(rows), 5)

    def test_chip_validation_rejects_bad_library(self):
        lib = buck.load_chip_library(os.path.join(ROOT, "design", "chips", "tps54302.json"))
        bad = copy.deepcopy(lib)
        bad["schema"] = "wrong"
        with self.assertRaises(buck.BuckInputError) as cm:
            buck.validate_chip(bad)
        self.assertEqual(cm.exception.errors[0]["code"], "B09")
        bad = copy.deepcopy(lib)
        del bad["parameters"]["vfb"]["max"]
        with self.assertRaises(buck.BuckInputError) as cm:
            buck.validate_chip(bad)
        self.assertEqual(cm.exception.errors[0]["code"], "B09")
        bad = copy.deepcopy(lib)
        bad["parameters"]["vfb"]["test_conditions"].pop("applies_over_vin_range_v")
        with self.assertRaises(buck.BuckInputError) as cm:
            buck.validate_chip(bad)
        self.assertEqual(cm.exception.errors[0]["code"], "B09")

    def test_engine_has_no_hardcoded_answers_or_chip_numbers(self):
        with open(os.path.join(VERIFY, "buck.py"), encoding="utf-8") as f:
            src = f.read()
        for literal in ("0.581", "0.596", "0.611", "73900", "290000", "510000", "4.866", "5.135",
                        "1.481", "2.740", "1.259", "TPS54302", "54302", "SLVSDG6C"):
            self.assertNotIn(literal, src, f"verify/buck.py 不应硬编码 {literal!r}")

    def test_result_json_serializable_unrounded(self):
        r = analyze(base_design())
        json.dumps(r, allow_nan=False)
        fb = r["checks"]["feedback"]
        # 不带任何舍入（不出现 5.0004 之类的截断）
        self.assertEqual(fb["nominal_v"], 5.00044)
        self.assertNotEqual(fb["min_v"], 4.866011)
        self.assertEqual(r["unit_system"].split("；")[0].strip(), "SI (V, A, ohm, F, H, Hz)")


if __name__ == "__main__":
    unittest.main(verbosity=2)
