#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""V0.8 离线回归：42A vendored 复算、真实约束 policy、空间预检、前后对比、plan 预演、报告 widen 负载与文案修正。

不启动 EDA、不写工程、不删除目录。真实改板/回退证据由交付时 `verify/widen_cli.py` 在隔离副本上执行并归档。
"""
import base64
import copy
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for p in (HERE, os.path.join(ROOT, "verify")):
    if p not in sys.path:
        sys.path.insert(0, p)

import power_tree_cli as ptcli  # noqa: E402
import widen_precheck as wp  # noqa: E402
import widen_diff as wd  # noqa: E402
import widen_cli as wc  # noqa: E402
from v07_report import generator as gen  # noqa: E402

FIX = os.path.join(HERE, "fixtures")
SNAP_B = os.path.join(FIX, "v05_case_b_snapshot.json")
CFG_B = os.path.join(FIX, "v05_case_b_config.json")
SPEC_B = os.path.join(FIX, "v06_case_b_load_spec.json")
VENDOR = os.path.join(ROOT, "verify", "vendor", "width42a")
TEMPLATE = os.path.join(ROOT, "verify", "v07_report", "template.html")
NE_ID = "98fadfac86941945"
PE_ID = "e4c7fd2d298189f4"


def lj(p):
    with open(p, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def wj(p, o):
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        json.dump(o, f, ensure_ascii=False, indent=2)
    return p


def tmpdir(tag):
    d = tempfile.mkdtemp(prefix="v08_%s_" % tag)
    return d


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def base_policy():
    return lj(os.path.join(VENDOR, "policy.json"))


def precheck_args(policy):
    return {"policy": policy, "copper_thickness_um": 35.0, "widths_mil": policy["widths_mil"],
            "max_width_mil": policy["max_width_mil"]}


def rank_via_vendor(snap_path, res_path, policy_path, out_path=None):
    return wc.run_vendor_rank(snap_path, res_path, policy_path, python_exe=sys.executable, out_path=out_path)


def analyze(snap_path, out_dir, spec_path=SPEC_B, tag="res"):
    res, meta = ptcli.run_pipeline(snap_path, CFG_B, load_spec_path=spec_path)
    return res, meta


def blocked_snapshot(base):
    """在案例 B 真实快照副本上模拟受阻版：锁定 PE0005 + 同层近距离障碍线（与受阻版隔离副本真实结构一致）。"""
    s = copy.deepcopy(base)
    for l in s["lines"]:
        if l["id"] == PE_ID:
            l["locked"] = True
    s["lines"].append({"id": "1be9eb85b31ecd89", "net": "", "layer": 1, "x1": 1100, "y1": 325, "x2": 1600, "y2": 325,
                       "width": 10, "locked": False})
    return s


BLOCKED_EXTRA = {"protected_ids": [],
                 "keepout_regions": [{"name": "v08_test_keepout", "x1": 900, "y1": 200, "x2": 1700, "y2": 300, "layer": 2}]}


class Vendor42ATests(unittest.TestCase):
    def test_01_vendor_original_bytes(self):
        expect = {
            "rank_width.py": ("81c8e57299374e0b1ed620433ef9c0d25d766d19f8b5716ae4af9329da99477d", 6398),
            "policy.json": ("fda610e3aa204a256526a52dd6fa635761881115e3477bac89ab4ed370bda92a", 148),
            "test_rank.py": ("ac43b086054ed8ca6249616984b5e5f6cc4bed424d1a13089b6c49dc2f5415d2", 1382),
            "case_b_candidate.json": ("fec8e9bd1d692cdc4b116f0475b3171a0f515c73f54f64af369610b1c504ffc4", 2306),
            "README_42A.md": ("f0af1d3e213a2ed2b7163ceb44c6e04564a3e94d6eeb51e2bdcedc7a9d77a13d", 1664),
            "review_browser.cjs": ("f64ac54a6c362c501ba1466f7814e286d1362dc5887943da9bb7903e36e76610", 1898),
        }
        for name, (h, size) in expect.items():
            p = os.path.join(VENDOR, name)
            self.assertEqual(os.path.getsize(p), size, name)
            self.assertEqual(sha(p), h, name)
        self.assertIn("a4509ff12f57fa1f10faaf0bf9dc5400e1036cbcb86739e3a6302c14f0fd8c28", open(os.path.join(VENDOR, "PROVENANCE.md"), encoding="utf-8").read())

    def test_02_vendor_self_test_8_checks(self):
        d = tmpdir("selftest")
        shutil.copyfile(SNAP_B, os.path.join(d, "snapshot.json"))
        res, meta = analyze(os.path.join(d, "snapshot.json"), d)
        wj(os.path.join(d, "result.json"), res)
        p = subprocess.run([sys.executable, "-B", os.path.join(VENDOR, "test_rank.py"), d],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("8 offline checks OK", p.stdout)


class Baseline42ARankTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.td = tmpdir("rank")
        cls.snap_path = os.path.join(cls.td, "snapshot.json")
        shutil.copyfile(SNAP_B, cls.snap_path)
        cls.snap = lj(cls.snap_path)
        cls.res, cls.meta = analyze(cls.snap_path, cls.td)
        cls.res_path = wj(os.path.join(cls.td, "result.json"), cls.res)
        cls.pol = base_policy()
        cls.pol_path = os.path.join(cls.td, "policy.json")
        cls.rank, _, _, cls.rc = rank_via_vendor(cls.snap_path, cls.res_path, cls.pol_path if os.path.isfile(cls.pol_path) else wj(cls.pol_path, cls.pol))

    def test_01_rank_preview_only_994_one_option(self):
        r = self.rank
        self.assertEqual(self.rc, 0)
        self.assertEqual(r["status"], "PREVIEW_ONLY")
        self.assertEqual(r["tested"], 994)
        self.assertEqual(len(r["options"]), 1)
        self.assertFalse(r["geometry_checked"])
        self.assertFalse(r["write_authorized"])
        opt = r["options"][0]
        edits = {e["id"]: e for e in opt["edits"]}
        self.assertEqual(set(edits), {NE_ID, PE_ID})
        for eid, edge in ((NE_ID, "NE0005"), (PE_ID, "PE0005")):
            self.assertEqual(edits[eid]["was_mil"], 25.0)
            self.assertEqual(edits[eid]["target_mil"], 50.0)
            self.assertEqual(edits[eid]["edge_ids"], [edge])
        after = {(a["case"], a["load"]): a for a in opt["after"]}
        self.assertAlmostEqual(after[("双开", "B")]["margin_mv"], 6.0, places=6)
        self.assertAlmostEqual(after[("双开", "B")]["low_v"], 4.856, places=9)
        self.assertAlmostEqual(after[("仅B", "B")]["low_v"], 4.866, places=9)
        self.assertAlmostEqual(after[("双开", "A")]["low_v"], 4.8775, places=9)

    def test_02_rank_single_segment_insufficient_and_protected(self):
        p2 = dict(self.pol, max_edits=1)
        p2_path = wj(os.path.join(self.td, "p_single.json"), p2)
        r2, _, _, _ = rank_via_vendor(self.snap_path, self.res_path, p2_path)
        self.assertEqual(r2["status"], "NO_MATCH_IN_GRID")
        p3 = dict(self.pol, protected_ids=[PE_ID])
        r3, _, _, _ = rank_via_vendor(self.snap_path, self.res_path, wj(os.path.join(self.td, "p_prot.json"), p3))
        self.assertEqual(r3["status"], "NO_MATCH_IN_GRID")
        self.assertGreater(r3["tested"], 0)

    def test_03_derive_policy_real_constraints_and_blocked_rank(self):
        pol, cons = wp.derive_policy(self.snap, self.pol, {})
        self.assertEqual(pol["protected_ids"], [])
        self.assertEqual(cons["locked_ids"], [])
        self.assertEqual(cons["counts"]["lines"], 10)
        self.assertEqual(cons["counts"]["copper_pours"], 0)
        bsnap = blocked_snapshot(self.snap)
        bpol, bcons = wp.derive_policy(bsnap, self.pol, BLOCKED_EXTRA)
        self.assertEqual(bcons["locked_ids"], [PE_ID])
        self.assertEqual(bcons["keepout_intersecting_ids"], [NE_ID])
        self.assertEqual(bpol["protected_ids"], sorted([NE_ID, PE_ID]))
        bres, _ = analyze(wj(os.path.join(self.td, "bsnap.json"), bsnap), self.td)
        bres_path = wj(os.path.join(self.td, "bres.json"), bres)
        bpol_path = wj(os.path.join(self.td, "bpol.json"), bpol)
        r, _, _, _ = rank_via_vendor(os.path.join(self.td, "bsnap.json"), bres_path, bpol_path)
        self.assertEqual(r["status"], "NO_MATCH_IN_GRID")
        self.assertEqual(r["tested"], 599)


class PrecheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.snap = lj(SNAP_B)
        cls.pol = base_policy()
        cls.edits = [{"id": NE_ID, "net": "GND", "layer": 2, "from_mil": 25, "target_mil": 50},
                     {"id": PE_ID, "net": "VIN", "layer": 1, "from_mil": 25, "target_mil": 50}]

    def test_01_wide_baseline_passes_with_rules_used(self):
        pre = wp.precheck(self.snap, self.edits, precheck_args(self.pol))
        self.assertEqual(pre["status"], "PRECHECK_PASS")
        self.assertTrue(pre["all_accepted"])
        self.assertEqual(pre["accepted_count"], 2)
        self.assertFalse(pre["write_authorized"])
        self.assertAlmostEqual(pre["rules"]["clearance_mil"]["track_track"], 4.0157, places=3)
        self.assertAlmostEqual(pre["rules"]["clearance_mil"]["track_outline"], 11.8, places=2)
        for r in pre["edits"]:
            self.assertEqual(r["decision"], "ACCEPT")
            g = r["geometry"]
            self.assertGreater(g["min_gap_mil"], 30.0)
            self.assertTrue(g["board"]["ok"])
            self.assertFalse(g["copper_pours_checked"])

    def test_02_locked_protected_narrow_overmax_width(self):
        bsnap = blocked_snapshot(self.snap)
        pre = wp.precheck(bsnap, [{"id": PE_ID, "net": "VIN", "layer": 1, "from_mil": 25, "target_mil": 50}],
                          dict(precheck_args(self.pol), protected_ids=[], keepout_regions=[]))
        codes = [x["code"] for x in pre["edits"][0]["reasons"]]
        self.assertEqual(pre["status"], "PRECHECK_REJECT")
        self.assertIn("LOCKED", codes)
        self.assertIn("CLEARANCE_TRACK", codes)
        self.assertAlmostEqual(pre["edits"][0]["geometry"]["min_gap_mil"], -5.0, places=6)
        # 缩窄 / 原地 / 超上限 / 不在宽度表
        cases = [({"id": NE_ID, "net": "GND", "layer": 2, "from_mil": 25, "target_mil": 25}, "NOT_WIDENING"),
                 ({"id": NE_ID, "net": "GND", "layer": 2, "from_mil": 25, "target_mil": 20}, "NOT_WIDENING"),
                 ({"id": NE_ID, "net": "GND", "layer": 2, "from_mil": 25, "target_mil": 60}, "OVER_MAX_WIDTH"),
                 ({"id": NE_ID, "net": "GND", "layer": 2, "from_mil": 25, "target_mil": 33}, "WIDTH_NOT_ALLOWED")]
        for e, want in cases:
            r = wp.precheck(self.snap, [e], precheck_args(self.pol))["edits"][0]
            self.assertEqual(r["decision"], "REJECT", e)
            self.assertIn(want, [x["code"] for x in r["reasons"]], (e, r["reasons"]))

    def test_03_identity_mismatch_and_unknown_id(self):
        for bad, code in (
            ({"id": "deadbeef00000000", "net": "GND", "layer": 2, "from_mil": 25, "target_mil": 50}, "NOT_FOUND"),
            ({"id": NE_ID, "net": "VIN", "layer": 2, "from_mil": 25, "target_mil": 50}, "NET_MISMATCH"),
            ({"id": NE_ID, "net": "GND", "layer": 1, "from_mil": 25, "target_mil": 50}, "LAYER_MISMATCH"),
            ({"id": NE_ID, "net": "GND", "layer": 2, "from_mil": 30, "target_mil": 50}, "WIDTH_MISMATCH"),
        ):
            r = wp.precheck(self.snap, [bad], precheck_args(self.pol))["edits"][0]
            self.assertEqual(r["decision"], "REJECT")
            self.assertIn(code, [x["code"] for x in r["reasons"]], (bad, r["reasons"]))

    def test_04_keepout_reject(self):
        pre = wp.precheck(self.snap, [{"id": NE_ID, "net": "GND", "layer": 2, "from_mil": 25, "target_mil": 50}],
                          dict(precheck_args(self.pol), keepout_regions=BLOCKED_EXTRA["keepout_regions"]))
        r = pre["edits"][0]
        codes = [x["code"] for x in r["reasons"]]
        self.assertEqual(r["decision"], "REJECT")
        self.assertIn("PROTECTED", codes)
        self.assertIn("KEEPOUT", codes)
        # 层不匹配的禁改区不应命中（顶层禁改区不拦底层 NE0005）
        pre2 = wp.precheck(self.snap, [{"id": NE_ID, "net": "GND", "layer": 2, "from_mil": 25, "target_mil": 50}],
                           dict(precheck_args(self.pol), keepout_regions=[{"name": "top_only", "x1": 900, "y1": 200, "x2": 1700, "y2": 300, "layer": 1}]))
        self.assertEqual(pre2["status"], "PRECHECK_PASS")

    def test_05_board_outline_reject(self):
        snap = copy.deepcopy(self.snap)
        for l in snap["lines"]:
            if l["id"] == NE_ID:
                l["y1"] = l["y2"] = 12.0
        pre = wp.precheck(snap, [{"id": NE_ID, "net": "GND", "layer": 2, "from_mil": 25, "target_mil": 50}], precheck_args(self.pol))
        r = pre["edits"][0]
        self.assertEqual(r["decision"], "REJECT")
        self.assertIn("BOARD_OUTSIDE", [x["code"] for x in r["reasons"]])

    def test_06_unknown_rule_and_bad_snapshot_rejected(self):
        snap = copy.deepcopy(self.snap)
        snap.pop("ruleConfig")
        pre = wp.precheck(snap, self.edits, precheck_args(self.pol))
        self.assertEqual(pre["status"], "PRECHECK_REJECT")
        self.assertFalse(pre["all_accepted"])
        self.assertTrue(pre["global_reasons"])
        self.assertEqual(pre["refused_count"], 2)
        # 不支持的铜厚 → 未知即拒绝
        pre2 = wp.precheck(self.snap, self.edits, dict(precheck_args(self.pol), copper_thickness_um=55.0))
        self.assertFalse(pre2["all_accepted"])
        self.assertIn("UNKNOWN_RULE", [x["code"] for x in pre2["edits"][0]["reasons"]])
        # 快照缺 lines 列表 → BLOCKED
        snap3 = copy.deepcopy(self.snap)
        snap3.pop("lines")
        pre3 = wp.precheck(snap3, self.edits, precheck_args(self.pol))
        self.assertEqual(pre3["status"], "BLOCKED")
        self.assertFalse(pre3["all_accepted"])

    def test_07_policy_protected_integration(self):
        bsnap = blocked_snapshot(self.snap)
        pre = wp.precheck(bsnap, self.edits, dict(precheck_args(self.pol), protected_ids=[PE_ID], keepout_regions=[]))
        self.assertEqual(pre["status"], "PRECHECK_REJECT")
        # 两项中仅一项被拒，整组不接受（全有或全无）
        dec = {r["edit"]["id"]: r["decision"] for r in pre["edits"]}
        self.assertEqual(dec, {NE_ID: "ACCEPT", PE_ID: "REJECT"})
        self.assertFalse(pre["all_accepted"])


class DiffTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.td = tmpdir("diff")
        cls.snap_b = lj(SNAP_B)
        cls.snap_b_path = os.path.join(cls.td, "b.json")
        wj(cls.snap_b_path, cls.snap_b)
        cls.res_b, _ = analyze(cls.snap_b_path, cls.td)
        cls.snap_a = copy.deepcopy(cls.snap_b)
        for l in cls.snap_a["lines"]:
            if l["id"] in (NE_ID, PE_ID):
                l["width"] = 50
        cls.snap_a_path = os.path.join(cls.td, "a.json")
        wj(cls.snap_a_path, cls.snap_a)
        cls.res_a, _ = analyze(cls.snap_a_path, cls.td)

    def test_01_planned_change_passes_all_checks(self):
        d = wd.compare(self.snap_b, self.snap_a, self.res_b, self.res_a, expected_edit_ids=[NE_ID, PE_ID])
        self.assertTrue(d["ok"], d["checks"])
        ck = d["checks"]
        self.assertEqual(ck["changed_line_ids"], sorted([NE_ID, PE_ID]))
        self.assertTrue(ck["planned_lines_only_changed"] and ck["pads_equal"] and ck["components_equal"] and ck["vias_equal"])
        self.assertTrue(ck["polylines_equal"] and ck["board_outline_unchanged"] and ck["locked_unchanged"])
        self.assertTrue(ck["no_new_drc_violations"] and ck["no_new_ratlines"] and ck["all_enabled_cases_pass"])
        self.assertTrue(ck["no_load_worsened"] and ck["electrical_improved"] and ck["endpoints_unchanged"] and ck["config_unchanged"])
        self.assertEqual(ck["engineering_before"], "FAIL")
        self.assertEqual(ck["engineering_after"], "PASS")
        cases = {c["case"]: c for c in d["electrical"]["cases"]}
        self.assertEqual(cases["仅A"]["after_case_verdict"], "PASS")
        b_loads = {l["load"]: l for l in cases["双开"]["loads"]}
        self.assertAlmostEqual(b_loads["B"]["before_drop_mv"], 118.0, places=6)
        self.assertAlmostEqual(b_loads["B"]["after_drop_mv"], 94.0, places=6)
        self.assertAlmostEqual(b_loads["B"]["before_terminal_v"], 4.832, places=9)
        self.assertAlmostEqual(b_loads["B"]["after_terminal_v"], 4.856, places=9)
        self.assertAlmostEqual(b_loads["B"]["margin_change_mv"], 24.0, places=6)
        self.assertAlmostEqual(b_loads["A"]["after_terminal_v"], 4.8775, places=9)
        self.assertEqual({e["edge_id"] for e in d["electrical"]["edge_changes"]}, {"PE0005", "NE0005"})
        self.assertEqual(d["geometry"]["board_outline_equal"], True)
        self.assertEqual(d["drc"]["new_violation_count"], 0)

    def test_02_negative_unplanned_change_drc_ratline(self):
        snap_a = copy.deepcopy(self.snap_a)
        for l in snap_a["lines"]:
            if l["id"] == "93e1f086bcf1e3ba":
                l["width"] = 45
        d = wd.compare(self.snap_b, snap_a, self.res_b, self.res_a, expected_edit_ids=[NE_ID, PE_ID])
        self.assertFalse(d["ok"])
        self.assertFalse(d["checks"]["planned_lines_only_changed"])
        self.assertTrue(d["checks"]["line_endpoints_net_layer_unchanged"])  # 只改宽度，端点/网络/层不变
        snap_drc = copy.deepcopy(self.snap_a)
        snap_drc["drc"] = dict(snap_drc["drc"], violations=[{"type": "clearance", "id": "v1"}], totalCount=1, failedItems=1, state="failed")
        d2 = wd.compare(self.snap_b, snap_drc, self.res_b, self.res_a, expected_edit_ids=[NE_ID, PE_ID])
        self.assertFalse(d2["ok"])
        self.assertFalse(d2["checks"]["no_new_drc_violations"])
        self.assertEqual(d2["drc"]["new_violation_count"], 1)
        snap_rat = copy.deepcopy(self.snap_a)
        snap_rat["ratlines"] = [{"net": "GND", "x1": 1, "y1": 2, "x2": 3, "y2": 4}]
        d3 = wd.compare(self.snap_b, snap_rat, self.res_b, self.res_a, expected_edit_ids=[NE_ID, PE_ID])
        self.assertFalse(d3["checks"]["no_new_ratlines"])
        self.assertFalse(d3["ok"])

    def test_03_negative_worsened_load(self):
        # 对比基线 vs 基线自己（无改善）→ 必须判未通过
        d = wd.compare(self.snap_b, self.snap_b, self.res_b, self.res_b, expected_edit_ids=[NE_ID, PE_ID])
        self.assertFalse(d["checks"]["electrical_improved"])
        self.assertFalse(d["checks"]["planned_lines_only_changed"])
        self.assertFalse(d["ok"])


class PlanAndReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.td = tmpdir("plan")
        cls.snap = lj(SNAP_B)
        cls.snap_path = os.path.join(cls.td, "snap.json")
        wj(cls.snap_path, cls.snap)
        cls.res, cls.meta = analyze(cls.snap_path, cls.td)
        cls.pol = base_policy()

    def make_baseline_dir(self, tag, snapshot, result):
        d = os.path.join(self.td, tag)
        os.makedirs(d, exist_ok=True)
        sp = wj(os.path.join(d, "snapshot_baseline.json"), snapshot)
        # result.input.snapshot_sha256 必须等于新快照哈希
        r2 = copy.deepcopy(result)
        h = sha(sp)
        r2["input"]["snapshot_sha256"] = h
        r2["voltage_assessment"]["binding"]["snapshot_sha256"] = h
        wj(os.path.join(d, "result_baseline.json"), r2)
        return d

    def test_01_plan_preview_ready_wide(self):
        bd = self.make_baseline_dir("wide", self.snap, self.res)
        plan = wc.build_plan(bd, os.path.join(VENDOR, "policy.json"), None, 35.0, sys.executable, os.path.join(self.td, "out_wide"))
        self.assertEqual(plan["status"], "PLAN_READY_PREVIEW_ONLY")
        self.assertFalse(plan["write_authorized"])
        self.assertTrue(plan["requires_explicit_apply"])
        self.assertEqual({e["id"] for e in plan["accepted_edits"]}, {NE_ID, PE_ID})
        self.assertEqual(plan["precheck"]["accepted_count"], 2)
        self.assertEqual(plan["policy_resolved"]["protected_ids"], [])
        self.assertEqual(plan["policy_resolved"]["derivation"]["locked_ids"], [])
        self.assertEqual(plan["rank"]["status"], "PREVIEW_ONLY")
        self.assertFalse(plan["rank"]["geometry_checked"])
        self.assertFalse(plan["rank"]["write_authorized"])

    def test_02_plan_blocked_copy_no_rank_candidate(self):
        bsnap = blocked_snapshot(self.snap)
        sp = os.path.join(self.td, "b_snap.json")
        wj(sp, bsnap)
        bres, _ = analyze(sp, self.td)
        bd = self.make_baseline_dir("blocked", bsnap, bres)
        cpath = wj(os.path.join(self.td, "constraints.json"), BLOCKED_EXTRA)
        plan = wc.build_plan(bd, os.path.join(VENDOR, "policy.json"), cpath, 35.0, sys.executable, os.path.join(self.td, "out_blocked"))
        self.assertEqual(plan["status"], "NO_RANK_CANDIDATE")
        self.assertEqual(plan["accepted_edits"], [])
        self.assertFalse(plan["write_authorized"])
        self.assertEqual(plan["policy_resolved"]["protected_ids"], sorted([NE_ID, PE_ID]))
        self.assertEqual(plan["precheck"], None)

    def test_03_plan_precheck_rejects_clearance_candidate(self):
        # 仅加物理障碍（不锁定、不设禁改区）：42A 仍给出候选，空间预检必须拒绝，计划不得 ready
        snap = copy.deepcopy(self.snap)
        snap["lines"].append({"id": "1be9eb85b31ecd89", "net": "", "layer": 1, "x1": 1100, "y1": 325,
                              "x2": 1600, "y2": 325, "width": 10, "locked": False})
        sp = os.path.join(self.td, "obs_snap.json")
        wj(sp, snap)
        res, _ = analyze(sp, self.td)
        bd = self.make_baseline_dir("obs", snap, res)
        plan = wc.build_plan(bd, os.path.join(VENDOR, "policy.json"), None, 35.0, sys.executable, os.path.join(self.td, "out_obs"))
        self.assertEqual(plan["rank"]["status"], "PREVIEW_ONLY")
        self.assertEqual(plan["status"], "PRECHECK_REJECT")
        self.assertEqual([e["id"] for e in plan["accepted_edits"]], [NE_ID])
        pre = lj(os.path.join(self.td, "out_obs", "precheck.json"))
        rej = [r for r in pre["edits"] if r["decision"] == "REJECT"]
        self.assertEqual([r["edit"]["id"] for r in rej], [PE_ID])
        self.assertIn("CLEARANCE_TRACK", [x["code"] for x in rej[0]["reasons"]])

    def test_04_generator_widen_payload_and_redaction(self):
        snap_after = copy.deepcopy(self.snap)
        for l in snap_after["lines"]:
            if l["id"] in (NE_ID, PE_ID):
                l["width"] = 50
        sp = os.path.join(self.td, "after_snap.json")
        wj(sp, snap_after)
        res_a, meta_a = analyze(sp, self.td)
        diff = wd.compare(self.snap, snap_after, self.res, res_a, expected_edit_ids=[NE_ID, PE_ID])
        widen = {"schema": "voltreach.v08.widen.v1", "precheck": {"status": "PRECHECK_PASS"},
                 "apply": {"status": "APPLIED_AND_REOPENED"}, "diff": diff, "local_file": "C:/secret/board.eprj3"}
        p0 = gen.build_payload(self.res, self.snap, snapshot_sha256=sha(self.snap_path))
        self.assertNotIn("widen", p0)
        p1 = gen.build_payload(res_a, snap_after, snapshot_sha256=sha(sp), widen=widen)
        self.assertIn("widen", p1)
        self.assertNotIn("C:/secret", json.dumps(p1, ensure_ascii=False))
        hp = os.path.join(self.td, "report_widen.html")
        info = gen.write_report(hp, res_a, snap_after, snapshot_sha256=sha(sp), widen=widen)
        html = open(hp, encoding="utf-8").read()
        mb = re.search(r'REPORT_B64="([A-Za-z0-9+/=]+)"', html)
        ms = re.search(r'REPORT_SHA256="([0-9a-f]{64})"', html)
        self.assertTrue(mb and ms)
        raw = base64.b64decode(mb.group(1))
        self.assertEqual(hashlib.sha256(raw).hexdigest(), ms.group(1))
        payload = json.loads(raw.decode("utf-8"))
        self.assertEqual(payload["widen"]["schema"], "voltreach.v08.widen.v1")
        self.assertTrue(payload["widen"]["diff"]["ok"])
        self.assertIn("w08card", html)
        self.assertIn("renderWiden", html)
        self.assertNotIn("C:/secret", payload["widen"].get("local_file", ""))
        self.assertEqual(info["size"], os.path.getsize(hp))

    def test_05_template_copy_fix_static(self):
        t = open(TEMPLATE, encoding="utf-8").read()
        for s in ("继续增流时先触限", "已达边界", "电压越限", 'data-chip="current-violation"', "电流违规", "currentViolationByLoad", "prefix==='voltage'", "电压", "先触限"):
            self.assertIn(s, t)
        self.assertNotIn("'试算触限'", t)
        self.assertNotIn("warnLabel||'最先触限'", t)
        self.assertIn("function touchChipText", t)


class GuardTests(unittest.TestCase):
    def test_01_isolated_project_guard(self):
        old = wc.ISOLATED_ROOT
        td = tmpdir("guard")
        try:
            wc.ISOLATED_ROOT = os.path.realpath(td)
            root = wc.ISOLATED_ROOT
            good_dir = os.path.join(root, "VoltReach V0.8 案例C 测试 隔离副本")
            os.makedirs(good_dir)
            good = os.path.join(good_dir, "x.eprj3")
            open(good, "w").write("{}")
            self.assertTrue(wc.assert_isolated_project(good).lower().endswith("x.eprj3"))
            for bad in (os.path.join(root, "VoltReach V0.5 案例B 最终验收工程", "a.eprj3"),
                        os.path.join(root, "普通工程", "a.eprj3"),
                        os.path.join(root, "VoltReach V0.5 案例B 最终验收工程 隔离副本", "a.eprj3"),
                        os.path.join(root, "某 隔离副本", "a.txt"),
                        os.path.join(root, "缺失 隔离副本", "a.eprj3")):
                with self.assertRaises(ValueError, msg=bad):
                    wc.assert_isolated_project(bad)
            self.assertIn("act/widen.js", open(os.path.join(ROOT, "verify", "widen_cli.py"), encoding="utf-8").read())  # 仅注释声明禁用
            js = open(os.path.join(ROOT, "verify", "pcb_js", "widen_local.js"), encoding="utf-8").read()
            self.assertIn("pcb_PrimitiveLine.modify", js)
            self.assertNotIn("pcb_PrimitiveLine.create", js)
            self.assertNotIn("pcb_PrimitiveLine.delete", js)
            self.assertNotIn(".delete(", js)
            self.assertIn("injectFailAtEdit", js)
        finally:
            wc.ISOLATED_ROOT = old

    def test_02_snapshot_core_ignores_container_uuid_and_library_uuid(self):
        s1 = lj(SNAP_B)
        s2 = copy.deepcopy(s1)
        s2["project"]["uuid"] = "f" * 64
        for c in s2["components"]:
            c["footprint"]["libraryUuid"] = "e" * 64
        ok, diffs = wc.snapshot_core_equal(s1, s2)
        self.assertFalse(ok)
        self.assertEqual(diffs, ["project_uuid"])  # footprint.libraryUuid 属容器 UUID，不计入板几何差异
        ok2, diffs2 = wc.snapshot_core_equal(s1, s2, ignore_project=True)
        self.assertTrue(ok2, diffs2)
        s2["components"][0]["x"] = 999
        ok4, diffs4 = wc.snapshot_core_equal(s1, s2, ignore_project=True)
        self.assertFalse(ok4)
        self.assertEqual(diffs4, ["components"])
        s3 = copy.deepcopy(s1)
        s3["lines"][0]["width"] = 99
        ok3, diffs3 = wc.snapshot_core_equal(s1, s3, ignore_project=True)
        self.assertFalse(ok3)
        self.assertEqual(diffs3, ["lines"])


if __name__ == "__main__":
    unittest.main()
