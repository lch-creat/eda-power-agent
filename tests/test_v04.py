#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""V0.4 原理图转 PCB 布局/布线校验回归测试（纯离线，不启动 EDA）。

覆盖：
  * 计划离线几何：11 器件/26 焊盘/6 网/25 接入引脚 + U1.5 空；51 显式直铜段/7 通孔；
    同层异网间距、必做路径、公共/分支在计划层面自洽
  * 回读校验：布局、引脚-焊盘映射、实际铜几何连通、VOUT/GND 路径与公共/分支、DRC 完整性
  * 离线反例：漏一条 GND 返回路径、连接器正负端映射错误、跨层无过孔、DRC 不完整/未运行
  * 同步核对：11 器件/26 焊盘/6 网/25 脚 + U1.5 空；缺件/错网反例
"""
import copy
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VERIFY = os.path.join(ROOT, "verify")
if VERIFY not in sys.path:
    sys.path.insert(0, VERIFY)

import pcb_plan as pp  # noqa: E402
import pcb_compare as pc  # noqa: E402


def _good_snapshot(plan):
    comps, pads = [], []
    for i, des in enumerate(sorted(plan["placement"])):
        p = plan["placement"][des]
        cid = "c%015d" % (i + 1)
        comps.append({"id": cid, "designator": des, "name": des, "layer": 1, "x": p["x"], "y": p["y"],
                      "rotation": p["rotation"], "footprint": {"name": plan["expected_footprints"][des]}})
        for pin in sorted(pp.PAD_CATALOG[des], key=lambda s: int(s)):
            pw = pp.pad_world(des, pin)
            pads.append({"id": cid + "e" + pin, "padNumber": pin, "net": pp.pin_net(des + "." + pin) or "", "layer": pw["layer"],
                         "x": pw["x"], "y": pw["y"], "rotation": pw["rotation"],
                         "pad": [pw["shape"], pw["size"][0], pw["size"][1], 0], "hole": pw["hole"]})
    outline = plan["board"]["outline"]
    poly = []
    for i, pt in enumerate(outline):
        if i:
            poly.append("L")
        poly.extend([pt[0], pt[1]])
    poly.extend(["L", outline[0][0], outline[0][1]])
    snap = {
        "ok": True, "errors": [], "docReady": True,
        "project": {"uuid": "proj-uuid", "friendlyName": "Synthetic V0.4", "name": "/Synthetic V0.4"},
        "pcb": {"uuid": "pcb-uuid", "name": "PCB1"},
        "components": comps, "pads": pads,
        "lines": [{"id": "L" + t["id"], "net": t["net"], "layer": t["layer"], "x1": t["x1"], "y1": t["y1"],
                   "x2": t["x2"], "y2": t["y2"], "width": t["width"]} for t in plan["tracks"]],
        "vias": [{"id": "V" + v["id"], "net": v["net"], "x": v["x"], "y": v["y"], "hole": v["hole"],
                  "diameter": v["diameter"], "viaType": 0} for v in plan["vias"]],
        "polylines": [{"id": "P1", "net": None, "layer": 11, "width": 10, "polygon": poly}],
        "ratlines": [],
        "net_names": sorted(plan["expected_pin_nets"].keys()),
        "stackup": {"unit": "mil", "totalThickness": 62.993, "layers": []},
        "layers": [{"id": 1, "name": "Top Layer", "type": "SIGNAL", "locked": False},
                   {"id": 2, "name": "Bottom Layer", "type": "SIGNAL", "locked": False}],
        "ruleName": "JLCPCB Capability(Two Layers Board)",
        "drc": {"executed": True, "state": "passed", "totalCount": 0, "failedItems": 0, "violations": [], "groups": []},
    }
    return snap


def _good_sync(plan):
    before = _good_snapshot(plan)
    before["components"], before["pads"], before["lines"], before["vias"], before["polylines"] = [], [], [], [], []
    after = _good_snapshot(plan)
    after["components"], after["pads"], after["lines"], after["vias"], after["polylines"] = (
        copy.deepcopy(after["components"]), copy.deepcopy(after["pads"]), [], [], [])
    after["drc"] = {"executed": False, "skipped": True}
    return before, after


class V04PlanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan = pp.build_plan()
        cls.ok, cls.geom = pp.offline_checks(cls.plan)

    def test_plan_offline_pass(self):
        self.assertTrue(self.ok, self.geom.get("errors"))
        self.assertEqual(self.geom["wire_count"], 51)
        self.assertEqual(self.geom["top_tracks"], 33)
        self.assertEqual(self.geom["bottom_tracks"], 18)
        self.assertEqual(self.geom["via_count"], 7)
        self.assertEqual(self.geom["pad_count"], 26)
        self.assertEqual(self.geom["component_count"], 11)
        self.assertEqual(self.geom["errors"], [])
        self.assertTrue(all(self.geom["required_paths"].values()))

    def test_pin_table_matches_v031_and_open_pin(self):
        self.assertTrue(self.plan["meta"]["pin_table_matches_sch_v031"])
        self.assertEqual(sorted(self.plan["expected_pin_nets"].keys()),
                         ["BOOT", "FB", "GND", "SW", "VIN", "VOUT"])
        self.assertEqual(sum(len(v) for v in self.plan["expected_pin_nets"].values()), 25)
        pads = {p["designator"] + "." + p["pin"]: p for p in self.plan["expected_pads"]}
        self.assertEqual(len(pads), 26)
        self.assertIsNone(pads["U1.5"]["net"])
        self.assertEqual(self.plan["intentional_open_pins"], ["U1.5"])

    def test_required_routing_goals_exist_in_plan(self):
        tr = self.plan["tracks"]
        # VOUT: L1.2->C3.1->C4.1 主干, 分支经 (2400,680) 到 J2.1 / J3.1
        self.assertTrue(any(t["net"] == "VOUT" and t["layer"] == 1 and (t["x1"], t["y1"], t["x2"], t["y2"]) == (1674.4, 680.0, 1850.0, 680.0) for t in tr))
        self.assertTrue(any(t["net"] == "VOUT" and (t["x1"], t["y1"], t["x2"], t["y2"]) == (2400.0, 1100.0, 2680.0, 1100.0) for t in tr))
        self.assertTrue(any(t["net"] == "VOUT" and (t["x1"], t["y1"], t["x2"], t["y2"]) == (2400.0, 450.0, 2680.0, 450.0) for t in tr))
        # GND 底层：J2.2/J3.2 至输出电容负端；VOUT 采样独立线（12mil）
        self.assertTrue(any(t["net"] == "GND" and t["layer"] == 2 and t["group"] == "GND_return_J2_branch" for t in tr))
        self.assertTrue(any(t["net"] == "GND" and t["layer"] == 2 and t["group"] == "GND_return_J3_branch" for t in tr))
        sense = [t for t in tr if t.get("group") == "VOUT_sense_to_R1"]
        self.assertEqual(len(sense), 3)
        self.assertTrue(all(t["width"] == pp.WIDTH_SIGNAL for t in sense))

    def test_layout_and_route_assumptions_recorded(self):
        tr = self.plan["tracks"]
        self.assertTrue(all(t["layer"] in (1, 2) for t in tr))
        self.assertTrue(all(t["width"] in (pp.WIDTH_SIGNAL, pp.WIDTH_POWER, pp.WIDTH_BOOT_SW) for t in tr))
        self.assertTrue(self.plan["assumptions"]["no_ground_plane_or_pour"])
        self.assertTrue(self.plan["assumptions"]["widths_are_draft_not_current_signoff"])
        self.assertFalse(self.plan["meta"]["production_bom"])
        self.assertEqual(self.plan["board"]["outline"], [[0.0, 0.0], [3000.0, 0.0], [3000.0, 1500.0], [0.0, 1500.0]])
        # 板框为 polyline 层 11；所有通孔为 GND/VIN 且孔径/外径合法
        self.assertEqual(pp.LAYER_BOARD_OUTLINE, 11)
        self.assertTrue(all(v["diameter"] > v["hole"] > 0 for v in self.plan["vias"]))
        self.assertEqual(sorted(set(v["net"] for v in self.plan["vias"])), ["GND", "VIN"])


class V04VerifyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan = pp.build_plan()
        cls.good = _good_snapshot(cls.plan)
        cls.rep = pc.verify_snapshot(cls.good, cls.plan)

    def test_good_snapshot_passes_all_checks(self):
        self.assertTrue(self.rep["overall"]["ok"], self.rep["errors"])
        self.assertEqual(self.rep["overall"]["status"], "PASS")
        self.assertTrue(all(self.rep["checks"].values()))
        self.assertEqual(self.rep["pin_pad_mapping"]["pad_count"], 26)
        self.assertEqual(self.rep["drc"]["verdict"], "clean")
        self.assertTrue(self.rep["drc"]["clean_zero_violations"])
        self.assertEqual(self.rep["ratlines"]["count"], 0)

    def test_vout_and_gnd_common_branch_structure(self):
        v = self.rep["paths"]["vout_branch_structure"]
        self.assertGreater(v["common_length_mil"], 0)
        self.assertGreater(v["branch_J2_length_mil"], 0)
        self.assertGreater(v["branch_J3_length_mil"], 0)
        # 两条 VOUT 分支必须共享从 L1.2 到分支点 (2400,680) 的公共段
        common_ids = set(v["common_segment_ids"])
        for tid in ("Lvout1", "Lvout2", "Lvout3"):
            self.assertIn(tid, common_ids)
        self.assertNotIn("Lvout4", common_ids)
        self.assertNotIn("Lvout5", common_ids)
        self.assertNotIn("Lvout6", common_ids)
        self.assertNotIn("Lvout7", common_ids)
        self.assertIn("Lvout4", set(v["branch_J2_segment_ids"]))
        self.assertIn("Lvout5", set(v["branch_J2_segment_ids"]))
        self.assertIn("Lvout6", set(v["branch_J3_segment_ids"]))
        self.assertIn("Lvout7", set(v["branch_J3_segment_ids"]))
        g = self.rep["paths"]["gnd_return_structure"]
        self.assertGreater(g["common_length_mil"], 0)
        self.assertGreater(g["branch_J2_length_mil"], 0)
        self.assertGreater(g["branch_J3_length_mil"], 0)
        self.assertIn("Lgnd_b_j3", set(g["branch_J3_segment_ids"]))
        self.assertIn("Lgnd_b_j2", set(g["branch_J2_segment_ids"]))
        self.assertTrue(g["also_J2.2_to_C4.2"] and g["also_J3.2_to_C4.2"])

    def test_counterexample_missing_gnd_return_branch(self):
        snap = copy.deepcopy(self.good)
        snap["lines"] = [l for l in snap["lines"] if l["id"] != "Lgnd_b_j3"]
        rep = pc.verify_snapshot(snap, self.plan)
        self.assertFalse(rep["overall"]["ok"])
        self.assertFalse(rep["checks"]["physical_connectivity_ok"])
        self.assertFalse(rep["checks"]["required_paths_ok"])
        self.assertFalse(rep["copper"]["connectivity"]["GND"]["ok"])
        self.assertFalse(rep["required_paths"]["checks"]["GND_J3.2_to_C3.2"])

    def test_counterexample_connector_polarity_mapping_error(self):
        snap = copy.deepcopy(self.good)
        # 交换 J2 两脚网络：正负端映射错误
        j1 = next(p for p in snap["pads"] if p["id"].startswith(next(c["id"] for c in snap["components"] if c["designator"] == "J2")) and p["padNumber"] == "1")
        j2 = next(p for p in snap["pads"] if p["id"].startswith(next(c["id"] for c in snap["components"] if c["designator"] == "J2")) and p["padNumber"] == "2")
        j1["net"], j2["net"] = "GND", "VOUT"
        rep = pc.verify_snapshot(snap, self.plan)
        self.assertFalse(rep["overall"]["ok"])
        self.assertFalse(rep["checks"]["pin_pad_mapping_ok"])
        self.assertFalse(rep["checks"]["physical_connectivity_ok"])
        self.assertTrue(any("J2.1" in e or "J2.2" in e for e in rep["errors"]))

    def test_counterexample_cross_layer_without_via(self):
        snap = copy.deepcopy(self.good)
        # 去掉 VIN 顶层-底层跨接过孔，VIN 的底层跳线与顶层铜断开
        snap["vias"] = [v for v in snap["vias"] if not (v["net"] == "VIN" and abs(v["x"] - 965.0) < 0.01)]
        rep = pc.verify_snapshot(snap, self.plan)
        self.assertFalse(rep["overall"]["ok"])
        self.assertFalse(rep["checks"]["physical_connectivity_ok"])
        self.assertFalse(rep["copper"]["connectivity"]["VIN"]["ok"])

    def test_counterexample_drc_incomplete_or_not_run_not_zero(self):
        for drc, verdict in (
            ({"executed": True, "state": "failed", "totalCount": 3, "failedItems": 0, "violations": []}, "failed"),
            ({"executed": True, "state": "incomplete", "totalCount": 0, "failedItems": 2, "violations": []}, "incomplete"),
            ({"executed": False, "state": None, "totalCount": None, "failedItems": None, "error": "timeout"}, "not_executed"),
            ({"executed": False, "skipped": True}, "not_run_pre_save"),
            ({"executed": True, "state": "failed", "totalCount": 1, "failedItems": 0, "violations": [{"ruleName": "x"}]}, "failed"),
        ):
            snap = copy.deepcopy(self.good)
            snap["drc"] = drc
            rep = pc.verify_snapshot(snap, self.plan)
            self.assertEqual(rep["drc"]["verdict"], verdict)
            self.assertFalse(rep["drc"]["clean_zero_violations"])
            self.assertFalse(rep["checks"]["drc_clean"])
            self.assertFalse(rep["overall"]["ok"])

    def test_pre_save_snapshot_never_claims_zero_drc(self):
        snap = copy.deepcopy(self.good)
        snap["drc"] = {"executed": False, "skipped": True}
        rep = pc.verify_snapshot(snap, self.plan, drc_required=False)
        self.assertFalse(rep["drc"]["clean_zero_violations"])
        self.assertEqual(rep["drc"]["verdict"], "not_run_pre_save")
        # V0.4.1 收紧口径：未执行 DRC 时不得显示“已检查且干净”
        self.assertTrue(rep["checks"]["drc_clean"] is False)
        self.assertTrue(rep["checks"]["drc_executed"] is False)
        self.assertTrue(rep["overall"]["drc_required"] is False)
        self.assertTrue(rep["overall"]["drc_checked"] is False)
        self.assertFalse(rep["overall"]["drc_claimed_clean"])
        self.assertTrue(rep["overall"]["ok"])  # 本次不要求 DRC，其余项可判定
        self.assertTrue(any("不得表述为已检查或零违规" in w for w in rep["warnings"]))

    def test_split_or_merged_lines_compare_ok_and_explain_ids(self):
        pre = copy.deepcopy(self.good)
        post = copy.deepcopy(self.good)
        # 模拟重开后 EDA 将 vout1 拆为两段（新 ID）
        line = next(l for l in post["lines"] if l["id"] == "Lvout1")
        post["lines"].remove(line)
        post["lines"].append({"id": "LsplitA", "net": "VOUT", "layer": 1, "width": 30, "x1": 1674.4, "y1": 680.0, "x2": 1760.0, "y2": 680.0})
        post["lines"].append({"id": "LsplitB", "net": "VOUT", "layer": 1, "width": 30, "x1": 1760.0, "y1": 680.0, "x2": 1850.0, "y2": 680.0})
        cmp = pc.compare_snapshots(pre, post, self.plan)
        self.assertTrue(cmp["ok"], cmp["checks"])
        self.assertTrue(cmp["checks"]["copper_geometry_union_equal"])
        self.assertEqual(cmp["details"]["lines"]["post_ids_new_after_reopen"], 2)
        self.assertEqual(cmp["details"]["lines"]["pre_ids_absent_after_reopen"], 1)
        self.assertFalse(cmp["details"]["lines"]["pre_geometry_multiset_equal_post"])


class V04SyncTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan = pp.build_plan()
        cls.before, cls.after = _good_sync(cls.plan)

    def test_sync_good(self):
        rep = pc.verify_sync(self.before, self.after, self.plan)
        self.assertTrue(rep["ok"], rep["errors"])
        self.assertTrue(rep["nets_match_21"])
        self.assertEqual(rep["counts"]["after"]["components"], 11)
        self.assertEqual(rep["counts"]["after"]["pads"], 26)
        self.assertEqual(rep["multi_pad_mapping"], {})
        self.assertEqual(rep["differences"]["open_pads"], ["U1.5"])
        self.assertEqual(sum(rep["differences"]["nets_bound"].values()), 25)
        self.assertEqual(len(rep["net_groups"]), 7)  # 6 网 + 空
        self.assertEqual(rep["differences"]["tracks_added"], 0)
        self.assertEqual(rep["differences"]["outline_added"], 0)

    def test_sync_counterexample_missing_component_or_wrong_net(self):
        after = copy.deepcopy(self.after)
        after["components"] = [c for c in after["components"] if c["designator"] != "C4"]
        rep = pc.verify_sync(self.before, after, self.plan)
        self.assertFalse(rep["ok"])
        self.assertTrue(any("C4" in e or "焊盘数" in e for e in rep["errors"]))
        after2 = copy.deepcopy(self.after)
        u15 = next(p for p in after2["pads"] if p["id"].endswith("e5") and [c["id"] for c in after2["components"] if c["designator"] == "U1"][0] in p["id"])
        u15["net"] = "GND"
        rep2 = pc.verify_sync(self.before, after2, self.plan)
        self.assertFalse(rep2["ok"])
        self.assertTrue(any("U1.5" in e for e in rep2["errors"]))


if __name__ == "__main__":
    unittest.main()
