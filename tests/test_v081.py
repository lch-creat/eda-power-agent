#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""V0.8.1 定向回归：44-geometry.patch 语义（同批最终宽度互检 / 禁改区铜边缘 / 显式未建模铜面）
+ 铺铜采集证据校验（区分确认无铺铜与未采集/过期/异常）+ 派生副本来源验证与未登记拒绝。

离线、不启动 EDA、不写工程、不删除目录。
"""
import copy
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for p in (HERE, os.path.join(ROOT, "verify")):
    if p not in sys.path:
        sys.path.insert(0, p)

import power_tree_cli as ptcli  # noqa: E402
import widen_precheck as wp  # noqa: E402
import widen_cli as wc  # noqa: E402
import widen_provenance as wprov  # noqa: E402

FIX = os.path.join(HERE, "fixtures")
SNAP_B = os.path.join(FIX, "v05_case_b_snapshot.json")
CFG_B = os.path.join(FIX, "v05_case_b_config.json")
SPEC_B = os.path.join(FIX, "v06_case_b_load_spec.json")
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
    return tempfile.mkdtemp(prefix="v081_%s_" % tag)


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def base_policy():
    return lj(os.path.join(ROOT, "verify", "vendor", "width42a", "policy.json"))


def pargs(policy, **extra):
    d = {"policy": policy, "copper_thickness_um": 35.0, "widths_mil": policy["widths_mil"],
         "max_width_mil": policy["max_width_mil"]}
    d.update(extra)
    return d


class GeometryPatchTests(unittest.TestCase):
    """44-geometry.patch 四类场景的仓库内回归（同批未来宽度、禁改区铜边缘、显式铺铜字段）。"""

    def setUp(self):
        self.snap = lj(SNAP_B)
        self.pol = base_policy()
        self.edits = [{"id": NE_ID, "net": "GND", "layer": 2, "from_mil": 25, "target_mil": 50},
                      {"id": PE_ID, "net": "VIN", "layer": 1, "from_mil": 25, "target_mil": 50}]

    def test_01_baseline_unchanged_accept(self):
        pre = wp.precheck(self.snap, self.edits, pargs(self.pol))
        self.assertEqual(pre["status"], "PRECHECK_PASS")
        self.assertTrue(pre["all_accepted"])

    def _pair(self, y0, y1):
        s = copy.deepcopy(self.snap)
        pair = []
        for i, y in enumerate((y0, y1)):
            l = dict(s["lines"][0], id="trial%d" % i, x1=400, x2=700, y1=y, y2=y,
                     net=["VIN", "GND"][i], layer=1, width=25, locked=False)
            s["lines"].append(l)
            pair.append({"id": l["id"], "net": l["net"], "layer": 1, "from_mil": 25, "target_mil": 50})
        return s, pair

    def test_02_same_batch_final_widths(self):
        s, pair = self._pair(100, 145)  # 相距 45 mil：各自单独 50 余 7.5，合改后 −5
        for i in range(2):
            r = wp.precheck(s, [pair[i]], pargs(self.pol))
            self.assertTrue(r["all_accepted"], i)
        for rows in (pair, pair[::-1]):
            r = wp.precheck(s, rows, pargs(self.pol))
            self.assertFalse(r["all_accepted"])
            self.assertFalse(r["all_accepted"] and any(True for _ in []))
            for item in r["edits"]:
                self.assertIn("CLEARANCE_TRACK", [x["code"] for x in item["reasons"]])
        s2, pair2 = self._pair(100, 153)  # 相距 53 mil：合改余 3 < 4.0157
        r2 = wp.precheck(s2, pair2, pargs(self.pol))
        self.assertFalse(r2["all_accepted"])
        self.assertIn("CLEARANCE_TRACK", [x["code"] for x in r2["edits"][0]["reasons"]])
        s3, pair3 = self._pair(100, 160)  # 相距 60 mil：合改余 10 ≥ 4.0157
        self.assertTrue(wp.precheck(s3, pair3, pargs(self.pol))["all_accepted"])

    def test_03_keepout_copper_edge_not_only_centerline(self):
        # NE0005 中心线 y=250，原铜边 262.5；加宽到 50 后铜边 275 进入从 y=270 开始的禁改区
        near = [{"name": "near", "layer": 2, "x1": 900, "y1": 270, "x2": 1700, "y2": 290}]
        r = wp.precheck(self.snap, self.edits, pargs(self.pol, keepout_regions=near))
        self.assertFalse(r["all_accepted"])
        ne = [x for x in r["edits"] if x["edit"]["id"] == NE_ID][0]
        self.assertEqual(ne["decision"], "REJECT")
        self.assertIn("KEEPOUT", [x["code"] for x in ne["reasons"]])
        # 禁改区起点在铜边之外（285 > 275）→ 通过
        clear = [{"name": "clear", "layer": 2, "x1": 900, "y1": 285, "x2": 1700, "y2": 310}]
        r2 = wp.precheck(self.snap, self.edits, pargs(self.pol, keepout_regions=clear))
        self.assertTrue(r2["all_accepted"], r2)
        # 其它层禁改区不应误伤底层 NE0005
        other = [{"name": "top", "layer": 1, "x1": 900, "y1": 270, "x2": 1700, "y2": 290}]
        r3 = wp.precheck(self.snap, self.edits, pargs(self.pol, keepout_regions=other))
        self.assertTrue(r3["all_accepted"], r3)

    def test_04_explicit_unmodeled_copper_and_pourdata(self):
        s = copy.deepcopy(self.snap)
        s["pours"] = [{"id": "test", "layer": 2, "net": "VIN", "points": [[1100, 260], [1200, 260], [1200, 300], [1100, 300]]}]
        r = wp.precheck(s, self.edits, pargs(self.pol))
        self.assertFalse(r["all_accepted"])
        for item in r["edits"]:
            self.assertIn("UNVERIFIED_POUR", [x["code"] for x in item["reasons"]])
        # pourData：完整且空可过；不完整/有内容均拒绝
        ok = copy.deepcopy(self.snap)
        ok["pourData"] = {"complete": True, "pours": []}
        self.assertTrue(wp.precheck(ok, self.edits, pargs(self.pol))["all_accepted"])
        for bad in ({"complete": False, "pours": []}, {"complete": True, "pours": [{"id": "p"}]}, {"pours": []}):
            sb = copy.deepcopy(self.snap)
            sb["pourData"] = bad
            rr = wp.precheck(sb, self.edits, pargs(self.pol))
            self.assertFalse(rr["all_accepted"], bad)
            self.assertIn("UNVERIFIED_POUR", [x["code"] for x in rr["edits"][0]["reasons"]], bad)
        # 其它显式铜面键
        for key in ("poured", "pourFills", "fills", "copper_pours", "planes"):
            sk = copy.deepcopy(self.snap)
            sk[key] = [{"id": "x"}]
            self.assertFalse(wp.precheck(sk, self.edits, pargs(self.pol))["all_accepted"], key)


class PourEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.td = tmpdir("pour")
        cls.snap = lj(SNAP_B)
        cls.snap_path = os.path.join(cls.td, "snap.json")
        wj(cls.snap_path, cls.snap)
        cls.snap_sha = sha(cls.snap_path)
        cls.script_sha = wc._sha256_file(os.path.join(ROOT, "verify", "pcb_js", "readback_pours.js"))
        cls.res, cls.meta = ptcli.run_pipeline(cls.snap_path, CFG_B, load_spec_path=SPEC_B)
        cls.pol = base_policy()

    def ev(self, **over):
        e = {"schema": wc.POUR_SCHEMA, "captured_at": "t", "captured_at_epoch": time.time(),
             "project_uuid": self.snap["project"]["uuid"], "pcb_uuid": self.snap["pcb"]["uuid"],
             "baseline_snapshot_sha256": self.snap_sha, "script_sha256": self.script_sha,
             "verified_empty": True, "reasons": [], "outline_ids": wc._outline_ids_from_snapshot(self.snap),
             "copper_summary": {"pour": {"readable": True, "count": 0}}}
        e.update(over)
        return e

    def test_01_valid_and_fresh(self):
        now = time.time()
        r = wc.validate_pour_evidence_obj(self.ev(captured_at_epoch=now), self.snap, self.snap_sha, now_epoch=now)
        self.assertTrue(r["ok"], r["reasons"])
        self.assertAlmostEqual(r["summary"]["age_s"], 0.0, places=6)

    def test_02_rejections(self):
        now = time.time()
        cases = [
            (self.ev(captured_at_epoch=now - 4000), "STALE"),
            (self.ev(captured_at_epoch=now + 1000), "FUTURE_TIMESTAMP"),
            (self.ev(baseline_snapshot_sha256="0" * 64), "SNAPSHOT_BINDING"),
            (self.ev(pcb_uuid="0" * 16), "PCB_MISMATCH"),
            (self.ev(project_uuid="0" * 64), "PROJECT_MISMATCH"),
            (self.ev(verified_empty=False), "NOT_VERIFIED_EMPTY"),
            (self.ev(script_sha256="0" * 64), "SCRIPT_CHANGED"),
            (self.ev(outline_ids=["deadbeef"]), "OUTLINE_MISMATCH"),
            (self.ev(schema="wrong"), "BAD_SCHEMA"),
        ]
        for ev, code in cases:
            r = wc.validate_pour_evidence_obj(ev, self.snap, self.snap_sha, now_epoch=now)
            self.assertFalse(r["ok"], code)
            self.assertIn(code, [x["code"] for x in r["reasons"]], (code, r["reasons"]))
        missing = wc.validate_pour_evidence_file(os.path.join(self.td, "nope.json"), self.snap, self.snap_sha)
        self.assertFalse(missing["ok"])
        self.assertEqual(missing["reasons"][0]["code"], "MISSING")

    def test_03_readback_script_static(self):
        js = open(os.path.join(ROOT, "verify", "pcb_js", "readback_pours.js"), encoding="utf-8").read()
        for s in ("PCB_PrimitivePour", "PCB_PrimitivePoured", "PCB_PrimitiveFill", "PCB_PrimitiveRegion",
                  "PCB_PrimitivePolyline", "strictList", "copper_empty", "outline_readable", "不得视为无铺铜"):
            self.assertIn(s, js)
        self.assertNotIn(".create(", js)
        self.assertNotIn(".delete(", js)
        self.assertNotIn(".modify(", js)

    def _baseline_dir(self, tag, ev=None, snapshot_mut=None, plan_constraints=None, result_mut=None):
        d = os.path.join(self.td, tag)
        os.makedirs(d, exist_ok=True)
        snap = copy.deepcopy(self.snap)
        if snapshot_mut:
            snapshot_mut(snap)
        sp = wj(os.path.join(d, "snapshot_baseline.json"), snap)
        h = sha(sp)
        res = copy.deepcopy(self.res)
        res["input"]["snapshot_sha256"] = h
        res["voltage_assessment"]["binding"]["snapshot_sha256"] = h
        if snapshot_mut:
            # 几何被改动时重新分析，保证结果与快照一致（本组测试只改 pours 字段/结果不受影响）
            res, _ = ptcli.run_pipeline(sp, CFG_B, load_spec_path=SPEC_B)
        if result_mut:
            result_mut(res)
        rp = wj(os.path.join(d, "result_baseline.json"), res)
        if ev is not None:
            wj(os.path.join(d, "pour_evidence.json"), ev(snap, h))
        return d

    def test_04_plan_eligibility_without_or_with_evidence(self):
        d0 = self._baseline_dir("noev")
        p0 = wc.build_plan(d0, os.path.join(ROOT, "verify", "vendor", "width42a", "policy.json"), None, 35.0, sys.executable, os.path.join(self.td, "out_noev"))
        self.assertEqual(p0["status"], "PLAN_READY_PREVIEW_ONLY")  # 离线仍显示候选
        self.assertFalse(p0["write_eligibility"]["eligible"])
        self.assertTrue(p0["write_eligibility"]["offline_candidate_display_only"])
        self.assertFalse(p0["pour_verification"]["verified_empty"])
        self.assertEqual(p0["write_eligibility"]["reasons"][0]["code"], "MISSING")

        def bind(snap, h):
            return self.ev(baseline_snapshot_sha256=h, project_uuid=snap["project"]["uuid"], pcb_uuid=snap["pcb"]["uuid"],
                           outline_ids=wc._outline_ids_from_snapshot(snap))
        d1 = self._baseline_dir("withev", ev=bind)
        p1 = wc.build_plan(d1, os.path.join(ROOT, "verify", "vendor", "width42a", "policy.json"), None, 35.0, sys.executable, os.path.join(self.td, "out_withev"))
        self.assertEqual(p1["status"], "PLAN_READY_PREVIEW_ONLY")
        self.assertTrue(p1["write_eligibility"]["eligible"], p1["write_eligibility"])
        self.assertTrue(p1["pour_verification"]["verified_empty"])

    def test_05_plan_stale_or_wrong_binding_not_eligible(self):
        def stale(snap, h):
            return self.ev(captured_at_epoch=time.time() - 4000, baseline_snapshot_sha256=h,
                           project_uuid=snap["project"]["uuid"], pcb_uuid=snap["pcb"]["uuid"],
                           outline_ids=wc._outline_ids_from_snapshot(snap))
        ds = self._baseline_dir("stale", ev=stale)
        ps = wc.build_plan(ds, os.path.join(ROOT, "verify", "vendor", "width42a", "policy.json"), None, 35.0, sys.executable, os.path.join(self.td, "out_stale"))
        self.assertEqual(ps["status"], "PLAN_READY_PREVIEW_ONLY")
        self.assertFalse(ps["write_eligibility"]["eligible"])
        self.assertIn("STALE", [x["code"] for x in ps["write_eligibility"]["reasons"]])

        def wrongsha(snap, h):
            return self.ev(baseline_snapshot_sha256="0" * 64, project_uuid=snap["project"]["uuid"], pcb_uuid=snap["pcb"]["uuid"],
                           outline_ids=wc._outline_ids_from_snapshot(snap))
        dw = self._baseline_dir("wrongsha", ev=wrongsha)
        pw = wc.build_plan(dw, os.path.join(ROOT, "verify", "vendor", "width42a", "policy.json"), None, 35.0, sys.executable, os.path.join(self.td, "out_wrongsha"))
        self.assertFalse(pw["write_eligibility"]["eligible"])
        self.assertIn("SNAPSHOT_BINDING", [x["code"] for x in pw["write_eligibility"]["reasons"]])

    def test_06_plan_explicit_pour_rejected_even_if_evidence_claims_empty(self):
        def add_pour(snap):
            snap["pours"] = [{"id": "p", "layer": 2, "net": "VIN", "points": [[1100, 260], [1200, 260], [1200, 300], [1100, 300]]}]

        def bind(snap, h):
            return self.ev(baseline_snapshot_sha256=h, project_uuid=snap["project"]["uuid"], pcb_uuid=snap["pcb"]["uuid"],
                           outline_ids=wc._outline_ids_from_snapshot(snap))
        d = self._baseline_dir("explicit_pour", ev=bind, snapshot_mut=add_pour)
        p = wc.build_plan(d, os.path.join(ROOT, "verify", "vendor", "width42a", "policy.json"), None, 35.0, sys.executable, os.path.join(self.td, "out_pour"))
        self.assertEqual(p["status"], "PRECHECK_REJECT")
        self.assertFalse(p["write_eligibility"]["eligible"])


class ProvenanceTests(unittest.TestCase):
    def make_source(self, root):
        src = os.path.join(root, "src_caseB")
        os.makedirs(os.path.join(src, "pcb"))
        blob = {
            "name": wprov.CASE_B_SOURCE_FRIENDLY,
            "content": wprov.CASE_B_SOURCE_CONTENT,
            "board": "6a0aa81e83d3198d", "pcb": "b39c5fa9eb444517", "schematic": "92e57dfa9f15b8f1",
            "page": "369ab8d8380f0f0e", "panel": "6c5198c06706ead9",
        }
        wj(os.path.join(src, "case.eprj3"), blob)
        with open(os.path.join(src, "pcb", "pcb1.epcb2"), "w", encoding="utf-8", newline="\n") as f:
            f.write('{"board":"6a0aa81e83d3198d","pcb":"b39c5fa9eb444517","sch":"92e57dfa9f15b8f1","page":"369ab8d8380f0f0e","panel":"6c5198c06706ead9"}\n')
        with open(os.path.join(src, "readme.txt"), "w", encoding="utf-8", newline="\n") as f:
            f.write("公开样例源工程，只读。\n")
        return src

    def test_01_derive_and_verify(self):
        td = tmpdir("prov")
        root = os.path.join(td, "root")
        os.makedirs(root)
        src = self.make_source(td)
        reg = os.path.join(td, "registry.json")
        rec = wprov.derive_copy(src, "测试案例 隔离副本", root, reg)
        self.assertTrue(os.path.isfile(rec["project_file"]))
        self.assertTrue(os.path.isfile(reg))
        self.assertEqual(rec["pcb_uuid"], wprov.CASE_B_UUID_ROLES and rec["uuid_map"]["b39c5fa9eb444517"])
        txt = open(rec["project_file"], encoding="utf-8").read()
        for old in wprov.CASE_B_UUID_ROLES:
            self.assertNotIn(old, txt)
        self.assertIn(rec["uuid_map"]["b39c5fa9eb444517"], txt)
        self.assertEqual(wprov.tree_manifest(src), rec["source_manifest"])
        p = wprov.provenance_check(rec["project_file"], reg, expected_pcb_uuid=rec["pcb_uuid"])
        self.assertTrue(p["ok"], p["reasons"])
        self.assertTrue(p["checks"]["source_target_separated"])
        self.assertTrue(p["checks"]["source_manifest_unchanged"])
        self.assertTrue(p["checks"]["copy_manifest_matches_creation"])
        # 已有目录拒绝覆盖
        with self.assertRaises(ValueError):
            wprov.derive_copy(src, "测试案例 隔离副本", root, reg)

    def test_02_unregistered_rejected_even_with_name(self):
        td = tmpdir("unreg")
        root = os.path.join(td, "root")
        fake = os.path.join(root, "假冒 隔离副本")
        os.makedirs(fake)
        p = os.path.join(fake, "x.eprj3")
        open(p, "w", encoding="utf-8").write("{}")
        reg = os.path.join(td, "registry.json")
        wprov.save_registry(reg, {"schema": wprov.SCHEMA_REGISTRY, "records": []})
        r = wprov.provenance_check(p, reg)
        self.assertFalse(r["ok"])
        self.assertEqual(r["code"], "NOT_REGISTERED")
        # 登记了目录但工程文件名不符 → TARGET_PATH_MISMATCH
        td2 = tmpdir("prov2")
        root2 = os.path.join(td2, "root")
        os.makedirs(root2)
        src = self.make_source(td2)
        reg2 = os.path.join(td2, "registry.json")
        rec = wprov.derive_copy(src, "登记副本 隔离副本", root2, reg2)
        other = os.path.join(root2, "登记副本 隔离副本", "另一名字.eprj3")
        open(other, "w", encoding="utf-8").write("{}")
        r2 = wprov.provenance_check(other, reg2)
        self.assertFalse(r2["ok"])
        self.assertIn(r2["code"], ("TARGET_PATH_MISMATCH", "NOT_REGISTERED"))

    def test_03_tamper_source_target_pcb_and_separation(self):
        td = tmpdir("tamper")
        root = os.path.join(td, "root")
        os.makedirs(root)
        src = self.make_source(td)
        reg = os.path.join(td, "registry.json")
        rec = wprov.derive_copy(src, "篡改测试 隔离副本", root, reg)
        proj = rec["project_file"]
        # PCB 身份不符
        r = wprov.provenance_check(proj, reg, expected_pcb_uuid="0" * 16)
        self.assertFalse(r["ok"])
        self.assertIn("PCB_UUID_MISMATCH", [x["code"] for x in r["reasons"]])
        # 目标文件被改
        with open(os.path.join(rec["copy_dir"], "readme.txt"), "a", encoding="utf-8") as f:
            f.write("tampered\n")
        r2 = wprov.provenance_check(proj, reg)
        self.assertFalse(r2["ok"])
        self.assertIn("TARGET_FILES_CHANGED", [x["code"] for x in r2["reasons"]])
        # 重新派生后改源文件
        td3 = tmpdir("tamper3")
        root3 = os.path.join(td3, "root")
        os.makedirs(root3)
        src3 = self.make_source(td3)
        reg3 = os.path.join(td3, "registry.json")
        rec3 = wprov.derive_copy(src3, "源改测试 隔离副本", root3, reg3)
        with open(os.path.join(src3, "readme.txt"), "a", encoding="utf-8") as f:
            f.write("source changed\n")
        r3 = wprov.provenance_check(rec3["project_file"], reg3)
        self.assertFalse(r3["ok"])
        self.assertIn("SOURCE_CHANGED", [x["code"] for x in r3["reasons"]])
        # 源/目标同一目录记录 → SOURCE_TARGET_NOT_SEPARATED
        td4 = tmpdir("tamper4")
        root4 = os.path.join(td4, "root")
        os.makedirs(root4)
        src4 = self.make_source(td4)
        reg4 = os.path.join(td4, "registry.json")
        rec4 = wprov.derive_copy(src4, "包含测试 隔离副本", root4, reg4)
        obj = wprov.load_registry(reg4)
        obj["records"][0]["source_dir"] = rec4["copy_dir"]
        wprov.save_registry(reg4, obj)
        r4 = wprov.provenance_check(rec4["project_file"], reg4)
        self.assertFalse(r4["ok"])
        self.assertIn("SOURCE_TARGET_NOT_SEPARATED", [x["code"] for x in r4["reasons"]])

    def test_04_link_baseline_and_backup_manifest(self):
        td = tmpdir("link")
        root = os.path.join(td, "root")
        os.makedirs(root)
        src = self.make_source(td)
        reg = os.path.join(td, "registry.json")
        rec = wprov.derive_copy(src, "基线绑定 隔离副本", root, reg)
        prov = wprov.provenance_check(rec["project_file"], reg, expected_pcb_uuid=rec["pcb_uuid"])
        self.assertTrue(prov["ok"], prov["reasons"])
        bd = os.path.join(td, "base")
        os.makedirs(bd)
        snap = lj(SNAP_B)
        snap["project"]["uuid"] = "b" * 64
        snap["pcb"]["uuid"] = rec["pcb_uuid"]
        sp = wj(os.path.join(bd, "snapshot_baseline.json"), snap)
        h = sha(sp)
        wj(os.path.join(bd, "baseline_summary.json"), {
            "project_file": rec["project_file"], "project_uuid": "b" * 64, "pcb_uuid": rec["pcb_uuid"],
            "snapshot": {"sha256": h}})
        plan = {"snapshot_sha256": h, "pcb_uuid": rec["pcb_uuid"], "project_file": rec["project_file"]}
        bman = wj(os.path.join(bd, "backup_manifest.json"), rec["copy_manifest"])
        ok = wprov.link_baseline(prov, rec["project_file"], bd, plan=plan, baseline_backup_manifest_path=bman)
        self.assertTrue(ok["ok"], ok["reasons"])
        # 备份清单不符
        badman = wj(os.path.join(bd, "bad_manifest.json"), {"x": {"size": 1, "sha256": "0" * 64}})
        b1 = wprov.link_baseline(prov, rec["project_file"], bd, plan=plan, baseline_backup_manifest_path=badman)
        self.assertFalse(b1["ok"])
        self.assertIn("BASELINE_BACKUP_MISMATCH", [x["code"] for x in b1["reasons"]])
        # 计划快照/PCB 不符
        b2 = wprov.link_baseline(prov, rec["project_file"], bd, plan=dict(plan, snapshot_sha256="0" * 64, pcb_uuid="0" * 16))
        self.assertFalse(b2["ok"])
        codes = [x["code"] for x in b2["reasons"]]
        self.assertIn("PLAN_SNAPSHOT_MISMATCH", codes)
        self.assertIn("PLAN_PCB_MISMATCH", codes)
        # 基线快照被替换
        with open(sp, "a", encoding="utf-8") as f:
            f.write(" ")
        b3 = wprov.link_baseline(prov, rec["project_file"], bd, plan=plan)
        self.assertFalse(b3["ok"])
        self.assertIn("BASELINE_SNAPSHOT_CHANGED", [x["code"] for x in b3["reasons"]])

    def test_05_gate_helper(self):
        td = tmpdir("gate")
        root = os.path.join(td, "root")
        os.makedirs(root)
        src = self.make_source(td)
        reg = os.path.join(td, "registry.json")
        rec = wprov.derive_copy(src, "门禁助手 隔离副本", root, reg)
        g = wc.provenance_gate(rec["project_file"], reg, expected_pcb_uuid=rec["pcb_uuid"])
        self.assertTrue(g["ok"], g["reasons"])
        fake = os.path.join(root, "未登记 隔离副本")
        os.makedirs(fake)
        fp = os.path.join(fake, "x.eprj3")
        open(fp, "w", encoding="utf-8").write("{}")
        g2 = wc.provenance_gate(fp, reg)
        self.assertFalse(g2["ok"])
        self.assertEqual(g2["stage"], "provenance")
        self.assertIn("NOT_REGISTERED", [x["code"] for x in g2["reasons"]])


if __name__ == "__main__":
    unittest.main()
