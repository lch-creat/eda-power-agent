#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""V0.4.1 补修回归测试（纯离线，不启动 EDA）。

覆盖补修单 28 的 A/B 两部分：
  B 七类离线误通过：采集失败、飞线读取失败、DRC 分组与总数矛盾、板框缺闭合边、
    过孔孔径>=外径、线宽非正/非有限/类型无效、重开后 PCB UUID 变化
  A 写入前保护：历史 owned 会话（acceptance/background）不写不关、visible 需显式隔离目标且不得接管外部会话、
    --reset 停用、非空/已有板框/已有走线拒绝、多板歧义、工程/PCB 身份不符、采集不完整均零写入拒绝；
    正常新建 mock 新板仍可完成同步→布局→保存→重开→校验
"""
import contextlib
import copy
import io
import json
import math
import os
import pathlib
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for p in (HERE, os.path.join(ROOT, "verify")):
    if p not in sys.path:
        sys.path.insert(0, p)

import pcb_plan as pp  # noqa: E402
import pcb_compare as pc  # noqa: E402
import pcb_gen as pg  # noqa: E402
import test_v04 as tv4  # noqa: E402

PROJ_UUID = "proj-mock-0001"
PCB_UUID = "pcb-mock-0001"


def _snap_base(plan, project_uuid=PROJ_UUID, pcb_uuid=PCB_UUID, pcbs_count=1, parent=None):
    s = tv4._good_snapshot(plan)
    s["project"] = {"uuid": project_uuid, "friendlyName": "Mock V0.4.1", "name": "/Mock V0.4.1"}
    s["pcb"] = {"uuid": pcb_uuid, "name": "PCB1", "parentProjectUuid": parent if parent is not None else project_uuid}
    s["pcbs"] = [{"uuid": pcb_uuid, "name": "PCB1", "parentProjectUuid": parent if parent is not None else project_uuid,
                  "itemType": "PCB"}]
    if pcbs_count > 1:
        for i in range(2, pcbs_count + 1):
            s["pcbs"].append({"uuid": "pcb-extra-%d" % i, "name": "PCB%d" % i,
                              "parentProjectUuid": project_uuid, "itemType": "PCB"})
    s["ok"] = True
    s["errors"] = []
    s["docReady"] = True
    s["ratlinesError"] = None
    s["drc"] = {"executed": True, "state": "passed", "totalCount": 0, "failedItems": 0, "violations": [],
                "groups": [{"name": "Clearance Error", "count": 0}, {"name": "Connection Error", "count": 0}]}
    return s


def _empty_snapshot(plan, project_uuid=PROJ_UUID, pcb_uuid=PCB_UUID, pcbs_count=1, parent=None):
    s = _snap_base(plan, project_uuid=project_uuid, pcb_uuid=pcb_uuid, pcbs_count=pcbs_count, parent=parent)
    s["components"], s["pads"], s["lines"], s["vias"], s["polylines"] = [], [], [], [], []
    s["drc"] = {"executed": False, "skipped": True}
    return s


def _after_sync_snapshot(plan, project_uuid=PROJ_UUID, pcb_uuid=PCB_UUID):
    _, after = tv4._good_sync(plan)
    after["project"] = {"uuid": project_uuid, "friendlyName": "Mock V0.4.1", "name": "/Mock V0.4.1"}
    after["pcb"] = {"uuid": pcb_uuid, "name": "PCB1", "parentProjectUuid": project_uuid}
    after["pcbs"] = [{"uuid": pcb_uuid, "name": "PCB1", "parentProjectUuid": project_uuid, "itemType": "PCB"}]
    after["ok"] = True
    after["errors"] = []
    after["docReady"] = True
    after["ratlinesError"] = None
    return after


def _presave_snapshot(plan):
    s = _snap_base(plan)
    s["drc"] = {"executed": False, "skipped": True}
    s["ratlines"] = []
    return s


class V041OfflineCounterexampleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan = pp.build_plan()
        cls.good = _snap_base(cls.plan)
        cls.rep = pc.verify_snapshot(cls.good, cls.plan)

    def _verify(self, snap, **kw):
        return pc.verify_snapshot(snap, self.plan, **kw)

    # ---- B1 采集失败 ----
    def test_capture_failed_ok_false_errors_nonempty_blocks_pass(self):
        snap = copy.deepcopy(self.good)
        snap["ok"] = False
        snap["errors"] = ["read failed"]
        rep = self._verify(snap)
        self.assertFalse(rep["overall"]["ok"])
        self.assertEqual(rep["overall"]["status"], "FAIL")
        self.assertFalse(rep["checks"]["capture_ok"])
        self.assertFalse(rep["capture"]["ok"])
        self.assertIn("read failed", json.dumps(rep["capture"], ensure_ascii=False))
        self.assertTrue(any("采集" in e for e in rep["errors"]))
        self.assertFalse(pc.compare_snapshots(self.good, snap, self.plan)["ok"])

    def test_capture_missing_lists_blocks_pass(self):
        for key in ("components", "pads", "lines", "vias", "polylines"):
            snap = copy.deepcopy(self.good)
            snap.pop(key)
            rep = self._verify(snap)
            self.assertFalse(rep["overall"]["ok"], key)
            self.assertFalse(rep["checks"]["capture_ok"], key)
            self.assertIn(key, rep["capture"]["missing_fields"])

    # ---- B2 飞线读取失败 ----
    def test_ratlines_error_nonempty_blocks_zero_claim(self):
        snap = copy.deepcopy(self.good)
        snap["ratlines"] = []
        snap["ratlinesError"] = "failed"
        rep = self._verify(snap)
        self.assertFalse(rep["overall"]["ok"])
        self.assertFalse(rep["checks"]["ratlines_zero"])
        self.assertFalse(rep["ratlines"]["ok"])
        self.assertFalse(rep["ratlines"]["read_ok"])
        self.assertEqual(rep["ratlines"]["count"], 0)
        self.assertTrue(any("飞线读取失败" in e for e in rep["errors"]))

    # ---- B3 DRC 分组与总数矛盾 ----
    def test_drc_group_count_nonzero_with_total_zero_is_inconsistent(self):
        snap = copy.deepcopy(self.good)
        snap["drc"]["groups"] = [{"name": "Clearance Error", "count": 1}, {"name": "Connection Error", "count": 0}]
        rep = self._verify(snap)
        self.assertFalse(rep["overall"]["ok"])
        self.assertFalse(rep["checks"]["drc_clean"])
        self.assertFalse(rep["drc"]["clean_zero_violations"])
        self.assertFalse(rep["drc"]["groups_consistent"])
        self.assertEqual(rep["drc"]["verdict"], "inconsistent")
        self.assertTrue(any("DRC 证据矛盾" in e for e in rep["errors"]))

    def test_drc_total_nonzero_but_groups_all_zero_is_inconsistent(self):
        snap = copy.deepcopy(self.good)
        snap["drc"].update(totalCount=2, state="failed")
        rep = self._verify(snap)
        self.assertFalse(rep["overall"]["ok"])
        self.assertFalse(rep["drc"]["groups_consistent"])
        self.assertEqual(rep["drc"]["verdict"], "inconsistent")

    # ---- B4 板框缺闭合边 ----
    def test_outline_open_missing_closing_edge_rejected_even_bbox_same(self):
        snap = copy.deepcopy(self.good)
        snap["polylines"][0]["polygon"].__delitem__(slice(-2, None))
        rep = self._verify(snap)
        self.assertFalse(rep["overall"]["ok"])
        self.assertFalse(rep["checks"]["board_outline_ok"])
        self.assertFalse(rep["board_outline"]["closed"])
        self.assertEqual(rep["board_outline"]["bbox"], [0.0, 0.0, 3000.0, 1500.0])
        self.assertTrue(any("未闭合" in e for e in rep["errors"]))
        self.assertFalse(pc.compare_snapshots(self.good, snap, self.plan)["ok"])

    def test_outline_not_rectangle_or_wrong_width_rejected(self):
        snap = copy.deepcopy(self.good)
        # 三角形：三点闭合，但缺角、边集合不符
        snap["polylines"][0]["polygon"] = [0, 0, "L", 3000, 0, "L", 3000, 1500, "L", 0, 0]
        rep = self._verify(snap)
        self.assertFalse(rep["overall"]["ok"])
        self.assertFalse(rep["checks"]["board_outline_ok"])
        snap2 = copy.deepcopy(self.good)
        snap2["polylines"][0]["width"] = 99
        rep2 = self._verify(snap2)
        self.assertFalse(rep2["overall"]["ok"])
        self.assertFalse(rep2["board_outline"]["width_ok"])
        # 两个板框
        snap3 = copy.deepcopy(self.good)
        snap3["polylines"].append(copy.deepcopy(snap3["polylines"][0]))
        snap3["polylines"][1]["id"] = "P2"
        self.assertFalse(self._verify(snap3)["checks"]["board_outline_ok"])

    # ---- B5 过孔孔径 >= 外径 ----
    def test_via_hole_larger_or_equal_diameter_rejected_before_graph(self):
        for hole in (30, 24):
            snap = copy.deepcopy(self.good)
            snap["vias"][0]["hole"] = hole
            rep = self._verify(snap)
            self.assertFalse(rep["overall"]["ok"], hole)
            self.assertFalse(rep["checks"]["geometry_valid"])
            self.assertEqual(rep["geometry"]["errors"] and True, True)
            self.assertTrue(any("过孔" in e and "几何无效" in e for e in rep["errors"]))
            # 建图前拦截：未进行连通/路径图计算
            self.assertFalse(rep["copper"]["connectivity_checked"])
            self.assertEqual(rep["copper"]["connectivity"], {})
            self.assertTrue(rep["paths"].get("graph_skipped"))
            self.assertFalse(rep["checks"]["physical_connectivity_ok"])

    # ---- B6 负数/非正/非有限/类型无效线宽 ----
    def test_negative_or_invalid_width_rejected(self):
        for bad in (-1, 0, float("nan"), float("inf"), "abc", None, True):
            snap = copy.deepcopy(self.good)
            snap["lines"][25]["width"] = bad
            rep = self._verify(snap)
            self.assertFalse(rep["overall"]["ok"], repr(bad))
            self.assertFalse(rep["checks"]["geometry_valid"], repr(bad))
            self.assertTrue(any("宽度无效" in e for e in rep["errors"]), repr(bad))
            self.assertFalse(rep["copper"]["ok"], repr(bad))

    def test_invalid_coordinates_or_layers_rejected_without_crash(self):
        snap = copy.deepcopy(self.good)
        snap["lines"][3]["x1"] = float("nan")
        rep = self._verify(snap)
        self.assertFalse(rep["overall"]["ok"])
        self.assertFalse(rep["checks"]["geometry_valid"])
        snap2 = copy.deepcopy(self.good)
        snap2["components"][0]["rotation"] = "bad"
        rep2 = self._verify(snap2)
        self.assertFalse(rep2["overall"]["ok"])
        self.assertFalse(rep2["checks"]["geometry_valid"])
        snap3 = copy.deepcopy(self.good)
        snap3["lines"][0]["layer"] = "top"
        rep3 = self._verify(snap3)
        self.assertFalse(rep3["overall"]["ok"])
        self.assertFalse(rep3["checks"]["geometry_valid"])

    # ---- B7 重开后 PCB UUID 改变 / 工程 UUID 改变 ----
    def test_compare_rejects_pcb_uuid_change(self):
        pre = _presave_snapshot(self.plan)
        post = copy.deepcopy(self.good)
        post["pcb"]["uuid"] = "DIFFERENT"
        cmp = pc.compare_snapshots(pre, post, self.plan)
        self.assertFalse(cmp["ok"])
        self.assertFalse(cmp["checks"]["pcb_uuid_equal"])
        self.assertTrue(any("PCB 身份不一致" in e for e in cmp["errors"]))
        self.assertEqual(cmp["details"]["identity"]["post_pcb_uuid"], "DIFFERENT")

    def test_compare_rejects_project_uuid_change(self):
        pre = _presave_snapshot(self.plan)
        post = copy.deepcopy(self.good)
        post["project"]["uuid"] = "OTHER-PROJ"
        cmp = pc.compare_snapshots(pre, post, self.plan)
        self.assertFalse(cmp["ok"])
        self.assertFalse(cmp["checks"]["project_uuid_equal"])

    def test_compare_rejects_invalid_geometry_even_if_ids_same(self):
        pre = _presave_snapshot(self.plan)
        post = copy.deepcopy(self.good)
        post["vias"][0]["hole"] = 30
        cmp = pc.compare_snapshots(pre, post, self.plan)
        self.assertFalse(cmp["ok"])
        self.assertFalse(cmp["checks"]["geometry_valid"])

    # ---- 调试/预保存口径不得显示已检查且干净 ----
    def test_debug_report_never_shows_drc_clean_or_checked(self):
        snap = copy.deepcopy(self.good)
        snap["drc"] = {"executed": False, "skipped": True}
        rep = self._verify(snap, drc_required=False)
        self.assertFalse(rep["drc"]["clean_zero_violations"])
        self.assertEqual(rep["drc"]["verdict"], "not_run_pre_save")
        self.assertFalse(rep["checks"]["drc_clean"])
        self.assertFalse(rep["checks"]["drc_executed"])
        self.assertFalse(rep["overall"]["drc_required"])
        self.assertFalse(rep["overall"]["drc_checked"])
        self.assertFalse(rep["overall"]["drc_claimed_clean"])
        self.assertTrue(rep["overall"]["ok"])  # 仅其余项可判定
        with tempfile.TemporaryDirectory() as t:
            pg._write_summary(t, rep, None, None, {"run_mode": "visible"})
            txt = pathlib.Path(t, "verification_summary.txt").read_text(encoding="utf-8")
            self.assertIn("未检查", txt)
            self.assertNotIn("DRC: clean", txt)
            self.assertNotIn("DRC: passed", txt)
        # 正式验收口径（drc_required=True）同样输入必须失败
        rep2 = self._verify(snap, drc_required=True)
        self.assertFalse(rep2["overall"]["ok"])
        self.assertFalse(rep2["checks"]["drc_clean"])


class V041TargetGateUnitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan = pp.build_plan()

    def test_empty_single_target_passes(self):
        r = pc.validate_empty_target(_empty_snapshot(self.plan), self.plan, project_uuid=PROJ_UUID)
        self.assertTrue(r["ok"], r["errors"])
        self.assertTrue(r["empty"])
        self.assertEqual(r["pcb_count"], 1)
        self.assertEqual(r["pcb_uuid"], PCB_UUID)

    def test_multi_pcb_rejected(self):
        r = pc.validate_empty_target(_empty_snapshot(self.plan, pcbs_count=2), self.plan, project_uuid=PROJ_UUID)
        self.assertFalse(r["ok"])
        self.assertEqual(r["pcb_count"], 2)
        self.assertTrue(any("不唯一" in e for e in r["errors"]))

    def test_missing_pcbs_list_rejected(self):
        s = _empty_snapshot(self.plan)
        s.pop("pcbs")
        r = pc.validate_empty_target(s, self.plan, project_uuid=PROJ_UUID)
        self.assertFalse(r["ok"])
        self.assertTrue(any("PCB 列表" in e for e in r["errors"]))

    def test_project_uuid_mismatch_rejected(self):
        r = pc.validate_empty_target(_empty_snapshot(self.plan, project_uuid="OTHER"), self.plan, project_uuid=PROJ_UUID)
        self.assertFalse(r["ok"])
        self.assertTrue(any("工程 UUID" in e for e in r["errors"]))

    def test_pcb_parent_project_mismatch_rejected(self):
        r = pc.validate_empty_target(_empty_snapshot(self.plan, parent="OTHER"), self.plan, project_uuid=PROJ_UUID)
        self.assertFalse(r["ok"])
        self.assertTrue(any("所属工程" in e for e in r["errors"]))

    def test_nonempty_copper_outline_or_components_rejected(self):
        for key, val in (("lines", [{"id": "L1"}]), ("vias", [{"id": "V1"}]), ("polylines", [{"id": "P1"}]),
                         ("components", [{"id": "C1"}]), ("pads", [{"id": "C1e1"}])):
            s = _empty_snapshot(self.plan)
            s[key] = val
            r = pc.validate_empty_target(s, self.plan, project_uuid=PROJ_UUID)
            self.assertFalse(r["ok"], key)
            self.assertFalse(r["empty"], key)
            self.assertTrue(any("非空" in e for e in r["errors"]), key)

    def test_incomplete_capture_rejected(self):
        s = _empty_snapshot(self.plan)
        s["ok"] = False
        s["errors"] = ["read failed"]
        r = pc.validate_empty_target(s, self.plan, project_uuid=PROJ_UUID)
        self.assertFalse(r["ok"])
        s2 = _empty_snapshot(self.plan)
        s2["lines"] = None
        r2 = pc.validate_empty_target(s2, self.plan, project_uuid=PROJ_UUID)
        self.assertFalse(r2["ok"])


class V041PrewriteGuardTests(unittest.TestCase):
    """模拟写入入口（patch 掉 EDA 会话/回读/同步/应用/保存），证明拒绝时写入调用为零。"""

    @classmethod
    def setUpClass(cls):
        cls.plan = pp.build_plan()

    def _run(self, mode="acceptance", owned=True, new=True, snap=None, extra=None, sync_stop=False,
             happy=False, is_owned=None):
        """返回 (rc, mocks, out_dir/tmp上下文对象需 with 使用) —— 用 contextmanager 包装。"""
        raise NotImplementedError

    @contextlib.contextmanager
    def _harness(self, mode="acceptance", owned=True, new=True, snap=None, extra=None, sync_stop=False,
                 happy=False, is_owned=None):
        tmp = tempfile.TemporaryDirectory()
        t = pathlib.Path(tmp.name)
        (t / "dummy.eprj3").write_text("{}", encoding="utf-8")
        out_dir = t / "out"
        args = SimpleNamespace(project=str(t / "dummy.eprj3"), out_dir=str(out_dir), run_mode=mode,
                               reset=False, keep_open=False, session=None, registry=None,
                               isolated_debug_target=False)
        for k, v in (extra or {}).items():
            setattr(args, k, v)
        with contextlib.ExitStack() as stack:
            def mock(obj, key):
                return stack.enter_context(patch.object(obj, key))
            cli_obj = mock(pg.sg, "EdaCli")
            cli = cli_obj.return_value
            cli.exe = "mock"
            cli.mode.return_value = "mock"
            cli.doctor.return_value = {"ok": True, "value": {"connected": True, "versionMatch": True}}
            reg_cls = mock(pg.sg, "SessionRegistry")
            reg = reg_cls.return_value
            reg.path = str(t / "registry.json")
            reg.is_owned.return_value = owned if is_owned is None else is_owned
            state = {"ok": True, "value": {"ok": True, "project": {"uuid": PROJ_UUID, "friendlyName": "mock"},
                                           "pages": [{"name": "P1"}], "editorVersion": "mock"}}
            acq = mock(pg.sg, "acquire_session")
            acq.return_value = ("test-sid", {
                "phase": "write", "sessionId": "test-sid", "origin": "cli", "headless": mode == "background",
                "owned_by_tool": owned, "opened_by_run": new, "opened_this_run": new, "reused": not new,
                "closed_by_us": False, "kept_open": False}, state)
            if happy:
                s0 = _empty_snapshot(self.plan)
                s1 = _after_sync_snapshot(self.plan)
                s2 = _presave_snapshot(self.plan)
                s3 = _snap_base(self.plan)
                seq = {"snapshot_00_sync_before.json": s0, "snapshot_01_sync_after.json": s1,
                       "snapshot_02_presave.json": s2, "snapshot_03_after_reopen.json": s3}
                rb = mock(pg, "readback_session")
                rb.side_effect = lambda cli_, sid_, out_dir=None, name=None, **kw: copy.deepcopy(seq[name])
                sync = mock(pg, "sync_project")
                sync.return_value = {"ok": True, "imported": True, "saved": True, "componentCount": 11, "padCount": 26,
                                     "projectUuid": PROJ_UUID, "pcbUuid": PCB_UUID}
                app = mock(pg, "apply_plan_session")
                app.return_value = {"ok": True, "placed": ["U1"], "tracksCreated": [1] * 51, "viasCreated": [1] * 7,
                                    "outlineCreated": ["ok"], "projectUuid": PROJ_UUID, "pcbUuid": PCB_UUID}
                save = mock(pg, "save_pcb")
                save.return_value = {"ok": True, "saved": True, "docReady": True, "pcbUuid": PCB_UUID}
            else:
                rb = mock(pg, "readback_session")
                rb.return_value = copy.deepcopy(snap) if snap is not None else _empty_snapshot(self.plan)
                sync = mock(pg, "sync_project")
                if sync_stop:
                    sync.side_effect = pg.sg.EdaCliError("mock stop at sync")
                app = mock(pg, "apply_plan_session")
                save = mock(pg, "save_pcb")
            close = mock(pg.sg, "close_owned_session")
            close.return_value = {"phase": "write", "sessionId": "test-sid", "closed_by_us": True}
            open_new = mock(pg.sg, "open_owned_session")
            open_new.return_value = ("reopen-sid", state, {"ok": True}, {
                "phase": "reopen", "sessionId": "reopen-sid", "origin": "cli", "headless": mode == "background",
                "owned_by_tool": True, "opened_by_us": True, "opened_this_run": True, "reused": False,
                "closed_by_us": False, "kept_open": False})
            with contextlib.redirect_stdout(io.StringIO()):
                rc = pg.cmd_generate(args)
            yield SimpleNamespace(rc=rc, sync=sync, app=app, save=save, close=close, rb=rb, open_new=open_new,
                                  out_dir=out_dir, acq=acq, cli_ctor=cli_obj, args=args)
        tmp.cleanup()

    def _manifest(self, h):
        p = h.out_dir / "run_manifest.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}

    def test_kept_owned_acceptance_refused_zero_writes(self):
        with self._harness("acceptance", owned=True, new=False, snap=_empty_snapshot(self.plan)) as h:
            self.assertNotEqual(h.rc, 0)
            self.assertEqual(h.rc, 10)
            self.assertFalse(h.sync.called)
            self.assertFalse(h.app.called)
            self.assertFalse(h.save.called)
            self.assertFalse(h.close.called)
            self.assertFalse(h.rb.called)
            m = self._manifest(h)
            self.assertEqual(m["refusal"]["stage"], "session_guard")
            self.assertEqual(m["overall"], "REFUSED")

    def test_kept_owned_background_refused_zero_writes(self):
        with self._harness("background", owned=True, new=False, snap=_empty_snapshot(self.plan)) as h:
            self.assertEqual(h.rc, 10)
            self.assertFalse(h.sync.called)
            self.assertFalse(h.app.called)
            self.assertFalse(h.save.called)
            self.assertFalse(h.close.called)

    def test_external_visible_without_flag_refused(self):
        with self._harness("visible", owned=False, new=False, snap=_empty_snapshot(self.plan)) as h:
            self.assertEqual(h.rc, 11)
            self.assertFalse(h.sync.called)
            self.assertFalse(h.app.called)
            self.assertFalse(h.save.called)
            self.assertFalse(h.close.called)
            self.assertEqual(self._manifest(h)["refusal"]["stage"], "visible_target_guard")

    def test_external_visible_with_flag_still_refused(self):
        with self._harness("visible", owned=False, new=False, snap=_empty_snapshot(self.plan),
                           extra={"isolated_debug_target": True}) as h:
            self.assertEqual(h.rc, 10)
            self.assertFalse(h.sync.called)
            self.assertFalse(h.app.called)
            self.assertFalse(h.save.called)
            self.assertFalse(h.close.called)

    def test_owned_visible_with_flag_is_allowed_to_proceed(self):
        # owned 可见调试会话 + 显式隔离目标：允许进入同步（此处让同步抛错停止，验证未被写入前保护拦截）
        with self._harness("visible", owned=True, new=False, snap=_empty_snapshot(self.plan),
                           extra={"isolated_debug_target": True}, sync_stop=True) as h:
            self.assertEqual(h.rc, 8)
            self.assertEqual(h.sync.call_count, 1)
            self.assertFalse(h.app.called)
            self.assertFalse(h.save.called)
            self.assertFalse(h.close.called)  # 历史 owned 会话复用：异常也不自动关闭

    def test_reset_rejected_before_any_eda_or_write_call(self):
        with self._harness("acceptance", owned=True, new=True, snap=_empty_snapshot(self.plan),
                           extra={"reset": True}) as h:
            self.assertEqual(h.rc, 12)
            self.assertFalse(h.cli_ctor.called)
            self.assertFalse(h.acq.called)
            self.assertFalse(h.rb.called)
            self.assertFalse(h.sync.called)
            self.assertFalse(h.app.called)
            self.assertFalse(h.save.called)
            self.assertFalse(h.close.called)
            self.assertEqual(self._manifest(h)["refusal"]["stage"], "reset_disabled")

    def test_existing_copper_rejected_before_sync(self):
        with self._harness("acceptance", owned=True, new=True, snap=_snap_base(self.plan)) as h:
            self.assertEqual(h.rc, 13)
            self.assertFalse(h.sync.called)
            self.assertFalse(h.app.called)
            self.assertFalse(h.save.called)
            m = self._manifest(h)
            self.assertEqual(m["refusal"]["stage"], "target_precheck")
            pre = json.loads((h.out_dir / "target_precheck.json").read_text(encoding="utf-8"))
            self.assertFalse(pre["ok"])
            self.assertFalse(pre["empty"])
            self.assertTrue(any("非空" in e for e in pre["errors"]))

    def test_existing_outline_only_rejected_before_sync(self):
        s = _empty_snapshot(self.plan)
        s["polylines"] = [{"id": "P1", "net": None, "layer": 11, "width": 10,
                           "polygon": [0, 0, "L", 3000, 0, "L", 3000, 1500, "L", 0, 1500, "L", 0, 0]}]
        with self._harness("acceptance", owned=True, new=True, snap=s) as h:
            self.assertEqual(h.rc, 13)
            self.assertFalse(h.sync.called)
            pre = json.loads((h.out_dir / "target_precheck.json").read_text(encoding="utf-8"))
            self.assertEqual(pre["counts"]["polylines"], 1)
            self.assertTrue(any("非空" in e for e in pre["errors"]))

    def test_multi_pcb_rejected_before_sync(self):
        s = _empty_snapshot(self.plan, pcbs_count=2)
        with self._harness("acceptance", owned=True, new=True, snap=s) as h:
            self.assertEqual(h.rc, 13)
            self.assertFalse(h.sync.called)
            pre = json.loads((h.out_dir / "target_precheck.json").read_text(encoding="utf-8"))
            self.assertEqual(pre["pcb_count"], 2)
            self.assertTrue(any("不唯一" in e for e in pre["errors"]))

    def test_wrong_project_target_rejected_before_sync(self):
        s = _empty_snapshot(self.plan, project_uuid="OTHER-PROJECT")
        with self._harness("acceptance", owned=True, new=True, snap=s) as h:
            self.assertEqual(h.rc, 13)
            self.assertFalse(h.sync.called)
            pre = json.loads((h.out_dir / "target_precheck.json").read_text(encoding="utf-8"))
            self.assertTrue(any("工程 UUID" in e for e in pre["errors"]))

    def test_incomplete_capture_rejected_before_sync(self):
        s = _empty_snapshot(self.plan)
        s["ok"] = False
        s["errors"] = ["read failed"]
        with self._harness("acceptance", owned=True, new=True, snap=s) as h:
            self.assertEqual(h.rc, 13)
            self.assertFalse(h.sync.called)
            pre = json.loads((h.out_dir / "target_precheck.json").read_text(encoding="utf-8"))
            self.assertFalse(pre["ok"])

    def test_normal_new_isolated_board_mock_full_flow_passes(self):
        with self._harness("acceptance", owned=True, new=True, happy=True) as h:
            self.assertEqual(h.rc, 0)
            self.assertEqual(h.sync.call_count, 1)
            # 同步固定传 projectUuid + pcbUuid
            a = h.sync.call_args[0]
            self.assertEqual(a[2], PROJ_UUID)
            self.assertEqual(a[3], PCB_UUID)
            # apply 固定传 pcbUuid（关键字），且不接受 reset 参数
            ak = h.app.call_args
            self.assertEqual(ak[0][3], PROJ_UUID)
            self.assertEqual(ak[0][4], PCB_UUID)
            self.assertNotIn("reset", ak[1])
            # 所有 readback 调用都带身份
            for c in h.rb.call_args_list:
                self.assertEqual(c[1].get("project_uuid"), PROJ_UUID)
                if c[0][3] == "snapshot_00_sync_before.json":
                    self.assertIsNone(c[1].get("pcb_uuid"))
                else:
                    self.assertEqual(c[1].get("pcb_uuid"), PCB_UUID)
            # save 传 project_uuid + pcbUuid
            sk = h.save.call_args
            self.assertEqual(sk[0][2], PCB_UUID)
            self.assertEqual(sk[1].get("project_uuid"), PROJ_UUID)
            # 关闭写会话（owned/新）与重开会话；重开新会话再关闭
            phases = [c[0][3] for c in h.close.call_args_list]
            self.assertEqual(phases, ["write", "reopen"])
            m = self._manifest(h)
            self.assertEqual(m["overall"], "PASS")
            self.assertTrue(m["verify_overall"]["ok"])
            self.assertTrue(m["compare_ok"])
            ver = json.loads((h.out_dir / "verify_report.json").read_text(encoding="utf-8"))
            self.assertTrue(ver["overall"]["ok"])
            self.assertTrue(ver["drc"]["clean_zero_violations"])
            self.assertTrue(ver["checks"]["capture_ok"])
            self.assertTrue(ver["checks"]["geometry_valid"])
            self.assertTrue(ver["checks"]["drc_executed"])
            txt = (h.out_dir / "verification_summary.txt").read_text(encoding="utf-8")
            self.assertIn("总体: PASS", txt)


if __name__ == "__main__":
    unittest.main()
