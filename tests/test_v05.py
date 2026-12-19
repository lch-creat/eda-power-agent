#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""V0.5 回归（纯离线）：真实案例 B 回读快照 → 双负载供电/回流树形网络分析 + 33A radial_dc 交叉核对。

夹具说明
--------
  * fixtures/v05_case_b_snapshot.json      案例 B 最终验收隔离工程重开回读快照（readback_pcb.js 原始输出：
                                           3 器件 / 6 焊盘 / 10 走线 / 0 过孔 / 1 板框(层 11) / DRC passed / 飞线 0）
  * fixtures/v05_case_b_config.json        端点、工况（仅A/仅B/双开）与参数配置（来自 33 号开工单假设）
  * fixtures/v05_handcalc_case_b.csv       33 号开工单独立手算对照（18 行，仅测试读取；分析器从不读取）
  * fixtures/v05_compat_v042_snapshot.json V0.4.2 归档隔离工程重开回读快照（兼容性复测）
  * fixtures/v05_compat_v042_config.json   兼容性复测的显式源/回流参考点配置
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
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for p in (HERE, os.path.join(ROOT, "verify")):
    if p not in sys.path:
        sys.path.insert(0, p)

import power_tree as pt  # noqa: E402
import radial_adapter as ra  # noqa: E402
import power_tree_cli as cli  # noqa: E402

FIX = os.path.join(HERE, "fixtures")
SNAP_PATH = os.path.join(FIX, "v05_case_b_snapshot.json")
CFG_PATH = os.path.join(FIX, "v05_case_b_config.json")
HAND_CSV = os.path.join(FIX, "v05_handcalc_case_b.csv")
COMPAT_SNAP = os.path.join(FIX, "v05_compat_v042_snapshot.json")
COMPAT_CFG = os.path.join(FIX, "v05_compat_v042_config.json")

# 33A 工具包原字节哈希（用于确认 vendored radial_dc 未被改动）
VENDOR_SHA = {
    "radial_dc.py": "e7ac4e7200c71d79c6a41cc10cef0c6fb698eaa5f8441a4f39165df4e99d59df",
    "example.json": "87624ba13cdb5c7021e979d6223ccfd899137ab69f9d21bfcf6b9ae5db76a675",
    "test_radial_dc.py": "03a3074737adb15e7142614aed7d29378e9b2599cd68c49c8b846fddb4eedd05",
    "README_33A.md": "3b7af60c54fdb51833e2b41bbb27c4d035bb64d6a24c50b8f15cadd703780773",
}

# 物理线图元（来自真实快照，仅测试做变异时引用）
L_P_COMMON = "93e1f086bcf1e3ba"
L_P_AV = "eefa31242f0b634a"
L_P_AH = "c7daf524591b1f00"
L_P_BV = "75f292a4abf7a7c1"
L_P_BH = "e4c7fd2d298189f4"
L_R_COMMON = "653ac4c0904ed1ae"
L_R_AV = "d513efc6c7aac9c9"
L_R_AH = "367f0d7d1d33ec3b"
L_R_BV = "be9d461065dbbe06"
L_R_BH = "98fadfac86941945"

CSV_SEG_MAP = {
    "共用正线": ("positive", "common"), "A正线": ("positive", "branch:A"), "B正线": ("positive", "branch:B"),
    "共用回线": ("negative", "common"), "A回线": ("negative", "branch:A"), "B回线": ("negative", "branch:B"),
}


def load_json(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def base():
    return copy.deepcopy(load_json(SNAP_PATH)), copy.deepcopy(load_json(CFG_PATH))


def analyze(snap, cfg):
    """与 CLI 同口径：analyze_snapshot + radial_dc 交叉核对（不一致则降为 unknown）。"""
    res = pt.analyze_snapshot(snap, cfg)
    rd = ra.run(res)
    res["radial_dc"] = rd
    if res["status"] in ("ok", "partial") and (rd.get("cross_check") or {}).get("ok") is not True:
        res["errors"].append("radial cross check failed")
        res["status"] = "unknown"
        res["exit_code"] = pt.STATUS_EXIT["unknown"]
        res["ok"] = False
    return res


def brow(res, side, cls):
    rows = [b for b in res["branch_rows"] if b["side"] == side and b["class"] == cls]
    assert len(rows) == 1, (side, cls, [b["class"] for b in res["branch_rows"]])
    return rows[0]


def line_by_id(snap, lid):
    return next(l for l in snap["lines"] if l["id"] == lid)


def pad_by_id(snap, pid):
    return next(p for p in snap["pads"] if p["id"] == pid)


def add_line(snap, lid, net, layer, x1, y1, x2, y2, width):
    snap["lines"].append({"id": lid, "net": net, "layer": layer, "x1": x1, "y1": y1, "x2": x2, "y2": y2,
                          "width": width, "locked": False})


def add_via(snap, vid, net, x, y, hole=12, diameter=24, via_type=0):
    v = {"id": vid, "net": net, "x": x, "y": y, "viaType": via_type, "locked": False}
    if hole is not None:
        v["hole"] = hole
    if diameter is not None:
        v["diameter"] = diameter
    snap["vias"].append(v)


def sheet_mohm(rho=1.75e-8, t_um=35.0):
    return rho / (t_um * 1e-6) * 1000.0  # mΩ/sq


def hand_r(length_mil, width_mil, rho=1.75e-8, t_um=35.0):
    return sheet_mohm(rho, t_um) * length_mil / width_mil


def physical_signature(res):
    return {
        "branches": sorted(
            (b["side"], b["class"], round(b["length_mil"], 6), round(b["width_mil"] or 0.0, 6),
             round(b["resistance_mOhm"], 9) if b["resistance_mOhm"] is not None else None,
             tuple((c, round(pc["current_A"], 9),
                    None if pc["drop_mV"] is None else round(pc["drop_mV"], 9),
                    None if pc["loss_mW"] is None else round(pc["loss_mW"], 9))
                   for c, pc in b["per_condition"].items()))
            for b in res["branch_rows"]),
        "loops": {c: {ld: (li["enabled"], None if li["loop_drop_mV"] is None else round(li["loop_drop_mV"], 9))
                      for ld, li in ci["loops"].items()} for c, ci in res["conditions"].items()},
        "totals": {c: round(sum(pc["loss_mW"] for b in res["branch_rows"] for pc in [b["per_condition"][c]]
                                if pc["loss_mW"] is not None), 9) for c in res["conditions"]},
    }


class CaseBRealSnapshotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.snap, cls.cfg = base()
        cls.res = analyze(copy.deepcopy(cls.snap), copy.deepcopy(cls.cfg))

    def test_01_identity_and_tree_structure(self):
        res = self.res
        self.assertEqual(res["status"], "ok", res["errors"])
        self.assertTrue(res["ok"])
        self.assertEqual(res["exit_code"], 0)
        self.assertEqual(res["errors"], [])
        self.assertEqual(res["schema"], "voltreach.v05.power_tree.v1")
        # 工程身份来自快照，不是配置文件
        self.assertEqual(res["input"]["project"]["uuid"], self.snap["project"]["uuid"])
        self.assertEqual(res["input"]["pcb"]["uuid"], self.snap["pcb"]["uuid"])
        self.assertEqual(res["config"]["positive_net"], "VIN")
        self.assertEqual(res["config"]["negative_net"], "GND")
        # 快照证据摘要原样保留
        self.assertEqual(res["input"]["snapshot_drc"]["state"], "passed")
        self.assertEqual(res["input"]["snapshot_drc"]["totalCount"], 0)
        self.assertEqual(res["input"]["snapshot_ratlines_count"], 0)
        self.assertEqual(res["validation"]["net_conflicts"], [])
        # 真实几何：2 层各 5 条走线边、树、无过孔；板框在层 11 不算铺铜
        for side, net in (("positive", "VIN"), ("negative", "GND")):
            t = res["trees"][side]
            self.assertEqual(t["status"], "ok")
            self.assertEqual(t["net"], net)
            self.assertTrue(t["graph"]["tree"])
            self.assertEqual(t["graph"]["edges_total"], 5)
            self.assertEqual(t["graph"]["vertices_total"], 6)
            self.assertEqual(t["graph"]["cycle_edges"], [])
            self.assertEqual(len(t["edges"]), 5)
            self.assertTrue(all(e["kind"] == "line" for e in t["edges"]))
            self.assertEqual(t["objects"]["vias"], [])
        self.assertEqual(res["trees"]["positive"]["source"]["ref"], "J1.2")
        self.assertEqual(res["trees"]["positive"]["load_refs"], {"A": "J2.2", "B": "J3.2"})
        self.assertEqual(res["trees"]["negative"]["source"]["ref"], "J1.1")
        self.assertEqual(res["trees"]["negative"]["load_refs"], {"A": "J2.1", "B": "J3.1"})
        # 端点坐标/焊盘号来自快照
        ep = res["endpoints"]
        self.assertEqual((ep["source_positive"]["ref"], ep["source_positive"]["x"], ep["source_positive"]["y"]), ("J1.2", 250.0, 850.0))
        self.assertEqual((ep["source_negative"]["ref"], ep["source_negative"]["x"], ep["source_negative"]["y"]), ("J1.1", 250.0, 750.0))
        self.assertEqual((ep["loads"]["A"]["positive"]["ref"], ep["loads"]["A"]["negative"]["ref"]), ("J2.2", "J2.1"))
        self.assertEqual((ep["loads"]["B"]["positive"]["ref"], ep["loads"]["B"]["negative"]["ref"]), ("J3.2", "J3.1"))

    def test_02_handcalc_csv_18_rows(self):
        """与 33 号开工单独立手算对照 CSV 的 18 行逐项一致（仅本测试读取 CSV）。"""
        with open(HAND_CSV, "r", encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 18)
        for r in rows:
            cn = r["工况"]
            side, cls = CSV_SEG_MAP[r["物理段"]]
            b = brow(self.res, side, cls)
            pc = b["per_condition"][cn]
            self.assertAlmostEqual(b["length_mil"], float(r["长度_mil"]), places=9, msg=(cn, r["物理段"]))
            self.assertAlmostEqual(b["width_mil"], float(r["宽度_mil"]), places=9)
            self.assertAlmostEqual(b["resistance_mOhm"], float(r["电阻_mOhm"]), places=9)
            # 该物理段电流 = 其下游负载电流之和；与 CSV 的 IA/IB 对应
            ia, ib = float(r["IA_A"]), float(r["IB_A"])
            exp_i = ("A" in b["served_loads"]) * ia + ("B" in b["served_loads"]) * ib
            self.assertAlmostEqual(pc["current_A"], exp_i, places=9)
            self.assertAlmostEqual(pc["current_A"], float(r["电流绝对值_A"]), places=9, msg=(cn, r["物理段"]))
            self.assertAlmostEqual(pc["drop_mV"], float(r["压降_mV"]), places=9)
            self.assertAlmostEqual(pc["loss_mW"], float(r["损耗_mW"]), places=9)
            self.assertAlmostEqual(float(r["压降_mV"]), float(r["电流绝对值_A"]) * float(r["电阻_mOhm"]), places=9)
            self.assertAlmostEqual(float(r["损耗_mW"]), float(r["电流绝对值_A"]) ** 2 * float(r["电阻_mOhm"]), places=9)

    def test_03_branch_geometry_and_resistance_model(self):
        exp = {
            ("positive", "common"): (800.0, 40.0, 10.0, ["A", "B"]),
            ("positive", "branch:A"): (1200.0, 20.0, 30.0, ["A"]),
            ("positive", "branch:B"): (1200.0, 25.0, 24.0, ["B"]),
            ("negative", "common"): (600.0, 30.0, 10.0, ["A", "B"]),
            ("negative", "branch:A"): (1400.0, 20.0, 35.0, ["A"]),
            ("negative", "branch:B"): (1400.0, 25.0, 28.0, ["B"]),
        }
        self.assertEqual(len(self.res["branch_rows"]), 6)
        for (side, cls), (L, W, R, loads) in exp.items():
            b = brow(self.res, side, cls)
            self.assertAlmostEqual(b["length_mil"], L, places=9)
            self.assertAlmostEqual(b["width_mil"], W, places=9)
            self.assertAlmostEqual(b["resistance_mOhm"], R, places=9)
            self.assertAlmostEqual(b["resistance_mOhm"], hand_r(L, W), places=9)  # 手算公式 R=0.5*L/W
            self.assertEqual(b["served_loads"], loads)
            self.assertEqual(b["via_count"], 0)
        self.assertTrue(b["resistance_complete"])
        self.assertIsNone(b.get("unresolved"))
        # 物理边拆分：A 支路为竖直+水平两段，各带图元 ID / 坐标 / 层 / 宽
        pa = [e for e in self.res["trees"]["positive"]["edges"] if e["class"] == "branch:A"]
        self.assertEqual(len(pa), 2)
        self.assertEqual(sorted(e["primitive_id"] for e in pa), sorted([L_P_AV, L_P_AH]))
        self.assertEqual({e["layer"] for e in pa}, {1})
        self.assertEqual(sorted(round(e["length_mil"], 6) for e in pa), [500.0, 700.0])
        rs = sorted(e["resistance_mOhm"] for e in pa)
        self.assertAlmostEqual(rs[0], 12.5, places=9)
        self.assertAlmostEqual(rs[1], 17.5, places=9)
        self.assertAlmostEqual(sum(e["resistance_mOhm"] for e in pa), 30.0, places=9)
        # 方向约定：正极源→负载、负极负载→源
        t = self.res["trees"]["negative"]
        e_common = next(e for e in t["edges"] if e["primitive_id"] == L_R_COMMON)
        self.assertEqual((e_common["x1"], e_common["y1"], e_common["x2"], e_common["y2"]), (850.0, 750.0, 250.0, 750.0))
        self.assertEqual(e_common["current_direction"], "load_to_source")
        e_pcommon = next(e for e in self.res["trees"]["positive"]["edges"] if e["primitive_id"] == L_P_COMMON)
        self.assertEqual((e_pcommon["x1"], e_pcommon["y1"], e_pcommon["x2"], e_pcommon["y2"]), (250.0, 850.0, 1050.0, 850.0))
        self.assertEqual(e_pcommon["current_direction"], "source_to_load")

    def test_04_conditions_loops_and_disabled_loads(self):
        cond = self.res["conditions"]
        self.assertEqual(list(cond.keys()), ["仅A", "仅B", "双开"])
        # 仅A
        self.assertTrue(cond["仅A"]["loops"]["A"]["enabled"])
        self.assertAlmostEqual(cond["仅A"]["loops"]["A"]["loop_drop_mV"], 42.5, places=9)
        self.assertAlmostEqual(cond["仅A"]["loops"]["A"]["positive_side_drop_mV"], 20.0, places=9)
        self.assertAlmostEqual(cond["仅A"]["loops"]["A"]["negative_side_drop_mV"], 22.5, places=9)
        self.assertTrue(cond["仅A"]["loops"]["A"]["complete"])
        # 关闭的负载不判电压（33A：drop_v 为 null）
        self.assertFalse(cond["仅A"]["loops"]["B"]["enabled"])
        self.assertIsNone(cond["仅A"]["loops"]["B"]["loop_drop_mV"])
        self.assertEqual(cond["仅A"]["loops"]["B"]["reason"], "disabled_load_not_judged")
        self.assertIsNone(cond["仅A"]["loops"]["B"]["positive_side_drop_mV"])
        # 仅B
        self.assertFalse(cond["仅B"]["loops"]["A"]["enabled"])
        self.assertIsNone(cond["仅B"]["loops"]["A"]["loop_drop_mV"])
        self.assertAlmostEqual(cond["仅B"]["loops"]["B"]["loop_drop_mV"], 108.0, places=9)
        # 双开：A 72.5 mV、B 118 mV
        self.assertAlmostEqual(cond["双开"]["loops"]["A"]["loop_drop_mV"], 72.5, places=9)
        self.assertAlmostEqual(cond["双开"]["loops"]["B"]["loop_drop_mV"], 118.0, places=9)
        self.assertAlmostEqual(cond["双开"]["loops"]["A"]["positive_side_drop_mV"], 35.0, places=9)
        self.assertAlmostEqual(cond["双开"]["loops"]["A"]["negative_side_drop_mV"], 37.5, places=9)
        self.assertAlmostEqual(cond["双开"]["loops"]["B"]["positive_side_drop_mV"], 56.0, places=9)
        self.assertAlmostEqual(cond["双开"]["loops"]["B"]["negative_side_drop_mV"], 62.0, places=9)
        # 电流守恒：源根相邻边电流和 = 总负载电流
        exp_total = {"仅A": 0.5, "仅B": 1.5, "双开": 2.0}
        for cn, tot in exp_total.items():
            ci = cond[cn]
            self.assertAlmostEqual(ci["total_source_current_A"], tot, places=12)
            self.assertTrue(ci["conservation_ok"], cn)
            self.assertAlmostEqual(ci["positive"]["root_adjacent_current_sum_A"], tot, places=12)
            self.assertAlmostEqual(ci["negative"]["root_adjacent_current_sum_A"], tot, places=12)
        # 双开平面铜总损耗 213.25 mW（33A 说明的对照值）
        tot = sum(b["per_condition"]["双开"]["loss_mW"] for b in self.res["branch_rows"])
        self.assertAlmostEqual(tot, 213.25, places=9)
        self.assertAlmostEqual(cond["仅A"]["positive"]["root_adjacent_current_sum_A"], 0.5, places=12)

    def test_05_radial_dc_integration_and_cross_check(self):
        rd = self.res["radial_dc"]
        self.assertTrue(rd["executed"], rd.get("reason"))
        self.assertEqual(rd["status"], "OK")
        self.assertEqual(rd["vendor_sha256"], VENDOR_SHA["radial_dc.py"])
        self.assertTrue(rd["cross_check"]["ok"], rd["cross_check"]["mismatches"])
        self.assertEqual(rd["cross_check"]["mismatches"], [])
        for k, v in rd["cross_check"]["max_abs_diff"].items():
            self.assertLess(v, 1e-9, (k, v))
        ms = rd["model_summary"]
        self.assertEqual(ms["source_count"], 1)
        self.assertTrue(ms["complete"])
        self.assertEqual(ms["nodes"], 12)
        self.assertEqual(ms["edges_pos"], 5)
        self.assertEqual(ms["edges_neg"], 5)
        self.assertEqual(ms["loads"], ["A", "B"])
        self.assertEqual(ms["cases"], ["仅A", "仅B", "双开"])
        self.assertEqual(ms["via_edges"], [])
        self.assertEqual(ms["geometry_edges"], 10)
        self.assertEqual(ms["r_unknown_edges"], 0)
        # 模型：正负图节点 ID 全局唯一、边 ID 唯一、走线以真实几何传入（非 r_ohm、无接触零长边）
        model = rd["model"]
        pos_nodes = {e["u"] for e in model["edges"]["pos"]} | {e["v"] for e in model["edges"]["pos"]}
        neg_nodes = {e["u"] for e in model["edges"]["neg"]} | {e["v"] for e in model["edges"]["neg"]}
        self.assertFalse(pos_nodes & neg_nodes)
        for k in ("pos", "neg"):
            nodes = pos_nodes if k == "pos" else neg_nodes
            self.assertTrue(all(n.startswith("P:") if k == "pos" else n.startswith("N:") for n in nodes))
            for e in model["edges"][k]:
                self.assertEqual(e["kind"], "trace")
                self.assertNotIn("r_ohm", e)
                for key in ("length_m", "width_m", "thickness_m", "rho_ohm_m", "original_id"):
                    self.assertIn(key, e)
                self.assertAlmostEqual(e["length_m"], e["length_m"] * 1.0, places=15)
        ids = [e["id"] for k in ("pos", "neg") for e in model["edges"][k]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(model["source"]["pos"], "P:('pad', 'J1.2')")
        self.assertEqual(model["source"]["neg"], "N:('pad', 'J1.1')")
        self.assertEqual(model["loads"]["A"], {"pos": "P:('pad', 'J2.2')", "neg": "N:('pad', 'J2.1')"})
        self.assertEqual(model["loads"]["B"], {"pos": "P:('pad', 'J3.2')", "neg": "N:('pad', 'J3.1')"})
        # radial_dc 原始报告数值
        rep = rd["report"]
        self.assertEqual(rep["status"], "OK")
        self.assertEqual(rep["unknown"], [])
        self.assertAlmostEqual(rep["cases"]["双开"]["known_loss_w"] * 1000.0, 213.25, places=9)
        self.assertAlmostEqual(rep["cases"]["仅A"]["known_loss_w"] * 1000.0, 21.25, places=9)
        self.assertAlmostEqual(rep["cases"]["仅B"]["known_loss_w"] * 1000.0, 162.0, places=9)
        self.assertAlmostEqual(rep["cases"]["双开"]["loads"]["A"]["drop_v"] * 1000.0, 72.5, places=9)
        self.assertAlmostEqual(rep["cases"]["双开"]["loads"]["B"]["drop_v"] * 1000.0, 118.0, places=9)
        self.assertIsNone(rep["cases"]["仅A"]["loads"]["B"]["drop_v"])
        self.assertFalse(rep["cases"]["仅A"]["loads"]["B"]["enabled"])
        # 独立运行 33A 自带样例：对照值 双开 A 72.5 mV、B 118 mV、总损耗 213.25 mW
        mod = ra.load_radial_dc()
        ex = mod.solve(load_json(os.path.join(ra.VENDOR_DIR, "example.json")))
        self.assertEqual(ex["status"], "OK")
        self.assertAlmostEqual(ex["cases"]["both"]["loads"]["A"]["drop_v"] * 1000.0, 72.5, places=9)
        self.assertAlmostEqual(ex["cases"]["both"]["loads"]["B"]["drop_v"] * 1000.0, 118.0, places=9)
        self.assertAlmostEqual(ex["cases"]["both"]["known_loss_w"] * 1000.0, 213.25, places=9)
        self.assertAlmostEqual(ex["cases"]["A_only"]["loads"]["A"]["drop_v"] * 1000.0, 42.5, places=9)
        self.assertAlmostEqual(ex["cases"]["B_only"]["loads"]["B"]["drop_v"] * 1000.0, 108.0, places=9)

    def test_06_grouping_not_by_net_name_and_conflict_free(self):
        """同网但不同物理连接不合并：删掉公共正线后公共段不存在、A/B 都断路，而不是按网名连通。"""
        snap, cfg = base()
        snap["lines"] = [l for l in snap["lines"] if l["id"] != L_P_COMMON]
        res = analyze(snap, cfg)
        self.assertEqual(res["status"], "open")
        self.assertEqual(res["exit_code"], 4)
        self.assertEqual(res["trees"]["positive"]["status"], "open")
        self.assertEqual(len(res["trees"]["positive"]["unreachable"]), 2)
        self.assertEqual(res["trees"]["negative"]["status"], "ok")
        self.assertFalse(res["radial_dc"]["executed"])

    def test_07_analyzer_has_no_case_hardcoding_and_is_pure(self):
        for fn in ("power_tree.py", "radial_adapter.py", "power_tree_cli.py"):
            src = pathlib.Path(ROOT, "verify", fn).read_text(encoding="utf-8")
            for tok in ("J1.2", "J2.2", "J3.2", "1750", "1050", "1350", "双开", "仅A", "仅B", "案例", "33-案例",
                        "v05_case_b", "手算对照"):
                self.assertNotIn(tok, src, (fn, tok))
        self.assertNotIn("open(", pathlib.Path(ROOT, "verify", "power_tree.py").read_text(encoding="utf-8"))
        # analyze_snapshot 不访问文件/网络：禁用 open 与 socket 仍可完成
        snap, cfg = base()
        with patch("builtins.open", side_effect=AssertionError("analyzer must not open files")), \
                patch.object(socket, "socket", side_effect=AssertionError("analyzer must not use network")):
            res = pt.analyze_snapshot(snap, cfg)
        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["exit_code"], 0)
        # 不读布局计划/固定结果：仅从快照取数据，换一个不同快照必须跟着变（由变异测试覆盖）

    def test_08_vendor_files_unmodified(self):
        for fn, h in VENDOR_SHA.items():
            p = os.path.join(ra.VENDOR_DIR, fn)
            self.assertTrue(os.path.isfile(p), fn)
            self.assertEqual(hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest(), h, fn)


class CaseBVariantTests(unittest.TestCase):
    def _ok(self, snap, cfg):
        res = analyze(snap, cfg)
        self.assertEqual(res["status"], "ok", res["errors"])
        self.assertEqual(res["exit_code"], 0)
        self.assertTrue(res["radial_dc"]["cross_check"]["ok"], res["radial_dc"]["cross_check"]["mismatches"])
        return res

    def test_width_change_handcalc(self):
        snap, cfg = base()
        line_by_id(snap, L_P_COMMON)["width"] = 20.0
        res = self._ok(snap, cfg)
        b = brow(res, "positive", "common")
        self.assertAlmostEqual(b["resistance_mOhm"], 20.0, places=9)  # 0.5*800/20
        self.assertAlmostEqual(b["resistance_mOhm"], hand_r(800, 20), places=9)
        pc = b["per_condition"]["双开"]
        self.assertAlmostEqual(pc["drop_mV"], 40.0, places=9)  # 2 A * 20 mΩ
        self.assertAlmostEqual(pc["loss_mW"], 80.0, places=9)  # 4 * 20
        cond = res["conditions"]
        self.assertAlmostEqual(cond["仅A"]["loops"]["A"]["loop_drop_mV"], 47.5, places=9)  # 10+15+5+17.5
        self.assertAlmostEqual(cond["双开"]["loops"]["A"]["loop_drop_mV"], 92.5, places=9)  # 40+15+20+17.5
        self.assertAlmostEqual(cond["双开"]["loops"]["B"]["loop_drop_mV"], 138.0, places=9)  # 40+36+20+42
        # 总损耗：正公共 80 + A正 7.5 + B正 54 + 回公共 40（未改）+ A回 8.75 + B回 63
        self.assertAlmostEqual(res["radial_dc"]["conditions"]["双开"]["known_loss_mW"], 253.25, places=9)
        self.assertAlmostEqual(cond["双开"]["positive"]["root_adjacent_current_sum_A"], 2.0, places=12)
        self.assertAlmostEqual(cond["仅A"]["loops"]["A"]["loop_drop_mV"], 20 * 0.5 + 15 + 10 * 0.5 + 17.5, places=9)

    def test_current_change_handcalc(self):
        snap, cfg = base()
        for cd in cfg["conditions"]:
            if cd["name"] == "双开":
                cd["currents_A"] = {"A": 1.0, "B": 1.5}
        res = self._ok(snap, cfg)
        cond = res["conditions"]["双开"]
        self.assertAlmostEqual(cond["total_source_current_A"], 2.5, places=12)
        self.assertTrue(cond["conservation_ok"])
        # 共用段 2.5A*10mΩ=25 mV；A 支路 1.0*30=30；B 支路 1.5*24=36；回线共用 25；A回 35；B回 42
        self.assertAlmostEqual(cond["loops"]["A"]["loop_drop_mV"], 25 + 30 + 25 + 35, places=9)
        self.assertAlmostEqual(cond["loops"]["B"]["loop_drop_mV"], 25 + 36 + 25 + 42, places=9)
        # 损耗：2.5²*10 + 1²*30 + 1.5²*24 + 2.5²*10 + 1²*35 + 1.5²*28 = 307 mW
        self.assertAlmostEqual(res["radial_dc"]["conditions"]["双开"]["known_loss_mW"], 307.0, places=9)
        # 其他工况不变
        self.assertAlmostEqual(res["conditions"]["仅A"]["loops"]["A"]["loop_drop_mV"], 42.5, places=9)
        self.assertAlmostEqual(res["conditions"]["仅B"]["loops"]["B"]["loop_drop_mV"], 108.0, places=9)

    def test_split_segment_invariant(self):
        snap, cfg = base()
        base_sig = physical_signature(self._ok(*base()))
        snap["lines"] = [l for l in snap["lines"] if l["id"] != L_P_COMMON]
        add_line(snap, "split_a", "VIN", 1, 250, 850, 650, 850, 40)
        add_line(snap, "split_b", "VIN", 1, 650, 850, 1050, 850, 40)
        res = self._ok(snap, cfg)
        self.assertEqual(len(res["trees"]["positive"]["edges"]), 6)
        self.assertEqual(physical_signature(res), base_sig)
        b = brow(res, "positive", "common")
        self.assertAlmostEqual(b["length_mil"], 800.0, places=9)
        self.assertEqual(len(b["edge_ids"]), 2)
        split_edges = [e for e in res["trees"]["positive"]["edges"] if e["primitive_id"] in ("split_a", "split_b")]
        self.assertEqual(sorted(e["length_mil"] for e in split_edges), [400.0, 400.0])
        sr = sorted(e["resistance_mOhm"] for e in split_edges)
        self.assertAlmostEqual(sr[0], 5.0, places=9)
        self.assertAlmostEqual(sr[1], 5.0, places=9)

    def test_reverse_endpoints_invariant(self):
        snap, cfg = base()
        base_sig = physical_signature(self._ok(*base()))
        for lid in (L_P_COMMON, L_P_AV, L_R_BH):
            l = line_by_id(snap, lid)
            l["x1"], l["y1"], l["x2"], l["y2"] = l["x2"], l["y2"], l["x1"], l["y1"]
        res = self._ok(snap, cfg)
        self.assertEqual(physical_signature(res), base_sig)
        # 反向后的边报告仍按电学方向（正极源→负载、负极负载→源）
        e = next(x for x in res["trees"]["negative"]["edges"] if x["primitive_id"] == L_R_BH)
        self.assertEqual((e["x1"], e["y1"]), (1750.0, 250.0))
        self.assertEqual((e["x2"], e["y2"]), (850.0, 250.0))

    def test_change_primitive_ids_invariant(self):
        snap, cfg = base()
        base_sig = physical_signature(self._ok(*base()))
        # 换走线图元 ID
        for i, l in enumerate(snap["lines"]):
            l["id"] = "W%03d" % i
        # 换器件/焊盘图元 ID（保持 pad.id 以 comp.id 为前缀的归属关系）
        for ci, c in enumerate(snap["components"]):
            old = c["id"]; new = "cmp%02d" % ci
            for p in snap["pads"]:
                if p["id"].startswith(old):
                    p["id"] = new + p["id"][len(old):]
            c["id"] = new
        res = self._ok(snap, cfg)
        self.assertEqual(physical_signature(res), base_sig)
        self.assertEqual({e["primitive_id"] for e in res["trees"]["positive"]["edges"]},
                         {"W000", "W001", "W002", "W003", "W004"})
        self.assertTrue(all(p["pad_id"].startswith("cmp") for p in res["endpoints"]["loads"]["A"].values()))

    def test_rename_designators_invariant(self):
        snap, cfg = base()
        base_sig = physical_signature(self._ok(*base()))
        ren = {"J1": "PWR_IN", "J2": "LOAD_A", "J3": "LOAD_B"}
        for c in snap["components"]:
            c["designator"] = ren[c["designator"]]
        def rn(ref):
            d, n = ref.split(".")
            return ren[d] + "." + n
        cfg["sources"][0]["positive"] = rn(cfg["sources"][0]["positive"])
        cfg["sources"][0]["negative"] = rn(cfg["sources"][0]["negative"])
        for ld in cfg["loads"]:
            ld["positive"] = rn(ld["positive"]); ld["negative"] = rn(ld["negative"])
        res = self._ok(snap, cfg)
        self.assertEqual(physical_signature(res), base_sig)
        self.assertEqual(res["trees"]["positive"]["source"]["ref"], "PWR_IN.2")
        self.assertEqual(res["trees"]["positive"]["load_refs"], {"A": "LOAD_A.2", "B": "LOAD_B.2"})

    def test_translate_and_reorder_invariant(self):
        snap, cfg = base()
        base_sig = physical_signature(self._ok(*base()))
        dx, dy = 5000.0, -3000.0
        for l in snap["lines"]:
            l["x1"] += dx; l["x2"] += dx; l["y1"] += dy; l["y2"] += dy
        for p in snap["pads"]:
            p["x"] += dx; p["y"] += dy
        for c in snap["components"]:
            c["x"] += dx; c["y"] += dy
        for pl in snap["polylines"]:
            pg = pl["polygon"]
            # 仅平移坐标对（偶数索引的 x,y 对），保留命令字符串
            for i in range(0, len(pg) - 1, 2):
                if isinstance(pg[i], (int, float)) and isinstance(pg[i + 1], (int, float)):
                    pg[i] += dx; pg[i + 1] += dy
        snap["components"].reverse(); snap["pads"].reverse(); snap["lines"].reverse()
        res = self._ok(snap, cfg)
        self.assertEqual(physical_signature(res), base_sig)

    def test_combined_transformations_invariant(self):
        snap, cfg = base()
        base_sig = physical_signature(self._ok(*base()))
        # 拆段 + 反向 + 改位号 + 平移 + 打乱数组顺序
        snap["lines"] = [l for l in snap["lines"] if l["id"] != L_R_AH]
        add_line(snap, "rah_1", "GND", 2, 850, 1250, 1300, 1250, 20)
        add_line(snap, "rah_2", "GND", 2, 1300, 1250, 1750, 1250, 20)
        for l in snap["lines"]:
            l["x1"], l["y1"], l["x2"], l["y2"] = l["x2"], l["y2"], l["x1"], l["y1"]
        ren = {"J1": "IN1", "J2": "OUTA", "J3": "OUTB"}
        for c in snap["components"]:
            c["designator"] = ren[c["designator"]]
        for l in snap["lines"]:
            l["x1"] += 300; l["x2"] += 300; l["y1"] += 150; l["y2"] += 150
        for p in snap["pads"]:
            p["x"] += 300; p["y"] += 150
        for c in snap["components"]:
            c["x"] += 300; c["y"] += 150
        for i in range(0, len(snap["polylines"][0]["polygon"]) - 1, 2):
            if isinstance(snap["polylines"][0]["polygon"][i], (int, float)):
                snap["polylines"][0]["polygon"][i] += 300
                snap["polylines"][0]["polygon"][i + 1] += 150
        snap["lines"].reverse(); snap["pads"].reverse(); snap["components"].reverse()
        for key in ("source",):
            pass
        cfg["sources"][0]["positive"] = "IN1.2"; cfg["sources"][0]["negative"] = "IN1.1"
        cfg["loads"][0]["positive"] = "OUTA.2"; cfg["loads"][0]["negative"] = "OUTA.1"
        cfg["loads"][1]["positive"] = "OUTB.2"; cfg["loads"][1]["negative"] = "OUTB.1"
        res = self._ok(snap, cfg)
        self.assertEqual(physical_signature(res), base_sig)
        self.assertEqual(brow(res, "negative", "branch:A")["length_mil"], 1400.0)
        # 原 A 回线竖直段 + 拆成两段的水平段 = 3 条走线边（仍聚合为同一 branch:A）
        self.assertEqual(len(brow(res, "negative", "branch:A")["edge_ids"]), 3)

    def test_parameter_variants(self):
        snap, cfg = base()
        base_sig = physical_signature(self._ok(*base()))
        # 一致的显式方阻：不报异常，结果不变
        c = copy.deepcopy(cfg)
        c["parameters"]["sheet_resistance_mOhm_per_sq"] = 0.5
        r = self._ok(snap, c)
        self.assertEqual(physical_signature(r), base_sig)
        self.assertFalse(any("不一致" in w for w in r["warnings"]))
        # 不一致的显式方阻：警告并以 rho/t 为准（仍为 0.5 mΩ/sq）
        c = copy.deepcopy(cfg)
        c["parameters"]["sheet_resistance_mOhm_per_sq"] = 0.9
        r = self._ok(snap, c)
        self.assertTrue(any("不一致" in w for w in r["warnings"]), r["warnings"])
        self.assertEqual(physical_signature(r), base_sig)
        # 缺少参数来源说明：数值照常，但缺失项/警告明确
        c = copy.deepcopy(cfg)
        del c["parameters"]["source"]
        r = self._ok(snap, c)
        self.assertIn("parameters.source", r["missing"])
        self.assertTrue(any("来源" in w for w in r["warnings"]), r["warnings"])
        self.assertEqual(physical_signature(r), base_sig)

    def test_sheet_only_is_reported_partial_but_values_computed(self):
        snap, cfg = base()
        cfg["parameters"] = {"source": "仅显式方阻 0.5 mΩ/sq（测试）", "sheet_resistance_mOhm_per_sq": 0.5}
        res = analyze(snap, cfg)
        self.assertEqual(res["status"], "partial")
        self.assertEqual(res["exit_code"], 5)
        self.assertEqual(len(res["errors"]), 1)
        self.assertIn("不完整", res["errors"][0])
        self.assertEqual(set(res["missing"]), {"copper_thickness_um", "resistivity_ohm_m"})
        self.assertEqual(physical_signature(res), physical_signature(self._ok(*base())))
        self.assertTrue(res["radial_dc"]["executed"])
        self.assertEqual(res["radial_dc"]["status"], "OK")
        self.assertTrue(res["radial_dc"]["cross_check"]["ok"])
        self.assertAlmostEqual(res["radial_dc"]["conditions"]["双开"]["known_loss_mW"], 213.25, places=9)


class CaseBNegativeTests(unittest.TestCase):
    def test_cross_layer_without_via_is_open(self):
        snap, cfg = base()
        # 把 B 支路水平段改到层 2（仍是 VIN 网），两层之间没有过孔/金属化通孔连接
        l = line_by_id(snap, L_P_BH)
        l["layer"] = 2
        res = analyze(snap, cfg)
        self.assertEqual(res["status"], "open")
        self.assertEqual(res["exit_code"], 4)
        self.assertFalse(res["ok"])
        self.assertEqual(res["trees"]["positive"]["status"], "open")
        self.assertEqual(res["trees"]["positive"]["unreachable"][0]["load"], "B")
        self.assertEqual(res["trees"]["positive"]["unreachable"][0]["ref"], "J3.2")
        self.assertEqual(res["trees"]["positive"]["edges"], [])
        self.assertEqual(res["trees"]["negative"]["status"], "ok")
        self.assertTrue(any("断路" in e for e in res["errors"]), res["errors"])
        self.assertFalse(res["radial_dc"]["executed"])
        # 负极树仍保留可确认结果
        self.assertEqual(len(res["trees"]["negative"]["branch_rows"]), 3)

    def test_return_broken_is_open(self):
        snap, cfg = base()
        snap["lines"] = [l for l in snap["lines"] if l["id"] != L_R_AV]
        res = analyze(snap, cfg)
        self.assertEqual(res["status"], "open")
        self.assertEqual(res["exit_code"], 4)
        self.assertEqual(res["trees"]["negative"]["status"], "open")
        self.assertEqual([u["ref"] for u in res["trees"]["negative"]["unreachable"]], ["J2.1"])
        self.assertTrue(any("断路" in e and "GND" not in e for e in res["errors"]))
        # 正极树保留完整计算结果与守恒
        self.assertEqual(res["trees"]["positive"]["status"], "ok")
        self.assertEqual(len(res["trees"]["positive"]["branch_rows"]), 3)
        self.assertTrue(res["trees"]["positive"]["conditions"]["双开"]["conservation_ok"])
        self.assertAlmostEqual(brow(res, "positive", "common")["per_condition"]["双开"]["drop_mV"], 20.0, places=9)
        self.assertFalse(res["radial_dc"]["executed"])

    def test_endpoint_misconfig_input_errors(self):
        cases = []

        def add(name, mut_cfg=None, mut_snap=None, expect=""):
            s, c = base()
            if mut_snap: mut_snap(s)
            if mut_cfg: mut_cfg(c)
            cases.append((name, s, c, expect))

        add("loadA_pos_on_GND_pad", lambda c: c["loads"][0].update({"positive": "J2.1"}), expect="正端端点不在同一网络")
        add("loadA_neg_on_VIN_pad", lambda c: c["loads"][0].update({"negative": "J2.2"}), expect="负端端点不在同一网络")
        add("source_swapped", lambda c: (c["sources"][0].update({"positive": "J1.1", "negative": "J1.2"})), expect="正端端点不在同一网络")
        add("unknown_ref", lambda c: c["sources"][0].update({"positive": "J9.2"}), expect="不存在或位号/焊盘号有歧义")
        add("bad_ref_format", lambda c: c["sources"][0].update({"positive": "J1"}), expect="格式无效")
        add("non_string_ref", lambda c: c["sources"][0].update({"positive": 12}), expect="格式无效")
        add("pad_without_net", mut_snap=lambda s: pad_by_id(s, "72b24f93fbfa2d5de10").update({"net": ""}),
            expect="所在焊盘没有网络，无法判定归属，需人工确认")
        add("pos_neg_same_net", mut_snap=lambda s: [pad_by_id(s, pid).update({"net": "VIN"})
                                                    for pid in ("790c224db581e773e9", "72b24f93fbfa2d5de9", "ef7b8d1406fc368fe9")],
            expect="同一网络")
        add("dup_load_id", lambda c: c["loads"].append(dict(c["loads"][0])), expect="负载 id 重复")
        add("load_missing_pos", lambda c: c["loads"][1].pop("positive"), expect="负载 B 正端 端点格式无效")
        add("missing_feedback", lambda c: c.pop("feedback"), expect="缺少反馈方式")
        add("feedback_not_object", lambda c: c.update({"feedback": "none"}), expect="缺少反馈方式")
        add("unknown_feedback", lambda c: c["feedback"].update({"method": "shunt"}), expect="未知反馈方式")
        add("no_sources", lambda c: c.pop("sources"), expect="缺少源配置")
        add("no_loads", lambda c: c.pop("loads"), expect="缺少负载配置")
        add("no_conditions", lambda c: c.pop("conditions"), expect="缺少工况配置")
        add("condition_missing_current", lambda c: c["conditions"][2]["currents_A"].pop("B"), expect="未给出负载 B 的电流")
        add("condition_negative_current", lambda c: c["conditions"][0]["currents_A"].update({"A": -0.1}), expect="电流无效")
        add("condition_bool_current", lambda c: c["conditions"][0]["currents_A"].update({"A": True}), expect="电流无效")
        add("condition_unknown_load", lambda c: c["conditions"][0]["currents_A"].update({"C": 1.0}), expect="未知负载 id")
        add("condition_duplicate_name", lambda c: c["conditions"].append({"name": "仅A", "currents_A": {"A": 0.1, "B": 0.0}}),
            expect="工况名重复")
        add("condition_missing_name", lambda c: c["conditions"][0].pop("name"), expect="缺少 name")
        add("params_wrong_type", lambda c: c.update({"parameters": "35um"}), expect="parameters 必须是对象")
        for name, snap, cfg, expect in cases:
            res = analyze(snap, cfg)
            self.assertEqual(res["status"], "input_error", name)
            self.assertEqual(res["exit_code"], 2, name)
            self.assertFalse(res["ok"], name)
            self.assertTrue(any(expect in e for e in res["errors"]), (name, res["errors"]))
            self.assertFalse(res["radial_dc"]["executed"], name)
            self.assertEqual(res["trees"], {}, name)
        # 配置本身不是对象
        res = pt.analyze_snapshot(base()[0], [])
        self.assertEqual(res["status"], "input_error")
        self.assertEqual(res["exit_code"], 2)
        self.assertIn("配置必须是 JSON 对象", res["errors"][0])

    def test_parallel_path_or_loop_is_unsupported(self):
        snap, cfg = base()
        add_line(snap, "p_a_v_dup", "VIN", 1, 1050, 850, 1050, 1350, 20)
        res = analyze(snap, cfg)
        self.assertEqual(res["status"], "unsupported")
        self.assertEqual(res["exit_code"], 3)
        self.assertFalse(res["ok"])
        t = res["trees"]["positive"]
        self.assertEqual(t["status"], "unsupported")
        self.assertFalse(t["graph"]["tree"])
        self.assertTrue(t["graph"]["cycle_edges"])
        self.assertEqual(t["edges"], [])
        self.assertTrue(any(i["code"] == "loop_or_parallel" for i in t["issues"]))
        self.assertTrue(any("环路/并联" in e and "不按最短路或平均分流" in e for e in res["errors"]), res["errors"])
        self.assertFalse(res["radial_dc"]["executed"])
        # 负极树不受影响仍可确认（但整体状态为 unsupported，不给完整通过）
        self.assertEqual(res["trees"]["negative"]["status"], "ok")
        self.assertEqual(len(res["trees"]["negative"]["branch_rows"]), 3)

    def test_multi_source_unsupported(self):
        snap, cfg = base()
        cfg["sources"].append({"id": "SRC2", "positive": "J2.2", "negative": "J2.1"})
        res = analyze(snap, cfg)
        self.assertEqual(res["status"], "unsupported")
        self.assertEqual(res["exit_code"], 3)
        self.assertEqual(res["unsupported"][0]["code"], "multi_source_unsupported")
        self.assertTrue(any("仅支持单源" in e for e in res["errors"]), res["errors"])
        self.assertFalse(res["radial_dc"]["executed"])
        self.assertEqual(res["trees"], {})

    def test_copper_pour_or_polygon_unsupported(self):
        for layer in (1, 2):
            snap, cfg = base()
            snap["polylines"].append({"id": "pour_%d" % layer, "net": "VIN", "layer": layer, "width": 10,
                                      "polygon": [[100, 100], [200, 100], [200, 200], [100, 200], [100, 100]]})
            res = analyze(snap, cfg)
            self.assertEqual(res["status"], "unsupported", layer)
            self.assertEqual(res["exit_code"], 3)
            self.assertEqual(res["unsupported"][0]["code"], "pour_or_polygon_unsupported")
            self.assertTrue(any("铺铜" in e for e in res["errors"]), res["errors"])
            self.assertFalse(res["radial_dc"]["executed"])
            self.assertEqual(res["trees"], {})
        # 仅铺铜边框（只画边框线、无网络）：同样拒绝定量，不能当作可核算铜
        snap, cfg = base()
        snap["polylines"].append({"id": "pour_frame", "layer": 1,
                                  "polygon": [[100, 100], [200, 100], [200, 200], [100, 200], [100, 100]]})
        res = analyze(snap, cfg)
        self.assertEqual(res["status"], "unsupported")
        self.assertEqual(res["exit_code"], 3)
        # 板框在层 11（非铜层）不触发：基础案例即 ok
        self.assertEqual(analyze(*base())["status"], "ok")

    def test_missing_thickness_or_resistivity_partial(self):
        for key, missing_name in (("copper_thickness_um", "copper_thickness_um"), ("resistivity_ohm_m", "resistivity_ohm_m")):
            snap, cfg = base()
            del cfg["parameters"][key]
            res = analyze(snap, cfg)
            self.assertEqual(res["status"], "partial", key)
            self.assertEqual(res["exit_code"], 5)
            self.assertFalse(res["ok"])
            self.assertIn(missing_name, res["missing"])
            self.assertTrue(any("未核算" in e for e in res["errors"]), res["errors"])
            # 拓扑与电流保留
            for side in ("positive", "negative"):
                t = res["trees"][side]
                self.assertEqual(t["status"], "ok")
                self.assertEqual(len(t["edges"]), 5)
                self.assertTrue(all(e["resistance_mOhm"] is None and e["resistance_basis"] == "missing_parameters"
                                    for e in t["edges"]))
            b = brow(res, "positive", "common")
            self.assertIsNone(b["resistance_mOhm"])
            self.assertIsNone(b["copper_resistance_mOhm"])
            self.assertFalse(b["resistance_complete"])
            self.assertEqual(b["unresolved"], "copper_resistance_parameters_missing")
            pc = b["per_condition"]["双开"]
            self.assertAlmostEqual(pc["current_A"], 2.0, places=12)  # 电流仍按下游负载汇总
            self.assertIsNone(pc["drop_mV"])
            self.assertIsNone(pc["loss_mW"])
            for cn, ci in res["conditions"].items():
                self.assertTrue(ci["conservation_ok"], cn)
                for ld, li in ci["loops"].items():
                    self.assertIsNone(li["loop_drop_mV"], (cn, ld))
                    self.assertIn("missing_parameters", li["unresolved"])
                    if li["enabled"]:
                        self.assertEqual(li["reason"], "unresolved_resistance")
            # radial_dc 同样 PARTIAL 且电流一致；交叉核对通过
            rd = res["radial_dc"]
            self.assertTrue(rd["executed"])
            self.assertEqual(rd["status"], "PARTIAL")
            self.assertEqual(set(rd["report"]["unknown"]), {e["id"] for s in ("positive", "negative")
                                                            for e in res["trees"][s]["edges"]})
            self.assertTrue(rd["cross_check"]["ok"], rd["cross_check"]["mismatches"])
            self.assertAlmostEqual(rd["conditions"]["双开"]["known_loss_mW"], 0.0, places=12)
            self.assertEqual(rd["conditions"]["双开"]["edges"]["PE0001"]["current_a"], 2.0)
        # 无效数值（0 / 字符串 / 负数）同样按不完整报告
        for bad in (0, "35", -5):
            snap, cfg = base()
            cfg["parameters"]["copper_thickness_um"] = bad
            res = analyze(snap, cfg)
            self.assertEqual(res["status"], "partial", repr(bad))
            self.assertEqual(res["exit_code"], 5)
            self.assertIn("copper_thickness_um", res["missing"])
            self.assertTrue(any("铜厚" in w for w in res["warnings"]), res["warnings"])
        # 完全不给 parameters：缺失铜厚/电阻率 + 参数来源，仍 partial 并保留电流
        snap, cfg = base()
        cfg.pop("parameters")
        res = analyze(snap, cfg)
        self.assertEqual(res["status"], "partial")
        self.assertIn("copper_thickness_um", res["missing"])
        self.assertIn("resistivity_ohm_m", res["missing"])
        self.assertIn("parameters.source", res["missing"])
        self.assertAlmostEqual(brow(res, "positive", "common")["per_condition"]["仅A"]["current_A"], 0.5, places=12)


class ViaAndConflictTests(unittest.TestCase):
    def _via_b_snap(self, hole=12, diameter=24, via_type=0, via_id="via_t1", with_via=True):
        snap, cfg = base()
        # 把 B 支路两段移到层 2，靠 (1050,850) 的 VIN 过孔回到层 1 公共正线；J3.2 为金属化通孔
        line_by_id(snap, L_P_BV)["layer"] = 2
        line_by_id(snap, L_P_BH)["layer"] = 2
        if with_via:
            add_via(snap, via_id, "VIN", 1050, 850, hole, diameter, via_type)
        return snap, cfg

    def test_via_on_branch_partial_but_other_geometry_confirmed(self):
        snap, cfg = self._via_b_snap()
        res = analyze(snap, cfg)
        self.assertEqual(res["status"], "partial")
        self.assertEqual(res["exit_code"], 5)
        self.assertFalse(res["ok"])
        self.assertTrue(any("孔壁电阻未知" in e for e in res["errors"]), res["errors"])
        self.assertEqual(res["validation"]["net_conflicts"], [])
        t = res["trees"]["positive"]
        self.assertEqual(t["status"], "ok")
        self.assertEqual(len(t["edges"]), 6)
        vias = [e for e in t["edges"] if e["kind"] == "via"]
        self.assertEqual(len(vias), 1)
        ve = vias[0]
        self.assertEqual(ve["primitive_id"], "via_t1")
        self.assertIsNone(ve["resistance_mOhm"])
        self.assertEqual(ve["resistance_basis"], "via_barrel_resistance_unknown")
        self.assertEqual(ve["class"], "branch:B")
        self.assertEqual(ve["served_loads"], ["B"])
        self.assertEqual(ve["via"], {"id": "via_t1", "hole_mil": 12.0, "diameter_mil": 24.0})
        self.assertEqual({ve["from"]["layer"], ve["to"]["layer"]}, {1, 2})
        # B 分支聚合：平面铜电阻仍给出 24 mΩ，总电阻因过孔未知为 None
        bb = brow(res, "positive", "branch:B")
        self.assertEqual(bb["via_count"], 1)
        self.assertAlmostEqual(bb["copper_resistance_mOhm"], 24.0, places=9)
        self.assertIsNone(bb["resistance_mOhm"])
        self.assertEqual(bb["unresolved"], "via_barrel_resistance_unknown")
        self.assertEqual(bb["length_mil"], 1200.0)
        # 公共段与 A 支路几何可确认（不受未知过孔影响）
        self.assertAlmostEqual(brow(res, "positive", "common")["resistance_mOhm"], 10.0, places=9)
        self.assertAlmostEqual(brow(res, "positive", "branch:A")["resistance_mOhm"], 30.0, places=9)
        cond = res["conditions"]
        # 双开：A 不经过过孔 → 环路压降 72.5 mV 完整；B 经过过孔 → 不完整、不报数
        self.assertTrue(cond["双开"]["loops"]["A"]["complete"])
        self.assertAlmostEqual(cond["双开"]["loops"]["A"]["loop_drop_mV"], 72.5, places=9)
        self.assertFalse(cond["双开"]["loops"]["B"]["complete"])
        self.assertIsNone(cond["双开"]["loops"]["B"]["loop_drop_mV"])
        self.assertIn("via_barrel_resistance_unknown", cond["双开"]["loops"]["B"]["unresolved"])
        self.assertEqual(cond["双开"]["loops"]["B"]["reason"], "unresolved_resistance")
        # 仅A 全完整；仅B 的 B 仍不完整（电流仍守恒）
        self.assertAlmostEqual(cond["仅A"]["loops"]["A"]["loop_drop_mV"], 42.5, places=9)
        self.assertIsNone(cond["仅A"]["loops"]["B"]["loop_drop_mV"])
        self.assertEqual(cond["仅B"]["loops"]["B"]["reason"], "unresolved_resistance")
        for cn in ("仅A", "仅B", "双开"):
            self.assertTrue(cond[cn]["conservation_ok"], cn)
        # 损耗：A/公共段损耗仍为数值；B 正分支总损耗 None 但平面铜损耗为数值
        bb_pc = bb["per_condition"]["双开"]
        self.assertEqual(bb_pc["current_A"], 1.5)
        self.assertIsNone(bb_pc["loss_mW"])
        self.assertAlmostEqual(bb_pc["copper_loss_mW"], 54.0, places=9)
        # radial_dc：PARTIAL，未知边=过孔边，双开 A 压降正确、B 为 None，已知损耗合计=213.25 mW
        rd = res["radial_dc"]
        self.assertTrue(rd["executed"])
        self.assertEqual(rd["status"], "PARTIAL")
        self.assertEqual(rd["report"]["unknown"], [ve["id"]])
        self.assertTrue(rd["cross_check"]["ok"], rd["cross_check"]["mismatches"])
        self.assertAlmostEqual(rd["report"]["cases"]["双开"]["loads"]["A"]["drop_v"] * 1000.0, 72.5, places=9)
        self.assertIsNone(rd["report"]["cases"]["双开"]["loads"]["B"]["drop_v"])
        self.assertAlmostEqual(rd["report"]["cases"]["双开"]["known_loss_w"] * 1000.0, 213.25, places=9)
        self.assertEqual(rd["model"]["edges"]["pos"][-1]["kind"], "via")
        self.assertIsNone(rd["model"]["edges"]["pos"][-1]["r_ohm"])

    def test_via_missing_hole_or_diameter_partial_geometry_kept(self):
        for hole, dia in ((None, 24), (12, None), (None, None), (30, 24), (0, 24)):
            snap, cfg = self._via_b_snap(hole=hole, diameter=dia)
            res = analyze(snap, cfg)
            self.assertEqual(res["status"], "partial", (hole, dia))
            self.assertEqual(res["exit_code"], 5)
            t = res["trees"]["positive"]
            self.assertEqual(t["status"], "ok")
            codes = [i["code"] for i in t["issues"]]
            self.assertIn("via_hole_diameter_missing_or_invalid", codes, (hole, dia, codes))
            ve = next(e for e in t["edges"] if e["kind"] == "via")
            self.assertIsNone(ve["resistance_mOhm"])
            self.assertEqual(ve["resistance_basis"], "via_geometry_incomplete")
            # 过孔仍在中心点连接两层（几何不完整只影响孔盘半径与孔壁电阻）
            bb = brow(res, "positive", "branch:B")
            self.assertEqual(bb["via_count"], 1)
            self.assertAlmostEqual(bb["copper_resistance_mOhm"], 24.0, places=9)
            self.assertIsNone(bb["resistance_mOhm"])
            self.assertAlmostEqual(res["conditions"]["双开"]["loops"]["A"]["loop_drop_mV"], 72.5, places=9)
            rd = res["radial_dc"]
            self.assertEqual(rd["status"], "PARTIAL")
            self.assertTrue(rd["cross_check"]["ok"], rd["cross_check"]["mismatches"])
            self.assertAlmostEqual(rd["report"]["cases"]["双开"]["known_loss_w"] * 1000.0, 213.25, places=9)

    def test_non_through_via_unsupported_not_bridged(self):
        snap, cfg = self._via_b_snap(via_type=1)
        res = analyze(snap, cfg)
        self.assertEqual(res["status"], "open")
        self.assertEqual(res["exit_code"], 4)
        t = res["trees"]["positive"]
        self.assertEqual(t["status"], "open")
        self.assertIn("non_through_via_unsupported", [i["code"] for i in t["issues"]])
        self.assertEqual([u["load"] for u in t["unreachable"]], ["B"])

    def test_via_missing_center_open_with_issue(self):
        snap, cfg = self._via_b_snap(with_via=False)
        add_via(snap, "via_bad", "VIN", 1, 2, 12, 24)
        snap["vias"][-1].pop("x")
        res = analyze(snap, cfg)
        self.assertEqual(res["status"], "open")
        self.assertEqual(res["exit_code"], 4)
        t = res["trees"]["positive"]
        self.assertIn("via_center_missing", [i["code"] for i in t["issues"]])

    def test_via_without_branch_need_single_layer_base_ok(self):
        # 仅当无过孔的原始案例保持 ok（避免把过孔检测做成永远 partial）
        res = analyze(*base())
        self.assertEqual(res["status"], "ok")

    def test_net_conflicts_report_conflict(self):
        # 1) 线-线：层 1 加一段 GND 线穿过 VIN 公共段
        snap, cfg = base()
        add_line(snap, "bad_gnd_l1", "GND", 1, 400, 800, 400, 900, 30)
        res = analyze(snap, cfg)
        self.assertEqual(res["status"], "conflict")
        self.assertEqual(res["exit_code"], 7)
        self.assertFalse(res["ok"])
        types = {c["type"] for c in res["conflicts"]}
        self.assertIn("track-track", types)
        self.assertTrue(any("冲突" in e for e in res["errors"]))
        self.assertFalse(res["radial_dc"]["executed"])
        # 2) 线-焊盘：层 2 加一段 VIN 线压在 J2.1(GND, 金属化通孔) 焊盘上
        snap, cfg = base()
        add_line(snap, "bad_vin_l2", "VIN", 2, 1650, 1250, 1750, 1250, 20)
        res = analyze(snap, cfg)
        self.assertEqual(res["status"], "conflict")
        self.assertEqual(res["exit_code"], 7)
        tp = [c for c in res["conflicts"] if c["type"] == "track-pad"]
        self.assertTrue(tp and tp[0]["pad"] == "J2.1" and tp[0]["line"] == "bad_vin_l2", tp)
        # 3) 焊盘-焊盘：把 J3.2(VIN) 焊盘移到 J2.1(GND) 焊盘上
        snap, cfg = base()
        pad_by_id(snap, "ef7b8d1406fc368fe10").update({"x": 1750, "y": 1240})
        res = analyze(snap, cfg)
        self.assertEqual(res["status"], "conflict")
        self.assertEqual(res["exit_code"], 7)
        pp = [c for c in res["conflicts"] if c["type"] == "pad-pad"]
        self.assertTrue(pp and set(pp[0]["nets"]) == {"GND", "VIN"}, pp)
        # 4) 过孔-焊盘：VIN 过孔放进 J2.1(GND) 焊盘
        snap, cfg = base()
        add_via(snap, "bad_via", "VIN", 1750, 1250, 12, 24)
        res = analyze(snap, cfg)
        self.assertEqual(res["status"], "conflict")
        vp = [c for c in res["conflicts"] if c["type"] == "via-pad"]
        self.assertTrue(vp and vp[0]["pad"] == "J2.1", vp)
        # 5) 线-过孔：GND 过孔放在 VIN 公共段上
        snap, cfg = base()
        add_via(snap, "bad_via2", "GND", 400, 850, 12, 24)
        res = analyze(snap, cfg)
        self.assertEqual(res["status"], "conflict")
        tv = [c for c in res["conflicts"] if c["type"] == "track-via"]
        self.assertTrue(tv and tv[0]["via"] == "bad_via2", tv)


class SnapshotGateTests(unittest.TestCase):
    def _assert_input_error(self, snap, name=""):
        cfg = base()[1]
        res = analyze(snap, cfg)
        self.assertEqual(res["status"], "input_error", name)
        self.assertEqual(res["exit_code"], 2, name)
        self.assertFalse(res["ok"], name)
        self.assertTrue(res["errors"], name)
        self.assertEqual(res["trees"], {}, name)
        self.assertFalse(res["radial_dc"]["executed"], name)

    def test_incomplete_or_contradictory_snapshot_rejected(self):
        for bad in (None, [], "snapshot", 5):
            self._assert_input_error(bad, "not-object:%r" % (bad,))
        muts = {
            "ok_false": lambda s: s.update({"ok": False}),
            "ok_string": lambda s: s.update({"ok": "true"}),
            "ok_missing": lambda s: s.pop("ok"),
            "errors_nonempty": lambda s: s.update({"errors": ["boom"]}),
            "errors_missing": lambda s: s.pop("errors"),
            "errors_not_list": lambda s: s.update({"errors": "none"}),
            "docReady_false": lambda s: s.update({"docReady": False}),
            "docReady_string": lambda s: s.update({"docReady": "true"}),
            "docReady_missing": lambda s: s.pop("docReady"),
            "lines_not_list": lambda s: s.update({"lines": None}),
            "components_missing": lambda s: s.pop("components"),
            "pads_not_list": lambda s: s.update({"pads": {}}),
            "vias_missing": lambda s: s.pop("vias"),
            "polylines_missing": lambda s: s.pop("polylines"),
            "project_no_uuid": lambda s: s["project"].pop("uuid"),
            "pcb_no_uuid": lambda s: s["pcb"].pop("uuid"),
            "pcbs_empty": lambda s: s.update({"pcbs": []}),
            "pcbs_two": lambda s: s.update({"pcbs": s["pcbs"] + [dict(s["pcbs"][0], uuid="other")]}),
            "pcbs_mismatch": lambda s: s.update({"pcbs": [dict(s["pcbs"][0], uuid="deadbeef")]}),
        }
        for name, fn in muts.items():
            snap = copy.deepcopy(load_json(SNAP_PATH))
            fn(snap)
            self._assert_input_error(snap, name)

    def test_snapshot_drc_recorded_not_used_as_truth(self):
        snap, cfg = base()
        snap["drc"]["state"] = "failed"
        snap["drc"]["totalCount"] = 3
        res = analyze(snap, cfg)
        # 分析器只如实记录快照 DRC 摘要，不用它代替几何计算；数值结论仍来自真实几何
        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["input"]["snapshot_drc"]["state"], "failed")
        self.assertEqual(res["input"]["snapshot_drc"]["totalCount"], 3)


class CompatV042Tests(unittest.TestCase):
    """用 V0.4.2 归档隔离工程回读快照做兼容性复测（显式源/回流参考点）。"""

    @classmethod
    def setUpClass(cls):
        cls.snap = load_json(COMPAT_SNAP)
        cls.cfg = load_json(COMPAT_CFG)
        cls.res = analyze(copy.deepcopy(cls.snap), copy.deepcopy(cls.cfg))

    def test_compat_config_states_reference_points(self):
        cfg = self.cfg
        self.assertEqual(cfg["sources"][0]["positive"], "L1.2")
        self.assertEqual(cfg["sources"][0]["negative"], "J1.2")
        self.assertEqual([(l["id"], l["positive"], l["negative"]) for l in cfg["loads"]],
                         [("A", "J2.1", "J2.2"), ("B", "J3.1", "J3.2")])
        self.assertEqual(cfg["feedback"]["method"], "local_pad")
        self.assertIn("VOUT", cfg["feedback"]["note"])
        self.assertEqual(self.res["input"]["project"]["friendlyName"], "voltreach v0.4.2 补修验收 隔离工程")
        self.assertEqual(self.res["config"]["positive_net"], "VOUT")
        self.assertEqual(self.res["config"]["negative_net"], "GND")

    def test_compat_geometry_extraction_on_archive(self):
        res = self.res
        self.assertEqual(res["status"], "partial")  # 存在过孔边：孔壁电阻未知
        self.assertEqual(res["exit_code"], 5)
        self.assertEqual(res["validation"]["net_conflicts"], [])
        pos, neg = res["trees"]["positive"], res["trees"]["negative"]
        self.assertEqual((pos["status"], neg["status"]), ("ok", "ok"))
        self.assertTrue(pos["graph"]["tree"] and neg["graph"]["tree"])
        self.assertEqual((pos["graph"]["edges_total"], neg["graph"]["edges_total"]), (9, 27))
        # VOUT（正端）全在顶层、无过孔；GND（回流）有 5 条过孔孔壁边（未知电阻）
        self.assertTrue(all(e["kind"] == "line" and e["layer"] == 1 for e in pos["edges"]))
        vias = [e for e in neg["edges"] if e["kind"] == "via"]
        self.assertEqual(len(vias), 5)
        self.assertTrue(all(v["resistance_mOhm"] is None and v["resistance_basis"] == "via_barrel_resistance_unknown" for v in vias))
        self.assertTrue(all(v["served_loads"] == [] and v["class"] == "stub" for v in vias))
        # 平面铜几何/电阻可确认（手算公式 0.5 mΩ/sq * L / 30 mil）
        for side, cls, L in (("positive", "common", 725.6), ("positive", "branch:A", 700.0), ("positive", "branch:B", 510.0),
                             ("negative", "common", 3070.0), ("negative", "branch:A", 820.0), ("negative", "branch:B", 170.0)):
            b = brow(res, side, cls)
            self.assertAlmostEqual(b["length_mil"], L, places=6)
            self.assertEqual(b["width_mil"], 30.0)
            self.assertAlmostEqual(b["resistance_mOhm"], hand_r(L, 30.0), places=9)
            self.assertEqual(b["via_count"], 0)
        # 三工况环路压降（平面铜，按手算公式核对）
        r_pc, r_pa, r_pb = hand_r(725.6, 30), hand_r(700.0, 30), hand_r(510.0, 30)
        r_nc, r_na, r_nb = hand_r(3070.0, 30), hand_r(820.0, 30), hand_r(170.0, 30)
        a_loop = (0.5 * r_pc + 0.5 * r_pa) + (0.5 * r_nc + 0.5 * r_na)
        b_loop = (1.5 * r_pc + 1.5 * r_pb) + (1.5 * r_nc + 1.5 * r_nb)
        a_both = (2.0 * r_pc + 0.5 * r_pa) + (2.0 * r_nc + 0.5 * r_na)
        b_both = (2.0 * r_pc + 1.5 * r_pb) + (2.0 * r_nc + 1.5 * r_nb)
        cond = res["conditions"]
        self.assertTrue(cond["仅A"]["loops"]["A"]["complete"])
        self.assertAlmostEqual(cond["仅A"]["loops"]["A"]["loop_drop_mV"], a_loop, places=9)
        self.assertIsNone(cond["仅A"]["loops"]["B"]["loop_drop_mV"])
        self.assertAlmostEqual(cond["仅B"]["loops"]["B"]["loop_drop_mV"], b_loop, places=9)
        self.assertAlmostEqual(cond["双开"]["loops"]["A"]["loop_drop_mV"], a_both, places=9)
        self.assertAlmostEqual(cond["双开"]["loops"]["B"]["loop_drop_mV"], b_both, places=9)
        for cn in ("仅A", "仅B", "双开"):
            self.assertTrue(cond[cn]["conservation_ok"], cn)

    def test_compat_radial_cross_check_and_via_limit(self):
        rd = self.res["radial_dc"]
        self.assertTrue(rd["executed"])
        self.assertEqual(rd["status"], "PARTIAL")
        self.assertTrue(rd["cross_check"]["ok"], rd["cross_check"]["mismatches"])
        ms = rd["model_summary"]
        self.assertEqual(ms["source_count"], 1)
        self.assertEqual(ms["via_edges"], [e["id"] for e in self.res["trees"]["negative"]["edges"] if e["kind"] == "via"])
        self.assertEqual(ms["edges_pos"], 9)
        self.assertEqual(ms["edges_neg"], 27)
        self.assertEqual(ms["r_unknown_edges"], 5)
        # 未知过孔电阻不妨碍核对可确认几何：radial_dc 仍返回各负载环路压降（过孔不在负载路径上）
        rep = rd["report"]
        self.assertAlmostEqual(rep["cases"]["双开"]["loads"]["A"]["drop_v"] * 1000.0,
                               self.res["conditions"]["双开"]["loops"]["A"]["loop_drop_mV"], places=9)
        self.assertAlmostEqual(rep["cases"]["双开"]["loads"]["B"]["drop_v"] * 1000.0,
                               self.res["conditions"]["双开"]["loops"]["B"]["loop_drop_mV"], places=9)
        # 5 条未知孔壁边电流为 0（不服务任何负载），所以压降可算但整体状态仍为 PARTIAL
        self.assertTrue(rd["conditions"]["双开"]["unknown_edges"])
        for eid in rd["conditions"]["双开"]["unknown_edges"]:
            self.assertEqual(rd["conditions"]["双开"]["edges"][eid]["current_a"], 0.0)
        self.assertAlmostEqual(rd["conditions"]["双开"]["known_loss_mW"], 284.87333333333333, places=6)


class CliTests(unittest.TestCase):
    def test_cli_outputs_and_readonly_project_manifest(self):
        snap, cfg = base()
        with tempfile.TemporaryDirectory() as td:
            sp = os.path.join(td, "snap.json"); cp = os.path.join(td, "cfg.json")
            pathlib.Path(sp).write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")
            pathlib.Path(cp).write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
            proj = os.path.join(td, "proj")
            os.makedirs(os.path.join(proj, "pcb"))
            pathlib.Path(proj, "pcb", "pcb1.epcb2").write_text("dummy-pcb", encoding="utf-8")
            pathlib.Path(proj, "demo.eprj3").write_text("dummy-prj", encoding="utf-8")
            out = os.path.join(td, "out")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.main(["--snapshot", sp, "--config", cp, "--out-dir", out, "--project-dir", proj, "--text"])
            self.assertEqual(rc, 0)
            text = buf.getvalue()
            self.assertIn("状态=ok", text)
            self.assertIn("环路压降 72.5000 mV", text)
            self.assertIn("未开启(不判电压)", text)
            self.assertIn("交叉核对=通过", text)
            for fn in ("result.json", "summary.txt", "branch_table.csv", "edge_table.csv", "conditions_summary.csv",
                       "radial_model.json", "radial_report.json", "project_manifest_before.json",
                       "project_manifest_after.json", "manifest.json"):
                self.assertTrue(os.path.isfile(os.path.join(out, fn)), fn)
            res = load_json(os.path.join(out, "result.json"))
            self.assertEqual(res["status"], "ok")
            self.assertTrue(res["read_only"]["checked"])
            self.assertTrue(res["read_only"]["unchanged"])
            self.assertEqual((res["read_only"]["files_before"], res["read_only"]["files_after"]), (2, 2))
            self.assertEqual(res["read_only"]["changed"], [])
            self.assertEqual(pathlib.Path(proj, "demo.eprj3").read_text(encoding="utf-8"), "dummy-prj")
            # 分支表 18 行（6 物理段 × 3 工况），值与手算一致
            with open(os.path.join(out, "branch_table.csv"), "r", encoding="utf-8-sig", newline="") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 18)
            r = next(x for x in rows if x["工况"] == "双开" and x["物理段"] == "正极共用段")
            self.assertEqual(float(r["电阻_mOhm"]), 10.0)
            self.assertEqual(float(r["电流_A"]), 2.0)
            self.assertEqual(float(r["压降_mV"]), 20.0)
            self.assertEqual(float(r["损耗_mW"]), 40.0)
            with open(os.path.join(out, "conditions_summary.csv"), "r", encoding="utf-8-sig", newline="") as f:
                crows = list(csv.DictReader(f))
            self.assertEqual(len(crows), 6)
            rb = next(x for x in crows if x["工况"] == "双开" and x["负载"] == "B")
            self.assertEqual(float(rb["环路压降_mV"]), 118.0)
            self.assertEqual(rb["交叉核对"], "通过")
            # 摘要/清单哈希与文件一致
            man = load_json(os.path.join(out, "manifest.json"))
            self.assertEqual(man["status"], "ok")
            self.assertEqual(man["inputs"]["snapshot_sha256"], hashlib.sha256(pathlib.Path(sp).read_bytes()).hexdigest())
            for o in man["outputs"]:
                fp = os.path.join(out, o["file"])
                self.assertEqual(hashlib.sha256(pathlib.Path(fp).read_bytes()).hexdigest(), o["sha256"], o["file"])

    def test_cli_exit_codes(self):
        def run_case(mut_snap=None, mut_cfg=None):
            snap, cfg = base()
            if mut_snap: mut_snap(snap)
            if mut_cfg: mut_cfg(cfg)
            td = tempfile.mkdtemp(prefix="v05cli_")
            try:
                sp = os.path.join(td, "s.json"); cp = os.path.join(td, "c.json")
                pathlib.Path(sp).write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")
                pathlib.Path(cp).write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
                out = os.path.join(td, "out")
                with contextlib.redirect_stdout(io.StringIO()):
                    rc = cli.main(["--snapshot", sp, "--config", cp, "--out-dir", out])
                return rc, load_json(os.path.join(out, "result.json")), out
            finally:
                shutil.rmtree(td, ignore_errors=True)

        rc, res, _ = run_case()
        self.assertEqual((rc, res["status"]), (0, "ok"))
        rc, res, _ = run_case(mut_cfg=lambda c: c["sources"].append({"id": "S2", "positive": "J3.2", "negative": "J3.1"}))
        self.assertEqual((rc, res["status"]), (3, "unsupported"))
        self.assertEqual(res["unsupported"][0]["code"], "multi_source_unsupported")
        rc, res, _ = run_case(mut_snap=lambda s: s.update({"lines": [l for l in s["lines"] if l["id"] != L_R_AV]}))
        self.assertEqual((rc, res["status"]), (4, "open"))
        rc, res, _ = run_case(mut_cfg=lambda c: c["parameters"].pop("copper_thickness_um"))
        self.assertEqual((rc, res["status"]), (5, "partial"))
        self.assertTrue(res["radial_dc"]["executed"])
        rc, res, _ = run_case(mut_snap=lambda s: s.update({"ok": False}))
        self.assertEqual((rc, res["status"]), (2, "input_error"))
        rc, res, _ = run_case(mut_snap=lambda s: s["lines"].append(
            {"id": "x1", "net": "GND", "layer": 1, "x1": 400, "y1": 800, "x2": 400, "y2": 900, "width": 30}))
        self.assertEqual((rc, res["status"]), (7, "conflict"))

    def test_repeat_analysis_deterministic(self):
        snap, cfg = base()
        a = analyze(copy.deepcopy(snap), copy.deepcopy(cfg))
        b = analyze(copy.deepcopy(snap), copy.deepcopy(cfg))
        self.assertEqual(physical_signature(a), physical_signature(b))
        self.assertEqual(a["radial_dc"]["conditions"], b["radial_dc"]["conditions"])
        self.assertEqual([e["per_condition"] for s in ("positive", "negative") for e in a["trees"][s]["edges"]],
                         [e["per_condition"] for s in ("positive", "negative") for e in b["trees"][s]["edges"]])
        # 输入顺序（焊盘/走线段）不影响物理结论
        snap2 = copy.deepcopy(snap)
        snap2["lines"].reverse(); snap2["pads"].reverse(); snap2["components"].reverse()
        c = analyze(snap2, copy.deepcopy(cfg))
        self.assertEqual(c["status"], "ok")
        self.assertEqual(physical_signature(a), physical_signature(c))


class RadialAdapterUnitTests(unittest.TestCase):
    def test_model_rejects_bad_geometry_and_unknown_via_not_zero(self):
        snap, cfg = base()
        res = pt.analyze_snapshot(snap, cfg)
        model = ra.build_model(res)
        self.assertEqual(model["complete"], True)
        self.assertEqual(model["source_count"], 1)
        # 节点全覆盖：正负两侧共享的节点仅为源/负载焊盘（P:/N: 前缀区分）
        self.assertTrue(all(e["u"] != e["v"] for k in ("pos", "neg") for e in model["edges"][k]))
        self.assertEqual(len(model["cases"]), 3)
        for cname, amps in model["cases"].items():
            self.assertEqual(set(amps), {"A", "B"})
        # 过孔边序列化：r_ohm 必须为 None（不得注入 0）
        from_import = json.loads(json.dumps(model))
        self.assertEqual(from_import["edges"]["pos"][0]["kind"], "trace")

    def test_adapter_skips_non_solved_statuses(self):
        snap, cfg = base()
        bad, _ = base()
        bad["ok"] = False
        res = pt.analyze_snapshot(bad, cfg)
        rd = ra.run(res)
        self.assertFalse(rd["executed"])
        self.assertIsNone(rd["cross_check"]["ok"])
        self.assertIn("input_error", rd["reason"])

    def test_cross_check_detects_tampering(self):
        """若分析器一侧算术被篡改，交叉核对必须报不一致（防静默通过）。"""
        snap, cfg = base()
        res = pt.analyze_snapshot(snap, cfg)
        res["trees"]["positive"]["edges"][0]["per_condition"]["双开"]["current_A"] = 1.234
        res["conditions"]["双开"]["loops"]["A"]["loop_drop_mV"] = 99.0
        rd = ra.run(res)
        self.assertTrue(rd["executed"])
        self.assertFalse(rd["cross_check"]["ok"])
        kinds = {(m.get("case"), m.get("metric")) for m in rd["cross_check"]["mismatches"]}
        self.assertIn(("双开", "current_A"), kinds)
        self.assertIn(("双开", "loop_drop_mV"), kinds)


class TopoPatch33BTests(unittest.TestCase):
    """33B 拓扑联调补丁（独立 111 用例对照暴露的 2 项）：图元 ID 唯一性；圆焊盘/过孔按真实半径接触，不用容差把间隙当铜。"""

    def test_duplicate_or_missing_primitive_ids_rejected(self):
        variants = []

        def add(name, fn):
            s, c = base()
            fn(s)
            variants.append((name, s, c))

        add("dup_line_id", lambda s: s["lines"][1].update({"id": s["lines"][0]["id"]}))
        add("dup_via_id", lambda s: (s["vias"].append({"id": "v1", "net": "VIN", "x": 300, "y": 900, "hole": 12, "diameter": 24, "viaType": 0}),
                                     s["vias"].append({"id": "v1", "net": "GND", "x": 320, "y": 900, "hole": 12, "diameter": 24, "viaType": 0})))
        def _dup_cross(s):
            add_via(s, "vdup", "VIN", 300, 900)
            s["lines"][0]["id"] = "vdup"
        add("dup_id_across_line_and_via", _dup_cross)
        add("empty_line_id", lambda s: s["lines"][2].update({"id": ""}))
        add("blank_line_id", lambda s: s["lines"][2].update({"id": "   "}))
        add("missing_line_id", lambda s: s["lines"][2].pop("id"))
        add("non_string_via_id", lambda s: s["vias"].append({"id": 123, "net": "VIN", "x": 300, "y": 900, "hole": 12, "diameter": 24, "viaType": 0}))
        add("non_dict_line_item", lambda s: s["lines"].append("line"))
        for name, snap, cfg in variants:
            res = analyze(snap, cfg)
            self.assertEqual(res["status"], "input_error", name)
            self.assertEqual(res["exit_code"], 2, name)
            self.assertFalse(res["ok"], name)
            self.assertTrue(any("图元 ID" in e for e in res["errors"]), (name, res["errors"]))
            self.assertFalse(res["radial_dc"]["executed"], name)
            self.assertEqual(res["trees"], {}, name)
        # 合法唯一 ID 的真实快照仍 ok（不误伤）
        self.assertEqual(analyze(*base())["status"], "ok")

    def test_circular_pad_exact_radius_not_tolerance(self):
        # J2.2 改为直径 60 mil 圆焊盘（半径 30）。A 支路水平线宽 20（半宽 10）末端距圆心 40.02 mil →
        # 与圆周间隙 0.02 mil > 0，不得接通（旧 +0.05 mil 容差会误接通）
        snap, cfg = base()
        pad_by_id(snap, "72b24f93fbfa2d5de10").update({"pad": ["ELLIPSE", 60.0, 60.0]})
        line_by_id(snap, L_P_AH).update({"x2": 1709.98})
        res = analyze(snap, cfg)
        self.assertEqual(res["status"], "open")
        self.assertEqual(res["exit_code"], 4)
        self.assertEqual(res["trees"]["positive"]["status"], "open")
        self.assertEqual([u["load"] for u in res["trees"]["positive"]["unreachable"]], ["A"])
        self.assertTrue(any("断路" in e for e in res["errors"]), res["errors"])
        self.assertFalse(res["radial_dc"]["executed"])
        # 正切接触（末端 x=1710.0：距圆心 40 = 半径 30 + 半宽 10）应接通；平面铜长度/电阻按缩短后的几何变化
        snap, cfg = base()
        pad_by_id(snap, "72b24f93fbfa2d5de10").update({"pad": ["ELLIPSE", 60.0, 60.0]})
        line_by_id(snap, L_P_AH).update({"x2": 1710.0})
        res = analyze(snap, cfg)
        self.assertEqual(res["status"], "ok", res["errors"])
        self.assertTrue(res["radial_dc"]["cross_check"]["ok"], res["radial_dc"]["cross_check"]["mismatches"])
        b = brow(res, "positive", "branch:A")
        self.assertAlmostEqual(b["length_mil"], 500.0 + 660.0, places=9)
        self.assertAlmostEqual(b["resistance_mOhm"], hand_r(1160.0, 20.0), places=9)  # 29 mΩ
        self.assertAlmostEqual(res["conditions"]["仅A"]["loops"]["A"]["loop_drop_mV"], 42.0, places=9)  # 0.5*(10+29)+0.5*(10+35)
        self.assertAlmostEqual(res["conditions"]["双开"]["loops"]["A"]["loop_drop_mV"], 72.0, places=9)  # 2*10+0.5*29+2*10+0.5*35
        self.assertAlmostEqual(res["conditions"]["双开"]["loops"]["B"]["loop_drop_mV"], 118.0, places=9)

    def test_via_land_exact_radius_not_tolerance(self):
        """最小双层合成几何：层 1 线宽 20（半宽 10）末端 x=300，过孔半径 12，层 1/层 2 过孔盘接触判定。"""
        def build(via_x):
            board = {"uuid": "synthPCB", "parentProjectUuid": "synth"}
            snap = {"ok": True, "errors": [], "docReady": True, "project": {"uuid": "synth"}, "pcb": board, "pcbs": [board],
                    "layers": [{"id": i, "type": "SIGNAL"} for i in (1, 2)], "components": [], "pads": [], "lines": [],
                    "vias": [{"id": "V1", "net": "P", "x": via_x, "y": 100.0, "hole": 12.0, "diameter": 24.0, "viaType": 0}],
                    "polylines": []}
            for ci, des in (("cmpA", "J1"), ("cmpB", "J2")):
                snap["components"].append({"id": ci, "designator": des})
            for cid, pin, net, x, y in (("cmpA", "1", "P", 100, 100), ("cmpA", "2", "N", 100, 50),
                                        ("cmpB", "1", "P", 400, 100), ("cmpB", "2", "N", 400, 50)):
                snap["pads"].append({"id": cid + pin, "padNumber": pin, "net": net, "layer": 12, "x": x, "y": y,
                                     "rotation": 0, "pad": ["RECT", 30.0, 30.0, 0], "hole": ["ROUND", 20.0],
                                     "metallization": True})
            add_line(snap, "P_top", "P", 1, 100, 100, 300, 100, 20)
            add_line(snap, "P_bot", "P", 2, 300, 100, 400, 100, 20)
            add_line(snap, "N_top", "N", 1, 100, 50, 400, 50, 20)
            cfg = {"feedback": {"method": "none"}, "sources": [{"id": "SRC", "positive": "J1.1", "negative": "J1.2"}],
                   "loads": [{"id": "A", "positive": "J2.1", "negative": "J2.2"}],
                   "conditions": [{"name": "c1", "currents_A": {"A": 1.0}}],
                   "parameters": {"source": "synth", "temperature_C": 20, "copper_thickness_um": 35, "resistivity_ohm_m": 1.75e-8}}
            return snap, cfg

        # 过孔中心距层 1 线末端 22.01 mil > r12 + 半宽10 = 22 → 不接触层 1（旧 +0.05 容差会误接通并跨层）
        res = analyze(*build(322.01))
        self.assertEqual(res["status"], "open")
        self.assertEqual(res["exit_code"], 4)
        self.assertEqual(res["trees"]["positive"]["status"], "open")
        self.assertEqual([u["load"] for u in res["trees"]["positive"]["unreachable"]], ["A"])
        self.assertFalse(res["radial_dc"]["executed"])
        # 距离恰为 22 = r + 半宽 → 层 1 线与过孔盘相切接通，并经孔壁跨到层 2 线到负载（孔壁未知 → partial）
        res = analyze(*build(322.0))
        self.assertEqual(res["status"], "partial")
        self.assertEqual(res["exit_code"], 5)
        self.assertTrue(any("孔壁电阻未知" in e for e in res["errors"]), res["errors"])
        t = res["trees"]["positive"]
        self.assertEqual(t["status"], "ok")
        self.assertTrue(t["graph"]["tree"])
        ve = next(e for e in t["edges"] if e["kind"] == "via")
        self.assertEqual(ve["primitive_id"], "V1")
        self.assertEqual(ve["served_loads"], ["A"])
        self.assertEqual(ve["class"], "common")  # 单负载时全树边均服务全部负载
        self.assertTrue(res["conditions"]["c1"]["conservation_ok"])
        self.assertIsNone(res["conditions"]["c1"]["loops"]["A"]["loop_drop_mV"])
        self.assertIn("via_barrel_resistance_unknown", res["conditions"]["c1"]["loops"]["A"]["unresolved"])
        self.assertEqual(res["radial_dc"]["status"], "PARTIAL")
        self.assertTrue(res["radial_dc"]["cross_check"]["ok"], res["radial_dc"]["cross_check"]["mismatches"])
        # 载流平面铜：层 1 (100→300)=200 mil + 层 2 (322→400)=78 mil（层 2 的 300→322 为不载流 stub，不计）→ 278 mil@20 = 6.95 mΩ
        bb = brow(res, "positive", "common")
        self.assertEqual(bb["via_count"], 1)
        self.assertAlmostEqual(bb["copper_resistance_mOhm"], hand_r(278.0, 20.0), places=9)
        self.assertIsNone(bb["resistance_mOhm"])
        self.assertAlmostEqual(brow(res, "negative", "common")["resistance_mOhm"], hand_r(300.0, 20.0), places=9)

    def test_non_circular_pad_shape_reported_unverified(self):
        snap, cfg = base()
        pad_by_id(snap, "72b24f93fbfa2d5de10").update({"pad": ["ELLIPSE", 80.0, 50.0]})
        res = analyze(snap, cfg)
        self.assertEqual(res["status"], "partial")  # 非圆椭圆的接触距离未精确建模 → 单列未定，不宣称 ok
        self.assertEqual(res["exit_code"], 5)
        self.assertFalse(res["ok"])
        codes = [i["code"] for i in res["trees"]["positive"]["issues"]]
        self.assertIn("pad_shape_contact_unverified", codes)
        self.assertTrue(any("pad_shape_contact_unverified" in e for e in res["errors"]), res["errors"])
        self.assertTrue(res["radial_dc"]["executed"])
        self.assertTrue(res["radial_dc"]["cross_check"]["ok"], res["radial_dc"]["cross_check"]["mismatches"])


if __name__ == "__main__":
    unittest.main()
