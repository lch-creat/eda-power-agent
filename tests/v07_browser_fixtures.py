#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""V0.7 浏览器验收夹具生成器（只写入一个全新的输出目录，不删除任何文件）。

用法：
  python tests/v07_browser_fixtures.py --out <全新目录>

对每个场景：复制/生成快照、配置、spec → 调用 verify/power_tree_cli.py --html 生成
result.json 与 voltreach_report.html → 供 tests/test_v07_browser.cjs 在无头 Edge 中断言。
"""
import argparse
import copy
import hashlib
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FIX = os.path.join(HERE, "fixtures")
SNAP_B = os.path.join(FIX, "v05_case_b_snapshot.json")
CFG_B = os.path.join(FIX, "v05_case_b_config.json")
SPEC_B = os.path.join(FIX, "v06_case_b_load_spec.json")
SNAP_C = os.path.join(FIX, "v05_compat_v042_snapshot.json")
CFG_C = os.path.join(FIX, "v05_compat_v042_config.json")
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "verify"))
import test_v05 as t5  # noqa: E402
from v07_report import generator as report_gen  # noqa: E402


def lj(p):
    with open(p, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def wj(p, o):
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        json.dump(o, f, ensure_ascii=False, indent=2)


def save_bytes(src, dst):
    with open(src, "rb") as fi, open(dst, "wb") as fo:
        fo.write(fi.read())


def run_cli(sc, snap, cfg, spec=None, extra=()):
    args = [sys.executable, "-B", os.path.join(ROOT, "verify", "power_tree_cli.py"),
            "--snapshot", snap, "--config", cfg, "--out-dir", sc, "--html"]
    if spec:
        args += ["--load-spec", spec]
    args += list(extra)
    p = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    with open(os.path.join(sc, "_cli_stdout.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write(p.stdout)
    with open(os.path.join(sc, "_cli_stderr.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write(p.stderr)
    return p.returncode


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    out = os.path.abspath(a.out)
    if os.path.exists(out) and os.listdir(out):
        raise SystemExit("输出目录必须不存在或为空（不删除已有文件）：%s" % out)
    os.makedirs(out, exist_ok=True)
    base_snap = lj(SNAP_B)
    base_cfg = lj(CFG_B)
    base_spec = lj(SPEC_B)
    rc_info = {}

    def prep(name):
        sc = os.path.join(out, name)
        os.makedirs(sc, exist_ok=True)
        return sc

    # 1) case B 演示（FAIL）
    sc = prep("case_b")
    save_bytes(SNAP_B, os.path.join(sc, "snapshot.json"))
    save_bytes(CFG_B, os.path.join(sc, "config.json"))
    save_bytes(SPEC_B, os.path.join(sc, "spec.json"))
    rc_info["case_b"] = run_cli(sc, os.path.join(sc, "snapshot.json"), os.path.join(sc, "config.json"), os.path.join(sc, "spec.json"))
    # 1b) 注入测试页：只修改展示用 friendlyName（构造脚本注入串），其余数据同 case_b
    res = lj(os.path.join(sc, "result.json"))
    snap = lj(os.path.join(sc, "snapshot.json"))
    inj = copy.deepcopy(res)
    inj["input"]["project"]["friendlyName"] = '<img src=x onerror="window.__xss=1">工程</option><script>window.__xss=2</script>'
    html = report_gen.build_html(inj, snap, snapshot_sha256=hashlib.sha256(open(os.path.join(sc, "snapshot.json"), "rb").read()).hexdigest(),
                                 config_sha256=res["meta"]["config_sha256"], spec_sha256=res["meta"]["spec_sha256"],
                                 generated_at="2026-12-19 16:30:00")
    with open(os.path.join(sc, "injection.html"), "w", encoding="utf-8", newline="\n") as f:
        f.write(html)

    # 2) 非默认窗口且全部合格（PASS, 退出 0）
    sc = prep("window_pass")
    save_bytes(SNAP_B, os.path.join(sc, "snapshot.json"))
    save_bytes(CFG_B, os.path.join(sc, "config.json"))
    spec = copy.deepcopy(base_spec)
    spec["source_v"] = [5.0, 5.0]
    spec["limits_v"] = {"A": [4.85, 5.20], "B": [4.85, 5.20]}
    wj(os.path.join(sc, "spec.json"), spec)
    rc_info["window_pass"] = run_cli(sc, os.path.join(sc, "snapshot.json"), os.path.join(sc, "config.json"), os.path.join(sc, "spec.json"))

    # 3) 目标 A（无解场景）
    sc = prep("target_a")
    save_bytes(SNAP_B, os.path.join(sc, "snapshot.json"))
    save_bytes(CFG_B, os.path.join(sc, "config.json"))
    spec = copy.deepcopy(base_spec)
    spec["vary"] = "A"
    wj(os.path.join(sc, "spec.json"), spec)
    rc_info["target_a"] = run_cli(sc, os.path.join(sc, "snapshot.json"), os.path.join(sc, "config.json"), os.path.join(sc, "spec.json"))

    # 4) 源窗上限 5.20 V（上限形成最低电流，试算应禁用）
    sc = prep("upper_window")
    save_bytes(SNAP_B, os.path.join(sc, "snapshot.json"))
    save_bytes(CFG_B, os.path.join(sc, "config.json"))
    spec = copy.deepcopy(base_spec)
    spec["source_v"] = [4.95, 5.20]
    wj(os.path.join(sc, "spec.json"), spec)
    rc_info["upper_window"] = run_cli(sc, os.path.join(sc, "snapshot.json"), os.path.join(sc, "config.json"), os.path.join(sc, "spec.json"))

    # 5) 当前载流超限：源上限 0.4 A（电压窗放宽 3–6 V，电压全过但电流违规）
    sc = prep("source_cap")
    save_bytes(SNAP_B, os.path.join(sc, "snapshot.json"))
    save_bytes(CFG_B, os.path.join(sc, "config.json"))
    spec = copy.deepcopy(base_spec)
    spec["limits_v"] = {"A": [3.0, 6.0], "B": [3.0, 6.0]}
    spec["source_max_a"] = 0.4
    wj(os.path.join(sc, "spec.json"), spec)
    rc_info["source_cap"] = run_cli(sc, os.path.join(sc, "snapshot.json"), os.path.join(sc, "config.json"), os.path.join(sc, "spec.json"))

    # 6) 边电流上限 NE0001 = 1.2 A
    sc = prep("edge_cap")
    save_bytes(SNAP_B, os.path.join(sc, "snapshot.json"))
    save_bytes(CFG_B, os.path.join(sc, "config.json"))
    spec = copy.deepcopy(base_spec)
    spec["limits_v"] = {"A": [3.0, 6.0], "B": [3.0, 6.0]}
    spec["edge_max_a"] = {"NE0001": 1.2}
    wj(os.path.join(sc, "spec.json"), spec)
    rc_info["edge_cap"] = run_cli(sc, os.path.join(sc, "snapshot.json"), os.path.join(sc, "config.json"), os.path.join(sc, "spec.json"))

    # 7) 多字符负载 ID / 工况名
    sc = prep("multi_id")
    save_bytes(SNAP_B, os.path.join(sc, "snapshot.json"))
    mapping = {"A": "HOT", "B": "COLD"}
    cfg = copy.deepcopy(base_cfg)
    cfg["loads"] = [{"id": mapping[l["id"]], "positive": l["positive"], "negative": l["negative"]} for l in base_cfg["loads"]]
    cfg["conditions"] = [{"name": "C_" + c["name"], "currents_A": {mapping[k]: v for k, v in c["currents_A"].items()}} for c in base_cfg["conditions"]]
    wj(os.path.join(sc, "config.json"), cfg)
    spec = copy.deepcopy(base_spec)
    spec["limits_v"] = {mapping[k]: v for k, v in base_spec["limits_v"].items()}
    spec["vary"] = "COLD"
    wj(os.path.join(sc, "spec.json"), spec)
    rc_info["multi_id"] = run_cli(sc, os.path.join(sc, "snapshot.json"), os.path.join(sc, "config.json"), os.path.join(sc, "spec.json"))

    # 8) 未知过孔 partial（B 路径经未知孔壁）
    sc = prep("via_partial")
    snap, cfg = t5.base()
    t5.line_by_id(snap, t5.L_P_BV)["layer"] = 2
    t5.line_by_id(snap, t5.L_P_BH)["layer"] = 2
    t5.add_via(snap, "via_t1", "VIN", 1050, 850, 12, 24)
    wj(os.path.join(sc, "snapshot.json"), snap)
    save_bytes(CFG_B, os.path.join(sc, "config.json"))
    save_bytes(SPEC_B, os.path.join(sc, "spec.json"))
    rc_info["via_partial"] = run_cli(sc, os.path.join(sc, "snapshot.json"), os.path.join(sc, "config.json"), os.path.join(sc, "spec.json"))

    # 9) V0.4.2 归档 partial
    sc = prep("v042_partial")
    save_bytes(SNAP_C, os.path.join(sc, "snapshot.json"))
    save_bytes(CFG_C, os.path.join(sc, "config.json"))
    save_bytes(SPEC_B, os.path.join(sc, "spec.json"))
    rc_info["v042_partial"] = run_cli(sc, os.path.join(sc, "snapshot.json"), os.path.join(sc, "config.json"), os.path.join(sc, "spec.json"))

    # 10) 端点对调（A/B 端点互换）
    sc = prep("endpoint_swap")
    save_bytes(SNAP_B, os.path.join(sc, "snapshot.json"))
    cfg = copy.deepcopy(base_cfg)
    la, lb = cfg["loads"][0], cfg["loads"][1]
    la["positive"], lb["positive"] = lb["positive"], la["positive"]
    la["negative"], lb["negative"] = lb["negative"], la["negative"]
    wj(os.path.join(sc, "config.json"), cfg)
    save_bytes(SPEC_B, os.path.join(sc, "spec.json"))
    rc_info["endpoint_swap"] = run_cli(sc, os.path.join(sc, "snapshot.json"), os.path.join(sc, "config.json"), os.path.join(sc, "spec.json"))

    # 11) 图元 ID 变动（公共正线 93e1... 改名）
    sc = prep("primitive_change")
    snap = copy.deepcopy(base_snap)
    for l in snap["lines"]:
        if l["id"] == "93e1f086bcf1e3ba":
            l["id"] = "feedfacecafebeef"
    wj(os.path.join(sc, "snapshot.json"), snap)
    save_bytes(CFG_B, os.path.join(sc, "config.json"))
    save_bytes(SPEC_B, os.path.join(sc, "spec.json"))
    rc_info["primitive_change"] = run_cli(sc, os.path.join(sc, "snapshot.json"), os.path.join(sc, "config.json"), os.path.join(sc, "spec.json"))

    # 12) 仅 V0.5（不带 --load-spec）
    sc = prep("v05_only")
    save_bytes(SNAP_B, os.path.join(sc, "snapshot.json"))
    save_bytes(CFG_B, os.path.join(sc, "config.json"))
    rc_info["v05_only"] = run_cli(sc, os.path.join(sc, "snapshot.json"), os.path.join(sc, "config.json"), None)

    with open(os.path.join(out, "scenario_rc.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(rc_info, f, ensure_ascii=False, indent=2)
    print(json.dumps(rc_info, ensure_ascii=False))


if __name__ == "__main__":
    main()
