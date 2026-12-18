#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""V0.4.2 补修回归（纯离线）：同步/保存失败即停 + 缺失或矛盾证据不能通过。"""
import contextlib
import copy
import io
import json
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
import test_v041 as t41  # noqa: E402


class V042EvidenceGateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan = pp.build_plan()
        cls.good = t41._snap_base(cls.plan)
        cls.empty = t41._empty_snapshot(cls.plan)

    def test_baseline_good(self):
        self.assertTrue(pc.verify_snapshot(self.good, self.plan)["overall"]["ok"])
        r = pc.validate_empty_target(self.empty, self.plan)
        self.assertTrue(r["ok"], r["errors"])

    def test_empty_target_requires_explicit_docReady_true_and_known_empty_errors(self):
        for key in ("docReady", "errors"):
            s = copy.deepcopy(self.empty)
            del s[key]
            r = pc.validate_empty_target(s, self.plan)
            self.assertFalse(r["ok"], key)
            self.assertTrue(any(key in e for e in r["errors"]), (key, r["errors"]))
        # 非布尔真 / 非空 errors / 非数组 errors 均拒绝
        for val in (False, "true", 1, None):
            s = copy.deepcopy(self.empty)
            s["docReady"] = val
            self.assertFalse(pc.validate_empty_target(s, self.plan)["ok"], repr(val))
        for val in (["boom"], "none", None, {}):
            s = copy.deepcopy(self.empty)
            s["errors"] = val
            self.assertFalse(pc.validate_empty_target(s, self.plan)["ok"], repr(val))
        # 显式空数组 + 布尔 true 才通过
        s = copy.deepcopy(self.empty)
        s["errors"] = []
        s["docReady"] = True
        self.assertTrue(pc.validate_empty_target(s, self.plan)["ok"])

    def test_verify_snapshot_capture_requires_docReady_true_and_errors_list(self):
        for key in ("docReady", "errors"):
            s = copy.deepcopy(self.good)
            del s[key]
            rep = pc.verify_snapshot(s, self.plan)
            self.assertFalse(rep["overall"]["ok"], key)
            self.assertFalse(rep["checks"]["capture_ok"], key)
        s = copy.deepcopy(self.good)
        s["docReady"] = "true"
        self.assertFalse(pc.verify_snapshot(s, self.plan)["checks"]["capture_ok"])
        s = copy.deepcopy(self.good)
        s["errors"] = "x"
        self.assertFalse(pc.verify_snapshot(s, self.plan)["checks"]["capture_ok"])

    def test_compare_rejects_missing_docReady_or_errors(self):
        pre = copy.deepcopy(self.good)
        for key in ("docReady", "errors"):
            post = copy.deepcopy(self.good)
            del post[key]
            cmp = pc.compare_snapshots(pre, post, self.plan)
            self.assertFalse(cmp["ok"], key)
            self.assertFalse(cmp["checks"]["post_capture_ok"], key)

    def test_drc_executed_only_accepts_boolean_true(self):
        for val in ("false", "true", 1, 0, None):
            s = copy.deepcopy(self.good)
            s["drc"]["executed"] = val
            rep = pc.verify_snapshot(s, self.plan)
            self.assertFalse(rep["overall"]["ok"], repr(val))
            self.assertFalse(rep["checks"]["drc_clean"], repr(val))
            self.assertFalse(rep["checks"]["drc_executed"], repr(val))
            self.assertNotEqual(rep["drc"]["verdict"], "clean", repr(val))
            self.assertFalse(rep["drc"]["clean_zero_violations"], repr(val))
            self.assertTrue(rep["drc"]["consistency_errors"], repr(val))
        s = copy.deepcopy(self.good)
        s["drc"]["executed"] = "false"
        rep = pc.verify_snapshot(s, self.plan)
        self.assertEqual(rep["drc"]["verdict"], "not_executed")
        self.assertTrue(any("executed 不是布尔值" in e for e in rep["drc"]["consistency_errors"]))

    def test_drc_violations_details_with_zero_total_rejected(self):
        s = copy.deepcopy(self.good)
        s["drc"]["violations"] = [{"message": "mock violation"}]
        rep = pc.verify_snapshot(s, self.plan)
        self.assertFalse(rep["overall"]["ok"])
        self.assertFalse(rep["checks"]["drc_clean"])
        self.assertFalse(rep["drc"]["clean_zero_violations"])
        self.assertEqual(rep["drc"]["verdict"], "inconsistent")
        self.assertEqual(rep["drc"]["violation_details_count"], 1)
        self.assertTrue(any("violations 明细 1 条但 totalCount=0" in e for e in rep["drc"]["consistency_errors"]))
        self.assertTrue(any("DRC 证据矛盾" in e for e in rep["errors"]))

    def test_drc_error_field_means_execution_error_not_clean(self):
        s = copy.deepcopy(self.good)
        s["drc"]["error"] = "mock read failure"
        rep = pc.verify_snapshot(s, self.plan)
        self.assertFalse(rep["overall"]["ok"])
        self.assertFalse(rep["checks"]["drc_clean"])
        self.assertFalse(rep["drc"]["clean_zero_violations"])
        self.assertEqual(rep["drc"]["verdict"], "execution_error")
        self.assertEqual(rep["drc"]["execution_error"], "mock read failure")
        self.assertTrue(any("DRC 采集/执行错误：mock read failure" in e for e in rep["drc"]["consistency_errors"]))

    def test_drc_distinguishes_real_violations_unknown_and_execution_failure(self):
        # 真实违规：total>0 且分组一致、无 error
        s = copy.deepcopy(self.good)
        s["drc"] = {"executed": True, "state": "failed", "totalCount": 2, "failedItems": 2,
                    "groups": [{"name": "Clearance Error", "count": 2}],
                    "violations": [{"message": "a"}, {"message": "b"}]}
        d = pc.verify_snapshot(s, self.plan)["drc"]
        self.assertFalse(d["clean_zero_violations"])
        self.assertTrue(d["groups_consistent"])
        self.assertIn(d["verdict"], ("failed", "incomplete", "violations"))
        self.assertNotEqual(d["verdict"], "clean")
        # 未知：totalCount 缺失/非数
        s = copy.deepcopy(self.good)
        s["drc"]["totalCount"] = None
        d = pc.verify_snapshot(s, self.plan)["drc"]
        self.assertEqual(d["verdict"], "unknown_count")
        self.assertFalse(d["clean_zero_violations"])
        # 执行失败：executed=false + error
        s = copy.deepcopy(self.good)
        s["drc"] = {"executed": False, "error": "timeout"}
        d = pc.verify_snapshot(s, self.plan)["drc"]
        self.assertEqual(d["verdict"], "not_executed")
        self.assertEqual(d["execution_error"], "timeout")
        self.assertFalse(d["clean_zero_violations"])
        # 真实 clean 仍通过
        d = pc.verify_snapshot(self.good, self.plan)["drc"]
        self.assertEqual(d["verdict"], "clean")
        self.assertTrue(d["clean_zero_violations"])


class V042FlowFailureTests(unittest.TestCase):
    """模拟 Python 主流程：同步或保存失败后必须停止后续写入，并记录结构化失败。"""

    @classmethod
    def setUpClass(cls):
        cls.plan = pp.build_plan()

    @contextlib.contextmanager
    def _flow(self, sync_mode="ok", save_mode="ok"):
        tmp = tempfile.TemporaryDirectory()
        t = pathlib.Path(tmp.name)
        (t / "dummy.eprj3").write_text("{}", encoding="utf-8")
        out_dir = t / "out"
        args = SimpleNamespace(project=str(t / "dummy.eprj3"), out_dir=str(out_dir), run_mode="acceptance",
                               reset=False, keep_open=False, session=None, registry=None)
        with contextlib.ExitStack() as stack:
            def mock(obj, key):
                return stack.enter_context(patch.object(obj, key))
            cli_obj = mock(pg.sg, "EdaCli")
            cli = cli_obj.return_value
            cli.exe = "mock"; cli.mode.return_value = "mock"
            cli.doctor.return_value = {"ok": True, "value": {"connected": True, "versionMatch": True}}
            reg_cls = mock(pg.sg, "SessionRegistry")
            reg = reg_cls.return_value
            reg.path = str(t / "registry.json"); reg.is_owned.return_value = True
            state = {"ok": True, "value": {"ok": True, "project": {"uuid": t41.PROJ_UUID, "friendlyName": "mock"},
                                           "pages": [{"name": "P1"}], "editorVersion": "mock"}}
            mock(pg.sg, "acquire_session").return_value = ("test-sid", {
                "phase": "write", "sessionId": "test-sid", "origin": "cli", "headless": False,
                "owned_by_tool": True, "opened_this_run": True, "reused": False,
                "closed_by_us": False, "kept_open": False}, state)
            snap_after_sync = t41._after_sync_snapshot(self.plan)
            snap_presave = t41._presave_snapshot(self.plan)
            s0, s9 = t41._empty_snapshot(self.plan), t41._snap_base(self.plan)
            seq = {"snapshot_00_sync_before.json": s0, "snapshot_01_sync_after.json": snap_after_sync,
                   "snapshot_02_presave.json": snap_presave, "snapshot_03_after_reopen.json": s9}
            rb = mock(pg, "readback_session")
            rb.side_effect = lambda cli_, sid_, out_dir=None, name=None, **kw: copy.deepcopy(seq[name])
            sync = mock(pg, "sync_project")
            if sync_mode == "exc":
                sync.side_effect = pg.sg.EdaCliError("PCB 同步失败：stage=import imported=False saved=False reason=importChanges 抛错")
            elif sync_mode == "fail":
                sync.return_value = {"ok": False, "stage": "import", "imported": False, "saved": False,
                                     "import_attempted": True, "write_attempted": True, "save_attempted": False,
                                     "reason": "importChanges 未返回 true：false"}
            else:
                sync.return_value = {"ok": True, "stage": "done", "imported": True, "saved": True,
                                     "componentCount": 11, "padCount": 26}
            app = mock(pg, "apply_plan_session")
            app.return_value = {"ok": True, "placed": ["U1"], "tracksCreated": [1] * 51, "viasCreated": [1] * 7,
                                "outlineCreated": ["ok"], "projectUuid": t41.PROJ_UUID, "pcbUuid": t41.PCB_UUID}
            save = mock(pg, "save_pcb")
            if save_mode == "exc":
                save.side_effect = pg.sg.EdaCliError("PCB 保存失败：stage=save saved=False save_attempted=True reason=save 返回非真")
            elif save_mode == "fail":
                save.return_value = {"ok": False, "saved": False, "stage": "save", "save_attempted": True,
                                     "reason": "save 返回非真：false"}
            else:
                save.return_value = {"ok": True, "saved": True, "docReady": True}
            close = mock(pg.sg, "close_owned_session")
            close.return_value = {"phase": "write", "sessionId": "test-sid", "closed_by_us": True}
            open_new = mock(pg.sg, "open_owned_session")
            open_new.return_value = ("reopen-sid", state, {"ok": True}, {
                "phase": "reopen", "sessionId": "reopen-sid", "owned_by_tool": True,
                "opened_this_run": True, "closed_by_us": False, "kept_open": False})
            with contextlib.redirect_stdout(io.StringIO()):
                rc = pg.cmd_generate(args)
            yield SimpleNamespace(rc=rc, sync=sync, app=app, save=save, close=close, open_new=open_new, rb=rb,
                                  out_dir=out_dir)
        tmp.cleanup()

    def _m(self, h):
        return json.loads((h.out_dir / "run_manifest.json").read_text(encoding="utf-8"))

    def test_sync_raises_stops_layout_and_save(self):
        with self._flow(sync_mode="exc") as h:
            self.assertEqual(h.rc, 8)
            self.assertEqual(h.sync.call_count, 1)
            self.assertEqual(h.app.call_count, 0)
            self.assertEqual(h.save.call_count, 0)
            self.assertEqual(h.open_new.call_count, 0)
            self.assertEqual(h.rb.call_count, 1)  # 仅同步前只读快照
            self.assertEqual(h.close.call_count, 1)  # 仅清理本轮自建 owned 写会话
            m = self._m(h)
            self.assertEqual(m["step_failure"]["stage"], "sync")
            self.assertFalse(m["step_failure"]["rollback_performed"])
            self.assertNotIn("overall", m)  # 未进入成功/复验状态

    def test_sync_returns_failure_stops_layout_and_save(self):
        with self._flow(sync_mode="fail") as h:
            self.assertEqual(h.rc, 6)
            self.assertEqual(h.sync.call_count, 1)
            self.assertEqual(h.app.call_count, 0)
            self.assertEqual(h.save.call_count, 0)
            self.assertEqual(h.open_new.call_count, 0)
            self.assertEqual(h.rb.call_count, 1)
            self.assertEqual(h.close.call_count, 1)
            m = self._m(h)
            self.assertEqual(m["refusal"]["stage"], "sync_failed")
            self.assertEqual(m["overall"], "REFUSED")
            self.assertEqual(m["refusal"]["details"].get("saved"), False)

    def test_save_raises_stops_reopen_and_verify(self):
        with self._flow(save_mode="exc") as h:
            self.assertEqual(h.rc, 8)
            self.assertEqual(h.sync.call_count, 1)
            self.assertEqual(h.app.call_count, 1)
            self.assertEqual(h.save.call_count, 1)
            self.assertEqual(h.open_new.call_count, 0)
            self.assertEqual(h.rb.call_count, 3)  # 00/01/02，无 03 重开快照
            self.assertEqual(h.close.call_count, 1)
            m = self._m(h)
            self.assertEqual(m["step_failure"]["stage"], "save")
            self.assertFalse(m["step_failure"]["rollback_performed"])

    def test_save_returns_not_saved_stops_reopen_and_verify(self):
        with self._flow(save_mode="fail") as h:
            self.assertEqual(h.rc, 6)
            self.assertEqual(h.app.call_count, 1)
            self.assertEqual(h.save.call_count, 1)
            self.assertEqual(h.open_new.call_count, 0)
            self.assertEqual(h.rb.call_count, 3)
            self.assertEqual(h.close.call_count, 1)
            m = self._m(h)
            self.assertEqual(m["refusal"]["stage"], "save_failed")
            self.assertEqual(m["overall"], "REFUSED")

    def test_normal_flow_still_completes(self):
        with self._flow() as h:
            self.assertEqual(h.rc, 0)
            self.assertEqual(h.sync.call_count, 1)
            self.assertEqual(h.app.call_count, 1)
            self.assertEqual(h.save.call_count, 1)
            self.assertEqual(h.open_new.call_count, 1)
            self.assertEqual(h.rb.call_count, 4)
            self.assertEqual(h.close.call_count, 2)
            m = self._m(h)
            self.assertEqual(m["overall"], "PASS")


if __name__ == "__main__":
    unittest.main()
