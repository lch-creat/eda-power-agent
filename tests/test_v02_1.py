#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""V0.2.1 补修回归测试（只用标准库 unittest）。

运行（在仓库根目录）：
    python -m unittest discover -s tests -v
    python tests/test_v02_1.py

覆盖 16 号验收单 A–E 及新增变参数测试：
  A 额定连续输出电流与保护限流阈值分开：2.99 / 3.00 / 3.01 A 边界、两路互斥不相加、
    缺资料不默认合格、纯数学函数允许超额定试算
  B 电容工作电压正确节点：输出电容用可证实的源端最高电压（5.135330 V vs 5.1 V）；
    输入电容直流上限与含纹波峰值（12 V + 0.4 Vpp → 12.2 V vs 12.1 V 耐压，已给实际峰值不重复叠加，
    纹波未知只做直流初筛并注明完整峰值未验证）
  C 原厂建议严格大于 10 µF、区分陶瓷与其他介质、未确认介质不判达标；
    Table 7-2 为项目筛查策略（reference_recommendation），与器件额定超限（device_rating）分开
  D 同一模块内 FAIL+未定保留混合（UNDETERMINED、退出 2、mixed=true、已知 FAIL 证据保留）；纯 FAIL 仍退出 1
  E 外推不写入确定失败：输入范围完全不含 12 V 时负余量仅作风险提示；
    范围包含 12 V 时可保留该点证据，其余未覆盖范围仍单列未定
"""
import copy
import json
import math
import os
import random
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VERIFY = os.path.join(ROOT, "verify")
EXAMPLES = os.path.join(ROOT, "design", "examples")
CHIP = os.path.join(ROOT, "design", "chips", "tps54302.json")
sys.path.insert(0, VERIFY)

import buck  # noqa: E402


def read_json_file(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def find_item(items, item_id, case_id=None):
    for it in items:
        if it.get("id") == item_id and (case_id is None or it.get("case_id") == case_id):
            return it
    raise AssertionError(f"item not found: {item_id} / {case_id}")


def design(vin=(12.0, 12.0), loads=None, cases=None, checks=("feedback",),
           resistors=True, in_caps=None, out_caps=None, inductor=None,
           delta=None, peak=None, trace=None, chip_library=None):
    if loads is None:
        loads = [{"id": "A", "current_a": 0.5, "v_min": 4.85, "v_max": 5.15},
                 {"id": "B", "current_a": 1.5, "v_min": 4.85, "v_max": 5.15}]
    spec = {
        "input": {"v_min": vin[0], "v_max": vin[1]},
        "output": {"v_nominal": 5.0},
        "loads": loads,
        "checks": list(checks),
    }
    if delta is not None:
        spec["input"]["delta_vin_pp_v"] = delta
    if peak is not None:
        spec["input"]["vin_peak_v"] = peak
    if trace is not None:
        spec["trace"] = {"drop_v": trace}
    pas = {}
    if resistors is True:
        pas["resistors"] = {"r_top": {"value_ohm": 73900.0, "tolerance": 0.001},
                            "r_bottom": {"value_ohm": 10000.0, "tolerance": 0.001}}
    elif isinstance(resistors, dict):
        pas["resistors"] = resistors
    if in_caps is not None:
        pas["input_capacitors"] = in_caps
    if out_caps is not None:
        pas["output_capacitors"] = out_caps
    if inductor is not None:
        pas["inductor"] = inductor
    return {
        "schema": "voltreach.buck.design.v1",
        "meta": {"name": "v0.2.1 test"},
        "spec": spec,
        "chip": {"library": chip_library or CHIP, "model": "TPS54302"},
        "passives": pas,
        "cases": cases or [{"id": "both", "loads": ["A", "B"]}],
        "sources": [{"item": "V0.2.1 unit test"}],
    }


def analyze(d):
    return buck.analyze(d, base_dir=ROOT)


def good_in_caps(eff=15e-6, rating=35.0, dielectric="ceramic"):
    return [{"capacitance_f": 22e-6, "voltage_rating_v": rating,
             "effective_capacitance_f": eff, "dielectric": dielectric}]


def good_out_caps(eff=30e-6, rating=25.0, dielectric="ceramic"):
    return [{"capacitance_f": 47e-6, "voltage_rating_v": rating, "count": 2,
             "effective_capacitance_f": eff, "dielectric": dielectric}]


def good_inductor():
    return {"value_h": 1.0e-5, "tolerance": 0.2,
            "saturation_current_a": 4.5, "temp_rise_current_a": 4.2}


# ---------------------------------------------------------------------------
# A 额定连续输出电流与保护限流阈值分开
# ---------------------------------------------------------------------------
class TestContinuousOutputCurrent(unittest.TestCase):
    def _single(self, current):
        loads = [{"id": "A", "current_a": current, "v_min": 4.85, "v_max": 5.15}]
        return analyze(design(loads=loads, cases=[{"id": "A_only", "loads": ["A"]}],
                              checks=["feedback"]))

    def test_boundary_2p99_pass(self):
        r = self._single(2.99)
        it = find_item(r["checks"]["operating_conditions"]["items"], "continuous_output_current")
        self.assertEqual(it["status"], "PASS")
        self.assertAlmostEqual(it["value_a"], 2.99, delta=1e-12)
        self.assertAlmostEqual(it["limit_a"], 3.0, delta=1e-12)
        self.assertAlmostEqual(it["margin_a"], 0.01, delta=1e-9)
        self.assertEqual(it["case_id"], "A_only")
        self.assertIn("不代表已通过温升", it["note"])
        self.assertEqual(r["status"], "PASS")
        self.assertEqual(r["exit_code"], 0)

    def test_boundary_3p00_pass_zero_margin(self):
        # V0.2.2（18 单 B）：3.00 A 等于额定上限，按 ≤ 判为 PASS（零余量边界），
        # 不标为超出芯片能力；提示已达额定上限、热设计待验证。
        r = self._single(3.0)
        it = find_item(r["checks"]["operating_conditions"]["items"], "continuous_output_current")
        self.assertEqual(it["status"], "PASS")
        self.assertAlmostEqual(it["value_a"], 3.0, delta=1e-12)
        self.assertAlmostEqual(it["limit_a"], 3.0, delta=1e-12)
        self.assertAlmostEqual(it["margin_a"], 0.0, delta=1e-12)
        self.assertIn("已达额定上限", it["note"])
        self.assertIn("零余量", it["note"])
        self.assertIn("热设计待验证", it["note"])
        self.assertEqual(r["status"], "PASS")
        self.assertEqual(r["exit_code"], 0)

    def test_boundary_3p01_fail(self):
        r = self._single(3.01)
        it = find_item(r["checks"]["operating_conditions"]["items"], "continuous_output_current")
        self.assertEqual(it["status"], "FAIL")
        self.assertLess(it["margin_a"], 0.0)
        self.assertEqual(r["status"], "FAIL")
        self.assertEqual(r["exit_code"], 1)

    def test_two_loads_summed_and_reported(self):
        loads = [{"id": "A", "current_a": 0.5, "v_min": 4.85, "v_max": 5.15},
                 {"id": "B", "current_a": 2.7, "v_min": 4.85, "v_max": 5.15}]
        r = analyze(design(loads=loads, cases=[{"id": "AB", "loads": ["A", "B"]}],
                           checks=["feedback"]))
        op = r["checks"]["operating_conditions"]
        self.assertEqual(op["status"], "FAIL")
        it = find_item(op["items"], "continuous_output_current", "AB")
        self.assertEqual(it["status"], "FAIL")
        self.assertAlmostEqual(it["value_a"], 3.2, delta=1e-12)
        self.assertAlmostEqual(it["limit_a"], 3.0, delta=1e-12)
        self.assertIn("工况 AB", it["note"])
        self.assertTrue(any("continuous_output_current" in x for x in r["known_failures"]))
        self.assertNotEqual(r["exit_code"], 0)

    def test_mutually_exclusive_loads_not_summed(self):
        loads = [{"id": "A", "current_a": 2.0, "v_min": 4.85, "v_max": 5.15},
                 {"id": "B", "current_a": 2.0, "v_min": 4.85, "v_max": 5.15}]
        # 两路互斥（不同时工作）：各工况 2.0 A < 3 A → 不能相加成 4 A
        r = analyze(design(loads=loads, checks=["feedback"],
                           cases=[{"id": "A_only", "loads": ["A"]},
                                  {"id": "B_only", "loads": ["B"]}]))
        op = r["checks"]["operating_conditions"]
        self.assertEqual(op["status"], "PASS")
        for cid in ("A_only", "B_only"):
            it = find_item(op["items"], "continuous_output_current", cid)
            self.assertEqual(it["status"], "PASS")
            self.assertAlmostEqual(it["value_a"], 2.0, delta=1e-12)
        self.assertEqual(r["status"], "PASS")
        # 若增加两路同时工作的工况，则该工况 4 A ≥ 3 A → FAIL
        r2 = analyze(design(loads=loads, checks=["feedback"],
                            cases=[{"id": "A_only", "loads": ["A"]},
                                   {"id": "B_only", "loads": ["B"]},
                                   {"id": "AB", "loads": ["A", "B"]}]))
        op2 = r2["checks"]["operating_conditions"]
        self.assertEqual(op2["status"], "FAIL")
        it_ab = find_item(op2["items"], "continuous_output_current", "AB")
        self.assertEqual(it_ab["status"], "FAIL")
        self.assertAlmostEqual(it_ab["value_a"], 4.0, delta=1e-12)

    def test_missing_continuous_rating_not_default_pass(self):
        lib = read_json_file(CHIP)
        del lib["parameters"]["iout_continuous_a"]
        with tempfile.TemporaryDirectory(prefix="volt_v021_") as td:
            lib_path = Path(td) / "chip_no_iout.json"
            lib_path.write_text(json.dumps(lib, ensure_ascii=False), encoding="utf-8")
            loads = [{"id": "A", "current_a": 0.5, "v_min": 4.85, "v_max": 5.15}]
            r = analyze(design(loads=loads, cases=[{"id": "A_only", "loads": ["A"]}],
                               checks=["feedback"], chip_library=str(lib_path)))
        op = r["checks"]["operating_conditions"]
        it = find_item(op["items"], "continuous_output_current")
        self.assertEqual(it["status"], "UNDETERMINED")
        self.assertIsNone(it["limit_a"])
        self.assertIn("缺资料不默认合格", it["note"])
        self.assertEqual(op["status"], "UNDETERMINED")
        self.assertNotEqual(r["status"], "PASS")
        self.assertEqual(r["status"], "UNDETERMINED")
        fields = [m["field"] for m in r["missing_data"]]
        self.assertIn("chip.parameters.iout_continuous_a.value", fields)

    def test_uses_chip_continuous_value_not_current_limits(self):
        lib = read_json_file(CHIP)
        lib["parameters"]["iout_continuous_a"]["value"] = 4.0
        # 保护限流转小不影响连续电流核定，只按 iout_continuous_a.value 比较
        lib["parameters"]["ilimit_high_peak_a"].update({"min": 1.0, "typ": 1.2, "max": 1.5})
        lib["parameters"]["ilimit_low_valley_a"].update({"min": 0.8, "typ": 1.0, "max": 1.2})
        with tempfile.TemporaryDirectory(prefix="volt_v021_") as td:
            lib_path = Path(td) / "chip_4a.json"
            lib_path.write_text(json.dumps(lib, ensure_ascii=False), encoding="utf-8")
            loads = [{"id": "A", "current_a": 3.2, "v_min": 4.85, "v_max": 5.15}]
            r = analyze(design(loads=loads, cases=[{"id": "A_only", "loads": ["A"]}],
                               checks=["feedback"], chip_library=str(lib_path)))
        op = r["checks"]["operating_conditions"]
        it = find_item(op["items"], "continuous_output_current")
        self.assertEqual(it["status"], "PASS")
        self.assertAlmostEqual(it["limit_a"], 4.0, delta=1e-12)
        self.assertEqual(op["status"], "PASS")
        self.assertEqual(r["status"], "PASS")

    def test_pure_math_functions_allow_over_rating(self):
        # 纯数学函数不读取芯片库，允许超额定试算
        p = buck.ccm_point(16.0, 5.0, 8.0e-6, 290.0e3, 4.0)
        self.assertTrue(p["applicable"])
        self.assertAlmostEqual(p["il_peak_a"], 4.0 + 1.4816810344827587 / 2.0, delta=1e-9)
        env = buck.inductor_envelope(16.0, 16.0, 5.0, 8.0e-6, 0.0, 290.0e3, 290.0e3, 5.0)
        self.assertTrue(env["applicable"])
        self.assertAlmostEqual(env["il_peak_max_a"], 5.0 + 1.4816810344827587 / 2.0, delta=1e-9)


# ---------------------------------------------------------------------------
# B 电容工作电压使用正确节点
# ---------------------------------------------------------------------------
class TestCapacitorVoltageNodes(unittest.TestCase):
    def _caps(self, in_caps=None, out_caps=None, **kw):
        return analyze(design(checks=["capacitors"],
                              in_caps=in_caps if in_caps is not None else good_in_caps(),
                              out_caps=out_caps if out_caps is not None else good_out_caps(),
                              delta=kw.pop("delta", 0.4), **kw))

    def test_output_rating_uses_verified_source_max(self):
        # 5.135330 V 上界 > 5.1 V 耐压 → FAIL；走线压降不扣除、也不叠加
        out = good_out_caps(rating=5.1)
        r = self._caps(out_caps=out, trace=0.01)
        it = find_item(r["checks"]["capacitors"]["items"], "output_voltage_rating")
        self.assertEqual(it["status"], "FAIL")
        self.assertEqual(it["limit_kind"], "device_rating")
        self.assertEqual(it["value_v"]["basis"], "feedback_source_max")
        self.assertAlmostEqual(it["value_v"]["working_upper_v"], 5.135329619619619, delta=1e-12)
        self.assertAlmostEqual(it["value_v"]["margin_v"], 5.1 - 5.135329619619619, delta=1e-12)
        self.assertIn("不扣除负载走线压降", it["note"])
        self.assertEqual(r["status"], "FAIL")
        self.assertEqual(r["exit_code"], 1)
        # 5.2 V > 5.135330 V → PASS
        r2 = self._caps(out_caps=good_out_caps(rating=5.2))
        it2 = find_item(r2["checks"]["capacitors"]["items"], "output_voltage_rating")
        self.assertEqual(it2["status"], "PASS")
        self.assertAlmostEqual(it2["value_v"]["working_upper_v"], 5.135329619619619, delta=1e-12)
        self.assertEqual(r2["status"], "PASS")

    def test_output_rating_only_nominal_is_initial_screening(self):
        # V0.2.2（18 单 C）：9–16 V 包含 VFB=12 V 条件点但未完全覆盖。
        # 5.05 V 耐压低于 12 V 点最坏组合源端上界 5.135330 V → 保留已知 FAIL 风险；
        # 其余范围未定（独立 coverage 项）→ 电容模块/整体混合 UNDETERMINED rc2。
        r = self._caps(vin=(9.0, 16.0), out_caps=good_out_caps(rating=5.05))
        it = find_item(r["checks"]["capacitors"]["items"], "output_voltage_rating")
        self.assertEqual(it["status"], "FAIL")
        self.assertEqual(it["value_v"]["basis"], "vfb_test_condition_point")
        self.assertAlmostEqual(it["value_v"]["working_upper_at_guarantee_point_v"],
                               5.135329619619619, delta=1e-12)
        self.assertIn("最坏组合", it["note"])
        self.assertIn("不代表实物必然出现此电压", it["note"])
        self.assertIn("其余部分未覆盖", it["note"])
        cov = find_item(r["checks"]["capacitors"]["items"], "output_voltage_rating_coverage")
        self.assertEqual(cov["status"], "UNDETERMINED")
        self.assertEqual(r["status"], "UNDETERMINED")
        self.assertEqual(r["exit_code"], 2)
        self.assertTrue(r["mixed"])
        self.assertTrue(any("output_voltage_rating" in x for x in r["known_failures"]))
        # 高于 12 V 点最坏组合上界但范围仍未全覆盖 → 只能未定，不得判全范围 PASS
        r_ok = self._caps(vin=(9.0, 16.0), out_caps=good_out_caps(rating=5.2))
        it_ok = find_item(r_ok["checks"]["capacitors"]["items"], "output_voltage_rating")
        self.assertEqual(it_ok["status"], "UNDETERMINED")
        self.assertEqual(it_ok["value_v"]["basis"], "partial_vfb_condition_coverage")
        self.assertIn("不能把局部条件点通过当作全范围保证", it_ok["note"])
        self.assertEqual(r_ok["status"], "UNDETERMINED")
        self.assertEqual(r_ok["exit_code"], 2)
        self.assertFalse(r_ok["known_fail"])
        # 15–16 V 完全不含 12 V：只作参考外推，不记作已知失败
        r_ext = self._caps(vin=(15.0, 16.0), out_caps=good_out_caps(rating=5.10))
        it_ext = find_item(r_ext["checks"]["capacitors"]["items"], "output_voltage_rating")
        self.assertEqual(it_ext["status"], "UNDETERMINED")
        self.assertEqual(it_ext["value_v"]["basis"], "extrapolation_reference")
        self.assertIn("参考外推", it_ext["note"])
        self.assertFalse(r_ext["known_fail"])
        self.assertEqual(r_ext["exit_code"], 2)
        # 4.9 V / 5.0 V 明显低于 12 V 点上界 → 在条件点即确定不足（最坏组合风险 FAIL）
        for rating in (4.9, 5.0):
            r2 = self._caps(vin=(9.0, 16.0), out_caps=good_out_caps(rating=rating))
            it2 = find_item(r2["checks"]["capacitors"]["items"], "output_voltage_rating")
            self.assertEqual(it2["status"], "FAIL")
            self.assertEqual(it2["value_v"]["basis"], "vfb_test_condition_point")
            self.assertIn("确定不足", it2["note"])
        # 缺分压电阻数据（输入 12–12 但无法计算源端最高电压）→ 只能标称初筛
        r3 = self._caps(resistors=False, out_caps=good_out_caps(rating=5.05))
        it3 = find_item(r3["checks"]["capacitors"]["items"], "output_voltage_rating")
        self.assertEqual(it3["status"], "UNDETERMINED")
        self.assertEqual(it3["value_v"]["basis"], "nominal_screening")
        self.assertIn("缺少反馈分压电阻数据", it3["note"])
        r4 = self._caps(resistors=False, out_caps=good_out_caps(rating=4.9))
        it4 = find_item(r4["checks"]["capacitors"]["items"], "output_voltage_rating")
        self.assertEqual(it4["status"], "FAIL")
        self.assertEqual(it4["value_v"]["basis"], "nominal_screening")
        self.assertIn("已知耐压不足", it4["note"])

    def test_input_dc_limit_vs_peak_with_ripple(self):
        # 12 V 直流 + 0.4 Vpp → 峰值上界 12.2 V；12.1 V 耐压 FAIL
        r = self._caps(vin=(12.0, 12.0), delta=0.4,
                       in_caps=good_in_caps(eff=15e-6, rating=12.1))
        it = find_item(r["checks"]["capacitors"]["items"], "input_voltage_rating")
        self.assertEqual(it["status"], "FAIL")
        self.assertEqual(it["value_v"]["basis"], "vin_max_plus_half_delta")
        self.assertAlmostEqual(it["value_v"]["working_upper_v"], 12.2, delta=1e-12)
        self.assertAlmostEqual(it["value_v"]["margin_v"], 12.1 - 12.2, delta=1e-12)
        self.assertIn("12.2", it["note"])
        self.assertEqual(r["status"], "FAIL")
        # 12.3 V > 12.2 V → PASS
        r2 = self._caps(vin=(12.0, 12.0), delta=0.4,
                        in_caps=good_in_caps(eff=15e-6, rating=12.3))
        it2 = find_item(r2["checks"]["capacitors"]["items"], "input_voltage_rating")
        self.assertEqual(it2["status"], "PASS")
        self.assertEqual(r2["status"], "PASS")
        # 已给实际峰值 vin_peak_v=12.2 时不再叠加 ΔVIN/2：12.25 V 耐压应 PASS
        r3 = self._caps(vin=(12.0, 12.0), delta=0.4, peak=12.2,
                        in_caps=good_in_caps(eff=15e-6, rating=12.25))
        it3 = find_item(r3["checks"]["capacitors"]["items"], "input_voltage_rating")
        self.assertEqual(it3["status"], "PASS")
        self.assertEqual(it3["value_v"]["basis"], "user_peak")
        self.assertAlmostEqual(it3["value_v"]["working_upper_v"], 12.2, delta=1e-12)
        # 12.1 V 耐压 + 实际峰值 12.2 → FAIL
        r4 = self._caps(vin=(12.0, 12.0), peak=12.2,
                        in_caps=good_in_caps(eff=15e-6, rating=12.1))
        self.assertEqual(find_item(r4["checks"]["capacitors"]["items"], "input_voltage_rating")["status"],
                         "FAIL")

    def test_input_without_ripple_is_dc_screening_only(self):
        # 纹波未知：12.1 V 耐压只做直流初筛 → 未定，不判 PASS
        r = self._caps(vin=(12.0, 12.0), delta=None,
                       in_caps=good_in_caps(eff=15e-6, rating=12.1))
        it = find_item(r["checks"]["capacitors"]["items"], "input_voltage_rating")
        self.assertEqual(it["status"], "UNDETERMINED")
        self.assertEqual(it["value_v"]["basis"], "dc_screening_only")
        self.assertIn("未验证", it["note"])
        self.assertIn("峰值", it["note"])
        # 12.0 V（等于直流 VINmax）→ 保留已知欠压额定 FAIL
        r2 = self._caps(vin=(12.0, 12.0), delta=None,
                        in_caps=good_in_caps(eff=15e-6, rating=12.0))
        it2 = find_item(r2["checks"]["capacitors"]["items"], "input_voltage_rating")
        self.assertEqual(it2["status"], "FAIL")
        self.assertIn("直流上限已不满足", it2["note"])
        # ΔVIN = 0 时上界 = VINmax：12.0 V 等于上界 FAIL，12.1 V PASS
        r3 = self._caps(vin=(12.0, 12.0), delta=0.0,
                        in_caps=good_in_caps(eff=15e-6, rating=12.0))
        self.assertEqual(find_item(r3["checks"]["capacitors"]["items"], "input_voltage_rating")["status"],
                         "FAIL")
        r4 = self._caps(vin=(12.0, 12.0), delta=0.0,
                        in_caps=good_in_caps(eff=15e-6, rating=12.1))
        self.assertEqual(find_item(r4["checks"]["capacitors"]["items"], "input_voltage_rating")["status"],
                         "PASS")

    def test_ripple_field_validation(self):
        def first_error(mutator):
            d = design(checks=["capacitors"], in_caps=good_in_caps(), out_caps=good_out_caps())
            mutator(d)
            with self.assertRaises(buck.BuckInputError) as cm:
                analyze(d)
            return cm.exception.errors[0]

        e = first_error(lambda d: d["spec"]["input"].__setitem__("delta_vin_pp_v", -0.1))
        self.assertEqual((e["code"], e["field"]), ("B05", "spec.input.delta_vin_pp_v"))
        e = first_error(lambda d: d["spec"]["input"].__setitem__("delta_vin_pp_v", True))
        self.assertEqual(e["code"], "B03")
        e = first_error(lambda d: d["spec"]["input"].__setitem__("vin_peak_v", 11.9))
        self.assertEqual((e["code"], e["field"]), ("B07", "spec.input.vin_peak_v"))
        e = first_error(lambda d: d["spec"]["input"].__setitem__("vin_peak_v", "12.2"))
        self.assertEqual(e["code"], "B02")


# ---------------------------------------------------------------------------
# C 原厂建议值与硬性超限分开
# ---------------------------------------------------------------------------
class TestRecommendationsVsHardRatings(unittest.TestCase):
    def _caps(self, in_caps, out_caps=None, vin=(12.0, 12.0), delta=0.4, **kw):
        return analyze(design(checks=["capacitors"], vin=vin, delta=delta,
                              in_caps=in_caps,
                              out_caps=out_caps if out_caps is not None else good_out_caps(),
                              **kw))

    def test_input_decoupling_strictly_greater_than_10uF(self):
        # 10 µF 陶瓷（标称与有效都等于 10 µF）不满足“大于 10 µF”
        cap = [{"capacitance_f": 10e-6, "voltage_rating_v": 35.0,
                "effective_capacitance_f": 10e-6, "dielectric": "ceramic"}]
        r = self._caps(cap)
        it = find_item(r["checks"]["capacitors"]["items"], "input_effective_capacitance")
        self.assertEqual(it["status"], "FAIL")
        self.assertEqual(it["limit_kind"], "reference_recommendation")
        self.assertIn("参考建议不满足", it["note"])
        self.assertIn("不等同于器件额定超限", it["note"])
        # 10.1 µF 陶瓷 > 10 µF → PASS
        cap2 = [{"capacitance_f": 10.1e-6, "voltage_rating_v": 35.0,
                 "effective_capacitance_f": 10.1e-6, "dielectric": "ceramic"}]
        r2 = self._caps(cap2)
        self.assertEqual(find_item(r2["checks"]["capacitors"]["items"],
                                   "input_effective_capacitance")["status"], "PASS")
        # 单只 10 µF 未声明介质 → 不得判 PASS
        cap3 = [{"capacitance_f": 10e-6, "voltage_rating_v": 35.0,
                 "effective_capacitance_f": 10e-6}]
        r3 = self._caps(cap3)
        self.assertNotEqual(find_item(r3["checks"]["capacitors"]["items"],
                                      "input_effective_capacitance")["status"], "PASS")

    def test_dielectric_must_be_confirmed_ceramic(self):
        # 有效容量足够但介质未确认 → 未定，不能确认达到陶瓷建议
        unknown = [{"capacitance_f": 22e-6, "voltage_rating_v": 35.0,
                    "effective_capacitance_f": 15e-6}]
        r = self._caps(unknown)
        it = find_item(r["checks"]["capacitors"]["items"], "input_effective_capacitance")
        self.assertEqual(it["status"], "UNDETERMINED")
        self.assertIn("介质未确认", it["note"])
        self.assertEqual(it["dielectric_breakdown"]["unknown_dielectric_indices"], [0])
        # 已确认非陶瓷介质 → 不满足陶瓷去耦建议（参考建议不满足，非器件额定超限）
        other = [{"capacitance_f": 100e-6, "voltage_rating_v": 35.0,
                  "effective_capacitance_f": 80e-6, "dielectric": "electrolytic"}]
        r2 = self._caps(other)
        it2 = find_item(r2["checks"]["capacitors"]["items"], "input_effective_capacitance")
        self.assertEqual(it2["status"], "FAIL")
        self.assertIn("陶瓷", it2["note"])
        self.assertIn("参考建议不满足", it2["note"])
        # 大容量电解电容不能顶替陶瓷去耦：陶瓷只有 5 µF → FAIL
        mix = [{"capacitance_f": 5e-6, "voltage_rating_v": 35.0,
                "effective_capacitance_f": 5e-6, "dielectric": "ceramic"},
               {"capacitance_f": 100e-6, "voltage_rating_v": 35.0,
                "effective_capacitance_f": 100e-6, "dielectric": "electrolytic"}]
        r3 = self._caps(mix)
        it3 = find_item(r3["checks"]["capacitors"]["items"], "input_effective_capacitance")
        self.assertEqual(it3["status"], "FAIL")
        self.assertIn("其他非陶瓷", it3["note"])
        # 陶瓷 12 µF + 电解 100 µF → 陶瓷部分满足 > 10 µF → PASS
        mix2 = [{"capacitance_f": 12e-6, "voltage_rating_v": 35.0,
                 "effective_capacitance_f": 12e-6, "dielectric": "X7R"},
                {"capacitance_f": 100e-6, "voltage_rating_v": 35.0,
                 "effective_capacitance_f": 100e-6, "dielectric": "electrolytic"}]
        r4 = self._caps(mix2)
        self.assertEqual(find_item(r4["checks"]["capacitors"]["items"],
                                   "input_effective_capacitance")["status"], "PASS")
        # 已确认陶瓷 10 µF + 1 只介质未确认 10 µF：不能确认合计是否 > 10 µF → 未定
        mix3 = [{"capacitance_f": 10e-6, "voltage_rating_v": 35.0,
                 "effective_capacitance_f": 10e-6, "dielectric": "ceramic"},
                {"capacitance_f": 10e-6, "voltage_rating_v": 35.0,
                 "effective_capacitance_f": 10e-6}]
        r5 = self._caps(mix3)
        self.assertEqual(find_item(r5["checks"]["capacitors"]["items"],
                                   "input_effective_capacitance")["status"], "UNDETERMINED")

    def test_output_table_is_recommendation_screening(self):
        # 输出有效容量 43.9 µF < Table 7-2 推荐起点 44 µF → 参考建议不满足（非器件失效）
        out = good_out_caps(eff=21.95e-6)  # ×2 = 43.9 µF
        r = self._caps(good_in_caps(), out_caps=out)
        it = find_item(r["checks"]["capacitors"]["items"], "output_recommended_capacitance")
        self.assertEqual(it["status"], "FAIL")
        self.assertEqual(it["limit_kind"], "reference_recommendation")
        self.assertEqual(it["screening"]["strategy"], "effective_capacitance_vs_table_7_2")
        self.assertIn("典型推荐起点", it["note"])
        self.assertIn("项目筛查策略", it["note"])
        self.assertIn("不等同于器件额定超限", it["note"])
        self.assertIn("不能据此直接声称电路失效", it["note"])
        self.assertTrue(any("output_recommended_capacitance" in x
                            for x in r["recommendation_failures"]))
        self.assertEqual(r["status"], "FAIL")
        self.assertEqual(r["exit_code"], 1)
        self.assertIn("参考建议不满足项", buck.format_summary(r))
        # 44 µF 正好等于 Table 7-2 值 → 达到推荐起点 PASS
        out2 = good_out_caps(eff=22e-6)
        r2 = self._caps(good_in_caps(), out_caps=out2)
        it2 = find_item(r2["checks"]["capacitors"]["items"], "output_recommended_capacitance")
        self.assertEqual(it2["status"], "PASS")
        self.assertIn("典型推荐起点", it2["note"])
        self.assertEqual(r2["status"], "PASS")
        # 缺有效容量、标称达到 44 µF → 未定
        out3 = [{"capacitance_f": 22e-6, "voltage_rating_v": 25.0, "count": 2,
                 "dielectric": "ceramic"}]
        r3 = self._caps(good_in_caps(), out_caps=out3)
        self.assertEqual(find_item(r3["checks"]["capacitors"]["items"],
                                   "output_recommended_capacitance")["status"], "UNDETERMINED")

    def test_device_rating_failure_distinct_from_recommendation(self):
        out = good_out_caps(eff=15e-6, rating=4.9)  # 耐压不足 + 有效容量 30 µF < 44 µF
        r = self._caps(good_in_caps(), out_caps=out)
        items = {it["id"]: it for it in r["checks"]["capacitors"]["items"]}
        self.assertEqual(items["output_voltage_rating"]["status"], "FAIL")
        self.assertEqual(items["output_voltage_rating"]["limit_kind"], "device_rating")
        self.assertEqual(items["output_recommended_capacitance"]["status"], "FAIL")
        self.assertEqual(items["output_recommended_capacitance"]["limit_kind"], "reference_recommendation")
        rec = r["recommendation_failures"]
        self.assertTrue(any("output_recommended_capacitance" in x for x in rec))
        self.assertFalse(any("output_voltage_rating" in x for x in rec))
        self.assertTrue(any("output_voltage_rating" in x for x in r["known_failures"]))
        self.assertEqual(r["status"], "FAIL")
        self.assertEqual(r["exit_code"], 1)


# ---------------------------------------------------------------------------
# D 同一模块内保留混合状态
# ---------------------------------------------------------------------------
class TestMixedStateWithinModule(unittest.TestCase):
    def test_capacitors_fail_and_undetermined_is_mixed(self):
        # 12 V 输入 + 10 V 耐压电容 + 缺输出电容有效容量
        r = analyze(design(in_caps=good_in_caps(rating=10.0),
                           out_caps=[{"capacitance_f": 47e-6, "voltage_rating_v": 25.0,
                                      "count": 2, "dielectric": "ceramic"}],
                           delta=0.4, checks=["feedback", "inductor", "capacitors"],
                           inductor=good_inductor()))
        cap = r["checks"]["capacitors"]
        self.assertEqual(cap["status"], "UNDETERMINED")
        self.assertTrue(cap["mixed"])
        items = {it["id"]: it for it in cap["items"]}
        self.assertEqual(items["input_voltage_rating"]["status"], "FAIL")
        self.assertEqual(items["input_voltage_rating"]["value_v"]["min_voltage_rating"], 10.0)
        self.assertEqual(items["output_recommended_capacitance"]["status"], "UNDETERMINED")
        self.assertIn("有效容量", items["output_recommended_capacitance"]["note"])
        self.assertEqual(r["status"], "UNDETERMINED")
        self.assertEqual(r["exit_code"], 2)
        self.assertTrue(r["mixed"])
        self.assertTrue(r["known_fail"])
        self.assertTrue(any("input_voltage_rating" in x for x in r["known_failures"]))
        txt = buck.format_summary(r)
        self.assertIn("混合结果", txt)
        self.assertIn("已知 FAIL", txt)
        self.assertIn("input_voltage_rating", txt)

    def test_pure_fail_still_exit_1(self):
        r = analyze(design(in_caps=good_in_caps(rating=10.0),
                           out_caps=good_out_caps(), delta=0.4,
                           checks=["capacitors"], inductor=good_inductor()))
        cap = r["checks"]["capacitors"]
        self.assertEqual(cap["status"], "FAIL")
        self.assertFalse(cap["mixed"])
        self.assertEqual(r["status"], "FAIL")
        self.assertEqual(r["exit_code"], 1)
        self.assertFalse(r["mixed"])
        self.assertTrue(r["known_fail"])

    def test_optional_trace_not_counted_when_not_requested(self):
        # 未给走线压降：trace_budget 不参与判定；只请求 feedback 时未请求项不计入
        r = analyze(design(checks=["feedback"]))
        fb = r["checks"]["feedback"]
        tb = find_item(fb["items"], "trace_budget")
        self.assertFalse(tb["participates_in_verdict"])
        self.assertEqual(tb["status"], "UNDETERMINED")
        self.assertEqual(fb["status"], "PASS")
        self.assertEqual(r["status"], "PASS")
        self.assertEqual(r["exit_code"], 0)
        self.assertEqual(sorted(r["checks"].keys()), ["feedback", "operating_conditions"])
        # 即便无源器件缺电容/电感数据，只请求 feedback 时仍 PASS
        d = design(checks=["feedback"])
        d["passives"] = {"resistors": d["passives"]["resistors"]}
        r2 = analyze(d)
        self.assertEqual(r2["status"], "PASS")
        self.assertEqual(r2["exit_code"], 0)

    def test_inductor_case_internal_mixed_keeps_known_fail(self):
        loads = [{"id": "B", "current_a": 2.0, "v_min": 4.85, "v_max": 5.15}]
        ind = {"value_h": 1.0e-5, "tolerance": 0.2, "saturation_current_a": 2.0}  # 缺温升电流
        r = analyze(design(loads=loads, cases=[{"id": "B_only", "loads": ["B"]}],
                           checks=["inductor"], inductor=ind))
        c = r["checks"]["inductor"]["cases"][0]
        self.assertEqual(find_item(c["items"], "inductor_saturation")["status"], "FAIL")
        self.assertEqual(find_item(c["items"], "inductor_temp_rise")["status"], "UNDETERMINED")
        self.assertEqual(c["status"], "UNDETERMINED")
        self.assertTrue(c["mixed"])
        self.assertEqual(r["checks"]["inductor"]["status"], "UNDETERMINED")
        self.assertTrue(r["checks"]["inductor"]["mixed"])
        self.assertEqual(r["status"], "UNDETERMINED")
        self.assertEqual(r["exit_code"], 2)
        self.assertTrue(r["mixed"])
        self.assertTrue(any("inductor_saturation" in x for x in r["known_failures"]))


# ---------------------------------------------------------------------------
# E 外推不写入确定失败项
# ---------------------------------------------------------------------------
class TestExtrapolationEvidence(unittest.TestCase):
    def test_disjoint_range_negative_margins_only_extrapolation(self):
        res = {"r_top": {"value_ohm": 73900.0, "tolerance": 0.01},
               "r_bottom": {"value_ohm": 10000.0, "tolerance": 0.01}}
        r = analyze(design(vin=(15.0, 16.0), checks=["feedback"], resistors=res,
                           cases=[{"id": "AB", "loads": ["A", "B"]}], trace=0.01))
        fb = r["checks"]["feedback"]
        self.assertAlmostEqual(fb["min_v"], 4.789568415841583, delta=1e-9)
        self.assertAlmostEqual(fb["max_v"], 5.21750797979798, delta=1e-9)
        self.assertLess(fb["lower_margin_v"], 0.0)
        self.assertLess(fb["upper_margin_v"], 0.0)
        self.assertTrue(fb["vfb_condition_evidence"]["extrapolated_only"])
        self.assertFalse(fb["vfb_condition_evidence"]["intersects_guarantee_range"])
        for iid in ("vfb_condition_coverage", "lower_margin", "upper_margin", "trace_budget"):
            it = find_item(fb["items"], iid)
            self.assertEqual(it["status"], "UNDETERMINED", iid)
        lm = find_item(fb["items"], "lower_margin")
        self.assertAlmostEqual(lm["value_v"], fb["lower_margin_v"], delta=1e-15)
        self.assertEqual(lm["evidence"], "extrapolation_only")
        self.assertEqual(find_item(fb["items"], "upper_margin")["evidence"], "extrapolation_only")
        self.assertIn("外推", find_item(fb["items"], "trace_budget")["note"])
        self.assertEqual(fb["trace_budget"]["status"], "UNDETERMINED")
        self.assertAlmostEqual(fb["trace_budget"]["remaining_after_trace_v"], -0.070431584158416,
                               delta=1e-9)
        self.assertTrue(all(pl["status"] == "UNDETERMINED" for pl in fb["per_load"]))
        self.assertTrue(fb["risk"]["both_sides"])
        self.assertTrue(fb["risk"]["extrapolated_only"])
        self.assertIn("外推", fb["risk_note"])
        self.assertIn("不记作已证实失败", fb["risk_note"])
        self.assertEqual(fb["status"], "UNDETERMINED")
        self.assertFalse(fb["mixed"])
        self.assertEqual(r["status"], "UNDETERMINED")
        self.assertEqual(r["exit_code"], 2)
        self.assertFalse(r["known_fail"])
        self.assertEqual(r["known_failures"], [])
        txt = buck.format_summary(r)
        self.assertIn("参考外推", txt)
        self.assertIn("外推风险提示", txt)

    def test_disjoint_trace_budget_fail_not_recorded(self):
        res = {"r_top": {"value_ohm": 73900.0, "tolerance": 0.001},
               "r_bottom": {"value_ohm": 10000.0, "tolerance": 0.001}}
        r = analyze(design(vin=(15.0, 16.0), checks=["feedback"], resistors=res,
                           cases=[{"id": "AB", "loads": ["A", "B"]}], trace=0.02))
        fb = r["checks"]["feedback"]
        self.assertLess(fb["trace_budget"]["remaining_after_trace_v"], 0.0)
        self.assertEqual(fb["trace_budget"]["status"], "UNDETERMINED")
        self.assertEqual(find_item(fb["items"], "trace_budget")["status"], "UNDETERMINED")
        self.assertEqual(r["status"], "UNDETERMINED")
        self.assertEqual(r["exit_code"], 2)
        self.assertEqual(r["known_failures"], [])
        # 同样数据在 12–12 V（完全覆盖）→ 走线预算 FAIL 是确定失败
        r2 = analyze(design(vin=(12.0, 12.0), checks=["feedback"], resistors=res,
                            cases=[{"id": "AB", "loads": ["A", "B"]}], trace=0.02))
        self.assertEqual(r2["checks"]["feedback"]["trace_budget"]["status"], "FAIL")
        self.assertEqual(r2["status"], "FAIL")
        self.assertEqual(r2["exit_code"], 1)
        self.assertTrue(any("trace_budget" in x for x in r2["known_failures"]))

    def test_range_containing_12v_keeps_point_evidence(self):
        res = {"r_top": {"value_ohm": 73900.0, "tolerance": 0.01},
               "r_bottom": {"value_ohm": 10000.0, "tolerance": 0.01}}
        r = analyze(design(vin=(10.0, 16.0), checks=["feedback"], resistors=res,
                           cases=[{"id": "AB", "loads": ["A", "B"]}]))
        fb = r["checks"]["feedback"]
        self.assertTrue(fb["vfb_condition_evidence"]["intersects_guarantee_range"])
        self.assertFalse(fb["vfb_condition_evidence"]["extrapolated_only"])
        self.assertFalse(fb["vfb_condition_covered"])
        self.assertEqual(find_item(fb["items"], "vfb_condition_coverage")["status"], "UNDETERMINED")
        for iid in ("lower_margin", "upper_margin"):
            it = find_item(fb["items"], iid)
            self.assertEqual(it["status"], "FAIL")
            self.assertEqual(it["evidence"], "guaranteed_vfb_test_condition")
        self.assertTrue(all(pl["status"] == "FAIL" for pl in fb["per_load"]))
        self.assertEqual(fb["status"], "UNDETERMINED")
        self.assertTrue(fb["mixed"])
        self.assertIn("12", fb["risk_note"])
        self.assertIn("未覆盖", fb["risk_note"])
        self.assertEqual(r["status"], "UNDETERMINED")
        self.assertEqual(r["exit_code"], 2)
        self.assertTrue(r["mixed"])
        self.assertTrue(r["known_fail"])
        self.assertTrue(any("lower_margin" in x for x in r["known_failures"]))
        self.assertTrue(any("upper_margin" in x for x in r["known_failures"]))

    def test_range_containing_12v_positive_margins_still_undetermined(self):
        r = analyze(design(vin=(10.0, 16.0), checks=["feedback"]))
        fb = r["checks"]["feedback"]
        self.assertEqual(find_item(fb["items"], "vfb_condition_coverage")["status"], "UNDETERMINED")
        self.assertEqual(find_item(fb["items"], "lower_margin")["status"], "PASS")
        self.assertEqual(find_item(fb["items"], "upper_margin")["status"], "PASS")
        self.assertEqual(fb["status"], "UNDETERMINED")
        self.assertFalse(fb["mixed"])
        self.assertEqual(r["status"], "UNDETERMINED")
        self.assertEqual(r["exit_code"], 2)
        self.assertFalse(r["known_fail"])
        self.assertEqual(r["known_failures"], [])

    def test_covered_12v_1pct_is_confirmed_fail(self):
        res = {"r_top": {"value_ohm": 73900.0, "tolerance": 0.01},
               "r_bottom": {"value_ohm": 10000.0, "tolerance": 0.01}}
        r = analyze(design(vin=(12.0, 12.0), checks=["feedback"], resistors=res,
                           cases=[{"id": "AB", "loads": ["A", "B"]}]))
        fb = r["checks"]["feedback"]
        self.assertTrue(fb["vfb_condition_covered"])
        self.assertEqual(find_item(fb["items"], "vfb_condition_coverage")["status"], "PASS")
        self.assertEqual(find_item(fb["items"], "lower_margin")["status"], "FAIL")
        self.assertEqual(find_item(fb["items"], "upper_margin")["status"], "FAIL")
        self.assertEqual(fb["status"], "FAIL")
        self.assertFalse(fb["mixed"])
        self.assertEqual(r["status"], "FAIL")
        self.assertEqual(r["exit_code"], 1)
        self.assertFalse(r["mixed"])
        self.assertTrue(r["known_fail"])


# ---------------------------------------------------------------------------
# F 芯片库、输入校验与变参数独立核对
# ---------------------------------------------------------------------------
class TestChipLibraryAndParametric(unittest.TestCase):
    def test_chip_library_v021_fields_and_sources(self):
        lib = buck.load_chip_library(CHIP, model="TPS54302")
        p = lib["parameters"]["iout_continuous_a"]
        self.assertAlmostEqual(p["value"], 3.0, delta=1e-12)
        self.assertEqual(p["unit"], "A")
        self.assertEqual(p["page"], 8)
        self.assertIn("6.1 Overview", p["section"])
        self.assertIn("p.8", p["section"])
        self.assertIn("continuous output currents up to 3A", p["test_conditions"]["text"])
        self.assertTrue(p["notes"] and all(isinstance(x, str) and x for x in p["notes"]))
        # V0.2.2（18 单 B）：额定边界为 ≤（3.00 A 为零余量 PASS 边界），不再要求严格小于
        self.assertTrue(any("不超过" in x and "3.00 A" in x for x in p["notes"]))
        self.assertTrue(any("零余量" in x for x in p["notes"]))
        self.assertFalse(any("严格小于" in x for x in p["notes"]))
        self.assertTrue(any("温升" in x for x in p["notes"]))
        dec = lib["application_recommendations"]["input_decoupling"]
        self.assertEqual(dec["comparator"], "gt")
        self.assertIs(dec["requires_ceramic"], True)
        self.assertIn("over 10uF", dec["statement"])
        tbl = lib["application_recommendations"]["output_table"]
        self.assertEqual(tbl["category"], "reference_recommendation")

    def test_validate_chip_rejects_bad_continuous_rating(self):
        base = read_json_file(CHIP)
        mutations = [
            lambda l: l["parameters"]["iout_continuous_a"].__setitem__("value", 0),
            lambda l: l["parameters"]["iout_continuous_a"].__setitem__("value", -3.0),
            lambda l: l["parameters"]["iout_continuous_a"].__setitem__("value", True),
            lambda l: l["parameters"]["iout_continuous_a"].__setitem__("unit", "mA"),
            lambda l: l["parameters"]["iout_continuous_a"].__setitem__("notes", []),
            lambda l: l["parameters"]["iout_continuous_a"].__setitem__("section", ""),
            lambda l: l["application_recommendations"]["input_decoupling"].__setitem__("comparator", "approx"),
            lambda l: l["application_recommendations"]["input_decoupling"].__setitem__("requires_ceramic", "yes"),
        ]
        for i, mut in enumerate(mutations):
            lib = copy.deepcopy(base)
            mut(lib)
            with self.assertRaises(buck.BuckInputError, msg=f"mutation {i}") as cm:
                buck.validate_chip(lib)
            self.assertEqual(cm.exception.errors[0]["code"], "B09", f"mutation {i}")

    def test_continuous_rating_variants_against_chip_value(self):
        rng = random.Random(20261216)
        base_lib = read_json_file(CHIP)
        with tempfile.TemporaryDirectory(prefix="volt_v021_") as td:
            for i in range(12):
                rated = round(rng.uniform(1.5, 5.0), 3)
                lib = copy.deepcopy(base_lib)
                lib["parameters"]["iout_continuous_a"]["value"] = rated
                lib_path = Path(td) / f"chip_{i}.json"
                lib_path.write_text(json.dumps(lib, ensure_ascii=False), encoding="utf-8")
                a = round(rng.uniform(0.1, 2.5), 3)
                b = round(rng.uniform(0.1, 2.5), 3)
                loads = [{"id": "A", "current_a": a, "v_min": 4.85, "v_max": 5.15},
                         {"id": "B", "current_a": b, "v_min": 4.85, "v_max": 5.15}]
                cases = [{"id": "A_only", "loads": ["A"]}, {"id": "B_only", "loads": ["B"]},
                         {"id": "AB", "loads": ["A", "B"]}]
                r = analyze(design(loads=loads, cases=cases, checks=["feedback"],
                                   chip_library=str(lib_path)))
                op = r["checks"]["operating_conditions"]
                # V0.2.2（18 单 B）：判定口径为持续总电流 ≤ 额定值（等于为 PASS 零余量边界）
                for cid, want in (("A_only", a), ("B_only", b), ("AB", a + b)):
                    it = find_item(op["items"], "continuous_output_current", cid)
                    self.assertAlmostEqual(it["limit_a"], rated, delta=1e-12)
                    self.assertAlmostEqual(it["value_a"], want, delta=1e-12)
                    self.assertEqual(it["status"], "PASS" if want <= rated + 1e-12 else "FAIL",
                                     f"i={i} rated={rated} cid={cid} want={want}")
                expect_fail = (a > rated + 1e-12) or (b > rated + 1e-12) or (a + b > rated + 1e-12)
                self.assertEqual(op["status"], "FAIL" if expect_fail else "PASS")

    def test_output_voltage_rating_variants_against_feedback_bound(self):
        rng = random.Random(5432)
        for i in range(10):
            r_top = rng.uniform(20000.0, 120000.0)
            r_bot = rng.uniform(5000.0, 30000.0)
            tol_t = rng.uniform(0.0, 0.02)
            tol_b = rng.uniform(0.0, 0.02)
            fv = buck.feedback_voltage(0.581, 0.596, 0.611, r_top, r_bot, tol_t, tol_b)
            working = fv["max_v"]
            res = {"r_top": {"value_ohm": r_top, "tolerance": tol_t},
                   "r_bottom": {"value_ohm": r_bot, "tolerance": tol_b}}
            for factor, want in ((1.0, "FAIL"), (1.0001, "PASS")):
                rating = working * factor
                out = [{"capacitance_f": 47e-6, "voltage_rating_v": rating, "count": 2,
                        "effective_capacitance_f": 30e-6, "dielectric": "ceramic"}]
                r = analyze(design(vin=(12.0, 12.0), checks=["capacitors"], resistors=res,
                                   delta=0.4, in_caps=good_in_caps(), out_caps=out))
                it = find_item(r["checks"]["capacitors"]["items"], "output_voltage_rating")
                self.assertEqual(it["status"], want, f"i={i} factor={factor} rating={rating} max={working}")
                self.assertAlmostEqual(it["value_v"]["working_upper_v"], working, delta=1e-12)

    def test_input_rating_variants_against_ripple_formula(self):
        rng = random.Random(777)
        for i in range(10):
            vin = round(rng.uniform(8.0, 20.0), 3)
            delta = round(rng.uniform(0.0, 1.0), 3)
            limit_v = vin + delta / 2.0
            for rating, want in ((limit_v, "FAIL"), (limit_v + 0.001, "PASS")):
                r = analyze(design(vin=(vin, vin), checks=["capacitors"], delta=delta,
                                   in_caps=[{"capacitance_f": 22e-6, "voltage_rating_v": rating,
                                             "effective_capacitance_f": 15e-6, "dielectric": "ceramic"}],
                                   out_caps=good_out_caps(rating=40.0)))
                it = find_item(r["checks"]["capacitors"]["items"], "input_voltage_rating")
                self.assertEqual(it["status"], want, f"i={i} vin={vin} delta={delta} rating={rating}")
                self.assertAlmostEqual(it["value_v"]["working_upper_v"], limit_v, delta=1e-12)


# ---------------------------------------------------------------------------
# G V0.2.2 定向补修：输入峰值绝对最大、介质否定/冲突、部分覆盖耐压
# ---------------------------------------------------------------------------
class TestInputPeakVsAbsoluteMax(unittest.TestCase):
    def test_explicit_peak_above_absolute_max_is_hard_failure(self):
        # 仅请求反馈（未请求电容）：源端工况仍必须核对芯片绝对最大输入电压 30 V
        r = analyze(design(vin=(12.0, 12.0), peak=31.0, checks=("feedback",)))
        op = r["checks"]["operating_conditions"]
        self.assertEqual(op["status"], "FAIL")
        it = find_item(op["items"], "input_voltage_peak")
        self.assertEqual(it["status"], "FAIL")
        self.assertEqual(it["severity"], "hard_failure")
        self.assertAlmostEqual(it["value_v"]["peak_v"], 31.0, delta=1e-12)
        self.assertAlmostEqual(it["limit"]["max"], 30.0, delta=1e-12)
        self.assertEqual(it["value_v"]["basis"], "user_peak")
        self.assertEqual(it["source"]["page"], 4)
        self.assertIn("绝对最大", it["note"])
        self.assertIn("永久损坏", it["note"])
        self.assertEqual(r["status"], "FAIL")
        self.assertEqual(r["exit_code"], 1)
        self.assertTrue(any("input_voltage_peak" in f for f in r["known_failures"]))

    def test_ripple_derived_peak_above_absolute_max_without_capacitors(self):
        # 直流 28 V + 4.4 Vpp → 峰值 30.2 V > 30 V；未请求电容检查也核对
        r = analyze(design(vin=(28.0, 28.0), delta=4.4, checks=("feedback",)))
        op = r["checks"]["operating_conditions"]
        it = find_item(op["items"], "input_voltage_peak")
        self.assertEqual(it["status"], "FAIL")
        self.assertEqual(it["severity"], "hard_failure")
        self.assertEqual(it["value_v"]["basis"], "vin_max_plus_half_delta")
        self.assertAlmostEqual(it["value_v"]["peak_v"], 30.2, delta=1e-12)
        self.assertEqual(it["value_v"]["delta_vin_pp_v"], 4.4)
        self.assertEqual(op["status"], "FAIL")
        self.assertTrue(r["mixed"])
        self.assertEqual(r["exit_code"], 2)
        self.assertTrue(any("input_voltage_peak" in f for f in r["known_failures"]))

    def test_explicit_peak_priority_over_ripple(self):
        r = analyze(design(vin=(12.0, 12.0), peak=12.15, delta=0.4,
                           checks=("capacitors",),
                           in_caps=good_in_caps(rating=12.18), out_caps=good_out_caps()))
        op = r["checks"]["operating_conditions"]
        it = find_item(op["items"], "input_voltage_peak")
        self.assertEqual(it["status"], "PASS")
        self.assertEqual(it["value_v"]["basis"], "user_peak")
        self.assertAlmostEqual(it["value_v"]["peak_v"], 12.15, delta=1e-12)
        self.assertEqual(
            find_item(r["checks"]["capacitors"]["items"], "input_voltage_rating")["status"], "PASS")

    def test_peak_between_recommended_and_absolute_max_not_passed(self):
        r = analyze(design(vin=(12.0, 12.0), peak=29.0, checks=("feedback",)))
        it = find_item(r["checks"]["operating_conditions"]["items"], "input_voltage_peak")
        self.assertEqual(it["status"], "FAIL")
        self.assertEqual(it["severity"], "recommended_exceeded")
        self.assertIn("未超过绝对最大", it["note"])
        self.assertEqual(r["status"], "FAIL")
        self.assertEqual(r["exit_code"], 1)

    def test_peak_unknown_not_invented_and_not_verdict_item(self):
        # 未给峰值/纹波：只说明直流筛查范围，不凭空制造瞬态值；不影响判定
        r = analyze(design(vin=(12.0, 12.0), checks=("feedback",)))
        op = r["checks"]["operating_conditions"]
        it = find_item(op["items"], "input_voltage_peak")
        self.assertEqual(it["status"], "UNDETERMINED")
        self.assertIs(it.get("participates_in_verdict"), False)
        self.assertEqual(it["value_v"]["basis"], "dc_screening_only")
        self.assertIsNone(it["value_v"]["vin_peak_v"])
        self.assertIn("不凭空制造", it["note"])
        self.assertEqual(op["status"], "PASS")
        self.assertEqual(r["status"], "PASS")
        self.assertEqual(r["exit_code"], 0)
        self.assertNotIn("input_peak_v", op)


class TestDielectricClassification(unittest.TestCase):
    def test_classifier_positive_negative_unknown_conflict(self):
        for s in ("X7R", "x7r", "MLCC", "ceramic", "C0G", "X5R", "ceramic X7R"):
            self.assertEqual(buck._classify_dielectric(s), "ceramic", s)
        for s in ("electrolytic", "Aluminum electrolytic", "tantalum", "film", "polymer"):
            self.assertEqual(buck._classify_dielectric(s), "other", s)
        # 明确否定陶瓷 → 非陶瓷（其余），不算陶瓷正例
        for s in ("non-ceramic", "nonceramic", "not ceramic", "non ceramic",
                  "ceramic-free", "ceramic free", "without ceramic", "non-ceramic electrolytic"):
            self.assertEqual(buck._classify_dielectric(s), "other", s)
        # unknown / 冲突 / 无法识别 / 否定非陶瓷 → None（未定）
        for s in ("unknown", "unspecified", "unconfirmed", "", "?", "n/a",
                  "X7R/electrolytic", "ceramic or electrolytic", "not electrolytic",
                  "X7R (non-ceramic)", "not specified"):
            self.assertIsNone(buck._classify_dielectric(s), s)

    def test_integration_negation_and_conflict_never_pass(self):
        def status_with(dielectric):
            in_caps = [{"capacitance_f": 22e-6, "voltage_rating_v": 35.0,
                        "effective_capacitance_f": 15e-6, "dielectric": dielectric}]
            r = analyze(design(vin=(12.0, 12.0), checks=("capacitors",),
                               delta=0.4, in_caps=in_caps, out_caps=good_out_caps()))
            it = find_item(r["checks"]["capacitors"]["items"], "input_effective_capacitance")
            return it["status"], it, r
        s, _, _ = status_with("X7R")
        self.assertEqual(s, "PASS")
        for med in ("electrolytic", "non-ceramic", "not ceramic"):
            s, it, _ = status_with(med)
            self.assertEqual(s, "FAIL", med)
            self.assertIn("参考建议不满足", it["note"])
        for med in ("unknown", "unspecified", "X7R/electrolytic"):
            s, it, r = status_with(med)
            self.assertEqual(s, "UNDETERMINED", med)
            self.assertIn("介质", it["note"])
            self.assertIn("不能确认", it["note"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
