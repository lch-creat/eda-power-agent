#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""V0.3 原理图自动生成回归测试（只用标准库 unittest，不启动 EDA）。

覆盖：
  * 规格解析 / 计算闸门：标准请求 ALLOW_DRAFT；31 V 峰值 BLOCK；反馈上臂公差变更重算显示值
  * 计划与离线几何：11 器件 / 6 网络 / 1 有意悬空；46 导线段由 16 条网络折线完整覆盖；无几何错误
  * 网表比较器：期望拓扑通过；无极性两端器件允许互换；FB/SW 互换、C2 断开、VIN/VOUT 合并均可检出
  * 会话归属：SessionRegistry + acquire_session / close_owned_session / open_owned_session
    对用户或其它任务会话只借用不关闭；acceptance/background 遇外部会话拒绝；background 仅用 headless
  * 摘要输出：运行模式、复验依据、会话归属行与总体结论
"""
import copy
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VERIFY = os.path.join(ROOT, "verify")
if VERIFY not in sys.path:
    sys.path.insert(0, VERIFY)

import sch_compare as sc  # noqa: E402
import sch_gen  # noqa: E402
import sch_plan  # noqa: E402
import sch_spec  # noqa: E402


class FakeCli:
    """最小 EdaCli 替身：不访问真实 EDA。"""

    def __init__(self, sessions=None):
        self.sessions = list(sessions or [])
        self.closed = []
        self.opened = []
        self.invoked = []
        self._seq = 0

    def list_sessions(self):
        return [dict(s) for s in self.sessions]

    def open_project(self, project_file, headless=False):
        self._seq += 1
        sid = "new-%d" % self._seq
        self.opened.append({"project_file": project_file, "headless": bool(headless), "sid": sid})
        self.sessions.append({"sessionId": sid, "status": "alive", "headless": bool(headless),
                              "origin": "cli", "path": project_file, "title": None})
        return {"ok": True, "value": {"sessionId": sid, "headless": bool(headless), "origin": "cli"}}

    def invoke(self, sid, js_name, args=None, timeout_ms=0):
        self.invoked.append((sid, js_name))
        return ({"ok": True, "value": {"ok": True, "project": {"uuid": "proj-uuid"},
                                       "pages": [{"name": "P1"}]}}, "code.js")

    def close_session(self, sid, destroy=True):
        self.closed.append((sid, bool(destroy)))
        for s in self.sessions:
            if s.get("sessionId") == sid:
                s["status"] = "closed"
        return {"ok": True, "value": {"sessionId": sid, "status": "closed"}}


def _alive(sid, path, headless=False, origin="cli"):
    return {"sessionId": sid, "status": "alive", "headless": bool(headless), "origin": origin,
            "path": path, "title": None}


class V03PlanAndGateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec = sch_spec.build_spec()
        cls.design, cls.result, cls.gate = sch_gen.analyze_spec(cls.spec)
        cls.plan = sch_plan.build_plan(cls.spec, cls.gate, cls.result)
        cls.geom_ok, cls.geom = sch_plan.offline_checks(cls.plan)

    def test_spec_and_gate_allow_draft(self):
        self.assertEqual(self.spec["schema"], "voltreach.sch.spec.v1")
        self.assertEqual(self.spec["meta"]["topology"], "tps54302-ddc-enfloat-dual-load-v1")
        self.assertTrue(self.spec["meta"]["draft"])
        self.assertFalse(self.spec["meta"]["production_bom"])
        self.assertEqual(len(self.spec["buck_design"]["spec"]["loads"]), 2)
        self.assertEqual(self.gate["decision"], "ALLOW_DRAFT")
        self.assertTrue(self.gate["write_allowed"])
        self.assertTrue(self.gate["draft_required"])
        self.assertEqual(self.gate["hard_failures"], [])

    def test_31v_peak_blocked_before_write(self):
        spec31 = sch_spec.build_spec(vin_peak_v=31)
        _, _, gate31 = sch_gen.analyze_spec(spec31)
        self.assertEqual(gate31["decision"], "BLOCK")
        self.assertFalse(gate31["write_allowed"])
        self.assertTrue(gate31["hard_failures"])
        joined = " ".join(gate31.get("reasons") or [])
        self.assertIn("input_voltage_peak", joined)
        # 闸门结果中硬性失败项须可定位到 31 V 峰值
        hard_dump = repr(gate31["hard_failures"])
        self.assertIn("31", hard_dump)

    def test_r_top_tolerance_change_recomputes_value(self):
        spec2 = sch_spec.build_spec()
        spec2["buck_design"]["passives"]["resistors"]["r_top"]["tolerance"] = 0.002
        sch_gen.rebind_component_values(spec2)
        _, _, gate2 = sch_gen.analyze_spec(spec2)
        self.assertEqual(gate2["decision"], "ALLOW_DRAFT")
        self.assertEqual(spec2["schematic"]["component_values"]["R1"], "73.9kΩ ±0.2%")

    def test_plan_components_nets_and_geometry(self):
        plan = self.plan
        self.assertEqual(len(plan["components"]), 11)
        self.assertEqual(sorted(plan["expected_nets"].keys()),
                         ["BOOT", "FB", "GND", "SW", "VIN", "VOUT"])
        self.assertEqual(plan["intentional_open"], ["U1.5"])
        self.assertEqual(plan["no_connects"][0]["designator"], "U1")
        self.assertEqual(plan["no_connects"][0]["pinNumber"], "5")
        self.assertEqual(len(plan["wires"]), 46)
        self.assertEqual(len(plan["wire_trails"]), 16)
        self.assertEqual(self.geom["wire_count"], 46)
        self.assertEqual(self.geom["trail_count"], 16)
        self.assertEqual(self.geom["trail_errors"], [])
        self.assertTrue(self.geom_ok, self.geom.get("errors"))
        self.assertEqual(self.geom["pin_count"], 26)
        self.assertEqual(self.geom["open_pins"], ["U1.5"])
        self.assertEqual(len(self.geom["crossings"]), 3)

    def test_wire_trails_cover_all_segments(self):
        # 每条折线记录其经行导线索引；16 条折线须不重不漏覆盖全部 46 段导线
        idx = []
        for tr in self.plan["wire_trails"]:
            self.assertEqual(len(tr["points"]), len(tr["wire_indices"]) + 1)
            idx.extend(tr["wire_indices"])
        self.assertEqual(sorted(idx), list(range(len(self.plan["wires"]))))

    def test_offline_crossings_are_expected(self):
        # 交叉仅限计划声明的 GND 与 SW/VIN/VOUT，且不同网交叉不代表连通
        by_pair = {(c[0], c[1]) for c in self.geom["crossings"]}
        self.assertEqual(by_pair, {("GND", "SW"), ("GND", "VIN"), ("GND", "VOUT")})


class V03ComparatorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec = sch_spec.build_spec()
        cls.design, cls.result, cls.gate = sch_gen.analyze_spec(cls.spec)
        cls.plan = sch_plan.build_plan(cls.spec, cls.gate, cls.result)

    def _view(self, pin_net=None, net_names=None):
        exp = sc.expected_view_from_plan(self.plan)
        pn = dict(exp.pin_net) if pin_net is None else pin_net
        nn = dict(exp.net_names) if net_names is None else net_names
        return sc.NetlistView("unit", pin_net=pn, net_names=nn)

    def test_expected_tuples_pass(self):
        r = sc.compare_view_to_plan(self._view(), self.plan)
        self.assertTrue(r["ok"], r["diagnostics"])

    def test_nonpolar_two_pin_swap_allowed(self):
        exp = sc.expected_view_from_plan(self.plan)
        pn = dict(exp.pin_net)
        pn["C1.1"], pn["C1.2"] = pn["C1.2"], pn["C1.1"]
        pn["R1.1"], pn["R1.2"] = pn["R1.2"], pn["R1.1"]
        r = sc.compare_view_to_plan(self._view(pin_net=pn), self.plan)
        self.assertTrue(r["ok"], r["diagnostics"])
        pairs = {tuple(sorted(x)) for x in r["nonpolar_swaps_used"]}
        self.assertIn(("C1.1", "C1.2"), pairs)
        self.assertIn(("R1.1", "R1.2"), pairs)

    def test_swap_fb_sw_detected(self):
        exp = sc.expected_view_from_plan(self.plan)
        pn = dict(exp.pin_net)
        self.assertEqual(pn["U1.4"], "FB")
        pn["U1.4"] = "SW"
        r = sc.compare_view_to_plan(self._view(pin_net=pn), self.plan)
        self.assertFalse(r["ok"])
        self.assertTrue(any("U1.4" in d for d in r["diagnostics"]))

    def test_open_c2_one_end_detected(self):
        exp = sc.expected_view_from_plan(self.plan)
        pn = dict(exp.pin_net)
        pn["C2.1"] = None
        r = sc.compare_view_to_plan(self._view(pin_net=pn), self.plan)
        self.assertFalse(r["ok"])
        self.assertTrue(any("C2.1" in d or "悬空" in d for d in r["diagnostics"]))

    def test_merge_vin_vout_detected(self):
        exp = sc.expected_view_from_plan(self.plan)
        pn = dict(exp.pin_net)
        for p in self.plan["expected_nets"]["VIN"]:
            pn[p] = "VOUT"
        r = sc.compare_view_to_plan(self._view(pin_net=pn), self.plan)
        self.assertFalse(r["ok"])
        self.assertTrue(r["diagnostics"])

    def test_net_rename_only_still_passes(self):
        exp = sc.expected_view_from_plan(self.plan)
        pn = {p: ("N_" + n if n else n) for p, n in exp.pin_net.items()}
        r = sc.compare_view_to_plan(self._view(pin_net=pn), self.plan)
        self.assertTrue(r["ok"], r["diagnostics"])

    def test_missing_pin_detected(self):
        exp = sc.expected_view_from_plan(self.plan)
        pn = dict(exp.pin_net)
        pn.pop("J3.2")
        r = sc.compare_view_to_plan(self._view(pin_net=pn), self.plan)
        self.assertFalse(r["ok"])
        self.assertIn("J3.2", r["missing_pins_in_netlist"])


class V03SessionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.reg_path = os.path.join(self.tmp.name, "registry.json")
        self.reg = sch_gen.SessionRegistry(self.reg_path)
        self.proj = os.path.join(self.tmp.name, "demo", "demo.eprj3")
        self.sleep_patch = mock.patch.object(sch_gen.time, "sleep", lambda s: None)
        self.sleep_patch.start()

    def tearDown(self):
        self.sleep_patch.stop()
        self.tmp.cleanup()

    def test_registry_ownership_roundtrip(self):
        self.reg.register("sid-1", self.proj, "visible", False, origin="cli")
        self.assertTrue(self.reg.is_owned("sid-1"))
        self.assertFalse(self.reg.is_owned("sid-user"))
        reg2 = sch_gen.SessionRegistry(self.reg_path)
        self.assertTrue(reg2.is_owned("sid-1"))
        reg2.set_status("sid-1", "kept_open")
        self.assertEqual(sch_gen.SessionRegistry(self.reg_path).entry("sid-1")["status"], "kept_open")
        self.assertIsNone(self.reg.entry("sid-user"))

    def test_close_external_never_calls_cli(self):
        cli = FakeCli([_alive("sid-user", self.proj, origin="user")])
        rec = sch_gen.close_owned_session(cli, self.reg, "sid-user", "write", "清理")
        self.assertTrue(rec.get("skipped"))
        self.assertFalse(rec["closed_by_us"])
        self.assertEqual(cli.closed, [])

    def test_close_owned_calls_cli_and_marks_status(self):
        self.reg.register("sid-1", self.proj, "acceptance", False)
        cli = FakeCli([_alive("sid-1", self.proj)])
        rec = sch_gen.close_owned_session(cli, self.reg, "sid-1", "write", "保存后轮换")
        self.assertTrue(rec["closed_by_us"])
        self.assertEqual(cli.closed, [("sid-1", True)])
        self.assertEqual(self.reg.entry("sid-1")["status"], "closed_by_program")

    def test_acceptance_refuses_external_alive_session(self):
        cli = FakeCli([_alive("sid-user", self.proj, origin="user")])
        with self.assertRaises(sch_gen.EdaCliError):
            sch_gen.acquire_session(cli, self.reg, self.proj, "acceptance")
        self.assertEqual(cli.closed, [])
        self.assertEqual(cli.opened, [])
        self.assertFalse(self.reg.is_owned("sid-user"))

    def test_background_refuses_non_headless_alive_session(self):
        cli = FakeCli([_alive("sid-user", self.proj)])
        with self.assertRaises(sch_gen.EdaCliError):
            sch_gen.acquire_session(cli, self.reg, self.proj, "background")
        self.assertEqual(cli.closed, [])
        self.assertEqual(cli.opened, [])

    def test_visible_borrows_external_without_closing(self):
        cli = FakeCli([_alive("sid-user", self.proj, origin="user")])
        sid, rec, _ = sch_gen.acquire_session(cli, self.reg, self.proj, "visible")
        self.assertEqual(sid, "sid-user")
        self.assertTrue(rec["reused"])
        self.assertFalse(rec["owned_by_tool"])
        self.assertIn("外部会话", rec["ownership_note"])
        self.assertEqual(cli.opened, [])
        self.assertEqual(cli.closed, [])

    def test_visible_reuses_owned_without_reopen(self):
        self.reg.register("sid-1", self.proj, "visible", False)
        cli = FakeCli([_alive("sid-1", self.proj)])
        sid, rec, _ = sch_gen.acquire_session(cli, self.reg, self.proj, "visible")
        self.assertEqual(sid, "sid-1")
        self.assertTrue(rec["reused"])
        self.assertTrue(rec["owned_by_tool"])
        self.assertEqual(cli.opened, [])

    def test_acceptance_opens_visible_and_registers(self):
        cli = FakeCli([])
        sid, rec, _ = sch_gen.acquire_session(cli, self.reg, self.proj, "acceptance")
        self.assertTrue(rec["owned_by_tool"])
        self.assertFalse(rec["reused"])
        self.assertFalse(rec["headless"])
        self.assertEqual(cli.opened[0]["headless"], False)
        self.assertTrue(self.reg.is_owned(sid))

    def test_background_opens_headless_only(self):
        cli = FakeCli([])
        sid, rec, _ = sch_gen.acquire_session(cli, self.reg, self.proj, "background")
        self.assertTrue(rec["owned_by_tool"])
        self.assertTrue(rec["headless"])
        self.assertEqual(cli.opened[0]["headless"], True)
        self.assertTrue(self.reg.is_owned(sid))

    def test_background_reuses_owned_headless(self):
        self.reg.register("sid-h", self.proj, "background", True)
        cli = FakeCli([_alive("sid-h", self.proj, headless=True)])
        sid, rec, _ = sch_gen.acquire_session(cli, self.reg, self.proj, "background")
        self.assertEqual(sid, "sid-h")
        self.assertTrue(rec["reused"])
        self.assertEqual(cli.opened, [])

    def test_reopen_refuses_external_session(self):
        cli = FakeCli([_alive("sid-user", self.proj)])
        with self.assertRaises(sch_gen.EdaCliError):
            sch_gen.open_owned_session(cli, self.reg, self.proj, "acceptance")
        self.assertEqual(cli.opened, [])
        self.assertEqual(cli.closed, [])

    def test_reopen_headless_only_for_background(self):
        cli = FakeCli([])
        sid, _, _, rec = sch_gen.open_owned_session(cli, self.reg, self.proj, "background")
        self.assertTrue(rec["headless"])
        self.assertEqual(cli.opened[0]["headless"], True)
        self.assertTrue(self.reg.is_owned(sid))


class V03SummaryTests(unittest.TestCase):
    def test_summary_lists_run_mode_and_ownership(self):
        report = {
            "generated_at": "2026-01-01 00:00:00",
            "topology": "tps54302-ddc-enfloat-dual-load-v1",
            "engine": {"name": "verify/buck.py", "version": "0.2.2"},
            "target": {"projectId": "pid", "pageName": "P1", "editorVersion": "4.1.123"},
            "run_mode": "visible",
            "verification_basis": "same_session_after_save",
            "session_management": {"sessions": [
                {"phase": "write", "sessionId": "sid-1", "origin": "cli", "headless": False,
                 "owned_by_tool": True, "opened_by_us": True, "reused": False,
                 "closed_by_us": False, "kept_open": True},
                {"phase": "close_write", "sessionId": "sid-2", "closed_by_us": True,
                 "result": {"ok": True}},
            ]},
            "gate": {"decision": "ALLOW_DRAFT", "buck_status": "PASS", "buck_exit_code": 0,
                     "write_allowed": True, "draft_required": True},
            "presave": {"netlist_protel": {"ok": True, "actual_groups": []},
                        "netlist_jlc": {"ok": True, "actual_groups": []},
                        "attributes": {"ok": True}, "geometry_readback": {"ok": True},
                        "erc": {"executed": True, "count": 0, "error_count": 0, "warn_count": 0,
                                "by_rule": {}, "entries": []}},
            "after_reopen": {"netlist_protel": {"ok": True, "actual_groups": []},
                             "netlist_jlc": {"ok": True, "actual_groups": []},
                             "attributes": {"ok": True}, "geometry_readback": {"ok": True},
                             "erc": {"executed": True, "count": 0, "error_count": 0, "warn_count": 0,
                                     "by_rule": {}, "entries": []}},
            "consistency": {},
            "overall": {"ok": True, "checks": {"gate_write_allowed": True, "save_ok": True}},
        }
        with tempfile.TemporaryDirectory() as td:
            sch_gen._write_verification_summary(td, report)
            with open(os.path.join(td, "verification_summary.txt"), encoding="utf-8") as f:
                text = f.read()
        self.assertIn("运行模式: visible | 复验依据: same_session_after_save", text)
        self.assertIn("会话[write] sid-1", text)
        self.assertIn("kept_open=True", text)
        self.assertIn("关闭[close_write] sid-2", text)
        self.assertIn("[after_save_same_session]", text)
        self.assertNotIn("[after_reopen]", text)
        self.assertIn("[overall] PASS", text)


if __name__ == "__main__":
    unittest.main()
