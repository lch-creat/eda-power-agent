#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""V0.7 回归（离线）：label.patch 负载编号修复、通用交互 HTML 报告生成器、CLI --html 与场景门禁。

夹具：tests/fixtures/v05_case_b_snapshot.json / v05_case_b_config.json（真实案例 B 回读）
      tests/fixtures/v06_case_b_load_spec.json（演示 spec）
      tests/fixtures/v05_compat_v042_snapshot.json / config（V0.4.2 partial）
浏览器交互验收见 tests/test_v07_browser.cjs（由 tests/v07_browser_fixtures.py 生成场景）。
"""
import base64
import contextlib
import copy
import hashlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for p in (HERE, os.path.join(ROOT, "verify")):
    if p not in sys.path:
        sys.path.insert(0, p)

import power_tree_cli as cli  # noqa: E402
import volt_assess as va  # noqa: E402
import test_v05 as t5  # noqa: E402
from v07_report import generator as gen  # noqa: E402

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
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        json.dump(o, f, ensure_ascii=False)
    return p


def base_spec():
    return lj(SPEC_B)


def with_spec(**kw):
    s = base_spec()
    for k, v in kw.items():
        s[k] = v
    return s


def decode_html(html):
    mb = re.search(r'REPORT_B64="([A-Za-z0-9+/=]+)"', html)
    ms = re.search(r'REPORT_SHA256="([0-9a-f]{64})"', html)
    assert mb and ms, "HTML 缺少报告数据或摘要"
    raw = base64.b64decode(mb.group(1))
    text = raw.decode("utf-8")
    assert hashlib.sha256(raw).hexdigest() == ms.group(1), "HTML 内嵌摘要与数据不一致"
    return json.loads(text), text, ms.group(1)


def pipeline(spec=_SENT, snap_path=SNAP_B, cfg_path=CFG_B):
    """直接调用 run_pipeline（不写报告），返回 (result, snapshot_obj, meta)。"""
    td = tempfile.mkdtemp(prefix="v07p_")
    try:
        sp = None
        if spec is _SENT:
            spec = base_spec()
        if spec is not None:
            sp = wj(os.path.join(td, "spec.json"), spec)
        res, meta = cli.run_pipeline(snap_path, cfg_path, load_spec_path=sp)
        return res, lj(snap_path), meta
    finally:
        shutil.rmtree(td, ignore_errors=True)


def run_cli(spec=_SENT, snap=SNAP_B, cfg=CFG_B, html="auto", out_dir=True, extra=()):
    """调用 power_tree_cli.main（同 CLI 路径），返回 dict；不删除调用方给定目录。spec=_SENT 用默认演示 spec；None 不带 spec。"""
    td = tempfile.mkdtemp(prefix="v07c_")
    args = ["--snapshot", snap, "--config", cfg]
    if spec is _SENT:
        spec = base_spec()
    if spec is not None:
        sp = wj(os.path.join(td, "spec.json"), spec)
        args += ["--load-spec", sp]
    if out_dir:
        args += ["--out-dir", td]
    if html == "auto":
        args += ["--html"]
    elif html is not None:
        args += ["--html", html]
    args += list(extra)
    stdout, stderr = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        rc = cli.main(args)
    files = os.listdir(td) if out_dir else []
    html_text = None
    if html not in (None, "auto") and os.path.isfile(html):
        with open(html, "r", encoding="utf-8") as f:
            html_text = f.read()
    elif out_dir and html == "auto":
        hp = os.path.join(td, "voltreach_report.html")
        if os.path.isfile(hp):
            with open(hp, "r", encoding="utf-8") as f:
                html_text = f.read()
    res = lj(os.path.join(td, "result.json")) if os.path.isfile(os.path.join(td, "result.json")) else None
    man = lj(os.path.join(td, "manifest.json")) if os.path.isfile(os.path.join(td, "manifest.json")) else None
    return {"rc": rc, "dir": td, "files": files, "html": html_text, "result": res, "manifest": man,
            "stdout": stdout.getvalue(), "stderr": stderr.getvalue()}


class LabelPatchTests(unittest.TestCase):
    def test_01_decode_constraint_exact_load_ids(self):
        model = {"edges": {"pos": [{"id": "e1", "original_id": "p1"}], "neg": []}}
        for tag, lid in [("A:max_v", "A"), ("B:max_v", "B"), ("LOAD_1:max_v", "LOAD_1"),
                         ("主负载:max_v", "主负载"), ("X_9:max_v", "X_9")]:
            c = va._decode_constraint(tag, "min", -1.0, model, {}, "target")
            self.assertEqual(c["load"], lid)
            self.assertEqual(c["kind"], "load_upper_voltage")
            self.assertEqual(c["tag"], tag)
            self.assertFalse(c["load"].endswith(":"))
            self.assertIn("负载 %s 端电压上限" % lid, c["description"])
        for tag, lid in [("A:min_v", "A"), ("B:min_v", "B"), ("LOAD_1:min_v", "LOAD_1"), ("主负载:min_v", "主负载")]:
            c = va._decode_constraint(tag, "max", 1.0, model, {}, "target")
            self.assertEqual(c["load"], lid)
            self.assertEqual(c["kind"], "load_lower_voltage")
            self.assertFalse(c["load"].endswith(":"))
        c = va._decode_constraint("edge:e9", "max", 1.0, model, {"e9": {"side": "negative", "edge": {"original_id": "prim9"}}}, "B")
        self.assertEqual((c["kind"], c["edge_id"], c["load"], c["edge_primitive_id"], c["side"]), ("edge_current_limit", "e9", None, "prim9", "negative"))
        c = va._decode_constraint("source", "max", 1.0, model, {}, "B")
        self.assertEqual((c["kind"], c["load"], c["edge_id"]), ("source_current_limit", None, None))

    def test_02_upper_voltage_forming_min_current_locates_load(self):
        r = run_cli(spec=with_spec(source_v=[4.95, 5.20]))
        self.assertEqual(r["rc"], 1)
        a = r["result"]["voltage_assessment"]
        self.assertEqual(a["status"], "COMPUTED")
        for cn, c in a["cases"].items():
            for con in c["on_interval"]["constraints"]:
                if con["tag"].endswith(":max_v"):
                    self.assertEqual(con["load"], con["tag"][:-len(":max_v")])
                    self.assertIn(con["kind"], ("load_upper_voltage",))
                    self.assertFalse(con["load"].endswith(":"))
        c0 = a["cases"]["仅A"]
        self.assertIn("B:max_v", c0["on_interval"]["lower_binding"])
        con = next(x for x in c0["on_interval"]["constraints"] if x["load"] == "B" and x["kind"] == "load_upper_voltage")
        self.assertEqual(con["tag"], "B:max_v")
        self.assertAlmostEqual(con["value_a"], 0.5555555555555556, places=6)
        self.assertEqual(c0["on_interval"]["binding"], ["B:min_v"])
        self.assertAlmostEqual(c0["on_interval"]["max_a"], 1.25, places=9)
        self.assertAlmostEqual(c0["on_interval"]["min_a"], 0.5555555555555556, places=6)

    def test_03_multi_char_ids_upper_bounds(self):
        td = tempfile.mkdtemp(prefix="v07m_")
        try:
            cfg = lj(CFG_B)
            mp = {"A": "HOT", "B": "COLD"}
            cfg["loads"] = [{"id": mp[l["id"]], "positive": l["positive"], "negative": l["negative"]} for l in lj(CFG_B)["loads"]]
            cfg["conditions"] = [{"name": "C_" + c["name"], "currents_A": {mp[k]: v for k, v in c["currents_A"].items()}} for c in lj(CFG_B)["conditions"]]
            cp = wj(os.path.join(td, "cfg.json"), cfg)
            spec = base_spec()
            spec["limits_v"] = {mp[k]: v for k, v in base_spec()["limits_v"].items()}
            spec["vary"] = "COLD"
            spec["source_v"] = [4.95, 5.20]
            r = run_cli(spec=spec, cfg=cp)
            self.assertEqual(r["rc"], 1)
            a = r["result"]["voltage_assessment"]
            cons = a["cases"]["C_仅A"]["on_interval"]["constraints"]
            con = next(x for x in cons if x["tag"] == "COLD:max_v")
            self.assertEqual(con["load"], "COLD")
            self.assertEqual(con["kind"], "load_upper_voltage")
            self.assertNotIn("COLD:", con["description"])
            self.assertIn("负载 COLD 端电压上限", con["description"])
            self.assertIn("COLD:max_v", a["cases"]["C_仅A"]["on_interval"]["lower_binding"])
            self.assertEqual(a["spec"]["vary"], "COLD")
            self.assertEqual(set(a["cases"]), {"C_仅A", "C_仅B", "C_双开"})
            self.assertIn("COLD", a["cases"]["C_双开"]["loads"])
            self.assertIn("HOT", a["cases"]["C_双开"]["loads"])
        finally:
            shutil.rmtree(td, ignore_errors=True)


class GeneratorTests(unittest.TestCase):
    def test_01_payload_whitelist_digest_and_standalone(self):
        res, snap, meta = pipeline()
        payload = gen.build_payload(res, snap, snapshot_sha256=meta["snapshot_sha256"], config_sha256=meta["config_sha256"],
                                    spec_sha256=res["meta"].get("spec_sha256"), generated_at="2026-12-19 16:00:00")
        self.assertEqual(payload["schema"], gen.SCHEMA)
        self.assertEqual(set(payload.keys()), {"schema", "generated_at", "generator", "hashes", "snapshot", "result"})
        self.assertEqual(set(payload["snapshot"].keys()), {"ok", "docReady", "errors", "project", "pcb", "components", "pads", "lines", "vias", "polylines"})
        self.assertEqual(set(payload["result"].keys()), {"input", "status", "exit_code", "ok", "errors", "warnings", "limitations", "missing", "config", "parameters", "endpoints", "conditions", "trees", "radial_dc", "voltage_assessment"})
        self.assertNotIn("meta", payload["result"])
        self.assertNotIn("branch_rows", payload["result"])
        self.assertNotIn("read_only", payload["result"])
        self.assertNotIn("snapshot_path", json.dumps(payload, ensure_ascii=False))
        text, b64, digest = gen.encode_payload(payload)
        self.assertEqual(digest, hashlib.sha256(text.encode("utf-8")).hexdigest())
        self.assertNotIn("D:\\", text)
        self.assertNotIn("C:\\", text)
        self.assertNotIn("wordbuddy", text)
        self.assertNotIn("Example", text)
        html = gen.build_html(res, snap, snapshot_sha256=meta["snapshot_sha256"], config_sha256=meta["config_sha256"],
                              spec_sha256=res["meta"].get("spec_sha256"), generated_at="2026-12-19 16:00:00")
        p2, t2, d2 = decode_html(html)
        self.assertEqual(d2, digest)
        self.assertEqual(t2, text)
        self.assertNotIn(gen.PLACEHOLDER_B64, html)
        self.assertNotIn(gen.PLACEHOLDER_SHA, html)
        self.assertEqual(html.count("</script>"), 1)
        self.assertNotRegex(html, r'<script[^>]+src=')
        self.assertNotRegex(html, r'<link[^>]+href=')
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)
        html2 = gen.build_html(res, snap, snapshot_sha256=meta["snapshot_sha256"], config_sha256=meta["config_sha256"],
                               spec_sha256=res["meta"].get("spec_sha256"), generated_at="2026-12-19 16:00:00")
        self.assertEqual(html, html2)  # 确定性

    def test_02_path_redaction_and_binding_strip(self):
        res, snap, meta = pipeline()
        res = copy.deepcopy(res)
        res["errors"] = ["failed at D:\\wordbuddy\\secret\\a.json"]
        res["warnings"] = ["see C:/Users/Example/private/result.json"]
        res["parameters"]["source"] = "假设值（来自 /home/alice/notes.txt）"
        payload = gen.build_payload(res, snap, snapshot_sha256=meta["snapshot_sha256"], config_sha256=meta["config_sha256"],
                                    spec_sha256=res["meta"].get("spec_sha256"))
        text, _, _ = gen.encode_payload(payload)
        self.assertIsNone(re.search(r"[A-Za-z]:[\\/]", text))
        self.assertNotIn("Example", text)
        self.assertNotIn("alice", text)
        self.assertIn("[本地路径已省略]", text)
        self.assertNotIn("spec_path", payload["result"]["voltage_assessment"]["binding"])
        self.assertNotIn("snapshot_path", text)
        self.assertNotIn("config_path", text)

    def test_03_injection_safe_embedding(self):
        res, snap, meta = pipeline()
        res = copy.deepcopy(res)
        res["input"]["project"]["friendlyName"] = '<img src=x onerror="window.__xss=1"></option><script>window.__xss=2</script>'
        res["warnings"] = ["</script><script>alert(1)</script>"]
        payload = gen.build_payload(res, snap, snapshot_sha256=meta["snapshot_sha256"], config_sha256=meta["config_sha256"],
                                    spec_sha256=res["meta"].get("spec_sha256"))
        html = gen.build_html(res, snap, snapshot_sha256=meta["snapshot_sha256"], config_sha256=meta["config_sha256"],
                              spec_sha256=res["meta"].get("spec_sha256"))
        self.assertEqual(html.count("</script>"), 1)
        self.assertNotIn("</script><script>alert(1)", html)
        self.assertNotIn("<img src=x", html)
        p2, t2, _ = decode_html(html)
        self.assertEqual(p2["result"]["warnings"], ["</script><script>alert(1)</script>"])  # 数据保留原文，展示层 esc，脚本块内仅 base64
        self.assertIn("<img src=x", p2["result"]["input"]["project"]["friendlyName"])

    def test_04_build_payload_rejects_bad_binding(self):
        res, snap, meta = pipeline()
        with self.assertRaises(ValueError):
            gen.build_payload(res, snap, snapshot_sha256="0" * 64)
        bad = copy.deepcopy(snap)
        bad["project"]["uuid"] = "other"
        with self.assertRaises(ValueError):
            gen.build_payload(res, bad, snapshot_sha256=meta["snapshot_sha256"])
        res2 = copy.deepcopy(res)
        res2.pop("endpoints")
        with self.assertRaises(ValueError):
            gen.build_payload(res2, snap, snapshot_sha256=meta["snapshot_sha256"])

    def test_05_graphic_links_and_quantities_consistent(self):
        res, snap, meta = pipeline()
        payload = gen.build_payload(res, snap, snapshot_sha256=meta["snapshot_sha256"], config_sha256=meta["config_sha256"],
                                    spec_sha256=res["meta"].get("spec_sha256"))
        lines = {l["id"]: l for l in payload["snapshot"]["lines"]}
        trees = payload["result"]["trees"]
        loads = [l["id"] for l in payload["result"]["config"]["loads_config"]]
        self.assertEqual(loads, ["A", "B"])
        for side in ("positive", "negative"):
            for e in trees[side]["edges"]:
                if e["kind"] != "line":
                    continue
                raw = lines[e["primitive_id"]]
                self.assertEqual(raw["net"], e["net"])
                self.assertEqual(raw["layer"], e["layer"])
                self.assertAlmostEqual(raw["width"], e["width_mil"])
                # 每条边端点在快照原始线段上（允许多段切分/反向）
                for px, py in ((e["x1"], e["y1"]), (e["x2"], e["y2"])):
                    dx, dy = raw["x2"] - raw["x1"], raw["y2"] - raw["y1"]
                    L = (dx * dx + dy * dy) ** 0.5
                    cross = abs((px - raw["x1"]) * dy - (py - raw["y1"]) * dx) / L
                    dot = (px - raw["x1"]) * dx + (py - raw["y1"]) * dy
                    self.assertLess(cross, 1e-4)
                    self.assertGreaterEqual(dot, -1e-4)
                    self.assertLessEqual(dot, L * L + 1e-4)
                self.assertEqual(set(e["served_loads"]) <= set(loads), True)
                self.assertEqual(e["resistance_complete"], True)
                self.assertGreater(e["resistance_mOhm"], 0)
        # 评估中正线+回流 = 总压降，且与 V0.5 环路压降一致（容差 mV）
        a = payload["result"]["voltage_assessment"]
        for cn, c in a["cases"].items():
            for lid in loads:
                t = c["loads"][lid]
                if not t["enabled"]:
                    continue
                self.assertAlmostEqual(t["positive_drop_mv"] + t["return_rise_mv"], t["drop_mv"], places=9)
                loop = payload["result"]["conditions"][cn]["loops"][lid]
                self.assertAlmostEqual(loop["loop_drop_mV"], t["drop_mv"], places=6)
                self.assertEqual(t["status"], "PASS" if min(t["margin_low_v"], t["margin_high_v"]) >= -1e-12 else "FAIL")
                for ss in t["shared_segments"]:
                    self.assertGreater(len(ss["served_loads"]), 1)
                    self.assertIn(lid, ss["served_loads"])
        for cn, c in a["cases"].items():
            for con in c["on_interval"]["constraints"]:
                if con["kind"] in ("load_lower_voltage", "load_upper_voltage"):
                    self.assertIn(con["load"], loads)
                    self.assertEqual(con["load"], con["tag"][:-len(":min_v")] if con["tag"].endswith(":min_v") else con["tag"][:-len(":max_v")])
                    self.assertFalse(con["load"].endswith(":"))


class CliHtmlTests(unittest.TestCase):
    def test_01_case_b_demo_html_and_exit_code(self):
        r = run_cli(extra=("--text",))
        try:
            self.assertEqual(r["rc"], 1)
            self.assertEqual(r["result"]["status"], "ok")
            self.assertEqual(r["result"]["exit_code"], 0)
            self.assertEqual(r["result"]["voltage_assessment"]["verdict"]["engineering"], "FAIL")
            self.assertEqual(r["result"]["voltage_assessment"]["verdict"]["exit_code"], 1)
            self.assertIn("voltreach_report.html", r["files"])
            self.assertIsNotNone(r["manifest"]["html_report"])
            hr = r["manifest"]["html_report"]
            hp = os.path.join(r["dir"], hr["file"])
            self.assertEqual(hr["sha256"], hashlib.sha256(open(hp, "rb").read()).hexdigest())
            self.assertEqual(hr["schema"], gen.SCHEMA)
            self.assertEqual(r["manifest"]["voltage_assessment"]["engineering"], "FAIL")
            self.assertIn("工程汇总=FAIL", r["stdout"])
            payload, text, _ = decode_html(r["html"])
            a = payload["result"]["voltage_assessment"]
            self.assertEqual(a["status"], "COMPUTED")
            self.assertEqual(a["verdict"]["case_verdicts"], {"仅A": "PASS", "仅B": "FAIL", "双开": "FAIL"})
            self.assertEqual(a["spec"]["vary"], "B")
            self.assertEqual(payload["result"]["config"]["conditions"][2]["name"], "双开")
            self.assertEqual(payload["hashes"]["snapshot"], r["manifest"]["inputs"]["snapshot_sha256"])
            self.assertEqual(payload["hashes"]["spec"], r["result"]["meta"]["spec_sha256"])
            # 命令退出 1 仍生成报告；HTML 与 result.json 同源
            self.assertEqual(r["result"]["voltage_assessment"], lj(os.path.join(r["dir"], "voltage_report.json")))
            self.assertNotIn(r["dir"], text)
            self.assertEqual(r["stderr"], "")
        finally:
            shutil.rmtree(r["dir"], ignore_errors=True)

    def test_02_pass_window_exit_zero(self):
        spec = with_spec(source_v=[5.0, 5.0], limits_v={"A": [4.85, 5.20], "B": [4.85, 5.20]})
        r = run_cli(spec=spec)
        try:
            self.assertEqual(r["rc"], 0)
            payload, _, _ = decode_html(r["html"])
            a = payload["result"]["voltage_assessment"]
            self.assertEqual(a["verdict"]["engineering"], "PASS")
            self.assertEqual(a["verdict"]["case_verdicts"], {"仅A": "PASS", "仅B": "PASS", "双开": "PASS"})
            self.assertEqual(r["manifest"]["voltage_assessment"]["exit_code"], 0)
            self.assertEqual(r["manifest"]["html_report"]["schema"], gen.SCHEMA)
        finally:
            shutil.rmtree(r["dir"], ignore_errors=True)

    def test_03_v05_only_without_spec(self):
        r = run_cli(spec=None)
        try:
            self.assertEqual(r["rc"], 0)
            payload, text, _ = decode_html(r["html"])
            self.assertIsNone(payload["result"]["voltage_assessment"])
            self.assertIsNone(payload["hashes"]["spec"])
            self.assertNotIn("voltage_assessment", r["manifest"])
            self.assertIn("voltreach_report.html", r["files"])
        finally:
            shutil.rmtree(r["dir"], ignore_errors=True)

    def test_04_v042_partial_undetermined_keeps_reason_and_local(self):
        r = run_cli(spec=base_spec(), snap=SNAP_C, cfg=CFG_C, extra=("--text",))
        try:
            self.assertEqual(r["rc"], 2)
            self.assertEqual(r["result"]["status"], "partial")
            self.assertEqual(r["result"]["exit_code"], 5)
            payload, text, _ = decode_html(r["html"])
            a = payload["result"]["voltage_assessment"]
            self.assertEqual(a["status"], "UNDETERMINED")
            self.assertEqual(a["verdict"]["engineering"], "UNDETERMINED")
            self.assertTrue(any("main_analysis_partial" in x for x in a["reasons"]))
            self.assertEqual(a["cases"], {})
            le = a["local_evidence"]
            self.assertAlmostEqual(le["loops"]["双开"]["A"]["loop_drop_mV"], 139.18666666666667, places=6)
            self.assertAlmostEqual(le["loops"]["双开"]["B"]["loop_drop_mV"], 143.52, places=6)
            self.assertEqual(r["manifest"]["html_report"]["schema"], gen.SCHEMA)
            self.assertIn("UNDETERMINED", r["stdout"])
            self.assertNotIn("工程汇总=PASS", r["stdout"])
        finally:
            shutil.rmtree(r["dir"], ignore_errors=True)

    def test_05_unknown_via_partial_gray_data(self):
        td = tempfile.mkdtemp(prefix="v07v_")
        try:
            snap, cfg = t5.base()
            t5.line_by_id(snap, t5.L_P_BV)["layer"] = 2
            t5.line_by_id(snap, t5.L_P_BH)["layer"] = 2
            t5.add_via(snap, "via_t1", "VIN", 1050, 850, 12, 24)
            sp = wj(os.path.join(td, "snap.json"), snap)
            r = run_cli(spec=base_spec(), snap=sp, cfg=CFG_B)
            self.assertEqual(r["rc"], 2)
            payload, _, _ = decode_html(r["html"])
            a = payload["result"]["voltage_assessment"]
            self.assertEqual(a["status"], "UNDETERMINED")
            self.assertEqual(a["cases"], {})
            le = a["local_evidence"]
            self.assertAlmostEqual(le["loops"]["双开"]["A"]["loop_drop_mV"], 72.5, places=6)
            self.assertIsNone(le["loops"]["双开"]["B"]["loop_drop_mV"])
            self.assertFalse(le["loops"]["双开"]["B"]["complete"])
            self.assertIn("via_barrel_resistance_unknown", le["loops"]["双开"]["B"]["unresolved"])
            via = [e for e in payload["result"]["trees"]["positive"]["edges"] if e["kind"] == "via"]
            self.assertEqual(len(via), 1)
            self.assertEqual(via[0]["id"], "PE0006")
            self.assertEqual(via[0]["primitive_id"], "via_t1")
            self.assertIsNone(via[0]["resistance_mOhm"])
            self.assertEqual(via[0]["served_loads"], ["B"])
            shutil.rmtree(r["dir"], ignore_errors=True)
        finally:
            shutil.rmtree(td, ignore_errors=True)

    def test_06_target_a_no_solution(self):
        r = run_cli(spec=with_spec(vary="A"))
        try:
            self.assertEqual(r["rc"], 1)
            payload, _, _ = decode_html(r["html"])
            a = payload["result"]["voltage_assessment"]
            self.assertEqual(a["spec"]["vary"], "A")
            c = a["cases"]["双开"]
            self.assertEqual(c["on_interval"]["status"], "NO_FEASIBLE_ON")
            self.assertIsNone(c["on_interval"]["max_a"])
            self.assertEqual(c["on_interval"]["binding"], [])
            self.assertFalse(c["on_interval"]["feasible"])
            self.assertIsNone(c["on_interval"]["min_a"])
            c0 = a["cases"]["仅A"]
            self.assertEqual(c0["on_interval"]["status"], "CONDITIONAL")
            self.assertAlmostEqual(c0["on_interval"]["max_a"], 1.1764705882353, places=6)
            self.assertEqual(c0["on_interval"]["binding"], ["A:min_v"])
            con = next(x for x in c0["on_interval"]["constraints"] if x["tag"] == "A:max_v")
            self.assertEqual((con["load"], con["kind"]), ("A", "load_upper_voltage"))
        finally:
            shutil.rmtree(r["dir"], ignore_errors=True)

    def test_07_source_and_edge_current_limits(self):
        spec = with_spec(limits_v={"A": [3.0, 6.0], "B": [3.0, 6.0]}, source_max_a=0.4)
        r = run_cli(spec=spec)
        try:
            self.assertEqual(r["rc"], 1)
            payload, _, _ = decode_html(r["html"])
            a = payload["result"]["voltage_assessment"]
            self.assertEqual(a["spec"]["source_max_a"], 0.4)
            self.assertEqual(len(a["verdict"]["current_limit_violations"]), 3)
            self.assertEqual(a["cases"]["双开"]["case_verdict"], "FAIL")
            self.assertEqual(a["cases"]["双开"]["loads"]["A"]["status"], "PASS")  # 电压过，但电流违规使工况/工程 FAIL
            self.assertEqual(a["cases"]["双开"]["loads"]["B"]["status"], "PASS")
            v = a["cases"]["双开"]["current_limits"]["violations"]
            self.assertEqual(v[0]["type"], "source_current")
            self.assertAlmostEqual(v[0]["current_a"], 2.0)
            self.assertAlmostEqual(v[0]["limit_a"], 0.4)
            self.assertEqual(a["cases"]["仅A"]["on_interval"]["status"], "NO_FEASIBLE_ON")
            self.assertFalse(a["cases"]["仅A"]["on_interval"]["feasible"])
        finally:
            shutil.rmtree(r["dir"], ignore_errors=True)
        spec = with_spec(limits_v={"A": [3.0, 6.0], "B": [3.0, 6.0]}, edge_max_a={"NE0001": 1.2})
        r = run_cli(spec=spec)
        try:
            self.assertEqual(r["rc"], 1)
            payload, _, _ = decode_html(r["html"])
            a = payload["result"]["voltage_assessment"]
            c = a["cases"]["双开"]
            self.assertEqual(len(a["verdict"]["current_limit_violations"]), 2)
            self.assertEqual(c["on_interval"]["max_a"], 0.7)
            self.assertEqual(c["on_interval"]["binding"], ["edge:NE0001"])
            con = next(x for x in c["on_interval"]["constraints"] if x["tag"] == "edge:NE0001")
            self.assertEqual((con["kind"], con["edge_id"], con["edge_primitive_id"], con["load"]), ("edge_current_limit", "NE0001", "653ac4c0904ed1ae", None))
            v = c["current_limits"]["violations"][0]
            self.assertEqual((v["type"], v["edge_id"], v["primitive_id"], v["side"]), ("edge_current", "NE0001", "653ac4c0904ed1ae", "negative"))
        finally:
            shutil.rmtree(r["dir"], ignore_errors=True)

    def test_08_endpoint_swap_and_primitive_change(self):
        td = tempfile.mkdtemp(prefix="v07e_")
        try:
            cfg = lj(CFG_B)
            la, lb = cfg["loads"][0], cfg["loads"][1]
            la["positive"], lb["positive"] = lb["positive"], la["positive"]
            la["negative"], lb["negative"] = lb["negative"], la["negative"]
            cp = wj(os.path.join(td, "cfg.json"), cfg)
            r = run_cli(spec=base_spec(), cfg=cp)
            self.assertEqual(r["rc"], 1)
            payload, _, _ = decode_html(r["html"])
            ep = payload["result"]["endpoints"]
            self.assertEqual(ep["loads"]["A"]["positive"]["ref"], "J3.2")
            self.assertEqual(ep["loads"]["A"]["negative"]["ref"], "J3.1")
            self.assertEqual(ep["loads"]["B"]["positive"]["ref"], "J2.2")
            self.assertEqual(ep["loads"]["B"]["negative"]["ref"], "J2.1")
            loads = payload["result"]["voltage_assessment"]["cases"]["双开"]["loads"]
            self.assertAlmostEqual(loads["A"]["terminal_v_low"], 4.884, places=6)
            self.assertAlmostEqual(loads["B"]["terminal_v_low"], 4.8125, places=6)
            self.assertAlmostEqual(payload["result"]["voltage_assessment"]["cases"]["双开"]["on_interval"]["max_a"], 0.09 / 0.085, places=6)
            shutil.rmtree(r["dir"], ignore_errors=True)

            snap = lj(SNAP_B)
            for l in snap["lines"]:
                if l["id"] == "93e1f086bcf1e3ba":
                    l["id"] = "feedfacecafebeef"
            sp = wj(os.path.join(td, "snap.json"), snap)
            r2 = run_cli(spec=base_spec(), snap=sp)
            self.assertEqual(r2["rc"], 1)
            payload, text, _ = decode_html(r2["html"])
            self.assertEqual(payload["snapshot"]["lines"][0]["id"], "feedfacecafebeef")
            self.assertEqual(payload["result"]["trees"]["positive"]["edges"][0]["primitive_id"], "feedfacecafebeef")
            self.assertNotIn("93e1f086bcf1e3ba", text)
            shutil.rmtree(r2["dir"], ignore_errors=True)
        finally:
            shutil.rmtree(td, ignore_errors=True)

    def test_09_html_argument_contract(self):
        # 只写 --html 不给输出路径且无 --out-dir → 退出 2，不写文件
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli.main(["--snapshot", SNAP_B, "--config", CFG_B, "--html"])
        self.assertEqual(rc, 2)
        self.assertIn("--html 需要给出输出路径", err.getvalue())
        # 只给 --html PATH（无 --out-dir）→ 仍生成报告且退出码为工程结论 1
        td = tempfile.mkdtemp(prefix="v07h_")
        try:
            hp = os.path.join(td, "my_report.html")
            r = run_cli(html=hp, out_dir=False)
            self.assertEqual(r["rc"], 1)
            self.assertTrue(os.path.isfile(hp))
            self.assertGreater(os.path.getsize(hp), 60000)
            payload, _, _ = decode_html(open(hp, "r", encoding="utf-8").read())
            self.assertEqual(payload["result"]["voltage_assessment"]["verdict"]["engineering"], "FAIL")
            self.assertIn("工程汇总=FAIL", r["stdout"])
            self.assertIsNone(r["manifest"])
        finally:
            shutil.rmtree(td, ignore_errors=True)

    def test_10_html_write_failure_is_reported(self):
        td = tempfile.mkdtemp(prefix="v07f_")
        try:
            bad_target = os.path.join(td, "a_directory")
            os.makedirs(bad_target)
            r = run_cli(html=bad_target)
            self.assertEqual(r["rc"], 2)
            self.assertIn("交互报告生成失败", r["stderr"])
            self.assertEqual(r["manifest"]["html_report"]["status"], "error")
            # 原分析产物仍在，result.json 结论不变
            self.assertEqual(r["result"]["voltage_assessment"]["verdict"]["engineering"], "FAIL")
            shutil.rmtree(r["dir"], ignore_errors=True)
        finally:
            shutil.rmtree(td, ignore_errors=True)

    def test_11_no_case_hardcoding_in_report_sources(self):
        toks = ["案例 B", "案例B", "TPS54302", "J1.2", "J2.2", "J3.2", "4.950", "4.95", "4.850", "4.85",
                "5.150", "5.15", "双开", "仅A", "仅B", "NE0001", "PE0001", "93e1f086bcf1e3ba"]
        for p in (os.path.join(ROOT, "verify", "v07_report", "generator.py"), os.path.join(ROOT, "verify", "v07_report", "template.html")):
            s = open(p, "r", encoding="utf-8").read()
            self.assertEqual([t for t in toks if t in s], [], p)
        tpl = open(os.path.join(ROOT, "verify", "v07_report", "template.html"), "r", encoding="utf-8").read()
        self.assertIn(gen.PLACEHOLDER_B64, tpl)
        self.assertIn(gen.PLACEHOLDER_SHA, tpl)
        self.assertIn("trialEligible", tpl)
        self.assertIn("source_max_a", tpl)
        self.assertIn("edge_max_a", tpl)


if __name__ == "__main__":
    unittest.main()
