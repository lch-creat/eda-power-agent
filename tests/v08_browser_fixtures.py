#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""V0.8 浏览器 UI 夹具生成器（只写全新输出目录；离线构造，不启动 EDA、不代表真实改板证据）。

用法：
  python tests/v08_browser_fixtures.py --out <目录>

生成：
  v08_caseC_compare.html  —— 带 V0.8 改板对比区的交互报告（离线把 NE0005/PE0005 25→50 mil 后的快照/结果作为页面数据）
  v08_current_cap.html    —— 含已知电流上限（source_max_a）的报告，用于验证“电压违规/电流违规分别标示”
  *_meta.json             —— 期望数值（供 test_v08_browser.cjs 读取，期望值由引擎实时计算写入，不在测试里写死）
"""
import argparse
import copy
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FIX = os.path.join(HERE, "fixtures")
for p in (HERE, os.path.join(ROOT, "verify")):
    if p not in sys.path:
        sys.path.insert(0, p)
import power_tree_cli as ptcli  # noqa: E402
import widen_precheck as wp  # noqa: E402
import widen_diff as wd  # noqa: E402
import widen_cli as wc  # noqa: E402
from v07_report import generator as gen  # noqa: E402


def lj(p):
    with open(p, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def wj(p, o):
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        json.dump(o, f, ensure_ascii=False, indent=2)


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    out = os.path.abspath(args.out)
    os.makedirs(out, exist_ok=True)
    snap_b = lj(os.path.join(FIX, "v05_case_b_snapshot.json"))
    cfg = os.path.join(FIX, "v05_case_b_config.json")
    spec = os.path.join(FIX, "v06_case_b_load_spec.json")
    snap_b_path = os.path.join(out, "snapshot_baseline.json")
    wj(snap_b_path, snap_b)
    res_b, meta_b = ptcli.run_pipeline(snap_b_path, cfg, load_spec_path=spec)
    wj(os.path.join(out, "result_baseline.json"), res_b)

    # 离线改后快照（仅用于 UI 夹具）：两个原始图元 ID 25→50
    edits = [{"id": "98fadfac86941945", "net": "GND", "layer": 2, "was_mil": 25, "target_mil": 50},
             {"id": "e4c7fd2d298189f4", "net": "VIN", "layer": 1, "was_mil": 25, "target_mil": 50}]
    snap_a = copy.deepcopy(snap_b)
    for l in snap_a["lines"]:
        for e in edits:
            if l["id"] == e["id"]:
                l["width"] = e["target_mil"]
    snap_a_path = os.path.join(out, "snapshot_after.json")
    wj(snap_a_path, snap_a)
    res_a, meta_a = ptcli.run_pipeline(snap_a_path, cfg, load_spec_path=spec)
    wj(os.path.join(out, "result_after.json"), res_a)

    policy = lj(os.path.join(ROOT, "verify", "vendor", "width42a", "policy.json"))
    pol, _ = wp.derive_policy(snap_b, policy, {})
    pre = wp.precheck(snap_b, edits, {"policy": pol, "copper_thickness_um": 35.0,
                                      "widths_mil": policy["widths_mil"], "max_width_mil": policy["max_width_mil"]})
    diff = wd.compare(snap_b, snap_a, res_b, res_a, expected_edit_ids=[e["id"] for e in edits])
    widen = {
        "schema": wc.SCHEMA_WIDEN, "ui_fixture": True,
        "note": "浏览器 UI 夹具（离线构造，非真实 EDA 改板证据）；真实证据见桌面 V0.8-证据",
        "plan_status": "PLAN_READY_PREVIEW_ONLY", "precheck": wc.summarize_precheck(pre),
        "apply": {"status": "UI_FIXTURE_ONLY"}, "diff": diff,
    }
    h1 = gen.write_report(os.path.join(out, "v08_caseC_compare.html"), res_a, snap_a,
                          snapshot_sha256=sha(snap_a_path), config_sha256=meta_a.get("config_sha256"),
                          spec_sha256=(res_a.get("meta") or {}).get("spec_sha256"), widen=widen)

    # 含已知电流上限：双开源总电流 2.0A > 1.5A；电压侧 B 欠压、A 有余量
    spec2 = lj(spec)
    spec2["source_max_a"] = 1.9
    spec2_path = os.path.join(out, "spec_cap.json")
    wj(spec2_path, spec2)
    res_cap, meta_cap = ptcli.run_pipeline(snap_b_path, cfg, load_spec_path=spec2_path)
    wj(os.path.join(out, "result_cap.json"), res_cap)
    h2 = gen.write_report(os.path.join(out, "v08_current_cap.html"), res_cap, snap_b,
                          snapshot_sha256=sha(snap_b_path), config_sha256=meta_cap.get("config_sha256"),
                          spec_sha256=(res_cap.get("meta") or {}).get("spec_sha256"))
    meta = {
        "compare": {"file": h1["path"], "diff_ok": diff["ok"],
                    "changed_ids": diff["checks"]["changed_line_ids"],
                    "double_b": None, "engineering_after": res_a["voltage_assessment"]["verdict"]["engineering"]},
        "current_cap": {"file": h2["path"],
                        "violations": res_cap["voltage_assessment"]["verdict"]["current_limit_violations"]},
    }
    for c in diff["electrical"]["cases"]:
        if c["case"] == "双开":
            for ld in c["loads"]:
                if ld["load"] == "B":
                    meta["compare"]["double_b"] = {"before_drop_mv": ld["before_drop_mv"], "after_drop_mv": ld["after_drop_mv"],
                                                   "before_terminal_v": ld["before_terminal_v"], "after_terminal_v": ld["after_terminal_v"],
                                                   "after_margin_mv": min(ld["after_margin_low_mv"], ld["after_margin_high_mv"])}
    wj(os.path.join(out, "fixture_meta.json"), meta)
    print(json.dumps({"ok": diff["ok"], "files": ["v08_caseC_compare.html", "v08_current_cap.html"], "meta": meta["compare"]["double_b"]},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
